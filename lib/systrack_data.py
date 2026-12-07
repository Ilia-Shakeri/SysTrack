"""Structured reports for SysTrack's Bash collectors."""

import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import time


def read_fields(stream):
    return stream.read().decode("utf-8", errors="replace").split("\0")[:-1]


def read_snapshot(stream):
    (
        timestamp, cpu, ram, disks, disk_complete, network_state, interface, rx, tx,
        uptime, cpu_limit, ram_limit, disk_limit, mail, log_written, exit_code, *alerts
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


def check_database(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISREG(mode):
        raise OSError(f"SQLite path must be a regular file: {path}")


def save_history(path, snapshot):
    check_database(path)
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
    check_database(path)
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
    check_database(path)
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


def main():
    os.umask(0o077)
    action, *arguments = sys.argv[1:]
    try:
        if action == "alerts" and len(arguments) == 3:
            file, recipient, cooldown = arguments
            print(send_stateful_alert(Path(file), recipient, int(cooldown), sys.stdin.buffer))
            return 0
        if action not in ("report", "history") or len(arguments) != 1:
            sys.exit("Unknown SysTrack data action")
        (file,) = arguments
        if action == "history":
            show_history(Path(file))
            return 0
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
    print(json.dumps(snapshot, separators=(",", ":")))
    return status


if __name__ == "__main__":
    sys.exit(main())
