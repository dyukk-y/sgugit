import asyncio
import unittest
from datetime import datetime

from app import timeutil as tu
from app.config import Settings
from app.bot.core import Ctx
from app.bot.logic_user import session_screen, session_day_screen, session_all_screen, on_cb_me
from app.db.core import Database
from app.db.repo import Repo
from app.db.schema import migrate
from app.models import LessonRec
from app.services.notifier import Notifier


class SessionReminders(unittest.TestCase):
    def test_reminders_are_opt_in_and_deduplicated(self):
        async def go():
            db = Database("sqlite:///:memory:")
            await db.connect()
            await migrate(db)
            repo = Repo(db)
            await repo.load_settings()
            await repo.ensure_user(501)
            group = await repo.get_or_create_group("ИС-11")
            await repo.update_user(501, group_id=group["id"])

            # The migration default must leave notifications disabled for existing/new users.
            user = await repo.get_user(501)
            self.assertEqual(user["session_notify"], 0)

            exam = LessonRec(
                "ИС-11", "2026-10-14", 1, "09:00", "10:30",
                "Математика", "Иванов И. И.", "310", "Экзамен", None,
            )
            await repo.apply_lessons([exam], manual=False)
            sent = []

            async def send(uid, screen):
                sent.append((uid, screen))
                return True

            notifier = Notifier(repo, send)
            now = datetime(2026, 10, 11, 10, 0, tzinfo=tu.tz())
            await notifier._session_reminders(now)
            self.assertEqual(sent, [])

            await repo.update_user(501, session_notify=1)
            await notifier._session_reminders(now)
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0][0], 501)
            self.assertIn("через 3 дня", sent[0][1].text)
            self.assertTrue(sent[0][1].rich)
            await notifier._session_reminders(now)
            self.assertEqual(len(sent), 1)
            await db.close()

        asyncio.run(go())



class SessionDateBoundaryTests(unittest.TestCase):
    def test_last_lesson_is_not_guessed_without_published_session_dates(self):
        async def go():
            from app.bot.logic_schedule import answer_intent
            from app.services.nlu import Intent
            db = Database("sqlite:///:memory:")
            await db.connect()
            await migrate(db)
            repo = Repo(db)
            await repo.load_settings()
            await repo.ensure_user(599)
            group = await repo.get_or_create_group("ИС-11")
            await repo.update_user(599, group_id=group["id"])
            await repo.apply_lessons([
                LessonRec("ИС-11", "2026-10-10", 1, "09:00", "10:30",
                          "Математика", "Иванов И. И.", "310", "Лекция", None),
            ], manual=False)
            user = await repo.get_user(599)
            cfg = Settings("x", 1, "sqlite:///:memory:", "Asia/Novosibirsk",
                           "https://sgugit.ru/raspisanie", 30, "/tmp/bk", "INFO")
            ctx = Ctx(repo, cfg, user, datetime(2026, 10, 14, 12, 0, tzinfo=tu.tz()))
            screen = await answer_intent(ctx, Intent("last_subject", subject="Математика", lesson_kind="пара"),
                                         group["id"], None, allow_kb=False)
            self.assertIn("Даты ближайших зачётов и экзаменов ещё не опубликованы", screen.text)
            self.assertNotIn("09:00", screen.text)
            await db.close()
        asyncio.run(go())


class SessionNavigation(unittest.TestCase):
    def test_session_home_shows_dates_and_day_screen_shows_events(self):
        async def go():
            db = Database("sqlite:///:memory:")
            await db.connect()
            await migrate(db)
            repo = Repo(db)
            await repo.load_settings()
            await repo.ensure_user(502)
            group = await repo.get_or_create_group("ИС-11")
            await repo.update_user(502, group_id=group["id"])
            await repo.apply_lessons([
                LessonRec("ИС-11", "2026-10-14", 1, "09:00", "10:30",
                          "Математика", "Иванов И. И.", "310", "Экзамен", None),
                LessonRec("ИС-11", "2026-10-16", 1, "11:00", "12:30",
                          "Физика", "Петров П. П.", "215", "Зачёт", None),
            ], manual=False)
            user = await repo.get_user(502)
            cfg = Settings("x", 1, "sqlite:///:memory:", "Asia/Novosibirsk",
                           "https://sgugit.ru/raspisanie", 30, "/tmp/bk", "INFO")
            ctx = Ctx(repo, cfg, user, datetime(2026, 10, 11, 12, 0, tzinfo=tu.tz()))

            home = await session_screen(ctx)
            self.assertIn("Дней с событиями: <b>2</b>", home.text)
            self.assertNotIn("Математика", home.text)
            buttons = [button.data for row in home.kb for button in row]
            self.assertIn("me:session:day:2026-10-14", buttons)
            self.assertIn("me:session:day:2026-10-16", buttons)
            self.assertIn("me:session:all", buttons)
            self.assertTrue(home.rich)

            day = await session_day_screen(ctx, "2026-10-14")
            self.assertIn("Математика", day.text)
            self.assertNotIn("Физика", day.text)
            self.assertIn("me:session:refresh:day:2026-10-14",
                          [button.data for row in day.kb for button in row])

            full = await session_all_screen(ctx)
            self.assertIn("Математика", full.text)
            self.assertIn("Физика", full.text)
            self.assertTrue(full.rich)

            refreshed = await on_cb_me(ctx, ["session", "refresh", "day", "2026-10-14"])
            self.assertIn("Математика", refreshed.screen.text)
            self.assertEqual(refreshed.toast, "Сессия обновлена")
            await db.close()
        asyncio.run(go())

    def test_session_reminder_lead_time_can_be_changed(self):
        async def go():
            db = Database("sqlite:///:memory:")
            await db.connect()
            await migrate(db)
            repo = Repo(db)
            await repo.ensure_user(504)
            group = await repo.get_or_create_group("ИС-11")
            await repo.update_user(504, group_id=group["id"])
            user = await repo.get_user(504)
            cfg = Settings("x", 1, "sqlite:///:memory:", "Asia/Novosibirsk",
                           "https://sgugit.ru/raspisanie", 30, "/tmp/bk", "INFO")
            ctx = Ctx(repo, cfg, user, datetime(2026, 10, 11, 12, 0, tzinfo=tu.tz()))

            screen = await session_screen(ctx)
            self.assertIn("за 3 дня", screen.text)
            buttons = [button.data for row in screen.kb for button in row]
            self.assertIn("me:session:lead:0", buttons)
            self.assertIn("me:session:lead:1", buttons)
            self.assertIn("me:session:lead:3", buttons)
            self.assertIn("me:session:lead:7", buttons)

            result = await on_cb_me(ctx, ["session", "lead", "7"])
            self.assertEqual(result.toast, "Сроки напоминаний: за 1 день, за 3 дня и за 7 дней")
            self.assertEqual((await repo.get_user(504))["session_notify_days"], "1,3,7")
            self.assertIn("за 7 дней", result.screen.text)
            await db.close()

        asyncio.run(go())

    def test_invalid_or_empty_session_date_returns_home(self):
        async def go():
            db = Database("sqlite:///:memory:")
            await db.connect()
            await migrate(db)
            repo = Repo(db)
            await repo.ensure_user(503)
            group = await repo.get_or_create_group("ИС-11")
            await repo.update_user(503, group_id=group["id"])
            user = await repo.get_user(503)
            cfg = Settings("x", 1, "sqlite:///:memory:", "Asia/Novosibirsk",
                           "https://sgugit.ru/raspisanie", 30, "/tmp/bk", "INFO")
            ctx = Ctx(repo, cfg, user, datetime(2026, 10, 11, 12, 0, tzinfo=tu.tz()))
            screen = await session_day_screen(ctx, "not-a-date")
            self.assertIn("Моя сессия", screen.text)
            self.assertIn("Пока нет опубликованных дат", screen.text)
            await db.close()
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
