"""Страховка вокруг бэкапов: копия перед восстановлением, проверка файла, тревоги."""
import asyncio
import gzip
import json
import os
import tempfile
import unittest
from dataclasses import replace
from types import SimpleNamespace as NS

from app import timeutil as tu
from app.bot import background, runtime
from app.services import backup as bk
from tests.test_flows import CFG, Sim, datas, texts


class BackupFileTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sim = await Sim().setup()
        await self.sim.register(100)
        await self.sim.repo.db.execute(
            "INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, 'group_added', 'chat_id=-5;', ?)",
            100, tu.now_ts())

    async def asyncTearDown(self):
        await self.sim.db.close()

    async def test_backup_keeps_analytics_and_does_not_mark_db_dirty(self):
        self.sim.db.dirty = False
        _, blob = await bk.make_backup(self.sim.repo)
        self.assertFalse(self.sim.db.dirty, "чтение для бэкапа не должно запускать новый бэкап")
        data = bk.parse_backup(blob)
        self.assertEqual(len(data["tables"]["analytics_events"]), 1)

    async def test_widget_backgrounds_stay_out_of_backup_and_survive_restore(self):
        jpeg = b"\xff\xd8" + os.urandom(300_000)  # JPEG почти не сжимается — как настоящее фото
        await self.sim.repo.set_widget_bg(100, jpeg)
        _, blob = await bk.make_backup(self.sim.repo)
        self.assertLess(len(blob), 100_000, "фото фона не должно раздувать бэкап")
        data = bk.parse_backup(blob)
        self.assertNotIn("widget_backgrounds", data["tables"])
        await bk.verify_backup(blob)
        await self.sim.repo.restore(data)
        self.assertEqual(await self.sim.repo.widget_bg(100), jpeg, "восстановление не стирает фоны")

    async def test_old_backup_with_widget_backgrounds_still_restores_them(self):
        await self.sim.repo.set_widget_bg(100, b"\xff\xd8old")
        data = await self.sim.repo.dump()
        data["tables"]["widget_backgrounds"] = await self.sim.repo.db.fetchall("SELECT * FROM widget_backgrounds")
        await self.sim.repo.set_widget_bg(100, b"\xff\xd8new")
        await self.sim.repo.restore(data)
        self.assertEqual(await self.sim.repo.widget_bg(100), b"\xff\xd8old")

    async def test_verify_backup_restores_into_scratch_db(self):
        _, blob = await bk.make_backup(self.sim.repo)
        counts = await bk.verify_backup(blob)
        self.assertGreater(counts["lessons"], 0)
        self.assertEqual(counts["users"], 1)

    async def test_verify_backup_rejects_broken_file(self):
        _, blob = await bk.make_backup(self.sim.repo)
        data = bk.parse_backup(blob)
        data["tables"]["users"][0]["no_such_column"] = 1
        broken = gzip.compress(json.dumps(data).encode())
        with self.assertRaises(ValueError):
            await bk.verify_backup(broken)

    def test_diff_flags_big_shrink(self):
        lines, shrinks = bk.diff_lines({"users": 100, "lessons": 500}, {"users": 20, "lessons": 500})
        self.assertTrue(shrinks)
        self.assertIn("пользователи: 100 → 20 🔻", lines)
        _, calm = bk.diff_lines({"users": 100}, {"users": 98})
        self.assertFalse(calm)


class RestoreFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_restore_shows_diff_and_keeps_safety_copy(self):
        sim = await Sim().setup()
        await sim.register(100)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = replace(CFG, backup_dir=tmp)

            async def do(**kw):
                return await runtime.process(sim.repo, cfg, 1, "admin", "Admin", services=sim.svc, now=sim_now(), **kw)

            _, blob = await bk.make_backup(sim.repo)
            await do(callback="ad:bkr")
            out = await do(document=("b.json.gz", blob))
            self.assertIn("Сейчас → в файле", texts(out))
            self.assertIn("ad:bky", datas(out))

            await sim.repo.update_user(100, fio="Испорчено")
            out = await do(callback="ad:bky")
            self.assertIn("Восстановлено", texts(out))
            self.assertEqual((await sim.repo.get_user(100))["fio"], "Смирнова Анна Сергеевна")

            copies = [f for f in os.listdir(tmp) if f.endswith("-before-restore.json.gz")]
            self.assertEqual(len(copies), 1)
            # в страховочной копии — состояние до восстановления, с «испорченным» ФИО
            with open(os.path.join(tmp, copies[0]), "rb") as f:
                saved = bk.parse_backup(f.read())
            self.assertEqual(saved["tables"]["users"][0]["fio"], "Испорчено")
        await sim.db.close()


def sim_now():
    from tests.test_flows import NOW
    return NOW


class AlertTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sim = await Sim().setup()
        self.sent: list[str] = []

        class Bot:
            async def send_message(bot_self, chat_id, text, **kw):
                self.sent.append(text)

        self.app = NS(repo=self.sim.repo, bot=Bot(), cfg=CFG)

    async def asyncTearDown(self):
        await self.sim.db.close()

    async def test_stale_backup_alert_is_throttled(self):
        now = tu.now_ts()
        await self.sim.repo.set_setting("backup_last_ok", str(now - 30 * 3600))
        self.assertTrue(await background.check_backup_age(self.app, now))
        self.assertFalse(await background.check_backup_age(self.app, now + 3600))
        self.assertTrue(await background.check_backup_age(self.app, now + 7 * 3600))
        self.assertEqual(len(self.sent), 2)

    async def test_fresh_backup_is_quiet(self):
        await self.sim.repo.set_setting("backup_last_ok", str(tu.now_ts() - 3600))
        self.assertFalse(await background.check_backup_age(self.app))

    async def test_integrity_check_runs_once_a_week(self):
        self.assertEqual(await background.check_integrity(self.app), "ok")
        self.assertIsNone(await background.check_integrity(self.app))
        self.assertEqual(self.sent, [])


class HousekeepingTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_counters_go_but_chat_history_and_audit_stay(self):
        sim = await Sim().setup()
        old = tu.now_ts() - 200 * 86400
        for event in ("message", "callback", "group_added"):
            await sim.repo.db.execute(
                "INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (1, ?, '', ?)", event, old)
        await sim.repo.db.execute("INSERT INTO audit (ts, actor, action, details) VALUES (?, 1, 'fio_ok', '5')", old)
        await sim.repo.purge_old()
        left = {r["event"] for r in await sim.repo.db.fetchall("SELECT event FROM analytics_events")}
        self.assertEqual(left, {"group_added"})
        self.assertEqual(await sim.repo.count("audit", "action = 'fio_ok'"), 1)
        await sim.db.close()


if __name__ == "__main__":
    unittest.main()


class SessionImportDoesNotBlockTests(unittest.IsolatedAsyncioTestCase):
    async def test_bot_answers_others_while_file_is_parsed(self):
        import time
        from unittest.mock import patch

        sim = await Sim().setup()
        await sim.register(100)
        await sim.repo.set_state(1, "ad:session_import", {})

        def slow_parse(filename, data):
            time.sleep(0.6)  # имитация OCR
            return [], ["ничего не нашлось"], "x"

        with patch("app.providers.session_importer.parse_file", slow_parse):
            started = time.monotonic()
            admin = asyncio.create_task(sim.do(1, document=("scan.png", b"img")))
            await asyncio.sleep(0.05)
            await sim.do(100, command="today")  # студент не ждёт админа
            student_done = time.monotonic() - started
            out = await admin
        self.assertLess(student_done, 0.5)
        self.assertIn("Ничего не опубликовано", texts(out))
        await sim.db.close()

    async def test_huge_file_is_refused_early(self):
        sim = await Sim().setup()
        await sim.repo.set_state(1, "ad:session_import", {})
        out = await sim.do(1, document=("scan.pdf", b"0" * (16 * 1024 * 1024)))
        self.assertIn("больше 15 МБ", texts(out))
        await sim.db.close()
