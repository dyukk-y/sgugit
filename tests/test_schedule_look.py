"""Новый вид расписания и возврат к прежнему переключателем."""
import unittest
from datetime import date

from app.services import format as fm
from app.services.rich_schedule import schedule_rich_html
from tests.test_flows import Sim, datas, run

LESSON = {"num": 3, "start_t": "14:00", "end_t": "15:35", "subject": "Физика", "kind": "Лекция",
          "teacher": "Иванов И.И.", "room": "215", "day": "2026-10-14"}


class LessonLookTests(unittest.TestCase):
    def tearDown(self):
        fm.NEW_LOOK = True

    def test_new_head(self):
        lines = fm._lesson_compact_lines(LESSON)
        self.assertEqual(lines[0], "<b>3 пара</b> · 14:00–15:35")
        self.assertIn("🎓 лекция · 👨‍🏫 Иванов И.И. · 📍 <b>215</b>", lines[2])

    def test_old_head_when_switched_off(self):
        fm.NEW_LOOK = False
        self.assertEqual(fm._lesson_compact_lines(LESSON)[0], "<b>03</b> ·  14:00–15:35")

    def test_gap_line(self):
        early = dict(LESSON, num=1, start_t="08:30", end_t="10:05")
        text = fm.day_text(date(2026, 10, 14), [early, LESSON])
        self.assertIn("☕ окно 3 ч 55 мин", text)
        self.assertIn("<i>☕ окно", schedule_rich_html(text))

    def test_week_past_days_are_folded(self):
        mon = dict(LESSON, day="2026-10-12")
        text = fm.week_text(date(2026, 10, 12), [mon, LESSON], today=date(2026, 10, 14))
        self.assertIn("☑️ <b>Понедельник, 12.10</b>", text)
        self.assertIn("· сегодня", text)
        html = schedule_rich_html(text)
        self.assertIn("<details><summary>☑️ Понедельник, 12.10", html)
        self.assertIn("<p>☑️ Вторник, 13.10 — пар нет</p>", html)
        self.assertIn("<details open><summary>Среда, 14.10 · сегодня", html)
        self.assertIn("<details open><summary><b>3 пара</b>", html)


class DayScreenTests(unittest.TestCase):
    def test_day_buttons_show_neighbour_days(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await s.do(100, callback="s:d:today")
            labels = [b.text for row in out.screen.kb for b in row]
            self.assertIn("‹ Вт 13", labels)
            self.assertIn("Чт 15 ›", labels)
            # открытый день подсвечен цветом, без «✓» — так ряд из трёх не разваливается
            today = next(b for row in out.screen.kb for b in row if b.text == "Сегодня")
            self.assertEqual(today.style, "primary")
            await s.db.close()
        run(go())

    def test_calendar_header_is_not_clickable(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await s.do(100, callback="s:c:2026-10")
            heads = [b for row in out.screen.kb for b in row if b.text == "Пн"]
            self.assertTrue(heads and heads[0].disabled)
            self.assertIn("s:d:2026-10-14", datas(out))
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
