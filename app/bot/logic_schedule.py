"""Экраны расписания и ответы на вопросы обычным текстом."""
from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from app import timeutil as tu
from app.bot import logic_find
from app.bot.core import Btn, Ctx, Kb, Screen, home_btn, label_btn, month_row, nav
from app.services import format as fm
from app.services.nlu import Intent

log = logging.getLogger(__name__)



async def _ensure_group_schedule(ctx: Ctx, gid: int) -> None:
    """Подтягивает пустое расписание не чаще штатного интервала синхронизации."""
    try:
        # Старые записи за прошлый семестр не должны считаться актуальным кэшем.
        count = await ctx.repo.count("lessons", "group_id = ? AND day >= ?", gid, tu.iso(ctx.today))
    except Exception:
        return
    if count:
        return

    sync = ctx.services.get("sync")
    if sync is None or not ctx.repo.flag("sync_enabled"):
        return

    now = tu.now_ts()
    # Недавняя полная синхронизация уже проверила источник: отсутствие занятий
    # для этой группы не повод скачивать расписания всех групп при каждом открытии.
    try:
        last_ok = int(ctx.repo.setting("sync_last_ok") or 0)
    except (TypeError, ValueError):
        last_ok = 0
    interval = max(180, int(ctx.cfg.sync_interval_min)) * 60
    if last_ok > 0 and 0 <= now - last_ok < interval:
        return

    # После ошибки также выдерживаем интервал, а не повторяем тяжёлую загрузку
    # каждые две минуты при каждом запросе расписания.
    try:
        last_try = int(ctx.repo.setting("sync_demand_attempt") or 0)
    except (TypeError, ValueError):
        last_try = 0
    retry_after = max(300, interval)
    if last_try > 0 and now - last_try < retry_after:
        return

    # Отмечаем попытку до сетевого вызова: параллельные клики не запустят загрузку.
    await ctx.repo.set_setting("sync_demand_attempt", str(now))
    try:
        report = await sync.run_once()
        if not report.ok:
            log.warning("Не удалось загрузить расписание группы id=%s: %s", gid, report.message)
    except Exception:
        # Сбой загрузки не должен ломать экран расписания; ниже покажем сохранённое состояние.
        return


def _sfx(other: int | None) -> str:
    return f":{other}" if other else ""


def _schedule_status_line(lessons: list[dict], now) -> str | None:
    current, upcoming = fm.now_status(lessons, now)
    if fm.NEW_LOOK:
        minute = now.hour * 60 + now.minute
        if current:
            left = (tu.hhmm_to_min(current["end_t"]) or minute) - minute
            return f"▶️ идёт сейчас: <b>{fm.esc(current['subject'])}</b> · {fm.left_word(left)}"
        if upcoming:
            wait = (tu.hhmm_to_min(upcoming["start_t"]) or minute) - minute
            return (f"⏭ дальше: <b>{fm.esc(upcoming['subject'])}</b> в {upcoming['start_t']}"
                    f" · через {tu.fmt_duration(max(1, wait))}")
        return None
    if current:
        return f"▶️ Сейчас идёт: <b>{fm.esc(current['subject'])}</b> · до {current['end_t']}"
    if upcoming:
        return f"⏭ Следующая: <b>{fm.esc(upcoming['subject'])}</b> · {upcoming['start_t']}–{upcoming['end_t']}"
    return None


def _freshness(ctx: Ctx) -> str | None:
    try:
        last = int(ctx.repo.setting("sync_last_ok") or 0)
    except ValueError:
        last = 0
    fails = ctx.repo.int_setting("sync_fail_count") if ctx.repo.setting("sync_fail_count") else 0
    if not last:
        if fails >= 1:
            return "⚠️ Не удалось получить расписание с сайта вуза; подтверждённой свежести данных нет. Проверьте позже."
        return None
    age_h = (tu.now_ts() - last) / 3600
    if fm.NEW_LOOK and not fails and age_h <= 6:
        # Свежие данные тоже подписываем: видно, что бот не показывает старьё.
        return fm.updated_word(last, ctx.now)
    if fails >= 1 or age_h > 6:
        when = datetime.fromtimestamp(last, tu.tz()).strftime("%d.%m %H:%M")
        age = max(0, int(age_h))
        return f"⚠️ Данные обновлены {when} (примерно {age} ч. назад). Сайт вуза сейчас недоступен или не обновляется; показано сохранённое расписание."
    return None


def day_label(d: date) -> str:
    """«Пн 13» — подпись на кнопках листания дней."""
    return f"{tu.DAYS_SHORT[d.weekday()]} {d.day}"


def _mark(selected: bool, text: str, data: str) -> Btn:
    # Открытый день подсвечиваем цветом, а не «✓»: с галочкой подпись не влезает
    # в ряд из трёх кнопок, и раскладка для телефона разбила бы его на три строки.
    return Btn(text, data, style="primary" if selected else None)


def _resolve_day(token: str, today: date) -> date:
    if token == "today":
        return today
    if token == "tom":
        return today + timedelta(days=1)
    try:
        return date.fromisoformat(token)
    except ValueError:
        return today


WIDGET_DAYS_AHEAD = 60  # дальше этого ссылка виджета считается ошибкой — выбираем день сами


async def widget_day(ctx: Ctx, asked: date | None = None) -> date:
    """Какой день открыть по нажатию на виджет телефона.

    Виджет присылает день, который он показывал. Но картинку виджета iPhone
    обновляет сам и с опозданием, поэтому день проверяется по текущему времени:
    - будущий день (до WIDGET_DAYS_AHEAD) открывается как есть;
    - сегодня — если пары ещё будут (идёт пара или впереди есть неотменённая);
    - иначе, а также для прошедшего дня и без даты — ближайший день с парами
      в следующие три недели; если таких нет — завтра.
    """
    today = ctx.today
    if asked and today < asked <= today + timedelta(days=WIDGET_DAYS_AHEAD):
        return asked
    gid = ctx.user.get("group_id")
    sub = ctx.user.get("subgroup")
    await _ensure_group_schedule(ctx, gid)
    now_min = ctx.now.hour * 60 + ctx.now.minute
    for lesson in await ctx.repo.lessons_day(gid, tu.iso(today), sub):
        end = tu.hhmm_to_min(lesson.get("end_t") or "")
        if not lesson.get("cancelled") and end is not None and end > now_min:
            return today
    for lesson in await ctx.repo.next_lessons(gid, tu.iso(today + timedelta(days=1)), 21, sub):
        if not lesson.get("cancelled"):
            return date.fromisoformat(lesson["day"])
    return today + timedelta(days=1)


async def day_screen(ctx: Ctx, token: str = "today", other: int | None = None) -> Screen:
    gid = other or ctx.user.get("group_id")
    if not gid:
        return Screen("Сначала выберите группу: нажмите /start.", [[home_btn()]])
    group = await ctx.repo.get_group(gid)
    if group is None:
        return Screen("Группа не найдена.", [[home_btn()]])
    d = _resolve_day(token, ctx.today)
    own = not other
    sub = ctx.user.get("subgroup") if own else None
    await _ensure_group_schedule(ctx, gid)
    lessons = await ctx.repo.lessons_day(gid, tu.iso(d), sub)
    hw = await ctx.repo.hw_counts_for_day(gid, tu.iso(d)) if own else {}
    text = fm.day_text(d, lessons, ctx.parity(d), hw, group["name"] if not own else None, _freshness(ctx))
    if d == ctx.today:
        status = _schedule_status_line(lessons, ctx.now)
        if status:
            lines = text.splitlines()
            lines.insert(2 if not own else 1, status)
            text = "\n".join(lines)
    sfx = _sfx(other)
    prev_day, next_day = d - timedelta(days=1), d + timedelta(days=1)
    prev_d, next_d = tu.iso(prev_day), tu.iso(next_day)
    if fm.NEW_LOOK:
        kb: Kb = [
            [Btn(f"‹ {day_label(prev_day)}", f"s:d:{prev_d}{sfx}"), Btn("📆", f"s:c:{d.year}-{d.month:02d}{sfx}"),
             Btn(f"{day_label(next_day)} ›", f"s:d:{next_d}{sfx}")],
            [_mark(d == ctx.today, "Сегодня", f"s:d:today{sfx}"),
             _mark(d == ctx.today + timedelta(days=1), "Завтра", f"s:d:tom{sfx}"),
             Btn("Неделя", f"s:w:{tu.iso(tu.monday_of(d))}{sfx}")],
        ]
    else:
        kb = [
            [Btn("◀", f"s:d:{prev_d}{sfx}"), Btn("📆 Дата", f"s:c:{d.year}-{d.month:02d}{sfx}"),
             Btn("▶", f"s:d:{next_d}{sfx}")],
            [Btn("Сегодня", f"s:d:today{sfx}"), Btn("Завтра", f"s:d:tom{sfx}"), Btn("Неделя", f"s:w:{tu.iso(tu.monday_of(d))}{sfx}")],
        ]
    if own:
        row: list[Btn] = [Btn("⏭ Следующая", "s:n")]
        # Задание к дню без пар добавлять некуда — кнопку в такие дни не показываем.
        if ctx.verified and fm.NEW_LOOK and lessons:
            row.append(Btn("➕ Задание", f"h:add:{tu.iso(d)}"))
        elif ctx.verified and not fm.NEW_LOOK:
            row.append(Btn("📝 Добавить задание", f"h:add:{tu.iso(d)}"))
        kb.append(row)
        if hw:
            kb.append([Btn(f"📎 Задания дня ({sum(hw.values())})", f"h:d:{tu.iso(d)}")])
        kb.append([home_btn()])
    else:
        kb.append([Btn("↩ Моё расписание", "s:d:today"), home_btn()])
    return Screen(text, kb, rich=True)


def share_link(ctx: Ctx, gid: int) -> str:
    # В параметре /start Telegram пропускает только латиницу, цифры, «_» и «-»,
    # поэтому вместо «ИС-11» — номер группы в базе: g42.
    return f"https://t.me/{ctx.bot_username}?start=g{gid}"


async def share_screen(ctx: Ctx, gid: int | None, back: str = "s:w:cur") -> Screen:
    group = await ctx.repo.get_group(gid) if gid else None
    if group is None:
        return Screen("Группа не найдена.", [[home_btn()]])
    link = share_link(ctx, int(group["id"]))
    name = fm.esc(group["name"])
    text = (f"<b>📤 Расписание {name}</b>\n"
            "Отправьте ссылку одногруппникам: бот сразу откроет расписание этой группы, "
            "искать и выбирать ничего не придётся.\n\n"
            f"{link}")
    to_chat = "https://t.me/share/url?" + urlencode({"url": link, "text": f"Расписание {group['name']} в Telegram"})
    return Screen(text, [
        [Btn("📤 Отправить в чат", url=to_chat)],
        [Btn("📋 Скопировать ссылку", copy=link)],
        nav(back),
    ])


async def week_screen(ctx: Ctx, token: str = "cur", other: int | None = None) -> Screen:
    gid = other or ctx.user.get("group_id")
    if not gid:
        return Screen("Сначала выберите группу: нажмите /start.", [[home_btn()]])
    group = await ctx.repo.get_group(gid)
    if group is None:
        return Screen("Группа не найдена.", [[home_btn()]])
    if token == "cur":
        monday = tu.monday_of(ctx.today)
    elif token == "next":
        monday = tu.monday_of(ctx.today) + timedelta(days=7)
    else:
        try:
            monday = tu.monday_of(date.fromisoformat(token))
        except ValueError:
            monday = tu.monday_of(ctx.today)
    own = not other
    sub = ctx.user.get("subgroup") if own else None
    await _ensure_group_schedule(ctx, gid)
    lessons = await ctx.repo.lessons_range(gid, tu.iso(monday), tu.iso(monday + timedelta(days=6)), sub)
    text = fm.week_text(monday, lessons, ctx.parity(monday), group["name"] if not own else None, ctx.today)
    if monday <= ctx.today <= monday + timedelta(days=6):
        today_lessons = [lesson for lesson in lessons if lesson["day"] == tu.iso(ctx.today)]
        status = _schedule_status_line(today_lessons, ctx.now)
        if status:
            lines = text.splitlines()
            lines.insert(2 if not own else 1, status)
            text = "\n".join(lines)
    fresh = _freshness(ctx)
    if fresh:
        text += f"\n\n<i>{fm.esc(fresh)}</i>"
    sfx = _sfx(other)
    days_row = [Btn(tu.DAYS_SHORT[i], f"s:d:{tu.iso(monday + timedelta(days=i))}{sfx}") for i in range(6)]
    if fm.NEW_LOOK:
        prev_w, next_w = monday - timedelta(days=7), monday + timedelta(days=7)
        kb: Kb = [
            [Btn(f"‹ {tu.fmt_dm(prev_w)}", f"s:w:{tu.iso(prev_w)}{sfx}"),
             Btn(f"{tu.fmt_dm(next_w)} ›", f"s:w:{tu.iso(next_w)}{sfx}")],
            days_row,
            [Btn("Сегодня", f"s:d:today{sfx}"), home_btn()],
        ]
        if ctx.repo.flag("ui_share"):
            kb.insert(2, [Btn("📤 Поделиться расписанием", f"s:share:{gid}")])
    else:
        kb = [
            [Btn("◀ Неделя", f"s:w:{tu.iso(monday - timedelta(days=7))}{sfx}"),
             Btn("Неделя ▶", f"s:w:{tu.iso(monday + timedelta(days=7))}{sfx}")],
            days_row,
            [Btn("Сегодня", f"s:d:today{sfx}"), home_btn()],
        ]
    return Screen(text, kb, rich=True)


async def calendar_screen(ctx: Ctx, ym: str, other: int | None = None) -> Screen:
    gid = other or ctx.user.get("group_id")
    if not gid:
        return Screen("Сначала выберите группу: нажмите /start.", [[home_btn()]])
    try:
        y, m = (int(x) for x in ym.split("-"))
        first = date(y, m, 1)
        if not 2000 <= first.year <= 2100:  # подделанная кнопка «0001-01» / «9999-12»
            raise ValueError(ym)
    except (ValueError, TypeError):
        first = ctx.today.replace(day=1)
    last_day = calendar.monthrange(first.year, first.month)[1]
    have = await ctx.repo.days_with_lessons(gid, tu.iso(first), tu.iso(first.replace(day=last_day)))
    sfx = _sfx(other)
    prev_m = (first - timedelta(days=1)).replace(day=1)
    next_m = (first + timedelta(days=last_day)).replace(day=1)
    kb: Kb = [month_row(first, prev_m, next_m, f"s:c:{prev_m.year}-{prev_m.month:02d}{sfx}",
                        f"s:c:{next_m.year}-{next_m.month:02d}{sfx}"),
              [label_btn(x) for x in tu.DAYS_SHORT]]
    row: list[Btn] = [label_btn(" ")] * first.weekday()
    for dnum in range(1, last_day + 1):
        d = first.replace(day=dnum)
        iso_d = tu.iso(d)
        label = f"{dnum}•" if iso_d in have else str(dnum)
        if d == ctx.today:
            label = f"[{label}]"
        row.append(Btn(label, f"s:d:{iso_d}{sfx}"))
        if len(row) == 7:
            kb.append(row)
            row = []
    if row:
        row += [label_btn(" ")] * (7 - len(row))
        kb.append(row)
    kb.append([Btn("Сегодня", f"s:d:today{sfx}"), home_btn()])
    return Screen("<b>Выберите дату</b>\n• — в этот день есть занятия", kb)


async def next_lesson_screen(ctx: Ctx) -> Screen:
    gid = ctx.user.get("group_id")
    if not gid:
        return Screen("Сначала выберите группу: нажмите /start.", [[home_btn()]])
    text = await next_lesson_text(ctx, gid, ctx.user.get("subgroup"))
    return Screen(text, [[Btn("📅 Сегодня", "s:d:today"), home_btn()]], rich=True)


async def next_lesson_text(ctx: Ctx, gid: int, subgroup: int | None, ensure: bool = True) -> str:
    if ensure:
        await _ensure_group_schedule(ctx, gid)
    today_lessons = await ctx.repo.lessons_day(gid, tu.iso(ctx.today), subgroup)
    cur, nxt = fm.now_status(today_lessons, ctx.now)
    lines: list[str] = []
    if cur:
        e = tu.hhmm_to_min(cur["end_t"]) or 0
        left = e - (ctx.now.hour * 60 + ctx.now.minute)
        lines.append(f"▶️ <b>Сейчас идёт</b> (ещё {tu.fmt_duration(max(left, 1))})\n" + "\n".join(fm._lesson_compact_lines(cur)))
    if nxt:
        s = tu.hhmm_to_min(nxt["start_t"]) or 0
        left = s - (ctx.now.hour * 60 + ctx.now.minute)
        lines.append(f"⏭ <b>Дальше</b> (через {tu.fmt_duration(max(left, 1))})\n" + "\n".join(fm._lesson_compact_lines(nxt)))
    if not nxt:
        future = await ctx.repo.next_lessons(gid, tu.iso(ctx.today + timedelta(days=1)), 21, subgroup)
        future = [l for l in future if not l.get("cancelled")]
        if future:
            l = future[0]
            d = tu.parse_iso(l["day"])
            lines.append(f"⏭ <b>Следующая пара — {fm.when_word(d, ctx.today)}</b> ({tu.fmt_date(d)})\n" + "\n".join(fm._lesson_compact_lines(l)))
    if not lines:
        return "Ближайших занятий в расписании не нашёл."
    return "\n\n".join(lines)


# ---------------- ответы на вопросы обычным текстом ----------------
HELP_TEXT = (
    "<b>❓ Помощь — как пользоваться ботом</b>\n\n"
    "<b>1. Главное меню</b>\n"
    "«Расписание» — пары на сегодня, переключение на другие дни и неделю. «Задания» — задания вашей группы. "
    "«Уведомления» — личные напоминания. «Другая группа» — посмотреть расписание другой группы. "
    "«Найти преподавателя» — введите фамилию или фамилию с инициалами. "
    "«Настройки» — профиль, уведомления, календарь, помощь и поддержка.\n\n"
    "<b>2. Уведомления</b>\n"
    "В «Настройки → Уведомления» можно включить или выключить все уведомления, вечернюю сводку на завтра, "
    "напоминание перед парой и сообщения об изменениях расписания. Выберите время сводки; "
    "интервал напоминания можно выбрать кнопкой или ввести числом от 1 до 180 минут. "
    "Личные настройки не меняют настройки группового чата. В разделе «Профиль → Моя сессия» можно выбрать напоминание в день события или за 1, 3 либо 7 дней.\n\n"
    "<b>3. Групповой чат</b>\n"
    "Добавьте бота в чат через кнопку «Добавить в группу» в главном меню. В настройках чата можно привязать "
    "учебную группу, включить вечернюю сводку, уведомления об изменениях и умные ответы. "
    "Команда /settings открывает настройки чата. Для закрепления сводки выдайте боту право закреплять сообщения; "
    "для автоматического удаления сообщений — право удалять сообщения.\n\n"
    "<b>4. Inline-режим — отправить расписание в любой чат</b>\n"
    "В любом чате введите @имя_бота ИС-11. "
    "Можно дописать «сегодня», «завтра», «неделя» или дату (например, «ИС-11 25.11»). "
    "Для поиска преподавателя введите «@имя_бота Иванов» или «@имя_бота преподаватель Иванов». "
    "Выберите карточку — расписание отправится в чат. Добавлять бота в этот чат не требуется.\n\n"
    "<b>5. Команды</b>\n"
    "/menu — главное меню; /today — расписание на сегодня; /tomorrow — на завтра; /week — на неделю; "
    "/next — следующая пара; /hw — задания; /help — эта инструкция. В групповом чате также доступны "
    "/schedule и /homework. Команда /group показывает привязанную группу, а /settings открывает настройки чата.\n\n"
    "<b>6. Профиль и календарь</b>\n"
    "В «Настройки → Профиль» можно изменить ФИО, сменить группу и выбрать подгруппу (все, 1 или 2). "
    "Кнопка «В календарь» отправляет файл .ics с расписанием на ближайшие 60 дней — откройте его приложением календаря.\n\n"
    "<b>7. Вопросы об изменениях и задания</b>\n"
    "Спросите «что изменилось в расписании?» или «что перенесли?» — бот покажет подтверждённые изменения. "
    "В привязанном групповом чате бот также может автоматически записать явно обозначенное домашнее задание, "
    "если распознал предмет из расписания группы. Например: «Задали по математике: решить №15–20 к пятнице».\n\n"
    "<i>Если группа или преподаватель не находятся, проверьте написание. Если расписание пустое или устарело, "
    "данные могли ещё не обновиться на сайте вуза. Бот показывает только сведения, полученные из доступных источников.</i>"
)


# Короче и по-человечески: самое нужное сверху, без нумерованных разделов.
HELP_TEXT_SHORT = (
    "<b>Как пользоваться ботом</b>\n\n"
    "📅 Просто спросите словами: «какие пары завтра?», «где первая пара?», «когда физика?», "
    "«во сколько заканчиваю в пятницу?» — бот поймёт и в личке, и в чате группы.\n\n"
    "🔔 Напоминания настраиваются в «Уведомлениях»: сводка на завтра вечером, "
    "напоминание перед парой и сообщения об изменениях.\n\n"
    "👥 Чужую группу или преподавателя ищите кнопками «Другая группа» и «Найти преподавателя». "
    "Фамилию можно писать с инициалами.\n\n"
    "💬 В любом чате наберите <code>@{bot} ИС-11 завтра</code> — и отправьте расписание, не добавляя бота.\n\n"
    "➕ В чат группы бот добавляется кнопкой «Добавить в группу». Настройки чата — командой /settings.\n\n"
    "⌨️ Команды: /today, /tomorrow, /week, /next, /hw, /menu.\n\n"
    "<i>Расписание берётся с сайта вуза. Если что-то не сходится — напишите в «Поддержку» в настройках.</i>"
)


def help_text(ctx: Ctx) -> str:
    if ctx.repo.flag("ui_new_menu"):
        return HELP_TEXT_SHORT.replace("{bot}", fm.esc(ctx.bot_username or "бот"))
    return HELP_TEXT


async def _pick_day(ctx: Ctx, gid: int, intent: Intent, subgroup: int | None) -> tuple[date, list[dict], str]:
    """Если день не назван: сегодня, а когда занятия на сегодня закончились, то завтра."""
    if intent.day is not None:
        return intent.day, await ctx.repo.lessons_day(gid, tu.iso(intent.day), subgroup), ""
    today_lessons = await ctx.repo.lessons_day(gid, tu.iso(ctx.today), subgroup)
    m = ctx.now.hour * 60 + ctx.now.minute
    remaining = [l for l in today_lessons if not l.get("cancelled") and (tu.hhmm_to_min(l["end_t"]) or 0) > m]
    if remaining:
        return ctx.today, today_lessons, ""
    tomorrow = ctx.today + timedelta(days=1)
    tl = await ctx.repo.lessons_day(gid, tu.iso(tomorrow), subgroup)
    prefix = "Сегодня занятий уже нет. " if today_lessons else "Сегодня занятий нет. "
    return tomorrow, tl, prefix


def _lesson_kb(d: date) -> Kb:
    return [[Btn("📅 Открыть день", f"s:d:{tu.iso(d)}")]]


async def answer_intent(ctx: Ctx, intent: Intent, gid: int, subgroup: int | None = None,
                        allow_kb: bool = True) -> Screen | None:
    """Ответ на распознанный вопрос. gid - группа, для которой отвечаем."""
    repo = ctx.repo
    if intent.name not in {"help", "thanks", "greet", "parity", "find_teacher"}:
        await _ensure_group_schedule(ctx, gid)
    name = intent.name
    if name == "help":
        return Screen(help_text(ctx), [[home_btn()]] if allow_kb else None)
    if name == "thanks":
        return Screen("Пожалуйста! 😊")
    if name == "greet":
        return Screen("Привет! Спросите, например: «какие завтра пары?»")
    if name == "parity":
        p = ctx.parity(ctx.today)
        return Screen(f"Сейчас {p} неделя." if p else "Чётность недель пока не настроена администратором.")
    if name == "find_teacher" and intent.teacher:
        return await logic_find.teacher_answer(ctx, intent.teacher, intent.day if intent.explicit_day else None)
    group = await repo.get_group(gid)
    if group is None:
        return None
    kb_for = (lambda d: _lesson_kb(d)) if allow_kb else (lambda d: None)

    if name == "week":
        base = intent.day or ctx.today
        monday = tu.monday_of(base) + timedelta(days=7 if (intent.week_shift == 1 and intent.day is None) else 0)
        lessons = await repo.lessons_range(gid, tu.iso(monday), tu.iso(monday + timedelta(days=6)), subgroup)
        kb = [[Btn("📅 Открыть неделю", f"s:w:{tu.iso(monday)}")]] if allow_kb else None
        return Screen(fm.week_text(monday, lessons, ctx.parity(monday)), kb, rich=True)

    if name == "changes":
        if intent.day is not None:
            d1 = d2 = tu.iso(intent.day)
            title = f"Изменения расписания · {tu.fmt_date(intent.day)}"
        else:
            d1, d2 = tu.iso(ctx.today - timedelta(days=14)), tu.iso(ctx.today + timedelta(days=30))
            title = "Изменения расписания · последние 2 недели и ближайший месяц"

        lines = [f"<b>{title}</b>"]
        # История принятых изменений, предложенных в групповом чате.
        proposals = await repo.db.fetchall(
            "SELECT day, lesson_num, action, subject, start_t, end_t, author_label "
            "FROM group_schedule_changes WHERE group_id = ? AND status = 'applied' "
            "AND day >= ? AND day <= ? ORDER BY day, created_at DESC LIMIT 15",
            gid, d1, d2)
        for change in proposals:
            day_label = tu.fmt_date(tu.parse_iso(change["day"]))
            action = {"cancel": "отменена", "add": "добавлена", "move": "перенесена"}.get(change["action"], "изменена")
            slot = f" · пара №{change['lesson_num']}"
            if change.get("start_t") and change.get("end_t"):
                slot += f" ({change['start_t']}–{change['end_t']})"
            author = f" · сообщил(а) {fm.esc(change['author_label'])}" if change.get("author_label") else ""
            lines.append(f"• <b>{day_label}</b>: «{fm.esc(change['subject'])}» {action}{slot}{author}")

        # Сравниваем два последних снимка сайта, чтобы видеть изменения обычной синхронизации тоже.
        snapshots = [s for s in await repo.list_snapshots() if s.get("source") == "site"]
        if len(snapshots) >= 2:
            latest = await repo.load_snapshot(snapshots[0]["id"])
            previous = await repo.load_snapshot(snapshots[1]["id"])
            group_key = str(group["name"]).casefold()
            def by_slot(records):
                return {(item.day, int(item.num), item.subgroup): item for item in (records or [])
                        if item.group.casefold() == group_key and d1 <= item.day <= d2}
            old_slots, new_slots = by_slot(previous), by_slot(latest)
            snapshot_changes = []
            for slot in sorted(set(old_slots) | set(new_slots)):
                old_item, new_item = old_slots.get(slot), new_slots.get(slot)
                day_value, number, subgroup_value = slot
                day_label = tu.fmt_date(tu.parse_iso(day_value))
                if old_item is None and new_item is not None:
                    snapshot_changes.append(
                        f"• <b>{day_label}</b>: добавлена пара №{number} «{fm.esc(new_item.subject)}» "
                        f"({new_item.start}–{new_item.end})")
                elif new_item is None and old_item is not None:
                    snapshot_changes.append(
                        f"• <b>{day_label}</b>: пара №{number} «{fm.esc(old_item.subject)}» исчезла из расписания сайта")
                elif old_item is not None and new_item is not None:
                    old_values = (old_item.start, old_item.end, old_item.subject, old_item.teacher, old_item.room, old_item.kind)
                    new_values = (new_item.start, new_item.end, new_item.subject, new_item.teacher, new_item.room, new_item.kind)
                    if old_values != new_values:
                        snapshot_changes.append(
                            f"• <b>{day_label}</b>: пара №{number} изменена — "
                            f"«{fm.esc(old_item.subject)}» {old_item.start}–{old_item.end} → "
                            f"«{fm.esc(new_item.subject)}» {new_item.start}–{new_item.end}")
            if snapshot_changes:
                lines.append("\n<b>Изменения при последней синхронизации с сайтом</b>")
                lines.extend(snapshot_changes[:10])

        if len(lines) == 1:
            return Screen("Подтверждённых изменений за этот период не нашёл.")
        return Screen("\n".join(lines))

    if name == "hw":
        return await _answer_hw(ctx, intent, gid)

    if name == "subject_day":
        return await _answer_subject_day(ctx, intent, gid, subgroup, kb_for)

    if name == "exam":
        rows = await repo.upcoming_kind(gid, tu.iso(ctx.today), ("экзамен", "зачет", "консультац"), 8)
        if not rows:
            return Screen("Экзаменов и зачётов в расписании пока не вижу.")
        lines = ["<b>Ближайшие экзамены и зачёты</b>"]
        for l in rows:
            d = tu.parse_iso(l["day"])
            lines.append(f"📅 <b>{tu.DAYS_FULL[d.weekday()]}, {tu.fmt_date(d)}</b>")
            lines.extend(fm._lesson_compact_lines(l))
        return Screen("\n".join(lines), rich=True)

    if name == "next":
        return Screen(await next_lesson_text(ctx, gid, subgroup),
                      [[Btn("📅 Сегодня", "s:d:today")]] if allow_kb else None, rich=True)

    if name == "last_subject":
        session_start = await repo.session_start_day(gid, tu.iso(ctx.today), subgroup)
        if session_start is None:
            return Screen("Даты ближайших зачётов и экзаменов ещё не опубликованы. Не буду угадывать последнюю пару.")
        session_day = tu.parse_iso(session_start)
        start_day = ctx.today - timedelta(days=365)
        end_day = session_day - timedelta(days=1)
        if end_day < start_day:
            return Screen("Перед ближайшим зачётом или экзаменом в доступном расписании занятий нет.")
        rows = await repo.lessons_range(gid, tu.iso(start_day), tu.iso(end_day), subgroup)
        matches = [lesson for lesson in rows if not lesson.get("cancelled")
                   and (not intent.subject or lesson["subject"].casefold() == intent.subject.casefold())]
        if intent.lesson_kind in (None, "пара"):
            assessment_tokens = ("экзамен", "зачет", "дифференц", "аттестация", "консультац")
            matches = [
                lesson for lesson in matches
                if not any(token in (lesson.get("kind") or "").casefold().replace("ё", "е")
                           for token in assessment_tokens)
            ]
        if intent.lesson_kind and intent.lesson_kind != "пара":
            stems = {
                "лекция": ("лекц",), "практика": ("практ",), "семинар": ("семинар",),
                "лабораторная": ("лаборатор", "лаб"), "контрольная": ("контрольн",),
                "коллоквиум": ("коллоквиум",), "консультация": ("консультац",),
            }.get(intent.lesson_kind, ())
            matches = [lesson for lesson in matches
                       if any(stem in (lesson.get("kind") or "").casefold().replace("ё", "е") for stem in stems)]
        if not matches:
            subject_note = f" по предмету «{fm.esc(intent.subject)}»" if intent.subject else ""
            return Screen(f"До ближайшего зачёта или экзамена ({tu.fmt_date(session_day)}) последняя пара{subject_note} не найдена.")
        lesson = max(matches, key=lambda item: (item["day"], item.get("start_t") or "", item.get("num") or 0))
        day = tu.parse_iso(lesson["day"])
        title_by_kind = {
            "пара": "Последняя пара", "лекция": "Последняя лекция",
            "практика": "Последняя практика", "семинар": "Последний семинар",
            "лабораторная": "Последняя лабораторная", "контрольная": "Последняя контрольная",
            "коллоквиум": "Последний коллоквиум", "консультация": "Последняя консультация",
        }
        title = title_by_kind.get(intent.lesson_kind, "Последнее занятие")
        if intent.subject:
            title += f" по предмету «{fm.esc(intent.subject)}»"
        title += " перед ближайшим зачётом/экзаменом"
        return Screen(
            f"<b>{title}</b>\n"
            f"🎓 <i>Ближайший зачёт/экзамен · {tu.fmt_date(session_day)}</i>\n"
            f"📅 <b>{tu.DAYS_FULL[day.weekday()]}, {tu.fmt_date(day)}</b>\n"
            + "\n".join(fm._lesson_compact_lines(lesson)),
            _lesson_kb(day) if allow_kb else None, rich=True)

    if name == "when_subject":
        subj = intent.subject
        rows = await repo.next_lessons(gid, tu.iso(ctx.today), 60, subgroup)
        rows = [l for l in rows if l["subject"] == subj and not l.get("cancelled") and (l["day"] > tu.iso(ctx.today) or
                (tu.hhmm_to_min(l["end_t"]) or 0) > ctx.now.hour * 60 + ctx.now.minute)]
        if not rows:
            return Screen(f"«{fm.esc(subj)}» в ближайшие 2 месяца в расписании не нашёл.")
        l = rows[0]
        d = tu.parse_iso(l["day"])
        return Screen(f"<b>{fm.esc(subj)}</b> · ближайшая пара\n"
                      f"📅 <b>{tu.DAYS_FULL[d.weekday()]}, {tu.fmt_date(d)}</b>\n"
                      + "\n".join(fm._lesson_compact_lines(l)), kb_for(d), rich=True)

    # остальные интенты работают с конкретным днём
    d, lessons, prefix = await _pick_day(ctx, gid, intent, subgroup)
    when = fm.when_word(d, ctx.today)
    if name == "day":
        if intent.num:
            hit = [l for l in lessons if l["num"] == intent.num and not l.get("cancelled")]
            if not hit:
                return Screen(f"{prefix}{when.capitalize()}: пары №{intent.num} нет.", kb_for(d))
            return Screen(f"{prefix}{when.capitalize()}:\n{fm.lesson_block(hit[0])}", kb_for(d), rich=True)
        hw = await repo.hw_counts_for_day(gid, tu.iso(d))
        return Screen((prefix + "\n\n" if prefix else "") + fm.day_text(d, lessons, ctx.parity(d), hw), kb_for(d), rich=True)
    if not lessons:
        return Screen(f"{prefix}{when.capitalize()} занятий нет 🎉", kb_for(d))
    if name == "count":
        active_lessons = [l for l in lessons if not l.get("cancelled")]
        if not active_lessons:
            return Screen(f"{prefix}{when.capitalize()} занятий нет: все пары отменены.", kb_for(d))
        first, last = active_lessons[0], active_lessons[-1]
        return Screen(f"{prefix}{when.capitalize()} пар: <b>{len(active_lessons)}</b>, с {first['start_t']} до {last['end_t']}.",
                      kb_for(d))
    if name in ("first", "last"):
        active_lessons = [l for l in lessons if not l.get("cancelled")]
        if not active_lessons:
            return Screen(f"{prefix}{when.capitalize()}: занятий нет, все пары отменены.", kb_for(d))
        l = active_lessons[0] if name == "first" else active_lessons[-1]
        if name == "first":
            return Screen(f"{prefix}Первая пара {when}:\n{fm.lesson_block(l)}", kb_for(d), rich=True)
        return Screen(f"{prefix}Последняя пара {when} заканчивается в <b>{l['end_t']}</b>:\n{fm.lesson_block(l)}",
                      kb_for(d), rich=True)
    if name in ("room", "teacher"):
        hit: list[dict]
        if intent.num:
            hit = [l for l in lessons if l["num"] == intent.num and not l.get("cancelled")]
        elif intent.subject:
            hit = [l for l in lessons if l["subject"] == intent.subject and not l.get("cancelled")]
            if not hit:
                rows = await repo.next_lessons(gid, tu.iso(ctx.today), 60, subgroup)
                hit = [l for l in rows if l["subject"] == intent.subject and not l.get("cancelled")][:1]
                if hit:
                    d = tu.parse_iso(hit[0]["day"])
                    when = fm.when_word(d, ctx.today)
        else:
            hit = [l for l in lessons if not l.get("cancelled")][:1]
        if not hit:
            return Screen(f"{prefix}Не нашёл такой пары {when}.", kb_for(d))
        l = hit[0]
        if name == "room":
            answer = f"📍 Аудитория: <b>{fm.esc(l['room'])}</b>" if l["room"] else "📍 Аудитория в расписании не указана"
            return Screen(f"{prefix}{when.capitalize()}\n{fm.lesson_block(l)}\n{answer}", kb_for(d), rich=True)
        answer = f"👨‍🏫 Преподаватель: <b>{fm.esc(l['teacher'])}</b>" if l["teacher"] else "👨‍🏫 Преподаватель в расписании не указан"
        return Screen(f"{prefix}{when.capitalize()}\n{fm.lesson_block(l)}\n{answer}", kb_for(d), rich=True)
    return None


async def _answer_hw(ctx: Ctx, intent: Intent, gid: int) -> Screen:
    repo = ctx.repo
    today_iso = tu.iso(ctx.today)
    if intent.subject:
        rows = await repo.hw_for_subject(gid, intent.subject, today_iso, 5)
        title = f"Задания · {fm.esc(intent.subject)}"
    elif intent.day is not None:
        rows = await repo.hw_for_day(gid, tu.iso(intent.day))
        title = f"Задания на пары {fm.when_word(intent.day, ctx.today)}"
    else:
        rows, _ = await repo.list_hw(gid, today_iso, 0, 6)
        title = "Актуальные задания"
    if not rows:
        return Screen("Подтверждённых заданий не нашёл. Добавить: «дз математика №15 к пятнице».")
    lines = [f"<b>{title}</b>"]
    for h in rows[:6]:
        due = f" (до {tu.fmt_dm(date.fromisoformat(h['due_day']))})" if h["due_day"] else ""
        txt = h["text"] if len(h["text"]) <= 160 else h["text"][:157] + "…"
        lines.append(f"• <b>{fm.esc(h['subject'])}</b>{due}: {fm.esc(txt)}")
    return Screen("\n".join(lines), [[Btn("📝 Все задания", "h:l:0")]])


async def _answer_subject_day(ctx: Ctx, intent: Intent, gid: int, subgroup: int | None, kb_for) -> Screen:
    """«Завтра будет МГП?»: есть ли пара по предмету в этот день, когда, где и с кем."""
    repo = ctx.repo
    subj = intent.subject or ""
    d = intent.day or ctx.today
    lessons = [l for l in await repo.lessons_day(gid, tu.iso(d), subgroup) if l["subject"] == subj]
    cancelled = [l for l in lessons if l.get("cancelled")]
    lessons = [l for l in lessons if not l.get("cancelled")]
    if intent.day is None:
        m = ctx.now.hour * 60 + ctx.now.minute
        lessons = [l for l in lessons if (tu.hhmm_to_min(l["end_t"]) or 0) > m]
    when = fm.when_word(d, ctx.today)
    if not lessons and cancelled:
        author = fm.esc(cancelled[-1].get("change_author") or "студента")
        return Screen(f"«{fm.esc(subj)}» {when} отменена. По информации от {author}.", kb_for(d))
    if lessons:
        out = [f"<b>{fm.esc(subj)} · {when}</b>"]
        out.append(f"📅 <b>{tu.DAYS_FULL[d.weekday()]}, {tu.fmt_date(d)}</b>")
        for lesson in lessons:
            out.extend(fm._lesson_compact_lines(lesson))
        return Screen("\n".join(out), kb_for(d), rich=True)
    rows = await repo.next_lessons(gid, tu.iso(d + timedelta(days=1)), 60, subgroup)
    nxt = [l for l in rows if l["subject"] == subj and not l.get("cancelled")][:1]
    text = f"{when.capitalize()} пары «{fm.esc(subj)}» в расписании нет."
    if nxt:
        nd = tu.parse_iso(nxt[0]["day"])
        text += (f"\n📅 <b>{tu.DAYS_FULL[nd.weekday()]}, {tu.fmt_date(nd)}</b>"
                 f"\n" + "\n".join(fm._lesson_compact_lines(nxt[0])))
    return Screen(text, kb_for(nxt and tu.parse_iso(nxt[0]["day"]) or d), rich=bool(nxt))
