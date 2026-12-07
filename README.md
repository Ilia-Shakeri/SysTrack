# SysTrack

SysTrack prints a Linux resource report and appends it to a log. It can hand off alerts to a local mail command.

## Requirements

Run on Linux with Bash, GNU coreutils, awk, iproute2, util-linux (`flock`), and readable procfs and sysfs. Email alerts need a configured `mail` command that accepts `-s` for the subject.

## Run

```bash
git clone https://github.com/Ilia-Shakeri/SysTrack.git
cd SysTrack
./SysTrack.sh
```

The default log is `~/SysTrack.log`. Use explicit options for email, limits, and a different log file.

```bash
./SysTrack.sh --email ops@example.org --cpu-limit 85 --ram-limit 90 --disk-limit 85.5
./SysTrack.sh --log "$HOME/reports/SysTrack.log"
./SysTrack.sh --help
```

Create the parent directory first when using a custom log path. CPU usage uses a one-second sample. RAM usage is based on available memory. Disk usage is per local filesystem and skips tmpfs, devtmpfs, squashfs, and iso9660. If a disk read partly fails, the report includes the measurements it could read. Network values are cumulative MiB on the first usable default interface, preferring IPv4. A system with no default interface reports that state.

CPU, RAM, and disk limits default to 80%. An alert triggers when the displayed usage exceeds its limit. Local mail acceptance means the mail command returned success. A missing mail command is recorded in the report. Check your mail system for delivery evidence.

| Exit | Meaning |
| --- | --- |
| 0 | Requested action completed |
| 1 | Metric, dependency, or log failure |
| 2 | Invalid arguments |
| 3 | Mail handoff failed or mail command missing |
| 4 | Cron setup or update failed |

If metrics or logging fail along with mail, the report exits with code 1 and includes the mail status.

## Schedule

On Debian or Ubuntu, use a running `cron` service and the current user's `crontab` command. Install the job explicitly. It runs at midnight and noon in the cron daemon's timezone.

```bash
./SysTrack.sh --install-cron --email ops@example.org --disk-limit 85
crontab -l
./SysTrack.sh --remove-cron
```

Omit `--email` to schedule reports without email. Scheduled jobs find their tools in standard system directories such as `/usr/bin` and `/usr/local/bin`. Installation checks those paths and saves the settings in one marked entry at the top of the crontab, where the job uses the daemon's default shell. Run the install command again to update settings or after moving the script. Removal deletes that marked entry. Normal report runs leave the crontab alone. Let an install or removal finish before editing the same crontab by hand.

When upgrading from the original script, use `crontab -e` to remove any old unmarked lines you recognize, such as `0 */12 * * * /home/yourname/SysTrack.sh`. The managed installer preserves unmarked entries.

## Logs

SysTrack rotates the active log before a report would grow it past 10 MiB. It keeps three backups, with `.1` as the newest. Backups from older versions with a timestamp and `.bak` stay in place.

Use a log directory you control. The log and its backups must be regular files. SysTrack serializes writes and rotation using the adjacent `.lock` file. Keep that file in place during runs. New log files use owner-only permissions.

## Checks

Run `bash tests/check.sh` on Linux with Python 3 and ShellCheck. Tests use isolated paths, fake mail, and a fake crontab for updates. With Debian or Ubuntu's `crontab` installed, the suite also dry-runs the generated schedule. The report test uses live Linux metrics. CI also installs, runs, and removes the scheduled job under a temporary user on its Ubuntu runner.

See [the upgrade roadmap](docs/ROADMAP.md) for checkpoints and test results.
