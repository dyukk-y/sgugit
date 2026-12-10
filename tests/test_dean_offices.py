import unittest

from app.bot.logic_dean_offices import DEAN_OFFICES, is_query, screen


class DeanOfficeDirectoryTests(unittest.TestCase):
    def test_recognizes_requested_phrasings_and_faculty_names(self):
        for phrase in (
            "деканат",
            "кабинет деканата",
            "где деканат",
            "деканат факультета геодезии",
            "деканат ФИТ",
            "подскажите телефон деканата",
        ):
            with self.subTest(phrase=phrase):
                self.assertTrue(is_query(phrase))

    def test_does_not_match_unrelated_words(self):
        for phrase in ("где декан", "расписание факультета", "кабинет 115"):
            with self.subTest(phrase=phrase):
                self.assertFalse(is_query(phrase))

    def test_screen_contains_all_five_offices_and_contacts(self):
        result = screen()
        self.assertEqual(len(DEAN_OFFICES), 5)
        for name, address, phone, email in DEAN_OFFICES:
            self.assertIn(name, result.text)
            self.assertIn(address, result.text)
            self.assertIn(phone, result.text)
            self.assertIn(email, result.text)
        self.assertTrue(result.kb)
        self.assertIn("https://sgugit.ru/kontakty/", result.kb[0][0].url)


if __name__ == "__main__":
    unittest.main()
