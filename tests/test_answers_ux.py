"""Ответы бота глазами студента: без молчаливых догадок и простыней."""
import unittest

from tests.test_flows import Sim, datas, texts


class AnswerUxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sim = await Sim().setup()
        await self.sim.register(101)

    async def asyncTearDown(self):
        await self.sim.db.close()

    async def test_unknown_group_is_not_silently_replaced(self):
        await self.sim.do(101, callback="me:other")
        out = await self.sim.do(101, text="ИС-12")
        self.assertIn("не нашёл", texts(out))
        self.assertIn("ИС-12", texts(out))
        self.assertTrue(any(d and d.startswith("s:d:today:") for d in datas(out)), "предлагаем похожую кнопкой")

    async def test_exact_group_opens_right_away(self):
        await self.sim.do(101, callback="me:other")
        out = await self.sim.do(101, text="ис-11")
        self.assertIn("Группа ИС-11", texts(out))

    async def test_unknown_phrase_gets_short_hint_not_whole_menu(self):
        out = await self.sim.do(101, text="абракадабра")
        self.assertIn("Не понял вопрос", texts(out))
        self.assertNotIn("Главное меню", texts(out))
        self.assertIn("s:d:tom", datas(out))


if __name__ == "__main__":
    unittest.main()
