"""SharedReadCache: pollers share reads with EACH OTHER, never with themselves."""
import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui")]

from gui.monitoring.shared_read_cache import SharedReadCache


class SharedReadCacheTests(unittest.TestCase):
    def test_poller_never_gets_its_own_read_back(self):
        # Regression: Tags polling at 100 ms was served its own <500 ms-old read, so the
        # device was only asked about every ~550 ms whatever the interval said.
        cache = SharedReadCache(ttl_seconds=60)
        cache.put("Holding Register", 0, 9, [1, 2], unit=5, link="L", owner="tags")
        self.assertIsNone(cache.get("Holding Register", 0, 9, unit=5, link="L", requester="tags"))

    def test_other_poller_still_shares_the_read(self):
        cache = SharedReadCache(ttl_seconds=60)
        cache.put("Holding Register", 0, 9, [1, 2], unit=5, link="L", owner="tags")
        self.assertEqual(cache.get("Holding Register", 0, 9, unit=5, link="L", requester="trend"), [1, 2])
        cache.put("Holding Register", 10, 19, [3], unit=5, link="L", owner="trend")
        self.assertEqual(cache.get("Holding Register", 10, 19, unit=5, link="L", requester="tags"), [3])
        self.assertIsNone(cache.get("Holding Register", 10, 19, unit=5, link="L", requester="trend"))

    def test_ttl_still_expires_entries(self):
        cache = SharedReadCache(ttl_seconds=-1)
        cache.put("Holding Register", 0, 0, [7], owner="tags")
        self.assertIsNone(cache.get("Holding Register", 0, 0, requester="trend"))


if __name__ == "__main__":
    unittest.main()
