"""Test a disposable lab with private volumes and random loopback ports."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import time
from urllib.parse import urlencode
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]


def wait_for(check):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"Lab check timed out: {check.__name__}")


def request(address, path):
    with urlopen(address + path, timeout=3) as response:
        return json.load(response)


def main():
    project = "systrack-check-" + secrets.token_hex(5)
    command = ["docker", "compose", "-p", project, "-f", str(ROOT / "lab/compose.yml")]
    environment = {
        **os.environ, "SYSTRACK_GRAFANA_PORT": "0", "SYSTRACK_MAILPIT_PORT": "0",
        "SYSTRACK_PROMETHEUS_PORT": "0",
    }

    def compose(*arguments):
        return subprocess.check_output([*command, *arguments], env=environment, text=True).strip()

    def address(service, port):
        bound = compose("port", service, str(port))
        assert bound.startswith("127.0.0.1:"), bound
        return "http://" + bound

    try:
        compose("up", "--build", "-d")
        inbox = address("mailpit", 8025)
        grafana = address("grafana", 3000)
        prometheus = address("prometheus", 9090)
        query = "/api/v1/query?" + urlencode({"query": "systrack_report_success"})

        def metrics():
            return request(prometheus, query)["data"]["result"]

        assert wait_for(metrics)[0]["value"][1] == "1"
        dashboard = wait_for(lambda: request(grafana, "/api/dashboards/uid/systrack"))
        assert len(dashboard["dashboard"]["panels"]) == 5
        assert all(panel["datasource"]["uid"] == "systrack-lab"
                   for panel in dashboard["dashboard"]["panels"])
        proxy_path = "/api/datasources/proxy/uid/systrack-lab" + query
        assert request(grafana, proxy_path)["data"]["result"][0]["value"][1] == "1"

        def has_message(text):
            for message in request(inbox, "/api/v1/messages")["messages"]:
                receipt = request(inbox, "/api/v1/message/" + message["ID"])
                if text in receipt["Text"] and any(
                    address["Address"] == "alerts@example.test" for address in receipt["To"]
                ):
                    return True
            return False

        compose("exec", "-T", "collector", "bash", "lab/run.sh", "alert")
        wait_for(lambda: has_message("exceeds 0%."))
        compose("exec", "-T", "collector", "bash", "lab/run.sh", "recover")
        wait_for(lambda: has_message("has returned within its limit."))
        print("Lab scrape, Grafana dashboard, SMTP alert, and recovery passed.")
    finally:
        subprocess.run([*command, "down", "-v"], env=environment, check=True)


if __name__ == "__main__":
    main()
