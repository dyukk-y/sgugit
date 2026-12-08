import asyncio
import unittest
from datetime import datetime

from app import timeutil as tu
from app.bot.core import Ctx
from app.bot.logic_schedule import answer_intent
from app.config import Settings
from app.db.core import Database
from app.db.repo import Repo
from app.db.schema import migrate
from app.models import LessonRec
from app.services.nlu import detect_intent


class LastLessonQueryTests(unittest.TestCase):
    def test_imported_session_events_define_the_session_boundary(self):
        async def go():
            db = Database("sqlite:///:memory:")
            await db.connect()
            await migrate(db)
            repo = Repo(db)
            group = await repo.get_or_create_group("ИС-11")
            await repo.import_session_events([{
                "group": "ИС-11", "day": "2026-10-20", "subject": "Математика",
                "kind": "Экзамен", "subgroup": 1,
            }], "session-import-hash")
            self.assertEqual(
                await repo.session_start_day(group["id"], "2026-10-14", 1),
                "2026-10-20",
            )
            await db.close()
        asyncio.run(go())

    def test_generic_last_pair_before_exam_uses_latest_group_lesson(self):
        async def go():
            db = Database("sqlite:///:memory:")
            await db.connect()
            await migrate(db)
            repo = Repo(db)
            await repo.load_settings()
            group = await repo.get_or_create_group("ИС-11")
            await repo.ensure_user(701)
            await repo.update_user(701, group_id=group["id"], subgroup=1)
            await repo.apply_lessons([
                LessonRec("ИС-11", "2026-10-17", 1, "09:00", "10:30",
                          "Физика", "Иванов И. И.", "310", "Лекция", 1),
                LessonRec("ИС-11", "2026-10-19", 2, "11:00", "12:30",
                          "Математика", "Петров П. П.", "215", "Практика", 1),
                LessonRec("ИС-11", "2026-10-19", 3, "14:00", "15:00",
                          "Математика", "Петров П. П.", "215", "Консультация", 1),
                LessonRec("ИС-11", "2026-10-20", 1, "09:00", "10:30",
                          "Математика", "Петров П. П.", "215", "Зачёт", 1),
            ], manual=False)
            user = await repo.get_user(701)
            cfg = Settings("x", 1, "sqlite:///:memory:", "Asia/Novosibirsk",
                           "https://sgugit.ru/raspisanie", 30, "/tmp/bk", "INFO")
            ctx = Ctx(repo, cfg, user, datetime(2026, 10, 14, 12, 0, tzinfo=tu.tz()))
            intent = detect_intent("последняя пара перед зачетом", ctx.today)
            self.assertEqual(intent.name, "last_subject")
            screen = await answer_intent(ctx, intent, group["id"], subgroup=1, allow_kb=False)
            self.assertIn("19 октября", screen.text)
            self.assertIn("Математика", screen.text)
            await db.close()
        asyncio.run(go())


    def test_last_lesson_and_last_lecture_are_selected_from_schedule(self):
        async def go():
            db = Database("sqlite:///:memory:")
            await db.connect()
            await migrate(db)
            repo = Repo(db)
            await repo.load_settings()
            group = await repo.get_or_create_group("ИС-11")
            await repo.ensure_user(700)
            await repo.update_user(700, group_id=group["id"], subgroup=1)
            await repo.apply_lessons([
                LessonRec("ИС-11", "2026-10-12", 1, "09:00", "10:30",
                          "Математика", "Иванов И. И.", "310", "Лекция", 1),
                LessonRec("ИС-11", "2026-10-15", 2, "11:00", "12:30",
                          "Математика", "Петров П. П.", "215", "Практика", 1),
                LessonRec("ИС-11", "2026-10-16", 3, "13:00", "14:30",
                          "Математика", "", "", "Лекция", 2),
                LessonRec("ИС-11", "2026-10-20", 1, "09:00", "10:30",
                          "Математика", "Иванов И. И.", "310", "Экзамен", 1),
                LessonRec("ИС-11", "2026-10-22", 2, "11:00", "12:30",
                          "Математика", "Петров П. П.", "215", "Практика", 1),
            ], manual=False)
            user = await repo.get_user(700)
            cfg = Settings("x", 1, "sqlite:///:memory:", "Asia/Novosibirsk",
                           "https://sgugit.ru/raspisanie", 30, "/tmp/bk", "INFO")
            ctx = Ctx(repo, cfg, user, datetime(2026, 10, 14, 12, 0, tzinfo=tu.tz()))

            intent = detect_intent("последняя пара по математике", ctx.today,
                                   [("математика", "Математика")])
            self.assertEqual(intent.name, "last_subject")
            screen = await answer_intent(ctx, intent, group["id"], subgroup=1)
            self.assertIn("15 октября", screen.text)
            self.assertIn("практика", screen.text.casefold())

            intent = detect_intent("последняя лекция по математике", ctx.today,
                                   [("математика", "Математика")])
            screen = await answer_intent(ctx, intent, group["id"], subgroup=1)
            self.assertIn("12 октября", screen.text)
            self.assertIn("лекция", screen.text.casefold())
            self.assertNotIn("Петров", screen.text)

            # Without a published assessment date, do not invent a "last before session" answer.
            second_group = await repo.get_or_create_group("ПР-11")
            await repo.apply_lessons([
                LessonRec("ПР-11", "2026-10-13", 1, "09:00", "10:30",
                          "Математика", "Иванов И. И.", "310", "Лекция", None),
                LessonRec("ПР-11", "2026-10-14", 2, "15:00", "16:30",
                          "Математика", "Петров П. П.", "215", "Практика", None),
            ], manual=False)
            fallback_intent = detect_intent("последняя пара по математике", ctx.today,
                                            [("математика", "Математика")])
            screen = await answer_intent(ctx, fallback_intent, second_group["id"], subgroup=None)
            self.assertIn("Даты ближайших зачётов и экзаменов ещё не опубликованы", screen.text)
            self.assertNotIn("13 октября", screen.text)
            self.assertNotIn("Петров", screen.text)
            await db.close()

        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
