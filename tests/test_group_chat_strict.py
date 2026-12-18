import unittest

from app.services import chat_signals
from app.services.group_schedule_changes import parse_group_change
from app.services.nlu import parse_observed_hw
from tests import group_chat_corpus as C


class StrictHomeworkTest(unittest.TestCase):
    def test_records_clear_statements(self):
        for text, subject in C.HW_RECORD:
            with self.subTest(text=text):
                phrase = parse_observed_hw(text, C.CATALOG, C.TODAY, strict=True)
                self.assertIsNotNone(phrase)
                self.assertEqual(phrase.subject, subject)

    def test_ignores_questions_rumours_requests(self):
        for text in C.HW_IGNORE:
            with self.subTest(text=text):
                self.assertIsNone(parse_observed_hw(text, C.CATALOG, C.TODAY, strict=True))

    def test_screenshot_phrase_was_recorded_before(self):
        # Старый режим (выключатель в админке) остаётся прежним.
        old = parse_observed_hw(C.HW_IGNORE[0], C.CATALOG, C.TODAY)
        self.assertIsNotNone(old)
        self.assertEqual(old.subject, "Экология")


class StrictScheduleChangeTest(unittest.TestCase):
    def parse(self, text):
        return parse_group_change(text, C.TODAY, C.CATALOG, C.LESSONS, strict=True)

    def test_proposes_clear_changes(self):
        for text, action, day, num in C.CHANGE_PROPOSE:
            with self.subTest(text=text):
                draft, clarification = self.parse(text)
                self.assertIsNone(clarification)
                if action is None:
                    self.assertIsNone(draft)
                    continue
                self.assertIsNotNone(draft)
                self.assertEqual((draft.action, draft.day, draft.num), (action, day, num))

    def test_clarifies_only_clear_changes(self):
        for text, prefix in C.CHANGE_CLARIFY:
            with self.subTest(text=text):
                draft, clarification = self.parse(text)
                self.assertIsNone(draft)
                self.assertTrue((clarification or "").startswith(prefix), clarification)

    def test_silent_on_questions_rumours_and_talk(self):
        for text in C.CHANGE_IGNORE:
            with self.subTest(text=text):
                self.assertEqual(self.parse(text), (None, None))

    def test_screenshot_phrase_old_mode_asked(self):
        draft, clarification = parse_group_change(C.CHANGE_IGNORE[0], C.TODAY, C.CATALOG, C.LESSONS)
        self.assertIsNone(draft)
        self.assertIn("На какую пару поставить", clarification or "")


class ChatSignalsTest(unittest.TestCase):
    def test_questions(self):
        for text in ["перенесли?", "Физику перенесли или нет", "Кто знает когда экология",
                     "а что задали", "Подскажите аудиторию", "будет ли пара", "где физика",
                     "что по физике", "Ну что там с маркшейдерией", "пара во сколько"]:
            with self.subTest(text=text):
                self.assertTrue(chat_signals.is_question(text))
                self.assertFalse(chat_signals.is_statement(text))

    def test_hedges(self):
        for text in ["вроде перенесли", "Кажется отменили", "говорят пары не будет",
                     "мб отменят", "не уверен, но перенесли", "наверное не будет"]:
            with self.subTest(text=text):
                self.assertTrue(chat_signals.is_hedged(text))
                self.assertFalse(chat_signals.is_statement(text))

    def test_statements(self):
        for text in ["Физики сегодня не будет", "Маркшейдерию перенесли на 3 пару",
                     "Дз по экологии: доклад", "Экология во вторник в 310 аудитории",
                     "Что-то пошло не так, но физику перенесли"]:
            with self.subTest(text=text):
                self.assertTrue(chat_signals.is_statement(text), text)

    def test_empty(self):
        self.assertFalse(chat_signals.is_statement(""))
        self.assertFalse(chat_signals.is_statement("   "))


if __name__ == "__main__":
    unittest.main()
