"""Regression tests for Telegram ChatPhoto handling and admin group avatars."""
import asyncio
import os
import sys
import unittest
import io
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace as NS

from app.config import Settings

from aiogram.exceptions import TelegramBadRequest
from app.bot import logic_admin, logic_find, tg
from app.bot.core import Ctx, Screen
from app.db.core import Database
from app.db.repo import Repo
from app.db.schema import migrate


CFG = Settings("x", 1, "sqlite:///:memory:", "Asia/Novosibirsk",
               "https://sgugit.ru/raspisanie", 30, "/tmp/bk", "INFO")


class AvatarBot:
    def __init__(self):
        self.photos = []
        self.messages = []
        self.deleted = []

    async def download(self, file_id, destination):
        self.downloaded_id = file_id
        destination.write(b"fake-avatar-bytes")

    async def send_photo(self, chat_id, photo, caption=None, parse_mode=None, reply_markup=None):
        self.photos.append((chat_id, photo, caption, parse_mode, reply_markup))
        return NS(message_id=77)

    async def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
        self.messages.append((chat_id, text, reply_markup))
        return NS(message_id=78)

    async def edit_message_text(self, *args, **kwargs):
        raise TelegramBadRequest(None, "Bad Request: message can't be edited")

    async def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))


class ChatPhotoTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_photo_is_downloaded_and_reuploaded(self):
        bot = AvatarBot()
        await tg._send_chat_photo(bot, 123, "avatar-file-id", "🏘 Тест")
        self.assertEqual(bot.downloaded_id, "avatar-file-id")
        self.assertEqual(len(bot.photos), 1)
        chat_id, uploaded, caption, parse_mode, _markup = bot.photos[0]
        self.assertEqual(chat_id, 123)
        self.assertEqual(uploaded.filename, "group-avatar.jpg")
        self.assertEqual(caption, "🏘 Тест")
        self.assertEqual(parse_mode, "HTML")

    async def test_chat_photo_object_is_not_treated_as_photo_message_file_id(self):
        avatar = NS(small_file_id="chat-avatar-small", big_file_id="chat-avatar-big")
        self.assertIsNone(tg._photo_file_id(avatar))
        self.assertEqual(tg._photo_file_id("photo-message-file-id"), "photo-message-file-id")

    async def test_legacy_chatphoto_homework_attachment_offers_replacement(self):
        bot = AvatarBot()

        async def reject_photo(chat_id, photo, caption=None, parse_mode=None):
            raise TelegramBadRequest(None, "Bad Request: can't use file of type ChatPhoto as Photo")

        bot.send_photo = reject_photo
        app = NS(bot=bot, sender=None, repo=None)
        out = NS(notify=[], notify_timed=[], notify_media=[],
                 media=("legacy-file-id", "photo", "Фото задания", 42), file=None)

        await tg.deliver_side_effects(app, 123, out)

        self.assertEqual(len(bot.messages), 1)
        self.assertIn("заменить вложение", bot.messages[0][1].lower())
        buttons = bot.messages[0][2].inline_keyboard
        self.assertEqual(buttons[0][0].callback_data, "h:editfield:42:media")

    async def test_teacher_photo_url_is_persisted_and_survives_directory_replacement(self):
        db = Database("sqlite:///:memory:")
        await db.connect()
        await migrate(db)
        repo = Repo(db)
        staff = [{"name": "Иванов Иван Иванович", "unit": "Кафедра X",
                  "url": "https://sgugit.ru/teachers/ivanov/", "position": "Доцент"}]
        await repo.replace_directory(staff, [])
        await repo.update_staff_positions([{
            **staff[0], "photo_url": "https://sgugit.ru/upload/ivanov.jpg"
        }])
        await repo.replace_directory(staff, [])
        found = await repo.find_staff("иванов", "ии")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["photo_url"], "https://sgugit.ru/upload/ivanov.jpg")
        await db.close()

    async def test_teacher_lookup_screen_uses_saved_official_photo(self):
        db = Database("sqlite:///:memory:")
        await db.connect()
        await migrate(db)
        repo = Repo(db)
        await repo.replace_directory([{
            "name": "Иванов Иван Иванович",
            "url": "https://sgugit.ru/sveden/employees/ivanov/",
            "photo_url": "https://sgugit.ru/upload/ivanov.jpg",
            "unit": "Кафедра математики",
            "position": "Доцент",
        }], [])
        ctx = Ctx(repo, CFG, {"id": 99, "role": "student", "group_id": None})
        screen = await logic_find.teacher_answer(ctx, "Иванов")
        self.assertEqual(screen.photo_url, "https://sgugit.ru/upload/ivanov.jpg")
        await db.close()

    async def test_teacher_photo_url_is_persisted_in_directory(self):
        db = Database("sqlite:///:memory:")
        await db.connect()
        await migrate(db)
        repo = Repo(db)
        await repo.replace_directory([{
            "name": "Иванов Иван Иванович",
            "url": "https://sgugit.ru/sveden/employees/ivanov/",
            "photo_url": "https://sgugit.ru/upload/ivanov.jpg",
            "unit": "Кафедра математики",
            "position": "Доцент",
        }], [])
        rows = await repo.find_staff("Иванов")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["photo_url"], "https://sgugit.ru/upload/ivanov.jpg")
        await repo.update_staff_positions([{
            "name": "Иванов Иван Иванович", "position": "Профессор",
            "url": "https://sgugit.ru/sveden/employees/ivanov/", "photo_url": "",
        }])
        rows = await repo.find_staff("Иванов")
        self.assertEqual(rows[0]["photo_url"], "https://sgugit.ru/upload/ivanov.jpg")
        await db.close()

    async def test_teacher_photo_is_sent_with_card_caption_and_keyboard(self):
        bot = AvatarBot()
        app = NS(bot=bot, anchors={}, photo_anchors={})
        screen = Screen("<b>Иванов Иван Иванович</b>\\nДоцент\\nМатематика · 10:00",
                        photo_url="https://sgugit.ru/upload/teacher.jpg")
        from PIL import Image
        image = Image.new("RGB", (240, 320), (30, 80, 120))
        payload = io.BytesIO()
        image.save(payload, format="PNG")
        response = NS(url=NS(host="sgugit.ru"), headers={"content-type": "image/png"},
                      content=payload.getvalue(), raise_for_status=lambda: None)
        with patch("httpx.AsyncClient") as client_factory:
            client_factory.return_value.__aenter__.return_value.get = AsyncMock(return_value=response)
            await tg.render(app, 123, NS(screen=screen, new_message=False))
        self.assertEqual(len(bot.photos), 1)
        self.assertEqual(bot.photos[0][0], 123)
        self.assertEqual(bot.photos[0][1].filename, "teacher-photo.png")
        self.assertIn("Иванов Иван Иванович", bot.photos[0][2])
        self.assertEqual(bot.photos[0][3], "HTML")
        self.assertEqual(app.anchors[123], 77)
        self.assertEqual(bot.messages, [])

    async def test_long_teacher_photo_card_keeps_full_text_and_cleans_up_photo_on_navigation(self):
        bot = AvatarBot()
        app = NS(bot=bot, anchors={}, photo_anchors={})
        screen = Screen("<b>Иванов</b> " + ("Описание " * 150), rich=False,
                        photo_url="https://sgugit.ru/upload/teacher.jpg")
        from PIL import Image
        image = Image.new("RGB", (240, 320), (30, 80, 120))
        payload = io.BytesIO()
        image.save(payload, format="PNG")
        response = NS(url=NS(host="sgugit.ru"), headers={"content-type": "image/png"},
                      content=payload.getvalue(), raise_for_status=lambda: None)
        with patch("httpx.AsyncClient") as client_factory:
            client_factory.return_value.__aenter__.return_value.get = AsyncMock(return_value=response)
            await tg.render(app, 123, NS(screen=screen, new_message=False))
        self.assertEqual(len(bot.photos), 1)
        self.assertEqual(len(bot.messages), 1)
        self.assertIn("Описание", bot.messages[0][1])
        photo_id = app.photo_anchors[123]
        self.assertNotEqual(app.anchors[123], photo_id)

        next_screen = Screen("Следующий экран", rich=False)
        await tg.render(app, 123, NS(screen=next_screen, new_message=False))
        self.assertNotIn(123, app.photo_anchors)
        self.assertIn((123, photo_id), bot.deleted)

    async def test_teacher_photo_failure_falls_back_to_complete_text_card(self):
        bot = AvatarBot()
        async def reject_photo(*args, **kwargs):
            raise TelegramBadRequest(None, "Bad Request: wrong file identifier")
        bot.send_photo = reject_photo
        app = NS(bot=bot, anchors={}, photo_anchors={})
        screen = Screen("<b>Иванов Иван Иванович</b>", rich=False,
                        photo_url="https://sgugit.ru/upload/missing.jpg")
        response = NS(url=NS(host="sgugit.ru"), headers={"content-type": "image/jpeg"},
                      content=b"", raise_for_status=lambda: (_ for _ in ()).throw(ValueError("404")))
        with patch("httpx.AsyncClient") as client_factory:
            client_factory.return_value.__aenter__.return_value.get = AsyncMock(return_value=response)
            await tg.render(app, 123, NS(screen=screen, new_message=False))
        self.assertEqual(bot.photos, [])
        self.assertEqual(bot.messages[0][1], "<b>Иванов Иван Иванович</b>")
        self.assertEqual(app.anchors[123], 78)

    async def test_teacher_photo_rejects_non_official_url_and_keeps_card(self):
        bot = AvatarBot()
        app = NS(bot=bot, anchors={}, photo_anchors={})
        screen = Screen("Teacher card", rich=False, photo_url="https://example.com/photo.jpg")
        await tg.render(app, 123, NS(screen=screen, new_message=False))
        self.assertEqual(bot.photos, [])
        self.assertEqual(bot.messages[0][1], "Teacher card")

    async def test_group_avatar_is_available_only_through_admin_group_card(self):
        db = Database("sqlite:///:memory:")
        await db.connect()
        await migrate(db)
        repo = Repo(db)
        await repo.load_settings()
        chat_id = -100123456
        await repo.upsert_chat(chat_id, "Тестовая группа", None, None)

        class GroupBot(AvatarBot):
            async def get_chat(self, cid):
                return NS(title="Тестовая группа", type=NS(value="supergroup"),
                          photo=NS(big_file_id="group-avatar-file"))
            async def get_chat_member_count(self, cid):
                return 25

        bot = GroupBot()
        admin = Ctx(repo, CFG, {"id": 1, "role": "super", "group_id": None})
        admin.services["bot"] = bot
        out = await logic_admin.on_cb(admin, ["group", str(chat_id)])
        self.assertEqual(out.media[0], "group-avatar-file")
        self.assertEqual(out.media[1], "chat_photo")

        student = Ctx(repo, CFG, {"id": 2, "role": "student", "group_id": None})
        denied = await logic_admin.on_cb(student, ["group", str(chat_id)])
        self.assertTrue(denied.alert)
        self.assertIsNone(denied.media)
        await db.close()


if __name__ == "__main__":
    unittest.main()
