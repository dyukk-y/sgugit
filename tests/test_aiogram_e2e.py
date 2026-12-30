"""Сквозная проверка через настоящий aiogram: Update → Dispatcher → наши обработчики → запросы к Telegram.

Сеть подменена сессией, которая записывает методы Bot API и отвечает правдоподобными
объектами. Так ловятся ошибки склейки, которые не видны тестам runtime.process:
перехват кнопок чужим обработчиком, неверные поля кнопок, падение на rich-сообщениях.
"""
import asyncio
import unittest
from datetime import datetime

try:
    import aiogram
    from aiogram import Bot, Dispatcher
    from aiogram.client.session.base import BaseSession
    from aiogram.types import Message, Update
    REAL = not hasattr(aiogram, "_Magic")
except ImportError:  # в CI без aiogram тест просто пропускается
    REAL = False


if REAL:
    class RecordingSession(BaseSession):
        def __init__(self):
            super().__init__()
            self.calls = []
            self.next_id = 500

        async def make_request(self, bot, method, timeout=None):
            name = type(method).__name__
            self.calls.append((name, method))
            if name == "GetChatMember":
                from aiogram.types import ChatMemberMember
                return ChatMemberMember.model_validate({"status": "member", "user": _user(int(method.user_id))})
            if name.startswith(("Send", "Edit")):
                self.next_id += 1
                chat_id = getattr(method, "chat_id", 0) or 0
                return Message.model_validate({
                    "message_id": self.next_id, "date": 1700000000, "text": "ok",
                    "chat": {"id": chat_id, "type": "private" if int(chat_id) > 0 else "supergroup"},
                })
            return True

        async def close(self):
            pass

        async def stream_content(self, *a, **k):  # pragma: no cover - файлы не скачиваем
            if False:
                yield b""

        def names(self):
            return [n for n, _ in self.calls]

        def last(self, prefix):
            return next(m for n, m in reversed(self.calls) if n.startswith(prefix))


def _user(uid):
    return {"id": uid, "is_bot": False, "first_name": f"U{uid}", "username": f"u{uid}"}


@unittest.skipUnless(REAL, "нужен настоящий aiogram")
class AiogramEndToEnd(unittest.TestCase):
    def setUp(self):
        self.loop = asyncio.new_event_loop()

    def tearDown(self):
        self.loop.close()

    def run_async(self, coro):
        return self.loop.run_until_complete(coro)

    async def _app(self, consent="1"):
        from app.bot import tg
        from tests.test_flows import CFG, Sim

        sim = await Sim().setup()
        await sim.repo.set_setting("consent_required", consent)
        session = RecordingSession()
        bot = Bot("123:ABC", session=session)
        app = tg.App(bot=bot, repo=sim.repo, cfg=CFG, sender=tg.Sender(bot, sim.repo), services=sim.svc, username="testbot")
        app.services["bot"] = bot
        dp = Dispatcher()
        dp.include_router(tg.build_router(app))
        self.update_id = 0
        return sim, session, bot, dp

    async def _text(self, dp, bot, uid, text):
        self.update_id += 1
        upd = Update.model_validate({"update_id": self.update_id, "message": {
            "message_id": self.update_id, "date": int(datetime.now().timestamp()),
            "chat": {"id": uid, "type": "private"}, "from": _user(uid), "text": text}})
        await dp.feed_update(bot, upd)

    async def _press(self, dp, bot, uid, data, mid=1):
        self.update_id += 1
        upd = Update.model_validate({"update_id": self.update_id, "callback_query": {
            "id": str(self.update_id), "from": _user(uid), "chat_instance": "x", "data": data,
            "message": {"message_id": mid, "date": 1700000000, "chat": {"id": uid, "type": "private"}, "text": "old"}}})
        await dp.feed_update(bot, upd)

    @staticmethod
    def _buttons(method):
        markup = getattr(method, "reply_markup", None)
        return [b for row in (markup.inline_keyboard if markup else []) for b in row]

    def test_consent_button_reaches_consent_handler(self):
        async def go():
            sim, session, bot, dp = await self._app(consent="1")
            await self._text(dp, bot, 100, "/start")
            sent = session.last("Send")
            datas = [b.callback_data for b in self._buttons(sent)]
            self.assertIn("pd:ok", datas)
            await self._press(dp, bot, 100, "pd:ok")
            user = await sim.repo.get_user(100)
            self.assertEqual(user["consent_ver"], "1")
            await sim.db.close()
        self.run_async(go())

    def test_schedule_buttons_are_valid_for_telegram(self):
        async def go():
            sim, session, bot, dp = await self._app(consent="0")
            await sim.register(100)
            await self._press(dp, bot, 100, "s:c:2026-10")
            method = next(m for n, m in reversed(session.calls) if getattr(m, "reply_markup", None))
            buttons = self._buttons(method)
            header = next(b for b in buttons if b.text == "Пн")
            self.assertIsNotNone(header.disabled)
            self.assertIsNone(header.callback_data)
            # сериализация в JSON для Telegram не должна падать
            method.reply_markup.model_dump_json(exclude_none=True)
            await sim.db.close()
        self.run_async(go())

    def test_main_menu_and_day_render_without_errors(self):
        async def go():
            sim, session, bot, dp = await self._app(consent="0")
            await sim.register(100)
            before = len(session.calls)
            await self._text(dp, bot, 100, "/menu")
            await self._press(dp, bot, 100, "s:d:today")
            names = session.names()[before:]
            self.assertTrue(any(n.startswith(("Send", "Edit")) for n in names), names)
            styles = {getattr(b, "style", None) for n, m in session.calls[before:] for b in self._buttons(m)}
            self.assertIn("primary", styles)
            await sim.db.close()
        self.run_async(go())

    def test_every_new_button_renders(self):
        """Все новые экраны проходят через aiogram без исключений и что-то отправляют."""
        async def go():
            sim, session, bot, dp = await self._app(consent="0")
            errors = []

            async def on_error(event):
                errors.append(repr(event.exception))
                return True
            dp.errors.register(on_error)
            await sim.register(100)
            student = ["m:home", "s:d:today", "s:d:2026-10-17", "s:w:cur", "s:c:2026-10", "me:menu", "me:help",
                       "me:forget", "s:share", "me:findt"]
            for data in student:
                await self._press(dp, bot, 100, data)
            await self._text(dp, bot, 100, "Петров")
            for data in ["me:ft:2026-10-15", "me:ftw:2026-10-12", "me:ftc:2026-10", "me:ft:2026-10-17"]:
                await self._press(dp, bot, 100, data)
            await self._text(dp, bot, 1, "/start")
            for data in ["ad:menu", "ad:status", "ad:switches", "ad:aud:all", "ad:aud:set", "ad:stats", "ad:unk:30"]:
                await self._press(dp, bot, 1, data)
            await self._text(dp, bot, 1, "/status")
            # преподаватель
            await self._text(dp, bot, 200, "/start"); await self._text(dp, bot, 200, "ИС-11")
            gid = (await sim.repo.search_groups("ис11"))[0]["id"]
            await self._press(dp, bot, 200, f"r:g:{gid}")
            await self._press(dp, bot, 200, "p:register"); await self._text(dp, bot, 200, "Сидоров")
            tid = (await sim.repo.search_teachers("сидоров"))[0]["id"]
            await self._press(dp, bot, 200, f"p:choose:{tid}")
            for data in ["p:menu", "p:day:today", "p:week:cur", "p:cal:2026-10", "p:groups", f"p:grp:{gid}", "p:chg",
                         "p:rooms", "p:rooms:3", "p:help"]:
                await self._press(dp, bot, 200, data)
            await self._text(dp, bot, 200, "какие пары завтра")
            self.assertEqual(errors, [])
            alerts = [m.text for n, m in session.calls if n == "AnswerCallbackQuery" and getattr(m, "show_alert", False)]
            self.assertEqual(alerts, [])
            await sim.db.close()
        self.run_async(go())

    def test_group_settings_are_shown_only_to_the_admin(self):
        async def go():
            sim, session, bot, dp = await self._app(consent="0")
            await sim.register(100)
            gid = (await sim.repo.search_groups("ис11"))[0]["id"]
            cid = -100500
            await sim.repo.upsert_chat(cid, "ИС-11", gid, 100)
            chat = {"id": cid, "type": "supergroup", "title": "ИС-11"}
            self.update_id += 1
            await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "message": {
                "message_id": 0, "ephemeral_message_id": 7, "date": 1700000000, "chat": chat,
                "from": _user(100), "text": "/settings"}}))
            sent = session.last("SendMessage")
            self.assertEqual(sent.ephemeral_message_parameters.receiver_user_id, 100)
            # нажатие в эфемерной панели правится edit_ephemeral_message_text, а не обычным edit
            self.update_id += 1
            await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "callback_query": {
                "id": "77", "from": _user(100), "chat_instance": "y", "data": f"cs:{cid}:ev",
                "message": {"message_id": 0, "ephemeral_message_id": 8, "date": 1700000000, "chat": chat,
                            "text": "panel"}}}))
            edit = session.last("EditEphemeral")
            self.assertEqual(edit.ephemeral_message_id, 8)
            self.assertEqual(edit.receiver_user_id, 100)
            await sim.db.close()
        self.run_async(go())

    def test_group_settings_fall_back_to_public_when_switched_off(self):
        async def go():
            from app.bot import tg
            sim, session, bot, dp = await self._app(consent="0")
            await sim.register(100)
            gid = (await sim.repo.search_groups("ис11"))[0]["id"]
            await sim.repo.upsert_chat(-100501, "ИС-11", gid, 100)
            tg.NEW_TG_FEATURES = False
            try:
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "message": {
                    "message_id": 3, "date": 1700000000, "chat": {"id": -100501, "type": "supergroup", "title": "x"},
                    "from": _user(100), "text": "/settings"}}))
            finally:
                tg.NEW_TG_FEATURES = True
            sent = [m for n, m in session.calls if n.startswith("Send")][-1]
            self.assertIsNone(getattr(sent, "ephemeral_message_parameters", None))
            await sim.db.close()
        self.run_async(go())

    def test_group_chat_reacts_only_to_statements(self):
        """Чат группы: вопросы и слухи — тишина; задание — запись с кнопкой «✖ Не задание»."""
        async def go():
            from datetime import timedelta
            from app import timeutil as tu
            from app.models import LessonRec

            sim, session, bot, dp = await self._app(consent="0")
            await sim.register(100)
            gid = (await sim.repo.search_groups("ис11"))[0]["id"]
            d1, d2 = (tu.iso(tu.today() + timedelta(days=i)) for i in (1, 2))
            await sim.repo.apply_lessons([
                LessonRec("ИС-11", d1, 1, "08:30", "10:05", "Экология", "Сидоров С. С.", "101", "лекция"),
                LessonRec("ИС-11", d2, 2, "10:15", "11:50", "Маркшейдерия", "Крылов А. А.", "301", "практика"),
                LessonRec("ИС-11", d2, 4, "15:45", "17:20", "Геодезия", "Крылов А. А.", "400", "практика"),
            ], manual=False)
            cid = -100777
            await sim.repo.upsert_chat(cid, "ИС-11", gid, 100)
            await sim.repo.update_chat(cid, autodelete_min=0)
            chat = {"id": cid, "type": "supergroup", "title": "ИС-11"}
            self.assertTrue(sim.repo.flag("group_strict_nlu"))

            async def say(uid, text):
                before = len(session.calls)
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "message": {
                    "message_id": self.update_id, "date": 1700000000, "chat": chat,
                    "from": _user(uid), "text": text}}))
                return [m for n, m in session.calls[before:] if n == "SendMessage"]

            async def press(uid, data):
                before = len(session.calls)
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "callback_query": {
                    "id": str(self.update_id), "from": _user(uid), "chat_instance": "z", "data": data,
                    "message": {"message_id": 900, "date": 1700000000, "chat": chat, "text": "📝"}}}))
                return session.calls[before:]

            async def homework():
                return await sim.db.fetchall(
                    "SELECT * FROM homework WHERE group_id = ? AND status <> 'deleted'", gid)

            # Фразы со скриншотов, вопросы, слухи, просьбы — бот молчит.
            # Пишут разные участники: у одного человека сработал бы антиспам.
            for i, text in enumerate(["Это Дрон который сказал давайте про консумерты а задали поо экологические факторы",
                         "Это который на третьем курсе будет вести маркшейдерию",
                         "маркшейдерию перенесли?", "Маркшейдерию перенесли или нет",
                         "экологию вроде отменили", "по экологии задали?", "скиньте дз по экологии",
                         "Маркшейдерию не перенесли", "Говорят маркшейдерии не будет"]):
                with self.subTest(text=text):
                    self.assertEqual(await say(400 + i, text), [])
            self.assertEqual(await homework(), [])
            self.assertIsNone(await sim.db.fetchone("SELECT id FROM group_schedule_changes"))

            # Явное задание: запись, цитата и кнопка «✖ Не задание».
            [sent] = await say(200, "Дз по экологии: доклад про экологические факторы")
            self.assertIn("Записал задание", sent.text)
            self.assertIn("«доклад про экологические факторы»", sent.text)
            [hw] = await homework()
            [button] = self._buttons(sent)
            self.assertEqual((button.text, button.callback_data), ("✖ Не задание", f"ghw:no:{hw['id']}"))
            sent.reply_markup.model_dump_json(exclude_none=True)

            # Посторонний не может убрать запись, мусорные данные игнорируются.
            calls = await press(300, f"ghw:no:{hw['id']}")
            self.assertTrue(any(n == "AnswerCallbackQuery" and m.show_alert for n, m in calls))
            await press(200, "ghw:no:abc"); await press(200, "ghw:no:999999")
            self.assertEqual(len(await homework()), 1)
            # Автор убирает одним нажатием; повторное нажатие безопасно.
            calls = await press(200, f"ghw:no:{hw['id']}")
            self.assertEqual(await homework(), [])
            edit = next(m for n, m in calls if n == "EditMessageText")
            self.assertIn("Убрал запись", edit.text)
            self.assertIsNotNone(await sim.db.fetchone("SELECT id FROM audit WHERE action = 'hw_delete'"))
            calls = await press(200, f"ghw:no:{hw['id']}")
            self.assertFalse(any(n == "EditMessageText" for n, _ in calls))

            # Главный админ бота может убрать чужую запись.
            await say(200, "По экологии задали реферат на 10 страниц")
            [hw2] = await homework()
            await press(1, f"ghw:no:{hw2['id']}")
            self.assertEqual(await homework(), [])

            # Явный перенос с номером пары — предложение с кнопками для админов чата.
            [sent] = await say(201, "Маркшейдерию перенесли на 4 пару")
            self.assertIn("перенести «Маркшейдерия»", sent.text)
            self.assertTrue(self._buttons(sent)[0].callback_data.startswith("gsc:ok:"))

            # Выключатель в админке возвращает прежнее поведение.
            await sim.repo.set_setting("group_strict_nlu", "0")
            [sent] = await say(200, "Это Дрон который сказал давайте про консумерты а задали поо экологические факторы")
            self.assertIn("Записал задание по предмету <b>Экология</b>", sent.text)
            self.assertFalse(self._buttons(sent))
            await sim.db.close()
        self.run_async(go())

    async def _doc(self, dp, bot, uid, size):
        self.update_id += 1
        upd = Update.model_validate({"update_id": self.update_id, "message": {
            "message_id": self.update_id, "date": int(datetime.now().timestamp()),
            "chat": {"id": uid, "type": "private"}, "from": _user(uid),
            "document": {"file_id": "F", "file_unique_id": "U", "file_name": "backup.json.gz", "file_size": size}}})
        await dp.feed_update(bot, upd)

    def test_restore_accepts_backup_up_to_20_mb_only_for_superadmin(self):
        async def go():
            sim, session, bot, dp = await self._app(consent="0")
            await sim.register(1)
            await sim.register(300)
            fetched = []

            async def fake_download(file, destination=None, **_):
                fetched.append(file)
                destination.write(b"not a backup")
            object.__setattr__(bot, "download", fake_download)

            def said():
                return " ".join(str(m.model_dump()) for n, m in session.calls if n.startswith(("Send", "Edit")))

            await sim.repo.set_state(1, "ad:restore", {})
            await self._doc(dp, bot, 1, 12 * 1024 * 1024)
            self.assertEqual(len(fetched), 1, "бэкап на 12 МБ скачивается для восстановления")
            self.assertIn("не похож на бэкап", said())
            self.assertNotIn("слишком большой", said())

            session.calls.clear()
            await sim.repo.set_state(1, "ad:restore", {})
            await self._doc(dp, bot, 1, 25 * 1024 * 1024)
            self.assertIn("максимум 20 МБ", said())

            session.calls.clear()
            await sim.repo.set_state(300, "ad:restore", {})
            await self._doc(dp, bot, 300, 12 * 1024 * 1024)
            self.assertIn("максимум 5 МБ", said())
            self.assertEqual(len(fetched), 1, "обычному пользователю большой файл не качаем")
            await sim.db.close()
        self.run_async(go())

    def test_new_chat_panel_sections_through_real_aiogram(self):
        async def go():
            from app.bot import tg
            sim, session, bot, dp = await self._app(consent="0")
            await sim.register(100)
            gid = (await sim.repo.search_groups("ис11"))[0]["id"]
            cid = -100777
            await sim.repo.upsert_chat(cid, "ИС-11", gid, 100)
            chat = {"id": cid, "type": "supergroup", "title": "ИС-11"}
            tg.NEW_TG_FEATURES = False
            try:
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "message": {
                    "message_id": 5, "date": 1700000000, "chat": chat, "from": _user(100), "text": "/settings"}}))
                panel = session.last("Send")
                dump = str(panel.model_dump())
                self.assertIn("Что настроить?", dump)
                datas = [b.callback_data for b in self._buttons(panel)]
                self.assertIn(f"cs:{cid}:v_q", datas)
                self.assertTrue(all(len(d.encode()) <= 64 for d in datas))
                # бот в чате не админ, а ответы по умолчанию удаляются — панель подсказывает, какое право выдать
                self.assertIn("Удалять сообщения", dump)
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "callback_query": {
                    "id": "q1", "from": _user(100), "chat_instance": "z", "data": f"cs:{cid}:v_q",
                    "message": {"message_id": 900, "date": 1700000000, "chat": chat, "text": "panel"}}}))
                section = session.last("Edit")
                self.assertIn("Вопросы в чате", str(section.model_dump()))
                choices = [b.callback_data for b in self._buttons(section)]
                self.assertTrue(all(len(d.encode()) <= 64 for d in choices))
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "callback_query": {
                    "id": "q2", "from": _user(100), "chat_instance": "z", "data": f"cs:{cid}:sm_keywords",
                    "message": {"message_id": 900, "date": 1700000000, "chat": chat, "text": "panel"}}}))
                self.assertEqual((await sim.repo.get_chat(cid))["smart_mode"], "keywords")
                self.assertIn("✅ Сразу, если вопрос о расписании", str(session.last("Edit").model_dump()))
            finally:
                tg.NEW_TG_FEATURES = True
            await sim.db.close()
        self.run_async(go())

    def test_short_welcome_and_settings_button_open_panel_in_chat(self):
        async def go():
            from app.bot import tg
            sim, session, bot, dp = await self._app(consent="0")
            await sim.register(100)
            chat = {"id": -100888, "type": "supergroup", "title": "ИС-11"}

            async def added(cid_chat):
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "my_chat_member": {
                    "chat": cid_chat, "from": _user(100), "date": 1700000000,
                    "old_chat_member": {"status": "left", "user": _user(1)},
                    "new_chat_member": {"status": "member", "user": _user(1)}}}))
                return session.last("SendMessage")

            welcome = await added(chat)
            self.assertIn("Чат привязан к группе", welcome.text)
            self.assertLess(len(welcome.text), 600, "приветствие короткое")
            self.assertNotIn("BotFather", welcome.text)
            buttons = self._buttons(welcome)
            self.assertEqual([b.callback_data for b in buttons if b.callback_data], [f"cs:{chat['id']}:new"])
            tg.NEW_TG_FEATURES = False
            try:
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "callback_query": {
                    "id": "w1", "from": _user(100), "chat_instance": "w", "data": f"cs:{chat['id']}:new",
                    "message": {"message_id": 901, "date": 1700000000, "chat": chat, "text": "welcome"}}}))
                panel = session.last("Send")
                self.assertIn("Что настроить?", str(panel.model_dump()))
                self.assertFalse([n for n, m in session.calls if n.startswith("Edit") and getattr(m, "message_id", 0) == 901],
                                 "приветствие остаётся, панель — отдельным сообщением")
                # чужой без прав панель не получает
                n = len(session.calls)
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "callback_query": {
                    "id": "w2", "from": _user(555), "chat_instance": "w", "data": f"cs:{chat['id']}:new",
                    "message": {"message_id": 901, "date": 1700000000, "chat": chat, "text": "welcome"}}}))
                self.assertFalse([c for c in session.calls[n:] if c[0].startswith("Send")])
                # выключатель возвращает прежние приветствие и панель
                await sim.repo.set_setting("ui_chat_panel", "0")
                old = await added({"id": -100889, "type": "supergroup", "title": "x"})
                self.assertIn("Что умею", old.text)
            finally:
                tg.NEW_TG_FEATURES = True
            await sim.db.close()
        self.run_async(go())

    def test_inline_hint_counts_lessons_in_correct_russian(self):
        """Подсказка inline-результата: «3 занятия», а не «3 занятий»."""
        from unittest.mock import patch
        from app import timeutil as tu

        async def go():
            sim, session, bot, dp = await self._app(consent="0")
            await sim.register(100)
            fake_now = datetime(2026, 10, 13, 9, 0, tzinfo=tu.tz())  # завтра у ИС-11 три пары
            with patch("app.timeutil.now_local", lambda: fake_now):
                self.update_id += 1
                await dp.feed_update(bot, Update.model_validate({"update_id": self.update_id, "inline_query": {
                    "id": "iq", "from": _user(100), "query": "ИС-11 завтра", "offset": ""}}))
            answer = session.last("AnswerInlineQuery")
            descriptions = [r.description for r in answer.results]
            self.assertTrue(any(d.startswith("3 занятия ·") for d in descriptions), descriptions)
            self.assertFalse(any("3 занятий" in d for d in descriptions))
            await sim.db.close()
        self.run_async(go())


if __name__ == "__main__":
    unittest.main()
