"""Регистрация, профиль, уведомления и прочие экраны меню «Ещё»."""
from __future__ import annotations

import re
import time
from datetime import date, timedelta

from app import timeutil as tu
from app.bot import logic_schedule as ls, logic_teacher
from app.bot.core import Btn, Ctx, Kb, Out, Screen, danger_btn, home_btn, label_btn, month_row, nav
from app.db.repo import canonical_group_name, norm_group
from app.services import format as fm, widget
from app.services.fio import validate_fio

_FIO_TRIES: dict[int, list] = {}   # uid -> [попытки, заблокирован_до]
_FB_LAST: dict[int, float] = {}

WELCOME = ("<b>Бот расписания СГУГиТ</b> 👋\n"
           "Отправьте вашу группу (например, <code>ИС-11</code>), чтобы открыть студенческий режим.")


async def _show_add_group_button(ctx: Ctx) -> bool:
    """Показывает приглашение добавить бота, только если пользователь ещё не добавлял его в активную группу."""
    added = await ctx.repo.db.fetchone(
        "SELECT 1 FROM chats WHERE added_by = ? AND active = 1 LIMIT 1", ctx.uid)
    return added is None


async def main_menu(ctx: Ctx, show_intro: bool = False) -> Screen:
    if ctx.role == "teacher":
        return await logic_teacher.menu(ctx)

    show_add_group = await _show_add_group_button(ctx)
    group = await ctx.group()
    lines: list[str] = []
    if show_intro:
        intro = (ctx.repo.setting("interface_main_text") or
                 "<b>Привет! Я бот СГУГиТ 👋</b>\nРасписание, задания и напоминания — всё в одном месте.")
        lines.extend([intro, ""])

    if group:
        lines.append(f"👥 <b>{fm.esc(group['name'])}</b> · <b>Главное меню</b>")
    else:
        lines.append("<b>Главное меню</b>")

    day_name = tu.DAYS_SHORT[ctx.today.weekday()]
    lines.append(f"📅 <b>Сегодня · {day_name}, {tu.fmt_date(ctx.today, weekday=False)}</b>")

    lessons_today = []
    next_lesson = ""
    if group:
        lessons_today = await ctx.repo.lessons_day(int(group["id"]), tu.iso(ctx.today), ctx.user.get("subgroup"))
        active_today = [lesson for lesson in lessons_today if not lesson.get("cancelled")]
        if active_today:
            lines.append(f"План на день: <b>{len(active_today)} "
                         f"{'пара' if len(active_today) == 1 else 'пары' if len(active_today) < 5 else 'пар'}</b>")
        else:
            lines.append("Сегодня занятий нет 🎉")
        next_lesson = await ls.next_lesson_text(
            ctx, int(group["id"]), ctx.user.get("subgroup"), ensure=False)
        if next_lesson == "Ближайших занятий в расписании не нашёл.":
            next_lesson = ""
        if next_lesson:
            lines.extend(["", next_lesson])
        elif not active_today:
            lines.append("Ближайших занятий пока нет.")
        elif not next_lesson:
            lines.append("На сегодня пары закончились. Хорошего отдыха! 🌿")

        if ctx.verified or ctx.is_admin:
            hw_rows, hw_total = await ctx.repo.hw_today_summary(int(group["id"]), tu.iso(ctx.today), 4)
            if hw_total:
                done = await ctx.repo.hw_done_set(ctx.uid, [int(row["id"]) for row in hw_rows])
                lines.extend(["", f"📝 <b>Задания на сегодня · {hw_total}</b>"])
                for row in hw_rows:
                    mark = "✅" if int(row["id"]) in done else "▫️"
                    task = fm.esc(row["text"])
                    if len(task) > 105:
                        task = fm.esc(row["text"][:102]) + "…"
                    lines.append(f"{mark} <b>{fm.esc(row['subject'])}</b> — {task}")
                if hw_total > len(hw_rows):
                    lines.append(f"<i>И ещё {hw_total - len(hw_rows)}. Откройте раздел «Задания».</i>")
            else:
                lines.extend(["", "📝 <b>Заданий на сегодня нет</b>"])
    else:
        lines.append("Выберите учебную группу, чтобы увидеть расписание и задания.")

    if ctx.repo.flag("maintenance"):
        lines.extend(["", "⚠️ Идут технические работы."])

    sponsor = Btn(ctx.repo.setting("sponsor_button_title") or "💎 Спонсор",
                  url=ctx.repo.setting("sponsor_button_url") or "https://t.me/theyasha_bot?start=ref_6702947726")
    add_url = f"https://t.me/{ctx.bot_username}?startgroup&admin=pin_messages+delete_messages"
    # Личный кабинет (Mini App) — всегда первым рядом, если адрес задан
    cabinet = [[Btn("👤 Личный кабинет", web_app_url=ctx.cfg.mini_app_url)]] if ctx.cfg.mini_app_url else []
    rows: Kb = [
        *cabinet,
        [Btn("📅 Расписание", "s:d:today")],
        [Btn("📝 Задания", "h:l:0"), Btn("🔔 Уведомления", "me:ntf")],
        [Btn("👥 Другая группа", "me:other")],
        [Btn("🔎 Найти преподавателя", "me:findt")],
    ]
    if ctx.can_rate:
        rows.append([Btn("⭐ Оценить преподавателя", "t:l:m:0")])
    if show_add_group:
        rows.append([Btn("➕ Добавить в группу", url=add_url)])
    rows.append([Btn("⚙️ Настройки", "me:menu"), sponsor])
    return Screen("\n".join(lines), rows, rich=True)

async def start(ctx: Ctx) -> Out:
    first_visit = not ctx.user.get("private_started")
    await ctx.repo.update_user(ctx.uid, private_started=1)
    if ctx.role == "teacher" and ctx.user.get("_teacher_registered"):
        return Out(screen=await logic_teacher.menu(ctx), clear_state=True)
    if ctx.role == "teacher":
        await ctx.repo.update_user(ctx.uid, role="student")
        ctx.user["role"] = "student"
    ctx.user["private_started"] = 1
    if ctx.user.get("group_id"):
        # Приветствие — только при первом знакомстве; дальше /start сразу открывает рабочее меню.
        intro = first_visit or not ctx.repo.flag("ui_new_menu")
        return Out(screen=await main_menu(ctx, show_intro=intro), clear_state=True)
    welcome_rows: Kb = []
    if await _show_add_group_button(ctx):
        welcome_rows.append([Btn("➕ В чат", url=f"https://t.me/{ctx.bot_username}?startgroup&admin=pin_messages+delete_messages")])
    welcome = Screen(ctx.repo.setting("welcome_text") or WELCOME, welcome_rows)
    return Out(screen=welcome, state="reg:group", state_data={})


# /start g42 — ссылка «Поделиться расписанием» (см. logic_schedule.share_link)
SHARED_GROUP = re.compile(r"g\d{1,12}")


async def open_shared(ctx: Ctx, gid: int) -> Out:
    """Человек пришёл по ссылке на расписание группы: сразу показываем его, без поиска."""
    group = await ctx.repo.get_group(gid)
    if group is None or (ctx.role == "teacher" and ctx.user.get("_teacher_registered")):
        return await start(ctx)
    await ctx.repo.update_user(ctx.uid, private_started=1)
    ctx.user["private_started"] = 1
    own = ctx.user.get("group_id")
    if own:
        # Своя группа — обычный экран дня; чужая — просмотр, как через «Другая группа».
        other = None if int(own) == gid else gid
        return Out(screen=await ls.day_screen(ctx, "today", other), clear_state=True)
    day = await ls.day_screen(ctx, "today", gid)
    text = (day.text + "\n\n<b>Это ваша группа?</b> Если да — бот запомнит её, "
            "и расписание всегда будет под рукой.")
    # state reg:group — чтобы «Нет, другая» и ввод названия группы работали как обычно
    return Out(screen=Screen(text, _confirm_group_screen(group).kb, rich=True),
               state="reg:group", state_data={})


# /start d20261219, dn, hw, menu — нажатия на виджет телефона (widgets/iphone, widgets/android)
WIDGET_LINK = re.compile(r"d\d{8}|dn|hw|menu")


def _widget_date(payload: str) -> date | None:
    if not (payload.startswith("d") and payload[1:].isdigit()):
        return None
    try:
        return date(int(payload[1:5]), int(payload[5:7]), int(payload[7:9]))
    except ValueError:
        return None


async def open_from_widget(ctx: Ctx, payload: str) -> Out:
    """Человек нажал на виджет: сразу нужный экран, без главного меню.

    Пара или день → расписание этого дня (бот перепроверяет день: см. ls.widget_day);
    «Задания» → список заданий; подпись бота → главное меню.
    Без группы, у преподавателя и для «menu» — обычный /start.
    """
    if payload == "menu" or not ctx.user.get("group_id") or ctx.role == "teacher":
        return await start(ctx)
    await ctx.repo.update_user(ctx.uid, private_started=1)
    ctx.user["private_started"] = 1
    if payload == "hw":
        from app.bot import logic_hw
        return Out(screen=await logic_hw.list_screen(ctx, 0), clear_state=True)
    day = await ls.widget_day(ctx, _widget_date(payload))
    return Out(screen=await ls.day_screen(ctx, tu.iso(day)), clear_state=True)


def _confirm_group_screen(group: dict) -> Screen:
    # «Нет, другая» — чтобы опечатка в номере не превращалась в тупик
    return Screen("Ваша группа?", [[Btn(f"✅ Да, {group['name']}", f"r:g:{group['id']}", style="success"),
                                    Btn("Нет, другая", "r:again")]])


def _group_pick_screen(groups: list[dict], text_note: str = "") -> Screen:
    kb: Kb = [[Btn(g["name"], f"r:g:{g['id']}")] for g in groups[:6]]
    return Screen(text_note or "Выберите вашу группу:", kb)


async def _after_group(ctx: Ctx, gid: int) -> Out:
    await ctx.repo.update_user(ctx.uid, group_id=gid, subgroup=None)
    ctx.user["group_id"], ctx.user["subgroup"] = gid, None
    ctx._group_loaded = False
    return Out(screen=await main_menu(ctx), clear_state=True, toast="Группа сохранена")


async def on_cb_register(ctx: Ctx, parts: list[str]) -> Out:
    act = parts[0] if parts else ""
    if act in ("redo", "ok") and not ctx.user.get("group_id"):
        return await start(ctx)
    if act == "again":
        return Out(screen=Screen("Напишите номер группы ещё раз, например <code>ИС-11</code> или <code>МД-22.1</code>."),
                   state="reg:group", state_data={})
    if act == "g" and len(parts) > 1 and parts[1].isdigit():
        g = await ctx.repo.get_group(int(parts[1]))
        if not g:
            return Out(toast="Группа не найдена", alert=True)
        return await _after_group(ctx, g["id"])
    if act == "redo":
        return Out(screen=Screen("Введите ФИО: <code>Фамилия Имя Отчество</code>"), state="reg:fio", state_data={})
    if act == "ok":
        state, data = await ctx.repo.get_state(ctx.uid)
        fio, verdict = data.get("fio"), data.get("verdict")
        if state != "reg:fio_confirm" or not fio:
            return Out(screen=Screen("Введите ФИО: <code>Фамилия Имя Отчество</code>"),
                       state="reg:fio", state_data={})
        status = "pending"  # подтверждает только автопроверка (после паузы и всех проверок) или администратор
        dup = await ctx.repo.fio_duplicate(ctx.user.get("group_id"), fio, ctx.uid)
        await ctx.repo.update_user(ctx.uid, fio=fio, fio_status=status, fio_submitted_at=tu.now_ts())
        ctx.user["fio"], ctx.user["fio_status"] = fio, status
        note = "дубликат в группе" if dup else (data.get("reasons") or "")
        await ctx.repo.audit(ctx.uid, "register", f"{status}:{verdict}" + (f":{note}" if note else ""))
        menu = await main_menu(ctx)
        opens = "задания и оценки преподавателей" if ctx.can_rate else "задания"
        if data.get("confident") and not dup:
            delay = ctx.repo.int_setting("fio_auto_delay_min")
            menu.text = (f"Готово! Расписание уже доступно. ФИО проходит автоматическую проверку — обычно до {delay} мин. "
                         f"После подтверждения откроются {opens}.\n\n") + menu.text
        else:
            menu.text = ("Готово! Расписание уже доступно. ФИО отправлено на проверку администратору — "
                         f"после подтверждения откроются {opens}.\n\n") + menu.text
        return Out(screen=menu, clear_state=True)
    return Out(toast="Неизвестное действие")


async def on_text_register(ctx: Ctx, state: str, data: dict, text: str) -> Out:
    if state == "reg:group":
        canonical = canonical_group_name(text)
        if canonical is None:
            return Out(screen=Screen(
                "Введите только название группы в формате <code>МД-22.1</code> или <code>ИС-11</code>.\n\n"
                "Варианты <code>мд22.1</code>, <code>мд221</code> и <code>мд-221</code> тоже распознаются."),
                state="reg:group", state_data=data)
        key = norm_group(canonical)
        all_groups = await ctx.repo.all_groups()
        # Сначала только точное совпадение нормализованного кода. Оно не зависит
        # от того, как группа записана в источнике (Э-22.1 / э221 / Э 22.1).
        groups = [g for g in all_groups if norm_group(g.get("name", "")) == key or g.get("norm") == key]
        # На английской раскладке буквой E часто пытаются набрать «Э». Сначала
        # ищем точную «Е»-группу, и только при её отсутствии проверяем вариант «Э».
        if not groups and canonical.startswith("Е-") and len(canonical.split("-", 1)[0]) == 1:
            alias_key = norm_group("Э-" + canonical.split("-", 1)[1])
            groups = [g for g in all_groups if norm_group(g.get("name", "")) == alias_key or g.get("norm") == alias_key]
        if not groups:
            total = await ctx.repo.count("groups")
            sync = ctx.services.get("sync")
            try:
                last_ok = int(ctx.repo.setting("sync_last_ok") or 0)
            except (TypeError, ValueError):
                last_ok = 0
            # Если нужной группы нет в кэше, обновляем каталог при пустой БД или
            # когда синхронизация устарела. Так не зацикливаем сетевые запросы на опечатках.
            refresh_after = max(300, int(getattr(ctx.cfg, "sync_interval_min", 30)) * 60)
            should_sync = total == 0 or (tu.now_ts() - last_ok >= refresh_after)
            if sync is not None and ctx.repo.flag("sync_enabled") and should_sync:
                try:
                    await sync.run_once()
                except Exception:
                    # Ошибка уже журналируется сервисом синхронизации.
                    pass
                all_groups = await ctx.repo.all_groups()
                groups = [g for g in all_groups if norm_group(g.get("name", "")) == key or g.get("norm") == key]
                if not groups and canonical.startswith("Е-") and len(canonical.split("-", 1)[0]) == 1:
                    alias_key = norm_group("Э-" + canonical.split("-", 1)[1])
                    groups = [g for g in all_groups if norm_group(g.get("name", "")) == alias_key or g.get("norm") == alias_key]
                total = await ctx.repo.count("groups")
                if len(groups) == 1:
                    return Out(screen=_confirm_group_screen(groups[0]), state="reg:group", state_data=data)
                if len(groups) > 1:
                    return Out(screen=_group_pick_screen(groups), state="reg:group", state_data=data)
            if total == 0:
                error = ctx.repo.setting("sync_last_error") if hasattr(ctx.repo, "setting") else ""
                suffix = f"\nТехническая причина: <code>{fm.esc(error[:180])}</code>" if error else ""
                return Out(screen=Screen(
                    "Не удалось получить расписание с сайта автоматически. Попробуйте ещё раз через минуту." + suffix),
                    state="reg:group", state_data=data)
            # Если точного совпадения нет, предложим похожие реальные группы, но никогда
            # не привяжем пользователя автоматически к группе с похожим названием.
            candidates = await ctx.repo.search_groups(canonical, limit=5)
            candidates = [g for g in candidates if norm_group(g.get("name", "")) != key]
            if candidates:
                return Out(screen=_group_pick_screen(
                    candidates, f"Точную группу <code>{fm.esc(canonical)}</code> не нашёл.\n"
                    "Возможно, вы имели в виду одну из этих групп:"), state="reg:group", state_data=data)
            return Out(screen=Screen(f"Группа <code>{fm.esc(canonical)}</code> не найдена. Проверьте номер группы."),
                       state="reg:group", state_data=data)
        if len(groups) == 1:
            return Out(screen=_confirm_group_screen(groups[0]), state="reg:group", state_data=data)
        return Out(screen=_group_pick_screen(groups), state="reg:group", state_data=data)
    if state == "reg:fio":
        tries = _FIO_TRIES.setdefault(ctx.uid, [0, 0.0])
        if tries[1] and time.time() < tries[1]:
            wait = int((tries[1] - time.time()) // 60) + 1
            return Out(screen=Screen(f"Слишком много попыток. Подождите {wait} мин. и попробуйте снова."),
                       state="reg:fio", state_data=data)
        stop, bad = await ctx.repo.stoplists()
        res = validate_fio(text, stop, bad, ctx=await ctx.repo.fio_context())
        if res.verdict == "reject":
            tries[0] += 1
            if tries[0] >= 15:
                await ctx.repo.audit(ctx.uid, "fio_abuse", f"{tries[0]} попыток")
            if tries[0] % 5 == 0:
                tries[1] = time.time() + 600
                return Out(screen=Screen("Слишком много неудачных попыток. Подождите 10 минут."),
                           state="reg:fio", state_data=data)
            return Out(screen=Screen(f"{res.message}\n\nПопробуйте ещё раз: <code>Фамилия Имя Отчество</code>"),
                       state="reg:fio", state_data=data)
        _FIO_TRIES.pop(ctx.uid, None)
        kb = [[Btn("✅ Да, всё верно", "r:ok"), Btn("✏️ Изменить", "r:redo")]]
        return Out(screen=Screen(f"Ваше ФИО: <b>{fm.esc(res.fio)}</b>\nВсё верно?", kb),
                   state="reg:fio_confirm",
                   state_data={"fio": res.fio, "verdict": res.verdict, "confident": res.confident, "reasons": res.code})
    return Out(screen=await main_menu(ctx), clear_state=True)


# ---------------- настройки ----------------
async def more_menu(ctx: Ctx) -> Screen:
    if ctx.role == "teacher":
        return await logic_teacher.menu(ctx)
    # Основные параметры собраны в одном коротком меню.
    kb: Kb = [
        [Btn("🔔 Уведомления", "me:ntf")],
        [Btn("👤 Мой профиль", "me:prof")],
        [Btn("📆 В календарь", "me:ics")],
        [Btn("❓ Помощь", "me:help"), Btn("💬 Поддержка", "me:fb")],
    ]
    if ctx.repo.flag("ui_widget"):
        kb.append([Btn("📱 Виджет на телефон", "me:wg")])
    if ctx.is_admin:
        kb.append([Btn("🛠 Админ-панель", "ad:menu")])
    else:
        # опасное — в самом низу, отдельной строкой
        kb.append([Btn("⚠️ Удалить мои данные", "me:forget")])
    kb.append([home_btn()])
    return Screen("<b>⚙️ Настройки</b>\nУведомления, профиль, группа и помощь — всё в одном месте.", kb)


# ---------------- виджет на телефон ----------------
WIDGET_CHOICE_TEXT = (
    "<b>📱 Виджет на телефон</b>\n"
    "Расписание прямо на экране телефона: какая пара идёт, что будет дальше и в какой аудитории. "
    "Виджет обновляется сам — открывать бота не нужно, а нажатие на него открывает расписание дня.\n\n"
    "Какой у вас телефон?")

WIDGET_IOS_TEXT = (
    "<b>🍏 Виджет для iPhone</b>\n"
    "Займёт пару минут. Понадобится бесплатное приложение <b>Scriptable</b> — через него iPhone показывает виджет.\n\n"
    "<b>1. Установите Scriptable</b> — кнопка «⬇️ Установить Scriptable» ниже.\n\n"
    "<b>2. Скопируйте код</b> — кнопка «📋 Скопировать код».\n\n"
    "<b>3. Вставьте код в Scriptable.</b> Откройте приложение, нажмите <b>+</b> в правом верхнем углу, "
    "коснитесь пустого экрана и выберите «Вставить». Затем нажмите <b>▶︎</b> внизу справа — "
    "появится «✅ Виджет готов».\n\n"
    "<b>4. Добавьте виджет.</b> На экране «Домой» удерживайте палец на свободном месте → "
    "«Изменить» → «Добавить виджет» → <b>Scriptable</b> → выберите размер → «Добавить виджет».\n\n"
    "<b>5. Выберите скрипт.</b> Удерживайте палец на новом виджете → «Изменить виджет» → "
    "в строке <b>Script</b> выберите скрипт из шага 3 (обычно он называется Untitled Script).\n\n"
    "Готово ✨ Так же виджет ставится на экран блокировки.\n\n"
    "🔒 <i>Код личный: по нему виджет узнаёт вас, поэтому не пересылайте его. "
    "Если код попал к другому человеку, нажмите «🔄 Новый код» — старый перестанет работать.</i>")


WIDGET_ANDROID_TEXT = (
    "<b>🤖 Виджет для Android</b>\n"
    "Займёт пару минут. Виджет ставится как небольшое приложение «Расписание СГУГиТ»: без рекламы, "
    "из разрешений — только интернет, чтобы забирать ваше расписание у бота.\n\n"
    "<b>1. Скачайте приложение</b> — кнопка «⬇️ Скачать приложение» ниже: бот пришлёт файл.\n\n"
    "<b>2. Установите его.</b> Нажмите на присланный файл → «Установить». Если телефон спросит, "
    "разрешите установку из Telegram («Настройки» → «Разрешить из этого источника») и вернитесь назад. "
    "Google Play Защита может предупредить о неизвестном приложении — нажмите «Всё равно установить».\n\n"
    "<b>3. Подключите расписание.</b> Нажмите «📋 Скопировать код», откройте приложение "
    "«Расписание СГУГиТ» → «Вставить код» → «Подключить».\n\n"
    "<b>4. Добавьте виджет.</b> В приложении нажмите «Добавить виджет на экран» — или удерживайте палец "
    "на свободном месте рабочего стола → «Виджеты» → «Расписание СГУГиТ». Размер меняется от 2×2 до 4×4.\n\n"
    "Готово ✨ Тёмная тема включается вместе с темой телефона.\n\n"
    "🔒 <i>Код личный: по нему виджет узнаёт вас, поэтому не пересылайте его. "
    "Если код попал к другому человеку, нажмите «🔄 Новый код» — старый перестанет работать.</i>")


def _widget_unavailable(ctx: Ctx) -> Out | None:
    if not ctx.repo.flag("ui_widget"):
        return Out(toast="Виджет сейчас выключен", alert=True)
    if not ctx.cfg.widget_url:
        if ctx.is_admin:
            return Out(toast="Виджет не работает: не задан адрес MINI_APP_URL (или WIDGET_URL) с https://", alert=True)
        return Out(toast="Виджет временно недоступен. Попробуйте позже.", alert=True)
    if not ctx.user.get("group_id"):
        return Out(toast="Сначала выберите группу: виджет показывает её расписание", alert=True)
    return None


async def widget_ios_screen(ctx: Ctx) -> Screen:
    code = widget.loader_code(await ctx.repo.widget_token(ctx.uid), ctx.cfg.widget_url)
    kb: Kb = [[Btn("👀 Как это выглядит", "me:wg:look")],
              [Btn("⬇️ Установить Scriptable", url=widget.APP_STORE_URL)]]
    if len(code) <= widget.COPY_LIMIT:
        kb.append([Btn("📋 Скопировать код", copy=code, style="primary")])
    kb.append([Btn("📄 Показать код текстом", "me:wg:txt"), Btn("🔄 Новый код", "me:wg:new")])
    kb.append(nav("me:wg"))
    return Screen(WIDGET_IOS_TEXT, kb)


async def widget_android_screen(ctx: Ctx) -> Screen:
    code = widget.android_code(await ctx.repo.widget_token(ctx.uid), ctx.cfg.widget_url)
    kb: Kb = [[Btn("👀 Как это выглядит", "me:wg:look:and")],
              [Btn("⬇️ Скачать приложение", "me:wg:apk")]]
    if len(code) <= widget.COPY_LIMIT:
        kb.append([Btn("📋 Скопировать код", copy=code, style="primary")])
    kb.append([Btn("📄 Показать код текстом", "me:wg:txt:and"), Btn("🔄 Новый код", "me:wg:new:and")])
    kb.append(nav("me:wg"))
    return Screen(WIDGET_ANDROID_TEXT, kb)


async def widget_screen(ctx: Ctx, android: bool) -> Screen:
    return await (widget_android_screen(ctx) if android else widget_ios_screen(ctx))


async def open_widget_android(ctx: Ctx) -> Out:
    """/start wa — ссылка «Открыть бота» из приложения на Android: сразу его инструкция и код."""
    if not ctx.registered or _widget_unavailable(ctx):
        return await start(ctx)
    return Out(screen=await widget_android_screen(ctx), clear_state=True)


async def _widget(ctx: Ctx, parts: list[str]) -> Out:
    """me:wg — выбор телефона; me:wg:ios / me:wg:and — инструкции; :and в конце — экран Android."""
    blocked = _widget_unavailable(ctx)
    if blocked:
        return blocked
    act = parts[0] if parts else ""
    android = act == "and" or (len(parts) > 1 and parts[-1] == "and")
    back = "me:wg:and" if android else "me:wg:ios"
    if act == "and":
        return Out(screen=await widget_android_screen(ctx))
    if act == "ios":
        return Out(screen=await widget_ios_screen(ctx))
    if act == "apk":
        got = widget.apk()
        if got is None:
            return Out(toast="Файл приложения сейчас недоступен. Попробуйте позже.", alert=True)
        blob, sha = got
        await ctx.repo.audit(ctx.uid, "widget_apk", "")
        return Out(file=(widget.APK_NAME, blob,
                         "Приложение «Расписание СГУГиТ» для виджета. Нажмите на файл → «Установить», "
                         "затем вернитесь к инструкции (шаг 3).\n\nSHA-256: " + sha),
                   toast="Отправляю файл приложения…")
    if act == "look" and android:
        return Out(screen=Screen(
            "<b>👀 Так виджет выглядит на Android</b>\n"
            "Большой, средний и маленький виджет на рабочем столе, справа — в тёмной теме. "
            "Сейчас идёт пара: видно предмет, аудиторию и сколько осталось до конца, а ниже — что будет дальше.\n\n"
            "Рельеф на фоне — фрагмент топокарты: он понемногу меняется в течение дня. "
            "Размер виджета меняется как угодно — раскладка подстраивается сама.",
            [[Btn("🤖 К инструкции", "me:wg:and")]],
            photo_path=str(widget.ANDROID_PREVIEW_PATH)))
    if act == "look":
        return Out(screen=Screen(
            "<b>👀 Так виджет выглядит на iPhone</b>\n"
            "Большой, средний и маленький виджет на экране «Домой», справа — экран блокировки. "
            "Сейчас идёт пара: видно предмет, аудиторию и сколько осталось до конца, а ниже — что будет дальше.\n\n"
            "Рельеф на фоне — фрагмент топокарты: он понемногу меняется в течение дня, а светлая или тёмная "
            "тема включается вместе с темой iPhone.",
            [[Btn("🍏 К инструкции", "me:wg:ios")]],
            photo_path=str(widget.PREVIEW_PATH)))
    if act == "txt" and android:
        code = widget.android_code(await ctx.repo.widget_token(ctx.uid), ctx.cfg.widget_url)
        return Out(screen=Screen(
            "<b>📄 Код для приложения</b>\n"
            "Нажмите на код ниже — Telegram его скопирует. Затем откройте приложение «Расписание СГУГиТ» "
            "→ «Вставить код».\n\n"
            f"<code>{fm.esc(code)}</code>",
            [nav("me:wg:and")]))
    if act == "txt":
        # Запасной путь: старые версии Telegram не показывают кнопку «Скопировать».
        code = widget.loader_code(await ctx.repo.widget_token(ctx.uid), ctx.cfg.widget_url)
        return Out(screen=Screen(
            "<b>📄 Код для Scriptable</b>\n"
            "Нажмите на код ниже — Telegram его скопирует. Затем вставьте код в Scriptable (шаг 3 инструкции).\n\n"
            f"<pre><code class=\"language-javascript\">{fm.esc(code)}</code></pre>",
            [nav("me:wg:ios")]))
    if act == "new":
        suffix = ":and" if android else ""
        if len(parts) > 1 and parts[1] == "y":
            await ctx.repo.widget_token(ctx.uid, reset=True)
            await ctx.repo.audit(ctx.uid, "widget_token_reset", "")
            done = ("Готово: старый код больше не работает. Скопируйте новый и вставьте в приложении (шаг 3)"
                    if android else "Готово: старый код больше не работает. Вставьте новый код в Scriptable (шаги 2–3)")
            return Out(screen=await widget_screen(ctx, android), toast=done, alert=True)
        again = ("Новый код нужно будет вставить в приложение заново: шаг 3 инструкции." if android
                 else "Новый код нужно будет вставить в Scriptable заново: шаги 2 и 3 инструкции.")
        return Out(screen=Screen(
            "<b>🔄 Сделать новый код?</b>\n"
            "Старый код перестанет работать, и виджет с ним покажет «Код виджета больше не действует». " + again,
            [[danger_btn("Сделать новый код", "me:wg:new:y" + suffix), Btn("Отмена", back)]]))
    return Out(screen=Screen(WIDGET_CHOICE_TEXT, [
        [Btn("🍏 iPhone", "me:wg:ios"), Btn("🤖 Android", "me:wg:and")],
        nav("me:menu"),
    ]))


async def _forget(ctx: Ctx, confirm: bool) -> Out:
    if ctx.is_admin:
        return Out(toast="Сначала снимите с себя права администратора", alert=True)
    if not confirm:
        return Out(screen=Screen(
            "Удалить ваши данные из бота?\n\n"
            "Сотрутся ФИО, группа, настройки уведомлений, обращения в поддержку и отметки о выполненных заданиях. "
            "Задания, которые вы добавили для группы, останутся у группы без вашего имени.\n\n"
            "Отменить это нельзя. Вернуться можно в любой момент через /start.",
            [[danger_btn("Удалить", "me:forget:y"), Btn("Отмена", "me:menu")]]))
    await ctx.repo.audit(ctx.uid, "forget_me", "")
    await ctx.repo.forget_user(ctx.uid)
    return Out(screen=Screen("Готово — ваши данные удалены. Если захотите вернуться, нажмите /start."),
               clear_state=True)


def _status_text(ctx: Ctx) -> str:
    s = ctx.user.get("fio_status")
    return {"verified": "подтверждено ✅", "pending": "на проверке ⏳", "rejected": "отклонено ❌"}.get(s, "не указано")


async def profile_screen(ctx: Ctx) -> Screen:
    g = await ctx.group()
    sub = ctx.user.get("subgroup")
    role = {"super": "главный администратор", "admin": "администратор", "teacher": "преподаватель"}.get(ctx.role, "студент")
    lines = ["<b>👤 Профиль студента</b>",
             f"👥 <b>Группа:</b> {fm.esc(g['name']) if g else 'не выбрана'}",
             f"🪪 <b>ФИО:</b> {fm.esc(ctx.user.get('fio') or '—')} · {_status_text(ctx)}",
             f"🧩 <b>Подгруппа:</b> {sub if sub else 'все'}",
             f"🎭 <b>Роль:</b> {role}",
             ("\nФИО необязательно для расписания. " + ("Подтверждённое ФИО нужно для заданий и оценок преподавателей." if ctx.can_rate else "Подтверждённое ФИО нужно для раздела заданий.")) if not ctx.is_admin else ""]
    kb: Kb = [
        [Btn("🎓 Моя сессия", "me:session")],
        [Btn("✏️ Изменить ФИО", "me:fio")],
        [Btn("🔄 Сменить группу", "me:grp")],
        [Btn("Все" + (" ✅" if not sub else ""), "me:sub:0"),
         Btn("1" + (" ✅" if sub == 1 else ""), "me:sub:1"),
         Btn("2" + (" ✅" if sub == 2 else ""), "me:sub:2")],
        nav("me:menu"),
    ]
    if not ctx.user.get("fio"):
        kb.insert(2, [Btn("✏️ Указать ФИО", "r:redo")])
    return Screen("\n".join(line for line in lines if line), kb)


async def _session_rows(ctx: Ctx) -> tuple[dict | None, list[dict]]:
    """Загружает актуальные события сессии из расписания и админского импорта."""
    gid = ctx.user.get("group_id")
    if not gid:
        return None, []
    group = await ctx.group()
    subgroup = ctx.user.get("subgroup")
    kinds = ("экзамен", "зачет", "дифференц", "консультац", "аттестация")
    rows = await ctx.repo.upcoming_kind(int(gid), tu.iso(ctx.today), kinds, 60)
    rows = [row for row in rows
            if not row.get("cancelled")
            and (row.get("subgroup") is None or subgroup is None or row.get("subgroup") == subgroup)]
    imported = await ctx.repo.upcoming_session_events(int(gid), tu.iso(ctx.today), 100)
    imported = [row for row in imported
                if row.get("subgroup") is None or subgroup is None or row.get("subgroup") == subgroup]
    rows.extend(imported)
    rows.sort(key=lambda row: (row["day"], row.get("start_t") or row.get("start") or "", row.get("subject") or ""))
    return group, rows


def _session_event_lines(event: dict) -> list[str]:
    kind = fm.esc(event.get("kind") or "Аттестация")
    subject = fm.esc(event.get("subject") or "Предмет не указан")
    lines = [f"• <b>{kind}</b> · <b>{subject}</b>"]
    start = event.get("start_t") or event.get("start") or ""
    end = event.get("end_t") or event.get("end") or ""
    if start and end:
        lines.append(f"  🕒 {fm.esc(start)}–{fm.esc(end)}")
    elif start or end:
        lines.append(f"  🕒 {fm.esc(start or end)}")
    if event.get("teacher"):
        lines.append(f"  👨‍🏫 {fm.esc(event['teacher'])}")
    if event.get("room"):
        lines.append(f"  📍 {fm.esc(event['room'])}")
    if event.get("subgroup"):
        lines.append(f"  👥 Подгруппа {fm.esc(str(event['subgroup']))}")
    return lines


def _session_date_label(day: date) -> str:
    month = tu.MONTHS_GEN[day.month - 1][:3]
    return f"{day.day:02d} {month} · {tu.DAYS_SHORT[day.weekday()].lower()}"


def _session_header(group: dict | None, subgroup: int | None, enabled: bool) -> list[str]:
    group_name = fm.esc(group["name"]) if group else "ваша группа"
    return [
        "<b>🎓 Моя сессия</b>",
        f"👥 <b>{group_name}</b>" + (f" · подгруппа {subgroup}" if subgroup else ""),
        f"🔔 Напоминания: <b>{'включены' if enabled else 'выключены'}</b>",
    ]


async def session_screen(ctx: Ctx) -> Screen:
    """Главное меню сессии: сначала только даты, подробности открываются отдельно."""
    if not ctx.user.get("group_id"):
        return Screen("<b>🎓 Моя сессия</b>\nСначала выберите учебную группу в профиле.",
                      [[Btn("👤 Открыть профиль", "me:prof")], nav("m:home")])

    group, rows = await _session_rows(ctx)
    enabled = bool(ctx.user.get("session_notify", 0))
    raw_lead_days = str(ctx.user.get("session_notify_days", "3,1") or "3,1")
    lead_days = {int(value) for value in raw_lead_days.split(",") if value in ("0", "1", "3", "7")}
    if not lead_days:
        lead_days = {1, 3}
    lead_labels = {0: "в день события", 1: "за 1 день", 3: "за 3 дня", 7: "за 7 дней"}
    lead_values = [lead_labels[value] for value in (0, 1, 3, 7) if value in lead_days]
    lead_label = ", ".join(lead_values[:-1]) + (" и " if len(lead_values) > 1 else "") + lead_values[-1]
    lines = _session_header(group, ctx.user.get("subgroup"), enabled)
    lines.extend([f"⏰ Сроки напоминаний: <b>{lead_label}</b>", "",
                  "Выберите дату, чтобы посмотреть зачёты, экзамены и консультации."])
    kb: Kb = []
    if rows:
        by_day: dict[str, int] = {}
        for row in rows:
            by_day[row["day"]] = by_day.get(row["day"], 0) + 1
        lines.insert(2, f"📚 Дней с событиями: <b>{len(by_day)}</b> · всего событий: <b>{len(rows)}</b>")
        buttons = [
            Btn(f"📅 {_session_date_label(tu.parse_iso(day))} · {count}", f"me:session:day:{day}")
            for day, count in sorted(by_day.items())
        ]
        kb.extend([buttons[i:i + 2] for i in range(0, len(buttons), 2)])
        kb.append([Btn("📋 Весь список", "me:session:all")])
    else:
        lines.extend(["", "Пока нет опубликованных дат зачётов и экзаменов.",
                      "Когда расписание появится, даты отобразятся здесь."])
    notify_label = "🔕 Выключить напоминания" if enabled else "🔔 Включить напоминания"
    kb.extend([
        [Btn(("✅ " if 0 in lead_days else "") + "В день", "me:session:lead:0"),
         Btn(("✅ " if 1 in lead_days else "") + "За 1 день", "me:session:lead:1")],
        [Btn(("✅ " if 3 in lead_days else "") + "За 3 дня", "me:session:lead:3"),
         Btn(("✅ " if 7 in lead_days else "") + "За 7 дней", "me:session:lead:7")],
        [Btn(notify_label, "me:session:notify")],
        [Btn("🔄 Обновить", "me:session:refresh")],
        [Btn("👤 Профиль", "me:prof"), Btn("🏠 Меню", "m:home")],
    ])
    return Screen("\n".join(lines), kb)


async def session_day_screen(ctx: Ctx, day_text: str) -> Screen:
    """Подробности экзаменов и зачётов за выбранную дату."""
    try:
        selected = date.fromisoformat(day_text)
    except (TypeError, ValueError):
        return await session_screen(ctx)
    group, rows = await _session_rows(ctx)
    day_rows = [row for row in rows if row.get("day") == selected.isoformat()]
    enabled = bool(ctx.user.get("session_notify", 0))
    lines = _session_header(group, ctx.user.get("subgroup"), enabled)
    lines.extend(["", f"📅 <b>{tu.DAYS_FULL[selected.weekday()]}, {tu.fmt_date(selected)}</b>"])
    if day_rows:
        lines.append(f"Событий: <b>{len(day_rows)}</b>")
        for event in day_rows:
            lines.append("")
            lines.extend(_session_event_lines(event))
    else:
        lines.extend(["", "На эту дату событий не найдено. Возможно, расписание обновилось."])
    kb: Kb = [
        [Btn("◀ К датам сессии", "me:session"), Btn("📋 Весь список", "me:session:all")],
        [Btn("🔄 Обновить", f"me:session:refresh:day:{selected.isoformat()}")],
        [Btn("👤 Профиль", "me:prof"), Btn("🏠 Меню", "m:home")],
    ]
    return Screen("\n".join(lines), kb)


async def session_all_screen(ctx: Ctx) -> Screen:
    """Полный список сессии, сгруппированный по дням."""
    if not ctx.user.get("group_id"):
        return await session_screen(ctx)
    group, rows = await _session_rows(ctx)
    enabled = bool(ctx.user.get("session_notify", 0))
    lines = _session_header(group, ctx.user.get("subgroup"), enabled)
    if rows:
        lines.extend(["", f"📚 <b>Весь список · {len(rows)} событий</b>"])
        previous_day = None
        for event in rows:
            current_day = event["day"]
            if current_day != previous_day:
                day = tu.parse_iso(current_day)
                lines.extend(["", f"📅 <b>{tu.DAYS_FULL[day.weekday()]}, {tu.fmt_date(day)}</b>"])
                previous_day = current_day
            lines.extend(_session_event_lines(event))
    else:
        lines.extend(["", "Пока нет опубликованных дат зачётов и экзаменов."])
    kb: Kb = [
        [Btn("◀ К датам сессии", "me:session")],
        [Btn("🔄 Обновить", "me:session:refresh:all")],
        [Btn("👤 Профиль", "me:prof"), Btn("🏠 Меню", "m:home")],
    ]
    return Screen("\n".join(lines), kb)


def _tick(on: bool) -> str:
    return "✅" if on else "⬜"


def _onoff(on: bool) -> str:
    return "ВКЛ ✅" if on else "ВЫКЛ ⬜"


async def notif_screen(ctx: Ctx) -> Screen:
    """Экран уведомлений. Одна настройка = одна кнопка на всю ширину с состоянием в подписи;
    время и «за сколько минут» — по две кнопки в ряд (короткие подписи), чтобы на телефоне текст не обрезался."""
    u = ctx.user
    enabled = bool(u.get("n_enabled", 1))
    ev, ch = bool(u["n_evening"]), bool(u["n_changes"])
    before = int(u["n_before"] or 0)
    heading = "🔔 Уведомления преподавателя" if ctx.role == "teacher" else "🔔 Уведомления"
    hint = ("Уведомления относятся ко всем занятиям, которые найдены в вашем преподавательском расписании. "
            "Нажмите на пункт, чтобы изменить настройку." if ctx.role == "teacher"
            else "Нажмите на пункт, чтобы включить или выключить его. Состояние написано на кнопке.")
    lines = [f"<b>{heading}</b>", hint, ""]
    lines.append(f"Все уведомления: {'включены' if enabled else 'ВЫКЛЮЧЕНЫ'}")
    lines.append(f"🌙 Расписание на завтра: {'в ' + u['n_evening_time'] if ev else 'выкл'}")
    lines.append(f"⏰ Напоминание перед занятием: {'за ' + str(before) + ' мин' if before else 'выкл'}")
    lines.append(f"🔄 Изменения расписания: {'присылать' if ch else 'не присылать'}")
    if not enabled:
        lines.append("\nСейчас ничего не приходит. Отдельные настройки сохранены и заработают после включения.")
    elif not ctx.repo.flag("notify_changes") and ch:
        lines.append("\nℹ️ Рассылку изменений временно отключила администрация.")
    if ctx.repo.flag("ui_new_menu"):
        return Screen("\n".join(lines), _notif_kb_compact(u, enabled, ev, ch, before))
    kb: Kb = [
        [Btn(f"🔔 Все уведомления: {_onoff(enabled)}", "me:n:all:t")],
        [Btn(f"🌙 Вечерняя сводка: {_onoff(ev)}", "me:n:ev:t")],
        [Btn(("✅ " if u["n_evening_time"] == t else "") + f"🕒 {t}", f"me:n:et:{t.replace(':', '')}") for t in ("19:00", "20:00")],
        [Btn(("✅ " if u["n_evening_time"] == t else "") + f"🕒 {t}", f"me:n:et:{t.replace(':', '')}") for t in ("21:00", "22:00")],
        [Btn("🕒 Время сводки", "me:n:custom_evening")],
        [Btn(f"🔄 Изменения в расписании: {_onoff(ch)}", "me:n:ch:t")],
        [Btn((("✅ " if before == m else "") + ("⏰ Перед парой: выкл" if m == 0 else f"⏰ За {m} мин")), f"me:n:bf:{m}") for m in (0, 15)],
        [Btn((("✅ " if before == m else "") + f"⏰ За {m} мин"), f"me:n:bf:{m}") for m in (30, 60)],
        [Btn("⏱ Интервал", "me:n:custom_before")],
        nav("m:home"),
    ]
    return Screen("\n".join(lines), kb)


_EVENING_TIMES = ("19:00", "20:00", "21:00", "22:00")
_BEFORE_MINUTES = (0, 15, 30, 60)


def _notif_kb_compact(u: dict, enabled: bool, ev: bool, ch: bool, before: int) -> Kb:
    """Тот же экран в 7 рядов вместо 11. Выбранное время подсвечено цветом —
    подписи по 4–6 символов, поэтому ряды не разваливаются на телефоне."""
    def pick(on: bool) -> str | None:
        return "primary" if on else None

    def state(on: bool) -> str:
        return "вкл ✅" if on else "выкл ⬜"

    cur = u["n_evening_time"]
    times = [Btn(t, f"me:n:et:{t.replace(':', '')}", style=pick(cur == t)) for t in _EVENING_TIMES]
    # своё время показываем вместо карандаша, чтобы было видно, что оно выбрано
    custom = cur not in _EVENING_TIMES
    times.append(Btn(cur if custom else "✏️", "me:n:custom_evening", style=pick(custom)))
    mins = [Btn("выкл" if m == 0 else f"{m} мин", f"me:n:bf:{m}", style=pick(before == m))
            for m in _BEFORE_MINUTES]
    mins.append(Btn(f"{before} мин" if before not in _BEFORE_MINUTES else "✏️", "me:n:custom_before",
                    style=pick(before not in _BEFORE_MINUTES)))
    return [
        [Btn(f"🔔 Все уведомления · {state(enabled)}", "me:n:all:t")],
        [Btn(f"🌙 Сводка на завтра · {state(ev)}", "me:n:ev:t")],
        times,
        [Btn(f"🔄 Изменения · {state(ch)}", "me:n:ch:t")],
        [label_btn("⏰ Напоминать перед парой")],
        mins,
        nav("m:home"),
    ]


def _teacher_kb(ctx: Ctx, d: date | None) -> Kb:
    """Кнопки под карточкой преподавателя: листание дней без ручного ввода даты."""
    day_label = ls.day_label
    day = d or ctx.today
    prev_d, next_d = day - timedelta(days=1), day + timedelta(days=1)
    tomorrow = ctx.today + timedelta(days=1)
    return [
        [Btn(f"‹ {day_label(prev_d)}", f"me:ft:{tu.iso(prev_d)}"), Btn("📆", f"me:ftc:{day:%Y-%m}"),
         Btn(f"{day_label(next_d)} ›", f"me:ft:{tu.iso(next_d)}")],
        [Btn("Сегодня", f"me:ft:{tu.iso(ctx.today)}", style="primary" if day == ctx.today else None),
         Btn("Завтра", f"me:ft:{tu.iso(tomorrow)}", style="primary" if d == tomorrow else None),
         Btn("Неделя", f"me:ftw:{tu.iso(tu.monday_of(day))}")],
        [Btn("🔎 Другой преподаватель", "me:findt")],
        nav("m:home"),
    ]


async def _teacher_found(ctx: Ctx, query: str, d: date | None) -> Out:
    from app.bot import logic_find

    picks: list[tuple[str, str]] = []
    scr = await logic_find.teacher_answer(ctx, query, d, picks)
    data = {"query": query}
    if picks:
        # Однофамильцы: по кнопке с инициалами открываем нужного человека
        data["picks"] = [q for _, q in picks]
        scr.kb = [[Btn(label, f"me:ftp:{i}")] for i, (label, _) in enumerate(picks)]
        scr.kb += [[Btn("🔎 Другой преподаватель", "me:findt")], nav("m:home")]
    elif ctx.repo.flag("ui_new_teacher"):
        scr.kb = _teacher_kb(ctx, d)
    else:
        scr.kb = [[Btn("📅 Расписание на сегодня", "me:ft:" + tu.iso(ctx.today))],
                  [Btn("📆 Выбрать другую дату", f"me:ftc:{ctx.today:%Y-%m}")],
                  [Btn("🔎 Другой преподаватель", "me:findt")], nav("m:home")]
    return Out(screen=scr, state="me:findt_result", state_data=data)


async def _teacher_nav(ctx: Ctx, act: str, arg: str) -> Out:
    import calendar as cal
    from app.bot import logic_find

    state, data = await ctx.repo.get_state(ctx.uid)
    query = str(data.get("query") or "") if state == "me:findt_result" else ""
    if not query:
        return Out(toast="Сначала найдите преподавателя", alert=True)
    if act == "ftp":
        picks = data.get("picks") or []
        if not arg.isdigit() or int(arg) >= len(picks):
            return Out(toast="Список устарел — найдите преподавателя заново", alert=True)
        return await _teacher_found(ctx, picks[int(arg)], None)
    if act == "findt_today":
        return await _teacher_found(ctx, query, ctx.today)
    if act == "ft":
        try:
            d = date.fromisoformat(arg)
        except ValueError:
            d = ctx.today
        return await _teacher_found(ctx, query, d)
    if act == "ftw":
        try:
            monday = tu.monday_of(date.fromisoformat(arg))
        except ValueError:
            monday = tu.monday_of(ctx.today)
        scr = await logic_find.teacher_week(ctx, query, monday)
        prev_w, next_w = monday - timedelta(days=7), monday + timedelta(days=7)
        scr.kb = [[Btn(f"‹ {tu.fmt_dm(prev_w)}", f"me:ftw:{tu.iso(prev_w)}"),
                   Btn(f"{tu.fmt_dm(next_w)} ›", f"me:ftw:{tu.iso(next_w)}")],
                  [Btn(tu.DAYS_SHORT[i], f"me:ft:{tu.iso(monday + timedelta(days=i))}") for i in range(6)],
                  [Btn("🔎 Другой преподаватель", "me:findt")], nav("m:home")]
        return Out(screen=scr, state="me:findt_result", state_data=data)
    # календарь месяца (и старая кнопка «Выбрать другую дату» из истории чата)
    try:
        y, m = (int(x) for x in arg.split("-"))
        first = date(y, m, 1)
    except (ValueError, TypeError):
        first = ctx.today.replace(day=1)
    last_day = cal.monthrange(first.year, first.month)[1]
    last = first.replace(day=last_day)
    surname, initials = logic_find._parse_query(query)
    busy = {l["day"] for l in await ctx.repo.teacher_lessons(surname, initials, tu.iso(first), tu.iso(last))}
    prev_m = (first - timedelta(days=1)).replace(day=1)
    next_m = (last + timedelta(days=1))
    kb: Kb = [month_row(first, prev_m, next_m, f"me:ftc:{prev_m:%Y-%m}", f"me:ftc:{next_m:%Y-%m}"),
              [label_btn(x) for x in tu.DAYS_SHORT]]
    row: list[Btn] = [label_btn(" ")] * first.weekday()
    for dnum in range(1, last_day + 1):
        d = first.replace(day=dnum)
        text = f"{dnum}•" if tu.iso(d) in busy else str(dnum)
        row.append(Btn(f"[{text}]" if d == ctx.today else text, f"me:ft:{tu.iso(d)}"))
        if len(row) == 7:
            kb.append(row)
            row = []
    if row:
        kb.append(row + [label_btn(" ")] * (7 - len(row)))
    kb.append([Btn("Сегодня", f"me:ft:{tu.iso(ctx.today)}"), home_btn()])
    return Out(screen=Screen("<b>Выберите дату</b>\n• — в этот день у преподавателя есть пары", kb),
               state="me:findt_result", state_data=data)


async def on_cb_me(ctx: Ctx, parts: list[str]) -> Out:
    act = parts[0] if parts else "menu"
    repo = ctx.repo
    if act == "menu":
        return Out(screen=await more_menu(ctx), clear_state=True)
    if act == "prof":
        return Out(screen=await profile_screen(ctx))
    if act == "session":
        action = parts[1] if len(parts) > 1 else ""
        if action == "notify":
            enabled = not bool(ctx.user.get("session_notify", 0))
            await repo.update_user(ctx.uid, session_notify=int(enabled))
            ctx.user.update(await repo.get_user(ctx.uid) or {})
            return Out(screen=await session_screen(ctx),
                       toast="Напоминания о сессии включены" if enabled else "Напоминания о сессии выключены")
        if action == "lead" and len(parts) > 2 and parts[2] in ("0", "1", "3", "7"):
            days = int(parts[2])
            raw = str(ctx.user.get("session_notify_days", "3,1") or "3,1")
            selected = {int(value) for value in raw.split(",") if value in ("0", "1", "3", "7")}
            if days in selected:
                selected.remove(days)
            else:
                selected.add(days)
            if not selected:
                return Out(toast="Оставьте хотя бы один срок напоминания", alert=True)
            saved = ",".join(str(value) for value in (0, 1, 3, 7) if value in selected)
            await repo.update_user(ctx.uid, session_notify_days=saved)
            ctx.user.update(await repo.get_user(ctx.uid) or {})
            labels = {0: "в день события", 1: "за 1 день", 3: "за 3 дня", 7: "за 7 дней"}
            label_values = [labels[value] for value in (0, 1, 3, 7) if value in selected]
            label = ", ".join(label_values[:-1]) + (" и " if len(label_values) > 1 else "") + label_values[-1]
            return Out(screen=await session_screen(ctx), toast=f"Сроки напоминаний: {label}")
        if action == "day" and len(parts) > 2:
            return Out(screen=await session_day_screen(ctx, parts[2]))
        if action == "all":
            return Out(screen=await session_all_screen(ctx))
        if action == "refresh":
            view = parts[2] if len(parts) > 2 else ""
            if view == "day" and len(parts) > 3:
                return Out(screen=await session_day_screen(ctx, parts[3]), toast="Сессия обновлена")
            if view == "all":
                return Out(screen=await session_all_screen(ctx), toast="Сессия обновлена")
            return Out(screen=await session_screen(ctx), toast="Сессия обновлена")
        return Out(screen=await session_screen(ctx))
    if act == "help":
        if ctx.role == "teacher":
            return Out(screen=await logic_teacher.on_cb(ctx, ["help"]))
        help_text = (ls.help_text(ctx) + "\n\n"
                     "<b>Режим преподавателя</b>\n"
                     "Если вы преподаватель, откройте режим преподавателя по кнопке ниже. "
                     "Если случайно выбрали не тот режим, здесь же можно переключиться обратно. "
                     "Группа и студенческие данные сохраняются.")
        return Out(screen=Screen(help_text + "\n\n<b>Полезные ссылки</b>", [
            [Btn("👨‍🏫 Перейти в режим преподавателя", "p:register")],
            [Btn("🌐 Сайт СГУГиТ", url="https://sgugit.ru/"), Btn("📅 Расписание вуза", url="https://sgugit.ru/raspisanie/")],
            [Btn("🏛 Структура и кафедры", url="https://sgugit.ru/university/struct/kafedry/")],
            nav("me:menu")
        ]))
    if act == "ntf":
        return Out(screen=await notif_screen(ctx))
    if act == "n" and len(parts) >= 2:
        field = parts[1]
        val = parts[2] if len(parts) >= 3 else ""
        if field == "custom_evening":
            return Out(screen=Screen("Введите время вечерней сводки в формате ЧЧ:ММ, например 20:35.", [nav("me:ntf")]), state="me:n_evening_time", state_data={})
        if field == "custom_before":
            return Out(screen=Screen("За сколько минут до пары напоминать? Введите число от 1 до 180.", [nav("me:ntf")]), state="me:n_before", state_data={})
        if field == "all" and val == "t":
            await repo.update_user(ctx.uid, n_enabled=0 if ctx.user.get("n_enabled", 1) else 1)
        elif field == "ev" and val == "t":
            await repo.update_user(ctx.uid, n_evening=0 if ctx.user["n_evening"] else 1)
        elif field == "et" and val.isdigit() and len(val) == 4:
            hhmm = f"{val[:2]}:{val[2:]}"
            if hhmm in ("19:00", "20:00", "21:00", "22:00"):
                await repo.update_user(ctx.uid, n_evening_time=hhmm)
        elif field == "bf" and val in ("0", "15", "30", "60"):
            await repo.update_user(ctx.uid, n_before=int(val))
        elif field == "ch" and val == "t":
            await repo.update_user(ctx.uid, n_changes=0 if ctx.user["n_changes"] else 1)
        ctx.user.update(await repo.get_user(ctx.uid) or {})
        return Out(screen=await notif_screen(ctx))
    if act == "sub" and len(parts) > 1 and parts[1] in ("0", "1", "2"):
        await repo.update_user(ctx.uid, subgroup=int(parts[1]) or None)
        ctx.user["subgroup"] = int(parts[1]) or None
        return Out(screen=await profile_screen(ctx), toast="Сохранено")
    if act == "fio":
        return Out(screen=Screen("✏️ Напишите ФИО полностью в формате <code>Фамилия Имя Отчество</code>. После проверки оно обновится в профиле.", [nav("me:prof")]), state="me:fio", state_data={})
    if act == "grp":
        return Out(screen=Screen("Напишите новую группу, например <code>ИС-11</code>", [nav("me:prof")]),
                   state="reg:group", state_data={"change": 1})
    if act == "other":
        return Out(screen=Screen("👥 <b>Расписание другой группы</b>\nНапишите код группы, например <code>ИС-11</code>. Ваша основная группа не изменится. Если передумали — нажмите «Назад» или «Меню».",
                                 [nav("m:home")]), state="me:other", state_data={})
    if act == "findt":
        return Out(screen=Screen("Напишите фамилию преподавателя (можно с инициалами): покажу, где он сейчас или где его найти.",
                                 [nav("m:home")]), state="me:findt", state_data={})
    if act == "forget":
        return await _forget(ctx, len(parts) > 1 and parts[1] == "y")
    if act == "wg":
        return await _widget(ctx, parts[1:])
    if act in ("findt_today", "findt_date", "ft", "ftw", "ftc", "ftp"):
        return await _teacher_nav(ctx, act, parts[1] if len(parts) > 1 else "")
    if act == "ics":
        gid = ctx.user.get("group_id")
        if not gid:
            return Out(toast="Сначала выберите группу", alert=True)
        rows = await repo.lessons_range(gid, tu.iso(ctx.today), tu.iso(ctx.today + timedelta(days=60)),
                                        ctx.user.get("subgroup"))
        if not rows:
            return Out(toast="В ближайшие 60 дней занятий нет", alert=True)
        g = await ctx.group()
        return Out(file=("schedule.ics", fm.make_ics(rows, g["name"] if g else "Группа"),
                         "Расписание на 60 дней. Откройте файл, чтобы добавить его в календарь."),
                   toast="Файл отправлен")
    if act == "fb":
        tickets = await repo.db.fetchall(
            "SELECT t.id, t.created_at, t.status, (SELECT text FROM support_messages m WHERE m.ticket_id = t.id ORDER BY m.id LIMIT 1) AS first_text, "
            "(SELECT COUNT(*) FROM support_messages m WHERE m.ticket_id = t.id) AS n "
            "FROM support_tickets t WHERE t.user_id = ? ORDER BY t.id DESC LIMIT 10", ctx.uid)
        if not tickets:
            tid = await repo.db.insert("INSERT INTO support_tickets (user_id, created_at, status) VALUES (?, ?, 'open')", ctx.uid, tu.now_ts())
            return Out(screen=Screen(f"<b>💬 Обращение №{tid}</b>\nНапишите вопрос администрации. Переписка сохранится здесь, а ответ придёт в этот чат.", [nav("me:menu")]),
                       state="me:fb", state_data={"ticket_id": tid})
        lines = ["<b>📨 Обращения в поддержку</b>", "Выберите обращение, чтобы прочитать переписку, или создайте новое."]
        kb = []
        for t in tickets:
            snippet = (t.get("first_text") or "Без текста").replace("\n", " ")[:24]
            kb.append([Btn(f"💬 Обращение №{t['id']} · {snippet}", f"me:ticket:{t['id']}")])
        kb.append([Btn("➕ Новое обращение", "me:fbnew")])
        kb.append(nav("me:menu"))
        if not tickets:
            lines.append("\nУ вас пока нет обращений.")
        return Out(screen=Screen("\n".join(lines), kb), clear_state=True)
    if act == "fbnew":
        tid = await repo.db.insert("INSERT INTO support_tickets (user_id, created_at, status) VALUES (?, ?, 'open')", ctx.uid, tu.now_ts())
        return Out(screen=Screen(f"<b>💬 Обращение №{tid}</b>\nОпишите вопрос одним или несколькими сообщениями. Ответ администратора появится в этом диалоге.", [nav("me:fb")]),
                   state="me:fb", state_data={"ticket_id": tid})
    if act == "ticket" and len(parts) > 1 and parts[1].isdigit():
        tid = int(parts[1])
        ticket = await repo.db.fetchone("SELECT * FROM support_tickets WHERE id = ? AND user_id = ?", tid, ctx.uid)
        if not ticket:
            return Out(toast="Обращение не найдено", alert=True)
        rows = await repo.db.fetchall("SELECT * FROM support_messages WHERE ticket_id = ? ORDER BY id DESC LIMIT 20", tid)
        rows.reverse()
        lines = [f"<b>💬 Обращение №{tid}</b>"]
        for m in rows:
            stamp = time.strftime("%d.%m %H:%M", time.localtime(int(m["created_at"])))
            who = "👤 Вы" if m["sender_role"] == "user" else "🛠 Администратор"
            lines.append(f"\n{who} · {stamp}\n{fm.esc(m['text'][:700])}")
        if len(lines) == 1:
            lines.append("\nПока сообщений нет. Напишите свой вопрос ниже.")
        return Out(screen=Screen("\n".join(lines)[:3900], [[Btn("✍️ Написать сообщение", f"me:ticketreply:{tid}")], nav("me:fb")]))
    if act == "ticketreply" and len(parts) > 1 and parts[1].isdigit():
        tid = int(parts[1])
        ticket = await repo.db.fetchone("SELECT id FROM support_tickets WHERE id = ? AND user_id = ?", tid, ctx.uid)
        if not ticket:
            return Out(toast="Обращение не найдено", alert=True)
        return Out(screen=Screen(f"💬 Обращение №{tid}\nНапишите сообщение — оно добавится в эту переписку.", [nav(f"me:ticket:{tid}")]),
                   state="me:fb", state_data={"ticket_id": tid})
    if act == "mydata":
        g = await ctx.group()
        n_ratings = await repo.count("ratings", "user_id = ?", ctx.uid)
        n_hw = await repo.count("homework", "author_id = ?", ctx.uid)
        text = ("<b>Что бот хранит о вас</b>\n"
                f"• Telegram ID и @username\n• Группа: {fm.esc(g['name']) if g else '—'}\n"
                f"• ФИО: {fm.esc(ctx.user.get('fio') or '—')}\n• Настройки уведомлений\n"
                f"• Оценок преподавателям: {n_ratings}\n• Добавленных заданий: {n_hw}")
        kb = [[Btn("🗑 Удалить мои данные", "me:del")], nav("me:prof")]
        return Out(screen=Screen(text, kb))
    if act == "del":
        if len(parts) > 1 and parts[1] == "y":
            await repo.update_user(ctx.uid, fio=None, fio_status="none", group_id=None, username=None, tg_name=None,
                                   subgroup=None, n_evening=0, n_before=0, n_changes=0)
            await repo.audit(ctx.uid, "self_delete", "")
            return Out(screen=Screen("Ваши данные удалены. Оценки остаются без привязки к вам. "
                                     "Чтобы начать заново, нажмите /start."), clear_state=True)
        return Out(screen=Screen("Удалить ФИО, группу и настройки? Это нельзя отменить.",
                                 [[Btn("Да, удалить", "me:del:y"), Btn("Отмена", "me:mydata")]]))
    if act == "head":
        return Out(toast="Функция старосты отключена")
    return Out(toast="Неизвестное действие")


async def on_text_me(ctx: Ctx, state: str, data: dict, text: str) -> Out:
    if state == "me:n_evening_time":
        value = text.strip()
        if not tu.hhmm_to_min(value) and value != "00:00":
            return Out(screen=Screen("Неверный формат. Введите время ЧЧ:ММ, например 20:35."), state=state, state_data=data)
        try:
            h, m = map(int, value.split(":"))
            if not (0 <= h <= 23 and 0 <= m <= 59): raise ValueError
        except ValueError:
            return Out(screen=Screen("Время должно быть от 00:00 до 23:59."), state=state, state_data=data)
        await ctx.repo.update_user(ctx.uid, n_evening_time=value)
        ctx.user.update(await ctx.repo.get_user(ctx.uid) or {})
        return Out(screen=await notif_screen(ctx), clear_state=True, toast="Время сохранено")
    if state == "me:n_before":
        try: minutes = int(text.strip())
        except ValueError: minutes = -1
        if not 1 <= minutes <= 180:
            return Out(screen=Screen("Введите целое число от 1 до 180."), state=state, state_data=data)
        await ctx.repo.update_user(ctx.uid, n_before=minutes)
        ctx.user.update(await ctx.repo.get_user(ctx.uid) or {})
        return Out(screen=await notif_screen(ctx), clear_state=True, toast="Интервал сохранён")
    if state == "me:fio":
        if await ctx.repo.fio_changes_since(ctx.uid, tu.now_ts() - 86400) >= 3:
            return Out(screen=Screen("За последние сутки ФИО уже менялось несколько раз. Попробуйте завтра "
                                     "или напишите администратору.", [nav("me:prof")]), clear_state=True)
        tries = _FIO_TRIES.setdefault(ctx.uid, [0, 0.0])
        if tries[1] and time.time() < tries[1]:
            wait = int((tries[1] - time.time()) // 60) + 1
            return Out(screen=Screen(f"Слишком много попыток. Подождите {wait} мин. и попробуйте снова.", [nav("me:prof")]),
                       state="me:fio", state_data=data)
        stop, bad = await ctx.repo.stoplists()
        res = validate_fio(text, stop, bad, ctx=await ctx.repo.fio_context())
        if res.verdict == "reject":
            tries[0] += 1
            if tries[0] % 5 == 0:
                tries[1] = time.time() + 600
            return Out(screen=Screen(f"{res.message}\n\nПопробуйте ещё раз: <code>Фамилия Имя Отчество</code>", [nav("me:prof")]), state="me:fio", state_data=data)
        _FIO_TRIES.pop(ctx.uid, None)
        status = "pending"
        await ctx.repo.update_user(ctx.uid, fio=res.fio, fio_status=status, fio_submitted_at=tu.now_ts())
        await ctx.repo.audit(ctx.uid, "fio_changed", status)
        ctx.user["fio"], ctx.user["fio_status"] = res.fio, status
        return Out(screen=Screen(f"ФИО обновлено: <b>{fm.esc(res.fio)}</b>\nСтатус: {_status_text(ctx)}", [nav("me:prof")]), clear_state=True)
    if state == "me:other":
        groups = await ctx.repo.search_groups(text)
        if not groups:
            return Out(screen=Screen("Не нашёл такую группу. Попробуйте ещё раз.", [nav("m:home")]),
                       state="me:other", state_data={})
        typed = norm_group(text)
        guessed = not any(typed == g["norm"] or typed in g["norm"] for g in groups)
        if len(groups) == 1 and not guessed:
            return Out(screen=await ls.day_screen(ctx, "today", groups[0]["id"]), clear_state=True)
        kb = [[Btn(g["name"], f"s:d:today:{g['id']}")] for g in groups[:6]] + [nav("m:home")]
        if guessed:
            # Нашлось только похожее название — не подменяем молча, а спрашиваем.
            title = f"Группу «{fm.esc(text.strip()[:30])}» не нашёл. Может быть, вы имели в виду:"
            return Out(screen=Screen(title, kb), state="me:other", state_data={})
        return Out(screen=Screen("Выберите группу:", kb), clear_state=True)
    if state in ("me:findt", "me:findt_result", "me:findt_date"):
        # После найденного преподавателя можно сразу написать другую фамилию —
        # раньше такой текст проваливался в настройки.
        from app.services.nlu import extract_teacher

        known = await ctx.repo.known_surnames()
        query = extract_teacher(text, known)
        if not query:
            words = text.split()
            query = " ".join(words[:2]).lower() if words else ""
        return await _teacher_found(ctx, query, None)
    if state == "me:fb":
        ticket_id = int(data.get("ticket_id") or 0)
        if not ticket_id:
            return Out(screen=Screen("Сначала выберите или создайте обращение.", [[Btn("📨 Мои обращения", "me:fb")]]), clear_state=True)
        ticket = await ctx.repo.db.fetchone("SELECT id FROM support_tickets WHERE id = ? AND user_id = ?", ticket_id, ctx.uid)
        if not ticket:
            return Out(screen=Screen("Обращение не найдено. Откройте список обращений.", [[Btn("📨 Мои обращения", "me:fb")]]), clear_state=True)
        now = time.time()
        # В режиме диалога пользователь может отправлять несколько сообщений подряд.
        _FB_LAST[ctx.uid] = now
        await ctx.repo.db.execute(
            "INSERT INTO support_messages (user_id, sender_role, text, created_at, seen, ticket_id) VALUES (?, 'user', ?, ?, 0, ?)",
            ctx.uid, text[:3000], tu.now_ts(), ticket_id)
        return Out(screen=Screen(f"✅ Сообщение добавлено в обращение №{ticket_id}.\nМожете продолжить переписку или открыть историю.",
                                 [[Btn("💬 Открыть диалог", f"me:ticket:{ticket_id}")], [Btn("📨 Все обращения", "me:fb"), home_btn()]]),
                   state="me:fb", state_data={"ticket_id": ticket_id})
    return Out(screen=await more_menu(ctx), clear_state=True)
