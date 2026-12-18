"""Сводка преподавателю на неделю: понедельник утром, окна, аудитории, один раз."""
import asyncio
import unittest
from datetime import date, datetime

from app import timeutil as tu
from app.db.core import Database
from app.db.repo import Repo
from app.db.schema import migrate
from app.models import LessonRec
from app.services.notifier import Notifier


def at(day, h, m):
    return datetime(2026, 10, day, h, m, tzinfo=tu.tz())


def L(group, day, num, subj, start, end, room):
    return LessonRec(group, day, num, start, end, subj, "Иванов И. И.", room, "лекция")


async def setup():
    db = Database("sqlite:///:memory:"); await db.connect(); await migrate(db)
    repo = Repo(db); await repo.load_settings()
    await repo.apply_lessons([
        # понедельник: две пары подряд, потом окно, потом поток из двух групп (это одна пара)
        L("ИС-11", "2026-10-12", 1, "Математика", "08:30", "10:05", "310"),
        L("ИС-11", "2026-10-12", 2, "Математика", "10:15", "11:50", "215"),
        L("ИС-11", "2026-10-12", 4, "Лекция", "14:00", "15:35", "101"),
        L("ГД-21", "2026-10-12", 4, "Лекция", "14:00", "15:35", "101"),
        # среда: одна пара
        L("ИС-11", "2026-10-14", 1, "Физика", "08:30", "10:05", "310"),
    ], manual=False)
    tid = (await repo.search_teachers("Иванов", limit=10))[0]["id"]
    await repo.ensure_user(77)
    await repo.set_teacher_account(77, tid)
    await repo.update_user(77, n_enabled=1, n_evening=1, n_evening_time="20:00", n_before=0)
    return db, repo


class TeacherWeekTests(unittest.TestCase):
    def test_monday_digest_once_with_windows_and_rooms(self):
        async def go():
            db, repo = await setup()
            sent = []
            async def send(uid, scr): sent.append((uid, scr))
            n = Notifier(repo, send)
            await n._teacher_week(at(12, 7, 0))        # рано
            self.assertEqual(sent, [])
            await n._teacher_week(at(12, 7, 30))
            self.assertEqual(len(sent), 1)
            uid, scr = sent[0]
            self.assertEqual(uid, 77)
            self.assertIn("12–18 октября", scr.text)
            self.assertIn("4 пары за 2 дня", scr.text)          # поток ИС-11 + ГД-21 — одна пара
            self.assertIn("<b>Пн, 12.10</b> — 3 пары, 08:30–15:35", scr.text)
            self.assertIn("☕ окно 11:50–14:00", scr.text)
            self.assertNotIn("окно 10:05", scr.text)              # перемена — не окно
            self.assertIn("📍 310, 215, 101", scr.text)
            self.assertIn("Без пар: Вт, Чт, Пт, Сб", scr.text)
            self.assertEqual(scr.kb[0][0].data, "p:week:cur")
            await n._teacher_week(at(12, 8, 0))         # второй раз не шлём
            self.assertEqual(len(sent), 1)
            await db.close()
        asyncio.run(go())

    def test_not_on_other_days_or_when_off(self):
        async def go():
            db, repo = await setup()
            sent = []
            async def send(uid, scr): sent.append(uid)
            n = Notifier(repo, send)
            await n._teacher_week(at(13, 7, 30))        # вторник
            await repo.update_user(77, n_evening=0)
            await n._teacher_week(at(12, 7, 30))        # сводки выключены у преподавателя
            await repo.update_user(77, n_evening=1)
            await repo.set_setting("teacher_week_digest", "0")
            await n._teacher_week(at(12, 7, 30))        # выключено в админке
            self.assertEqual(sent, [])
            await db.close()
        asyncio.run(go())

    def test_empty_week_is_not_sent(self):
        self.assertIsNone(Notifier.teacher_week_text(date(2026, 10, 19), []))
        cancelled = [{"day": "2026-10-19", "start_t": "08:30", "end_t": "10:05", "room": "1", "cancelled": True}]
        self.assertIsNone(Notifier.teacher_week_text(date(2026, 10, 19), cancelled))


if __name__ == "__main__":
    unittest.main()
