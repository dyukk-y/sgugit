"""Teacher portrait delivery keeps the accompanying card in native Rich Messages."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from app.bot import tg
from app.bot.core import Out, Screen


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
    def test_portrait_is_sent_with_rich_teacher_card(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                photo_path = Path(tmp) / "Иванов Иван Иванович.jpg"
                photo_path.write_bytes(b"original-jpeg-placeholder")
                bot = PhotoBot()
                app = NS(bot=bot, anchors={}, photo_anchors={})

                await tg.render(
                    app, 123, Out(screen=Screen(
                        "🧑‍🏫 <b>Иванов Иван Иванович</b>\\n🏛 <b>Кафедра</b>",
                        rich=True, photo_path=str(photo_path))))

                kinds = [call[0] for call in bot.calls]
                self.assertEqual(kinds[:2], ["photo", "rich"])
                self.assertEqual(bot.calls[0][1], "🧑‍🏫 Фото преподавателя")
                self.assertEqual(app.anchors[123], 12)
                self.assertEqual(app.photo_anchors[123], 11)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
