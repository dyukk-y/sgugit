import asyncio
import unittest
from datetime import datetime

from app import timeutil as tu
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


if __name__ == "__main__":
    unittest.main()
