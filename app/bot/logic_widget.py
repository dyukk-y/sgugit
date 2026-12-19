"""«⚙️ Настройки → 📱 Виджет на телефон»: выбор телефона, инструкции для iPhone и Android.

Кнопки: me:wg — выбор телефона; me:wg:ios / me:wg:and — инструкции;
me:wg:look[:and] — картинка «как выглядит»; me:wg:txt[:and] — код текстом;
me:wg:new[:y][:and] — новый код; me:wg:apk — файл приложения для Android.
Суффикс :and возвращает человека к экрану Android, без него — к iPhone.

Каждый экран — Rich Message со своей разметкой (шаги — карточками), а text — тот же
экран обычным HTML для клиентов Telegram без Rich Messages.
"""
from __future__ import annotations

from app.bot.core import Btn, Ctx, Kb, Out, Screen, danger_btn, nav
from app.services import format as fm, widget

TITLE = "📱 Виджет на телефон"
PRIVACY = ("🔒 Код личный: по нему виджет узнаёт вас, поэтому не пересылайте его. "
           "Если код попал к другому человеку, нажмите «🔄 Новый код» — старый сразу перестанет работать.")


def _page(title: str, intro: list[str], steps: list[tuple[str, str]] = (), done: str = "",
          footer: str = "") -> tuple[str, str]:
    """Экран в двух видах: (обычный HTML, разметка Rich Messages)."""
    text = [f"<b>{title}</b>", *intro]
    rich = [f"<p><b>{title}</b></p>", *(f"<p>{p}</p>" for p in intro)]
    for i, (head, body) in enumerate(steps, 1):
        text.append(f"<b>{i}. {head}</b>\n{body}")
        rich.append(f"<details open><summary><b>{i}. {head}</b></summary><p>{body}</p></details>")
    if done:
        text.append(done)
        rich.append(f"<blockquote>{done}</blockquote>")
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

def choice_screen() -> Screen:
    page = _page(TITLE, [
        "Расписание прямо на экране телефона: какая пара идёт и сколько до её конца, что будет дальше "
        "и в какой аудитории.",
        "Виджет обновляется сам — открывать бота не нужно. Нажатие на виджет открывает расписание дня.",
    ], done="Какой у вас телефон?")
    return _screen(page, [
        [Btn("🍏 iPhone", "me:wg:ios"), Btn("🤖 Android", "me:wg:and")],
        nav("me:menu"),
    ])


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
    ], done="Готово ✨ Так же виджет ставится на экран блокировки.", footer=PRIVACY)
    kb: Kb = [[Btn("👀 Как выглядит виджет", "me:wg:look")],
              [Btn("⬇️ Scriptable в App Store", url=widget.APP_STORE_URL)]]
    if len(code) <= widget.COPY_LIMIT:
        kb.append([Btn("📋 Скопировать код", copy=code, style="primary")])
    kb.append([Btn("📄 Код текстом", "me:wg:txt"), Btn("🔄 Новый код", "me:wg:new")])
    kb.append(nav("me:wg"))
    return _screen(page, kb)


def _apk_label() -> str:
    size = widget.apk_size()
    return f"⬇️ Скачать приложение · {size}" if size else "⬇️ Скачать приложение"


async def android_screen(ctx: Ctx) -> Screen:
    code = widget.android_code(await ctx.repo.widget_token(ctx.uid), ctx.cfg.widget_url)
    page = _page("🤖 Виджет для Android", [
        "Займёт пару минут. Виджет ставится вместе с небольшим приложением «Расписание СГУГиТ»: без рекламы, "
        "из разрешений — только интернет и «Будильники», чтобы виджет менялся ровно к началу пары.",
    ], [
        ("Скачайте приложение", "Кнопка «⬇️ Скачать приложение» ниже — бот пришлёт файл."),
        ("Установите его",
         "Нажмите на присланный файл → «Установить». Если телефон спросит, разрешите установку из Telegram "
         "и вернитесь назад. Google Play Защита может предупредить о неизвестном приложении — "
         "нажмите «Всё равно установить»."),
        ("Подключите расписание",
         "Нажмите «📋 Скопировать код», откройте «Расписание СГУГиТ» → «Вставить код» → «Подключить»."),
        ("Добавьте виджет",
         "В приложении нажмите «Добавить виджет на экран» — или удерживайте палец на свободном месте "
         "рабочего стола → «Виджеты» → «Расписание СГУГиТ». Размер — от 2×2 до 4×4."),
    ], done="Готово ✨ Тёмная тема включается вместе с темой телефона.", footer=PRIVACY)
    kb: Kb = [[Btn("👀 Как выглядит виджет", "me:wg:look:and")],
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
                "Сейчас идёт пара: видно предмет, аудиторию и сколько осталось до конца, ниже — что будет дальше.\n\n"
                "Рельеф на фоне — фрагмент топокарты, он понемногу меняется в течение дня. "
                "Размер виджета можно менять — раскладка подстроится сама.")
        return Screen(text, [[Btn("🤖 К инструкции", "me:wg:and")]], photo_path=str(widget.ANDROID_PREVIEW_PATH))
    text = ("<b>👀 Так виджет выглядит на iPhone</b>\n"
            "Большой, средний и маленький виджет на экране «Домой», справа — экран блокировки. "
            "Сейчас идёт пара: видно предмет, аудиторию и сколько осталось до конца, ниже — что будет дальше.\n\n"
            "Рельеф на фоне — фрагмент топокарты, он понемногу меняется в течение дня. "
            "Светлая или тёмная тема включается вместе с темой iPhone.")
    return Screen(text, [[Btn("🍏 К инструкции", "me:wg:ios")]], photo_path=str(widget.PREVIEW_PATH))


async def _code_text(ctx: Ctx, android: bool) -> Screen:
    token = await ctx.repo.widget_token(ctx.uid)
    if android:
        code, where, back = (widget.android_code(token, ctx.cfg.widget_url),
                             "откройте «Расписание СГУГиТ» → «Вставить код» (шаг 3)", "me:wg:and")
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
    caption = (f"Приложение «Расписание СГУГиТ» {widget.ANDROID_VERSION_NAME} для виджета.\n"
               "Нажмите на файл → «Установить», затем вернитесь к инструкции (шаг 3).\n\n"
               f"SHA-256: {sha}")
    return Out(file=(widget.APK_NAME, blob, caption), toast="Отправляю файл приложения…")


async def handle(ctx: Ctx, parts: list[str]) -> Out:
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
    return Out(screen=choice_screen())


async def open_android(ctx: Ctx) -> Out | None:
    """/start wa — «Открыть бота» из приложения на Android. None — показать обычный /start."""
    if not ctx.registered or unavailable(ctx):
        return None
    return Out(screen=await android_screen(ctx), clear_state=True)
