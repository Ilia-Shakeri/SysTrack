from email import policy
from email.parser import BytesParser
import os
from pathlib import Path
from socketserver import StreamRequestHandler, TCPServer
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "SysTrack.sh"


class InboxHandler(StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(5)
        self.wfile.write(b"220 localhost SysTrack test inbox\r\n")
        recipients = []
        while line := self.rfile.readline():
            command, _, argument = line.strip().partition(b" ")
            command = command.upper()
            if command in (b"EHLO", b"HELO", b"MAIL"):
                self.wfile.write(b"250 localhost\r\n")
            elif command == b"RCPT":
                recipients.append(argument.partition(b":")[2])
                self.wfile.write(b"250 recipient accepted\r\n")
            elif command == b"DATA":
                self.wfile.write(b"354 End data with a dot\r\n")
                body = bytearray()
                while line := self.rfile.readline():
                    if line == b".\r\n":
                        self.server.messages.append((recipients.copy(), bytes(body)))
                        self.wfile.write(b"250 queued\r\n")
                        break
                    body.extend(line[1:] if line.startswith(b"..") else line)
            elif command == b"QUIT":
                self.wfile.write(b"221 closing\r\n")
                return
            else:
                self.wfile.write(b"502 command unsupported\r\n")


class SMTPDeliveryTests(unittest.TestCase):
    def test_disk_alert_reaches_loopback_inbox(self):
        with TemporaryDirectory(prefix="systrack-smtp-") as directory:
            root = Path(directory)
            adapter = root / "mail"
            adapter.write_text(f"#!{sys.executable}\n" + """
from email.message import EmailMessage
import os
import smtplib
import sys

flag, subject, recipient = sys.argv[1:]
assert flag == "-s"
message = EmailMessage()
message["From"] = "systrack@example.test"
message["To"] = recipient
message["Subject"] = subject
message.set_content(sys.stdin.read())
with smtplib.SMTP("127.0.0.1", int(os.environ["TEST_SMTP_PORT"]), timeout=5) as server:
    server.send_message(message)
""", encoding="ascii")
            disk = root / "df"
            disk.write_text(
                "#!/bin/sh\nprintf '%s\\n' '1K-blocks Used Use% Mounted on' '1000 900 90% /archive'\n",
                encoding="ascii",
            )
            adapter.chmod(0o700)
            disk.chmod(0o700)
            with TCPServer(("127.0.0.1", 0), InboxHandler) as inbox:
                inbox.messages = []
                thread = Thread(target=inbox.serve_forever, daemon=True)
                thread.start()
                try:
                    result = subprocess.run(
                        [str(SCRIPT), "--no-config", "--log", str(root / "report"),
                         "--cpu-limit", "100", "--ram-limit", "100", "--email", "ops@example.test"],
                        env={
                            **os.environ, "HOME": directory,
                            "PATH": directory + ":" + os.environ["PATH"],
                            "TEST_SMTP_PORT": str(inbox.server_address[1]),
                        },
                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
                    )
                finally:
                    inbox.shutdown()
                    thread.join()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Alert accepted", result.stdout)
                self.assertEqual(len(inbox.messages), 1)
                recipients, raw_message = inbox.messages[0]
                self.assertEqual(recipients, [b"<ops@example.test>"])
                message = BytesParser(policy=policy.default).parsebytes(raw_message)
                self.assertEqual(message["Subject"], "SysTrack resource alert")
                self.assertEqual(
                    message.get_content().strip(),
                    "Disk usage for /archive is 90% and exceeds 80%.",
                )
                if os.environ.get("SYSTRACK_DEMO") == "1":
                    print("\nReceived:", message["Subject"])
                    print(message.get_content().strip())
