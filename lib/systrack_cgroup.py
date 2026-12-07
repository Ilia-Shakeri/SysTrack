"""Read the limits visible to a process in a cgroup v2 hierarchy."""

import os
from pathlib import Path, PurePosixPath
import re
import time


def mount_path(value):
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), value)


def locate_cgroup(membership, mountinfo):
    entry = next((line[3:] for line in membership.splitlines() if line.startswith("0::")), "")
    group = PurePosixPath(entry)
    if not group.is_absolute() or ".." in group.parts:
        raise ValueError("No usable cgroup v2 membership")
    candidates = []
    for line in mountinfo.splitlines():
        before, _, after = line.partition(" - ")
        if not after.startswith("cgroup2 "):
            continue
        fields = before.split()
        if len(fields) < 5:
            continue
        root = PurePosixPath(mount_path(fields[3]))
        if group.is_relative_to(root):
            mount = Path(mount_path(fields[4]))
            candidates.append((len(root.parts), mount, mount / group.relative_to(root)))
    if not candidates:
        raise ValueError("No visible cgroup v2 mount")
    _, mount, location = max(candidates, key=lambda candidate: candidate[0])
    return location, mount


def ancestry(group, mount):
    while True:
        yield group
        if group == mount:
            break
        group = group.parent


def cpuset_size(value):
    total = 0
    for item in value.split(",") if value else ():
        first, separator, last = item.partition("-")
        start = int(first)
        end = int(last) if separator else start
        if not 0 <= start <= end:
            raise ValueError("Invalid cgroup cpuset")
        total += end - start + 1
    return total


def cpu_capacity(group, mount):
    limit = len(os.sched_getaffinity(0))
    cpuset = group / "cpuset.cpus.effective"
    if cpuset.is_file():
        count = cpuset_size(cpuset.read_text().strip())
        if count:
            limit = min(limit, count)
    for parent in ancestry(group, mount):
        quota_file = parent / "cpu.max"
        if quota_file.is_file():
            quota, interval = quota_file.read_text().split()
            if quota != "max":
                limit = min(limit, int(quota) / int(interval))
    return limit


def memory_usage(group, mount):
    limits = []
    for parent in ancestry(group, mount):
        limit_file = parent / "memory.max"
        if limit_file.is_file():
            value = limit_file.read_text().strip()
            if value != "max":
                limits.append(int(value))
    if not limits or min(limits) <= 0:
        return None
    used = int((group / "memory.current").read_text())
    return 100 * used / min(limits)


def cpu_counter(group):
    for line in (group / "cpu.stat").read_text().splitlines():
        key, _, value = line.partition(" ")
        if key == "usage_usec":
            return int(value)
    raise ValueError("Missing cgroup CPU counter")


def cpu_usage(group, mount, sleep=time.sleep, clock=time.monotonic):
    capacity = cpu_capacity(group, mount)
    if capacity <= 0:
        return None
    started = clock()
    before = cpu_counter(group)
    sleep(1)
    after = cpu_counter(group)
    elapsed = clock() - started
    if elapsed <= 0 or after < before:
        return None
    return 100 * (after - before) / 1_000_000 / elapsed / capacity


def collect_current():
    group, mount = locate_cgroup(Path("/proc/self/cgroup").read_text(), Path("/proc/self/mountinfo").read_text())
    values = []
    for collect in (cpu_usage, memory_usage):
        try:
            value = collect(group, mount)
            values.append(f"{value:.2f}" if value is not None else "")
        except (OSError, ValueError, ZeroDivisionError):
            values.append("")
    return "|".join(values)
