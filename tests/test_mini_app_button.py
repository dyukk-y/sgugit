"""Regression tests for the Telegram Mini App entry button and URL setting."""
import os
import unittest
from unittest.mock import patch

from app.bot.tg import to_markup
from app.bot.core import Btn
from app.config import load_settings


class MiniAppButtonTests(unittest.TestCase):
    def test_web_app_button_is_rendered_as_telegram_web_app(self):
        url = "https://sgugit.bothost.tech"
        markup = to_markup([[Btn("Личный кабинет", web_app_url=url)]])

        self.assertIsNotNone(markup)
        button = markup.inline_keyboard[0][0]
        self.assertEqual(button.text, "Личный кабинет")
        self.assertIsNotNone(button.web_app)
        self.assertEqual(button.web_app.url, url)
        self.assertIsNone(button.url)
        self.assertIsNone(button.callback_data)

    def test_mini_app_url_accepts_https(self):
        env = {
            "BOT_TOKEN": "test-token",
            "SUPERADMIN_ID": "1",
            "MINI_APP_URL": "https://sgugit.bothost.tech/",
        }
        with patch.dict(os.environ, env, clear=True):
            settings = load_settings()
        self.assertEqual(settings.mini_app_url, "https://sgugit.bothost.tech")

    def test_mini_app_url_rejects_non_https(self):
        env = {
            "BOT_TOKEN": "test-token",
            "SUPERADMIN_ID": "1",
            "MINI_APP_URL": "http://sgugit.bothost.tech",
        }
        with patch.dict(os.environ, env, clear=True):
            settings = load_settings()
        self.assertEqual(settings.mini_app_url, "")


if __name__ == "__main__":
    unittest.main()
