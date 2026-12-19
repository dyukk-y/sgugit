"""«⚙️ Настройки → 📱 Виджет на телефон»: выбор телефона, инструкции для iPhone и Android.

Кнопки: me:wg — выбор телефона; me:wg:ios / me:wg:and — инструкции;
me:wg:look[:and] — картинка «как выглядит»; me:wg:txt[:and] — код текстом;
me:wg:new[:y][:and] — новый код; me:wg:apk — файл приложения для Android;
me:wg:bg[:and] — фон виджета (своё фото), me:wg:bg:reset[:and] — вернуть рельеф.
Суффикс :and возвращает человека к экрану Android, без него — к iPhone.

Каждый экран — Rich Message со своей разметкой (шаги — карточками), а text — тот же
экран обычным HTML для клиентов Telegram без Rich Messages.
"""
from __future__ import annotations

import asyncio
import logging
import time

from app.bot.core import Btn, Ctx, Kb, Out, Screen, danger_btn, nav
from app.services import format as fm, widget, widget_bg, widget_preview

log = logging.getLogger(__name__)
BG_STATE = "me:wg:bg"
BG_WAIT = 30 * 60   # фото ждём полчаса после открытия «🖼 Фон виджета», потом — снова по кнопке
BG_GAP = 3.0        # альбом из нескольких фото: ставим первое, остальные пропускаем
_last_photo: dict[int, float] = {}
BG_LATER = ("Когда виджет появится на экране, здесь будет кнопка «🖼 Фон виджета» — можно поставить своё фото "
            "вместо рельефа. Откройте этот раздел снова через минуту после установки.")

TITLE = "📱 Виджет на телефон"
PRIVACY = ("🔒 Код личный: по нему виджет узнаёт вас, поэтому не пересылайте его. "
           "Если код попал к другому человеку, нажмите «🔄 Новый код» — старый сразу перестанет работать.")


def _page(title: str, intro: list[str], steps: list[tuple[str, str]] = (), done: str = "",
          footer: str = "", note: str = "") -> tuple[str, str]:
    """Экран в двух видах: (обычный HTML, разметка Rich Messages)."""
    text = [f"<b>{title}</b>", *intro]
    rich = [f"<p><b>{title}</b></p>", *(f"<p>{p}</p>" for p in intro)]
    for i, (head, body) in enumerate(steps, 1):
        text.append(f"<b>{i}. {head}</b>\n{body}")
        rich.append(f"<details open><summary><b>{i}. {head}</b></summary><p>{body}</p></details>")
    if done:
        text.append(done)
        rich.append(f"<blockquote>{done}</blockquote>")
    if note:
        text.append(note)
        rich.append(f"<p>{note}</p>")
    if footer:
        text.append(f"<i>{footer}</i>")
        rich.append(f"<footer><i>{footer}</i></footer>")
    return "\n\n".join(text), "".join(rich)


def _screen(page: tuple[str, str], kb: Kb) -> Screen:
    text, rich = page
    return Screen(text, kb, rich_html=rich)


def unavailable(ctx: Ctx) -> Out | None:
    if not ctx.repo.flag("ui_widget"):
        return Out(toast="Виджет сейчас выключен", alert=True)
    if not ctx.cfg.widget_url:
        if ctx.is_admin:
            return Out(toast="Виджет не работает: не задан адрес MINI_APP_URL (или WIDGET_URL) с https://", alert=True)
        return Out(toast="Виджет временно недоступен. Попробуйте позже.", alert=True)
    if not ctx.user.get("group_id"):
        return Out(toast="Сначала выберите группу: виджет показывает её расписание", alert=True)
    return None


# ── Экраны ───────────────────────────────────────────────────

async def choice_screen(ctx: Ctx) -> Screen:
    phone = await ctx.repo.widget_placed_on(ctx.uid)
    intro = ["Расписание прямо на экране телефона: какая пара идёт и сколько до её конца, что будет дальше "
             "и в какой аудитории.",
             "Виджет обновляется сам — открывать бота не нужно. Нажатие на виджет открывает расписание дня."]
    kb: Kb = []
    if phone:
        # Виджет уже стоит: фон меняют отсюда, не листая инструкцию заново.
        intro.append("✅ Виджет уже на экране вашего " + ("телефона." if phone == "and" else "iPhone.")
                     + " Можно поставить на фон своё фото — «🖼 Фон виджета».")
        kb.append([Btn("🖼 Фон виджета", "me:wg:bg" + (":and" if phone == "and" else ""), style="primary")])
    page = _page(TITLE, intro, done="Инструкция и код — для какого телефона?" if phone else "Какой у вас телефон?")
    kb += [[Btn("🍏 iPhone", "me:wg:ios"), Btn("🤖 Android", "me:wg:and")], nav("me:menu")]
    return _screen(page, kb)


async def ios_screen(ctx: Ctx) -> Screen:
    code = widget.loader_code(await ctx.repo.widget_token(ctx.uid), ctx.cfg.widget_url)
    page = _page("🍏 Виджет для iPhone", [
        "Займёт пару минут. Виджет показывает бесплатное приложение <b>Scriptable</b>.",
    ], [
        ("Установите Scriptable", "Кнопка «⬇️ Scriptable в App Store» ниже."),
        ("Скопируйте код", "Кнопка «📋 Скопировать код»."),
        ("Вставьте код в Scriptable",
         "Откройте приложение, нажмите <b>+</b> в правом верхнем углу, коснитесь пустого экрана → «Вставить». "
         "Затем нажмите <b>▶︎</b> внизу справа — появится «✅ Виджет готов»."),
        ("Добавьте виджет",
         "Удерживайте палец на свободном месте экрана «Домой» → «Изменить» → «Добавить виджет» → "
         "<b>Scriptable</b> → выберите размер → «Добавить виджет»."),
        ("Выберите скрипт",
         "Удерживайте палец на новом виджете → «Изменить виджет» → в строке <b>Script</b> выберите скрипт "
         "из шага 3 (обычно он называется Untitled Script)."),
    ], done="Готово ✨ Так же виджет ставится на экран блокировки.", note=await _note(ctx), footer=PRIVACY)
    kb: Kb = [await _look_row(ctx, False),
              [Btn("⬇️ Scriptable в App Store", url=widget.APP_STORE_URL)]]
    if len(code) <= widget.COPY_LIMIT:
        kb.append([Btn("📋 Скопировать код", copy=code, style="primary")])
    kb.append([Btn("📄 Код текстом", "me:wg:txt"), Btn("🔄 Новый код", "me:wg:new")])
    kb.append(nav("me:wg"))
    return _screen(page, kb)


async def _note(ctx: Ctx) -> str:
    """Пока виджета нет на экране — подсказка, где потом поменять фон."""
    return "" if await ctx.repo.widget_placed(ctx.uid) else f"🖼 {BG_LATER}"


async def _look_row(ctx: Ctx, android: bool) -> list[Btn]:
    """«Как выглядит» — всем; «Фон виджета» — только когда виджет уже стоит на экране телефона."""
    suffix = ":and" if android else ""
    if await ctx.repo.widget_placed(ctx.uid):
        return [Btn("👀 Как выглядит", "me:wg:look" + suffix), Btn("🖼 Фон виджета", "me:wg:bg" + suffix)]
    return [Btn("👀 Как выглядит виджет", "me:wg:look" + suffix)]


def _apk_label() -> str:
    size = widget.apk_size()
    return f"⬇️ Скачать приложение · {size}" if size else "⬇️ Скачать приложение"


async def android_screen(ctx: Ctx) -> Screen:
    code = widget.android_code(await ctx.repo.widget_token(ctx.uid), ctx.cfg.widget_url)
    page = _page("🤖 Виджет для Android", [
        "Займёт пару минут. Виджет ставится вместе с небольшим приложением «Расписание»: без рекламы, "
        "из разрешений — только интернет и «Будильники», чтобы виджет менялся ровно к началу пары.",
    ], [
        ("Скачайте приложение", "Кнопка «⬇️ Скачать приложение» ниже — бот пришлёт файл."),
        ("Установите его",
         "Нажмите на присланный файл → «Установить». Если телефон спросит, разрешите установку из Telegram "
         "и вернитесь назад. Google Play Защита может предупредить о неизвестном приложении — "
         "нажмите «Всё равно установить»."),
        ("Подключите расписание",
         "Нажмите «📋 Скопировать код», откройте приложение «Расписание» → «Вставить код» → «Подключить»."),
        ("Добавьте виджет",
         "В приложении нажмите «Добавить виджет на экран» — или удерживайте палец на свободном месте "
         "рабочего стола → «Виджеты» → «Расписание». Размер — от 2×2 до 4×4."),
    ], done="Готово ✨ Цвета, фон, прозрачность и что показывать — в приложении, «Настроить вид». Без интернета виджет показывает сохранённое расписание.", note=await _note(ctx), footer=PRIVACY)
    kb: Kb = [await _look_row(ctx, True),
              [Btn(_apk_label(), "me:wg:apk")]]
    if len(code) <= widget.COPY_LIMIT:
        kb.append([Btn("📋 Скопировать код", copy=code, style="primary")])
    kb.append([Btn("📄 Код текстом", "me:wg:txt:and"), Btn("🔄 Новый код", "me:wg:new:and")])
    kb.append(nav("me:wg"))
    return _screen(page, kb)


async def platform_screen(ctx: Ctx, android: bool) -> Screen:
    return await (android_screen(ctx) if android else ios_screen(ctx))


def _look(android: bool) -> Screen:
    if android:
        text = ("<b>👀 Так виджет выглядит на Android</b>\n"
                "Большой, средний и маленький виджет на рабочем столе, справа — в тёмной теме. "
                "Сейчас идёт пара: аудитория, предмет и сколько осталось до конца, рядом — что будет дальше.\n\n"
                "Крупнее всего — номер аудитории, его видно издалека. Цвета виджет берёт из обоев телефона "
                "(Android 12 и новее). Размер можно менять — раскладка подстроится сама.")
        return Screen(text, [[Btn("🤖 К инструкции", "me:wg:and")]], photo_path=str(widget.ANDROID_PREVIEW_PATH))
    text = ("<b>👀 Так виджет выглядит на iPhone</b>\n"
            "Большой, средний и маленький виджет на экране «Домой», справа — экран блокировки. "
            "Сейчас идёт пара: аудитория, предмет и сколько осталось до конца, рядом — что будет дальше.\n\n"
            "Крупнее всего — номер аудитории, его видно издалека. "
            "Светлая или тёмная тема включается вместе с темой iPhone.")
    return Screen(text, [[Btn("🍏 К инструкции", "me:wg:ios")]], photo_path=str(widget.PREVIEW_PATH))


async def _code_text(ctx: Ctx, android: bool) -> Screen:
    token = await ctx.repo.widget_token(ctx.uid)
    if android:
        code, where, back = (widget.android_code(token, ctx.cfg.widget_url),
                             "откройте приложение «Расписание» → «Вставить код» (шаг 3)", "me:wg:and")
        block = f"<code>{fm.esc(code)}</code>"
    else:
        code, where, back = (widget.loader_code(token, ctx.cfg.widget_url),
                             "вставьте его в Scriptable (шаг 3 инструкции)", "me:wg:ios")
        block = f"<pre><code class=\"language-javascript\">{fm.esc(code)}</code></pre>"
    title = "📄 Код для приложения" if android else "📄 Код для Scriptable"
    text = f"<b>{title}</b>\nНажмите на код ниже — Telegram его скопирует. Затем {where}.\n\n{block}"
    # Код — в обычном сообщении: в нём Telegram копирует его одним нажатием.
    return Screen(text, [nav(back)], rich=False)


async def _new_code(ctx: Ctx, android: bool, confirmed: bool) -> Out:
    back = "me:wg:and" if android else "me:wg:ios"
    if confirmed:
        await ctx.repo.widget_token(ctx.uid, reset=True)
        await ctx.repo.audit(ctx.uid, "widget_token_reset", "android" if android else "ios")
        done = ("Готово: старый код больше не работает. Скопируйте новый и вставьте его в приложении (шаг 3)"
                if android else "Готово: старый код больше не работает. Вставьте новый код в Scriptable (шаги 2–3)")
        return Out(screen=await platform_screen(ctx, android), toast=done, alert=True)
    again = ("Новый код нужно будет вставить в приложение заново — шаг 3 инструкции." if android
             else "Новый код нужно будет вставить в Scriptable заново — шаги 2 и 3 инструкции.")
    page = _page("🔄 Сделать новый код?", [
        "Старый код сразу перестанет работать, и виджет с ним покажет «Код виджета больше не действует».",
        again,
    ])
    suffix = ":and" if android else ""
    return Out(screen=_screen(page, [[danger_btn("Сделать новый код", "me:wg:new:y" + suffix),
                                      Btn("Отмена", back)]]))


async def _apk(ctx: Ctx) -> Out:
    got = widget.apk()
    if got is None:
        return Out(toast="Файл приложения сейчас недоступен. Попробуйте позже.", alert=True)
    blob, sha = got
    await ctx.repo.audit(ctx.uid, "widget_apk", "")
    caption = (f"Приложение «Расписание» {widget.ANDROID_VERSION_NAME} — виджет расписания.\n"
               "Нажмите на файл → «Установить», затем вернитесь к инструкции (шаг 3).\n\n"
               f"SHA-256: {sha}")
    return Out(file=(widget.APK_NAME, blob, caption), toast="Отправляю файл приложения…")


# ── Фон виджета ──────────────────────────────────────────────

def _bg_kb(android: bool, custom: bool) -> Kb:
    suffix = ":and" if android else ""
    kb: Kb = [[Btn("🗺 Вернуть рельеф", "me:wg:bg:reset" + suffix)]] if custom else []
    kb.append(nav("me:wg:and" if android else "me:wg:ios"))
    return kb


async def _showcase(ctx: Ctx, jpeg: bytes) -> bytes | None:
    """Картинка «так будут выглядеть виджеты» с настоящим расписанием человека."""
    try:
        data = await widget.payload(ctx.repo, ctx.uid, ctx.now)
        return await asyncio.to_thread(widget_preview.showcase, jpeg, data, ctx.now)
    except Exception:
        log.exception("превью фона виджета не получилось")
        return None


NOT_PLACED = "Фон меняется после установки: сначала добавьте виджет на экран по инструкции"


def _wait(ctx: Ctx, android: bool) -> dict:
    return {"state": BG_STATE, "state_data": {"and": android, "at": int(ctx.now.timestamp())}}


async def _bg_screen(ctx: Ctx, android: bool) -> Out:
    if not await ctx.repo.widget_placed(ctx.uid):
        return Out(toast=NOT_PLACED, alert=True)
    state = _wait(ctx, android)
    phone = "телефоне" if android else "iPhone"
    jpeg = await ctx.repo.widget_bg(ctx.uid)
    if jpeg is None:
        text = ("<b>🖼 Фон виджета</b>\n"
                "Сейчас на фоне геодезический рельеф: горизонтали и отмывка, днём и ночью свой свет.\n\n"
                "Пришлите сюда любое фото — бот сразу покажет, как с ним будут выглядеть виджеты, "
                f"и поставит его фоном на {phone}.")
        preview = widget.ANDROID_PREVIEW_PATH if android else widget.PREVIEW_PATH
        return Out(screen=Screen(text, _bg_kb(android, False), photo_path=str(preview)), **state)
    text = ("<b>🖼 Фон виджета</b>\n"
            "Сейчас на фоне ваше фото — так выглядят виджеты.\n\n"
            "Чтобы заменить, пришлите другое фото. Чтобы вернуть геодезический рельеф, нажмите кнопку ниже.")
    image = await _showcase(ctx, jpeg)
    return Out(screen=Screen(text, _bg_kb(android, True), photo_bytes=image), **state)


async def _bg_reset(ctx: Ctx, android: bool) -> Out:
    done = "Готово: на фоне снова рельеф. Виджет обновится в течение получаса."
    if await ctx.repo.widget_bg_version(ctx.uid) == 0:
        done = "На фоне и так рельеф."
    else:
        await ctx.repo.clear_widget_bg(ctx.uid)
        await ctx.repo.audit(ctx.uid, "widget_bg_reset", "android" if android else "ios")
    if not await ctx.repo.widget_placed(ctx.uid):
        return Out(screen=await platform_screen(ctx, android), toast=done, clear_state=True)
    out = await _bg_screen(ctx, android)
    out.toast = done
    return out


def _too_soon(uid: int) -> bool:
    """Несколько фото подряд (альбом): ставим первое, остальные в ближайшие секунды пропускаем."""
    now = time.monotonic()
    if len(_last_photo) > 1000:
        for k in [k for k, t in _last_photo.items() if now - t > BG_GAP]:
            _last_photo.pop(k, None)
    last = _last_photo.get(uid)
    if last is not None and now - last < BG_GAP:
        return True
    _last_photo[uid] = now
    return False


async def on_photo(ctx: Ctx, data: dict | None, blob: bytes) -> Out:
    """Фото, присланное на экране «🖼 Фон виджета»."""
    data = data if isinstance(data, dict) else {}
    android = bool(data.get("and"))
    back = "me:wg:and" if android else "me:wg:ios"
    blocked = unavailable(ctx)
    if blocked:
        return Out(screen=Screen(blocked.toast or "Виджет сейчас недоступен."), clear_state=True)
    if not await ctx.repo.widget_placed(ctx.uid):
        return Out(screen=Screen(f"{NOT_PLACED}.", [nav(back)]), clear_state=True)
    try:
        opened = int(data.get("at") or 0)
    except (TypeError, ValueError):
        opened = 0
    if not 0 <= int(ctx.now.timestamp()) - opened <= BG_WAIT:
        return Out(screen=Screen("Чтобы поменять фон виджета, откройте «🖼 Фон виджета» и пришлите фото ещё раз.",
                                 [[Btn("🖼 Фон виджета", "me:wg:bg" + (":and" if android else ""))], nav(back)]),
                   clear_state=True)
    state = _wait(ctx, android)
    try:
        jpeg = await asyncio.to_thread(widget_bg.prepare, blob)
    except widget_bg.BadImage as e:
        return Out(screen=Screen(f"⚠️ {e}", _bg_kb(android, await ctx.repo.widget_bg_version(ctx.uid) > 0)),
                   **state)
    if _too_soon(ctx.uid):
        return Out()
    await ctx.repo.set_widget_bg(ctx.uid, jpeg)
    await ctx.repo.audit(ctx.uid, "widget_bg_set", f"{len(jpeg)} B")
    text = ("<b>✅ Фон поставлен</b>\n"
            "Так будут выглядеть виджеты — с вашим расписанием. Телефон подхватит фон "
            "при следующем обновлении виджета, обычно в течение получаса.\n\n"
            "Не нравится — пришлите другое фото или верните рельеф.")
    image = await _showcase(ctx, jpeg)
    return Out(screen=Screen(text, _bg_kb(android, True), photo_bytes=image), **state)


async def handle(ctx: Ctx, parts: list[str]) -> Out:
    out = await _handle(ctx, parts)
    if out.state is None and not (parts and parts[0] == "bg"):
        out.clear_state = True  # ушли с экрана «🖼 Фон виджета» — фото больше не ждём
    return out


async def _handle(ctx: Ctx, parts: list[str]) -> Out:
    blocked = unavailable(ctx)
    if blocked:
        return blocked
    act = parts[0] if parts else ""
    android = act == "and" or (len(parts) > 1 and parts[-1] == "and")
    if act in ("and", "ios"):
        return Out(screen=await platform_screen(ctx, android))
    if act == "apk":
        return await _apk(ctx)
    if act == "look":
        return Out(screen=_look(android))
    if act == "txt":
        return Out(screen=await _code_text(ctx, android))
    if act == "new":
        return await _new_code(ctx, android, len(parts) > 1 and parts[1] == "y")
    if act == "bg":
        if len(parts) > 1 and parts[1] == "reset":
            return await _bg_reset(ctx, android)
        return await _bg_screen(ctx, android)
    return Out(screen=await choice_screen(ctx))


async def open_android(ctx: Ctx) -> Out | None:
    """/start wa — «Открыть бота» из приложения на Android. None — показать обычный /start."""
    if not ctx.registered or unavailable(ctx):
        return None
    return Out(screen=await android_screen(ctx), clear_state=True)
