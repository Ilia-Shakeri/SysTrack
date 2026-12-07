"""Capture the Whiptail menu and local SMTP test as an asciicast."""

import codecs
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time


ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 80, 24
PALETTE = (
    "#102032", "#20604c", "#77f2c3", "#e7c785", "#6a9cc8", "#284258", "#69d8bc", "#e5edf1",
    "#59758a", "#ff9b91", "#a5f7d7", "#ffdc9d", "#9fc4e5", "#3b5670", "#a2f0da", "#f4fbfd",
)


class Cast:
    def __init__(self, output):
        self.output = output
        self.time = 0
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        print(json.dumps({
            "version": 2, "width": WIDTH, "height": HEIGHT,
            "theme": {"fg": "#e5edf1", "bg": "#102032", "palette": ":".join(PALETTE)},
        }), file=output)

    def write(self, text):
        if isinstance(text, bytes):
            text = self.decoder.decode(text)
        if text:
            print(json.dumps([round(self.time, 3), "o", text]), file=self.output)
            self.time += 0.04

    def title(self, heading):
        self.write("\x1b[2J\x1b[H\x1b[1;36mSysTrack\x1b[0m  " + heading + "\r\n\r\n")


def capture_menu(cast, environment):
    launcher = str(ROOT / "SysTrack.sh")
    child, terminal = pty.fork()
    if child == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", HEIGHT, WIDTH, 0, 0))
        os.execve(launcher, [launcher, "--no-config", "--menu"], environment)

    def capture_until(marker):
        received = bytearray()
        limit = time.monotonic() + 12
        while time.monotonic() < limit:
            ready, _, _ = select.select([terminal], [], [], 0.15)
            if not ready:
                if marker is not None and marker in received:
                    return
                continue
            try:
                chunk = os.read(terminal, 16384)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                chunk = b""
            if not chunk:
                if marker is None:
                    return
                break
            cast.write(chunk)
            received.extend(chunk)
        raise RuntimeError(f"Terminal scene did not reach {marker!r}")

    finished = False
    try:
        capture_until(b"Choose an action")
        cast.time = 8
        os.write(terminal, b"\r")
        capture_until(b"Uptime:")
        cast.time = 21
        os.write(terminal, b"\t\r")
        capture_until(b"Choose an action")
        cast.time = 23
        os.write(terminal, b"\x1b")
        capture_until(None)
        finished = True
    finally:
        os.close(terminal)
        exited, status = os.waitpid(child, 0 if finished else os.WNOHANG)
        if not exited:
            os.kill(child, signal.SIGTERM)
            _, status = os.waitpid(child, 0)
    if status:
        raise RuntimeError(f"Whiptail session exit status {status}")


def record(output):
    os.chdir(ROOT)
    with tempfile.TemporaryDirectory(prefix="systrack-demo-") as home, output.open("w", encoding="utf-8") as stream:
        environment = {
            **os.environ, "HOME": home, "XDG_CONFIG_HOME": home, "TERM": "xterm",
            "PYTHONDONTWRITEBYTECODE": "1", "SYSTRACK_DEMO": "1",
        }
        cast = Cast(stream)
        cast.title("Live Linux report and alert delivery")
        cast.write("$ ./SysTrack.sh --no-config --menu\r\n")
        cast.time = 2
        capture_menu(cast, environment)
        cast.time = 25
        cast.title("Disk alert delivery to a local SMTP inbox")
        command = ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_smtp.py", "-v"]
        cast.write("$ " + " ".join(command) + "\r\n")
        result = subprocess.run(
            command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, check=True, timeout=15,
        )
        cast.time = 28
        cast.write(result.stdout.replace("\n", "\r\n"))
        cast.time = 42
        cast.write("\x1b[?25l")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 scripts/record-demo.py OUTPUT.cast")
    record(Path(sys.argv[1]).resolve())
