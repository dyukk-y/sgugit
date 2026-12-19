"""«📱 Виджет на телефон»: кнопка в настройках, инструкция, личный код и сервер виджета.

Расписание из tests/test_flows: пары 14, 15, 16, 21, 22 октября 2026 в 08:30, 10:15 и 14:00–15:35.
14 октября — среда, 16-е — пятница, 17–20 пар нет.
"""
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta

from aiohttp.test_utils import TestClient, TestServer

from app import timeutil as tu, widget_server
from app.bot import runtime
from app.services import widget
from tests.test_flows import CFG, NOW, Sim, datas, run, texts

BASE = "https://example.com"
WCFG = replace(CFG, widget_url=BASE)


def at(day: str, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime.fromisoformat(day).replace(hour=h, minute=m, tzinfo=tu.tz())


async def do(s, uid, now=NOW, cfg=WCFG, **kw):
    return await runtime.process(s.repo, cfg, uid, f"user{uid}", f"User{uid}", services=s.svc, now=now, **kw)


def buttons(out):
    return [b for row in (out.screen.kb if out.screen else []) for b in row]


def copied(out) -> str:
    return next(b.copy for b in buttons(out) if b.copy)


def token_of(code: str) -> str:
    return code.split('"')[1]


class SettingsButtonTests(unittest.TestCase):
    def test_button_sits_right_under_help_and_support(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await do(s, 100, callback="me:menu")
            rows = [[b.data for b in row] for row in out.screen.kb]
            help_row = rows.index(["me:help", "me:fb"])
            self.assertEqual(rows[help_row + 1], ["me:wg"])
            self.assertEqual(out.screen.kb[help_row + 1][0].text, "📱 Виджет на телефон")
            await s.db.close()
        run(go())

    def test_switch_hides_button_and_screens(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.repo.set_setting("ui_widget", "0")
            self.assertNotIn("me:wg", datas(await do(s, 100, callback="me:menu")))
            out = await do(s, 100, callback="me:wg:ios")
            self.assertTrue(out.alert)
            await s.db.close()
        run(go())

    def test_choice_of_phone(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await do(s, 100, callback="me:wg")
            self.assertIn("Какой у вас телефон?", texts(out))
            self.assertIn("me:wg:ios", datas(out))
            self.assertIn("me:wg:and", datas(out))
            self.assertIn("me:menu", datas(out))             # назад — в настройки
            await s.db.close()
        run(go())

    def test_without_server_address_feature_explains_itself(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await do(s, 100, cfg=CFG, callback="me:wg:ios")
            self.assertTrue(out.alert)
            self.assertIn("недоступен", out.toast)
            await s.db.close()
        run(go())


def android_token(code: str) -> str:
    return code.rsplit("&k=", 1)[1]


class AndroidInstructionTests(unittest.TestCase):
    def test_instruction_has_download_copy_and_personal_code(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await do(s, 100, callback="me:wg:and")
            text = texts(out)
            for step in ("1. Скачайте приложение", "2. Установите его", "3. Подключите расписание",
                         "4. Добавьте виджет"):
                self.assertIn(step, text)
            self.assertIn("me:wg:apk", datas(out))
            code = copied(out)
            self.assertEqual(code, f"sgugitbot://link?u=https%3A%2F%2Fexample.com&k={android_token(code)}")
            token = android_token(code)
            self.assertTrue(widget.TOKEN_RE.fullmatch(token))
            self.assertEqual(int((await s.repo.widget_owner(token))["user_id"]), 100)
            self.assertNotIn(token, text)
            self.assertIn("me:wg", datas(out))
            # Один ключ на человека: iPhone и Android показывают одно расписание по одному коду.
            ios = token_of(copied(await do(s, 100, callback="me:wg:ios")))
            self.assertEqual(ios, token)
            await s.db.close()
        run(go())

    def test_apk_is_sent_as_file_with_checksum(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await do(s, 100, callback="me:wg:apk")
            name, blob, caption = out.file
            self.assertEqual(name, widget.APK_NAME)
            self.assertTrue(name.endswith(".apk"))
            self.assertEqual(blob[:2], b"PK")                   # APK — это zip
            import hashlib
            self.assertIn(hashlib.sha256(blob).hexdigest(), caption)
            self.assertLessEqual(len(caption), 1024)
            await s.db.close()
        run(go())

    def test_apk_missing_is_explained(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            orig = widget.APK_PATH
            widget.APK_PATH = orig.with_name("нет-такого.apk")
            try:
                out = await do(s, 100, callback="me:wg:apk")
            finally:
                widget.APK_PATH = orig
            self.assertTrue(out.alert)
            self.assertIsNone(out.file)
            await s.db.close()
        run(go())

    def test_preview_and_text_code_return_to_android(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            self.assertIn("me:wg:look:and", datas(await do(s, 100, callback="me:wg:and")))
            out = await do(s, 100, callback="me:wg:look:and")
            self.assertEqual(out.screen.photo_path, str(widget.ANDROID_PREVIEW_PATH))
            self.assertTrue(widget.ANDROID_PREVIEW_PATH.is_file())
            self.assertLessEqual(len(texts(out)), 1024)
            self.assertIn("me:wg:and", datas(out))
            code = copied(await do(s, 100, callback="me:wg:and"))
            out = await do(s, 100, callback="me:wg:txt:and")
            self.assertIn(code, texts(out).replace("&amp;", "&"))
            self.assertIn("me:wg:and", datas(out))
            await s.db.close()
        run(go())

    def test_new_code_stays_on_android_screen(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            old = android_token(copied(await do(s, 100, callback="me:wg:and")))
            out = await do(s, 100, callback="me:wg:new:and")
            self.assertIn("me:wg:new:y:and", datas(out))
            self.assertIn("me:wg:and", datas(out))              # «Отмена» — обратно к Android
            self.assertIsNotNone(await s.repo.widget_owner(old))
            out = await do(s, 100, callback="me:wg:new:y:and")
            new = android_token(copied(out))
            self.assertNotEqual(new, old)
            self.assertIn("me:wg:apk", datas(out))
            self.assertIsNone(await s.repo.widget_owner(old))
            await s.db.close()
        run(go())

    def test_start_link_from_app_opens_android_screen(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await do(s, 100, command="start", args="wa")
            self.assertIn("me:wg:apk", datas(out))
            # Новичку — обычная регистрация: виджету нужна группа.
            out = await do(s, 300, command="start", args="wa")
            self.assertNotIn("me:wg:apk", datas(out))
            await s.db.close()
        run(go())

    def test_code_format_matches_app_parser(self):
        code = widget.android_code("AbCdEfGh_123-xyz", "https://bot.example.com:8443")
        self.assertEqual(code, "sgugitbot://link?u=https%3A%2F%2Fbot.example.com%3A8443&k=AbCdEfGh_123-xyz")
        self.assertLessEqual(len(widget.android_code("a" * 16, "https://" + "x" * 150 + ".example.com")), 256)


class WidgetLookTests(unittest.TestCase):
    """Оформление: шаги — карточками Rich Messages, обычный HTML — запасной вид."""

    def test_instructions_are_rich_cards(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            for cb, steps in (("me:wg:ios", 5), ("me:wg:and", 4)):
                scr = (await do(s, 100, callback=cb)).screen
                self.assertTrue(scr.rich)
                self.assertEqual(scr.rich_html.count("<details open>"), steps, cb)
                self.assertEqual(scr.rich_html.count("</details>"), steps, cb)
                self.assertIn("<blockquote>Готово ✨", scr.rich_html)
                self.assertIn("<footer><i>🔒 Код личный", scr.rich_html)
                self.assertTrue(scr.rich_html.startswith("<p><b>"))
                # Ключ не светится ни в одном из видов экрана.
                token = await s.repo.widget_token(100)
                self.assertNotIn(token, scr.rich_html + scr.text)
            choice = (await do(s, 100, callback="me:wg")).screen
            self.assertIn("<blockquote>Какой у вас телефон?</blockquote>", choice.rich_html)
            await s.db.close()
        run(go())

    def test_rich_html_reaches_telegram(self):
        from app.bot import tg
        from app.bot.core import Screen
        own = Screen("<b>Заголовок</b>\nтекст", rich_html="<p>своя разметка</p>")
        self.assertEqual(tg._rich_html(own, own.text), "<p>своя разметка</p>")
        plain = Screen("<b>Заголовок</b>\nтекст")
        self.assertIn("<p><b>Заголовок</b></p>", tg._rich_html(plain, plain.text))

    def test_buttons(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            for cb in ("me:wg:ios", "me:wg:and"):
                kb = (await do(s, 100, callback=cb)).screen.kb
                labels = [b.text for row in kb for b in row]
                self.assertEqual(labels[0], "👀 Как выглядит виджет")
                self.assertIn("📋 Скопировать код", labels)
                self.assertIn("📄 Код текстом", labels)
                self.assertIn("🔄 Новый код", labels)
                for row in kb:                                   # не больше двух кнопок в ряд: читается на любом телефоне
                    self.assertLessEqual(len(row), 2)
                    for b in row:
                        self.assertLessEqual(len(b.text), 40, b.text)
                copy = next(b for row in kb for b in row if b.copy)
                self.assertEqual(copy.style, "primary")
            kb = (await do(s, 100, callback="me:wg:and")).screen.kb
            apk = next(b for row in kb for b in row if b.data == "me:wg:apk")
            self.assertRegex(apk.text, r"^⬇️ Скачать приложение · \d+ КБ$")
            await s.db.close()
        run(go())

    def test_code_text_is_plain_message(self):
        # Код в обычном сообщении: Telegram копирует <code> одним нажатием.
        async def go():
            s = await Sim().setup(); await s.register(100)
            for cb in ("me:wg:txt", "me:wg:txt:and"):
                self.assertFalse((await do(s, 100, callback=cb)).screen.rich, cb)
            await s.db.close()
        run(go())

    def test_apk_version_matches_app(self):
        src = (widget.ANDROID_DIR / "src/com/sgugitbot/widget/BuildInfo.java").read_text(encoding="utf-8")
        self.assertIn(f"VERSION_CODE = {widget.ANDROID_VERSION};", src)
        self.assertIn(f'VERSION_NAME = "{widget.ANDROID_VERSION_NAME}";', src)

    def test_apk_size_label(self):
        self.assertRegex(widget.apk_size(), r"^\d+ КБ$")
        orig = widget.APK_PATH
        widget.APK_PATH = orig.with_name("нет-такого.apk")
        try:
            self.assertEqual(widget.apk_size(), "")
        finally:
            widget.APK_PATH = orig


class IphoneInstructionTests(unittest.TestCase):
    def test_instruction_has_store_copy_and_personal_code(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await do(s, 100, callback="me:wg:ios")
            text = texts(out)
            for step in ("1. Установите Scriptable", "2. Скопируйте код", "3. Вставьте код", "4. Добавьте виджет",
                         "5. Выберите скрипт"):
                self.assertIn(step, text)
            self.assertTrue(any(b.url == widget.APP_STORE_URL for b in buttons(out)))
            code = copied(out)
            self.assertLessEqual(len(code), 256)
            self.assertIn(f"{BASE}/w/w.js", code)
            token = token_of(code)
            self.assertTrue(widget.TOKEN_RE.fullmatch(token))
            self.assertEqual(int((await s.repo.widget_owner(token))["user_id"]), 100)
            self.assertNotIn(token, text)                      # код не светится в тексте сообщения
            # Тот же код при повторном открытии: виджет, уже стоящий на телефоне, не ломается.
            self.assertEqual(copied(await do(s, 100, callback="me:wg:ios")), code)
            self.assertIn("me:wg", datas(out))
            await s.db.close()
        run(go())

    def test_preview_picture(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            self.assertIn("me:wg:look", datas(await do(s, 100, callback="me:wg:ios")))
            out = await do(s, 100, callback="me:wg:look")
            self.assertTrue(out.screen.photo_path.endswith("preview.jpg"))
            self.assertTrue(widget.PREVIEW_PATH.is_file())
            self.assertLessEqual(len(texts(out)), 1024)          # подпись к фото в Telegram
            self.assertIn("me:wg:ios", datas(out))
            await s.db.close()
        run(go())

    def test_code_as_text_for_old_telegram(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            code = copied(await do(s, 100, callback="me:wg:ios"))
            out = await do(s, 100, callback="me:wg:txt")
            self.assertIn("<pre>", texts(out))
            self.assertIn(token_of(code), texts(out))
            self.assertIn("me:wg:ios", datas(out))
            await s.db.close()
        run(go())

    def test_new_code_asks_first_then_replaces_old(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            old = token_of(copied(await do(s, 100, callback="me:wg:ios")))
            out = await do(s, 100, callback="me:wg:new")
            self.assertIn("me:wg:new:y", datas(out))
            self.assertIsNotNone(await s.repo.widget_owner(old))   # пока не подтвердили — старый работает
            out = await do(s, 100, callback="me:wg:new:y")
            new = token_of(copied(out))
            self.assertNotEqual(new, old)
            self.assertIsNone(await s.repo.widget_owner(old))
            self.assertTrue(out.alert)
            await s.db.close()
        run(go())

    def test_codes_are_personal(self):
        async def go():
            s = await Sim().setup(); await s.register(100); await s.register(101, fio="Кузнецов Пётр Ильич")
            a = token_of(copied(await do(s, 100, callback="me:wg:ios")))
            b = token_of(copied(await do(s, 101, callback="me:wg:ios")))
            self.assertNotEqual(a, b)
            await s.db.close()
        run(go())

    def test_forget_me_kills_the_code(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            token = token_of(copied(await do(s, 100, callback="me:wg:ios")))
            await s.repo.forget_user(100)
            self.assertIsNone(await s.repo.widget_owner(token))
            await s.db.close()
        run(go())

    def test_loader_fits_copy_button(self):
        self.assertLessEqual(len(widget.loader_code("A" * 16, BASE)), widget.COPY_LIMIT)


class WidgetServerTests(unittest.TestCase):
    async def client(self, s, now=NOW):
        c = TestClient(TestServer(widget_server.build_app(s.repo, BASE, now=lambda: now)))
        await c.start_server()
        return c

    def test_script_is_served_with_server_address(self):
        async def go():
            s = await Sim().setup()
            c = await self.client(s)
            r = await c.get("/w/w.js")
            self.assertEqual(r.status, 200)
            body = await r.text()
            self.assertIn(widget.SCRIPT_MARK, body)          # по этой строке загрузчик узнаёт виджет
            self.assertIn(f'const API = "{BASE}/w/";', body)
            self.assertTrue(body.startswith("(async () => {"))
            await c.close(); await s.db.close()
        run(go())

    def test_schedule_by_code(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            token = await s.repo.widget_token(100)
            c = await self.client(s)
            r = await c.get(f"/w/{token}")
            self.assertEqual(r.status, 200)
            data = await r.json()
            self.assertEqual(data["group"], "ИС-11")
            self.assertEqual(data["days"][0]["date"], "2026-10-14")
            first = data["days"][0]["lessons"][0]
            self.assertEqual((first["subject"], first["start"], first["end"], first["room"], first["status"]),
                             ("Математика", "08:30", "10:05", "310", "ok"))
            self.assertEqual(datetime.fromisoformat(first["starts_at"]), at("2026-10-14", "08:30"))
            self.assertEqual([d["date"] for d in data["days"]],
                             ["2026-10-14", "2026-10-15", "2026-10-16", "2026-10-21", "2026-10-22"])
            self.assertIn("hw_pending", data)
            self.assertEqual(data["horizon"], "2026-10-28")  # сегодня + 14 дней: дальше пары не точные
            await c.close(); await s.db.close()
        run(go())

    def test_unknown_or_revoked_code_gets_message(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            token = await s.repo.widget_token(100)
            await s.repo.widget_token(100, reset=True)
            c = await self.client(s)
            for path in (f"/w/{token}", "/w/not-a-real-code-at-all", "/w/x"):
                data = await (await c.get(path)).json()
                self.assertIn("message", data, path)
                self.assertNotIn("days", data)
            await c.close(); await s.db.close()
        run(go())

    def test_stopped_bot_and_no_group(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            token = await s.repo.widget_token(100)
            c = await self.client(s)
            await s.repo.update_user(100, bot_blocked=1)
            data = await (await c.get(f"/w/{token}")).json()
            self.assertEqual(data["message"]["title"], "Бот остановлен")
            await s.repo.update_user(100, bot_blocked=0, group_id=None)
            data = await (await c.get(f"/w/{token}")).json()
            self.assertIn("группу", data["message"]["title"])
            await c.close(); await s.db.close()
        run(go())

    def test_cancelled_pair_is_marked(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            gid = (await s.repo.get_user(100))["group_id"]
            await s.repo.db.execute(
                "INSERT INTO group_schedule_changes (group_id, chat_id, day, lesson_num, subject, action, start_t, "
                "end_t, author_id, author_label, source_message_id, status, created_at) VALUES "
                "(?, -1, '2026-10-14', 3, 'История', 'cancel', '14:00', '15:35', 100, 'староста', 1, 'applied', 0)", gid)
            token = await s.repo.widget_token(100)
            c = await self.client(s)
            data = await (await c.get(f"/w/{token}")).json()
            history = data["days"][0]["lessons"][2]
            self.assertEqual((history["subject"], history["status"]), ("История", "cancelled"))
            await c.close(); await s.db.close()
        run(go())

    def test_key_in_header(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            token = await s.repo.widget_token(100)
            c = await self.client(s)
            r = await c.get("/w/s", headers={widget.KEY_HEADER: token})
            self.assertEqual(r.status, 200)
            data = await r.json()
            self.assertEqual(data["group"], "ИС-11")
            self.assertEqual(data["apps"], {"android": widget.ANDROID_VERSION})
            self.assertEqual(r.headers["Cache-Control"], "no-store")
            self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
            # Чужой или сброшенный ключ в заголовке — сообщение, как и в адресе.
            data = await (await c.get("/w/s", headers={widget.KEY_HEADER: "A" * 16})).json()
            self.assertIn("message", data)
            await c.close(); await s.db.close()
        run(go())

    def test_missing_header_does_not_wipe_widget(self):
        # Прокси срезал заголовок: ответ без message (иначе виджет стёр бы расписание) —
        # клиенты по коду no_key повторяют запрос с ключом в адресе.
        async def go():
            s = await Sim().setup()
            c = await self.client(s)
            r = await c.get("/w/s")
            self.assertEqual(r.status, 400)
            data = await r.json()
            self.assertEqual(data, {"error": "no_key"})
            await c.close(); await s.db.close()
        run(go())

    def test_guessing_keys_is_cut_off(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            token = await s.repo.widget_token(100)
            c = await self.client(s)
            ip = {"X-Forwarded-For": "203.0.113.7"}
            for i in range(widget_server.MISS_PER_IP):
                r = await c.get(f"/w/guess{i:011d}xx", headers=ip)
                self.assertEqual(r.status, 200)
            r = await c.get(f"/w/{token}", headers=ip)       # дальше с этого адреса — только 429, даже верный ключ
            self.assertEqual(r.status, 429)
            self.assertNotIn("message", await r.json())        # и виджет не сотрёт расписание
            r = await c.get(f"/w/{token}", headers={"X-Forwarded-For": "198.51.100.1"})
            self.assertEqual(r.status, 200)                    # соседей по сети это не задевает
            await c.close(); await s.db.close()
        run(go())

    def test_one_campus_ip_serves_many_students(self):
        # Общежитие: сотни телефонов за одним адресом. Лимит по адресу не должен их душить.
        async def go():
            s = await Sim().setup()
            uids = list(range(200, 260))
            for uid in uids:
                await s.register(uid, fio=f"Студентов Иван {uid}")
            tokens = [await s.repo.widget_token(uid) for uid in uids]
            c = await self.client(s)
            nat = {"X-Forwarded-For": "192.0.2.10"}
            for token in tokens:
                r = await c.get("/w/s", headers={**nat, widget.KEY_HEADER: token})
                self.assertEqual(r.status, 200)
            await c.close(); await s.db.close()
        run(go())

    def test_one_key_is_limited(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            token = await s.repo.widget_token(100)
            c = await self.client(s)
            codes = [(await c.get("/w/s", headers={widget.KEY_HEADER: token})).status
                     for _ in range(widget_server.RATE_PER_KEY + 1)]
            self.assertEqual(codes[:-1], [200] * widget_server.RATE_PER_KEY)
            self.assertEqual(codes[-1], 429)
            await c.close(); await s.db.close()
        run(go())

    def test_rate_limit(self):
        limit = widget_server.RateLimit(limit=2, window=60)
        self.assertTrue(limit.allow("ip", 0))
        self.assertTrue(limit.allow("ip", 1))
        self.assertFalse(limit.allow("ip", 2))
        self.assertTrue(limit.allow("other", 2))
        self.assertTrue(limit.allow("ip", 61))
        self.assertFalse(limit.blocked("other", 62))


async def tap(s, uid, payload, now):
    return await do(s, uid, now=now, command="start", args=payload)


def opened_day(out) -> date:
    """День, который показывает экран: его соседи — в кнопках «‹ вчера» и «завтра ›»."""
    days = sorted({d[4:14] for d in datas(out) if d and d.startswith("s:d:20")})
    prev, nxt = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
    assert nxt - prev == timedelta(days=2), days
    return prev + timedelta(days=1)


class WidgetTapTests(unittest.TestCase):
    """Нажатие на виджет: t.me/бот?start=d20261015 | dn | hw | menu."""

    def check(self, payload, now, expected):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await tap(s, 100, payload, now)
            self.assertEqual(opened_day(out), date.fromisoformat(expected), payload)
            await s.db.close()
        run(go())

    def test_future_day_opens_as_is(self):
        self.check("d20261015", at("2026-10-14", "12:00"), "2026-10-15")
        self.check("d20261021", at("2026-10-14", "12:00"), "2026-10-21")

    def test_today_while_pairs_remain(self):
        self.check("dn", at("2026-10-14", "07:00"), "2026-10-14")         # до первой пары
        self.check("dn", at("2026-10-14", "15:00"), "2026-10-14")         # идёт последняя пара
        self.check("d20261014", at("2026-10-14", "12:00"), "2026-10-14")  # перерыв, впереди 14:00

    def test_after_last_pair_opens_next_study_day(self):
        self.check("dn", at("2026-10-14", "15:35"), "2026-10-15")
        self.check("d20261014", at("2026-10-14", "20:00"), "2026-10-15")  # виджет не успел обновиться

    def test_weekend_and_gaps_are_skipped(self):
        self.check("dn", at("2026-10-16", "18:00"), "2026-10-21")         # пятница вечером → среда
        self.check("dn", at("2026-10-18", "10:00"), "2026-10-21")         # воскресенье

    def test_stale_or_broken_links_fall_back_to_smart_day(self):
        self.check("d20261013", at("2026-10-14", "12:00"), "2026-10-14")  # вчерашний день
        self.check("d20261013", at("2026-10-14", "18:00"), "2026-10-15")
        self.check("d20261340", at("2026-10-14", "12:00"), "2026-10-14")  # нет такой даты
        self.check("d20271014", at("2026-10-14", "12:00"), "2026-10-14")  # слишком далеко

    def test_no_pairs_ahead_opens_tomorrow(self):
        self.check("dn", at("2026-10-22", "18:00"), "2026-10-23")

    def test_homework_and_menu(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await tap(s, 100, "hw", at("2026-10-14", "12:00"))
            self.assertTrue(any(d and d.startswith("h:") for d in datas(out)), datas(out))
            out = await tap(s, 100, "menu", at("2026-10-14", "12:00"))
            self.assertIn("s:d:today", datas(out))
            await s.db.close()
        run(go())

    def test_new_user_gets_registration(self):
        async def go():
            s = await Sim().setup()
            out = await tap(s, 300, "d20261015", at("2026-10-14", "12:00"))
            self.assertFalse(any(d and d.startswith("s:d:20") for d in datas(out)))
            self.assertTrue(texts(out))
            await s.db.close()
        run(go())

    def test_link_survives_consent(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.repo.set_setting("consent_required", "1")
            await s.repo.update_user(100, consent_at=0, consent_ver="")
            now = at("2026-10-14", "20:00")
            out = await tap(s, 100, "dn", now)
            self.assertIn("pd:ok:dn", datas(out))
            out = await do(s, 100, now=now, callback="pd:ok:dn")
            self.assertEqual(opened_day(out), date(2026, 10, 15))
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
