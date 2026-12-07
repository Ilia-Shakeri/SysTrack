# SysTrack
A Bash script for monitoring system resources and sending alerts.

## Overview
SysTrack is a Bash script designed for monitoring system resources such as CPU, RAM, Disk, and Network usage. It sends email alerts when resource usage exceeds specified limits and logs the data for future reference. The script is designed to run periodically, making it suitable for long-term system monitoring.

## Features
- **Email Validation**: Prompts the user for an email address and validates the format.
- **Resource Monitoring**: Calculates and logs CPU, RAM, Disk, and Network usage.
- **Alert Notifications**: Sends email alerts when resource usage exceeds predefined limits.
- **Log Rotation**: Automatically rotates log files when they exceed 10MB to prevent excessive disk usage.
- **Scheduled Execution**: Sets up a cron job to run the script every 12 hours.

## Requirements

Run on Linux with Bash, GNU coreutils, procps (`top`, `free`, `uptime`), iproute2 (`ip`), `bc`, a configured `mail` command, and `crontab`.

## Installation

```bash
git clone https://github.com/Ilia-Shakeri/SysTrack.git
cd SysTrack
./SysTrack.sh
```

The current script prompts for email, writes `~/SysTrack.log`, and adds a cron entry on each run. Use `bash tests/check.sh` for a syntax check that leaves your log and crontab alone.

See [the upgrade roadmap](docs/ROADMAP.md) for planned changes and test results.
