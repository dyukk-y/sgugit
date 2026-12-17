"""Цветные/неактивные кнопки и откат к обычным, если Telegram-фишки выключены."""
import unittest

from app.bot import tg
from app.bot.core import Btn, danger_btn, label_btn, nav, ok_btn


class ButtonLookTests(unittest.TestCase):
    def tearDown(self):
        tg.NEW_TG_FEATURES = True

    def _one(self, b):
        return tg.to_markup([[b]]).inline_keyboard[0][0]

    def test_style_and_disabled_are_passed(self):
        if "style" not in tg._BTN_FIELDS:
            self.skipTest("старая aiogram")
        self.assertEqual(self._one(ok_btn("Принимаю", "x")).style, "success")
        self.assertEqual(self._one(danger_btn("Удалить", "y")).style, "danger")
        label = self._one(label_btn("Пн"))
        self.assertIsNotNone(label.disabled)
        self.assertIsNone(label.callback_data)

    def test_switch_off_gives_plain_buttons(self):
        tg.NEW_TG_FEATURES = False
        b = self._one(ok_btn("Принимаю", "x"))
        self.assertIsNone(getattr(b, "style", None))
        self.assertEqual(b.callback_data, "x")
        self.assertEqual(self._one(label_btn("Пн")).callback_data, "noop")
        # копировать нечем — кнопку не показываем вовсе
        self.assertIsNone(tg.to_markup([[Btn("📋", copy="ИС-11")]]))

    def test_copy_button(self):
        if "copy_text" not in tg._BTN_FIELDS:
            self.skipTest("старая aiogram")
        self.assertEqual(self._one(Btn("📋 Скопировать", copy="ИС-11")).copy_text.text, "ИС-11")

    def test_nav_has_no_back_to_home(self):
        self.assertEqual(len(nav("m:home")), 1)
        self.assertEqual(nav("s:week")[0].text, "‹ Назад")


if __name__ == "__main__":
    unittest.main()
