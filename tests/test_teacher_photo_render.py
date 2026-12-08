"""Teacher portrait, complete card and keyboard are delivered as one message."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from app.bot import tg
from app.bot.core import Btn, Out, Screen


class PhotoBot:
    def __init__(self):
        self.calls = []
        self.next_id = 10

    async def send_photo(self, chat_id, photo, caption=None, **kwargs):
        self.calls.append(("photo", caption, kwargs))
        self.next_id += 1
        return NS(message_id=self.next_id)

    async def send_rich_message(self, chat_id, rich_message, **kwargs):
        self.calls.append(("rich", rich_message, kwargs))
        self.next_id += 1
        return NS(message_id=self.next_id)

    async def send_message(self, chat_id, text, **kwargs):
        self.calls.append(("text", text, kwargs))
        self.next_id += 1
        return NS(message_id=self.next_id)

    async def delete_message(self, chat_id, message_id):
        self.calls.append(("delete", message_id, {}))


class TeacherPhotoRenderTests(unittest.TestCase):
    def test_portrait_card_and_keyboard_are_one_photo_message(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                photo_path = Path(tmp) / "Иванов Иван Иванович.jpg"
                photo_path.write_bytes(b"original-jpeg-placeholder")
                bot = PhotoBot()
                app = NS(bot=bot, anchors={}, photo_anchors={})
                screen_text = "🧑‍🏫 <b>Иванов Иван Иванович</b>\\\\n🏛 <b>Кафедра</b>"
                screen = Screen(
                    screen_text, rich=True, photo_path=str(photo_path),
                    kb=[[Btn("Открыть", "teacher:open")]],
                )

                await tg.render(app, 123, Out(screen=screen))

                self.assertEqual([call[0] for call in bot.calls], ["rich"])
                rich_message = bot.calls[0][1]
                self.assertIn('<img src="tg://photo?id=teacher_photo"/>', rich_message.html)
                self.assertEqual(len(rich_message.media), 1)
                self.assertEqual(rich_message.media[0].id, "teacher_photo")
                self.assertEqual(rich_message.media[0].media.media.filename, photo_path.name)
                markup = bot.calls[0][2]["reply_markup"]
                self.assertEqual(markup.inline_keyboard[0][0].callback_data, "teacher:open")
                self.assertEqual(app.anchors[123], 11)
                self.assertNotIn(123, app.photo_anchors)

        asyncio.run(run())

if __name__ == "__main__":
    unittest.main()
