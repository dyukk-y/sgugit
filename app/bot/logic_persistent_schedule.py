"""Постоянные переносы занятий между чётной и нечётной неделями."""
from __future__ import annotations

from datetime import date

from app.bot.core import Btn, Ctx, Out, Screen, nav
from app.db.repo import canonical_group_name
from app import timeutil as tu
from app.services import format as fm


DAYS = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")


def _deny() -> Out:
    return Out(screen=Screen("Доступно только главному администратору.", [nav("ad:menu")]))


def _key(value: str) -> str:
    return " ".join((value or "").casefold().replace("ё", "е").split())


def _opposite(parity: str) -> str:
    return "чётная" if parity == "нечётная" else "нечётная"


def _parity_label(value: str) -> str:
    return "чётной" if value == "чётная" else "нечётной"


async def _list(ctx: Ctx) -> Out:
    rows = await ctx.repo.db.fetchall(
        "SELECT * FROM persistent_schedule_transfers WHERE active = 1 ORDER BY group_id, weekday, id")
    lines = ["<b>🔁 Постоянные переносы пар</b>",
             "Предмет убирается из исходной недели и появляется в противоположной."]
    kb = [[Btn("➕ Добавить перенос", "ad:ptnew")]]
    for r in rows[:25]:
        group = await ctx.repo.db.fetchone("SELECT name FROM groups WHERE id = ?", r["group_id"])
        gname = group["name"] if group else f"ID {r['group_id']}"
        source = "чётной" if r["source_parity"] == "even" else "нечётной"
        target = "нечётной" if r["source_parity"] == "even" else "чётной"
        room_mode = r.get("room_mode") or "keep"
        room = {"keep": "как в исходной паре", "none": "без аудитории"}.get(room_mode, r.get("room") or "аудитория не задана")
        lines.append(
            f"\n<b>{fm.esc(gname)}</b> · {DAYS[int(r['weekday'])]}"
            f"\n{fm.esc(r['subject'])}: {source} неделя, пара {r['source_num']} → "
            f"{target} неделя, пара {r['target_num']}"
            f"\nАудитория: {fm.esc(room)}")
        kb.append([Btn(f"⏸ Отключить · {gname[:14]} · {r['subject'][:18]}",
                       f"ad:ptdel:{r['id']}")])
    if not rows:
        lines.append("\nАктивных переносов пока нет.")
    legacy = int(await ctx.repo.db.scalar(
        "SELECT COUNT(*) FROM persistent_schedule_rules WHERE active = 0") or 0)
    if legacy:
        lines.append(
            f"\n<i>Старых правил дополнительных пар сохранено, но отключено: {legacy}. "
            "Они не создают занятия. При необходимости настройте их заново как переносы.</i>")
    kb.append(nav("ad:sch"))
    return Out(screen=Screen("\n".join(lines)[:3800], kb))


async def _state(ctx: Ctx, expected: str) -> tuple[dict | None, Out | None]:
    state, data = await ctx.repo.get_state(ctx.uid)
    if state != expected:
        return None, Out(toast="Шаг устарел. Начните настройку заново.", alert=True, clear_state=True)
    return data, None


async def on_cb(ctx: Ctx, parts: list[str]) -> Out:
    if not ctx.is_super:
        return _deny()
    act = parts[0] if parts else "pt"
    repo = ctx.repo
    if act in ("pt", "ps"):
        return await _list(ctx)
    if act == "ptnew":
        return Out(
            screen=Screen("<b>Новый перенос</b>\nВведите точное обозначение группы, например МД-22.1."),
            state="ad:pt_group", state_data={})
    if act == "ptday":
        data, error = await _state(ctx, "ad:pt_weekday")
        if error:
            return error
        try:
            weekday = int(parts[1])
        except (IndexError, ValueError):
            return Out(toast="Некорректный день", alert=True)
        if not 0 <= weekday <= 6 or weekday not in data.get("available_weekdays", []):
            return Out(toast="Для этого предмета нет занятий в выбранный день", alert=True)
        data["weekday"] = weekday
        if not repo.setting("parity_anchor"):
            return Out(screen=Screen(
                "Сначала настройте чётность недель в разделе «Расписание → Чётность». "
                "Без календарного якоря безопасно определить исходную и целевую неделю нельзя.",
                [nav("ad:sch")]), clear_state=True)
        return Out(screen=Screen(
            f"В какой неделе сейчас находится «{fm.esc(data['subject'])}» по {DAYS[weekday].lower()}?",
            [[Btn("Чётная неделя", "ad:ptsrc:even")],
             [Btn("Нечётная неделя", "ad:ptsrc:odd")], nav("ad:pt")]),
            state="ad:pt_source_parity", state_data=data)
    if act == "ptsrc":
        data, error = await _state(ctx, "ad:pt_source_parity")
        if error:
            return error
        parity = parts[1] if len(parts) > 1 else ""
        if parity not in ("even", "odd"):
            return Out(toast="Некорректная неделя", alert=True)
        anchor_raw = repo.setting("parity_anchor")
        try:
            anchor = date.fromisoformat(anchor_raw) if anchor_raw else None
        except ValueError:
            anchor = None
        if not anchor:
            return Out(screen=Screen("Не настроена чётность недель. Откройте настройки расписания.", [nav("ad:sch")]),
                       clear_state=True)
        occurrences = await repo.db.fetchall(
            "SELECT day, num FROM lessons WHERE group_id = ? AND subject = ? ORDER BY day, num",
            int(data["group_id"]), data["subject"])
        nums: dict[int, str] = {}
        for row in occurrences:
            try:
                day = date.fromisoformat(str(row["day"]))
            except ValueError:
                continue
            if day.weekday() == int(data["weekday"]) and tu.week_parity(day, anchor) == ("чётная" if parity == "even" else "нечётная"):
                nums.setdefault(int(row["num"]), str(row["day"]))
        if not nums:
            return Out(screen=Screen(
                f"Не нашёл «{fm.esc(data['subject'])}» по {DAYS[int(data['weekday'])].lower()} "
                f"на {'чётной' if parity == 'even' else 'нечётной'} неделе. Проверьте предмет, день и чётность.",
                [nav("ad:pt")]), clear_state=True)
        data["source_parity"] = parity
        buttons = [[Btn(f"Пара {num} · пример {day}", f"ad:ptnum:{num}")] for num, day in sorted(nums.items())]
        buttons.append(nav("ad:pt"))
        return Out(screen=Screen("Какую именно исходную пару переносим?", buttons),
                   state="ad:pt_source_num", state_data=data)
    if act == "ptnum":
        data, error = await _state(ctx, "ad:pt_source_num")
        if error:
            return error
        try:
            num = int(parts[1])
        except (IndexError, ValueError):
            return Out(toast="Некорректный номер пары", alert=True)
        if not 1 <= num <= 12:
            return Out(toast="Некорректный номер пары", alert=True)
        data["source_num"] = num
        return Out(screen=Screen(
            f"Исходная пара: <b>{num}</b> · предмет «{fm.esc(data['subject'])}».\n"
            f"В какую пару перенести его на {'нечётной' if data['source_parity'] == 'even' else 'чётной'} неделе?\n"
            "Время будет взято из временного слота выбранного номера пары."),
            state="ad:pt_target_num", state_data=data)
    if act == "ptroom":
        data, error = await _state(ctx, "ad:pt_room_mode")
        if error:
            return error
        mode = parts[1] if len(parts) > 1 else ""
        if mode not in ("keep", "exact", "tentative", "none"):
            return Out(toast="Некорректный режим аудитории", alert=True)
        data["room_mode"] = mode
        if mode == "none" or mode == "keep":
            data["room"] = ""
            return Out(screen=Screen("Добавьте примечание или отправьте дефис, если оно не нужно."),
                       state="ad:pt_note", state_data=data)
        prompt = "Введите точный номер аудитории." if mode == "exact" else "Введите предполагаемую аудиторию."
        return Out(screen=Screen(prompt), state="ad:pt_room", state_data=data)
    if act == "ptsave":
        data, error = await _state(ctx, "ad:pt_confirm")
        if error:
            return error
        anchor_raw = repo.setting("parity_anchor")
        try:
            anchor = date.fromisoformat(anchor_raw) if anchor_raw else None
        except ValueError:
            anchor = None
        if not anchor:
            return Out(screen=Screen("Чётность недель больше не настроена. Перенос не сохранён.", [nav("ad:pt")]),
                       clear_state=True)
        source_label = "чётная" if data["source_parity"] == "even" else "нечётная"
        target_label = _parity_label(_opposite(source_label))
        valid_source = False
        for row in (await repo.db.fetchall(
            "SELECT day FROM lessons WHERE group_id = ? AND subject = ? AND num = ?",
            int(data["group_id"]), data["subject"], int(data["source_num"]))):
            try:
                d = date.fromisoformat(str(row["day"]))
            except ValueError:
                continue
            if d.weekday() == int(data["weekday"]) and tu.week_parity(d, anchor) == source_label:
                valid_source = True
                break
        if not valid_source:
            return Out(screen=Screen("Исходная пара больше не найдена в расписании. Перенос не сохранён.", [nav("ad:pt")]),
                       clear_state=True)
        duplicate = await repo.db.fetchone(
            "SELECT id FROM persistent_schedule_transfers WHERE group_id = ? AND weekday = ? "
            "AND subject = ? AND source_num = ? AND source_parity = ? AND active = 1 LIMIT 1",
            int(data["group_id"]), int(data["weekday"]), data["subject"],
            int(data["source_num"]), data["source_parity"])
        if duplicate:
            return Out(screen=Screen(
                "Для этой пары уже существует активный перенос. Откройте список переносов и отключите старое правило, если хотите заменить его.",
                [nav("ad:pt")]), clear_state=True)
        rid = await repo.db.insert(
            "INSERT INTO persistent_schedule_transfers "
            "(group_id, weekday, subject, source_num, target_num, source_parity, room_mode, room, note, active, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            int(data["group_id"]), int(data["weekday"]), data["subject"], int(data["source_num"]),
            int(data["target_num"]), data["source_parity"], data.get("room_mode", "keep"),
            data.get("room", ""), data.get("note", ""), ctx.uid, tu.now_ts())
        await repo.audit(ctx.uid, "persistent_schedule_transfer_add",
                         f"id={rid};group={data['group_id']};subject={data['subject']};{data['source_parity']}:{data['source_num']}->{data['target_num']}")
        return Out(screen=Screen(
            f"✅ Перенос сохранён для группы <b>{fm.esc(data['group_name'])}</b>.\n"
            f"{DAYS[int(data['weekday'])]} · «{fm.esc(data['subject'])}»\n"
            f"{source_label} неделя, пара {data['source_num']} → {target_label} неделя, пара {data['target_num']}.\n"
            "Правило применяется после каждого обновления расписания.",
            [[Btn("К переносам", "ad:pt")], nav("ad:sch")]), clear_state=True)
    if act == "ptdel":
        try:
            rid = int(parts[1])
        except (IndexError, ValueError):
            return Out(toast="Некорректный номер правила", alert=True)
        n = await repo.db.execute(
            "UPDATE persistent_schedule_transfers SET active = 0 WHERE id = ? AND active = 1", rid)
        if n:
            await repo.audit(ctx.uid, "persistent_schedule_transfer_disable", str(rid))
        return await _list(ctx)
    return Out(toast="Неизвестное действие")


async def on_text(ctx: Ctx, state: str, data: dict, text: str) -> Out:
    if not ctx.is_super:
        return _deny()
    repo = ctx.repo
    value = " ".join((text or "").strip().split())
    if state == "ad:pt_group":
        groups = await repo.all_groups()
        exact = [g for g in groups if canonical_group_name(g["name"]) == canonical_group_name(value)]
        if len(exact) != 1 or not canonical_group_name(value):
            return Out(screen=Screen("Не нашёл однозначную группу. Введите точное обозначение группы."),
                       state=state, state_data=data)
        data["group_id"] = int(exact[0]["id"])
        data["group_name"] = exact[0]["name"]
        return Out(screen=Screen("Введите точное название предмета, который нужно перенести."),
                   state="ad:pt_subject", state_data=data)
    if state == "ad:pt_subject":
        if not value or len(value) > 180:
            return Out(screen=Screen("Название предмета должно быть от 1 до 180 символов."),
                       state=state, state_data=data)
        rows = await repo.db.fetchall(
            "SELECT DISTINCT subject, day FROM lessons WHERE group_id = ? ORDER BY subject, day",
            int(data["group_id"]))
        subjects = {row["subject"] for row in rows if _key(row["subject"]) == _key(value)}
        if len(subjects) != 1:
            return Out(screen=Screen(
                "Не нашёл точного совпадения с предметом в расписании этой группы. "
                "Скопируйте полное название из расписания и отправьте ещё раз.",
                [nav("ad:pt")]), state=state, state_data=data)
        subject = next(iter(subjects))
        days = set()
        for row in rows:
            if row["subject"] == subject:
                try:
                    days.add(date.fromisoformat(str(row["day"])).weekday())
                except ValueError:
                    pass
        if not days:
            return Out(screen=Screen("У этого предмета нет дат в расписании.", [nav("ad:pt")]), clear_state=True)
        data["subject"] = subject
        data["available_weekdays"] = sorted(days)
        kb = [[Btn(DAYS[day], f"ad:ptday:{day}")] for day in sorted(days)]
        kb.append(nav("ad:pt"))
        return Out(screen=Screen("В какой день недели находится переносимая пара?", kb),
                   state="ad:pt_weekday", state_data=data)
    if state == "ad:pt_target_num":
        if not value.isdigit() or not 1 <= int(value) <= 12:
            return Out(screen=Screen("Введите номер пары от 1 до 12."),
                       state=state, state_data=data)
        data["target_num"] = int(value)
        target_parity = _opposite("чётная" if data["source_parity"] == "even" else "нечётная")
        anchor_raw = repo.setting("parity_anchor")
        try:
            anchor = date.fromisoformat(anchor_raw) if anchor_raw else None
        except ValueError:
            anchor = None
        if not anchor:
            return Out(screen=Screen("Не настроена чётность недель. Сначала настройте её в расписании.", [nav("ad:sch")]),
                       clear_state=True)
        rows = await repo.db.fetchall(
            "SELECT day, subject FROM lessons WHERE group_id = ? AND num = ?",
            int(data["group_id"]), int(data["target_num"]))
        conflicts = []
        has_slot = False
        for row in rows:
            try:
                day = date.fromisoformat(str(row["day"]))
            except ValueError:
                continue
            if day.weekday() != int(data["weekday"]) or tu.week_parity(day, anchor) != target_parity:
                continue
            has_slot = True
            if _key(row["subject"]) != _key(data["subject"]):
                conflicts.append(row["subject"])
        if not has_slot:
            fallback = await repo.db.fetchone(
                "SELECT start_t, end_t FROM lessons WHERE group_id = ? AND num = ? AND start_t <> '' AND end_t <> '' ORDER BY day DESC LIMIT 1",
                int(data["group_id"]), int(data["target_num"]))
            if not fallback:
                return Out(screen=Screen("Не нашёл временной слот для этой пары в расписании группы. Выберите другой номер."),
                           state="ad:pt_target_num", state_data=data)
        data["target_conflicts"] = list(dict.fromkeys(conflicts))[:4]
        return Out(screen=Screen(
            "Как указать аудиторию после переноса?",
            [[Btn("Сохранить аудиторию исходной пары", "ad:ptroom:keep")],
             [Btn("Указать точную", "ad:ptroom:exact")],
             [Btn("Предположительная", "ad:ptroom:tentative")],
             [Btn("Без аудитории", "ad:ptroom:none")]]),
            state="ad:pt_room_mode", state_data=data)
    if state == "ad:pt_room":
        if not value or len(value) > 60:
            return Out(screen=Screen("Укажите аудиторию (до 60 символов)."),
                       state=state, state_data=data)
        data["room"] = value
        return Out(screen=Screen("Добавьте примечание или отправьте дефис, если оно не нужно."),
                   state="ad:pt_note", state_data=data)
    if state == "ad:pt_note":
        note = "" if value == "-" else value
        if len(note) > 180:
            return Out(screen=Screen("Примечание — максимум 180 символов."),
                       state=state, state_data=data)
        data["note"] = note
        source_label = "чётная" if data["source_parity"] == "even" else "нечётная"
        target_label = _opposite(source_label)
        lines = [
            "<b>Проверьте перенос перед сохранением</b>",
            f"Группа: <b>{fm.esc(data['group_name'])}</b>",
            f"День: <b>{DAYS[int(data['weekday'])]}</b>",
            f"Предмет: <b>{fm.esc(data['subject'])}</b>",
            f"Исходная неделя: <b>{source_label}</b>, пара {data['source_num']} — занятие исчезнет.",
            f"Целевая неделя: <b>{target_label}</b>, пара {data['target_num']} — занятие появится.",
            "Время целевой пары берётся из расписания выбранного номера.",
            "Преподаватель и аудитория сохраняются из исходного занятия, если не заданы иначе.",
        ]
        if data.get("room_mode") == "exact":
            lines.append(f"Аудитория: {fm.esc(data.get('room') or '')}.")
        elif data.get("room_mode") == "tentative":
            lines.append(f"Предварительная аудитория: {fm.esc(data.get('room') or '')} (может измениться).")
        elif data.get("room_mode") == "none":
            lines.append("Аудитория не указывается.")
        else:
            lines.append("Аудитория сохраняется из исходного занятия.")
        if data.get("target_conflicts"):
            lines.append(
                "\n⚠️ В целевой неделе на этом номере уже встречается: "
                + ", ".join(fm.esc(x) for x in data["target_conflicts"])
                + ". Перенос добавится рядом, конфликт нужно проверить вручную.")
        if note:
            lines.append(f"Примечание: {fm.esc(note)}")
        lines.append("\nПодтвердить постоянный перенос?")
        return Out(screen=Screen("\n".join(lines),
                                 [[Btn("✅ Подтвердить перенос", "ad:ptsave")],
                                  [Btn("❌ Отмена", "ad:pt")]]),
                   state="ad:pt_confirm", state_data=data)
    return Out(screen=Screen("Шаг настройки устарел. Начните перенос заново.", [nav("ad:pt")]),
               clear_state=True)
