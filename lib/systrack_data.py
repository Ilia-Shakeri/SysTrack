"""Structured reports for SysTrack's Bash collectors."""

from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile
import time


def read_fields(stream):
    return stream.read().decode("utf-8", errors="replace").split("\0")[:-1]


def read_snapshot(stream):
    (
        timestamp, cpu, ram, disks, disk_complete, network_state, interface, rx, tx,
        uptime, cpu_limit, ram_limit, disk_limit, mail, log_written, exit_code, duration, scope, *alerts
    ) = read_fields(stream)
    mounts = []
    for row in disks.split("\n") if disks else ():
        percent, total, used, mount = row.split("\t", 3)
        mounts.append({
            "mount": mount, "total_kib": int(total), "used_kib": int(used),
            "usage_percent": int(percent.removesuffix("%")),
        })
    return {
        "schema_version": 1,
        "timestamp": timestamp,
        "duration_seconds": int(duration),
        "resource_scope": scope,
        "metrics": {
            "cpu_percent": float(cpu) if cpu else None,
            "ram_percent": float(ram) if ram else None,
            "disks": mounts,
            "disk_complete": disk_complete == "1",
            "network": {
                "status": network_state, "interface": interface or None,
                "rx_bytes": int(rx) if rx else None, "tx_bytes": int(tx) if tx else None,
            },
            "uptime_seconds": int(uptime) if uptime else None,
        },
        "thresholds_percent": {
            "cpu": float(cpu_limit), "ram": float(ram_limit), "disk": float(disk_limit),
        },
        "alerts": alerts,
        "mail_status": mail,
        "log_written": log_written == "1",
        "exit_code": int(exit_code),
    }


def check_regular_file(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISREG(mode):
        raise OSError(f"Path must be a regular file: {path}")


def save_history(path, snapshot):
    check_regular_file(path)
    with sqlite3.connect(path, timeout=10) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL,
                cpu REAL, ram REAL, report TEXT NOT NULL
            )
        """)
        connection.execute("CREATE INDEX IF NOT EXISTS snapshots_time ON snapshots(timestamp)")
        connection.execute(
            "INSERT INTO snapshots(timestamp, cpu, ram, report) VALUES (?, ?, ?, ?)",
            (snapshot["timestamp"], snapshot["metrics"]["cpu_percent"],
             snapshot["metrics"]["ram_percent"], json.dumps(snapshot)),
        )
        connection.execute(
            "DELETE FROM snapshots WHERE timestamp < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-30 days')"
        )


def show_history(path):
    check_regular_file(path)
    since = "timestamp >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-24 hours')"
    with sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True) as connection:
        buckets = connection.execute(f"""
            SELECT substr(timestamp, 1, 13), count(*), avg(cpu), max(cpu), avg(ram), max(ram)
            FROM snapshots WHERE {since}
            GROUP BY substr(timestamp, 1, 13) ORDER BY 1
        """).fetchall()
        peaks = {}
        for (report,) in connection.execute(f"SELECT report FROM snapshots WHERE {since}"):
            for disk in json.loads(report)["metrics"]["disks"]:
                mount = disk["mount"]
                peaks[mount] = max(peaks.get(mount, 0), disk["usage_percent"])

    print("SysTrack history (last 24 hours, UTC)")
    if not buckets:
        print("No samples in this window.")
        return
    print("Hour UTC           Samples   CPU avg/max   RAM avg/max")
    for hour, count, *values in buckets:
        cpu_avg, cpu_max, ram_avg, ram_max = [
            f"{value:.2f}%" if value is not None else "--" for value in values
        ]
        print(f"{hour}:00  {count:>7}   {cpu_avg}/{cpu_max}   {ram_avg}/{ram_max}")
    if peaks:
        print("Peak disk usage")
        for mount, percent in sorted(peaks.items()):
            print(f"  {mount}: {percent}%")


def send_stateful_alert(path, recipient, cooldown, stream):
    check_regular_file(path)
    _, *fields = read_fields(stream)
    observed = dict(zip(fields[::2], fields[1::2]))
    now = int(time.time())
    with sqlite3.connect(path, timeout=20) as connection:
        # Keep concurrent reports from sending the same transition.
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS active_alerts (
                recipient TEXT NOT NULL, metric TEXT NOT NULL, sent_at INTEGER NOT NULL,
                PRIMARY KEY (recipient, metric)
            )
        """)
        previous = dict(connection.execute(
            "SELECT metric, sent_at FROM active_alerts WHERE recipient = ?", (recipient,),
        ))
        due = {
            metric: text for metric, text in observed.items()
            if text and (metric not in previous or now - previous[metric] >= cooldown)
        }
        recovered = [metric for metric, text in observed.items() if not text and metric in previous]
        messages = [*due.values(), *(f"{metric} has returned within its limit." for metric in recovered)]
        if not messages:
            return "cooldown" if any(observed.values()) else "not_needed"
        subprocess.run(
            ["mail", "-s", "SysTrack resource alert", recipient],
            input="\n".join(messages) + "\n", text=True, stdout=sys.stderr,
            timeout=15, check=True,
        )
        connection.executemany(
            "INSERT OR REPLACE INTO active_alerts VALUES (?, ?, ?)",
            [(recipient, metric, now) for metric in due],
        )
        connection.executemany(
            "DELETE FROM active_alerts WHERE recipient = ? AND metric = ?",
            [(recipient, metric) for metric in recovered],
        )
    return "accepted"


def escape_label(value):
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def write_prometheus(path, snapshot):
    check_regular_file(path)
    metrics = snapshot["metrics"]
    timestamp = int(datetime.fromisoformat(snapshot["timestamp"].replace("Z", "+00:00")).timestamp())
    gauges = (
        ("last_report_timestamp_seconds", "Start time of the last SysTrack report.", [("", timestamp)]),
        ("report_duration_seconds", "Time spent collecting and logging the last report.", [("", snapshot["duration_seconds"])]),
        ("report_success", "Whether the last report completed with exit status zero.", [("", int(snapshot["exit_code"] == 0))]),
        ("cpu_usage_percent", "Busy share of CPU time.", [("", metrics["cpu_percent"])]),
        ("ram_usage_percent", "Used share of memory.", [("", metrics["ram_percent"])]),
        ("disk_usage_percent", "Used share of a local filesystem.", [
            ('{mount="' + escape_label(disk["mount"]) + '"}', disk["usage_percent"])
            for disk in metrics["disks"]
        ]),
    )
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".systrack-", delete=False,
        ) as output:
            temporary = Path(output.name)
            for key, help_text, values in gauges:
                name = "systrack_" + key
                output.write(f"# HELP {name} {help_text}\n# TYPE {name} gauge\n")
                for labels, value in values:
                    if value is not None:
                        output.write(f"{name}{labels} {value}\n")
        temporary.chmod(0o644)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    os.umask(0o077)
    action, *arguments = sys.argv[1:]
    try:
        if action == "support" and len(arguments) == 2:
            from systrack_support import save_support
            output, log = arguments
            save_support(Path(output), Path(log), sys.stdin.buffer)
            print("Redacted support report saved.")
            return 0
        if action == "cgroup" and not arguments:
            from systrack_cgroup import collect_current
            print(collect_current())
            return 0
        if action == "alerts" and len(arguments) == 3:
            file, recipient, cooldown = arguments
            print(send_stateful_alert(Path(file), recipient, int(cooldown), sys.stdin.buffer))
            return 0
        if action == "history" and len(arguments) == 1:
            show_history(Path(arguments[0]))
            return 0
        if action != "report" or len(arguments) != 2:
            sys.exit("Unknown SysTrack data action")
        file, prometheus_file = arguments
        snapshot = read_snapshot(sys.stdin.buffer)
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
        sys.exit(f"SysTrack data: {error}")

    status = 0
    if file:
        try:
            save_history(Path(file), snapshot)
            snapshot["history_written"] = True
        except (OSError, sqlite3.Error) as error:
            print(f"SysTrack history: {error}", file=sys.stderr)
            snapshot["history_written"] = False
            snapshot["exit_code"] = status = 1
    if prometheus_file:
        try:
            write_prometheus(Path(prometheus_file), snapshot)
            snapshot["prometheus_written"] = True
        except OSError as error:
            print(f"SysTrack Prometheus export: {error}", file=sys.stderr)
            snapshot["prometheus_written"] = False
            snapshot["exit_code"] = status = 1
    print(json.dumps(snapshot, separators=(",", ":")))
    return status


if __name__ == "__main__":
    sys.exit(main())
