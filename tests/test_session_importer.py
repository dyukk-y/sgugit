import asyncio
import inspect
import unittest

from app.bot import logic_admin

from app.db.core import Database
from app.db.repo import Repo
from app.db.schema import migrate
from app.providers import session_importer


class SessionImportParser(unittest.TestCase):
    def test_admin_session_messages_use_real_line_breaks(self):
        # A doubled escape renders the two characters "\\n" in Telegram instead of a new line.
        self.assertNotIn("\\\\n", inspect.getsource(logic_admin))

    def test_csv_accepts_date_only_session_rows(self):
        raw = (
            "Группа;Дата;Дисциплина;Вид;Преподаватель;Аудитория\n"
            "ИС-11;15.12.2026;Математика;Экзамен;Иванов И.И.;310\n"
            "ИС-12;18.12.2026;История;Зачёт;;"
        ).encode("utf-8")
        events, errors, digest = session_importer.parse_file("session.csv", raw)
        self.assertEqual(errors, [])
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["day"], "2026-12-15")
        self.assertIsNone(events[0]["start"])
        self.assertEqual(events[1]["group"], "ИС-12")
        self.assertEqual(len(digest), 64)

    def test_single_exam_time_is_kept_without_inventing_end(self):
        raw = "Группа;Дата;Предмет;Время\nИС-11;15.12.2026;Математика;09:30".encode()
        events, errors, _ = session_importer.parse_file("session.csv", raw)
        self.assertEqual(errors, [])
        self.assertEqual(events[0]["start"], "09:30")
        self.assertIsNone(events[0]["end"])

    def test_yearless_date_is_not_guessed(self):
        raw = "Группа;Дата;Предмет\nИС-11;15.12;Математика".encode()
        events, errors, _ = session_importer.parse_file("session.csv", raw)
        self.assertEqual(events, [])
        self.assertTrue(errors)

    def test_ocr_table_columns_keep_whitespace(self):
        rows = session_importer._rows_from_text(
            "Группа     Дата         Дисциплина\nИС-11      15.12.2026   Математика"
        )
        self.assertEqual(rows[1], ["ИС-11", "15.12.2026", "Математика"])

    def test_ocr_fallback_recognizes_group_date_subject_line(self):
        rows = session_importer._ocr_fallback_rows("ИС-11 15.12.2026 Математика")
        self.assertEqual(rows[1], ["ИС-11", "15.12.2026", "Математика"])


class SessionEventStorage(unittest.TestCase):
    def test_imported_events_are_queryable_and_replace_range(self):
        async def go():
            db = Database("sqlite:///:memory:")
            await db.connect()
            await migrate(db)
            repo = Repo(db)
            await repo.load_settings()
            event = {"group": "ИС-11", "day": "2026-12-15", "subject": "Математика",
                     "start": None, "end": None, "kind": "Экзамен", "subgroup": None}
            count = await repo.import_session_events([event], "hash-1")
            self.assertEqual(count, 1)
            group = await repo.get_or_create_group("ИС-11")
            rows = await repo.upcoming_session_events(group["id"], "2026-12-01")
            self.assertEqual(len(rows), 1)
            self.assertIsNone(rows[0]["start_t"])
            changed = dict(event, subject="Математика (перенос)")
            await repo.import_session_events([changed], "hash-2")
            rows = await repo.upcoming_session_events(group["id"], "2026-12-01")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["subject"], "Математика (перенос)")
            await db.close()
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
