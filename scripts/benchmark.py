"""Measure SysTrack with an isolated log and seeded history."""

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import resource
import sqlite3
import statistics
import subprocess
from tempfile import TemporaryDirectory
import time


ROOT = Path(__file__).resolve().parents[1]
LOG_BYTES = 9 * 1024 * 1024


def seed_history(database, rows):
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with sqlite3.connect(database) as connection:
        connection.execute("""CREATE TABLE snapshots (
            id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL,
            cpu REAL, ram REAL, report TEXT NOT NULL
        )""")
        connection.executemany(
            "INSERT INTO snapshots(timestamp, cpu, ram, report) VALUES (?, ?, ?, ?)",
            ((timestamp, 25.0, 35.0, '{"metrics":{"disks":[]}}') for _ in range(rows)),
        )


def series(directory, runs, *options):
    log = directory / "report.log"
    with log.open("wb") as output:
        output.seek(LOG_BYTES - 2)
        output.write(b"\n\n")
    timings = []
    for _ in range(runs):
        before = time.perf_counter()
        subprocess.run(
            [str(ROOT / "SysTrack.sh"), "--no-config", "--log", str(log), *options],
            stdout=subprocess.DEVNULL, check=True, timeout=45,
        )
        timings.append(time.perf_counter() - before)
    return {
        "runs": runs,
        "median_seconds": round(statistics.median(timings), 3),
        "p95_seconds": round(sorted(timings)[math.ceil(runs * 0.95) - 1], 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--seed-rows", type=int, default=10_000)
    args = parser.parse_args()
    if args.runs < 1 or args.seed_rows < 0:
        parser.error("use at least one run and a non-negative seed row count")

    os.umask(0o077)
    with TemporaryDirectory(prefix="systrack-bench-") as directory:
        root = Path(directory)
        database = root / "history.db"
        seed_history(database, args.seed_rows)
        results = {
            "architecture": os.uname().machine,
            "starting_log_bytes": LOG_BYTES,
            "starting_history_rows": args.seed_rows,
            "text": series(root, args.runs),
            "json_with_history": series(
                root, args.runs, "--format", "json", "--history-db", str(database)
            ),
            "peak_child_rss_kib": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
        }
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
