"""Очередь отправки: сообщение считается доставленным только после ответа Telegram."""
import asyncio
import unittest
from types import SimpleNamespace

from aiogram.exceptions import TelegramBadRequest
from app.bot.core import Out, Screen
from app.bot.tg import Sender, _edit, _photo_file_id, deliver_side_effects


class FakeRepo:
    def __init__(self):
        self.unreachable = []

    async def update_user(self, uid, **values):
        self.unreachable.append((uid, values))

    async def update_chat(self, chat_id, **values):
        self.unreachable.append((chat_id, values))


class FakeBot:
    def __init__(self):
        self.calls = []
        self.fail = False

    async def send_rich_message(self, **kwargs):
        self.calls.append(((), kwargs))
        if self.fail:
            raise TelegramBadRequest(None, "rich message unavailable")
        return SimpleNamespace(message_id=1)

    async def send_message(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.fail:
            raise RuntimeError("temporary Telegram failure")
        return SimpleNamespace(message_id=2)


class SenderDeliveryTests(unittest.TestCase):
    def test_photo_file_id_accepts_only_photo_message_file_ids(self):
        class ChatPhoto:
            small_file_id = "small-id"
            big_file_id = "big-id"

        self.assertEqual(_photo_file_id("photo-id"), "photo-id")
        self.assertIsNone(_photo_file_id(ChatPhoto()))
        self.assertIsNone(_photo_file_id(object()))

    def test_confirmed_send_reports_actual_delivery_result(self):
        async def go():
            bot = FakeBot()
            repo = FakeRepo()
            sender = Sender(bot, repo, rate=1000)
            sender.start()
            self.assertTrue(await sender.send_confirmed(100, Screen("delivered")))
            bot.fail = True
            self.assertFalse(await sender.send_confirmed(100, Screen("not delivered")))
            self.assertEqual(len(bot.calls), 3)  # rich, потом ещё rich и запасной HTML
            await sender.stop()
        asyncio.run(go())

    def test_timed_notification_uses_rich_message_and_keeps_expiry(self):
        async def go():
            class Db:
                def __init__(self):
                    self.calls = []

                async def execute(self, query, *params):
                    self.calls.append((query, params))

            bot = FakeBot()
            repo = SimpleNamespace(db=Db())
            app = SimpleNamespace(bot=bot, repo=repo, sender=None)
            screen = Screen("<b>💬 Ответ администрации</b>\\nТекст ответа")
            await deliver_side_effects(app, 100, Out(notify_timed=[(200, screen, 3600)]))
            self.assertEqual(len(bot.calls), 1)
            self.assertIn("rich_message", bot.calls[0][1])
            self.assertEqual(repo.db.calls[0][1][0:2], (200, 1))
            self.assertGreater(repo.db.calls[0][1][2], 0)

        asyncio.run(go())

    def test_timed_notification_falls_back_to_html_if_rich_is_unavailable(self):
        async def go():
            bot = FakeBot()
            bot.fail = True
            repo = SimpleNamespace(db=SimpleNamespace(execute=lambda *args: None))
            app = SimpleNamespace(bot=bot, repo=repo, sender=None)
            with self.assertRaises(RuntimeError):
                await deliver_side_effects(app, 100, Out(notify_timed=[(200, Screen("<b>Ответ</b>"), 3600)]))
            self.assertEqual(len(bot.calls), 2)
            self.assertIn("rich_message", bot.calls[0][1])
            self.assertEqual(bot.calls[1][1]["parse_mode"], "HTML")

        asyncio.run(go())

    def test_edit_prefers_rich_and_keeps_html_fallback_formatted(self):
        async def go():
            class EditBot:
                def __init__(self):
                    self.calls = []
                    self.error = None

                async def edit_message_text(self, *args, **kwargs):
                    self.calls.append((args, kwargs))
                    if self.error:
                        raise self.error

            bot = EditBot()
            app = SimpleNamespace(bot=bot)
            screen = Screen("<b>🎓 Моя сессия</b>\\n<em>Даты экзаменов</em>")
            self.assertTrue(await _edit(app, 100, 200, screen))
            self.assertIn("rich_message", bot.calls[-1][1])
            self.assertNotIn("parse_mode", bot.calls[-1][1])

            bot.error = TelegramBadRequest(None, "can't parse entities")
            self.assertFalse(await _edit(app, 100, 200, screen))
            self.assertEqual(len(bot.calls), 3)
            self.assertEqual(bot.calls[-1][1]["parse_mode"], "HTML")
        asyncio.run(go())

if __name__ == "__main__":
    unittest.main()


class SenderShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_lets_queue_finish_before_cancel(self):
        bot = FakeBot()
        sender = Sender(bot, FakeRepo(), rate=1000)
        sender.start()
        for i in range(3):
            await sender.enqueue(10 + i, Screen(f"сообщение {i}"))
        await sender.stop(drain_sec=2)
        self.assertEqual(len(bot.calls), 3)
