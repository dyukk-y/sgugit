"""Поиск преподавателей по предмету и их статуса по расписанию на сегодня."""
from __future__ import annotations

import re

from app import timeutil as tu
from app.bot.core import Btn, Ctx, Screen, home_btn
from app.services import format as fm
from app.services.nlu import find_subject


def is_query(text: str) -> bool:
    value = " ".join((text or "").casefold().replace("ё", "е").split())
    if not value:
        return False
    asks_people = any(word in value for word in ("кто", "преподавател", "учител", "кафедр"))
    # Это отдельный запрос именно о присутствии в университете.
    # Обычные вопросы «кто ведёт физику» и «кто сегодня проводит пары»
    # должны оставаться в стандартном поиске преподавателей/расписания.
    asks_location = any(phrase in value for phrase in (
        "в вузе", "в университете", "находится", "находятся", "находишься в вузе",
    ))
    asks_current = any(word in value for word in ("сейчас", "щас"))
    return asks_people and (asks_location or (asks_current and "где" in value))


def _lesson_key(lesson: dict) -> tuple:
    subject = " ".join((lesson.get("subject") or "").casefold().replace("ё", "е").split())
    return (lesson.get("num"), lesson.get("start_t"), lesson.get("end_t"), subject)


def _unique_values(values: list[str]) -> list[str]:
    result = []
    seen = set()
    for value in values:
        value = " ".join((value or "").split())
        key = value.casefold().replace("ё", "е")
        if value and key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _dedupe_lessons(lessons: list[dict]) -> list[dict]:
    """Схлопывает строки подгрупп в одну пару, сохраняя все группы и аудитории."""
    merged: dict[tuple, dict] = {}
    groups: dict[tuple, list[str]] = {}
    rooms: dict[tuple, list[str]] = {}
    for source in lessons:
        lesson = dict(source)
        key = _lesson_key(lesson)
        if key not in merged:
            merged[key] = lesson
            groups[key] = []
            rooms[key] = []
        groups[key].append(lesson.get("gname") or "")
        rooms[key].append(lesson.get("room") or "")
    result = []
    for key, lesson in merged.items():
        group_names = _unique_values(groups[key])
        room_names = _unique_values(rooms[key])
        if group_names:
            lesson["gname"] = ", ".join(group_names)
        if room_names:
            lesson["room"] = ", ".join(room_names)
        result.append(lesson)
    return sorted(result, key=lambda item: (
        tu.hhmm_to_min(item.get("start_t", "")) if tu.hhmm_to_min(item.get("start_t", "")) is not None else 9999,
        int(item.get("num") or 0),
        (item.get("subject") or "").casefold(),
    ))


def _today_status(lessons: list[dict], now) -> tuple[str, dict | None, dict | None]:
    minute = now.hour * 60 + now.minute
    valid = []
    for lesson in _dedupe_lessons(lessons):
        if lesson.get("cancelled"):
            continue
        start = tu.hhmm_to_min(lesson.get("start_t", ""))
        end = tu.hhmm_to_min(lesson.get("end_t", ""))
        if start is None or end is None:
            continue
        valid.append((start, end, lesson))
    current = next((lesson for start, end, lesson in valid if start <= minute < end), None)
    upcoming = next((lesson for start, _, lesson in valid if start > minute), None)
    if current:
        return "сейчас идёт пара", current, upcoming
    if upcoming:
        return f"следующая пара сегодня в {upcoming['start_t']}", None, upcoming
    if valid:
        return "сегодня пары уже закончились", None, None
    return "сегодня в вузе по расписанию пар нет", None, None


async def _staff_rows(ctx: Ctx) -> list[dict]:
    return await ctx.repo.db.fetchall("SELECT * FROM staff ORDER BY name")


async def _teacher_data(ctx: Ctx, row: dict) -> tuple[str, dict | None, dict | None, list[dict]]:
    day = tu.iso(ctx.today)
    lessons = await ctx.repo.teacher_lessons(row["surname"], row.get("initials") or "", day, day)
    lessons = _dedupe_lessons(lessons)
    status, current, upcoming = _today_status(lessons, ctx.now)
    return status, current, upcoming, lessons


def _lesson_summary(lesson: dict) -> str:
    room = f" · ауд. {fm.esc(lesson.get('room') or '')}" if lesson.get("room") else ""
    group = f" · гр. {fm.esc(lesson.get('gname') or '')}" if lesson.get("gname") else ""
    return (f"пара №{lesson.get('num', '—')} · {fm.esc(lesson.get('start_t') or '')}–"
            f"{fm.esc(lesson.get('end_t') or '')} · {fm.esc(lesson.get('subject') or 'предмет не указан')}"
            f"{group}{room}")


async def list_screen(ctx: Ctx, query_text: str = "") -> Screen:
    catalog = await ctx.repo.subject_catalog()
    subject = find_subject(query_text, catalog) if query_text else None
    staff = await _staff_rows(ctx)
    matches = []
    for row in staff:
        status, current, upcoming, lessons = await _teacher_data(ctx, row)
        active = [lesson for lesson in lessons if not lesson.get("cancelled")]
        if subject:
            subject_key = " ".join(subject.casefold().replace("ё", "е").split())
            relevant = [lesson for lesson in active if " ".join(
                (lesson.get("subject") or "").casefold().replace("ё", "е").split()) == subject_key]
            if not relevant:
                continue
        else:
            relevant = active
            if not relevant:
                continue
        matches.append((row, status, current, upcoming, relevant))
    if not matches:
        suffix = f" по предмету «{fm.esc(subject)}»" if subject else ""
        return Screen(f"На сегодня не нашёл преподавателей с занятиями{suffix} в актуальном расписании.",
                      [[home_btn()]])
    heading = f"Преподаватели · {fm.esc(subject)} · сегодня" if subject else "Преподаватели с занятиями · сегодня"
    lines = [f"<b>👨‍🏫 {heading}</b>",
             "<i>Статус рассчитывается по расписанию, а не по геолокации преподавателя.</i>", ""]
    kb = []
    for row, status, current, upcoming, relevant in matches:
        name = fm.esc(row.get("name") or "ФИО не указано")
        lines.append(f"🧑‍🏫 <b>{name}</b> — {fm.esc(status)}")
        for lesson in relevant:
            marker = "▶️ " if current and _lesson_key(current) == _lesson_key(lesson) else ""
            lines.append(f"   {marker}{_lesson_summary(lesson)}")
        lines.append("")
        kb.append([Btn((row.get("name") or "Преподаватель")[:55], f"pe:s:{int(row['id'])}")])
    kb.append([home_btn()])
    return Screen("\n".join(lines).strip()[:3800], kb)


async def teacher_screen(ctx: Ctx, staff_id: int) -> Screen:
    row = await ctx.repo.db.fetchone("SELECT * FROM staff WHERE id = ?", staff_id)
    if not row:
        return Screen("Преподаватель не найден в справочнике.", [[Btn("◀ К списку", "pe:list")]])
    status, current, upcoming, lessons = await _teacher_data(ctx, row)
    lines = [f"🧑‍🏫 <b>{fm.esc(row.get('name') or 'ФИО не указано')}</b>",
             f"📍 <b>{fm.esc(status)}</b>", "", "<b>Расписание на сегодня</b>"]
    active = [lesson for lesson in lessons if not lesson.get("cancelled")]
    if active:
        for lesson in active:
            marker = "▶️ " if current and _lesson_key(current) == _lesson_key(lesson) else ""
            lines.append(f"{marker}{_lesson_summary(lesson)}")
    else:
        lines.append("Занятий на сегодня нет.")
    lines.extend(["", "<i>Данные показывают расписание, а не фактическую геолокацию.</i>"])
    return Screen("\n".join(lines), [[Btn("◀ К списку", "pe:list")], [home_btn()]])


async def callback(ctx: Ctx, data: str) -> Screen:
    parts = data.split(":")
    if len(parts) == 2 and parts[1] == "list":
        return await list_screen(ctx)
    if len(parts) == 3 and parts[1] == "s" and parts[2].isdigit():
        return await teacher_screen(ctx, int(parts[2]))
    return Screen("Неизвестное действие.", [[Btn("◀ К списку", "pe:list")]])
