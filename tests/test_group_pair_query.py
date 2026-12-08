import unittest
from datetime import date

from app.bot.router import _parse_group_pair_query


class GroupPairQueryTests(unittest.TestCase):
    def test_group_and_pair_defaults_to_today(self):
        self.assertEqual(
            _parse_group_pair_query("ИС-11 пара 2", date(2026, 12, 8)),
            ("ИС-11", 2, date(2026, 12, 8)),
        )

    def test_group_pair_accepts_schedule_prefix_subgroup_and_date(self):
        self.assertEqual(
            _parse_group_pair_query("расписание группы МД-22.1 пара №3 завтра", date(2026, 12, 8)),
            ("МД-22.1", 3, date(2026, 12, 9)),
        )

    def test_invalid_group_or_pair_number_is_rejected(self):
        self.assertIsNone(_parse_group_pair_query("ИС-11 пара 13", date(2026, 12, 8)))
        self.assertIsNone(_parse_group_pair_query("привет", date(2026, 12, 8)))


if __name__ == "__main__":
    unittest.main()
