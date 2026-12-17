"""Согласие на обработку данных и «Удалить мои данные»."""
import unittest

from app.bot import consent
from tests.test_flows import Sim, datas, run, texts


async def consent_sim():
    s = await Sim().setup()
    await s.repo.set_setting("consent_required", "1")
    return s


class ConsentTests(unittest.TestCase):
    def test_first_visit_asks_once_then_continues(self):
        async def go():
            s = await consent_sim()
            out = await s.do(100, command="start")
            self.assertIn("Принимаю", [b.text.split()[-1] for row in out.screen.kb for b in row])
            self.assertIn("pd:more", datas(out))
            out = await s.do(100, text="какие пары завтра")      # до согласия — снова экран
            self.assertIn("pd:ok", datas(out))
            out = await s.do(100, callback="pd:more")
            self.assertIn("администрация бота", texts(out).lower())
            out = await s.do(100, callback="pd:ok")
            self.assertIn("группу", texts(out))                 # дальше обычная регистрация
            u = await s.repo.get_user(100)
            self.assertEqual(u["consent_ver"], consent.CONSENT_VERSION)
            self.assertGreater(u["consent_at"], 0)
            out = await s.do(100, command="start")
            self.assertNotIn("pd:ok", datas(out))
            await s.db.close()
        run(go())

    def test_existing_user_sees_it_once_and_keeps_group(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.repo.set_setting("consent_required", "1")
            out = await s.do(100, callback="s:d:today")
            self.assertIn("pd:ok", datas(out))
            out = await s.do(100, callback="pd:ok")
            self.assertIn("s:d:today", datas(out))              # сразу главное меню
            self.assertIsNotNone((await s.repo.get_user(100))["group_id"])
            await s.db.close()
        run(go())

    def test_switch_off(self):
        async def go():
            s = await consent_sim()
            await s.repo.set_setting("consent_required", "0")
            out = await s.do(100, command="start")
            self.assertNotIn("pd:ok", datas(out))
            await s.db.close()
        run(go())

    def test_operator_is_named_neutrally(self):
        self.assertIn("администрация бота", consent.FULL.lower())


class ConsentPrefixTests(unittest.TestCase):
    def test_prefix_does_not_clash_with_chat_settings(self):
        # «cs:» в tg.py занят настройками группового чата — у согласия свой префикс
        for row in consent.screen().kb + consent.screen(full=True).kb:
            for b in row:
                self.assertTrue(b.data.startswith("pd:"), b.data)


class ForgetMeTests(unittest.TestCase):
    def test_delete_my_data(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await s.do(100, callback="me:menu")
            self.assertEqual(datas(out)[-2], "me:forget")       # опасная кнопка — последней перед «Меню»
            out = await s.do(100, callback="me:forget")
            self.assertIn("me:forget:y", datas(out))
            self.assertEqual([b.style for row in out.screen.kb for b in row if b.data == "me:forget:y"], ["danger"])
            out = await s.do(100, callback="me:forget:y")
            self.assertIn("удалены", texts(out))
            u = await s.repo.get_user(100)
            self.assertIsNone(u["fio"]); self.assertIsNone(u["group_id"]); self.assertEqual(u["fio_status"], "none")
            self.assertIn("группу", texts(await s.do(100, command="start")))
            await s.db.close()
        run(go())

    def test_admin_cannot_wipe_self(self):
        async def go():
            s = await Sim().setup()
            await s.do(1, command="start")
            out = await s.do(1, callback="me:forget:y")
            self.assertTrue(out.toast)
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
