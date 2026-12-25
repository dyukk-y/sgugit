"""Новая панель настроек группового чата: разделы, выбор кнопками с ✅, привязка с подтверждением, права бота."""
import unittest

from app.bot import logic_chat as lc
from app.db.core import Database
from app.db.repo import Repo
from app.db.schema import migrate

CID = -700


def datas(scr):
    return [b.data for row in scr.kb for b in row if b.data]


def labels(scr):
    return [b.text for row in scr.kb for b in row]


def picked(scr):
    return [b.text for row in scr.kb for b in row if b.text.startswith("✅")]


class ChatPanel(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database("sqlite:///:memory:")
        await self.db.connect()
        await migrate(self.db)
        self.r = Repo(self.db)
        await self.r.load_settings()
        self.g = await self.r.get_or_create_group("ИС-11")
        self.g2 = await self.r.get_or_create_group("ИС-12")
        await self.r.upsert_chat(CID, "Чат", None, 5)
        await self.r.ensure_user(5)
        await self.r.update_user(5, group_id=self.g["id"])

    async def asyncTearDown(self):
        await self.db.close()

    async def chat(self):
        return await self.r.get_chat(CID)

    async def press(self, act, uid=5, rights=None):
        user = await self.r.get_user(uid)
        return await lc.handle(self.r, await self.chat(), user, act, rights=rights, bot_username="sgubot")

    async def test_main_screen_sums_up_and_offers_sections(self):
        _, scr = await self.press("open")
        self.assertIn("Настройки чата", scr.text)
        self.assertIn("не привязана", scr.text)
        self.assertEqual(datas(scr), [f"cs:{CID}:v_grp", f"cs:{CID}:v_ev", f"cs:{CID}:v_q", f"cs:{CID}:v_no", f"cs:{CID}:v_cl"])
        self.assertTrue(all(len(row) <= 2 for row in scr.kb), "на телефоне не больше двух кнопок в ряд")
        self.assertIn("упомянут", scr.text)

    async def test_binding_group_asks_first_and_names_the_group(self):
        _, scr = await self.press("v_grp")
        self.assertIn("🔗 Привязать ИС-11", labels(scr))
        _, scr = await self.press("grpask")
        self.assertIn("Привязать чат к группе ИС-11?", scr.text)
        self.assertIsNone((await self.chat())["group_id"], "до подтверждения ничего не меняется")
        _, scr = await self.press("grpok")
        self.assertEqual((await self.chat())["group_id"], self.g["id"])
        self.assertIn("Группа: <b>ИС-11</b>", scr.text)
        _, scr = await self.press("v_grp")
        self.assertIn("Это ваша группа", scr.text)

    async def test_rebinding_cancels_pending_questions_of_old_group(self):
        await self.r.update_chat(CID, group_id=self.g2["id"], smart_mode="active")
        await self.r.add_pending(CID, 100, 8, "какие пары завтра?", "{}", 9999999999)
        _, scr = await self.press("grpask")
        self.assertIn("отменятся", scr.text)
        await self.press("grpok")
        self.assertEqual(len(await self.r.pending_for_chat(CID)), 0)

    async def test_user_without_group_is_sent_to_private_bot(self):
        await self.r.ensure_user(6)
        problem, scr = await self.press("grpok", uid=6)
        self.assertIn("личных сообщениях", problem)
        self.assertIsNone((await self.chat())["group_id"])
        _, scr = await self.press("v_grp", uid=6)
        urls = [b.url for row in scr.kb for b in row if b.url]
        self.assertEqual(urls, ["https://t.me/sgubot?start=group_access"])

    async def test_evening_needs_group_then_choices_are_explicit(self):
        _, scr = await self.press("v_ev")
        self.assertIn("Сначала привяжите группу", scr.text)
        problem, _ = await self.press("ev1")
        self.assertIn("привяжите группу", problem)
        await self.r.update_chat(CID, group_id=self.g["id"])
        _, scr = await self.press("ev1")
        self.assertEqual((await self.chat())["evening_on"], 1)
        self.assertIn("✅ Присылать", picked(scr))
        _, scr = await self.press("et2200")
        self.assertEqual((await self.chat())["evening_time"], "22:00")
        self.assertIn("✅ 22:00", picked(scr))
        _, scr = await self.press("pn0")
        self.assertEqual((await self.chat())["pin_on"], 0)
        self.assertIn("✅ Не закреплять", picked(scr))
        _, scr = await self.press("ev0")
        self.assertNotIn(f"cs:{CID}:et2000", datas(scr), "время не показываем, когда сводка выключена")

    async def test_questions_modes_wait_and_where(self):
        _, scr = await self.press("sm_keywords")
        self.assertEqual((await self.chat())["smart_mode"], "keywords")
        self.assertEqual(picked(scr), ["✅ Сразу, если вопрос о расписании", "✅ В чат"])
        self.assertNotIn(f"cs:{CID}:wt30", datas(scr))
        _, scr = await self.press("sm_active")
        self.assertIn(f"cs:{CID}:wt30", datas(scr))
        await self.press("wt30")
        self.assertEqual((await self.chat())["wait_min"], 30)
        await self.r.add_pending(CID, 100, 8, "какие пары завтра?", "{}", 9999999999)
        await self.press("sm_mention")
        self.assertEqual(len(await self.r.pending_for_chat(CID)), 0, "вопросы ждали только в активном режиме")
        _, scr = await self.press("pq1")
        self.assertEqual((await self.chat())["private_questions"], 1)
        self.assertIn("✅ В личные сообщения", picked(scr))

    async def test_notifications_and_cleanup(self):
        _, scr = await self.press("no0")
        self.assertEqual((await self.chat())["notifications_on"], 0)
        self.assertNotIn(f"cs:{CID}:ch0", datas(scr))
        _, main = await self.press("open")
        self.assertIn("🔕", main.text)
        await self.press("no1")
        await self.press("ch0")
        self.assertEqual((await self.chat())["changes_on"], 0)
        _, scr = await self.press("ad15")
        self.assertEqual((await self.chat())["autodelete_min"], 15)
        self.assertIn("✅ 15 мин", picked(scr))
        await self.press("cl1")
        self.assertEqual((await self.chat())["cleanup_on"], 1)
        _, main = await self.press("open")
        self.assertIn("через 15 мин", main.text)

    async def test_rights_warnings_only_for_features_in_use(self):
        no_rights = {"pin": False, "delete": False}
        _, scr = await self.press("open", rights=no_rights)
        self.assertIn("Удалять сообщения", scr.text, "по умолчанию ответы удаляются через 5 мин — без права не выйдет")
        await self.r.update_chat(CID, autodelete_min=0)
        _, scr = await self.press("open", rights=no_rights)
        self.assertNotIn("⚠️", scr.text, "ничего не включено — и предупреждать не о чем")
        await self.r.update_chat(CID, group_id=self.g["id"], evening_on=1, pin_on=1, autodelete_min=5)
        _, scr = await self.press("open", rights=no_rights)
        self.assertIn("Закреплять сообщения", scr.text)
        self.assertIn("Удалять сообщения", scr.text)
        _, scr = await self.press("open", rights={"pin": True, "delete": True})
        self.assertNotIn("⚠️", scr.text)
        _, scr = await self.press("open", rights=None)
        self.assertNotIn("⚠️", scr.text, "Telegram не ответил — не пугаем")

    async def test_old_panel_buttons_still_work(self):
        await self.press("sm")
        self.assertEqual((await self.chat())["smart_mode"], "keywords")
        await self.press("et")
        self.assertEqual((await self.chat())["evening_time"], "21:00")

    async def test_forged_choices_change_nothing(self):
        before = await self.chat()
        for act in ("et9999", "ad7", "wt1", "sm_evil", "ev2", "v_zzz", "", "x" * 60):
            problem, scr = await self.press(act)
            self.assertEqual(problem, "Неизвестное действие")
            self.assertIsNone(scr)
        self.assertEqual(await self.chat(), before)

    async def test_switch_off_brings_back_old_panel(self):
        await self.r.set_setting("ui_chat_panel", "0")
        _, scr = await self.press("open")
        self.assertIn("Нажмите на пункт, чтобы переключить его", scr.text)
        _, scr = await self.press("sm")
        self.assertEqual((await self.chat())["smart_mode"], "keywords")
        self.assertIn(f"cs:{CID}:sm", datas(scr))


if __name__ == "__main__":
    unittest.main()
