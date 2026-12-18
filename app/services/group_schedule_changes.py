"""Изменения расписания, о которых пишут в чате группы. Лучше промолчать, чем угадать."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from app import timeutil as tu
from app.services.nlu import _lesson_number, find_subject, parse_when


@dataclass
class ChangeDraft:
    action: str
    day: str
    num: int
    subject: str
    start: str
    end: str
    room: str = ""


_TIME_RE = re.compile(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\b")


_SHORT_FORMS = {
    "матан": ("математ",), "матеша": ("математ",), "мат": ("математ",),
    "англ": ("англий",), "инглиш": ("англий",),
    "инфа": ("информат",), "информ": ("информат",),
    "физра": ("физическ",), "геод": ("геодез",),
    "маркшейд": ("маркшейдер",), "начерт": ("начертательн",),
}


def update_pinned_room_text(text: str, day: str, num: int, subject: str, room: str) -> tuple[str | None, str]:
    """Меняет аудиторию одной конкретной пары в закреплённом расписании дня."""
    import html

    try:
        lesson_day = tu.parse_iso(day)
    except (TypeError, ValueError):
        return None, "invalid_date"
    date_heading = f"<b>{tu.DAYS_FULL[lesson_day.weekday()]}, {tu.fmt_date(lesson_day, weekday=False)}</b>"
    lines = text.splitlines()
    headings = [i for i, line in enumerate(lines) if line.strip() == date_heading]
    if len(headings) != 1:
        return None, "date_not_found" if not headings else "date_ambiguous"

    start, end = headings[0] + 1, len(lines)
    for i in range(start, len(lines)):
        if re.fullmatch(r"<b>[^<]+</b>", lines[i].strip()) and i > start:
            end = i
            break
    subject_line = f"📘 {html.escape(subject, quote=False)}"
    matches = []
    for i in range(start, end):
        if lines[i].strip() != subject_line or i == start or i + 1 >= end:
            continue
        if re.match(rf"^<b>0?{int(num)}</b>\s*·", lines[i - 1].strip()):
            matches.append(i)
    if len(matches) != 1:
        return None, "lesson_not_found" if not matches else "lesson_ambiguous"

    details_index = matches[0] + 1
    details = lines[details_index]
    room_markup = f"📍 <b>{html.escape(room, quote=False)}</b>"
    if "📍" in details:
        updated, count = re.subn(r"📍\s*<b>.*?</b>", room_markup, details, count=1)
        if count != 1:
            return None, "room_format_unsupported"
        lines[details_index] = updated
    else:
        lines[details_index] = details + "  ·  " + room_markup
    return "\n".join(lines), "updated"


def _resolve_subject(text: str, catalog: list[tuple[str, str]]) -> str | None:
    exact = find_subject(text, catalog)
    if exact:
        return exact
    tokens = re.findall(r"[а-яa-z]{3,}", text.lower().replace("ё", "е"))
    candidates: set[str] = set()
    for alias, subject in catalog:
        alias_tokens = re.findall(r"[а-яa-z]{3,}", alias.lower().replace("ё", "е"))
        subject_tokens = re.findall(r"[а-яa-z]{3,}", subject.lower().replace("ё", "е"))
        for token in tokens:
            if token in _SHORT_FORMS and any(
                word.startswith(prefix) for word in subject_tokens for prefix in _SHORT_FORMS[token]
            ):
                candidates.add(subject)
            if any(
                # Разрешаем только безопасное сокращение в сторону начала слова:
                # «математ» -> «математика». Обратное сравнение по первым
                # четырём буквам давало ложные совпадения: «поставили» -> «Построение».
                (len(word) >= 6 and len(token) >= 5 and word.startswith(token))
                for word in alias_tokens + subject_tokens
            ):
                candidates.add(subject)
    return next(iter(candidates)) if len(candidates) == 1 else None


def parse_group_change(text: str, today: date, catalog: list[tuple[str, str]],
                       lessons: list[dict], strict: bool = False) -> tuple[ChangeDraft | None, str | None]:
    """Return a safe draft or clarification; never guesses between multiple lessons.

    strict — режим живого чата: реагируем только на утверждения с явным
    действием и явным «когда». Вопросы, догадки, разговоры о преподавателях
    («будет вести маркшейдерию») и уточнения без нужды — молча пропускаем."""
    if not strict:
        return _parse_group_change(text, today, catalog, lessons)
    gate = _strict_gate(text, today, catalog, lessons)
    if gate is None:
        return None, None
    draft, clarification = _parse_group_change(gate.text, today, catalog, lessons, gate.day)
    if clarification and not _clarification_ok(clarification, gate):
        return None, None
    return draft, clarification


@dataclass
class _Gate:
    text: str            # текст без «будет вести» и подобного — это не про расписание
    day: date | None     # день для «физики не будет» без даты: сегодня или завтра
    strong_add: bool     # «поставили/добавили/назначили», а не просто «будет»


_TEACHER_TALK = re.compile(
    r"\b(?:будет|будут|будет\s+у\s+нас|будут\s+у\s+нас)\s+(?:вести|вест\w*|читать|преподавать|принимать|вела|вел)\b"
    r"|\b(?:ведет|вел|вела|вели|ведут|читает|преподает|принимает)\b")
_NEGATED_CHANGE = re.compile(
    r"\bне\s+(?:перенес\w*|отмен\w*|сняли|убрали|поменял\w*|переставил\w*|перевел\w*|изменил\w*|поставил\w*|добавил\w*)")
_CANCEL = re.compile(r"\b(?:не будет|не состоится|отмен\w*|не провод\w*|снял\w*|убрал\w*)\b")
_STRONG = re.compile(
    r"\b(?:перенес\w*|перенос|перевел\w*|переместил\w*|переставил\w*|поменял\w*|сменил\w*|"
    r"замен\w*|вместо|добав\w*|постав\w*|назнач\w*|появ\w*|теперь|начнется|начинается)\b")
_STRONG_ADD = re.compile(r"\b(?:добав\w*|постав\w*|назнач\w*|появ\w*)\b")
_WEAK = re.compile(r"\b(?:будет|будут|проходит|проходить|проводится)\b")
_ROOM = re.compile(r"\b(?:аудитор\w*|ауд\.|кабинет\w*|каб\.|помещен\w*)|\bв\s+\d{2,4}(?![:.]\d)[а-яa-z]?\b")


def _strict_gate(text: str, today: date, catalog: list[tuple[str, str]], lessons: list[dict]) -> _Gate | None:
    from app.services import chat_signals

    raw = " ".join((text or "").split())
    if not chat_signals.is_statement(raw):
        return None
    low = raw.lower().replace("ё", "е")
    if _NEGATED_CHANGE.search(low):
        return None  # «физику не перенесли» — ничего не меняется
    cleaned = _TEACHER_TALK.sub(" ", raw.lower().replace("ё", "е"))
    cleaned = " ".join(cleaned.split())
    subject = _resolve_subject(cleaned, catalog)
    if not subject:
        return None
    explicit_day, _ = parse_when(cleaned, today)
    num = _lesson_number(re.findall(r"[а-яa-z0-9]+", cleaned))
    has_time = bool(_TIME_RE.search(cleaned))
    cancel, strong, weak = bool(_CANCEL.search(cleaned)), bool(_STRONG.search(cleaned)), bool(_WEAK.search(cleaned))
    room = bool(_ROOM.search(cleaned))

    if cancel:
        if explicit_day:
            return _Gate(cleaned, explicit_day, False)
        # «Физики не будет» без даты — про ближайший день, когда она стоит: сегодня или завтра
        for d in (today, today + timedelta(days=1)):
            if any(l.get("day") == tu.iso(d) and l.get("subject", "").casefold() == subject.casefold()
                   for l in lessons):
                return _Gate(cleaned, d, False)
        return None
    # Без даты «перенесли на 3 пару» — про ближайшее занятие по предмету на неделе.
    nearest = explicit_day or next(
        (d for d in (today + timedelta(days=i) for i in range(7))
         if any(l.get("day") == tu.iso(d) and l.get("subject", "").casefold() == subject.casefold()
                for l in lessons)),
        None)
    if room and (strong or weak):
        return _Gate(cleaned, nearest, False) if (explicit_day or strong) else None
    # TODO: «Маркшейдерию перенесли» без дня и пары сейчас молча пропускаем.
    # Если в чатах будут жаловаться — переспрашивать «на какой день?».
    if strong:
        return _Gate(cleaned, nearest, bool(_STRONG_ADD.search(cleaned))) if (explicit_day or num or has_time) else None
    if weak:
        # «Завтра будет математика четвёртой парой» — да; «завтра будет физика» — это напоминание, не изменение
        return _Gate(cleaned, nearest, False) if (num or has_time) else None
    return None


def _clarification_ok(text: str, gate: _Gate) -> bool:
    """Переспрашиваем, только когда изменение очевидно, а неясна одна деталь."""
    noise = ("Уточните дату", "занятий нет", "уже указана", "уже стоит", "Не нашёл в расписании начало",
             "Не понял, какой предмет", "Не нашёл подходящую пару", "Не нашёл пару")
    if any(x in text for x in noise):
        return False
    if text.startswith("На какую пару поставить") and not gate.strong_add:
        return False
    return True


def _parse_group_change(text: str, today: date, catalog: list[tuple[str, str]],
                        lessons: list[dict], day_override: date | None = None) -> tuple[ChangeDraft | None, str | None]:
    raw = (text or "").strip()
    low = raw.lower().replace("ё", "е")
    if not raw or "?" in raw or re.search(
        r"\b(если бы|может быть|а вдруг|кто знает|будет ли|будут ли|есть ли|когда|какая|какой|сколько)\b",
        low,
    ):
        return None, None

    room_marker = bool(re.search(r"\b(?:аудитор\w*|ауд\.|кабинет\w*|каб\.|помещен\w*)", low)) or bool(re.search(r"\bв\s+\d{2,4}(?![:.]\d)[а-яa-z]?\b", low))
    change_verb = bool(re.search(r"\b(будет|будут|проходит|проходить|проводится|перенес\w*|перевел\w*|переместил\w*|смен\w*|измен\w*|поменя\w*|теперь|вместо|переставил\w*)\b", low))
    room_change = room_marker and change_verb
    cancel = bool(re.search(r"\b(не будет|не состоится|отмен\w*|не провод\w*|снял\w*|убрал\w*)\b", low))
    add = bool(re.search(r"\b(будет|будут|добав\w*|постав\w*|перенес\w*|перевел\w*|переместил\w*|переставил\w*|перенос|замен\w*|начнется|начинается|появ\w*|назнач\w*|сменил\w*|поменял\w*)\b", low))
    if not cancel and not add and not room_change:
        return None, None

    # Изменения распознаём только когда в сообщении явно назван предмет из
    # расписания. Это защищает групповой чат от реакции на обычные разговоры
    # («будет», «перенесли» и т. п.). _resolve_subject учитывает и сокращения
    # из каталога предметов.
    subject = _resolve_subject(raw, catalog)
    if not subject:
        return None, None

    day = day_override or parse_when(raw, today)[0] or today
    day_iso = tu.iso(day)
    day_lessons = [lesson for lesson in lessons if lesson.get("day") == day_iso]
    num = _lesson_number(re.findall(r"[а-яa-z0-9]+", low))
    tm = _TIME_RE.search(low)
    start = f"{int(tm.group(1)):02d}:{tm.group(2)}" if tm else ""
    move_verb = bool(re.search(r"\b(перенес\w*|перевел\w*|переместил\w*|переставил\w*|поменял\w*|сменил\w*)\b", low))

    if room_change:
        # Числа этажей и аудиторий не являются номером пары.
        room_num = num if re.search(r"\b(?:пар\w*|заняти\w*)\b", low) else None
        room_match = re.search(r"\b(?:аудитор\w*|ауд\.|кабинет\w*|каб\.|помещен\w*)\s*(?:№\s*)?(\d+[а-яa-z]?)\b|\bв\s+(?:(?:аудитор\w*|ауд\.|кабинет\w*|каб\.)\s*)?(\d+[а-яa-z]?)\b", low)
        room = next((g for g in room_match.groups() if g), "") if room_match else ""
        if not room:
            return None, "Понял, что меняется аудитория. Укажите её номер, например: «в 310 аудитории»."
        matches = [lesson for lesson in day_lessons if lesson.get("subject", "").casefold() == subject.casefold() and (room_num is None or int(lesson["num"]) == room_num) and (not start or lesson.get("start_t") == start)]
        if len(matches) != 1:
            if not matches:
                return None, f"Не нашёл пару «{subject}» на {tu.fmt_date(day)}. Уточните дату или номер пары."
            return None, f"У «{subject}» на {tu.fmt_date(day)} несколько пар. Уточните номер пары."
        lesson = matches[0]
        if str(lesson.get("room") or "").casefold() == room.casefold():
            return None, f"У «{subject}» уже указана аудитория {room}."
        return ChangeDraft("room", day_iso, int(lesson["num"]), lesson["subject"], lesson["start_t"], lesson["end_t"], room), None

    if cancel:
        if subject:
            matches = [
                lesson for lesson in day_lessons
                if lesson.get("subject", "").casefold() == subject.casefold()
                and (num is None or int(lesson["num"]) == num)
                and (not start or lesson.get("start_t") == start)
            ]
        elif num is not None:
            matches = [
                lesson for lesson in day_lessons
                if int(lesson["num"]) == num and (not start or lesson.get("start_t") == start)
            ]
        elif start:
            matches = [lesson for lesson in day_lessons if lesson.get("start_t") == start]
        else:
            matches = day_lessons if len(day_lessons) == 1 else []

        if len(matches) != 1:
            if not day_lessons:
                return None, f"На {tu.fmt_date(day)} в расписании группы занятий нет. Уточните дату."
            if not subject and num is None and not start:
                return None, "Какую именно пару отменяют? Укажите предмет, номер пары или время."
            if not matches:
                return None, f"Не нашёл подходящую пару на {tu.fmt_date(day)}. Уточните предмет или номер пары."
            return None, f"На {tu.fmt_date(day)} подходит несколько пар. Уточните номер пары или предмет."
        lesson = matches[0]
        return ChangeDraft(
            "cancel", day_iso, int(lesson["num"]), lesson["subject"],
            lesson["start_t"], lesson["end_t"],
        ), None

    if not subject:
        return None, "Не понял, какой предмет добавляют или переносят. Напишите название предмета."
    subject_lessons = [
        lesson for lesson in day_lessons
        if lesson.get("subject", "").casefold() == subject.casefold()
    ]
    if move_verb and num is None and not start:
        return None, f"На какую пару перенесли «{subject}» {tu.fmt_date(day)}? Напишите номер пары или время начала."

    # Время начала должно совпасть с парой из сетки группы, конец берём оттуда же.
    if start:
        slots = [lesson for lesson in lessons if lesson.get("start_t") == start]
        if not slots:
            return None, f"Не нашёл в расписании начало пары в {start}. Уточните номер пары."
        slot_nums = {int(lesson["num"]) for lesson in slots}
        if len(slot_nums) != 1:
            return None, f"Время {start} соответствует нескольким вариантам. Уточните номер пары."
        num = next(iter(slot_nums))
    if num is None and len(subject_lessons) == 1:
        num = int(subject_lessons[0]["num"])
    if num is None:
        return None, f"На какую пару поставить «{subject}» {tu.fmt_date(day)}? Напишите номер пары или время начала."
    templates = [lesson for lesson in lessons if int(lesson["num"]) == num]
    if start:
        templates = [lesson for lesson in templates if lesson.get("start_t") == start]
    if not templates:
        return None, f"Не нашёл время для пары №{num}. Уточните время начала или номер пары."
    template = templates[0]
    if subject_lessons and any(int(lesson["num"]) == num for lesson in subject_lessons):
        return None, f"«{subject}» уже стоит {tu.fmt_date(day)} {template['start_t']}–{template['end_t']}."
    if len(subject_lessons) > 1:
        return None, f"У «{subject}» {tu.fmt_date(day)} несколько пар. Уточните номер пары; расписание пока не менял."
    action = "move" if subject_lessons else "add"
    return ChangeDraft(action, day_iso, num, subject, template["start_t"], template["end_t"]), None
