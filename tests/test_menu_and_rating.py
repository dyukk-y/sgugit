"""Меню с личным кабинетом первым рядом, приветствие один раз, «Нет, другая» и скрытые оценки."""
import unittest

from tests.test_flows import Sim, datas, run, texts


def rows(out):
    return [[b.text for b in row] for row in out.screen.kb]


class MenuTests(unittest.TestCase):
    def test_menu_buttons_as_before_with_cabinet_first(self):
        import dataclasses
        from app.bot import runtime
        from tests import test_flows

        async def go():
            s = await Sim().setup(); await s.register(100)
            cfg = dataclasses.replace(test_flows.CFG, mini_app_url="https://example.org")
            out = await runtime.process(s.repo, cfg, 100, "user100", "User100",
                                        services=s.svc, now=test_flows.NOW, callback="m:home")
            kb = out.screen.kb
            self.assertEqual([b.text for b in kb[0]], ["👤 Личный кабинет"])
            self.assertEqual(kb[0][0].web_app_url, "https://example.org")
            self.assertEqual(rows(out)[1:5], [["📅 Расписание"], ["📝 Задания", "🔔 Уведомления"],
                                              ["👥 Другая группа"], ["🔎 Найти преподавателя"]])
            self.assertEqual(kb[-1][0].text, "⚙️ Настройки")
            await s.db.close()
        run(go())

    def test_cabinet_url_falls_back_to_app_url(self):
        import os
        from unittest import mock
        from app import config
        with mock.patch.dict(os.environ, {"MINI_APP_URL": "", "APP_URL": "https://example.org/"}):
            self.assertEqual(config._mini_app_url(), "https://example.org")
        with mock.patch.dict(os.environ, {"MINI_APP_URL": "", "APP_URL": "http://example.org"}):
            self.assertEqual(config._mini_app_url(), "")

    def test_greeting_only_on_first_visit(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await s.do(100, command="start")
            self.assertNotIn("Привет!", texts(out))
            await s.db.close()
        run(go())

    def test_wrong_group_can_be_rejected(self):
        async def go():
            s = await Sim().setup()
            await s.do(100, command="start")
            out = await s.do(100, text="ИС-11")
            self.assertIn("r:again", datas(out))
            out = await s.do(100, callback="r:again")
            self.assertIn("ещё раз", texts(out))
            out = await s.do(100, text="ИС-11")
            self.assertTrue(any(d.startswith("r:g:") for d in datas(out)))
            await s.db.close()
        run(go())


class HiddenRatingTests(unittest.TestCase):
    def test_students_do_not_see_ratings(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await s.do(100, callback="m:home")
            self.assertNotIn("t:l:m:0", datas(out))
            self.assertNotIn("оцен", texts(out).lower())
            out = await s.do(100, callback="t:l:m:0")
            self.assertIsNone(out.screen)
            self.assertNotIn("недоступен", out.toast)
            out = await s.do(100, callback="me:help")
            self.assertNotIn("оцен", texts(out).lower())
            await s.db.close()
        run(go())

    def test_superadmin_still_sees_ratings(self):
        async def go():
            s = await Sim().setup()
            await s.repo.update_user(1, group_id=(await s.repo.all_groups())[0]["id"])
            out = await s.do(1, callback="m:home")
            self.assertIn("t:l:m:0", datas(out))
            await s.db.close()
        run(go())

    def test_public_switch_opens_for_everyone(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.repo.set_setting("rating_public", "1")
            out = await s.do(100, callback="m:home")
            self.assertIn("t:l:m:0", datas(out))
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
