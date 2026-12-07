# SysTrack upgrade history

SysTrack grew from an early Bash script into an unattended Linux resource monitor. This page records the original audit, the upgrade plan, and the tests used to close each step. See the [README](../README.md) for current usage and the [engineering notes](ENGINEERING.md) for design details.

## Original audit

| Original issue | Upgrade |
| --- | --- |
| Email prompt looped at EOF and scheduled runs could hang. | A plain run is noninteractive, with email enabled by an explicit option. |
| Resource parsing relied on loosely matched text fields. | The collectors read structured Linux sources and flag invalid readings. |
| Disk alerts were lost in a pipeline and failed mail appeared successful. | Alerts survive disk collection, and the report records the local mail command's result. |
| Log rotation could race and backups accumulated. | A shared lock serializes rotation and writes, and retention is bounded. |
| Each run added a cron entry and could point at the wrong path. | Explicit install and removal manage one entry with absolute paths. |
| Setup instructions were incomplete and updates had no automated checks. | The README covers setup and the Linux workflow runs lint, tests, and real cron. |

## Steps and acceptance checks

| Step | Work | Acceptance checks |
| --- | --- | --- |
| 0. Review and map | Inspect all tracked files, note defects, record the supported scope and checkpoints. | Syntax check the current script and verify the remote starting point. |
| 1. Test foundation | Make the script executable with LF endings, add Linux checks, and repair setup docs. | Run the same checks locally and in CI. Confirm the executable bit and line endings. |
| 2. Reports and alerts | Use stable Linux metric sources, add noninteractive options, report collection failures, and fix alert generation and handoff. | Exercise metric fixtures, exact thresholds, disk alerts, failed dependencies, mail exit codes, and a live Linux run. |
| 3. Log reliability | Lock append and rotation, cap backups, and preserve the default log and existing backups. | Exercise rollover, backup retention, concurrent writes, and write failures. |
| 4. Cron management | Make installation and removal explicit and repeatable. Preserve other entries and handle paths safely. | Exercise install, reinstall, removal, existing jobs, paths with special characters, and scheduler failures. |
| 5. Final review | Review all code and docs, run the full suite, score the result, and fix any remaining gaps. | Verify the pushed revision and CI. Record what was exercised locally, what ran in CI, and any external integration still unverified. |

Each step had a test, documentation, commit, and push checkpoint. Once CI was available, the remote workflow also had to pass before the next step.

## Scorecard

| Area | Points |
| --- | ---: |
| Metric accuracy and failure handling | 30 |
| CLI and alert behavior | 20 |
| Log integrity and retention | 15 |
| Scheduling and migration | 15 |
| Tests, CI, and documentation | 20 |

The review deducted points for gaps in verification and required passing automated checks and live Linux output to score above 95. It tracked real cron execution and external mail delivery separately.

## Checkpoints

- Step 0. The committed Bash script passed `bash -n`. The remote `main` matched the local baseline `991e0db`.
- Step 1. `bash tests/check.sh` passed on Ubuntu 24.04. Git reported LF endings for the launcher. The `Linux checks` workflow runs the same gate on pushes and pull requests.
- Step 2. Bash syntax, ShellCheck, and seven tests passed on Ubuntu 24.04. Coverage includes a live report, disk-only mail, threshold equality, malformed metrics, IPv6 fallback, and mail failure.
- Step 3. The Linux gate passed ten tests, including the 10 MiB boundary, backup order, legacy backups, 12 concurrent writers, lock failure, and invalid log paths.
- Step 4. The Linux gate passed fourteen tests. Ubuntu's `crontab -n` accepted the generated line. The suite also ran that command without a terminal and verified idempotent install, removal, unmarked entries, invalid paths, and scheduler errors.
- Step 5, first review. **88/100 (8.8/10)**. The fixes keep usable disk rows after a partial read, recover IPv6 routing when the IPv4 route has no device, keep reports available without mail, and place the managed cron job before existing shell settings. Sixteen local tests passed. CI adds a daemon run under a temporary user, with a change to the schedule frequency for the test.
- Step 5, second review. **94/100 (9.4/10)** after the [first successful cron daemon run](https://github.com/Ilia-Shakeri/SysTrack/actions/runs/47774581123). The installer could still see mail tools only found in an interactive shell. The final fix checks the job's own command path during install. Seventeen local tests passed, including the new path regression and direct launcher execution.

## Final review

The reliability upgrade scored **96/100 (9.6/10)** for the documented Linux and Debian/Ubuntu cron scope. The [final upgrade run on GitHub Actions](https://github.com/Ilia-Shakeri/SysTrack/actions/runs/47774855085) passed the Linux suite and real cron test for `de70b46`.

| Area | Score | Evidence and gaps |
| --- | ---: | --- |
| Metric accuracy and failure handling | 30/30 | Live Linux snapshots and fixtures cover invalid readings, partial disk results, and network fallback. |
| CLI and alert behavior | 18/20 | Tests cover direct execution, option validation, disk-only alerts, exact limits, and failed or missing mail tools. Delivery to a real inbox remains unverified. |
| Log integrity and retention | 14/15 | Tests cover the size boundary, archive order, concurrent rotation, and blocked writes. Abrupt disk failure during an append remains untested. |
| Scheduling and migration | 14/15 | The daemon integration exercises install, repeat install, report creation, and removal with an unrelated job present. Hand edits made during a managed update can still race. |
| Tests, CI, and documentation | 20/20 | Linux CI runs syntax checks, ShellCheck, the test suite, and the daemon integration. The README covers setup, upgrades, and exit codes. |

## Documentation refresh

The README now includes the SysTrack mark, an example from a live Linux run, and a quick start. The engineering notes explain the metric sources and reliability decisions. Verification covered all local document links, light and dark README previews, and the seventeen-test Linux suite.

## Portfolio upgrade

| Step | Change | Checkpoint |
| --- | --- | --- |
| 1 | Whiptail menu with shared report and cron actions | Menu dispatch and nonterminal checks in `48d880e`. |
| 2 | Settings file with CLI overrides | Literal values, precedence, and private file saves in `8cc48b2`. |
| 3 | Versioned JSON report | Partial metrics and alert status in `352761c`. |
| 4 | SQLite history and trend summary | Live report storage and peak summary in `8d3fa57`. |
| 5 | Alert cooldown and recovery | Over-limit, repeated, missing, and recovered readings in `28298d7`. |
| 6 | Delivery to a local SMTP inbox | Envelope, subject, and alert body in `ae7a711`. |
| 7 | Optional systemd service and timer | Unit verification and a real user timer run in `b7c6bb0`. |
| 8 | Prometheus textfile and Grafana dashboard | Textfile tests in `a46e926`, plus a local Node Exporter scrape, Grafana import, and live query. |
| 9 | Debian package and release workflow | Real package install, upgrade, and removal in `666ed96`. |
| 10 | First packaged release | Terminal capture, inbox receipt, and final Linux checks for [v1.0.0](https://github.com/Ilia-Shakeri/SysTrack/releases/tag/v1.0.0). |

Each step ran the Linux gates and was pushed as its own commit.

The final review scored **96/100** for the tested Linux scope. Tests verified mail delivery through a loopback inbox. Delivery through external mail providers and writes interrupted by a disk failure remain unverified.

## Version 1.0.1

Actual Whiptail screenshots from an isolated Ubuntu container replace the old recording and sample report. The release package uses the same screenshots as the README. Git ignores local reports, databases, environment files, and raw terminal recordings.

## Operations upgrade

| Step | Change | Checkpoint |
| --- | --- | --- |
| 1 | Read-only `--doctor` | Log readiness and private path test in `b7d5efe`. |
| 2 | Collector deadlines and failed log writes | Timeout, file size limit, and interrupted-write tests in `7c7a19d`. |
| 3 | cgroup v2 sampling | Nested limit tests and a live capped container in `39fded0`. |
| 4 | Prometheus rules | Firing and recovery tests with promtool in `2eecb4e`. |
| 5 | Four-platform matrix | Debian and Ubuntu package lifecycle on x86-64 and ARM64 in `fdbb720`. |
| 6 | [Benchmark](BENCHMARK.md) | Forty measured samples and a CLI smoke check in `7085b6e`. |
| 7 | Redacted support reports | Privacy, permissions, and overwrite checks in `881ee01`. |
| 8 | Package provenance | Signed test package verified with GitHub Actions in `f3f7e3a`. |
| 9 | [Local lab](LAB.md) | Live scrape, dashboard, SMTP alert, and recovery in `c4f85fa`. |
| 10 | [Case study](CASE-STUDY.md) and v1.1.0 | Three before-and-after runs, clean package, and a live Grafana screenshot. |
