"""Админка: состояние, выключатели обновления, фильтр журнала."""
import unittest

from app.bot import tg
from app.services import format as fm
from tests.test_flows import Sim, datas, run, texts


class AdminPanelTests(unittest.TestCase):
    def tearDown(self):
        fm.NEW_LOOK = True
        tg.NEW_TG_FEATURES = True

    def test_status_command_and_button(self):
        async def go():
            s = await Sim().setup()
            await s.do(1, command="start")
            out = await s.do(1, command="status")
            self.assertIn("Состояние", texts(out))
            self.assertIn("Расписание с сайта", texts(out))
            self.assertIn("Последний бэкап", texts(out))
            out = await s.do(1, callback="ad:menu")
            self.assertIn("ad:status", datas(out)); self.assertIn("ad:switches", datas(out))
            await s.register(100)
            self.assertNotIn("Состояние", texts(await s.do(100, command="status")))
            await s.db.close()
        run(go())

    def test_switch_returns_old_schedule_look_at_once(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.do(1, command="start")
            out = await s.do(1, callback="ad:switches")
            self.assertIn("ad:ui:ui_new_schedule", datas(out))
            out = await s.do(1, callback="ad:ui:ui_new_schedule")
            self.assertIn("выкл", out.toast)
            self.assertFalse(fm.NEW_LOOK)
            day = await s.do(100, callback="s:d:today")
            self.assertIn("<b>01</b>", texts(day))
            await s.do(1, callback="ad:ui:ui_new_schedule")
            self.assertTrue(fm.NEW_LOOK)
            self.assertIn("<b>1 пара</b>", texts(await s.do(100, callback="s:d:today")))
            await s.db.close()
        run(go())

    def test_ordinary_admin_cannot_flip_switches(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.repo.update_user(100, role="admin", admin_perms="users")
            out = await s.do(100, callback="ad:ui:ui_new_menu")
            self.assertTrue(out.toast)
            self.assertTrue(s.repo.flag("ui_new_menu"))
            await s.db.close()
        run(go())

    def test_audit_filter(self):
        async def go():
            s = await Sim().setup()
            await s.do(1, command="start")
            await s.do(1, callback="ad:ui:ui_new_menu"); await s.do(1, callback="ad:ui:ui_new_menu")
            await s.repo.audit(5, "hw_delete", "42")
            out = await s.do(1, callback="ad:aud:set")
            self.assertIn("ui_new_menu", texts(out)); self.assertNotIn("hw_delete", texts(out))
            out = await s.do(1, callback="ad:aud:hw")
            self.assertIn("hw_delete", texts(out))
            self.assertIn("✓ Задания", [b.text for row in out.screen.kb for b in row])
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
