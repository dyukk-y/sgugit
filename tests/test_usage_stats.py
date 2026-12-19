"""Статистика: сколько человек открывали личный кабинет и пользуются виджетами."""
import json
import unittest

from aiohttp.test_utils import TestClient, TestServer

from app import timeutil as tu, widget_server
from tests.test_flows import NOW, Sim, run, texts
from tests.test_widget import BASE

KEY = widget_server.internal_key("123:abc")


async def client(s, key=KEY):
    c = TestClient(TestServer(widget_server.build_app(s.repo, BASE, now=lambda: NOW, stats_key=key)))
    await c.start_server()
    return c


def line(text: str, start: str) -> str:
    return next(x for x in text.splitlines() if x.startswith(start))


class CabinetCountTests(unittest.TestCase):
    def test_open_and_login_are_counted_once_per_person(self):
        async def go():
            s = await Sim().setup()
            await s.repo.cabinet_seen(500, "open")
            await s.repo.cabinet_seen(500, "open")
            await s.repo.cabinet_seen(501, "login")       # вход без отдельной отметки «открыл»
            await s.repo.cabinet_seen(502, "open")
            st = await s.repo.cabinet_stats()
            self.assertEqual((st["opened"], st["opened_day"], st["opened_week"]), (3, 3, 3))
            self.assertEqual((st["logged"], st["logged_week"]), (1, 1))
            self.assertGreater(st["since"], 0)
            # Давние визиты — в «всего», но не в «за неделю»; первый вход не перетирается.
            old = tu.now_ts() - 30 * 86400
            await s.repo.db.execute("UPDATE cabinet_visits SET first_open = ?, last_open = ?, first_login = ?, "
                                    "last_login = ? WHERE user_id = 501", old, old, old, old)
            await s.repo.cabinet_seen(501, "open")
            row = await s.repo.db.fetchone("SELECT * FROM cabinet_visits WHERE user_id = 501")
            self.assertEqual((row["first_open"], row["first_login"], row["last_login"]), (old, old, old))
            st = await s.repo.cabinet_stats()
            self.assertEqual((st["logged"], st["logged_week"], st["opened_week"]), (1, 0, 3))
            await s.repo.forget_user(500)                  # «Удалить мои данные» стирает и отметку
            self.assertEqual((await s.repo.cabinet_stats())["opened"], 2)
            await s.db.close()
        run(go())

    def test_only_signed_marks_from_miniapp_are_accepted(self):
        async def go():
            s = await Sim().setup()
            c = await client(s)
            ok = {"X-Internal-Key": KEY}
            self.assertEqual((await c.post("/internal/cabinet", json={"uid": 7, "event": "open"})).status, 403)
            r = await c.post("/internal/cabinet", json={"uid": 7, "event": "open"}, headers={"X-Internal-Key": "0" * 64})
            self.assertEqual(r.status, 403)
            for bad in ({"uid": "7", "event": "open"}, {"uid": 0, "event": "open"}, {"uid": True, "event": "open"},
                        {"uid": 7, "event": "drop"}, {"uid": 2 ** 60, "event": "open"}, [], "x"):
                r = await c.post("/internal/cabinet", data=json.dumps(bad), headers=ok)
                self.assertEqual(r.status, 400, bad)
            self.assertEqual((await c.post("/internal/cabinet", data=b"{", headers=ok)).status, 400)
            self.assertEqual((await c.post("/internal/cabinet", json={"uid": 7, "event": "open"}, headers=ok)).status, 204)
            self.assertEqual((await c.post("/internal/cabinet", json={"uid": 7, "event": "login"}, headers=ok)).status, 204)
            st = await s.repo.cabinet_stats()
            self.assertEqual((st["opened"], st["logged"]), (1, 1))
            self.assertEqual((await c.get("/internal/cabinet")).status, 405)
            await c.close()
            # Без ключа (BOT_TOKEN не задан) отметки не принимаются вовсе.
            c = await client(s, key="")
            r = await c.post("/internal/cabinet", json={"uid": 8, "event": "open"}, headers={"X-Internal-Key": ""})
            self.assertEqual(r.status, 403)
            await c.close(); await s.db.close()
        run(go())

    def test_key_matches_miniapp(self):
        # То же значение для того же токена проверяет miniapp/tests/stats.test.js.
        self.assertEqual(KEY, "527071b1e61eeb8cf51764efde8d928c73fecd68bf16f2fb0f7ec2c76649ae30")
        self.assertEqual(widget_server.internal_key(""), "")


class AdminStatsTests(unittest.TestCase):
    def test_stats_screen_shows_cabinet_and_widgets(self):
        async def go():
            s = await Sim().setup()
            await s.do(1, command="start")
            text = texts(await s.do(1, callback="ad:stats"))
            self.assertIn("счёт начнётся с первого открытия", text)
            self.assertIn("Открывали: 0", text)
            for uid in (100, 101, 102):
                await s.register(uid)
                await s.repo.widget_token(uid)
            await s.repo.widget_touch(100, placed=True)                 # iPhone на экране
            await s.repo.widget_touch(101, placed=True, phone="and")    # Android на экране
            await s.repo.widget_touch(102)                              # код вставлен, виджета нет
            await s.repo.set_widget_bg(100, b"\xff\xd8jpeg")
            await s.repo.cabinet_seen(100, "open")
            await s.repo.cabinet_seen(101, "login")
            text = texts(await s.do(1, callback="ad:stats"))
            self.assertIn("👤 Личный кабинет</b> · считаем с", text)
            self.assertEqual(line(text, "Открывали:"), "Открывали: 2 · за неделю: 2 · за сутки: 2")
            self.assertEqual(line(text, "Входили"), "Входили в кабинет вуза: 1 · за неделю: 1")
            self.assertEqual(line(text, "На экране"), "На экране телефона: 2 (iPhone: 1 · Android: 1)")
            self.assertEqual(line(text, "Подключены"),
                             "Подключены (забирали расписание за неделю): 3 · выдано кодов: 3")
            self.assertEqual(line(text, "Со своим фото"), "Со своим фото на фоне: 1")
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
