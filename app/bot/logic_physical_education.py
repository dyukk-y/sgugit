"""Поиск преподавателей физической культуры и их статуса по расписанию на сегодня."""
from __future__ import annotations

import re

from app import timeutil as tu
from app.bot.core import Btn, Ctx, Screen, home_btn
from app.services import format as fm


def is_query(text: str) -> bool:
    value = " ".join((text or "").casefold().replace("ё", "е").split())
    if not value:
        return False
    mentions_pe = bool(re.search(r"физкульт|физическ\w*\s+(?:культур|воспитан)|физическ\w*\s+воспитан", value))
    asks_people = any(word in value for word in ("кто", "преподавател", "учител", "кафедр"))
    return mentions_pe and asks_people


def _today_status(lessons: list[dict], now) -> tuple[str, dict | None, dict | None]:
    minute = now.hour * 60 + now.minute
    valid = []
    for lesson in lessons:
        if lesson.get("cancelled"):
            continue
        start = tu.hhmm_to_min(lesson.get("start_t", ""))
        end = tu.hhmm_to_min(lesson.get("end_t", ""))
        if start is None or end is None:
            continue
        valid.append((start, end, lesson))
    valid.sort(key=lambda item: (item[0], item[2].get("num", 0)))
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
    rows = await ctx.repo.db.fetchall("SELECT * FROM staff ORDER BY name")
    result = []
    for row in rows:
        unit = " ".join((row.get("unit") or "").casefold().replace("ё", "е").split())
        if "физ" not in unit:
            continue
        if not any(token in unit for token in ("культур", "воспитан", "спорт")):
            continue
        result.append(row)
    return result


async def _teacher_data(ctx: Ctx, row: dict) -> tuple[str, dict | None, dict | None, list[dict]]:
    day = tu.iso(ctx.today)
    lessons = await ctx.repo.teacher_lessons(row["surname"], row.get("initials") or "", day, day)
    status, current, upcoming = _today_status(lessons, ctx.now)
    return status, current, upcoming, lessons


def _lesson_summary(lesson: dict) -> str:
    room = f" · ауд. {fm.esc(lesson.get('room') or '')}" if lesson.get("room") else ""
    group = f" · гр. {fm.esc(lesson.get('gname') or '')}" if lesson.get("gname") else ""
    return (f"пара №{lesson.get('num', '—')} · {fm.esc(lesson.get('start_t') or '')}–"
            f"{fm.esc(lesson.get('end_t') or '')} · {fm.esc(lesson.get('subject') or 'предмет не указан')}"
            f"{group}{room}")


async def list_screen(ctx: Ctx) -> Screen:
    staff = await _staff_rows(ctx)
    if not staff:
        return Screen("Не нашёл преподавателей кафедры физической культуры в актуальном справочнике вуза.",
                      [[home_btn()]])
    lines = ["<b>🏃 Преподаватели физической культуры · сегодня</b>",
             "<i>Статус рассчитан по расписанию; это не подтверждение фактического присутствия в корпусе.</i>", ""]
    kb = []
    for row in staff:
        status, current, upcoming, _ = await _teacher_data(ctx, row)
        name = fm.esc(row.get("name") or "ФИО не указано")
        lines.append(f"🧑‍🏫 <b>{name}</b> — {fm.esc(status)}")
        if current:
            lines.append(f"   Сейчас: {_lesson_summary(current)}")
            if upcoming:
                lines.append(f"   Следующая сегодня: {_lesson_summary(upcoming)}")
        elif upcoming:
            lines.append(f"   {_lesson_summary(upcoming)}")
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
             f"📍 <b>{fm.esc(status)}</b>"]
    if current:
        lines.extend(["", "▶️ <b>Сейчас идёт пара</b>", _lesson_summary(current)])
    if upcoming:
        lines.extend(["", "⏭ <b>Следующая пара сегодня</b>", _lesson_summary(upcoming)])
    if not current and not upcoming and lessons:
        lines.extend(["", "По расписанию занятий на сегодня больше нет."])
    if not lessons:
        lines.extend(["", "В расписании на сегодня занятий не найдено."])
    lines.extend(["", "<i>Данные показывают расписание, а не геолокацию преподавателя.</i>"])
    return Screen("\n".join(lines), [[Btn("◀ К списку", "pe:list")], [home_btn()]])


async def callback(ctx: Ctx, data: str) -> Screen:
    parts = data.split(":")
    if len(parts) == 2 and parts[1] == "list":
        return await list_screen(ctx)
    if len(parts) == 3 and parts[1] == "s" and parts[2].isdigit():
        return await teacher_screen(ctx, int(parts[2]))
    return Screen("Неизвестное действие.", [[Btn("◀ К списку", "pe:list")]])
