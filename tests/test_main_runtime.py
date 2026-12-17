import unittest

from app.main import CrashWatch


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


if __name__ == "__main__":
    unittest.main()
