import os
import stat
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent


class BenchmarkSecurityTests(unittest.TestCase):
    def test_poll_benchmark_uses_a_private_temporary_directory(self):
        path = _ROOT / "tools" / "table_bench" / "poll_bench.py"
        source = path.read_text(encoding="utf-8")
        self.assertIn("tempfile.TemporaryDirectory", source)
        self.assertNotIn('os.path.join("/tmp", "mbl_poll_bench")', source)
        prefix = source.split("from fake_device import", 1)[0]
        namespace = {"__name__": "poll_bench_test"}
        with patch.object(sys, "argv", ["poll_bench.py", str(_ROOT)]), \
                patch.object(sys, "path", list(sys.path)), patch.dict(os.environ, {}, clear=False):
            exec(compile(prefix, str(path), "exec"), namespace)
            temporary = namespace["_tmp"]
            try:
                self.assertEqual(os.environ["HOME"], temporary.name)
                self.assertTrue(os.path.isdir(temporary.name))
                if os.name != "nt":
                    self.assertEqual(stat.S_IMODE(os.stat(temporary.name).st_mode) & 0o077, 0)
            finally:
                temporary.cleanup()


if __name__ == "__main__":
    unittest.main()
