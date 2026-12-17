"""Новые клавиатуры должны пережить tg._mobile_rows без разбивки на столбик."""
import unittest

from tests.test_flows import Sim, run

try:
    from app.bot import tg
    from app.bot.tg import _mobile_rows
except Exception:  # без aiogram проверять нечего
    _mobile_rows = None


def _shape(kb):
    return [len(r) for r in kb]


@unittest.skipIf(_mobile_rows is None, "aiogram не установлен")
class MobileLayoutTests(unittest.TestCase):
    def check(self, kb):
        # если раскладка для телефона ничего не переставила — подписи подобраны верно
        self.assertEqual(_shape(_mobile_rows(kb)), _shape(kb), [[b.text for b in r] for r in kb])

    def test_day_screen(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await s.do(100, callback="s:d:today")
            self.check(out.screen.kb)
            await s.db.close()
        run(go())

    def test_main_menu(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await s.do(100, callback="m:home")
            self.check(out.screen.kb[:-1])  # последний ряд — спонсор, его длина не наша
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
