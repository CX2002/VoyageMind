import os
import unittest
from unittest.mock import patch

import travel_data as data


@patch.dict(os.environ, SMARTVOYAGE_FEED="live")
class LiveFeedTests(unittest.TestCase):
    def setUp(self):
        data._live_cache.clear()
        self.addCleanup(data._live_cache.clear)

    def test_cache_expiry(self):
        with patch.object(data, "weather", return_value=([{"日期":"today"}], "source")) as fetch, \
                patch.object(data.time, "monotonic", return_value=0) as clock:
            first = data.snapshot("weather", "北京")
            self.assertEqual(data.snapshot("weather", "北京"), first)
            self.assertEqual(fetch.call_count, 1)
            clock.return_value = 901
            data.snapshot("weather", "北京")
            self.assertEqual(fetch.call_count, 2)

    def test_failure_not_cached(self):
        with patch.object(data, "trains", side_effect=[ValueError(), ([{"车次":"G1"}], "source")]):
            with self.assertLogs(level="WARNING"):
                self.assertFalse(data.snapshot("tickets", "西安 → 北京")[0])
            self.assertTrue(data.snapshot("tickets", "西安 → 北京")[0])

    def test_invalid_route(self):
        with self.assertRaises(LookupError):
            data.snapshot("tickets", "unknown")
