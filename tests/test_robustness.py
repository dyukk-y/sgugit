"""Устойчивость: подделанные кнопки не роняют бота."""
import asyncio
import unittest

from tests.test_flows import Sim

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


if __name__ == "__main__":
    unittest.main()
