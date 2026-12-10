"""Управление постоянными дополнительными занятиями по условию расписания."""
from __future__ import annotations

from datetime import date

from app.bot.core import Btn, Ctx, Out, Screen, nav
from app.db.repo import canonical_group_name
from app import timeutil as tu
from app.services import format as fm


DAYS = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")


def _deny() -> Out:
    return Out(screen=Screen("Доступно только главному администратору.", [nav("ad:menu")]))


async def _list(ctx: Ctx) -> Out:
    rows = await ctx.repo.db.fetchall(
        "SELECT * FROM persistent_schedule_rules WHERE active = 1 ORDER BY group_id, weekday, id")
    lines = ["<b>♾ Постоянные дополнительные пары</b>",
             "Правила применяются автоматически при каждом показе расписания."]
    kb = []
    for r in rows[:30]:
        group = await ctx.repo.db.fetchone("SELECT name FROM groups WHERE id = ?", r["group_id"])
        gname = group["name"] if group else f"ID {r['group_id']}"
        parity = {"all": "каждую неделю", "even": "чётная", "odd": "нечётная"}.get(r["week_parity"], "каждую неделю")
        room = r["room"] or "кабинет не задан"
        lines.append(
            f"\n<b>{fm.esc(gname)}</b> · {DAYS[int(r['weekday'])]} · {parity}"
            f"\nЕсли есть «{fm.esc(r['anchor_subject'])}» → "
            f"<b>{fm.esc(r['subject'])}</b>, пара {r['lesson_num']}, {fm.esc(room)}")
        kb.append([Btn(f"🗑 Удалить правило · {gname[:16]} · {r['subject'][:18]}",
                       f"ad:psdel:{r['id']}")])
    if not rows:
        lines.append("\nАктивных правил пока нет.")
    kb.insert(0, [Btn("➕ Добавить правило", "ad:psnew")])
    kb.append(nav("ad:sch"))
    return Out(screen=Screen("\n".join(lines)[:3800], kb))


async def on_cb(ctx: Ctx, parts: list[str]) -> Out:
    if not ctx.is_super:
        return _deny()
    act = parts[0] if parts else "ps"
    repo = ctx.repo
    if act == "ps":
        return await _list(ctx)
    if act == "psnew":
        return Out(screen=Screen(
            "<b>Новое постоянное занятие</b>\nВведите точное название группы (например, МД-22.1)."),
            state="ad:ps_group", state_data={})
    if act == "psday":
        state, data = await repo.get_state(ctx.uid)
        if state != "ad:ps_weekday":
            return Out(toast="Шаг устарел", alert=True)
        try:
            day = int(parts[1])
        except (IndexError, ValueError):
            return Out(toast="Некорректный день", alert=True)
        if not 0 <= day <= 6:
            return Out(toast="Некорректный день", alert=True)
        data["weekday"] = day
        return Out(screen=Screen(
            "На каких неделях добавлять занятие?",
            [[Btn("Каждую неделю", "ad:pspar:all")],
             [Btn("Только чётную", "ad:pspar:even"), Btn("Только нечётную", "ad:pspar:odd")],
             nav("ad:ps")]),
            state="ad:ps_parity", state_data=data)
    if act == "pspar":
        state, data = await repo.get_state(ctx.uid)
        if state != "ad:ps_parity":
            return Out(toast="Шаг устарел", alert=True)
        parity = parts[1] if len(parts) > 1 else ""
        if parity not in ("all", "even", "odd"):
            return Out(toast="Некорректная чётность", alert=True)
        if parity != "all" and not repo.setting("parity_anchor"):
            return Out(screen=Screen(
                "Сначала настройте чётность недель в разделе «Расписание → Чётность». "
                "Или выберите «Каждую неделю».", [nav("ad:sch")]), clear_state=True)
        data["week_parity"] = parity
        return Out(screen=Screen(
            "Введите полное название добавляемого предмета (например, «Иностранный язык (английский)»)."),
            state="ad:ps_subject", state_data=data)
    if act == "psroom":
        state, data = await repo.get_state(ctx.uid)
        if state != "ad:ps_room_mode":
            return Out(toast="Шаг устарел", alert=True)
        mode = parts[1] if len(parts) > 1 else ""
        if mode not in ("exact", "tentative", "none"):
            return Out(toast="Некорректный режим кабинета", alert=True)
        data["room_mode"] = mode
        if mode == "none":
            return Out(screen=Screen("Добавьте примечание или отправьте дефис, если оно не нужно."),
                        state="ad:ps_note", state_data=data)
        prompt = "Введите номер кабинета." if mode == "exact" else "Введите предполагаемый номер кабинета."
        return Out(screen=Screen(prompt), state="ad:ps_room", state_data=data)
    if act == "psdel":
        try:
            rid = int(parts[1])
        except (IndexError, ValueError):
            return Out(toast="Некорректный номер", alert=True)
        await repo.db.execute(
            "UPDATE persistent_schedule_rules SET active = 0 WHERE id = ?", rid)
        repo._invalidate_catalog()
        await repo.audit(ctx.uid, "persistent_schedule_rule_delete", str(rid))
        return await _list(ctx)
    return Out(toast="Неизвестное действие")


async def on_text(ctx: Ctx, state: str, data: dict, text: str) -> Out:
    if not ctx.is_super:
        return _deny()
    repo = ctx.repo
    value = " ".join((text or "").strip().split())
    if state == "ad:ps_group":
        groups = await repo.all_groups()
        exact = [g for g in groups if canonical_group_name(g["name"]) == canonical_group_name(value)]
        if len(exact) != 1 or not canonical_group_name(value):
            return Out(screen=Screen(
                "Не нашёл однозначную группу. Введите точное обозначение, например МД-22.1."),
                state=state, state_data=data)
        data["group_id"] = int(exact[0]["id"])
        data["group_name"] = exact[0]["name"]
        return Out(screen=Screen(
            f"Группа: <b>{fm.esc(exact[0]['name'])}</b>\n"
            "Введите точное название предмета-якоря. Когда он встречается в выбранный день, добавится новое занятие."),
            state="ad:ps_anchor", state_data=data)
    if state == "ad:ps_anchor":
        if not value or len(value) > 160:
            return Out(screen=Screen("Название предмета-якоря должно быть от 1 до 160 символов."),
                        state=state, state_data=data)
        data["anchor_subject"] = value
        kb = [[Btn(name, f"ad:psday:{i}")] for i, name in enumerate(DAYS)]
        kb.append(nav("ad:ps"))
        return Out(screen=Screen("В какой день недели искать предмет-якорь?", kb),
                   state="ad:ps_weekday", state_data=data)
    if state == "ad:ps_subject":
        if not value or len(value) > 180:
            return Out(screen=Screen("Полное название должно быть от 1 до 180 символов."),
                        state=state, state_data=data)
        data["subject"] = value
        return Out(screen=Screen(
            "На какую пару поставить дополнительный предмет? Время будет взято из расписания этой группы."),
            state="ad:ps_num", state_data=data)
    if state == "ad:ps_num":
        if not value.isdigit() or not 1 <= int(value) <= 12:
            return Out(screen=Screen("Введите номер пары от 1 до 12."),
                        state=state, state_data=data)
        data["lesson_num"] = int(value)
        return Out(screen=Screen(
            "Как указать кабинет?",
            [[Btn("Точный кабинет", "ad:psroom:exact")],
             [Btn("Предположительный кабинет", "ad:psroom:tentative")],
             [Btn("Без кабинета", "ad:psroom:none")]]),
            state="ad:ps_room_mode", state_data=data)
    if state == "ad:ps_room":
        if not value:
            return Out(screen=Screen("Укажите кабинет или вернитесь назад и выберите «Без кабинета»."),
                        state=state, state_data=data)
        if len(value) > 60:
            return Out(screen=Screen("Слишком длинное обозначение кабинета."),
                        state=state, state_data=data)
        data["room"] = value
        return Out(screen=Screen("Добавьте примечание или отправьте дефис, если оно не нужно."),
                   state="ad:ps_note", state_data=data)
    if state == "ad:ps_note":
        note = "" if value == "-" else value
        if len(note) > 180:
            return Out(screen=Screen("Примечание — максимум 180 символов."),
                        state=state, state_data=data)
        data["note"] = note
        try:
            rid = await repo.db.insert(
                "INSERT INTO persistent_schedule_rules "
                "(group_id, weekday, anchor_subject, subject, lesson_num, week_parity, room_mode, room, note, active, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                int(data["group_id"]), int(data["weekday"]), data["anchor_subject"], data["subject"],
                int(data["lesson_num"]), data["week_parity"], data.get("room_mode", "none"),
                data.get("room", ""), note, ctx.uid, tu.now_ts())
        except Exception:
            return Out(screen=Screen("Не удалось сохранить правило. Ничего не изменено; попробуйте ещё раз.",
                                     [nav("ad:ps")]), clear_state=True)
        repo._invalidate_catalog()
        await repo.audit(ctx.uid, "persistent_schedule_rule_add", f"id={rid};group={data['group_id']}")
        return Out(screen=Screen(
            f"✅ Правило сохранено для группы <b>{fm.esc(data['group_name'])}</b>.\n"
            f"Если в {DAYS[int(data['weekday'])].lower()} есть «{fm.esc(data['anchor_subject'])}», "
            f"добавится «{fm.esc(data['subject'])}» — пара {data['lesson_num']}.\n"
            "Преподаватель будет найден по названию добавленного предмета в расписании группы. "
            "Время берётся из расписания выбранной пары.",
            [[Btn("К правилам", "ad:ps")], nav("ad:sch")]), clear_state=True)
    return Out(screen=Screen("Шаг настройки устарел.", [nav("ad:ps")]), clear_state=True)
