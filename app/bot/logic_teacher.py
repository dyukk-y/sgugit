"""Личный режим преподавателя: расписание, свободные аудитории и поиск коллег."""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from app import timeutil as tu
from app.bot.core import Btn, Ctx, Kb, Out, Screen, home_btn, label_btn, month_row, nav
from app.bot import logic_find
from app.db.repo import name_parts
from app.services import format as fm


def _teacher_name(account: dict) -> tuple[str, str]:
    return name_parts(account["name"])


def _bounded_text(lines: list[str], limit: int = 3800) -> str:
    result: list[str] = []
    used = 0
    for line in lines:
        extra = len(line) + (1 if result else 0)
        if used + extra > limit:
            result.append("… расписание сокращено, выберите конкретный день.")
            break
        result.append(line)
        used += extra
    return "\n".join(result)


def _where(lesson: dict) -> str:
    """«ИС-11 · ауд. 215» — что важно преподавателю, кроме названия предмета."""
    bits = []
    if lesson.get("gname"):
        bits.append(fm.esc(lesson["gname"]))
    if lesson.get("room"):
        bits.append(f"ауд. <b>{fm.esc(lesson['room'])}</b>")
    return " · ".join(bits)


def _status_line(active: list[dict], now) -> str | None:
    current, upcoming = fm.now_status(active, now)
    minute = now.hour * 60 + now.minute
    if current:
        left = (tu.hhmm_to_min(current["end_t"]) or minute) - minute
        where = _where(current)
        return (f"▶️ идёт сейчас: <b>{fm.esc(current['subject'])}</b>" + (f" · {where}" if where else "")
                + f" · {fm.left_word(left)}")
    if upcoming:
        wait = (tu.hhmm_to_min(upcoming["start_t"]) or minute) - minute
        where = _where(upcoming)
        return (f"⏭ дальше в {fm.esc(upcoming['start_t'])}: <b>{fm.esc(upcoming['subject'])}</b>"
                + (f" · {where}" if where else "") + f" · через {tu.fmt_duration(max(1, wait))}")
    return None


async def menu(ctx: Ctx) -> Screen:
    account = await ctx.repo.teacher_account(ctx.uid)
    if not account:
        return Screen("Профиль преподавателя не найден. Пройдите регистрацию по фамилии.",
                      [[Btn("👨‍🏫 Найти себя в справочнике", "p:register")], [Btn("🔄 Сменить режим", "p:student_help")]])
    today = await ctx.repo.teacher_lessons(*_teacher_name(account), tu.iso(ctx.today), tu.iso(ctx.today))
    active = [l for l in today if not l.get("cancelled")]
    if ctx.repo.flag("ui_new_teacher"):
        return await _menu_new(ctx, account, active)
    current, upcoming = fm.now_status(active, ctx.now)
    if current:
        status = (f"▶️ Сейчас идёт: <b>{fm.esc(current['subject'])}</b> "
                  f"· до {fm.esc(current['end_t'])}")
    elif upcoming:
        status = (f"⏭ Следующая пара: <b>{fm.esc(upcoming['subject'])}</b> "
                  f"· {fm.esc(upcoming['start_t'])}–{fm.esc(upcoming['end_t'])}")
    elif active:
        status = "На сегодня занятия закончились."
    else:
        status = "Сегодня занятий нет. Можно посмотреть расписание на завтра или неделю."
    rows: Kb = [
        [Btn("📅 Расписание на сегодня", "p:day:today")],
        [Btn("🌅 Расписание на завтра", "p:day:tom"), Btn("📆 На неделю", "p:week:cur")],
        [Btn("⏭ Ближайшая пара", "p:next"), Btn("🗓 Календарь", f"p:cal:{ctx.today.year}-{ctx.today.month:02d}")],
        [Btn("🔔 Уведомления", "p:notify"), Btn("📥 В календарь телефона", "p:ics")],
        [Btn("🏫 Свободные аудитории", "p:rooms")],
        [Btn("🔎 Найти коллегу", "p:find")],
        [Btn("💬 Поддержка", "me:fb"), Btn("❓ Помощь", "p:help")],
        [Btn("🔄 Сменить преподавателя", "p:change")],
    ]
    count = len(active)
    intro = (f"🧑‍🏫 <b>Кабинет преподавателя</b>\n{fm.esc(account['name'])}\n\n"
             f"{status}\n\nСегодня занятий: <b>{count}</b>. "
             "Все разделы открываются кнопками ниже.")
    return Screen(intro, rows)


async def _menu_new(ctx: Ctx, account: dict, active: list[dict]) -> Screen:
    lines = ["🧑‍🏫 <b>Кабинет преподавателя</b>", fm.esc(account["name"]), ""]
    status = _status_line(active, ctx.now)
    if status:
        lines.append(status)
    elif active:
        lines.append("На сегодня пары закончились. Хорошего вечера!")
    else:
        lines.append("Сегодня пар нет.")
    if active:
        left = [l for l in active if (tu.hhmm_to_min(l["end_t"]) or 0) > ctx.now.hour * 60 + ctx.now.minute]
        n = len(active)
        lines.append(f"Сегодня {fm.plural(n, 'пара', 'пары', 'пар')}" + (f", осталось {len(left)}" if 0 < len(left) < n else ""))
    if ctx.now.hour >= 17:
        # Вечером чаще всего нужен завтрашний день — показываем его прямо в меню.
        surname, initials = _teacher_name(account)
        tom = ctx.today + timedelta(days=1)
        nxt = [l for l in await ctx.repo.teacher_lessons(surname, initials, tu.iso(tom), tu.iso(tom)) if not l.get("cancelled")]
        if nxt:
            first = nxt[0]
            lines.append(f"🌙 Завтра первая в {fm.esc(first['start_t'])} · {_where(first)}")
        else:
            lines.append("🌙 Завтра пар нет.")
    # Подписи короткие намеренно: тройка — до 8 символов, пара — до 13 (см. tg._mobile_rows).
    rows: Kb = [
        [Btn("Сегодня", "p:day:today", style="primary"), Btn("Завтра", "p:day:tom"), Btn("Неделя", "p:week:cur")],
        [Btn("⏭ Ближайшая", "p:next"), Btn("👥 Мои группы", "p:groups")],
        [Btn("🏫 Аудитории", "p:rooms"), Btn("🔄 Изменения", "p:chg")],
        [Btn("🔎 Коллега", "p:find"), Btn("🔔 Уведомления", "p:notify")],
        [Btn("📥 В календарь телефона", "p:ics")],
        [Btn("❓ Помощь", "p:help"), Btn("💬 Поддержка", "me:fb")],
    ]
    return Screen("\n".join(lines) + "\n\n<i>Можно спросить словами: «пары завтра», «где следующая», «свободные аудитории».</i>",
                  rows, rich=True)


def _day_token(token: str, today: date) -> date:
    if token == "today":
        return today
    if token == "tom":
        return today + timedelta(days=1)
    try:
        return date.fromisoformat(token)
    except ValueError:
        return today


async def day_screen(ctx: Ctx, token: str = "today") -> Screen:
    account = await ctx.repo.teacher_account(ctx.uid)
    if not account:
        return await menu(ctx)
    day = _day_token(token, ctx.today)
    surname, initials = _teacher_name(account)
    lessons = await ctx.repo.teacher_lessons(surname, initials, tu.iso(day), tu.iso(day))
    lessons.sort(key=lambda l: (l["start_t"], l["num"], l["group_id"]))
    active = [l for l in lessons if not l.get("cancelled")]
    title = f"<b>{tu.DAYS_FULL[day.weekday()]}, {tu.fmt_date(day)}</b>"
    lines = [title, f"🧑‍🏫 {fm.esc(account['name'])}", ""]
    new_look = ctx.repo.flag("ui_new_teacher")
    if day == ctx.today and new_look:
        status = _status_line(active, ctx.now)
        if status:
            lines.append(status)
    elif day == ctx.today:
        current, upcoming = fm.now_status(active, ctx.now)
        if current:
            lines.append(f"▶️ Сейчас идёт: <b>{fm.esc(current['subject'])}</b> · до {fm.esc(current['end_t'])}")
        elif upcoming:
            lines.append(f"⏭ Следующая: <b>{fm.esc(upcoming['subject'])}</b> · {fm.esc(upcoming['start_t'])}–{fm.esc(upcoming['end_t'])}")
    if not lessons:
        lines.append("Сегодня пар нет 🎉" if day == ctx.today else "На эту дату пар нет 🎉")
        if new_look:
            later = [l for l in await ctx.repo.teacher_lessons(surname, initials, tu.iso(day + timedelta(days=1)),
                                                                tu.iso(day + timedelta(days=21)))
                     if not l.get("cancelled")]
            if later:
                nd = tu.parse_iso(later[0]["day"])
                lines.append(f"⏭ Ближайшая — <b>{tu.fmt_date(nd)}</b>, {fm.esc(later[0]['start_t'])} · {_where(later[0])}")
    else:
        for lesson in lessons:
            lines.extend(fm._lesson_compact_lines(lesson))
            if lesson.get("gname"):
                lines.append(f"👥 Группа: {fm.esc(lesson['gname'])}")
            lines.append("")
        if not active:
            lines.append("Все найденные занятия на эту дату отмечены как отменённые.")
    prev_day, next_day = tu.iso(day - timedelta(days=1)), tu.iso(day + timedelta(days=1))
    if new_look:
        from app.bot.logic_schedule import day_label
        tom = ctx.today + timedelta(days=1)
        kb: Kb = [
            [Btn(f"‹ {day_label(day - timedelta(days=1))}", f"p:day:{prev_day}"),
             Btn("📆", f"p:cal:{day.year}-{day.month:02d}"),
             Btn(f"{day_label(day + timedelta(days=1))} ›", f"p:day:{next_day}")],
            [Btn("Сегодня", "p:day:today", style="primary" if day == ctx.today else None),
             Btn("Завтра", "p:day:tom", style="primary" if day == tom else None),
             Btn("Неделя", f"p:week:{tu.iso(tu.monday_of(day))}")],
            nav("p:menu"),
        ]
        return Screen(_bounded_text(lines), kb, rich=True)
    kb = [
        [Btn("◀", f"p:day:{prev_day}"), Btn("📆 Дата", f"p:cal:{day.year}-{day.month:02d}"),
         Btn("▶", f"p:day:{next_day}")],
        [Btn("Сегодня", "p:day:today"), Btn("Завтра", "p:day:tom"),
         Btn("Неделя", f"p:week:{tu.iso(tu.monday_of(day))}")],
        nav("p:menu"),
    ]
    return Screen(_bounded_text(lines), kb, rich=True)


async def week_screen(ctx: Ctx, token: str = "cur") -> Screen:
    account = await ctx.repo.teacher_account(ctx.uid)
    if not account:
        return await menu(ctx)
    if token == "cur":
        monday = tu.monday_of(ctx.today)
    elif token == "next":
        monday = tu.monday_of(ctx.today) + timedelta(days=7)
    else:
        try:
            monday = tu.monday_of(date.fromisoformat(token))
        except ValueError:
            monday = tu.monday_of(ctx.today)
    surname, initials = _teacher_name(account)
    sunday = monday + timedelta(days=6)
    lessons = await ctx.repo.teacher_lessons(surname, initials, tu.iso(monday), tu.iso(sunday))
    by_day: dict[str, list[dict]] = {}
    for lesson in lessons:
        by_day.setdefault(lesson["day"], []).append(lesson)
    lines = [f"<b>Расписание преподавателя · {tu.fmt_dm(monday)}–{tu.fmt_dm(sunday)}</b>",
             fm.esc(account["name"])]
    if monday <= ctx.today <= sunday:
        today_items = [lesson for lesson in by_day.get(tu.iso(ctx.today), []) if not lesson.get("cancelled")]
        current, upcoming = fm.now_status(today_items, ctx.now)
        if current:
            lines.append(f"▶️ Сейчас идёт: <b>{fm.esc(current['subject'])}</b> · до {fm.esc(current['end_t'])}")
        elif upcoming:
            lines.append(f"⏭ Следующая: <b>{fm.esc(upcoming['subject'])}</b> · {fm.esc(upcoming['start_t'])}–{fm.esc(upcoming['end_t'])}")
    any_lessons = False
    for offset in range(7):
        day = monday + timedelta(days=offset)
        items = by_day.get(tu.iso(day), [])
        if not items and offset >= 5:
            continue
        if ctx.repo.flag("ui_new_teacher") and fm.NEW_LOOK:
            mark = "☑️" if day < ctx.today else "📅"
            tail = " · сегодня" if day == ctx.today else ""
            lines.extend(["", f"{mark} <b>{tu.DAYS_FULL[offset]}, {tu.fmt_dm(day)}</b>{tail}" + ("" if items else " — пар нет")])
            if not items:
                continue
        else:
            lines.extend(["", f"📅 <b>{tu.DAYS_FULL[offset]}, {tu.fmt_dm(day)}</b>"])
            if not items:
                lines.append("Пар нет")
                continue
        for lesson in items:
            any_lessons = True
            lines.extend(fm._lesson_compact_lines(lesson))
            if lesson.get("gname"):
                lines.append(f"👥 Группа: {fm.esc(lesson['gname'])}")
    if not any_lessons:
        lines.append("\nНа этой неделе пар нет.")
    prev_week = tu.iso(monday - timedelta(days=7))
    next_week = tu.iso(monday + timedelta(days=7))
    kb: Kb = [
        [Btn("◀ Неделя", f"p:week:{prev_week}"), Btn("Неделя ▶", f"p:week:{next_week}")],
        [Btn("Пн", f"p:day:{tu.iso(monday)}"), Btn("Вт", f"p:day:{tu.iso(monday+timedelta(days=1))}"),
         Btn("Ср", f"p:day:{tu.iso(monday+timedelta(days=2))}"), Btn("Чт", f"p:day:{tu.iso(monday+timedelta(days=3))}"),
         Btn("Пт", f"p:day:{tu.iso(monday+timedelta(days=4))}")],
        [Btn("Сегодня", "p:day:today"), Btn("Дата", f"p:cal:{monday.year}-{monday.month:02d}")],
        nav("p:menu"),
    ]
    return Screen(_bounded_text(lines), kb, rich=True)


async def calendar_screen(ctx: Ctx, ym: str) -> Screen:
    try:
        year, month = (int(x) for x in ym.split("-"))
        first = date(year, month, 1)
        if not 2000 <= first.year <= 2100:  # подделанная кнопка «0001-01» / «9999-12»
            raise ValueError(ym)
    except (ValueError, TypeError):
        first = ctx.today.replace(day=1)
    last_day = calendar.monthrange(first.year, first.month)[1]
    account = await ctx.repo.teacher_account(ctx.uid)
    have: set[str] = set()
    if account:
        surname, initials = _teacher_name(account)
        rows = await ctx.repo.teacher_lessons(surname, initials, tu.iso(first), tu.iso(first.replace(day=last_day)))
        have = {l["day"] for l in rows if not l.get("cancelled")}
    prev_m = (first - timedelta(days=1)).replace(day=1)
    next_m = (first + timedelta(days=last_day)).replace(day=1)
    kb: Kb = [month_row(first, prev_m, next_m, f"p:cal:{prev_m.year}-{prev_m.month:02d}",
                        f"p:cal:{next_m.year}-{next_m.month:02d}"),
              [label_btn(x) for x in tu.DAYS_SHORT]]
    row: list[Btn] = [label_btn(" ")] * first.weekday()
    for n in range(1, last_day + 1):
        day = first.replace(day=n)
        label = f"{n}•" if tu.iso(day) in have else str(n)
        if day == ctx.today:
            label = f"[{label}]"
        row.append(Btn(label, f"p:day:{tu.iso(day)}"))
        if len(row) == 7:
            kb.append(row)
            row = []
    if row:
        row += [label_btn(" ")] * (7 - len(row))
        kb.append(row)
    kb.append([Btn("Сегодня", "p:day:today"), home_btn()])
    return Screen("<b>Календарь преподавателя</b>\n• — в этот день есть пары", kb)


def _room_identity(room: str) -> tuple[str, str]:
    low = room.lower().replace("ё", "е")
    corpus = re.search(r"корп(?:ус)?\.?\s*([0-9а-яa-z]+)", low)
    numbers = re.findall(r"(?<!\d)(\d{2,4}[а-яa-z]?)(?!\d)", low)
    return (corpus.group(1) if corpus else "", numbers[-1] if numbers else re.sub(r"[^а-яa-z0-9]", "", low))


def _same_room(left: str, right: str) -> bool:
    lc, ln = _room_identity(left)
    rc, rn = _room_identity(right)
    return bool(ln and ln == rn and (not lc or not rc or lc == rc))


def _room_floor(room: str) -> str:
    # Для типичных трёхзначных аудиторий первая цифра обозначает этаж.
    numbers = re.findall(r"(?<!\d)(\d{3})(?!\d)", room)
    if not numbers:
        return "этаж не указан"
    return f"{int(numbers[-1][0])} этаж (по номеру аудитории)"


async def _pair_slots(ctx: Ctx, day: date) -> list[tuple[int, str, str]]:
    """Звонки берём из самого расписания: номер пары → самое частое начало и конец."""
    rows = await ctx.repo.db.fetchall(
        "SELECT num, start_t, end_t, COUNT(*) AS c FROM lessons WHERE day = ? AND num > 0 "
        "GROUP BY num, start_t, end_t ORDER BY num, c DESC", tu.iso(day))
    slots: dict[int, tuple[str, str]] = {}
    for r in rows:
        slots.setdefault(int(r["num"]), (r["start_t"], r["end_t"]))
    return [(n, a, b) for n, (a, b) in sorted(slots.items())]


async def free_rooms_screen(ctx: Ctx, pair: int | None = None) -> Screen:
    if ctx.repo.flag("ui_new_teacher"):
        return await _free_rooms_new(ctx, pair)
    rooms, occupied = await ctx.repo.teacher_free_room_data(tu.iso(ctx.today), ctx.now.hour * 60 + ctx.now.minute)
    ordered = sorted(rooms, key=lambda r: (int(re.search(r"\d+", r).group()) if re.search(r"\d+", r) else 10**9, r.casefold()))
    unique: list[str] = []
    for room in ordered:
        if not any(_same_room(room, seen) for seen in unique):
            unique.append(room)
    free = [room for room in unique if not any(_same_room(room, busy) for busy in occupied)]
    if not rooms:
        body = "В расписании пока нет списка аудиторий, поэтому определить свободные кабинеты не удалось."
    elif not free:
        body = "Сейчас все известные аудитории заняты по расписанию."
    else:
        body = "<b>Свободные аудитории сейчас</b>\n" + "\n".join(
            f"• <b>{fm.esc(room)}</b> — {_room_floor(room)}" for room in free[:70])
        if len(free) > 70:
            body += f"\n…и ещё {len(free)-70}."
    body += "\n\n<i>Расчёт по загруженному расписанию. Если занятие перенесли или аудиторию используют вне расписания, данные могут отличаться.</i>"
    return Screen(body, [[Btn("🔄 Обновить", "p:rooms")], nav("p:menu")])


async def _free_rooms_new(ctx: Ctx, pair: int | None) -> Screen:
    slots = await _pair_slots(ctx, ctx.today)
    now_min = ctx.now.hour * 60 + ctx.now.minute
    if pair is None:
        minute, title = now_min, "сейчас"
    else:
        slot = next((sl for sl in slots if sl[0] == pair), None)
        if slot is None:
            return Screen("Такой пары сегодня в расписании нет.", [[Btn("Сейчас", "p:rooms")], nav("p:menu")])
        minute, title = (tu.hhmm_to_min(slot[1]) or 0) + 1, f"на {pair} пару · {slot[1]}–{slot[2]}"
    rooms, occupied = await ctx.repo.teacher_free_room_data(tu.iso(ctx.today), minute)
    unique: list[str] = []
    for room in sorted(rooms, key=lambda r: (_room_identity(r), r.casefold())):
        if not any(_same_room(room, seen) for seen in unique):
            unique.append(room)
    free = [room for room in unique if not any(_same_room(room, busy) for busy in occupied)]
    lines = [f"🏫 <b>Свободные аудитории {title}</b>"]
    if not rooms:
        lines.append("В расписании пока нет списка аудиторий.")
    elif not free:
        lines.append("Все известные аудитории заняты по расписанию.")
    else:
        # По корпусам: так быстрее найти кабинет рядом, а не листать сплошной список.
        by_corpus: dict[str, list[str]] = {}
        for room in free:
            corpus = _room_identity(room)[0]
            by_corpus.setdefault(f"корпус {corpus}" if corpus else "главный корпус", []).append(room)
        shown = 0
        for corpus, items in sorted(by_corpus.items()):
            chunk = items[:40]
            shown += len(chunk)
            lines.extend(["", f"<b>{fm.esc(corpus.capitalize())}</b> · {len(items)}",
                          ", ".join(fm.esc(r) for r in chunk) + (" …" if len(items) > len(chunk) else "")])
    lines.append("\n<i>По расписанию: внеплановые занятия бот не видит.</i>")
    upcoming = [sl for sl in slots if (tu.hhmm_to_min(sl[2]) or 0) > now_min][:6]
    picks = [Btn(f"{sl[0]} пара", f"p:rooms:{sl[0]}", style="primary" if sl[0] == pair else None) for sl in upcoming]
    picks.insert(0, Btn("Сейчас", "p:rooms", style="primary" if pair is None else None))
    kb: Kb = [picks[i:i + 3] for i in range(0, len(picks), 3)]
    kb.append(nav("p:menu"))
    return Screen("\n".join(lines), kb, rich=True)


async def groups_screen(ctx: Ctx) -> Screen:
    """Группы, у которых преподаватель ведёт в ближайшие две недели."""
    account = await ctx.repo.teacher_account(ctx.uid)
    if not account:
        return await menu(ctx)
    surname, initials = _teacher_name(account)
    rows = [l for l in await ctx.repo.teacher_lessons(surname, initials, tu.iso(ctx.today), tu.iso(ctx.today + timedelta(days=14)))
            if not l.get("cancelled")]
    if not rows:
        return Screen("В ближайшие две недели пар в расписании нет.", [nav("p:menu")])
    now_iso, now_min = tu.iso(ctx.today), ctx.now.hour * 60 + ctx.now.minute
    groups: dict[int, dict] = {}
    for l in rows:
        g = groups.setdefault(int(l["group_id"]), {"name": l["gname"], "count": 0, "next": None, "subjects": set()})
        g["count"] += 1
        g["subjects"].add(l["subject"])
        ahead = l["day"] > now_iso or (l["day"] == now_iso and (tu.hhmm_to_min(l["start_t"]) or 0) > now_min)
        if ahead and g["next"] is None:
            g["next"] = l
    lines = ["👥 <b>Мои группы</b> · ближайшие 2 недели", ""]
    kb: Kb = []
    for gid, g in sorted(groups.items(), key=lambda x: x[1]["name"]):
        nxt = g["next"]
        when = f"{fm.when_word(tu.parse_iso(nxt['day']), ctx.today)} в {nxt['start_t']}" if nxt else "—"
        lines.append(f"<b>{fm.esc(g['name'])}</b> · {fm.plural(g['count'], 'пара', 'пары', 'пар')} · дальше {when}")
        kb.append([Btn(g["name"], f"p:grp:{gid}")])
    kb = [sum(kb[i:i + 3], []) for i in range(0, len(kb), 3)]
    kb.append(nav("p:menu"))
    return Screen("\n".join(lines), kb, rich=True)


async def group_lessons_screen(ctx: Ctx, gid: int) -> Screen:
    account = await ctx.repo.teacher_account(ctx.uid)
    if not account:
        return await menu(ctx)
    surname, initials = _teacher_name(account)
    rows = [l for l in await ctx.repo.teacher_lessons(surname, initials, tu.iso(ctx.today), tu.iso(ctx.today + timedelta(days=14)))
            if int(l["group_id"]) == gid]
    if not rows:
        return Screen("С этой группой в ближайшие две недели пар нет.", [nav("p:groups")])
    lines = [f"👥 <b>{fm.esc(rows[0]['gname'])}</b> · ваши пары на 2 недели"]
    current_day = ""
    for l in rows:
        if l["day"] != current_day:
            current_day = l["day"]
            lines.extend(["", f"📅 <b>{tu.fmt_date(tu.parse_iso(l['day']))}</b>"])
        lines.extend(fm._lesson_compact_lines(l))
    return Screen(_bounded_text(lines), [nav("p:groups")], rich=True)


async def changes_screen(ctx: Ctx) -> Screen:
    """Отмены и добавления в ближайшие две недели — то, что легко пропустить."""
    account = await ctx.repo.teacher_account(ctx.uid)
    if not account:
        return await menu(ctx)
    surname, initials = _teacher_name(account)
    rows = await ctx.repo.teacher_lessons(surname, initials, tu.iso(ctx.today), tu.iso(ctx.today + timedelta(days=14)))
    marked = [l for l in rows if l.get("cancelled") or l.get("student_added") or l.get("manual")]
    if not marked:
        return Screen("🔄 Изменений на ближайшие две недели нет — всё по расписанию вуза.",
                      [[Btn("📅 Неделя", "p:week:cur")], nav("p:menu")])
    lines = ["🔄 <b>Изменения</b> · ближайшие 2 недели"]
    for l in marked:
        lines.extend(["", f"📅 <b>{tu.fmt_date(tu.parse_iso(l['day']))}</b>", *fm._lesson_compact_lines(l)])
        if l.get("gname"):
            lines.append(f"👥 Группа: {fm.esc(l['gname'])}")
    lines.append("\n<i>Отмены отмечают студенты в чатах групп; официальное расписание — на сайте вуза.</i>")
    return Screen(_bounded_text(lines), [[Btn("📅 Неделя", "p:week:cur")], nav("p:menu")], rich=True)


async def answer_text(ctx: Ctx, text: str) -> Out | None:
    """Вопросы словами в кабинете преподавателя. None — вопрос не про расписание."""
    from app.services.nlu import detect_intent, norm

    low = norm(text)
    if "аудитор" in low and ("свобод" in low or "пуст" in low):
        return Out(screen=await free_rooms_screen(ctx), clear_state=True)
    if "групп" in low and ("мои" in low or "какие" in low or "у кого" in low):
        return Out(screen=await groups_screen(ctx), clear_state=True)
    intent = detect_intent(text, ctx.today, None, await ctx.repo.known_surnames())
    if intent is None:
        return None
    if intent.name in ("next", "room") and intent.day is None:
        return Out(screen=await next_screen(ctx), clear_state=True)
    if intent.name == "week":
        token = "next" if intent.week_shift == 1 else "cur"
        return Out(screen=await week_screen(ctx, token), clear_state=True)
    if intent.name in ("day", "count", "first", "last", "room", "next"):
        return Out(screen=await day_screen(ctx, tu.iso(intent.day or ctx.today)), clear_state=True)
    if intent.name == "changes":
        return Out(screen=await changes_screen(ctx), clear_state=True)
    if intent.name == "find_teacher" and intent.teacher:
        scr = await logic_find.teacher_answer(ctx, intent.teacher)
        scr.kb = [[Btn("🔎 Найти другого", "p:find")], nav("p:menu")]
        return Out(screen=scr, clear_state=True)
    if intent.name == "help":
        return await on_cb(ctx, ["help"])
    return None


async def next_screen(ctx: Ctx) -> Screen:
    account = await ctx.repo.teacher_account(ctx.uid)
    if not account:
        return await menu(ctx)
    surname, initials = _teacher_name(account)
    rows = await ctx.repo.teacher_lessons(surname, initials, tu.iso(ctx.today), tu.iso(ctx.today + timedelta(days=30)))
    rows = [l for l in rows if not l.get("cancelled")]
    now_min = ctx.now.hour * 60 + ctx.now.minute
    current = [l for l in rows if l["day"] == tu.iso(ctx.today)
               and (tu.hhmm_to_min(l["start_t"]) or 0) <= now_min < (tu.hhmm_to_min(l["end_t"]) or 0)]
    if current:
        lesson = current[0]
        title = f"▶️ <b>Сейчас идёт пара до {fm.esc(lesson['end_t'])}</b>"
    else:
        upcoming = [l for l in rows if l["day"] > tu.iso(ctx.today)
                    or (l["day"] == tu.iso(ctx.today) and (tu.hhmm_to_min(l["start_t"]) or 0) > now_min)]
        if not upcoming:
            return Screen("Сегодня пар нет, и ближайших занятий в следующие 30 дней не найдено.",
                          [[Btn("📅 Расписание", "p:day:today")], nav("p:menu")])
        lesson = upcoming[0]
        title = f"⏭ <b>Ближайшая пара · {fm.when_word(tu.parse_iso(lesson['day']), ctx.today)}</b>"
    lines = [title, f"📅 {tu.fmt_date(tu.parse_iso(lesson['day']))}", *fm._lesson_compact_lines(lesson)]
    if lesson.get("gname"):
        lines.append(f"👥 Группа: {fm.esc(lesson['gname'])}")
    return Screen("\n".join(lines), [[Btn("📅 Расписание", f"p:day:{lesson['day']}")], nav("p:menu")], rich=True)


async def on_cb(ctx: Ctx, parts: list[str]) -> Out:
    act = parts[0] if parts else "menu"
    if act == "register":
        if ctx.is_admin:
            return Out(toast="Режим преподавателя пока доступен для обычных аккаунтов", alert=True)
        linked = await ctx.repo.teacher_account(ctx.uid)
        if linked:
            await ctx.repo.update_user(ctx.uid, role="teacher")
            ctx.user["role"] = "teacher"
            return Out(screen=await menu(ctx), clear_state=True)
        return Out(screen=Screen("Напишите фамилию преподавателя так, как она указана в расписании вуза.",
                                 [nav("m:home")]), state="p:surname", state_data={})
    if act == "change":
        if ctx.role != "teacher":
            return Out(toast="Сначала войдите в режим преподавателя", alert=True)
        return Out(screen=Screen("Напишите фамилию преподавателя, на которого хотите сменить профиль.",
                                 [nav("p:menu")]), state="p:surname", state_data={})
    if act == "choose" and len(parts) > 1 and parts[1].isdigit():
        state, data = await ctx.repo.get_state(ctx.uid)
        teacher_id = int(parts[1])
        allowed = state == "p:confirm" and (
            data.get("teacher_id") == teacher_id or teacher_id in data.get("candidate_ids", [])
        )
        if not allowed:
            return Out(toast="Этот вариант устарел. Начните поиск заново.", alert=True)
        teacher = await ctx.repo.get_teacher(teacher_id)
        if not teacher or teacher["hidden"]:
            return Out(toast="Преподаватель не найден в справочнике расписания", alert=True)
        if not await ctx.repo.set_teacher_account(ctx.uid, teacher["id"]):
            return Out(toast="Не удалось сохранить профиль. Попробуйте позже.", alert=True)
        await ctx.repo.audit(ctx.uid, "teacher_mode_register", f"{teacher['id']}:{teacher['name']}")
        ctx.user["role"] = "teacher"
        return Out(screen=await menu(ctx), clear_state=True, toast="Профиль преподавателя подключён")
    if act == "student_help":
        return Out(screen=Screen(
            "<b>Неправильно выбран профиль?</b>\n\n"
            "Если вы студент и случайно подключили кабинет преподавателя, "
            "можно перейти в студенческий кабинет. Ваша учебная группа и данные профиля сохранятся.\n\n"
            "Если вы преподаватель и открыли этот пункт случайно, просто оставьте всё как есть — "
            "ваш кабинет и профиль не изменятся.",
            [[Btn("👨‍🎓 Перейти в кабинет студента", "p:student")],
             [Btn("👨‍🏫 Остаться в кабинете преподавателя", "p:menu")],
             nav("p:menu")],
        ))
    if act == "student":
        await ctx.repo.switch_teacher_to_student(ctx.uid)
        ctx.user["role"] = "student"
        if ctx.user.get("group_id"):
            from app.bot import logic_user
            return Out(screen=await logic_user.main_menu(ctx), clear_state=True)
        from app.bot import logic_user
        return await logic_user.start(ctx)
    if act == "menu":
        return Out(screen=await menu(ctx), clear_state=True)
    if act == "day":
        return Out(screen=await day_screen(ctx, parts[1] if len(parts) > 1 else "today"), clear_state=True)
    if act == "week":
        return Out(screen=await week_screen(ctx, parts[1] if len(parts) > 1 else "cur"), clear_state=True)
    if act == "cal":
        return Out(screen=await calendar_screen(ctx, parts[1] if len(parts) > 1 else ""), clear_state=True)
    if act == "next":
        return Out(screen=await next_screen(ctx), clear_state=True)
    if act == "rooms":
        pair = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
        return Out(screen=await free_rooms_screen(ctx, pair), clear_state=True)
    if act == "groups":
        return Out(screen=await groups_screen(ctx), clear_state=True)
    if act == "grp" and len(parts) > 1 and parts[1].isdigit():
        return Out(screen=await group_lessons_screen(ctx, int(parts[1])), clear_state=True)
    if act == "chg":
        return Out(screen=await changes_screen(ctx), clear_state=True)
    if act == "notify":
        from app.bot import logic_user
        return Out(screen=await logic_user.notif_screen(ctx), clear_state=True)
    if act == "ics":
        account = await ctx.repo.teacher_account(ctx.uid)
        if not account:
            return Out(screen=await menu(ctx))
        surname, initials = _teacher_name(account)
        until = ctx.today + timedelta(days=60)
        rows = await ctx.repo.teacher_lessons(surname, initials, tu.iso(ctx.today), tu.iso(until))
        rows = [lesson for lesson in rows if not lesson.get("cancelled")]
        if not rows:
            return Out(toast="В ближайшие 60 дней занятий нет", alert=True)
        return Out(file=("teacher_schedule.ics", fm.make_ics(rows, account["name"]),
                         "Расписание преподавателя на 60 дней. Откройте файл, чтобы добавить занятия в календарь телефона."),
                   toast="Файл календаря отправлен")
    if act == "find":
        return Out(screen=Screen("Напишите фамилию преподавателя (можно с инициалами). Покажу, какая пара идёт сейчас или когда будет ближайшая.",
                                 [nav("p:menu")]), state="p:find", state_data={})
    if act == "help" and ctx.repo.flag("ui_new_teacher"):
        return Out(screen=Screen(TEACHER_HELP, [
            [Btn("🌐 Сайт СГУГиТ", url="https://sgugit.ru/")],
            [Btn("🔄 Сменить преподавателя", "p:change"), Btn("🔀 Я студент", "p:student_help")],
            nav("p:menu"),
        ]), clear_state=True)
    if act == "help":
        help_text = ("<b>Как пользоваться кабинетом преподавателя</b>\n\n"
                     "📅 <b>Расписание на сегодня</b> — все ваши занятия на текущий день. Нажмите «Завтра» или «На неделю», чтобы перейти к другому периоду. Стрелки листают дни, кнопка «Дата» открывает календарь.\n\n"
                     "⏭ <b>Ближайшая пара</b> — показывает занятие, которое идёт сейчас, или следующее занятие.\n\n"
                     "🔔 <b>Уведомления</b> — можно включить сводку накануне, напоминания перед занятиями и сообщения об изменениях расписания. Время и интервал настраиваются отдельно.\n\n"
                     "📥 <b>В календарь телефона</b> — отправляет файл расписания на ближайшие 60 дней. Откройте его на телефоне и добавьте события в календарь.\n\n"
                     "🏫 <b>Свободные аудитории</b> — показывает аудитории, которые по загруженному расписанию сейчас свободны.\n"
                     "🔎 <b>Найти коллегу</b> — найдёт текущую или ближайшую пару другого преподавателя.\n"
                     "💬 <b>Поддержка</b> — личное обращение к администрации бота.\n\n"
                     "Если вы случайно открыли режим преподавателя, нажмите «Сменить режим» ниже и перейдите в кабинет студента. "
                     "Если вы преподаватель, просто оставайтесь в этом кабинете.\n\n"
                     "Если потерялись, нажмите «Кабинет преподавателя» или «Меню» — вы всегда вернётесь на главный экран.\n\n"
                     "<i>Информация строится по расписанию, загруженному ботом. Внеплановые изменения могут появиться не сразу.</i>")
        return Out(screen=Screen(help_text, [
            [Btn("🌐 Сайт СГУГиТ", url="https://sgugit.ru/")],
            [Btn("🔀 Сменить режим", "p:student_help")],
            nav("p:menu"),
        ]), clear_state=True)
    return Out(toast="Неизвестное действие")


TEACHER_HELP = (
    "<b>Кабинет преподавателя</b>\n\n"
    "📅 «Сегодня», «Завтра», «Неделя» — ваши пары со всеми группами. Дни листаются стрелками, "
    "📆 открывает календарь.\n\n"
    "👥 «Мои группы» — с кем занятия в ближайшие две недели и когда следующая встреча.\n\n"
    "🏫 «Свободные аудитории» — сейчас или на любую пару сегодня, по корпусам.\n\n"
    "🔄 «Изменения» — отмены и добавления, которые студенты отметили в чатах групп.\n\n"
    "💬 Можно писать словами: «пары завтра», «где следующая пара», «свободные аудитории», «где Иванов».\n\n"
    "🔔 Вечерняя сводка и напоминания перед парой — в «Уведомлениях». "
    "«.ics» — файл для календаря телефона на 60 дней.\n\n"
    "<i>Данные — из расписания на сайте вуза. Если что-то не так, напишите в «Поддержку».</i>"
)


async def on_text(ctx: Ctx, state: str, data: dict, text: str) -> Out:
    if state == "p:surname":
        query = " ".join(text.strip().lower().replace("ё", "е").split())
        if len(query) < 2 or not re.fullmatch(r"[а-яa-z-]+(?:\s+[а-яa-z.]+)*", query):
            return Out(screen=Screen("Введите фамилию русскими или латинскими буквами, без должности и кафедры.",
                                     [nav("m:home")]), state=state, state_data=data)
        found = await ctx.repo.search_teachers(query, limit=30)
        first = query.split()[0].rstrip(".")
        exact = [t for t in found if t["norm"].split()[0] == first]
        candidates = exact or found
        if not candidates:
            return Out(screen=Screen(f"В расписании не нашёл преподавателя с фамилией «{fm.esc(text.strip())}». Проверьте написание или попробуйте полное ФИО.",
                                     [nav("m:home")]), state=state, state_data=data)
        candidates = candidates[:8]
        if len(candidates) == 1:
            t = candidates[0]
            return Out(screen=Screen(f"Нашёл преподавателя: <b>{fm.esc(t['name'])}</b>\nЭто вы?\n\n<i>Это саморегистрация по справочнику, не официальная проверка личности.</i>",
                                     [[Btn("✅ Да, это я", f"p:choose:{t['id']}")], [Btn("↩ Ввести другую фамилию", "p:register")]]),
                       state="p:confirm", state_data={"teacher_id": t["id"]})
        kb: Kb = [[Btn(t["name"][:40], f"p:choose:{t['id']}")] for t in candidates]
        kb.append([Btn("↩ Ввести другую фамилию", "p:register")])
        return Out(screen=Screen("Нашёл несколько преподавателей. Выберите своё полное имя:", kb),
                   state="p:confirm", state_data={"candidate_ids": [t["id"] for t in candidates]})
    if state == "p:find":
        from app.services.nlu import extract_teacher
        known = await ctx.repo.known_surnames()
        query = extract_teacher(text, known) or text.strip()
        scr = await logic_find.teacher_answer(ctx, query)
        scr.kb = [[Btn("🔎 Найти другого преподавателя", "p:find")], nav("p:menu")]
        return Out(screen=scr, clear_state=True)
    return Out(screen=await menu(ctx), clear_state=True)
