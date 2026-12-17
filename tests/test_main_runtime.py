import unittest

import asyncio

from app.main import CrashWatch, set_inline_placeholder


class CrashWatchTests(unittest.TestCase):
    def test_single_crash_is_quiet(self):
        w = CrashWatch()
        self.assertFalse(w.record(0))
        self.assertFalse(w.record(400))

    def test_three_crashes_in_ten_minutes_alert_once_per_hour(self):
        w = CrashWatch()
        w.record(0)
        w.record(60)
        self.assertTrue(w.record(120))
        self.assertFalse(w.record(180))  # уже сказали
        w.record(3700)
        w.record(3720)
        self.assertTrue(w.record(3740))

    def test_crashes_spread_over_time_do_not_alert(self):
        w = CrashWatch()
        self.assertFalse(any(w.record(t) for t in (0, 700, 1400, 2100)))


class InlinePlaceholderTests(unittest.TestCase):
    def test_only_placeholder_is_sent_and_switch_respected(self):
        calls = []

        class FakeBot:
            async def set_my_settings(self, **kw):
                calls.append(kw)
                return True
        asyncio.run(set_inline_placeholder(FakeBot(), True))
        self.assertEqual(list(calls[0]), ["inline_query_placeholder"])
        asyncio.run(set_inline_placeholder(FakeBot(), False))
        self.assertEqual(len(calls), 1)

    def test_old_library_without_method_is_fine(self):
        asyncio.run(set_inline_placeholder(object(), True))


if __name__ == "__main__":
    unittest.main()
