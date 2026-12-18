"""«Поделиться расписанием»: ссылка t.me/бот?start=g<id> сразу открывает группу."""
import unittest

from tests.test_flows import Sim, datas, run, texts


async def gid_of(s, name="ИС-11"):
    return int((await s.repo.search_groups(name))[0]["id"])


def buttons(out):
    return [b for row in out.screen.kb for b in row]


class ShareLinkTests(unittest.TestCase):
    def test_week_has_share_button_and_link(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            gid = await gid_of(s)
            out = await s.do(100, callback="s:w:cur")
            self.assertIn(f"s:share:{gid}", datas(out))
            out = await s.do(100, callback=f"s:share:{gid}")
            link = f"https://t.me/bot?start=g{gid}"
            self.assertIn(link, texts(out))
            self.assertTrue(any(b.copy == link for b in buttons(out)))
            share = next(b.url for b in buttons(out) if b.url)
            self.assertTrue(share.startswith("https://t.me/share/url?"))
            self.assertIn("s:w:cur", datas(out))       # назад — к своей неделе
            await s.db.close()
        run(go())

    def test_switch_hides_button(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.repo.set_setting("ui_share", "0")
            self.assertFalse(any(d.startswith("s:share") for d in datas(await s.do(100, callback="s:w:cur"))))
            await s.db.close()
        run(go())

    def test_new_user_sees_schedule_and_one_tap_saves_group(self):
        async def go():
            s = await Sim().setup()
            gid = await gid_of(s)
            out = await s.do(300, command="start", args=f"g{gid}")
            self.assertIn("Математика", texts(out))
            self.assertIn("Это ваша группа?", texts(out))
            self.assertIn(f"r:g:{gid}", datas(out))
            self.assertIn("r:again", datas(out))
            await s.do(300, callback=f"r:g:{gid}")
            self.assertEqual(int((await s.repo.get_user(300))["group_id"]), gid)
            await s.db.close()
        run(go())

    def test_link_survives_consent(self):
        async def go():
            s = await Sim().setup()
            await s.repo.set_setting("consent_required", "1")
            gid = await gid_of(s)
            out = await s.do(301, command="start", args=f"g{gid}")
            self.assertIn(f"pd:ok:g{gid}", datas(out))
            out = await s.do(301, callback=f"pd:more:g{gid}")      # «Подробнее» ссылку не теряет
            self.assertIn(f"pd:ok:g{gid}", datas(out))
            out = await s.do(301, callback=f"pd:ok:g{gid}")
            self.assertIn("Математика", texts(out))
            self.assertIn("Это ваша группа?", texts(out))
            await s.db.close()
        run(go())

    def test_registered_user_and_other_group(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            gid = await gid_of(s)
            out = await s.do(100, command="start", args=f"g{gid}")
            self.assertIn("Математика", texts(out))
            self.assertNotIn("Это ваша группа?", texts(out))
            other = await s.repo.get_or_create_group("ГД-21")
            out = await s.do(100, command="start", args=f"g{other['id']}")
            self.assertIn("ГД-21", texts(out))                       # смотрит чужую группу
            self.assertEqual(int((await s.repo.get_user(100))["group_id"]), gid)  # своя не поменялась
            await s.db.close()
        run(go())

    def test_bad_links_fall_back_to_normal_start(self):
        async def go():
            s = await Sim().setup()
            for arg in ("g", "gabc", "g999999", "g1;drop"):
                out = await s.do(400, command="start", args=arg)
                self.assertNotIn("Это ваша группа?", texts(out), arg)
            await s.repo.set_setting("consent_required", "1")
            out = await s.do(401, command="start", args="g1;drop")
            self.assertNotIn("g1;drop", "".join(datas(out)))
            out = await s.do(401, callback="pd:ok:evil")             # мусор в кнопке игнорируется
            self.assertNotIn("Это ваша группа?", texts(out))
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
