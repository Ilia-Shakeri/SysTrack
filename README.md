<p align="center">
  <img src="assets/systrack.svg" width="108" height="108" alt="">
</p>
<h1 align="center">SysTrack</h1>
<p align="center">Linux resource monitoring from a single Bash script.</p>
<p align="center">
  <a href="https://github.com/Ilia-Shakeri/SysTrack/actions/workflows/checks.yml"><img src="https://github.com/Ilia-Shakeri/SysTrack/actions/workflows/checks.yml/badge.svg?branch=main" alt="GitHub Actions checks for the main branch"></a>
</p>

SysTrack measures CPU, memory, disk usage, network traffic, and uptime. Each run prints one report and saves it to a rotating log. Add thresholds, email alerts, or a twice-daily cron job as needed. Normal runs need no setup beyond the Linux tools listed below.

![SysTrack Whiptail menu with actions for reports, settings, and cron](assets/terminal-menu.png)

## Quick start

Use Linux with Bash, GNU coreutils, awk, iproute2 (`ip`), util-linux (`flock`), and readable `/proc` and `/sys`.

```bash
git clone https://github.com/Ilia-Shakeri/SysTrack.git
cd SysTrack
./SysTrack.sh
```

Reports go to the terminal and `~/SysTrack.log`.

On Debian or Ubuntu, grab the `.deb` and its SHA-256 checksum from the [latest release](https://github.com/Ilia-Shakeri/SysTrack/releases/latest). In the download folder, verify the checksum and install the package.

```bash
sha256sum --check systrack_1.1.0_all.deb.sha256
sudo apt install ./systrack_1.1.0_all.deb
systrack --version
systrack
```

Use the filenames for the version you downloaded. Package installation makes the `systrack` command and systemd user units available. Enable a scheduler separately.

For an interactive terminal menu, install Whiptail and run `./SysTrack.sh --menu`. The menu can run reports, open the latest report, edit and save settings, and manage the same cron job as the CLI.

<details>
<summary>View a live resource report</summary>

![SysTrack report viewer showing CPU, RAM, disk usage, network status, and uptime](assets/resource-report.png)

Both screenshots show SysTrack running in a disposable Ubuntu container with networking disabled.

</details>

## Configure a run

Run `./SysTrack.sh --doctor` to check the saved settings, log access, last recorded timestamp, and scheduler state without writing a report or sending mail. It displays status without echoing paths or mail addresses.

Run `./SysTrack.sh --support-report "$HOME/systrack-support.json"` to save a private JSON diagnostics file. It contains a fixed set of status fields, UTC timestamps, and up to twelve recent error summaries. Raw log lines, mail addresses, hostnames, and paths stay out of the export. Choose a new destination for each export.

```bash
mkdir -p "$HOME/reports"
./SysTrack.sh --log "$HOME/reports/SysTrack.log" --cpu-limit 85 --ram-limit 90 --disk-limit 85.5
./SysTrack.sh --help
```

| Option | Effect |
| --- | --- |
| `--cpu-limit PERCENT` | Set the CPU alert threshold. Default 80. |
| `--ram-limit PERCENT` | Set the memory alert threshold. Default 80. |
| `--disk-limit PERCENT` | Set the alert threshold for each local filesystem. Default 80. |
| `--log FILE` | Choose the report log. Its parent directory must exist. |
| `--email ADDRESS` | Hand off threshold alerts to a configured local `mail` command. |

Thresholds accept 0 to 100 with up to two decimal places. An alert fires when the reported value exceeds its limit.

### Save settings

SysTrack reads `$XDG_CONFIG_HOME/systrack/config`, with `~/.config/systrack/config` as the default location. Use `--config FILE` for another file or `--no-config` to skip it. CLI flags override the file. Values are literal, and lines starting with `#` are comments.

```ini
cpu-limit=85
ram-limit=90
disk-limit=85.5
email=
```

The optional `log` setting accepts a path. Use an absolute path to share a config across working directories. Use `--email ''` to disable a saved recipient for one run. Cron setup saves the resolved options when installed.

### Email alerts

```bash
./SysTrack.sh --email ops@example.org --disk-limit 85
```

Replace the example address and configure a local `mail` command that supports `-s`. The script records whether that command accepts the alert. Inbox delivery depends on your mail system.

To suppress repeat mail and get one recovery notice per metric, supply a SQLite state file and an optional cooldown in seconds. The default is 3600 seconds. A failed reading keeps the prior alert state, and a failed mail handoff can be retried on the next run. Use the same recipient and state path with cron.

```bash
./SysTrack.sh --email ops@example.org --alert-state "$HOME/SysTrack-alerts.db" --alert-cooldown 1800
```

### Schedule a report

On Debian or Ubuntu with a running cron service, install the job for your user.

```bash
./SysTrack.sh --install-cron --disk-limit 85
crontab -l
```

The job runs at midnight and noon in the daemon's timezone. It keeps one marked entry with absolute paths and uses standard system directories to find its tools. Run install again to update options or after moving the script. Use `./SysTrack.sh --remove-cron` to remove it.

If you ran the original version, review `crontab -l` for old unmarked jobs. Remove old lines you recognize with `crontab -e` after any managed update finishes. The installer preserves unmarked jobs.

### systemd user timer

On a Linux host with a running systemd user manager, install the user units from a checkout.

```bash
mkdir -p "$HOME/.local/bin" "$HOME/.config/systemd/user"
ln -s "$PWD/SysTrack.sh" "$HOME/.local/bin/systrack"
install -m 0644 systemd/systrack.{service,timer} "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now systrack.timer
systemctl --user list-timers systrack.timer
```

The timer is set for midnight and noon and catches a missed calendar run when activated again. The service reads your saved settings. Use one scheduler per log. Stop the timer with `systemctl --user disable --now systrack.timer`. Run `bash tests/systemd-live.sh` on a host with a user manager to test a temporary timer.

For a Debian package installation, run `systemctl --user daemon-reload` followed by `systemctl --user enable --now systrack.timer`.

### Logs

Use a log directory you control. SysTrack locks writes, rotates the active log before it grows past 10 MiB, and keeps the three newest backups as `.1`, `.2`, and `.3`. It preserves older timestamped `.bak` files. New logs are owner-only. Keep the adjacent `.lock` file in place during runs.

## JSON output

Use `./SysTrack.sh --format json` for tools that read structured output. This mode needs Python 3.9 or newer. It prints one versioned JSON object to stdout and keeps the regular text log. See the [report format](docs/ENGINEERING.md#json-report-format) for field details.

Inside a container, use `./SysTrack.sh --scope cgroup --format json` to measure CPU and RAM against visible cgroup v2 limits. A missing or unlimited memory limit yields an unavailable RAM reading. The report identifies the scope in `resource_scope`. Use separate log, history, and alert state files when tracking different scopes. [cgroup v2 reference](https://docs.kernel.org/admin-guide/cgroup-v2.html)

## Metric history

```bash
./SysTrack.sh --history-db "$HOME/SysTrack.db"
./SysTrack.sh --history --history-db "$HOME/SysTrack.db"
```

History uses Python's SQLite support. It shows hourly CPU and RAM averages and peaks, plus peak usage per mount, for the last 24 hours in UTC. Each successful database write prunes samples older than 30 days. Add `--history-db` to cron installation to collect scheduled samples. Use a database path in a directory you control.

## Prometheus and Grafana

Write a `.prom` file to the directory configured for the [Node Exporter textfile collector](https://github.com/prometheus/node_exporter#textfile-collector).

```bash
./SysTrack.sh --prometheus-file "$HOME/node-exporter/systrack.prom"
```

Create the directory first and give the exporter read access. SysTrack replaces the file atomically. It includes report age inputs, duration, health, CPU, RAM, and disk usage. Missing readings yield no sample for that metric. Import the [SysTrack dashboard](observability/grafana-dashboard.json) in Grafana and pick the Prometheus data source that scrapes your Node Exporter. [Grafana import guide](https://grafana.com/docs/grafana/latest/visualizations/dashboards/build-dashboards/import-dashboards/)

Load the [alert rules](observability/alerts.yml) in Prometheus and name the Node Exporter scrape job `systrack` for the missing-report rule. The stale threshold is twelve hours and thirty minutes for twice-daily jobs. Adjust it for a different schedule. Run `bash tests/prometheus-check.sh` in a source checkout to test firing and recovery with promtool. [Rule test reference](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)

The [local lab](docs/LAB.md) starts SysTrack, Grafana, Prometheus, and a local mail inbox from a source checkout. Trigger an alert and watch the recovery arrive without changing your host settings.

![Actual Grafana lab showing report age, duration, health, CPU, RAM, and disk metrics](assets/grafana-lab.png)

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Requested action completed |
| 1 | Metric, dependency, or log failure |
| 2 | Invalid arguments |
| 3 | Mail command missing or handoff failed |
| 4 | Cron setup or update failed |

Partial reports keep available readings. If collection or logging fails alongside mail, exit code 1 takes precedence and the report shows the mail status.

## How it was built and tested

SysTrack started as an early programming project. Its next iteration focused on unattended runs, reliable alerts, and safe updates to logs and cron. The [engineering notes](docs/ENGINEERING.md) explain those choices. The [upgrade roadmap](docs/ROADMAP.md) records the work and acceptance checks.

Run the checks from a source checkout.

```bash
bash tests/check.sh
```

The local suite needs Python 3 and ShellCheck. It covers live Linux reporting, failure paths, concurrent log writes, and schedule generation. [GitHub Actions](https://github.com/Ilia-Shakeri/SysTrack/actions/workflows/checks.yml) also installs, runs, and removes a job with a real cron daemon on Ubuntu.

The [case study](docs/CASE-STUDY.md) shows how a disk timeout turned a stuck run into a partial report with a clear failure status. The [benchmark](docs/BENCHMARK.md) records p95 time and peak memory for routine reports. The [package verification guide](docs/ENGINEERING.md#package-provenance) shows how to verify the signed build.

## License

[MIT](LICENSE) · Ilia Shakeri
