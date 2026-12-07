# SysTrack engineering notes

SysTrack runs one report per invocation. Its [Bash entry point](https://github.com/Ilia-Shakeri/SysTrack/blob/main/SysTrack.sh) validates options, collects Linux metrics, checks thresholds, hands off alerts, and writes the report to the log and terminal. The same entry point handles explicit cron setup and removal.

## Metric sources

| Metric | Source | Reported value |
| --- | --- | --- |
| CPU | Two `/proc/stat` samples, one second apart | Busy share of aggregate CPU time. Idle and iowait count as idle. |
| Memory | `/proc/meminfo` | Share of total memory outside `MemAvailable`. |
| Disk | GNU `df` in local-filesystem mode | Used and total KiB and usage percent per mount. Includes readable rows if another mount fails. |
| Network | Default routes from `ip` and counters under `/sys/class/net` | Cumulative received and sent MiB on the first usable default interface. IPv4 takes precedence when available. |
| Uptime | `/proc/uptime` | Elapsed days, hours, minutes, and seconds. |

Disk reporting skips tmpfs, devtmpfs, squashfs, and iso9660. A system with no default network interface reports that state. Invalid or missing readings are marked in the report and produce a nonzero exit.

## Reliability choices

- **Independent alerts.** A report keeps readings from other metrics when one fails. A disk can trigger an alert on its own. The report distinguishes a missing mail tool, a failed handoff, and successful acceptance by the local mail command.
- **Locked rotation.** A separate lock file stays in place while the log rotates, so concurrent processes synchronize on the same file. Retention bounds the number of managed backups. Log file and backup paths must be regular files.
- **Bounded failures.** Disk and route tools get five and two seconds per call. Mail gets fifteen seconds. A failed append rolls back to its starting size when the filesystem permits it. After an interrupted write, the next report starts on its own record boundary.
- **Repeatable scheduling.** Install replaces the marked cron entry while preserving unrelated jobs. Cron gets absolute paths and a standard system command path. Install and removal serialize against other SysTrack updates. Manual crontab edits should happen between managed updates.

## Verification

The [local test suite](https://github.com/Ilia-Shakeri/SysTrack/blob/main/tests/test_systrack.py) covers live Linux metrics, malformed and partial inputs, thresholds, mail failures, simultaneous log writes, archive retention, and scheduler errors. In a source checkout, run the suite and ShellCheck with `bash tests/check.sh`.

The [daemon test](https://github.com/Ilia-Shakeri/SysTrack/blob/main/tests/cron-live.sh) creates a temporary user on the Ubuntu runner, installs the job twice, shortens the schedule for the test, waits for the report, and verifies that removal preserves the user's unrelated job. See the [GitHub Actions workflow](https://github.com/Ilia-Shakeri/SysTrack/actions/workflows/checks.yml).

The compatibility matrix runs the Linux suite and Debian package lifecycle on Debian 13 and Ubuntu 24.04, each on native x86-64 and ARM64 runners. The Ubuntu host job also checks the cron daemon and Prometheus rules.

## Package provenance

Tagged releases publish a checksum and a Sigstore bundle alongside the Debian package. The release workflow verifies the signature, source commit, tag, and signing workflow before uploading the files. Changes to the release workflow run the same verification on a test package and skip the public release step.

Verify a downloaded package and its adjacent bundle with the GitHub CLI.

```bash
package=systrack_1.1.0_all.deb
gh attestation verify "$package" --bundle "$package.bundle.jsonl" \
    --repo Ilia-Shakeri/SysTrack \
    --signer-workflow Ilia-Shakeri/SysTrack/.github/workflows/release.yml \
    --source-ref refs/tags/v1.1.0
```

[Attestation verification reference](https://cli.github.com/manual/gh_attestation_verify)

The [SMTP test](https://github.com/Ilia-Shakeri/SysTrack/blob/main/tests/test_smtp.py) runs SysTrack through a test mail adapter and delivers the resulting message to an inbox bound to loopback. It checks the envelope recipient, subject, and disk alert body. External mail providers and abrupt disk failure during an append remain unverified.

[Return to the README](../README.md) · [Upgrade history](ROADMAP.md)

## JSON report format

`--format json` writes one object with `schema_version` equal to 1, a UTC `timestamp`, `metrics`, `thresholds_percent`, `alerts`, `mail_status`, `log_written`, and `exit_code`.

Metric names include their units. CPU and RAM use percent, disks use KiB and percent, cumulative network counters use bytes, and uptime uses seconds. Missing numeric readings are `null`. A partial disk read keeps valid rows and sets `disk_complete` to false. The network status is `ok`, `no_default_interface`, or `unavailable`.
