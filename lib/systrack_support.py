"""Build a shareable diagnostic report from allowlisted categories."""

import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


STAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
CHECKS = {
    "Settings": ("settings", {"defaults", "loaded"}),
    "Log destination": ("log_destination", {"ready", "blocked"}),
    "Mail": ("mail", {"disabled", "tool found; delivery unchecked", "required tool missing"}),
    "Managed cron": ("cron", {"absent", "present", "unknown"}),
    "User timer": ("user_timer", {"active", "inactive", "failed", "activating", "deactivating", "unknown"}),
}
EVENTS = {
    "CPU Usage: Unavailable": "cpu_unavailable",
    "RAM Usage: Unavailable": "ram_unavailable",
    "  Some filesystem usage is unavailable.": "disk_incomplete",
    "Network Usage: Unavailable": "network_unavailable",
    "Uptime: Unavailable": "uptime_unavailable",
    "Alert mail unavailable: required mail command missing.": "mail_unavailable",
    "Alert mail handoff failed.": "mail_failure",
    "Stateful alert handoff failed.": "mail_failure",
}


def health_checks(stream):
    checks = {}
    for line in stream.read().decode("utf-8", errors="replace").splitlines():
        name, _, value = line.partition(": ")
        if name in CHECKS:
            key, allowed = CHECKS[name]
            if value in allowed:
                checks[key] = value
        elif name == "Last report in log" and (value == "none" or re.fullmatch(STAMP, value)):
            checks["last_report"] = None if value == "none" else value
        elif name == "Schedule conflict" and value == "cron and user timer both active":
            checks["schedule_conflict"] = True
    return checks


def recent_errors(path):
    if not path.is_file() or path.is_symlink():
        return []
    try:
        with path.open("rb") as log:
            log.seek(max(0, os.fstat(log.fileno()).st_size - 256 * 1024))
            lines = log.read(256 * 1024).decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    reports = []
    report = None
    for line in lines:
        header = re.fullmatch(f"SysTrack report ({STAMP})", line)
        if header:
            report = {"timestamp": header[1], "events": []}
            reports.append(report)
        elif report is not None and line in EVENTS and EVENTS[line] not in report["events"]:
            report["events"].append(EVENTS[line])
    return [report for report in reports if report["events"]][-12:]


def save_support(output, log, stream):
    report = {
        "schema_version": 1,
        "checks": health_checks(stream),
        "recent_errors": recent_errors(log),
    }
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent,
                                prefix=".systrack-support-", delete=False) as file:
            temporary = Path(file.name)
            json.dump(report, file, indent=2)
            file.write("\n")
        os.link(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
