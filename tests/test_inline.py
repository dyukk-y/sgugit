import asyncio
import unittest
from datetime import date

from unittest.mock import patch
from app.bot.tg import (
    _answer_inline_query,
    _inline_pretty_schedule,
    _looks_like_group_query,
    _parse_inline_query,
    _parse_inline_lesson_query,
    _inline_teacher_query,
    _is_explicit_inline_teacher_query,
    _teacher_result_id,
)


class InlineQueryParsingTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 11, 13)  # Friday

    def test_inline_query_classifier_separates_teacher_surnames_from_group_codes(self):
        for value in ("Иванов", "Петрова", "Сидоров А.А."):
            self.assertFalse(_looks_like_group_query(value))
        for value in ("ИС-11", "ИС11", "МД-22.1", "Э 22 1"):
            self.assertTrue(_looks_like_group_query(value))

    def test_group_without_modifier_offers_choices(self):
        self.assertEqual(_parse_inline_query("ИС-11", self.today),
                         ("ИС-11", "choices", self.today))

    def test_today_and_tomorrow(self):
        self.assertEqual(_parse_inline_query("ИС-11 сегодня", self.today),
                         ("ИС-11", "day", self.today))
        self.assertEqual(_parse_inline_query("ИС-11 завтра", self.today),
                         ("ИС-11", "day", date(2026, 11, 14)))

    def test_week(self):
        self.assertEqual(_parse_inline_query("ИС-11 неделя", self.today),
                         ("ИС-11", "week", self.today))

    def test_explicit_date(self):
        self.assertEqual(_parse_inline_query("ИС-11 25.11", self.today),
                         ("ИС-11", "day", date(2026, 11, 25)))
        self.assertEqual(_parse_inline_query("ИС-11 25.11.2027", self.today),
                         ("ИС-11", "day", date(2027, 11, 25)))

    def test_feb_29_and_impossible_dates(self):
        leap = date(2028, 2, 1)
        self.assertEqual(_parse_inline_query("ИС-11 29.02", leap), ("ИС-11", "day", date(2028, 2, 29)))
        self.assertEqual(_parse_inline_query("ИС-11 1.3", leap), ("ИС-11", "day", date(2028, 3, 1)))
        for bad in ("29.02", "31.04", "00.05", "12.13", "1.2.3", "25.11.27"):
            self.assertEqual(_parse_inline_query(f"ИС-11 {bad}", self.today)[1], "choices", bad)

    def test_weekday_resolves_to_next_occurrence(self):
        self.assertEqual(_parse_inline_query("ИС-11 пн", self.today),
                         ("ИС-11", "day", date(2026, 11, 16)))
        self.assertEqual(_parse_inline_query("ИС-11 пт", self.today),
                         ("ИС-11", "day", self.today))

    def test_specific_lesson_query_with_date(self):
        self.assertEqual(_parse_inline_lesson_query("ИС-11 пара 2 завтра", self.today),
                         ("ИС-11", "day", date(2026, 11, 14), 2))

    def test_specific_lesson_query_defaults_to_today(self):
        self.assertEqual(_parse_inline_lesson_query("ИС-11 пара №2", self.today),
                         ("ИС-11", "day", self.today, 2))

    def test_specific_lesson_query_accepts_date_before_pair_number(self):
        self.assertEqual(_parse_inline_lesson_query("ИС-11 завтра пара 2", self.today),
                         ("ИС-11", "day", date(2026, 11, 14), 2))

    def test_group_query_accepts_schedule_prefix(self):
        self.assertEqual(_parse_inline_lesson_query("расписание группы ИС-11 пара 2 завтра", self.today),
                         ("ИС-11", "day", date(2026, 11, 14), 2))

    def test_teacher_query_accepts_schedule_and_teacher_prefixes(self):
        self.assertEqual(_inline_teacher_query("расписание Иванова 15.12"), "Иванова 15.12")
        self.assertEqual(_inline_teacher_query("расписание преподавателя Иванов"), "Иванов")
        self.assertEqual(_inline_teacher_query("преподаватель Петров"), "Петров")
        self.assertFalse(_is_explicit_inline_teacher_query("расписание группы ИС-11 завтра"))
        self.assertFalse(_is_explicit_inline_teacher_query("расписание ИС-11 завтра"))
        self.assertTrue(_is_explicit_inline_teacher_query("расписание преподавателя Иванов"))

    def test_unknown_last_word_is_part_of_group_query(self):
        self.assertEqual(_parse_inline_query("ИС-11 корпус", self.today),
                         ("ИС-11 корпус", "choices", self.today))

    def test_inline_schedule_uses_modern_cards_for_group_and_teacher_lessons(self):
        source = ("<b>Пятница, 13 ноября</b>\nГруппа ИС-11\n"
                  "▶️ <b>Сейчас идёт: Математика</b> · до 10:00\n\n"
                  "<b>01</b> ·  08:30–10:00\n📘 Математика\n"
                  "🎓 лекция  ·  👨‍🏫 Иванов  ·  📍 301\n"
                  "👥 Группа: ИС-11")
        rendered = _inline_pretty_schedule(source)
        self.assertTrue(rendered.startswith("📚 <b>РАСПИСАНИЕ</b>"))
        self.assertIn("<blockquote>▶️ <b>Сейчас идёт: Математика</b> · до 10:00</blockquote>", rendered)
        self.assertIn("<blockquote>⏰ <b>08:30–10:00</b>  ·  <b>ПАРА 01</b>", rendered)
        self.assertIn("📖 <b>Математика</b>", rendered)
        self.assertIn("📍 <b>301</b>", rendered)
        self.assertIn("👥 Группа: ИС-11", rendered)
        self.assertIn("🎓 <b>Группа ИС-11</b>", rendered)

    def test_long_inline_schedule_fallback_keeps_valid_html(self):
        rendered = _inline_pretty_schedule("<b>Преподаватель</b>\\n" + ("Очень длинная строка " * 400))
        self.assertLessEqual(len(rendered), 4096)
        self.assertIn("Текст сокращён", rendered)
        self.assertTrue(rendered.endswith("</i>"))

    def test_inline_teacher_subject_keeps_first_letters_and_department_is_separate(self):
        source = ("🧑‍🏫 <b>Иванов И.И.</b>\n"
                  "▶️ <b>Сейчас ведёт пару до 10:00</b>\n"
                  "<b>01</b> ·  08:30–10:00\n"
                  "📘 Математика высшая\n"
                  "🎓 лекция  ·  👨‍🏫 Иванов И.И.  ·  📍 301\n"
                  "🏛 <b>Кафедра</b>\n"
                  "Кафедра информационных технологий\n"
                  "🚪 <b>Кабинет кафедры</b>\n"
                  "305")
        rendered = _inline_pretty_schedule(source)
        self.assertIn("📖 <b>Математика высшая</b>", rendered)
        self.assertIn("📍 <b>301</b>", rendered)
        self.assertIn("<blockquote>🏛 <b>Кафедра</b>", rendered)
        self.assertIn("Кафедра информационных технологий", rendered)
        self.assertNotIn("👨‍🏫 Иванов И.И.  ·  📍 301  ·  🏛", rendered)

    def test_teacher_result_id_is_ascii_and_bounded(self):
        result_id = _teacher_result_id("ОченьДлиннаяФамилия" * 8)
        self.assertLessEqual(len(result_id.encode("utf-8")), 64)
        self.assertTrue(result_id.isascii())
        self.assertEqual(result_id, _teacher_result_id("ОченьДлиннаяФамилия" * 8))

    def test_inline_answer_keeps_up_to_telegram_limit(self):
        class Query:
            id = "valid"
            def __init__(self):
                self.results = None
                self.kwargs = None
            async def answer(self, results, **kwargs):
                self.results = results
                self.kwargs = kwargs
        query = Query()
        results = [object() for _ in range(50)]
        asyncio.run(_answer_inline_query(query, results))
        self.assertEqual(query.results, results)
        self.assertTrue(query.kwargs["is_personal"])

    def test_expired_query_is_ignored_without_raising(self):
        class ExpiredQueryError(Exception):
            pass
        class Query:
            id = "expired"
            async def answer(self, *args, **kwargs):
                raise ExpiredQueryError("query is too old and response timeout expired")
        with patch("app.bot.tg.TelegramBadRequest", ExpiredQueryError):
            asyncio.run(_answer_inline_query(Query(), [object()]))


if __name__ == "__main__":
    unittest.main()
