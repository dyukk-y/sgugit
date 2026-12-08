"""Где найти преподавателя: идущая или ближайшая пара (все группы) + подразделение и кабинет из справочника вуза."""
from __future__ import annotations

from datetime import date, timedelta
from difflib import SequenceMatcher
import os
from pathlib import Path
from urllib.parse import quote

from app import timeutil as tu
from app.bot.core import Ctx, Screen
from app.db.repo import name_parts, same_person, split_teachers
from app.services import format as fm

WINDOW_DAYS = 14
_PHOTO_ROOT = Path(__file__).resolve().parents[2] / "data" / "teacher_photos"


def _teacher_photo_path(name: str) -> str | None:
    """Return an exact-name local portrait when the corresponding JPG is installed."""
    filename = f"{name}.jpg"
    if Path(filename).name != filename:
        return None
    photo_dir = Path(os.environ.get(
        "TEACHER_PHOTO_DIR", str(_PHOTO_ROOT)
    )).expanduser()
    path = photo_dir / filename
    return str(path) if path.is_file() else None


_NO_TEACHER_PHOTO = frozenset([
    "Боровиков Эдуард Алексеевич",
    "Горохова Людмила Игоревна",
    "Гурова Елена Геннадьевна",
    "Маликов Артем Олегович",
    "Никифоренко Денис Сергеевич",
    "Рожкова Анна Николаевна",
    "Салтымакова Мария Андреевна",
    "Сосновский Владислав Романович",
    "Шакалов Константин Александрович"
])


def _teacher_photo_url(name: str) -> str | None:
    """Return a raw GitHub URL only for supplied portraits; never invent missing photos."""
    clean_name = (name or "").strip()
    if not clean_name or clean_name in _NO_TEACHER_PHOTO or Path(clean_name).name != clean_name:
        return None
    return (
        "https://raw.githubusercontent.com/dyukk-y/sgugit/main/data/teacher_photos/"
        + quote(f"{clean_name}.jpg", safe="")
    )


def _norm_surname(value: str) -> str:
    return " ".join((value or "").lower().replace("ё", "е").split())


def _possible_teacher_names(staff: list[dict], query: str, limit: int = 8) -> list[str]:
    """Rank similar directory surnames as suggestions; never auto-select them."""
    target = _norm_surname(query)
    ranked: list[tuple[float, str]] = []
    for row in staff:
        surname = _norm_surname(row.get("surname", ""))
        name = (row.get("name") or "").strip()
        if not surname or not name:
            continue
        score = SequenceMatcher(None, target, surname).ratio()
        if score >= 0.68:
            ranked.append((score, name))
    ranked.sort(key=lambda item: (-item[0], item[1].casefold()))
    result: list[str] = []
    seen: set[str] = set()
    for _, name in ranked:
        key = _norm_surname(name)
        if key not in seen:
            seen.add(key)
            result.append(name)
        if len(result) >= limit:
            break
    return result


def _parse_query(query: str) -> tuple[str, str]:
    parts = (query or "").lower().replace("ё", "е").split()
    return (parts[0], parts[1] if len(parts) > 1 else "") if parts else ("", "")


def _lesson_line(l: dict, with_day: bool = False) -> str:
    room = f", ауд. <b>{fm.esc(l['room'])}</b>" if l["room"] else ""
    day = f"{tu.fmt_date(tu.parse_iso(l['day']))}, " if with_day else ""
    return f"{day}{l['start_t']}–{l['end_t']} · {fm.esc(l['subject'])} · гр. {fm.esc(l['gname'])}{room}"


def _teacher_lessons(lessons: list[dict], key: tuple[str, str]) -> list[dict]:
    return [l for l in lessons if any(same_person(name_parts(n), key) for n in split_teachers(l["teacher"]))]


async def _directory_lines(ctx: Ctx, staff_row: dict | None) -> list[str]:
    if staff_row is None:
        return ["🏛 В справочнике вуза этого преподавателя не нашёл."]
    unit = staff_row.get("unit") or ""
    if not unit:
        return ["🏛 Структурное подразделение в справочнике не указано."]
    label = "Кафедра" if "кафедр" in unit.casefold() else "Подразделение"
    u = await ctx.repo.get_unit(unit)
    unit_url = (u or {}).get("url") or ""
    unit_value = fm.esc(unit)
    if unit_url.startswith("https://sgugit.ru/"):
        unit_value = f'<a href="{fm.esc(unit_url)}">{unit_value}</a>'
    lines = [f"🏛 <b>{label}</b>\n{unit_value}"]
    if u and u.get("room"):
        room = fm.esc(u["room"]).replace("кабинет №", "").strip()
        if not room.casefold().startswith("корпус "):
            room = room.replace("каб. ", "").strip()
        lines.append(f"🚪 <b>Кабинет кафедры</b>\n<b>{room}</b>")
    else:
        lines.append("🚪 <b>Кабинет кафедры</b>\nКабинет подразделения в справочнике не указан (нет подтверждённых данных).")
    return lines


def _teacher_lesson_card(l: dict) -> list[str]:
    """Карточка пары преподавателя в том же стиле, что и общее расписание."""
    # Общий формат: номер и время / предмет / тип, преподаватель и аудитория.
    lines = fm._lesson_compact_lines(l)
    if l.get("gname"):
        lines.append(f"👥 Группа: {fm.esc(l['gname'])}")
    return lines


def _schedule_lines(ctx: Ctx, lessons: list[dict], day: date | None) -> list[str]:
    lessons = [l for l in lessons if not l.get("cancelled")]
    m = ctx.now.hour * 60 + ctx.now.minute
    today_iso = tu.iso(ctx.today)
    if day is not None:
        ls = [l for l in lessons if l["day"] == tu.iso(day)]
        if not ls:
            return [f"📅 {fm.when_word(day, ctx.today).capitalize()} пар в расписании нет."]
        result = [f"📅 <b>{fm.when_word(day, ctx.today).capitalize()}</b>"]
        for l in ls[:5]:
            result.extend(_teacher_lesson_card(l))
            result.append("")
        return result[:-1]

    current = [l for l in lessons if l["day"] == today_iso and (tu.hhmm_to_min(l["start_t"]) or 0) <= m < (tu.hhmm_to_min(l["end_t"]) or 0)]
    if current:
        l = current[0]
        return [f"▶️ <b>Сейчас ведёт пару до {fm.esc(l['end_t'])}</b>", *_teacher_lesson_card(l)]

    upcoming = [l for l in lessons if l["day"] > today_iso or (l["day"] == today_iso and (tu.hhmm_to_min(l["start_t"]) or 0) > m)]
    if not upcoming:
        return [f"📅 В ближайшие {WINDOW_DAYS} дней пар в расписании нет."]
    first = upcoming[0]
    d = tu.parse_iso(first["day"])
    return [f"⏭️ <b>Ближайшая пара · {fm.when_word(d, ctx.today)}</b>",
            f"📅 {tu.fmt_date(d)}", *_teacher_lesson_card(first)]


async def teacher_answer(ctx: Ctx, query: str, day: date | None = None) -> Screen:
    surname, initials = _parse_query(query)
    if not surname:
        return Screen("Назовите фамилию преподавателя, например: «где найти Иванова?».")
    repo = ctx.repo
    staff_candidates = await repo.find_staff(surname, initials)
    # Поиск в справочнике умеет находить похожие фамилии, но выдавать их как
    # точное совпадение нельзя: «Титаренко» не должен включать «Татаренкова».
    staff = [s for s in staff_candidates if _norm_surname(s.get("surname", "")) == _norm_surname(surname)]
    d1 = tu.iso(ctx.today)
    d2 = tu.iso(ctx.today + timedelta(days=WINDOW_DAYS))
    lessons = await repo.teacher_lessons(surname, initials, d1, d2)
    if day is not None and not (d1 <= tu.iso(day) <= d2):
        lessons += await repo.teacher_lessons(surname, initials, tu.iso(day), tu.iso(day))

    if not staff and not lessons:
        # Для подсказок сравниваем запрос со всем справочником: близкая по
        # написанию фамилия может не пройти узкий поиск find_staff.
        directory_staff = await repo.db.fetchall("SELECT * FROM staff ORDER BY name")
        names = _possible_teacher_names(directory_staff, surname)
        if names:
            options = "\n".join(f"• {fm.esc(name)}" for name in names)
            more = "\nЕсть и другие варианты." if len(staff_candidates) > len(names) else ""
            return Screen(
                f"Точное совпадение по фамилии «{fm.esc(surname.capitalize())}» не найдено. "
                f"Возможно, вы имели в виду:\n{options}{more}\n\n"
                "Отправьте фамилию нужного преподавателя полностью."
            )

    # отдельные люди: по точному совпадению в справочнике и по расписанию
    people: dict[tuple[str, str], dict] = {}
    for s in staff:
        people[(s["surname"], s["initials"])] = {"name": s["name"], "staff": s}
    for l in lessons:
        for n in split_teachers(l["teacher"]):
            key = name_parts(n)
            if same_person(key, (surname, initials)) and not any(same_person(key, k) for k in people):
                people[key] = {"name": n, "staff": None}
    if not people:
        return Screen(f"Преподавателя «{fm.esc(surname.capitalize())}» не нашёл ни в расписании, ни в справочнике вуза. "
                      "Проверьте фамилию или добавьте инициалы.")
    # у людей без записи в справочнике пытаемся найти себя по расписанию, и наоборот
    items = list(people.items())
    blocks: list[str] = []
    photo_path = None
    photo_url = None
    for key, info in items[:4]:
        mine = _teacher_lessons(lessons, key)
        staff_row = info["staff"]
        if staff_row is None:
            match = [s for s in staff if same_person((s["surname"], s["initials"]), key)]
            staff_row = match[0] if match else None
        position = (staff_row.get("position") or "").strip() if staff_row else ""
        if len(items) == 1:
            # Используем только портрет из переданного пользователем архива.
            # Если точного JPG нет на диске — карточка остаётся текстовой.
            photo_name = (staff_row or {}).get("name") or info["name"]
            photo_path = _teacher_photo_path(photo_name)
            if photo_path is None:
                photo_url = _teacher_photo_url(photo_name)
        name_value = fm.esc(info["name"])
        profile_url = (staff_row or {}).get("url") or ""
        if profile_url.startswith("https://sgugit.ru/"):
            name_value = f'<a href="{fm.esc(profile_url)}">{name_value}</a>'
        name_line = f"🧑‍🏫 <b>{name_value}</b>"
        if position:
            name_line += f" · {fm.esc(position)}"
        lines = [name_line]
        lines += _schedule_lines(ctx, mine, day)
        lines += await _directory_lines(ctx, staff_row)
        blocks.append("\n".join(lines))
    head = ""
    if len(items) > 1 and not initials:
        head = "Нашёл нескольких с такой фамилией, уточните инициалы:\n\n"
    if len(items) > 4:
        blocks.append(f"…и ещё {len(items) - 4}. Уточните инициалы.")
    return Screen((head + "\n\n".join(blocks))[:3800], rich=True, photo_path=photo_path, photo_url=photo_url)
