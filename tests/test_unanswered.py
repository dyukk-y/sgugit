"""«Что бот не понял»: список живых вопросов без ответа в админке."""
import unittest

from app import timeutil as tu
from tests.test_flows import Sim, datas, run, texts


async def add(s, uid, text, ago=0):
    await s.repo.db.execute(
        "INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, 'unanswered', ?, ?)",
        uid, text, tu.now_ts() - ago)


class UnansweredTests(unittest.TestCase):
    def test_similar_questions_are_merged_and_sorted(self):
        async def go():
            s = await Sim().setup()
            await add(s, 501, "Когда физика?")
            await add(s, 502, "когда  физика")
            await add(s, 503, "когда физика!!")
            await add(s, 504, "где столовая")
            await add(s, 505, "<b>взлом</b>")
            await add(s, 506, "старый вопрос", ago=20 * 86400)
            await s.do(1, command="start")
            out = await s.do(1, callback="ad:stats")
            self.assertIn("ad:unk:7", datas(out))
            out = await s.do(1, callback="ad:unk:7")
            text = texts(out)
            self.assertIn("×3", text)
            self.assertLess(text.index("физика"), text.index("столовая"))   # частое — выше
            self.assertIn("&lt;b&gt;взлом", text)                           # текст экранирован
            self.assertNotIn("старый вопрос", text)                          # за неделю его нет
            for uid in ("501", "502", "505"):
                self.assertNotIn(uid, text)                                  # кто спрашивал — не видно
            self.assertIn("старый вопрос", texts(await s.do(1, callback="ad:unk:30")))
            await s.db.close()
        run(go())

    def test_empty_and_students_have_no_access(self):
        async def go():
            s = await Sim().setup()
            await s.do(1, command="start")
            self.assertIn("бот понял всё", texts(await s.do(1, callback="ad:unk:7")))
            await s.register(100)
            await add(s, 777, "секретный вопрос")
            self.assertNotIn("секретный вопрос", texts(await s.do(100, callback="ad:unk:7")))
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
