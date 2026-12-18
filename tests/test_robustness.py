"""Устойчивость: подделанные кнопки и сеть Telegram при старте не роняют бота."""
import asyncio
import unittest

from tests.test_flows import Sim

try:
    from aiogram.exceptions import TelegramNetworkError
    from app import main as app_main
    REAL = True
except ImportError:  # без aiogram проверка старта пропускается
    REAL = False


class ForgedCallbacks(unittest.TestCase):
    def test_out_of_range_and_broken_dates(self):
        async def go():
            s = await Sim().setup()
            await s.register(100)
            await s.register(1)  # главный админ, у него есть и кабинет преподавателя
            for uid, data in ((100, "s:c:0001-01"), (100, "s:c:9999-12"), (100, "s:c:2026-13"),
                              (1, "p:cal:0001-01"), (1, "p:cal:9999-12"),
                              (100, "h:d:x"), (100, "h:d:2026-02-30")):
                with self.subTest(data=data):
                    out = await s.do(uid, callback=data)
                    self.assertIsNotNone(out)
            # Обычные кнопки работают как раньше.
            out = await s.do(100, callback="s:c:2026-12")
            self.assertIn("2026", " ".join(b.text for row in out.screen.kb for b in row))
            await s.db.close()
        asyncio.run(go())


@unittest.skipUnless(REAL, "нужен aiogram")
class StartupRetry(unittest.TestCase):
    class FakeSession:
        closed = False

        async def close(self):
            self.closed = True

    class FakeBot:
        def __init__(self, fails):
            self.fails, self.calls = fails, 0
            self.session = StartupRetry.FakeSession()

        async def get_me(self):
            self.calls += 1
            if self.calls <= self.fails:
                raise TelegramNetworkError(method=None, message="Connection reset by peer")
            return "me"

    def test_retries_then_succeeds(self):
        bot = self.FakeBot(fails=2)
        self.assertEqual(asyncio.run(app_main.get_me_with_retry(bot, delays=(0, 0, 0))), "me")
        self.assertEqual(bot.calls, 3)
        self.assertFalse(bot.session.closed)

    def test_gives_up_and_closes_session(self):
        bot = self.FakeBot(fails=10)
        with self.assertRaises(TelegramNetworkError):
            asyncio.run(app_main.get_me_with_retry(bot, delays=(0, 0)))
        self.assertEqual(bot.calls, 3)
        self.assertTrue(bot.session.closed)


if __name__ == "__main__":
    unittest.main()
