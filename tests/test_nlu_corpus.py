"""Большой набор живых вопросов: бот должен понимать их правильно, а болтовню — пропускать."""
import unittest
from datetime import timedelta

from app.services.nlu import detect_intent, looks_like_question
from app.services.questions import WAIT_INTENTS
from tests.nlu_corpus import CASES, CATALOG, NOT_FOR_BOT, SURNAMES, TODAY

REQUIRED_ACCURACY = 0.95


def check(text, name, shift, num, subject):
    intent = detect_intent(text, TODAY, CATALOG, SURNAMES)
    if intent is None:
        return "не понял"
    problems = []
    if intent.name != name:
        problems.append(f"намерение {intent.name} вместо {name}")
    if shift is not None and intent.day != TODAY + timedelta(days=shift):
        problems.append(f"день {intent.day} вместо {TODAY + timedelta(days=shift)}")
    if num is not None and intent.num != num:
        problems.append(f"пара {intent.num} вместо {num}")
    if subject is not None and intent.subject != subject:
        problems.append(f"предмет {intent.subject} вместо {subject}")
    return "; ".join(problems)


class CorpusTests(unittest.TestCase):
    def test_corpus_is_big_enough(self):
        self.assertGreaterEqual(len(CASES), 200)

    def test_schedule_questions_are_understood(self):
        failures = [(case[0], why) for case in CASES if (why := check(*case))]
        accuracy = 1 - len(failures) / len(CASES)
        report = "\n".join(f"  «{text}»: {why}" for text, why in failures)
        self.assertGreaterEqual(accuracy, REQUIRED_ACCURACY,
                                f"понято {accuracy:.0%}, ошибки ({len(failures)}):\n{report}")

    def test_group_small_talk_does_not_trigger_answers(self):
        triggered = []
        for text in NOT_FOR_BOT:
            intent = detect_intent(text, TODAY, CATALOG, SURNAMES)
            if looks_like_question(text) and intent is not None and intent.name in WAIT_INTENTS:
                triggered.append(f"{text} → {intent.name}")
        self.assertEqual(triggered, [])


if __name__ == "__main__":
    unittest.main()
