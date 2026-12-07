from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "SysTrack.sh"
CRONTAB_FIXTURE = """
    crontab() {
        if [[ $1 == -l ]]; then
            if [[ -n $CRON_READ_ERROR ]]; then
                printf '%s\n' "$CRON_READ_ERROR" >&2
                return 1
            fi
            if [[ ! -f $HOME/crontab ]]; then
                printf 'no crontab for test\n' >&2
                return 1
            fi
            cat -- "$HOME/crontab"
        else
            if [[ -n $CRON_WRITE_ERROR ]]; then
                printf '%s\n' "$CRON_WRITE_ERROR" >&2
                return 1
            fi
            cp -- "$1" "$HOME/crontab" && printf 'write\n' >> "$HOME/cron-writes"
        fi
    }
"""


class SysTrackTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="systrack-")
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.log = self.directory / "system report.log"
        self.environment = {
            **os.environ, "HOME": directory.name, "LC_ALL": "C",
            "XDG_CONFIG_HOME": str(self.directory / ".config"),
        }

    def run_script(self, *arguments):
        return self.invoke(str(SCRIPT), *map(str, arguments))

    def run_functions(self, commands, *arguments):
        return self.invoke(
            "bash", "-c", 'source "$1"; shift; set -o pipefail; run_bounded() { shift; "$@"; }; ' + commands,
            "test", str(SCRIPT), *map(str, arguments),
        )

    def invoke(self, *command):
        return subprocess.run(
            command, env=self.environment, capture_output=True, text=True,
            stdin=subprocess.DEVNULL, timeout=15,
        )

    def fixture(self, filename, content):
        path = self.directory / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="ascii")
        return path

    def test_help_and_invalid_options_leave_no_log(self):
        result = self.run_script("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--cpu-limit", result.stdout)
        cases = [
            ("--unknown",), ("--email",), ("--log", ""),
            ("--email", "-option@example.com"), ("--email", "two..dots@example.com"),
            ("--email", "name@-invalid.example"), ("--email", "valid@example.com\nextra"),
            ("--cpu-limit", "100.01"), ("--ram-limit", "-1"), ("--disk-limit", "abc"),
            ("--remove-cron", "--log", "a"), ("--install-cron", "--remove-cron"),
        ]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = self.run_script(*arguments)
                self.assertEqual(result.returncode, 2, result)
        self.assertFalse((self.directory / "SysTrack.log").exists())

    def test_menu_requires_a_terminal(self):
        result = self.run_script("--menu")
        self.assertEqual(result.returncode, 2, result)
        self.assertIn("requires a terminal", result.stderr)

    def test_doctor_reports_readiness_without_exposing_paths(self):
        self.log.write_text("SysTrack report 2026-12-07T09:00:00Z\n", encoding="ascii")
        result = self.run_script("--doctor", "--no-config", "--log", self.log)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Log destination: ready", result.stdout)
        self.assertIn("Last report in log: 2026-12-07T09:00:00Z", result.stdout)
        self.assertNotIn(str(self.directory), result.stdout + result.stderr)
        bad = self.run_script("--doctor", "--no-config", "--log", self.directory / "missing" / "log")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("Log destination: blocked", bad.stdout)

    def test_support_report_exports_categories_without_raw_data(self):
        self.log.write_text(
            "SysTrack report 2026-12-07T09:00:00Z\nCPU Usage: Unavailable\n"
            "Alert mail handoff failed.\nHost: device.internal\n"
            "Recipient: person@example.test\nDisk: /private/payroll\n",
            encoding="ascii",
        )
        target = self.directory / "support.json"
        result = self.run_script("--no-config", "--log", self.log, "--support-report", target)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = target.read_text()
        for private in ("device.internal", "person@example.test", "/private/payroll", str(self.log)):
            self.assertNotIn(private, output)
        data = json.loads(output)
        self.assertEqual(data["checks"]["log_destination"], "ready")
        self.assertEqual(data["recent_errors"][0]["events"], ["cpu_unavailable", "mail_failure"])
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        duplicate = self.run_script("--no-config", "--log", self.log, "--support-report", target)
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertEqual(target.read_text(), output)

    def test_menu_runs_the_same_report_entry_point(self):
        result = self.run_functions("""
            menu_dialog() {
                case $1 in
                    --menu)
                        if [[ -f $HOME/menu-seen ]]; then
                            printf 'exit\\n'
                        else
                            touch "$HOME/menu-seen"
                            printf 'report\\n'
                        fi ;;
                    --scrolltext) cat -- "$3" ;;
                esac
            }
            main() { printf '%s\\n' "$@"; }
            run_menu "" 80 80 80 "" "$HOME/SysTrack.log"
        """)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--cpu-limit\n80", result.stdout)
        self.assertIn(str(self.directory / "SysTrack.log"), result.stdout)

    def test_config_uses_literal_values_and_cli_overrides(self):
        cfg = self.fixture(
            ".config/systrack/config",
            "# settings\nram-limit=84.25\nlog=" + str(self.log) + "\n",
        )
        result = self.run_functions(
            'run_report() { printf "%s\\n" "$@"; }; main --cpu-limit 91', cfg,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["", "91", "84.25", "80", str(self.log), "text", "", "", "3600", "", "host"])
        result = self.run_functions(
            'run_report() { printf "%s\\n" "$@"; }; main --config "$1" --no-config', cfg,
        )
        self.assertEqual(result.stdout.splitlines()[2], "80")
        cfg.write_text("log=$(touch marker)\n", encoding="ascii")
        result = self.run_functions('run_report() { printf "%s\\n" "$5"; }; main', cfg)
        self.assertEqual(result.stdout, "$(touch marker)\n")
        cfg.write_text("ram-limit=101\n", encoding="ascii")
        result = self.run_script()
        self.assertEqual(result.returncode, 2, result)
        self.assertIn("at line 1", result.stderr)

    def test_config_save_writes_private_settings(self):
        cfg = self.directory / "saved" / "settings"
        result = self.run_functions("""
            declare -A settings=([cpu-limit]=80 [ram-limit]=88 [disk-limit]=91 [email]="" [log]="$2")
            save_config "$1" settings
        """, cfg, self.log)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ram-limit=88\n", cfg.read_text())
        self.assertIn("log=" + str(self.log), cfg.read_text())
        self.assertEqual(stat.S_IMODE(cfg.stat().st_mode), 0o600)

    def test_cpu_uses_delta_ignores_guest_and_handles_iowait_rollback(self):
        stat = self.fixture("stat", "cpu 100 20 30 400 25 10 5 2 20 10\n")
        after = self.fixture("stat.next", "cpu 130 20 50 450 22 10 5 2 40 20\n")
        result = self.run_functions(
            'fixture_stat=$1; fixture_next=$2; '
            'sleep() { cp -- "$fixture_next" "$fixture_stat"; }; collect_cpu "$fixture_stat"',
            stat, after,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "50.00\n")
        result = self.run_functions('sleep() { :; }; collect_cpu "$1"', stat)
        self.assertEqual(result.returncode, 1, result)

    def test_ram_and_uptime_validate_kernel_fields(self):
        mem = self.fixture("meminfo", "MemTotal: 4000 kB\nMemAvailable: 3000 kB\n")
        uptime = self.fixture("uptime", "90061.99 0.00\n")
        result = self.run_functions('collect_ram "$1" && format_uptime "$(collect_uptime "$2")"', mem, uptime)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "25.00\n1d 01h 01m 01s\n")
        for malformed in ["MemTotal: 0\nMemAvailable: 0\n", "MemTotal: 10\n",
                          "MemTotal: 10\nMemAvailable: 11\n"]:
            with self.subTest(malformed=malformed):
                mem.write_text(malformed, encoding="ascii")
                result = self.run_functions('collect_ram "$1"', mem)
                self.assertEqual(result.returncode, 1, result)

    def test_network_ipv6_fallback_and_counter_errors(self):
        rx = self.fixture("eth1/statistics/rx_bytes", "2097152\n")
        self.fixture("eth1/statistics/tx_bytes", "524288\n")
        commands = """
            ip() {
                if [[ $2 == -6 ]]; then
                    printf '%s\n' 'default via 2001:db8::1 dev eth1 metric 100'
                else
                    printf '%s\n' 'blackhole default'
                fi
            }
            network_fields "$1"
        """
        result = self.run_functions(commands, self.directory)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "eth1\t2097152\t524288\n")
        rx.write_text("bad\n", encoding="ascii")
        result = self.run_functions(commands, self.directory)
        self.assertEqual(result.returncode, 1, result)
        result = self.run_functions('ip() { :; }; network_fields "$1"', self.directory)
        self.assertEqual(result.stdout, "")

    def test_disk_only_alert_mail_and_exact_thresholds(self):
        result = self.report_fixture("return 0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Alert accepted by local mail command.", result.stdout)
        self.assertEqual(self.log.read_text(), result.stdout + "\n")
        self.assertEqual(
            (self.directory / "mail").read_text(),
            "-s\nSysTrack resource alert\nuser+test@example.org\n"
            "Disk usage for /data archive is 90% and exceeds 80%.\n",
        )
        result = self.report_fixture("return 0", "90")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("All resource usage levels are within limits.", result.stdout)
        self.assertNotIn("Alert accepted", result.stdout)

    def test_mail_or_metric_failure_has_truthful_status(self):
        result = self.report_fixture("return 75")
        self.assertEqual(result.returncode, 3, result)
        self.assertIn("Alert mail handoff failed.", result.stdout)
        self.assertNotIn("Alert accepted", result.stdout)
        result = self.report_fixture("return 0", "90", cpu_failed=True)
        self.assertEqual(result.returncode, 1, result)
        self.assertIn("CPU Usage: Unavailable", result.stdout)
        self.assertNotIn("All resource usage levels", result.stdout)
        result = self.report_fixture("return 75", cpu_failed=True)
        self.assertEqual(result.returncode, 1, result)
        self.assertIn("Alert mail handoff failed.", result.stdout)
        self.assertIn("One or more metrics are unavailable", result.stderr)

    def test_partial_disk_report_can_still_alert(self):
        result = self.report_fixture("return 0", disk_result="return 1")
        self.assertEqual(result.returncode, 1, result)
        self.assertIn("Some filesystem usage is unavailable.", result.stdout)
        self.assertIn("/data archive: 90%", result.stdout)
        self.assertIn("Alert accepted by local mail command.", result.stdout)

    def test_missing_mail_still_writes_a_report(self):
        result = self.report_fixture(None)
        self.assertEqual(result.returncode, 3, result)
        self.assertIn("Alert mail unavailable", result.stdout)
        self.assertEqual(self.log.read_text(), result.stdout + "\n")

    def test_json_report_keeps_partial_metrics_and_alerts(self):
        result = self.report_fixture("return 0", cpu_failed=True, output_format="json")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["schema_version"], 1)
        self.assertIsNone(report["metrics"]["cpu_percent"])
        self.assertEqual(report["metrics"]["ram_percent"], 80.0)
        self.assertEqual(report["metrics"]["disks"][0]["mount"], "/data archive")
        self.assertEqual(report["metrics"]["network"]["status"], "no_default_interface")
        self.assertEqual(report["mail_status"], "accepted")
        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(len(report["alerts"]), 1)
        self.assertTrue(report["log_written"])
        self.assertIn("CPU Usage: Unavailable", self.log.read_text())

    def test_history_stores_reports_and_shows_recent_peaks(self):
        database = self.directory / "history ?#.db"
        result = self.run_script("--log", self.log, "--history-db", database, "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["history_written"])
        self.assertEqual(stat.S_IMODE(database.stat().st_mode), 0o600)
        result = self.run_script("--history", "--history-db", database)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("last 24 hours", result.stdout)
        self.assertIn("Peak disk usage", result.stdout)
        self.assertRegex(result.stdout, r"  /: \d+%")
        result = self.run_script("--history", "--history-db", self.directory / "missing.db")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse((self.directory / "missing.db").exists())

    def test_stateful_alert_cooldown_and_recovery(self):
        mail = self.fixture("bin/mail", '#!/bin/sh\ncat >> "$HOME/delivered"\n')
        mail.chmod(0o700)
        self.environment["PATH"] = str(mail.parent) + ":" + self.environment["PATH"]
        state = self.directory / "alerts.db"
        for usage, expected_exit, mail_status in [
            ("90", 0, "accepted"), ("90", 0, "cooldown"),
            ("missing", 1, "not_needed"), ("80", 0, "accepted"), ("80", 0, "not_needed"),
        ]:
            with self.subTest(usage=usage, mail_status=mail_status):
                result = self.run_functions("""
                    disk_value=$3
                    collect_cpu() { printf '10.00\\n'; }
                    collect_ram() { printf '10.00\\n'; }
                    network_fields() { :; }
                    df() {
                        [[ $disk_value != missing ]] || return 1
                        printf '1K-blocks Used Use%% Mounted on\\n1000 900 %s%% /archive\\n' "$disk_value"
                    }
                    main --email test@example.org --log "$1" --alert-state "$2" --format json
                """, self.log, state, usage)
                self.assertEqual(result.returncode, expected_exit, result.stderr)
                self.assertEqual(json.loads(result.stdout)["mail_status"], mail_status)
        self.assertEqual((self.directory / "delivered").read_text().splitlines(), [
            "Disk usage for /archive is 90% and exceeds 80%.",
            "Disk usage for /archive has returned within its limit.",
        ])

    def test_prometheus_export_matches_dashboard_queries(self):
        metrics = self.directory / "systrack.prom"
        result = self.run_functions("""
            collect_cpu() { return 1; }
            collect_ram() { printf '12.50\\n'; }
            network_fields() { :; }
            df() {
                printf '%s\\n' '1K-blocks Used Use% Mounted on' '1000 123 13% /archive "old"'
            }
            main --log "$1" --format json --prometheus-file "$2"
        """, self.log, metrics)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(json.loads(result.stdout)["prometheus_written"])
        content = metrics.read_text()
        self.assertIn("systrack_report_success 0\n", content)
        self.assertNotRegex(content, r"(?m)^systrack_cpu_usage_percent ")
        self.assertIn('systrack_disk_usage_percent{mount="/archive \\"old\\""} 13', content)
        dashboard_file = SCRIPT.parent / "observability" / "grafana-dashboard.json"
        dashboard = json.loads(dashboard_file.read_text())
        self.assertEqual(len(dashboard["panels"]), 5)
        for panel in dashboard["panels"]:
            for query in panel["targets"]:
                name = query["expr"].split()[-1]
                self.assertIn(f"# TYPE {name} gauge", content)

    def report_fixture(self, mail_result, disk_limit="80", cpu_failed=False, disk_result=":", output_format="text"):
        cpu_result = "return 1" if cpu_failed else "printf '80.00\\n'"
        mail_check = "" if mail_result else """
            command() {
                if [[ $1 == -v && $2 == mail ]]; then return 1; fi
                builtin command "$@"
            }
        """
        return self.run_functions(
            """
                collect_cpu() { """ + cpu_result + """; }
                collect_ram() { printf '80.00\\n'; }
                network_fields() { :; }
                df() {
                    printf '%s\\n' '1K-blocks Used Use% Mounted on' \
                        '1000 900 90% /data archive' '1000 800 80% /' '0 0 - /empty'
                    """ + disk_result + """
                }
                mail() {
                    printf '%s\\n' "$@" > "$HOME/mail"
                    cat >> "$HOME/mail"
                    """ + (mail_result or ":") + """
                }
                """ + mail_check + """
                main --email user+test@example.org --disk-limit "$2" --format "$3" --log "$1"
            """,
            self.log, disk_limit, output_format,
        )

    def test_live_report_appends_one_snapshot_per_run(self):
        for count in (1, 2):
            result = self.run_script("--log", self.log)
            self.assertEqual(result.returncode, 0, result)
            self.assertRegex(result.stdout, r"CPU Usage: \d+\.\d{2}%")
            self.assertRegex(result.stdout, r"RAM Usage: \d+\.\d{2}%")
            self.assertIn("Disk Usage (KiB):", result.stdout)
            self.assertIn("Network Usage:", result.stdout)
            self.assertIn("Uptime:", result.stdout)
            with self.log.open() as report_file:
                self.assertEqual(report_file.read().count("SysTrack report "), count)

    def fill_log(self, remaining=0):
        with self.log.open("wb") as stream:
            stream.write(b"old data\n")
            stream.truncate(10 * 1024 * 1024 - remaining)
            stream.seek(-2, os.SEEK_END)
            stream.write(b"\n\n")

    def test_slow_disk_tool_times_out_and_keeps_good_metrics(self):
        disk = self.fixture("bin/df", "#!/bin/sh\nprintf '%s\\n' '1K-blocks Used Use% Mounted on' '1000 200 20% /'\nsleep 30\n")
        disk.chmod(0o700)
        self.environment["PATH"] = str(disk.parent) + ":" + self.environment["PATH"]
        result = self.run_script("--format", "json", "--log", self.log)
        self.assertEqual(result.returncode, 1, result.stderr)
        data = json.loads(result.stdout)
        self.assertFalse(data["metrics"]["disk_complete"])
        self.assertEqual(data["metrics"]["disks"][0]["usage_percent"], 20)
        self.assertIsNotNone(data["metrics"]["cpu_percent"])

    def test_write_error_keeps_previous_log(self):
        self.log.write_text("prior report\n\n", encoding="ascii")
        result = self.run_functions("""
            trap '' XFSZ
            ulimit -f 1
            printf -v payload '%8192s' x
            append_log "$1" "$payload"
        """, self.log)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.log.read_text(), "prior report\n\n")

    def test_new_report_is_separated_from_interrupted_write(self):
        self.log.write_text("prior report\n\n", encoding="ascii")
        result = self.run_functions("""
            printf() {
                if [[ ${3:-} == broken ]]; then
                    builtin printf %s partial
                    kill -KILL "$BASHPID"
                fi
                builtin printf "$@"
            }
            append_log "$1" broken
        """, self.log)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.log.read_text(), "prior report\n\npartial")
        result = self.run_functions('append_log "$1" next', self.log)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text(), "prior report\n\npartial\n\nnext\n\n")

    def test_rotation_bounds_backups_and_preserves_legacy_files(self):
        older_backups = [
            self.fixture("system report.log.1", "first"),
            self.fixture("system report.log.2", "second"),
            self.fixture("system report.log.3", "third"),
        ]
        legacy = self.fixture("system report.log_20261207000000.bak", "legacy")
        self.fill_log(3)
        result = self.run_functions('append_log "$1" x', self.log)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(self.log.stat().st_size, 10 * 1024 * 1024)
        self.assertEqual(older_backups[0].read_text(), "first")
        result = self.run_functions('append_log "$1" next', self.log)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(self.log.read_text(), "next\n\n")
        self.assertEqual(stat.S_IMODE(self.log.stat().st_mode), 0o600)
        self.assertEqual(older_backups[0].stat().st_size, 10 * 1024 * 1024)
        self.assertEqual(older_backups[1].read_text(), "first")
        self.assertEqual(older_backups[2].read_text(), "second")
        self.assertEqual(legacy.read_text(), "legacy")

    def test_concurrent_rotation_keeps_complete_records(self):
        self.fill_log()
        records = [f"report {index}\n" + str(index) * 8192 for index in range(12)]
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(
                lambda record: self.run_functions('append_log "$1" "$2"', self.log, record),
                records,
            ))
        for result in results:
            self.assertEqual(result.returncode, 0, result)
        self.assertCountEqual(self.log.read_text().strip().split("\n\n"), records)
        self.assertEqual(
            list(self.directory.glob("*.log.[0-9]")), [self.log.with_suffix(".log.1")],
        )

    def test_log_failures_leave_existing_files_alone(self):
        self.fill_log()
        blocked_backup = self.log.with_suffix(".log.2")
        blocked_backup.mkdir()
        result = self.run_functions('append_log "$1" next', self.log)
        self.assertEqual(result.returncode, 1, result)
        self.assertEqual(self.log.stat().st_size, 10 * 1024 * 1024)
        self.assertFalse(self.log.with_suffix(".log.1").exists())

        result = self.run_functions('flock() { return 1; }; append_log "$1" next', self.log)
        self.assertEqual(result.returncode, 1, result)
        self.assertFalse(self.log.with_suffix(".log.1").exists())

        symlink = self.directory / "linked.log"
        symlink.symlink_to(self.log)
        result = self.run_functions('append_log "$1" next', symlink)
        self.assertEqual(result.returncode, 1, result)
        self.assertTrue(symlink.is_symlink())

        result = self.run_script("--log", self.directory / "missing" / "log")
        self.assertEqual(result.returncode, 1, result)
        self.assertIn("Could not write log", result.stderr)
        self.assertIn("SysTrack report ", result.stdout)

    def cron(self, *arguments):
        return self.run_functions(CRONTAB_FIXTURE + '\nmain "$@"', *arguments)

    def test_cron_install_is_idempotent_and_preserves_other_jobs(self):
        other_entries = (
            "# Comments and blank lines stay\n\n"
            "SHELL=/bin/false\n"
            "MAILTO=\"\"\n"
            "17 * * * * /usr/bin/true\n"
            "0 */12 * * * /home/test/SysTrack.sh\n"
            "# Example suffix # SysTrack managed\n"
            "EXAMPLE='keep # SysTrack managed'\n"
        )
        current = self.fixture("crontab", other_entries)
        writes = self.directory / "cron-writes"
        for _ in range(2):
            result = self.cron("--install-cron", "--log", self.log)
            self.assertEqual(result.returncode, 0, result)
        self.assertEqual(writes.read_text(), "write\n")
        managed, _, remainder = current.read_text().partition("\n")
        self.assertTrue(managed.startswith("0 */12 * * * /bin/bash -c"))
        self.assertEqual(remainder, other_entries)

        result = self.cron("--ram-limit", "100.00", "--install-cron", "--log", self.log)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(len(current.read_text().splitlines()), len(other_entries.splitlines()) + 1)
        self.assertIn("100.00", current.read_text())
        result = self.cron("--remove-cron")
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(current.read_text(), other_entries)
        self.assertEqual(writes.read_text(), "write\n" * 3)

    def test_cron_reports_list_write_and_log_path_failures(self):
        result = self.cron("--remove-cron")
        self.assertEqual(result.returncode, 0, result)
        self.assertFalse((self.directory / "crontab").exists())

        result = self.cron("--install-cron", "--log", self.directory / "missing" / "log")
        self.assertEqual(result.returncode, 4, result)
        self.assertIn("Invalid log path", result.stderr)
        self.assertFalse((self.directory / "crontab").exists())

        current = self.fixture("crontab", "17 * * * * /usr/bin/true\n")
        for setting in ("CRON_READ_ERROR", "CRON_WRITE_ERROR"):
            with self.subTest(setting=setting):
                self.environment[setting] = "permission denied"
                result = self.cron("--install-cron", "--log", self.log)
                self.assertEqual(result.returncode, 4, result)
                self.assertIn("Could not update crontab", result.stderr)
                self.assertEqual(current.read_text(), "17 * * * * /usr/bin/true\n")
                self.assertFalse((self.directory / "cron-writes").exists())
                del self.environment[setting]

    def test_cron_quotes_paths_and_runs_without_terminal(self):
        script = self.directory / "sys track 'special'%.sh"
        shutil.copyfile(SCRIPT, script)
        log = self.directory / "report 'Q' $(literal) %\\abc\nsecond line.log"
        result = self.run_functions('cron_entry "$1" --log "$2"', script, log)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertNotIn("%", result.stdout)
        current = self.fixture("schedule", result.stdout)
        if shutil.which("crontab"):
            result = self.invoke("crontab", "-n", str(current))
            self.assertEqual(result.returncode, 0, result)
        command = current.read_text().split(maxsplit=5)[5]
        result = self.invoke("sh", "-c", command)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(result.stdout, "")
        self.assertIn("SysTrack report ", log.read_text())

    def test_cron_can_create_first_entry(self):
        result = self.cron("--install-cron")
        self.assertEqual(result.returncode, 0, result)
        current = (self.directory / "crontab").read_text()
        self.assertIn("0 */12 * * *", current)
        self.assertIn(str(self.directory / "SysTrack.log"), current)

    def test_cron_rejects_mail_only_on_interactive_path(self):
        self.environment["PATH"] = str(self.directory) + ":" + self.environment["PATH"]
        result = self.run_functions(CRONTAB_FIXTURE + """
            command() {
                if [[ $1 == -v && $2 == mail ]]; then
                    [[ $PATH == "$HOME:"* ]]
                else
                    builtin command "$@"
                fi
            }
            main --install-cron --email user@example.org
        """)
        self.assertEqual(result.returncode, 3, result)
        self.assertIn("standard system path", result.stderr)
        self.assertFalse((self.directory / "crontab").exists())


if __name__ == "__main__":
    unittest.main()
