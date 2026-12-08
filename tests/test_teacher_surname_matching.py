"""Exact surname matching and safe suggestions for teacher lookup."""
import asyncio
import unittest
from datetime import date, datetime
from types import SimpleNamespace as NS

from app.bot.logic_find import teacher_answer


class FakeRepo:
    def __init__(self, candidates):
        self.candidates = candidates

    async def find_staff(self, surname, initials):
        return self.candidates

    async def teacher_lessons(self, surname, initials, d1, d2):
        return []


class FakeDB:
    def __init__(self, rows):
        self.rows = rows

    async def fetchall(self, query):
        return self.rows


class TeacherSurnameMatchingTests(unittest.TestCase):
    def setUp(self):
        self.candidates = [
            {"surname": "Татаренко", "initials": "АА", "name": "Татаренко Алексей Александрович",
             "position": "Доцент", "unit": "", "url": ""},
            {"surname": "Татаренкова", "initials": "ЛИ", "name": "Татаренкова Людмила Ивановна",
             "position": "Доцент", "unit": "", "url": ""},
            {"surname": "Титаренко", "initials": "ВВ", "name": "Титаренко Виктор Викторович",
             "position": "Доцент", "unit": "", "url": ""},
        ]

    def _ctx(self):
        repo = FakeRepo(self.candidates)
        repo.db = FakeDB(self.candidates)
        return NS(repo=repo, today=date(2026, 12, 8), now=datetime(2026, 12, 8, 12, 0))

    def test_exact_surname_does_not_include_similar_surname(self):
        result = asyncio.run(teacher_answer(self._ctx(), "Татаренко"))
        self.assertIn("Татаренко Алексей Александрович", result.text)
        self.assertNotIn("Татаренкова", result.text)
        self.assertNotIn("Титаренко Виктор Викторович", result.text)

    def test_non_exact_surname_returns_possible_variants_not_cards(self):
        result = asyncio.run(teacher_answer(self._ctx(), "Татаренк"))
        self.assertIn("Возможно, вы имели в виду", result.text)
        self.assertIn("Татаренкова Людмила Ивановна", result.text)
        self.assertIn("Титаренко Алексей Александрович", result.text)
        self.assertNotIn("Ближайшая пара", result.text)


if __name__ == "__main__":
    unittest.main()
