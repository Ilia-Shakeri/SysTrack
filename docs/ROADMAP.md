# SysTrack upgrade roadmap

SysTrack is a small Linux resource monitor. Keep the Bash entry point, CPU and RAM monitoring, disk and network reporting, uptime, email alerts, and support for scheduled runs.

## Baseline review

- [SysTrack.sh]: Email input loops on EOF. Unattended runs can hang.
- [SysTrack.sh]: CPU, RAM, disk, and network reads depend on fragile text fields. Reports can contain wrong or empty values.
- [SysTrack.sh]: Disk alerts are built in a pipeline subshell. The mail step loses them.
- [SysTrack.sh]: The script logs mail success after a failed send. Operators get false status.
- [SysTrack.sh]: Log rotation runs without a lock or retention limit. Runs can race and backups can fill the disk.
- [SysTrack.sh]: Each run appends another cron entry. The job can point to the wrong path and prompt for input.
- [README.md]: Setup ends inside a code block and omits Linux tool requirements. Users lack a complete setup path.
- [.github/workflows]: The repo has no automated checks. Regressions can slip through.

## Steps and acceptance checks

| Step | Work | Acceptance checks |
| --- | --- | --- |
| 0. Review and map | Inspect all tracked files, note defects, record the supported scope and checkpoints. | Syntax check the current script and verify the remote starting point. |
| 1. Test foundation | Make the script executable with LF endings, add Linux checks, and repair setup docs. | Run the same checks locally and in CI. Confirm the executable bit and line endings. |
| 2. Reports and alerts | Use stable Linux metric sources, add noninteractive options, report collection failures, and fix alert generation and handoff. | Exercise metric fixtures, exact thresholds, disk alerts, failed dependencies, mail exit codes, and a live Linux run. |
| 3. Log reliability | Lock append and rotation, cap backups, and preserve the default log and existing backups. | Exercise rollover, backup retention, concurrent writes, and write failures. |
| 4. Cron management | Make installation and removal explicit and repeatable. Preserve other entries and handle paths safely. | Exercise install, reinstall, removal, existing jobs, paths with special characters, and scheduler failures. |
| 5. Final review | Review all code and docs, run the full suite, score the result, and fix any remaining gaps. | Verify the pushed revision and CI. Record what was exercised locally, what ran in CI, and any external integration still unverified. |

For each step, run its checks, update the docs with the result, commit, push, and verify the remote revision before moving on. Wait for CI once checks are available. Repeat the final review, fixes, and checks until the evidence supports a score above 95/100.

## Scorecard

| Area | Points |
| --- | ---: |
| Metric accuracy and failure handling | 30 |
| CLI and alert behavior | 20 |
| Log integrity and retention | 15 |
| Scheduling and migration | 15 |
| Tests, CI, and documentation | 20 |

Subtract points for uncovered failures or gaps in verification. A total above 95 requires passing the automated gates and a live Linux report. Record external mail delivery and cron daemon checks separately so the score can be verified.

## Checkpoints

- Step 0. The committed Bash script passed `bash -n`. The remote `main` matched the local baseline `991e0db`.
- Step 1. `bash tests/check.sh` passed on Ubuntu 24.04. Git reported LF endings for the launcher. The `Linux checks` workflow runs the same gate on pushes and pull requests.
- Step 2. Bash syntax, ShellCheck, and seven tests passed on Ubuntu 24.04. Coverage includes a live report, disk-only mail, threshold equality, malformed metrics, IPv6 fallback, and mail failure.
- Step 3. The Linux gate passed ten tests, including the 10 MiB boundary, backup order, legacy backups, 12 concurrent writers, lock failure, and invalid log paths.
- Step 4. The Linux gate passed fourteen tests. Ubuntu's `crontab -n` accepted the generated line. The suite also ran that command without a terminal and verified idempotent install, removal, unmarked entries, invalid paths, and scheduler errors.
- Step 5, first review. **88/100 (8.8/10)**. The fixes keep usable disk rows after a partial read, recover IPv6 routing when the IPv4 route has no device, keep reports available without mail, and place the managed cron job before existing shell settings. Sixteen local tests passed. CI adds a daemon run under a temporary user, with a change to the schedule frequency for the test.
- Step 5, second review. **94/100 (9.4/10)** after the [first successful cron daemon run](https://github.com/Ilia-Shakeri/SysTrack/actions/runs/47774581123). The installer could still see mail tools only found in an interactive shell. The final fix checks the job's own command path during install. Seventeen local tests passed, including the new path regression and direct launcher execution.

## Final review

**96/100 (9.6/10)** for the documented Linux and Debian/Ubuntu cron scope.

| Area | Score | Evidence and gaps |
| --- | ---: | --- |
| Metric accuracy and failure handling | 30/30 | Live Linux snapshots and fixtures cover invalid readings, partial disk results, and network fallback. |
| CLI and alert behavior | 18/20 | Tests cover direct execution, option validation, disk-only alerts, exact limits, and failed or missing mail tools. Delivery to a real inbox remains unverified. |
| Log integrity and retention | 14/15 | Tests cover the size boundary, archive order, concurrent rotation, and blocked writes. Abrupt disk failure during an append remains untested. |
| Scheduling and migration | 14/15 | The daemon integration exercises install, repeat install, report creation, and removal with an unrelated job present. Hand edits made during a managed update can still race. |
| Tests, CI, and documentation | 20/20 | Linux CI runs syntax checks, ShellCheck, the test suite, and the daemon integration. The README covers setup, upgrades, and exit codes. |
