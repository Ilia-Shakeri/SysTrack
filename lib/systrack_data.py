"""Structured reports for SysTrack's Bash collectors."""

import json
import sys


def read_snapshot(stream):
    fields = stream.read().decode("utf-8", errors="replace").split("\0")[:-1]
    (
        timestamp, cpu, ram, disks, disk_complete, network_state, interface, rx, tx,
        uptime, cpu_limit, ram_limit, disk_limit, mail, log_written, exit_code, *alerts
    ) = fields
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


if __name__ == "__main__":
    if sys.argv[1:] != ["report"]:
        sys.exit("Unknown SysTrack data action")
    try:
        print(json.dumps(read_snapshot(sys.stdin.buffer), separators=(",", ":")))
    except (OSError, ValueError) as error:
        sys.exit(f"SysTrack data: {error}")
