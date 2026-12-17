"""Поиск преподавателя: кнопки по дням вместо ввода даты, повторный поиск, однофамильцы."""
import unittest

from app.db.repo import LessonRec
from app.services.sync import SyncService
from tests.test_flows import Sim, datas, lessons, run, texts


def labels(out):
    return [b.text for row in out.screen.kb for b in row]


class TeacherSearchNavTests(unittest.TestCase):
    def test_found_teacher_has_day_buttons(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.do(100, callback="me:findt")
            out = await s.do(100, text="Петров")
            self.assertIn("me:ft:2026-10-15", datas(out))   # «Завтра»
            self.assertIn("Чт 15 ›", labels(out))
            self.assertIn("me:ftc:2026-10", datas(out))
            out = await s.do(100, callback="me:ft:2026-10-15")
            self.assertIn("Физика", texts(out))
            tom = next(b for row in out.screen.kb for b in row if b.text == "Завтра")
            self.assertEqual(tom.style, "primary")
            await s.db.close()
        run(go())

    def test_empty_day_shows_nearest_lesson(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.do(100, callback="me:findt"); await s.do(100, text="Петров")
            out = await s.do(100, callback="me:ft:2026-10-17")   # суббота
            self.assertIn("пар в расписании нет", texts(out))
            self.assertIn("Ближайшая", texts(out))
            self.assertIn("21 октября", texts(out))
            await s.db.close()
        run(go())

    def test_week_and_calendar(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.do(100, callback="me:findt"); await s.do(100, text="Сидоров")
            out = await s.do(100, callback="me:ftw:2026-10-12")
            self.assertIn("История", texts(out)); self.assertIn("ИС-11", texts(out))
            out = await s.do(100, callback="me:ftc:2026-10")
            self.assertIn("15•", labels(out))
            self.assertIn("me:ft:2026-10-21", datas(out))
            await s.db.close()
        run(go())

    def test_second_search_right_after_result(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.do(100, callback="me:findt"); await s.do(100, text="Петров")
            out = await s.do(100, text="Сидоров")
            self.assertIn("Сидоров", texts(out))
            self.assertNotIn("Настройки", texts(out))
            await s.db.close()
        run(go())

    def test_namesakes_get_initials_buttons(self):
        async def go():
            s = await Sim().setup()
            extra = LessonRec("ИС-11", "2026-10-15", 4, "16:00", "17:35", "Химия", "Петров Андрей Викторович", "120", "лекция")

            async def fetch():
                return lessons() + [extra]
            await SyncService(s.repo, fetch).run_once()
            await s.register(100)
            await s.do(100, callback="me:findt")
            out = await s.do(100, text="Петров")
            self.assertIn("Петров А. В.", labels(out))
            out = await s.do(100, callback=[d for d in datas(out) if d.startswith("me:ftp:")][0])
            self.assertIn("me:ftc:2026-10", datas(out))
            await s.db.close()
        run(go())

    def test_old_date_button_opens_calendar(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.do(100, callback="me:findt"); await s.do(100, text="Петров")
            out = await s.do(100, callback="me:findt_date")
            self.assertIn("Выберите дату", texts(out))
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
