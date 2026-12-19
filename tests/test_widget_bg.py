"""Своё фото на фоне виджета: подготовка картинки, хранение, выдача виджету и экран в боте."""
from __future__ import annotations

import io
import time
import unittest
from datetime import timedelta

from PIL import Image

from app.bot import logic_widget
from app.services import widget, widget_bg, widget_preview
from tests.test_flows import NOW, Sim, datas, run, texts
from tests.test_widget import WidgetServerTests, at, do


def jpeg(w: int = 1200, h: int = 900, color=(40, 120, 200), exif=None) -> bytes:
    img = Image.new("RGB", (w, h), color)
    for x in range(0, w, 40):
        img.paste((220, 180, 60), (x, 0, x + 10, h))
    buf = io.BytesIO()
    img.save(buf, "JPEG", **({"exif": exif} if exif is not None else {}))
    return buf.getvalue()


def opened(blob: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(blob))
    img.load()
    return img


async def connected(s, uid: int = 100, ago: int = 60) -> str:
    """Виджет стоит на экране: код выдан, и виджет с экрана недавно забирал расписание."""
    token = await s.repo.widget_token(uid)
    at = int(time.time()) - ago
    await s.repo.db.execute("UPDATE widget_tokens SET last_used_at = ?, placed_at = ? WHERE user_id = ?", at, at, uid)
    return token


class PrepareTests(unittest.TestCase):
    def test_metadata_is_dropped_and_photo_is_upright(self):
        exif = Image.Exif()
        exif[0x0112] = 6                       # «повернуть на 90°» — так снимают телефоны
        exif[0x010F] = "PhoneMaker"
        exif[0x8825] = {2: (55.0, 1.0, 0.0)}   # GPS
        out = widget_bg.prepare(jpeg(1200, 800, exif=exif.tobytes()))
        img = opened(out)
        self.assertEqual(img.format, "JPEG")
        self.assertEqual(img.size, (800, 1200))           # повёрнуто, как в галерее
        self.assertFalse(dict(img.getexif()))
        self.assertNotIn(b"PhoneMaker", out)
        self.assertNotIn("icc_profile", img.info)

    def test_any_format_becomes_small_jpeg(self):
        for fmt, mode in (("PNG", "RGBA"), ("WEBP", "RGB"), ("GIF", "P"), ("BMP", "RGB")):
            img = Image.new(mode, (900, 700))
            buf = io.BytesIO()
            img.save(buf, fmt)
            out = widget_bg.prepare(buf.getvalue())
            self.assertEqual(opened(out).format, "JPEG", fmt)
            self.assertEqual(opened(out).mode, "RGB", fmt)

    def test_big_noisy_photo_fits_limit(self):
        import random
        rnd = random.Random(1)
        img = Image.frombytes("RGB", (2000, 2000), bytes(rnd.getrandbits(8) for _ in range(2000 * 2000 * 3)))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        out = widget_bg.prepare(buf.getvalue())
        self.assertLessEqual(len(out), widget_bg.MAX_BYTES)
        self.assertTrue(720 <= max(opened(out).size) <= widget_bg.MAX_SIDE)  # шум жмётся плохо — меньше

    def test_bad_input_is_explained(self):
        tiny = io.BytesIO()
        Image.new("RGB", (120, 900)).save(tiny, "PNG")
        bomb = io.BytesIO()
        Image.new("1", (12000, 12000)).save(bomb, "PNG")   # 144 Мп, но файл крошечный
        for blob in (b"", b"not an image at all", b"%PDF-1.4 ...", tiny.getvalue(), bomb.getvalue(),
                     jpeg()[:200]):
            with self.assertRaises(widget_bg.BadImage):
                widget_bg.prepare(blob)


class RepoTests(unittest.TestCase):
    def test_versions_grow_and_reset(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            self.assertEqual(await s.repo.widget_bg_version(100), 0)
            self.assertIsNone(await s.repo.widget_bg(100))
            v1 = await s.repo.set_widget_bg(100, b"\xff\xd8one")
            v2 = await s.repo.set_widget_bg(100, b"\xff\xd8two")
            self.assertGreater(v2, v1)
            self.assertEqual(await s.repo.widget_bg(100), b"\xff\xd8two")
            await s.repo.clear_widget_bg(100)
            self.assertEqual(await s.repo.widget_bg_version(100), 0)
            await s.db.close()
        run(go())

    def test_forget_me_removes_photo(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await s.repo.set_widget_bg(100, b"\xff\xd8x")
            await s.repo.forget_user(100)
            self.assertIsNone(await s.repo.widget_bg(100))
            await s.db.close()
        run(go())

    def test_placed_only_while_widget_on_screen(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            self.assertFalse(await s.repo.widget_placed(100))
            await s.repo.widget_token(100)
            await s.repo.widget_touch(100)                    # приложение без виджета на экране
            self.assertFalse(await s.repo.widget_placed(100))
            await s.repo.widget_touch(100, placed=True)
            self.assertTrue(await s.repo.widget_placed(100))
            await connected(s, ago=8 * 86400)                 # неделю молчит — виджет убрали
            self.assertFalse(await s.repo.widget_placed(100))
            await connected(s)
            await s.repo.widget_token(100, reset=True)        # новый код ещё ни в одном виджете
            self.assertFalse(await s.repo.widget_placed(100))
            await s.db.close()
        run(go())


class ServerTests(unittest.TestCase):
    client = WidgetServerTests.client

    def test_payload_carries_version_and_photo_is_served_by_key(self):
        async def go():
            s = await Sim().setup(); await s.register(100); await s.register(101)
            token = await s.repo.widget_token(100)
            other = await s.repo.widget_token(101)
            c = await self.client(s)
            hdr = {widget.KEY_HEADER: token}
            self.assertEqual((await (await c.get("/w/s", headers=hdr)).json())["bg"], 0)
            self.assertEqual((await c.get(widget.BG_URL, headers=hdr)).status, 404)
            photo = widget_bg.prepare(jpeg())
            ver = await s.repo.set_widget_bg(100, photo)
            self.assertEqual((await (await c.get("/w/s", headers=hdr)).json())["bg"], ver)
            r = await c.get(widget.BG_URL, headers=hdr)
            self.assertEqual(r.status, 200)
            self.assertEqual(r.content_type, "image/jpeg")
            self.assertIn("no-store", r.headers["Cache-Control"])
            self.assertEqual(await r.read(), photo)
            self.assertFalse(await s.repo.widget_placed(100))   # запросы без «стою на экране»
            await c.get("/w/s", headers={**hdr, widget.PLACED_HEADER: "true"})
            self.assertFalse(await s.repo.widget_placed(100))
            await c.get("/w/s", headers={**hdr, widget.PLACED_HEADER: "1"})
            self.assertTrue(await s.repo.widget_placed(100))
            self.assertEqual(await s.repo.widget_placed_on(100), "ios")   # скрипт iPhone не представляется
            # Тот же код в приложении Android: сразу (не через час) запоминаем другой телефон.
            await c.get("/w/s", headers={**hdr, widget.PLACED_HEADER: "1", widget.CLIENT_HEADER: "android/4"})
            self.assertEqual(await s.repo.widget_placed_on(100), "and")
            await c.get("/w/s", headers={**hdr, widget.CLIENT_HEADER: "android/4"})   # без виджета на экране
            self.assertEqual(await s.repo.widget_placed_on(100), "and")
            # Чужой ключ — чужой фон (его нет), без ключа и с выдуманным — ничего.
            self.assertEqual((await c.get(widget.BG_URL, headers={widget.KEY_HEADER: other})).status, 404)
            self.assertEqual((await c.get(widget.BG_URL)).status, 400)
            r = await c.get(widget.BG_URL, headers={widget.KEY_HEADER: "A" * 16})
            self.assertEqual(r.status, 403)
            await c.close(); await s.db.close()
        run(go())


def bg_buttons(out) -> list[str]:
    return [d for d in datas(out) if d and d.startswith("me:wg:bg")]


class BotTests(unittest.TestCase):
    def setUp(self):
        logic_widget._last_photo.clear()

    def test_button_appears_only_after_widget_is_on_screen(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            for cb in ("me:wg:ios", "me:wg:and"):
                out = await do(s, 100, callback=cb)
                self.assertFalse(bg_buttons(out))
                self.assertIn("Когда виджет появится на экране", texts(out))
            # Код вставлен и запущен (Scriptable ▶︎ / «Подключить» в приложении), но виджета на экране нет.
            await s.repo.widget_touch(100)
            self.assertFalse(bg_buttons(await do(s, 100, callback="me:wg:ios")))
            out = await do(s, 100, callback="me:wg:bg")
            self.assertTrue(out.alert)
            self.assertIn("после установки", out.toast)
            self.assertIsNone(out.state)
            await s.repo.set_state(100, "me:wg:bg", {"and": False, "at": int(NOW.timestamp())})
            out = await do(s, 100, document=("widget-bg.jpg", jpeg()))
            self.assertTrue(out.clear_state)
            self.assertEqual(await s.repo.widget_bg_version(100), 0)
            # Виджет на экране — кнопка есть, подсказки нет.
            await connected(s)
            out = await do(s, 100, callback="me:wg:ios")
            self.assertEqual(bg_buttons(out), ["me:wg:bg"])
            self.assertNotIn("Когда виджет появится на экране", texts(out))
            self.assertEqual(bg_buttons(await do(s, 100, callback="me:wg:and")), ["me:wg:bg:and"])
            await s.db.close()
        run(go())

    def test_first_screen_leads_to_background_of_placed_phone(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            out = await do(s, 100, callback="me:wg")
            self.assertFalse(bg_buttons(out))
            self.assertIn("Какой у вас телефон?", texts(out))
            await s.repo.widget_token(100)
            await s.repo.widget_touch(100)                    # код вставлен, виджета на экране ещё нет
            self.assertFalse(bg_buttons(await do(s, 100, callback="me:wg")))
            await s.repo.widget_touch(100, placed=True)       # iPhone
            out = await do(s, 100, callback="me:wg")
            self.assertEqual(bg_buttons(out), ["me:wg:bg"])
            self.assertIn("Виджет уже на экране вашего iPhone", texts(out))
            self.assertIn("me:wg:ios", datas(out))            # инструкции остаются
            self.assertTrue((await do(s, 100, callback="me:wg:bg")).state)
            await s.repo.widget_touch(100, placed=True, phone="and")
            out = await do(s, 100, callback="me:wg")
            self.assertEqual(bg_buttons(out), ["me:wg:bg:and"])
            self.assertIn("вашего телефона", texts(out))
            await s.repo.widget_token(100, reset=True)        # новый код — виджет снова «не стоит»
            self.assertFalse(bg_buttons(await do(s, 100, callback="me:wg")))
            await s.db.close()
        run(go())

    def test_photo_becomes_background_with_preview(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await connected(s)
            now = at("2026-10-14", "09:00")
            out = await do(s, 100, callback="me:wg:bg:and", now=now)
            self.assertIn("рельеф", texts(out))
            self.assertEqual(out.screen.photo_path, str(widget.ANDROID_PREVIEW_PATH))
            self.assertNotIn("me:wg:bg:reset:and", datas(out))
            self.assertEqual(out.state, "me:wg:bg")
            await s.repo.set_state(100, out.state, out.state_data)

            out = await do(s, 100, document=("widget-bg.jpg", jpeg()), now=now)
            self.assertIn("Фон поставлен", texts(out))
            self.assertGreater(await s.repo.widget_bg_version(100), 0)
            preview = opened(out.screen.photo_bytes)
            self.assertEqual(preview.size, (1488, 828))
            self.assertIn("me:wg:bg:reset:and", datas(out))
            self.assertIn("me:wg:and", datas(out))
            self.assertEqual(out.state, "me:wg:bg")            # можно сразу прислать другое

            out = await do(s, 100, document=("doc.pdf", b"%PDF-1.4"), now=now)
            self.assertIn("⚠️", texts(out))
            self.assertEqual(out.state, "me:wg:bg")

            await s.repo.set_state(100, out.state, out.state_data)
            out = await do(s, 100, text="расписание на завтра", now=now)
            self.assertNotIn("фото", texts(out).lower())       # обычный ответ на вопрос
            self.assertEqual((await s.repo.get_state(100))[0], None)
            await s.repo.set_state(100, "me:wg:bg", {"and": True, "at": int(now.timestamp())})

            out = await do(s, 100, callback="me:wg:bg:reset:and", now=now)
            self.assertEqual(out.state, "me:wg:bg")
            self.assertEqual(await s.repo.widget_bg_version(100), 0)
            self.assertIn("рельеф", out.toast)
            await s.db.close()
        run(go())

    def test_waiting_for_photo_expires(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await connected(s)
            now = at("2026-10-14", "09:00")
            out = await do(s, 100, callback="me:wg:bg", now=now)
            await s.repo.set_state(100, out.state, out.state_data)
            out = await do(s, 100, document=("widget-bg.jpg", jpeg()), now=now + timedelta(minutes=31))
            self.assertIn("откройте «🖼 Фон виджета»", texts(out))
            self.assertIn("me:wg:bg", datas(out))
            self.assertTrue(out.clear_state)
            self.assertEqual(await s.repo.widget_bg_version(100), 0)
            await s.repo.set_state(100, "me:wg:bg", {"and": False, "at": "мусор"})
            out = await do(s, 100, document=("widget-bg.jpg", jpeg()), now=now)
            self.assertTrue(out.clear_state)
            self.assertEqual(await s.repo.widget_bg_version(100), 0)
            await s.db.close()
        run(go())

    def test_album_sets_only_first_photo(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await connected(s)
            out = await do(s, 100, callback="me:wg:bg")
            await s.repo.set_state(100, out.state, out.state_data)
            first = await do(s, 100, document=("a.jpg", jpeg(color=(200, 20, 20))))
            self.assertIn("Фон поставлен", texts(first))
            ver = await s.repo.widget_bg_version(100)
            second = await do(s, 100, document=("b.jpg", jpeg(color=(20, 200, 20))))
            self.assertIsNone(second.screen)
            self.assertEqual(await s.repo.widget_bg_version(100), ver)
            await s.db.close()
        run(go())

    def test_reset_works_even_after_widget_removed(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await connected(s)
            await s.repo.set_widget_bg(100, widget_bg.prepare(jpeg()))
            await connected(s, ago=8 * 86400)
            out = await do(s, 100, callback="me:wg:bg:reset")
            self.assertEqual(await s.repo.widget_bg_version(100), 0)
            self.assertIn("рельеф", out.toast)
            self.assertIn("🍏 Виджет для iPhone", texts(out))
            await s.db.close()
        run(go())

    def test_leaving_screen_stops_waiting_for_photo(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            await connected(s)
            out = await do(s, 100, callback="me:wg:and")
            self.assertTrue(out.clear_state)
            await s.db.close()
        run(go())


class PreviewTests(unittest.TestCase):
    def test_bot_avatar_is_bundled(self):
        # Аватарка для подписи на превью лежит в app/ — она попадает в Docker-образ.
        self.assertTrue(widget_preview.AVATAR.is_file())
        self.assertEqual(widget_preview._avatar(28).size, (28, 28))

    def test_every_state_renders(self):
        async def go():
            s = await Sim().setup(); await s.register(100)
            photo = widget_bg.prepare(jpeg())
            day = at("2026-10-14", "00:00")
            for now in (day.replace(hour=7), day.replace(hour=9), day.replace(hour=23), day + timedelta(days=60)):
                data = await widget.payload(s.repo, 100, now)
                img = opened(widget_preview.showcase(photo, data, now))
                self.assertEqual(img.size, (1488, 828))
            for data in ({"message": {"title": "Код виджета больше не действует", "text": "Сделайте новый"}},
                         {"days": []}, {"days": [{"date": "bad", "lessons": [{"starts_at": 5}]}]}):
                opened(widget_preview.showcase(photo, data, NOW))
            await s.db.close()
        run(go())


if __name__ == "__main__":
    unittest.main()
