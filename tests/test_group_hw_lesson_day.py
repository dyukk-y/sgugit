"""Задание из чата группы привязывается к паре, к которой оно задано, а не к ближайшей."""
import asyncio
import unittest

from app.bot.core import Ctx
from app.bot.logic_hw import capture_group_assignment
from tests.test_flows import CFG, NOW, Sim


class GroupHomeworkLessonDay(unittest.TestCase):
    def capture(self, text):
        async def go():
            sim = await Sim().setup()
            gid = (await sim.repo.search_groups("ис11"))[0]["id"]
            await sim.repo.ensure_user(500)
            ctx = Ctx(sim.repo, CFG, {"id": 500, "group_id": None, "subgroup": None, "role": "student"}, now=NOW)
            res = await capture_group_assignment(ctx, gid, text, 500)
            await sim.db.close()
            return res
        return asyncio.run(go())

    def test_due_day_with_lesson_binds_to_that_lesson(self):
        # Физика в Ср 14, Чт 15 и Пт 16 — «к пятнице» значит пара в пятницу
        res = self.capture("Дз по физике: задачи 1–3 к пятнице")
        self.assertEqual(res["due_day"], "2026-10-16")
        self.assertEqual(res["lesson_day"], "2026-10-16")

    def test_due_day_without_lesson_binds_to_last_lesson_before_it(self):
        # В субботу 17 пар нет — последняя физика до срока в пятницу 16
        res = self.capture("Дз по физике: задачи 1–3 к субботе")
        self.assertEqual(res["due_day"], "2026-10-17")
        self.assertEqual(res["lesson_day"], "2026-10-16")

    def test_without_due_day_binds_to_nearest_lesson_as_before(self):
        res = self.capture("Дз по физике: задачи 1–3")
        self.assertEqual(res["lesson_day"], res["due_day"])
        self.assertEqual(res["lesson_day"], "2026-10-14")


if __name__ == "__main__":
    unittest.main()
