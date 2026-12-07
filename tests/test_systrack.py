from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "SysTrack.sh"


class SysTrackTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="systrack-")
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.log = self.directory / "system report.log"
        self.environment = {**os.environ, "HOME": directory.name, "LC_ALL": "C"}

    def run_script(self, *arguments):
        return self.invoke("bash", str(SCRIPT), *map(str, arguments))

    def run_functions(self, commands, *arguments):
        return self.invoke(
            "bash", "-c", 'source "$1"; shift; set -o pipefail; ' + commands,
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
        ]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = self.run_script(*arguments)
                self.assertEqual(result.returncode, 2, result)
        self.assertFalse((self.directory / "SysTrack.log").exists())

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
        result = self.run_functions('collect_ram "$1" && collect_uptime "$2"', mem, uptime)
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
                fi
            }
            collect_network "$1"
        """
        result = self.run_functions(commands, self.directory)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "eth1, received 2.00 MiB, sent 0.50 MiB (cumulative)\n")
        rx.write_text("bad\n", encoding="ascii")
        result = self.run_functions(commands, self.directory)
        self.assertEqual(result.returncode, 1, result)
        result = self.run_functions('ip() { :; }; collect_network "$1"', self.directory)
        self.assertEqual(result.stdout, "No default interface\n")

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

    def report_fixture(self, mail_result, disk_limit="80", cpu_failed=False):
        cpu_result = "return 1" if cpu_failed else "printf '80.00\\n'"
        return self.run_functions(
            """
                collect_cpu() { """ + cpu_result + """; }
                collect_ram() { printf '80.00\\n'; }
                collect_network() { printf 'No default interface\\n'; }
                df() {
                    printf '%s\\n' '1K-blocks Used Use% Mounted on' \
                        '1000 900 90% /data archive' '1000 800 80% /'
                }
                mail() {
                    printf '%s\\n' "$@" > "$HOME/mail"
                    cat >> "$HOME/mail"
                    """ + mail_result + """
                }
                main --email user+test@example.org --disk-limit "$2" --log "$1"
            """,
            self.log, disk_limit,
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


if __name__ == "__main__":
    unittest.main()
