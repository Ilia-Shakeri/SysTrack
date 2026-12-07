from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from systrack_cgroup import cpu_usage, locate_cgroup, memory_usage


class CgroupTests(unittest.TestCase):
    def test_mount_root_is_resolved_relative_to_visible_hierarchy(self):
        membership = "0::/services/app/child\n"
        mount = r"10 2 0:27 /services/app /private\040mount rw - cgroup2 cgroup rw"
        self.assertEqual(locate_cgroup(membership, mount), (Path("/private mount/child"), Path("/private mount")))

    def test_cpu_and_memory_use_tighter_parent_limits(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            child = root / "child"
            child.mkdir()
            (root / "cpu.max").write_text("50000 100000\n")
            (root / "memory.max").write_text("200\n")
            (child / "cpu.max").write_text("100000 100000\n")
            (child / "memory.max").write_text("400\n")
            (child / "memory.current").write_text("100\n")
            counter = child / "cpu.stat"
            counter.write_text("usage_usec 500000\n")
            times = iter([10, 11])
            result = cpu_usage(child, root,
                               sleep=lambda _: counter.write_text("usage_usec 750000\n"),
                               clock=lambda: next(times))
            self.assertEqual(result, 50.0)
            self.assertEqual(memory_usage(child, root), 50.0)
            (root / "memory.max").write_text("max\n")
            (child / "memory.max").write_text("max\n")
            self.assertIsNone(memory_usage(child, root))
