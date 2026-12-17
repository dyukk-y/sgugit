"""Кабинет преподавателя: статус, мои группы, изменения, аудитории, вопросы словами."""
import unittest

from tests.test_flows import Sim, datas, run, texts


async def teacher_sim():
    s = await Sim().setup()
    await s.do(200, command="start")
    out = await s.do(200, text="ИС-11")
    await s.do(200, callback=next(d for d in datas(out) if d.startswith("r:g:")))
    await s.do(200, callback="p:register")
    out = await s.do(200, text="Сидоров")   # у Сидорова пара в 14:00, «сейчас» в тестах — 12:00
    await s.do(200, callback=next(d for d in datas(out) if d.startswith("p:choose:")))
    return s


class TeacherCabinetTests(unittest.TestCase):
    def test_menu_status_and_compact_rows(self):
        async def go():
            s = await teacher_sim()
            out = await s.do(200, callback="p:menu")
            self.assertIn("дальше в 14:00", texts(out))
            self.assertIn("ИС-11", texts(out))
            self.assertIn("через 2 ч", texts(out))
            self.assertLessEqual(len(out.screen.kb), 6)
            self.assertIn("p:groups", datas(out))
            await s.db.close()
        run(go())

    def test_my_groups_and_group_lessons(self):
        async def go():
            s = await teacher_sim()
            out = await s.do(200, callback="p:groups")
            self.assertIn("ИС-11", texts(out))
            grp = next(d for d in datas(out) if d.startswith("p:grp:"))
            out = await s.do(200, callback=grp)
            self.assertIn("История", texts(out))
            await s.db.close()
        run(go())

    def test_changes_and_rooms(self):
        async def go():
            s = await teacher_sim()
            out = await s.do(200, callback="p:chg")
            self.assertIn("Изменений", texts(out))
            out = await s.do(200, callback="p:rooms")
            self.assertIn("Свободные аудитории сейчас", texts(out))
            self.assertIn("p:rooms:3", datas(out))
            out = await s.do(200, callback="p:rooms:3")
            self.assertIn("на 3 пару", texts(out))
            self.assertNotIn("101", texts(out))          # 101 занята Историей на 3 паре
            await s.db.close()
        run(go())

    def test_text_questions(self):
        async def go():
            s = await teacher_sim()
            out = await s.do(200, text="какие пары завтра")
            self.assertIn("Четверг", texts(out))
            out = await s.do(200, text="свободные аудитории")
            self.assertIn("Свободные аудитории", texts(out))
            out = await s.do(200, text="какая следующая пара")
            self.assertIn("История", texts(out))
            await s.db.close()
        run(go())

    def test_day_buttons_and_old_cabinet_switch(self):
        async def go():
            s = await teacher_sim()
            out = await s.do(200, callback="p:day:today")
            labels = [b.text for row in out.screen.kb for b in row]
            self.assertIn("Чт 15 ›", labels)
            await s.repo.set_setting("ui_new_teacher", "0")
            out = await s.do(200, callback="p:menu")
            self.assertIn("p:find", datas(out)); self.assertNotIn("p:groups", datas(out))
            out = await s.do(200, text="какие пары завтра")
            self.assertIn("Кабинет преподавателя", texts(out))   # прежнее поведение: меню
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
