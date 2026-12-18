"""Понимание вопросов обычным текстом (правила и словари, без внешних сервисов)."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from datetime import date, timedelta

MONTHS = [("январ", 1), ("феврал", 2), ("март", 3), ("апрел", 4), ("мая", 5), ("май", 5), ("июн", 6),
          ("июл", 7), ("август", 8), ("сентябр", 9), ("октябр", 10), ("ноябр", 11), ("декабр", 12)]
_MONTH_RE = r"(?:январ\w*|феврал\w*|март\w*|апрел\w*|ма[яй]|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)"
_NUMDATE_RE = re.compile(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b")
_DAYMONTH_RE = re.compile(rf"\b(\d{{1,2}})\s+({_MONTH_RE})")
WEEKDAY_ABBR = {"пн": 0, "вт": 1, "ср": 2, "чт": 3, "пт": 4, "сб": 5, "вс": 6}
WEEKDAY_STEMS = [("понедельник", 0), ("вторник", 1), ("сред", 2), ("четверг", 3), ("пятниц", 4),
                 ("суббот", 5), ("воскресень", 6)]
ORDINALS = [("перв", 1), ("втор", 2), ("трет", 3), ("четверт", 4), ("пят", 5), ("шест", 6), ("седьм", 7), ("восьм", 8)]
STOP = {"по", "на", "в", "и", "у", "с", "к", "о", "об", "а", "что", "как", "это", "нас", "нам", "мне", "мы"}


# Частые опечатки и разговорные формы. Правим только то, что однозначно:
# «распиание» никто не напишет, имея в виду что-то другое.
_TYPOS = {
    "распиание": "расписание", "расписане": "расписание", "расписаие": "расписание", "раписание": "расписание",
    "рассписание": "расписание", "распесание": "расписание", "расписани": "расписание", "расп": "расписание",
    "пари": "пары", "парры": "пары",
    "чо": "что", "че": "что", "шо": "что", "чего": "что",
    "щас": "сейчас", "счас": "сейчас", "ща": "сейчас",
    "седня": "сегодня", "сёдня": "сегодня", "сегодн": "сегодня", "завра": "завтра", "зафтра": "завтра",
    "ауд": "аудитория",
}


def _fix_word(w: str) -> str:
    if w in _TYPOS:
        return _TYPOS[w]
    # «распсание», «расписанние» и прочие промахи по клавишам
    if 7 <= len(w) <= 13 and w.startswith("ра") and not w.startswith("расписан") and difflib.SequenceMatcher(None, w, "расписание").ratio() >= 0.82:
        return "расписание"
    return w


def norm(text: str) -> str:
    t = (text or "").lower().replace("ё", "е")
    t = re.sub(r"[^\w\s./:\-]", " ", t)
    return " ".join(_fix_word(w) for w in t.split())


def _tokens(t: str) -> list[str]:
    return re.findall(r"[а-яa-z0-9]+(?:[./][0-9]+)*", t)


@dataclass
class Intent:
    name: str
    day: date | None = None
    num: int | None = None
    subject: str | None = None
    week_shift: int | None = None  # 0 - эта неделя, 1 - следующая (если спрашивали про неделю)
    explicit_day: bool = False
    teacher: str | None = None     # запрос преподавателя: «крылов» или «крылов аа»
    lesson_kind: str | None = None  # тип занятия: лекция, практика, семинар или лабораторная


def _resolve_numdate(m: re.Match, today: date) -> date | None:
    d, mo = int(m.group(1)), int(m.group(2))
    y = m.group(3)
    try:
        if y:
            yy = int(y)
            if yy < 100:
                yy += 2000
            return date(yy, mo, d)
        cand = date(today.year, mo, d)
        if cand < today - timedelta(days=60):
            cand = date(today.year + 1, mo, d)
        return cand
    except ValueError:
        return None


def parse_when(text: str, today: date) -> tuple[date | None, int | None]:
    """Возвращает (день, сдвиг недели). Сдвиг задан, если в тексте есть слово «неделя»."""
    t = norm(text)
    toks = _tokens(t)
    week_shift: int | None = None
    if any(tok.startswith("недел") for tok in toks):
        week_shift = 1 if any(tok.startswith(("след", "будущ")) for tok in toks) else 0
    day: date | None = None
    if "послезавтра" in toks or "после завтра" in t:
        day = today + timedelta(days=2)
    elif "позавчера" in toks:
        day = today - timedelta(days=2)
    elif "завтра" in toks or "завтрашн" in t:
        day = today + timedelta(days=1)
    elif "вчера" in toks:
        day = today - timedelta(days=1)
    elif any(x in toks for x in ("сегодня", "седня", "сегодняшн", "щас")) or "сегодняшн" in t:
        day = today
    if day is None:
        m = re.search(r"\bчерез\s+(\d{1,2})\s+(?:дн|день|дня)", t)
        if m:
            day = today + timedelta(days=int(m.group(1)))
        elif re.search(r"\bчерез\s+недел", t):
            day = today + timedelta(days=7)
    if day is None:
        m2 = _DAYMONTH_RE.search(t)
        if m2:
            mo = next((n for stem, n in MONTHS if m2.group(2).startswith(stem)), None)
            if mo:
                try:
                    cand = date(today.year, mo, int(m2.group(1)))
                    if cand < today - timedelta(days=60):
                        cand = date(today.year + 1, mo, int(m2.group(1)))
                    day = cand
                except ValueError:
                    pass
    if day is None:
        m3 = _NUMDATE_RE.search(t)
        if m3:
            day = _resolve_numdate(m3, today)
    if day is None:
        wd = None
        for tok in toks:
            if tok in WEEKDAY_ABBR:
                wd = WEEKDAY_ABBR[tok]
                break
            hit = next((n for stem, n in WEEKDAY_STEMS if tok.startswith(stem)), None)
            if hit is not None:
                wd = hit
                break
        if wd is not None:
            delta = (wd - today.weekday()) % 7
            if delta == 0:
                delta = 7
            day = today + timedelta(days=delta)
            if any(tok.startswith("след") for tok in toks) and week_shift is None:
                day += timedelta(days=7)
    return day, week_shift


def _lesson_number(toks: list[str]) -> int | None:
    def pairish(i: int) -> bool:
        return any(re.fullmatch(r"пар(а|ы|е|у|ой|ам|ах)?", toks[j]) for j in range(max(0, i - 2), min(len(toks), i + 3)))

    for i, tok in enumerate(toks):
        m = re.fullmatch(r"(\d)(?:-?(?:я|ая|ой|ую|ей|е))?", tok)
        if m and pairish(i) and 1 <= int(m.group(1)) <= 9:
            return int(m.group(1))
        for stem, n in ORDINALS:
            if tok.startswith(stem) and len(tok) <= len(stem) + 4 and pairish(i):
                return n
    return None


def _same_stem(a: str, t: str) -> bool:
    if a == t:
        return True
    if len(a) < 3 or len(t) < 3:
        return False
    cp = 0
    for x, y in zip(a, t):
        if x != y:
            break
        cp += 1
    if len(a) <= 4:
        if cp >= len(a) and len(t) <= len(a) + 3:
            return True
        # короткие разговорные названия склоняются: «инфа» → «инфу», «по инфе»
        return len(a) == 4 and a[-1] in "аяо" and cp == 3 and len(t) <= 5 and t[3] in "аяоуеиыю"
    if cp >= 5 or (cp >= 4 and cp >= len(a) - 2):
        return True
    return len(a) >= 6 and len(t) >= 6 and difflib.SequenceMatcher(None, a, t).ratio() >= 0.86


def find_subject(text: str, catalog: list[tuple[str, str]]) -> str | None:
    """catalog: [(alias, subject)], где alias - как пишут люди, subject - официальное название."""
    toks = [x for x in _tokens(norm(text)) if x not in STOP]
    if not toks:
        return None
    best: tuple[float, int, str] | None = None
    for alias, subject in catalog:
        a_toks = [x for x in _tokens(norm(alias)) if x not in STOP and len(x) >= 2]
        if not a_toks:
            continue
        matched = sum(1 for a in a_toks if any(_same_stem(a, t) for t in toks))
        score = matched / len(a_toks)
        need = 1.0 if len(a_toks) <= 2 else 0.6
        if score >= need:
            key = (score, sum(len(a) for a in a_toks), subject)
            if best is None or key[:2] > best[:2]:
                best = key
    return best[2] if best else None


_NOT_SURNAMES = {"пара", "пары", "завтра", "сегодня", "какая", "какие", "когда", "где", "найти", "кабинет", "кафедра"}
_TEACHER_TRIGGERS = ("где", "найти", "найду", "искать", "ищу", "сидит", "находится", "кабинет", "каб", "аудитория", "аудитории",
                     "кафедра", "кафедре", "подразделение", "принимает", "прием", "приём", "контакты", "кто", "когда",
                     "пара", "пары", "видели", "видел", "препод", "преподаватель", "преподавателя", "лектор", "сейчас", "щас", "ведет", "ведёт")


def extract_teacher(text: str, known: set[str] | None) -> str | None:
    """Находит в тексте фамилию преподавателя из справочника (с учётом падежа) и инициалы после неё."""
    if not known:
        return None
    from app.services.names import surname_close

    raw = re.findall(r"[А-ЯЁ]\.\s?[А-ЯЁ]?\.?|[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)?", text or "")
    for i, tok in enumerate(raw):
        t = tok.lower().replace("ё", "е")
        if len(t) < 4 or t in _NOT_SURNAMES or "." in t:
            continue
        canon = t if t in known else next((k for k in sorted(known) if surname_close(t, k)), None)
        if canon is None:
            continue
        t = canon
        initials = ""
        if i + 1 < len(raw) and "." in raw[i + 1]:
            initials = re.sub(r"[^А-Яа-яЁё]", "", raw[i + 1]).lower()
        return f"{t} {initials}".strip()
    return None


_QUESTION_WORDS = {"какая", "какие", "какой", "какое", "когда", "где", "кто", "сколько", "куда", "будет", "будут", "есть",
                   "во", "почему", "зачем", "скажите", "подскажите", "подскажи", "скажи", "что", "чо", "че", "ли", "как"}


def looks_like_question(text: str) -> bool:
    t = norm(text)
    toks = _tokens(t)
    if "?" in (text or ""):
        return True
    return bool(toks) and (toks[0] in _QUESTION_WORDS or "ли" in toks or toks[-1] in ("будет", "будут", "есть"))


def _has(t: str, *subs: str) -> bool:
    return any(s in t for s in subs)


def _before(toks: list[str], first: tuple[str, ...], second: tuple[str, ...]) -> bool:
    """Есть слово из first, а после него (не обязательно рядом) слово, начинающееся с одного из second."""
    for i, tok in enumerate(toks):
        if tok in first:
            if any(x.startswith(second) for x in toks[i + 1:]):
                return True
    return False


_PAR_RE = re.compile(r"\bпар(а|ы|е|у|ой|ам|ах)?\b")



_OBSERVED_HW_MARKER = re.compile(
    r"\b(?:дз|д/з|домашк\w*|домашнее\s+задание|задали|задание|на\s+дом|к\s+следующ\w+\s+пар\w+)\b",
    re.I,
)


def parse_observed_hw(text: str, catalog: list[tuple[str, str]], today: date,
                      strict: bool = False) -> HwPhrase | None:
    """Распознаёт задание из сообщения группы только при явном маркере домашней работы.

    strict — режим для живого чата: задание записываем, только если сообщение
    им и начинается («Дз по экологии: …», «По физике задали …»). Пересказы,
    вопросы, догадки и «ничего не задали» пропускаем."""
    if strict and not _strict_hw_message(text, catalog):
        return None
    phrase = _parse_observed_hw(text, catalog, today)
    if phrase and strict and not _strict_hw_body(phrase.text):
        return None
    return phrase


# Что может стоять перед «задали/дз» в сообщении-задании: обращение к группе,
# «на завтра», «по физике», «препод». Всё остальное — уже рассказ или болтовня.
_HW_LEAD_WORDS = {
    "ребят", "ребята", "ребятки", "ребзя", "народ", "всем", "все", "внимание", "кстати", "итак",
    "так", "короче", "напоминаю", "напоминание", "ну", "и", "а", "еще", "вот", "срочно", "важно",
    "пацаны", "девочки", "девчонки", "друзья", "коллеги", "группа", "люди", "upd", "апд", "привет",
    "сегодня", "завтра", "послезавтра", "на", "к", "до", "по", "нам", "нас", "у", "в", "из",
    "следующую", "следующей", "следующий", "следующему", "пару", "паре", "занятие", "занятию",
    "неделю", "семинар", "семинару", "практику", "практике", "лекцию", "лекции", "лабу", "лабе",
    "препод", "преподаватель", "преподша", "лектор", "практик", "тоже", "также", "опять", "снова",
    "понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "пн", "вт", "ср", "чт", "пт", "сб",
}
# Имя преподавателя перед «задал(а)» пропускаем, но не обычные слова с большой буквы
_HW_NOT_NAMES = {
    "это", "он", "она", "оно", "они", "мы", "я", "вы", "ты", "тут", "там", "его", "ее", "их",
    "который", "которая", "которые", "когда", "если", "потом", "сейчас", "уже", "все", "мне",
    "нам", "вам", "тебе", "сам", "сама", "типа", "блин", "кароче", "короче", "сегодня", "завтра",
}
# TODO: «Иванов задал параграф 5» (без «дз» и «задали») обычный разбор пока не ловит —
# имя здесь разрешено, но до разбора такое сообщение не доходит. Пока не просили.
_HW_VERB_MARKER = re.compile(r"\b(?:задал|задала|задали)\b", re.I)
_HW_NEGATION = re.compile(
    r"\b(?:ничего|нечего)\b|\bне\s+(?:задал\w*|задавал\w*|будет|было|дали)\b"
    r"|\b(?:дз|домашки|домашнего задания|задания)\s+(?:нет|не будет|не задали|не дали)\b"
    r"|\bбез\s+(?:дз|домашки|домашнего)\b", re.I)
_HW_REQUEST = {"скиньте", "скинь", "киньте", "кинь", "пришлите", "пришли", "перешлите", "перешли",
               "дайте", "дай", "покажите", "покажи", "сфоткайте", "сфоткай", "сфотайте", "напишите"}
_HW_DONE_VERBS = {"сдал", "сдала", "сдали", "сделал", "сделала", "сделали", "решил", "решила", "решили",
                  "написал", "написала", "отправил", "отправила", "скинул", "скинула", "скинули",
                  "загрузил", "загрузила", "проверил", "проверила", "проверили", "забыл", "забыла",
                  "забыли", "не", "уже", "списал", "списала"}
_HW_VAGUE = {"столько", "много", "кучу", "куча", "дофига", "дохрена", "тонну", "ерунду", "фигню",
             "что", "то", "чего", "какую", "какое", "всякое", "мало", "немного", "норм", "нормально",
             "жесть", "капец", "овер", "опять", "снова", "тоже", "также", "всего", "всякого",
             "разного", "кое", "чтото", "нечто", "есть", "нет", "было", "будет", "будут", "полно", "уйму", "тьму", "вагон", "гору"}


def _strict_hw_message(text: str, catalog: list[tuple[str, str]]) -> bool:
    from app.services import chat_signals

    raw = " ".join((text or "").split())
    if not raw or not chat_signals.is_statement(raw) or _HW_NEGATION.search(raw.lower().replace("ё", "е")):
        return False
    marker = _OBSERVED_HW_MARKER.search(raw) or _HW_VERB_MARKER.search(raw)
    if not marker:
        return False
    lower = raw.lower().replace("ё", "е")
    if any(w in _HW_REQUEST for w in chat_signals.words(lower)):
        return False
    alias_tokens = {t for alias, _ in catalog for t in _tokens(norm(alias)) if t not in STOP and len(t) >= 3}
    names = 0
    for word in re.findall(r"[A-Za-zА-Яа-яЁё0-9./-]+", raw[:marker.start()]):
        w = word.lower().replace("ё", "е").strip("./-")
        if not w or w in _HW_LEAD_WORDS or re.fullmatch(r"\d{1,2}([./]\d{1,2}([./]\d{2,4})?)?", w):
            continue
        if any(_same_stem(a, w) for a in alias_tokens):
            continue  # «по физике», «по матану»
        # «Иванова задала…», «Пётр Сергеевич задал…» — до двух слов имени
        if (_HW_VERB_MARKER.match(raw, marker.start()) and word[:1].isupper()
                and w not in _HW_NOT_NAMES and len(w) >= 3 and names < 2):
            names += 1
            continue
        return False
    return True


def _strict_hw_body(body: str) -> bool:
    from app.services import chat_signals

    toks = [t for t in chat_signals.words(body) if t not in STOP]
    if not toks:
        return False
    if toks[0] in _HW_DONE_VERBS or toks[0] in {"кто", "когда", "где", "сколько", "ли"}:
        return False  # «задание сдал», «задали кто-нибудь…»
    if all(t in _HW_VAGUE for t in toks):
        return False  # «задали столько…», «дз жесть»
    return True


def _parse_observed_hw(text: str, catalog: list[tuple[str, str]], today: date) -> HwPhrase | None:
    raw = " ".join((text or "").split())
    if len(raw) < 8 or len(raw) > 1000 or "?" in raw or not _OBSERVED_HW_MARKER.search(raw):
        return None
    parsed = parse_hw_phrase(raw, catalog, today)
    if parsed:
        return parsed
    subject = find_subject(raw, catalog)
    if not subject:
        return None
    marker = _OBSERVED_HW_MARKER.search(raw)
    assert marker is not None
    body = raw[marker.end():].strip(" :,-–—")
    due: date | None = None
    due_match = _DUE_RE.search(raw.lower().replace("ё", "е"))
    if due_match:
        due, _ = parse_when(due_match.group(0), today)
        body = re.sub(re.escape(due_match.group(0)), " ", body, flags=re.I)
    for alias, canonical in catalog:
        if canonical != subject:
            continue
        alias_text = alias.strip()
        if len(alias_text) >= 2:
            body = re.sub(r"(?<!\w)" + re.escape(alias_text) + r"(?!\w)", " ", body, flags=re.I)
    body = re.sub(r"\b(?:по|предмету|домашнее|задание|задали|дз|д/з|на|до|к)\b", " ", body, flags=re.I)
    body = " ".join(body.split()).strip(" :,-–—.;")
    if len(body) < 3 or not re.search(r"[A-Za-zА-Яа-яЁё0-9]", body):
        return None
    # Не принимаем одно лишь повторение названия предмета за содержание задания:
    # «домашнее задание по математике» — это ещё не само задание.
    alias_tokens = {
        token
        for alias, canonical in catalog if canonical == subject
        for token in _tokens(norm(alias)) if token not in STOP
    }
    meaningful = [
        token for token in _tokens(norm(body))
        if token not in STOP and not any(_same_stem(alias, token) for alias in alias_tokens)
    ]
    if not meaningful:
        return None
    return HwPhrase(subject=subject, text=body[:1000], due=due)


def detect_intent(text: str, today: date, catalog: list[tuple[str, str]] | None = None,
                  known_surnames: set[str] | None = None) -> Intent | None:
    t = norm(text)
    if not t:
        return None
    toks = _tokens(t)
    if not toks:
        return None
    catalog = catalog or []
    day, week_shift = parse_when(text, today)
    explicit = day is not None
    num = _lesson_number(toks)
    subject = find_subject(t, catalog) if catalog else None
    has_par = bool(_PAR_RE.search(t))
    lesson_kind = None
    if any(x.startswith("лекц") for x in toks):
        lesson_kind = "лекция"
    elif any(x.startswith("практик") for x in toks):
        lesson_kind = "практика"
    elif any(x.startswith("семинар") for x in toks):
        lesson_kind = "семинар"
    elif any(x.startswith(("лаборатор", "лаба")) for x in toks):
        lesson_kind = "лабораторная"
    elif any(x.startswith("контрольн") for x in toks):
        lesson_kind = "контрольная"
    elif any(x.startswith("коллоквиум") for x in toks):
        lesson_kind = "коллоквиум"
    elif any(x.startswith("консультац") for x in toks):
        lesson_kind = "консультация"
    elif has_par:
        lesson_kind = "пара"

    teacher_q = extract_teacher(text, known_surnames) if known_surnames else None

    def mk(name: str, **kw) -> Intent:
        return Intent(name=name, day=kw.get("day", day), num=kw.get("num", num), subject=subject,
                      week_shift=week_shift, explicit_day=explicit, teacher=teacher_q, lesson_kind=lesson_kind)

    if _has(t, "помощь", "что умеешь", "что ты умеешь", "команды", "как пользоваться") or "help" in toks:
        return mk("help")
    if any(x in toks for x in ("спасибо", "благодарю", "спс", "thanks", "сенкс")):
        return mk("thanks")
    if len(toks) <= 3 and any(x in toks for x in ("привет", "здравствуй", "здравствуйте", "хай", "добрый", "доброе", "приветик", "салют")):
        return mk("greet")
    if _has(t, "какая неделя", "какая сейчас неделя", "чет неделя", "четная", "нечетная", "четность") and "недел" in t:
        return mk("parity")
    if _has(t, "что изменилось", "какие изменения", "что поменялось", "что поменяли", "изменения в расписании",
             "изменения расписания", "что перенесли", "что отменили", "какие отмены", "что добавили",
             "что по изменениям", "были изменения", "есть изменения", "что нового в расписании",
             "поменялось расписание", "изменили расписание", "изменения на завтра", "что с расписанием",
             "обновилось ли расписание", "есть ли переносы", "были ли отмены", "что поменялось с парами",
             "какие пары изменили", "что нового по расписанию"):
        return mk("changes")
    if ((any(x.startswith("расписан") for x in toks) or (has_par and not subject))
            and any(x.startswith(("поменял", "изменил", "изменен", "обновил", "сдвинул", "отменил", "перенесл")) for x in toks)):
        return mk("changes")
    if subject and any(x.startswith("последн") for x in toks) and (has_par or lesson_kind):
        return mk("last_subject")
    if (has_par and "перед" in toks
            and any(x.startswith(("сесси", "зачет", "экзамен")) for x in toks)):
        return mk("last_subject")
    if any(x.startswith(("экзамен", "зачет", "сесси", "консультац")) for x in toks):
        return mk("exam")
    # Не принимаем любое слово «задача/задание» за вопрос о домашней работе:
    # в групповой переписке это часто обычное обсуждение проектов и дел.
    hw_question = any(x.startswith(("дз", "домашк", "домашн")) or x == "д/з" for x in toks)
    hw_question = hw_question or (_has(t, "на дом") and any(x in toks for x in ("что", "какое", "какие", "дали")))
    hw_question = hw_question or (
        any(x.startswith("задал") for x in toks)
        and any(x in toks for x in ("что", "какое", "какие", "когда"))
    )
    if hw_question:
        return mk("hw")
    if teacher_q and (
            any(x in _TEACHER_TRIGGERS or x.startswith(("препод", "лектор")) for x in toks)
            or (explicit and ("расписание" in toks or has_par or len(toks) <= 3) and not subject)
    ):
        return mk("find_teacher")
    if any(x.startswith("недел") for x in toks) and (has_par or "расписан" in t or "что" in toks or "какие" in toks
                                                        or week_shift is not None):
        return mk("week")
    if "кто" in toks and (subject or has_par or any(x.startswith(("вед", "чита", "препод", "лектор")) for x in toks)):
        return mk("teacher")
    if any(x.startswith(("аудитор", "кабинет")) or x in ("каб", "куда", "где") for x in toks) and (has_par or subject or num):
        return mk("room")
    starts = _before(toks, ("когда", "сколько", "скольки"), ("начин", "начал", "начнем", "начнутся", "начнется"))
    morning = _before(toks, ("сколько", "скольки", "когда"), ("встава", "выход", "универ", "вуз", "ехать", "приход"))
    if (_has(t, "первая пара", "первой пар", "первую пар", "к скольки", "ко скольки", "с какой пары", "к какой паре",
             "начало пар", "когда первая", "первая завтра", "к первой", "ко второй", "к третьей") or starts or morning
            or (num == 1 and has_par and not _has(t, "где", "аудитор", "кабинет", "кто"))):
        return mk("first", num=1)
    ends = _before(toks, ("когда", "сколько", "скольки"), ("заканчив", "кончаем", "кончают", "кончатся", "закончим",
                                                         "закончатся", "домой", "свободн", "освобожд"))
    if (_has(t, "последняя пара", "последней пар", "последнюю пар", "до скольки", "конец пар", "когда домой") or ends):
        return mk("last")
    next_words = any(x.startswith(("следующ", "дальше")) for x in toks) or _has(t, "после этой")
    if not subject and not explicit and (
            (has_par and next_words)
            or (_has(t, "сейчас") and any(x in toks for x in ("куда", "что", "какая", "какой")) and len(toks) <= 4)
            or (next_words and len(toks) <= 3 and any(x in toks for x in ("что", "какая", "какой", "какое")))):
        return mk("next")
    if _has(t, "следующая пара", "следующей пар", "следующую пар", "что дальше", "какая дальше", "что сейчас",
            "какая сейчас", "сейчас пара", "текущая пара", "какая щас", "что щас", "что потом", "какая пара сейчас",
            "что у нас сейчас", "что сейчас идет", "что идет") or (has_par and _has(t, "сейчас", "щас") and not explicit):
        return mk("next")
    # лекции, лабы и семинары — тоже «пары», когда спрашивают, будут ли они вообще
    has_lesson = has_par or any(x.startswith(("лекци", "лаб", "семинар", "практик")) for x in toks)
    # «сколько пар» — про количество, а «во сколько пара» — про время
    how_many = any(x in ("сколько", "скольки") and (i == 0 or toks[i - 1] not in ("во", "в", "к", "ко", "до", "со", "с"))
                   for i, x in enumerate(toks))
    asks_if = (how_many or any(x in toks for x in ("ли", "есть", "будет", "будут"))) and not any(
        x in toks for x in ("что", "какие", "какая", "какой", "где", "кто"))
    if has_lesson and asks_if and not subject:
        return mk("count")
    if _has(t, "сколько пар", "много пар", "есть ли пары", "есть пары", "выходной", "пары будут", "будут ли пары",
            "пар нет", "без пар", "учимся", "учебный день", "занятия будут", "будут занятия", "пары есть") or (
            has_par and ("ли" in toks or ("есть" in toks and "что" not in toks and "какие" not in toks))):
        return mk("count")
    if "кто" in toks and (subject or has_par or any(x.startswith(("вед", "чита", "препод", "лектор")) for x in toks)):
        return mk("teacher")
    if any(x.startswith(("препод", "лектор")) for x in toks) and ("какой" in toks or "кто" in toks):
        return mk("teacher")
    if any(x.startswith(("аудитор", "кабинет")) or x in ("каб", "куда", "где") for x in toks) and (has_par or subject or num):
        return mk("room")
    if subject and ("когда" in toks or _has(t, "во сколько", "в сколько", "со скольки")):
        return mk("when_subject")
    if subject and (explicit or any(x in toks for x in ("будет", "будут", "есть", "ли", "состоится", "состоятся", "отменили",
                                                       "отменена", "отменят", "перенесли", "перенесена", "идем", "идет", "нет"))):
        return mk("subject_day")
    if has_par or any(x.startswith(("расписан", "занят", "лекци", "семинар")) for x in toks):
        return mk("day")
    if explicit and any(x in toks for x in ("что", "какие", "какое")) and len(toks) <= 5:
        return mk("day")
    if explicit and any(x.startswith(("аудитор", "кабинет")) for x in toks):
        return mk("room")
    if explicit and not subject and _has(t, "во сколько", "в сколько", "на сколько", "ко скольки", "к скольки",
                                         "с какой", "к какой", "ко какой"):
        return mk("first", num=1)
    if explicit and any(x.startswith(("учебн", "выходн")) for x in toks):
        return mk("count")
    # уточнение в продолжение разговора: «а завтра?», «а в пятницу»
    if explicit and toks[0] in ("а", "ну", "и") and len(toks) <= 3:
        return mk("day")
    return None


# -------- быстрые задания одной фразой --------
_HW_PREFIX = re.compile(r"^\s*(?:дз|д/з|домашка|домашнее\s+задание|домашнее|задание|задали|задача)\s*[:,\-–—]?\s*(.*)$",
                        re.I | re.S)
_WD_FORMS = r"(?:понедельник\w*|вторник\w*|сред\w*|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*|пн|вт|ср|чт|пт|сб|вс)"
_DUE_RE = re.compile(
    rf"\b(?:до|к|на)\s+(?:сегодня|завтра|послезавтра|{_WD_FORMS}|\d{{1,2}}[./]\d{{1,2}}(?:[./]\d{{2,4}})?|\d{{1,2}}\s+{_MONTH_RE})",
    re.I)

DUE_RE = _DUE_RE


@dataclass
class HwPhrase:
    subject: str
    text: str
    due: date | None


def parse_hw_phrase(text: str, catalog: list[tuple[str, str]], today: date) -> HwPhrase | None:
    m = _HW_PREFIX.match(text or "")
    if not m:
        return None
    rest = m.group(1).strip()
    if not rest:
        return None
    rest_n = rest.lower().replace("ё", "е")
    due: date | None = None
    dm = _DUE_RE.search(rest_n)
    body = rest
    if dm:
        due, _ = parse_when(dm.group(0), today)
        body = (rest[:dm.start()] + " " + rest[dm.end():]).strip()
    subject = find_subject(body, catalog)
    if not subject:
        return None
    # убираем из начала упоминание предмета
    alias_tokens: set[str] = set()
    for alias, subj in catalog:
        if subj == subject:
            alias_tokens.update(x for x in _tokens(norm(alias)) if x not in STOP)
    words = body.split()
    i = 0
    while i < len(words) and i < 4:
        w = norm(words[i])
        if w in STOP or any(_same_stem(a, w) for a in alias_tokens):
            i += 1
        else:
            break
    body2 = " ".join(words[i:]).strip(" :,-–—")
    if len(body2) >= 3:
        body = body2
    meaningful = [x for x in _tokens(norm(body)) if x not in STOP
                  and x not in ("какое", "задали", "есть", "ли", "ну", "завтра", "сегодня", "послезавтра")
                  and not any(_same_stem(a, x) for a in alias_tokens)]
    if len(meaningful) < 2 and "?" in text or len(meaningful) < 1:
        return None
    if "?" in text and len(meaningful) < 3:
        return None
    return HwPhrase(subject=subject, text=body.strip(), due=due)
