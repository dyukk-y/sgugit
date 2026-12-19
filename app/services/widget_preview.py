"""Превью виджета на фото человека: бот показывает его сразу, как только фото пришло.

Раскладка — та же, что на телефоне (widgets/android/.../core/WidgetRenderer.java и
widgets/iphone/sgugit-widget.js): сверху состояние, время и крупно аудитория, снизу
предмет и вид занятия. Данные — настоящее расписание человека (widget.payload), поэтому
на превью его собственная ближайшая пара. Шрифт Roboto, как на Android.

Все размеры — в dp (как в Java), на картинку уходят умноженными на K.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app import timeutil as tu

ASSETS = Path(__file__).resolve().parent.parent / "assets"
FONTS = ASSETS / "fonts"
AVATAR = ASSETS / "bot-avatar.jpg"
HANDLE = "@SgugitScheduleBot"
BRAND, AV, AV_GAP = 10.5, 14, 4   # подпись бота: кегль, диаметр аватарки, отступ (dp)
K = 2.0  # пикселей в dp

REGULAR, MEDIUM, SEMIBOLD, BOLD, HEAVY = 400, 500, 600, 700, 800

# Палитра фото — как Palette.PHOTO: белый текст под затемнением.
INK = (255, 255, 255, 255)
INK2 = (255, 255, 255, 214)
INK3 = (255, 255, 255, 168)
ACCENT = (139, 232, 190, 255)
RED = (255, 160, 138, 255)
RULE = (255, 255, 255, 71)

WD = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
WD_ACC = ["в понедельник", "во вторник", "в среду", "в четверг", "в пятницу", "в субботу", "в воскресенье"]
MON = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
       "ноября", "декабря"]


@lru_cache(maxsize=8)
def _avatar(px: int) -> Image.Image | None:
    """Аватарка бота в круге, px×px; нет файла — подпись без картинки."""
    try:
        img = Image.open(AVATAR).convert("RGBA").resize((px * 4, px * 4), Image.LANCZOS)
    except OSError:
        return None
    mask = Image.new("L", img.size)
    ImageDraw.Draw(mask).ellipse((0, 0, img.width - 1, img.height - 1), fill=255)
    img.putalpha(mask)
    return img.resize((px, px), Image.LANCZOS)


@lru_cache(maxsize=64)
def _font(weight: int, px: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / f"Roboto-{weight}.ttf"), max(1, round(px)))


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def day_name(day: date, today: date) -> str:
    if day == today:
        return "сегодня"
    if day == today + timedelta(days=1):
        return "завтра"
    return WD_ACC[day.weekday()]


def day_title(day: date) -> str:
    return f"{cap(WD[day.weekday()])}, {day.day} {MON[day.month - 1]}"


def plural(n: int, one: str, few: str, many: str) -> str:
    a, b = n % 10, n % 100
    if a == 1 and b != 11:
        return f"{n} {one}"
    if 2 <= a <= 4 and not 12 <= b <= 14:
        return f"{n} {few}"
    return f"{n} {many}"


def kind_name(k: str) -> str:
    s = (k or "").lower().strip()
    for key, name in (("лекц", "лекция"), ("лаб", "лабораторная"), ("практ", "практика"), ("семин", "семинар")):
        if key in s:
            return name
    return s or "занятие"


@dataclass
class Lesson:
    day: date
    start: str
    end: str
    starts: datetime
    ends: datetime
    subject: str
    teacher: str
    room: str
    kind: str
    status: str
    note: str

    @property
    def cancelled(self) -> bool:
        return self.status == "cancelled"

    @property
    def changed(self) -> bool:
        return self.status in ("changed", "added")

    @property
    def title(self) -> str:
        return self.subject or "Занятие"


@dataclass
class Model:
    """Что показать сейчас — та же логика, что Model.java и buildModel() у iPhone."""
    now: datetime
    lessons: list[Lesson]
    today: date = field(init=False)
    state: str = field(init=False)
    current: Lesson | None = field(init=False)
    hero: Lesson | None = field(init=False)
    day: date = field(init=False)
    list: list[Lesson] = field(init=False)
    after: list[Lesson] = field(init=False)
    next_day: Lesson | None = field(init=False)

    def __post_init__(self) -> None:
        self.today = self.now.date()
        live = [x for x in self.lessons if not x.cancelled]
        cur = next((x for x in live if x.starts <= self.now < x.ends), None)
        nxt = next((x for x in live if x.starts > self.now), None)
        today_left = any(x.day == self.today and x.ends > self.now for x in live)
        self.day = self.today if today_left else nxt.day if nxt else self.today
        self.current, self.hero = cur, cur or nxt
        h = self.hero
        self.state = "empty" if h is None else "now" if h is cur else "next" if h.day == self.today else "later"
        self.list = [x for x in self.lessons if x.day == self.day]
        self.after = [x for x in live if h and x.day == h.day and x.starts >= h.ends]
        self.next_day = next((x for x in live if x.day > self.day), None)
        self.live = live


def _moment(raw: str) -> datetime:
    """Время из виджета (ISO, в UTC) — в часовом поясе университета."""
    at = datetime.fromisoformat(raw)
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(tu.tz())


def lessons_of(data: dict) -> list[Lesson]:
    out: list[Lesson] = []
    for d in data.get("days") or []:
        for raw in d.get("lessons") or []:
            try:
                out.append(Lesson(date.fromisoformat(d["date"]), raw.get("start", ""), raw.get("end", ""),
                                  _moment(raw["starts_at"]), _moment(raw["ends_at"]),
                                  raw.get("subject", ""), raw.get("teacher", ""), raw.get("room", ""),
                                  raw.get("kind", ""), raw.get("status", "ok"), raw.get("note", "")))
            except (KeyError, TypeError, ValueError):
                continue
    out.sort(key=lambda x: x.starts)
    return out


class Canvas:
    """Холст одного виджета: текст по базовой линии, размеры в dp."""

    def __init__(self, img: Image.Image):
        self.img = img
        self.d = ImageDraw.Draw(img)
        self.W, self.H = img.width / K, img.height / K

    def tw(self, s: str, size: float, weight: int) -> float:
        return _font(weight, size * K).getlength(s) / K

    def text(self, s: str, x: float, bl: float, size: float, weight: int, color: tuple) -> None:
        self.d.text((x * K, bl * K), s, font=_font(weight, size * K), fill=color, anchor="ls")

    def avatar(self, x: float, y: float, d: float) -> None:
        img = _avatar(round(d * K))
        if img is not None:
            self.img.alpha_composite(img, (round(x * K), round(y * K)))

    def right(self, s: str, r: float, bl: float, size: float, weight: int, color: tuple) -> None:
        self.text(s, r - self.tw(s, size, weight), bl, size, weight, color)

    def ellipsize(self, s: str, max_w: float, size: float, weight: int) -> str:
        if self.tw(s, size, weight) <= max_w:
            return s
        k = len(s)
        while k > 0 and self.tw(s[:k].strip() + "…", size, weight) > max_w:
            k -= 1
        return s[:k].strip() + "…"

    def one(self, s: str, x: float, bl: float, max_w: float, size: float, weight: int, color: tuple,
            min_scale: float = 0.85) -> None:
        sz = size
        while sz >= size * min_scale - 0.01:
            if self.tw(s, sz, weight) <= max_w:
                self.text(s, x, bl, sz, weight, color)
                return
            sz -= 0.5
        sz = size * min_scale
        self.text(self.ellipsize(s, max_w, sz, weight), x, bl, sz, weight, color)

    def wrap(self, s: str, max_w: float, size: float, weight: int, max_lines: int, min_scale: float) -> tuple[list[str], float]:
        words = " ".join(s.split()).split(" ")
        sz = size
        while sz >= size * min_scale - 0.01:
            lines, cur, ok = [], "", True
            for w in words:
                if self.tw(w, sz, weight) > max_w:
                    ok = False
                    break
                t = f"{cur} {w}".strip()
                if self.tw(t, sz, weight) <= max_w:
                    cur = t
                else:
                    lines.append(cur)
                    cur = w
            if ok:
                lines.append(cur)
                if len(lines) <= max_lines:
                    return lines, sz
            sz -= 0.5
        sz = size * min_scale
        lines, cur = [], ""
        for w in words:
            t = f"{cur} {w}".strip()
            if self.tw(t, sz, weight) <= max_w or not cur:
                cur = t
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        if len(lines) > max_lines:
            lines = lines[:max_lines - 1] + [self.ellipsize(" ".join(lines[max_lines - 1:]), max_w, sz, weight)]
        return [self.ellipsize(x, max_w, sz, weight) for x in lines], sz


def base(top: float, size: float) -> float:
    return top + size * 0.95


class Renderer:
    def __init__(self, c: Canvas, data: dict, now: datetime):
        self.c, self.data, self.now = c, data, now
        self.m = Model(now, lessons_of(data))

    # ── блоки ──
    def state_text(self) -> str:
        m = self.m
        return "Сейчас" if m.state == "now" else "Далее" if m.state == "next" else cap(day_name(m.hero.day, m.today))

    def state_color(self) -> tuple:
        return ACCENT if self.m.state == "now" else INK2 if self.m.state == "later" else INK

    def when(self) -> str:
        h = self.m.hero
        return f"до {h.end}" if self.m.state == "now" else f"в {h.start}"

    # ── подпись бота: аватарка и @имя, серым и мелко — как на телефоне ──
    def brand_w(self) -> float:
        return AV + AV_GAP + self.c.tw(HANDLE, BRAND, MEDIUM)

    def avatar_at(self, x: float, bl: float) -> None:
        self.c.avatar(x, bl - BRAND * 0.36 - AV / 2, AV)

    def brand(self, x: float, bl: float, max_w: float) -> None:
        self.avatar_at(x, bl)
        room = max_w - AV - AV_GAP
        if room >= self.c.tw(HANDLE, BRAND, MEDIUM) * 0.85:
            self.c.one(HANDLE, x + AV + AV_GAP, bl, room, BRAND, MEDIUM, INK3)

    def state_row(self, x: float, right: float, top: float, size: float) -> None:
        c, bl, st = self.c, base(top, size), self.state_text()
        c.text(st, x, bl, size, SEMIBOLD, self.state_color())
        t = f"{self.m.hero.start}–{self.m.hero.end}"
        room = right - x - c.tw(st, size, SEMIBOLD) - 8
        if c.tw(t, size, MEDIUM) > room:
            t = self.when()
        if c.tw(t, size, MEDIUM) <= room:
            c.right(t, right, bl, size, MEDIUM, INK2)

    def room_row(self, les: Lesson, x: float, right: float, top: float, size: float) -> float:
        c = self.c
        r = les.room or "—"
        color = RED if les.changed else INK if les.room else INK3
        bl = top + size * 0.86
        if r[0].isdigit():
            ls = max(11, size * 0.34)
            c.text("ауд.", x, bl, ls, SEMIBOLD, INK2)
            cx = x + c.tw("ауд.", ls, SEMIBOLD) + max(4, size * 0.12)
            c.one(r, cx, bl, right - cx, size, HEAVY, color, 0.6)
        else:
            c.one(r, x, bl, right - x, size * 0.66, BOLD, color, 0.6)
        return bl

    def meta(self, les: Lesson, teacher: bool) -> str:
        k = kind_name(les.kind)
        return f"{k}, {les.teacher}" if teacher and les.teacher else k

    def hero(self, x: float, right: float, meta_right: float, top: float, bottom: float, label: float,
             room: float, subj: float, max_lines: int, meta_size: float) -> None:
        c, h = self.c, self.m.hero
        self.state_row(x, right, top, label)
        bl = self.room_row(h, x, right, top + label * 1.25 + 5, room)
        meta_top = bottom - meta_size * 0.95
        avail = meta_top - 4 - (bl + room * 0.34)
        lines, sz = c.wrap(h.title, right - x, subj, BOLD, max(1, min(max_lines, int(avail / (subj * 1.16)))), 0.78)
        y = meta_top - 4 - len(lines) * sz * 1.16
        for ln in lines:
            c.text(ln, x, base(y, sz), sz, BOLD, INK)
            y += sz * 1.16
        c.one(self.meta(h, False), x, bottom, meta_right - x, meta_size, MEDIUM, INK2)

    def empty(self, small: bool, signed: bool = True) -> None:
        msg = self.data.get("message") if isinstance(self.data.get("message"), dict) else None
        title = str(msg.get("title") or "") if msg else "Пар нет"
        sub = str(msg.get("text") or "") if msg else "в ближайшие две недели"
        c, x = self.c, 14 if small else 16
        width = c.W - 2 * x
        t_size = 22 if small else 24
        lines, sz = c.wrap(title, width, 17 if msg else t_size, BOLD, 2, 0.8)
        sub_lines, ssz = c.wrap(sub, width, 12.5, MEDIUM, 3 if msg else 2, 0.85) if sub else ([], 12.5)
        height = len(lines) * sz * 1.2 + (6 + len(sub_lines) * ssz * 1.3 if sub_lines else 0)
        y = max(14, (c.H - height) / 2)
        for line in lines:
            c.text(line, x, base(y, sz), sz, BOLD, INK)
            y += sz * 1.2
        y += 6
        for line in sub_lines:
            c.text(line, x, base(y, ssz), ssz, MEDIUM, INK2)
            y += ssz * 1.3
        if msg or not signed:
            return
        if small:
            self.avatar_at(c.W - x - AV, c.H - 14)
        else:
            self.brand(x, c.H - 14, width)

    # ── размеры ──
    def small(self) -> None:
        c = self.c
        if self.m.hero is None:
            return self.empty(True)
        self.hero(14, c.W - 14, c.W - 14 - AV - 8, 14, c.H - 14, 12.5, 36, 14.5, 3, 11.5)
        self.avatar_at(c.W - 14 - AV, c.H - 14)   # тесно: только аватарка

    def medium(self) -> None:
        c, m = self.c, self.m
        x, right, top, bottom = 16, c.W - 16, 15, c.H - 14
        if m.hero is None:
            return self.empty(False)
        left_w = (right - x - 29) * 0.55
        self.hero(x, x + left_w, x + left_w, top, bottom, 12.5, 38, 15, 2, 11.5)
        rx = x + left_w + 14
        c.d.rectangle((rx * K, (top + 1) * K, rx * K + K - 1, bottom * K), fill=RULE)
        cx, cr = rx + 15, right
        list_bottom = bottom - 18
        rest = m.after
        head = ("Потом сегодня" if m.hero.day == m.today else f"Потом {day_name(m.hero.day, m.today)}") if rest else "Больше пар нет"
        y = top
        c.one(head, cx, base(y, 12.5), cr - cx, 12.5, SEMIBOLD, INK3)
        y += 12.5 * 1.25 + 7
        for les in rest[:3]:
            if y + 33 > list_bottom + 2:
                break
            bl = base(y, 13)
            c.text(les.start, cx, bl, 13, SEMIBOLD, INK)
            r = les.room or "—"
            rw = min(c.tw(r, 13, BOLD), (cr - cx) * 0.45)
            c.one(r, cr - rw, bl, rw, 13, BOLD, RED if les.changed else INK, 0.7)
            y += 17
            c.one(les.title, cx, base(y, 12), cr - cx, 12, REGULAR, INK2, 0.9)
            y += 24
        if not rest and m.next_day:
            nd = m.next_day
            c.one(f"{cap(day_name(nd.day, m.today))} с {nd.start}", cx, base(y, 13), cr - cx, 13, SEMIBOLD, INK, 0.8)
            y += 18
            lines, sz = c.wrap(nd.title, cr - cx, 12, REGULAR, 2, 0.85)
            for ln in lines:
                c.text(ln, cx, base(y, sz), sz, REGULAR, INK2)
                y += sz * 1.25
        self.brand(cx, bottom, cr - cx)

    def large(self) -> None:
        c, m, data = self.c, self.m, self.data
        x, right, bottom = 16, c.W - 16, c.H - 14
        if "message" in data:
            return self.empty(False)
        c.one(day_title(m.day if m.hero else m.today), x, base(16, 16), right - x, 16, BOLD, INK, 0.8)
        y = 16 + 21
        meta = data.get("group") or ""
        if data.get("parity"):
            meta = (f"{meta}, " if meta else "") + f"{data['parity']} неделя"
        # Подпись бота — справа во второй строке: дата остаётся во всю ширину.
        bw = self.brand_w()
        full = right - x - bw - 10 >= min(c.tw(meta, 12, MEDIUM), (right - x) * 0.4)
        if meta:
            c.one(meta, x, base(y, 12), right - x - (bw if full else AV) - 10, 12, MEDIUM, INK2)
        if full:
            self.brand(right - bw, base(y, 12), bw)
        else:
            self.avatar_at(right - AV, base(y, 12))
        y += 16
        if m.hero is None:
            return self.empty(False, signed=False)   # подпись уже во второй строке
        h = m.hero
        y += 14
        self.state_row(x, right, y, 13)
        y += 13 * 1.25 + 5
        bl = self.room_row(h, x, right, y, 46)
        y = bl + 46 * 0.3
        lines, sz = c.wrap(h.title, right - x, 19, BOLD, 2, 0.78)
        for ln in lines:
            c.text(ln, x, base(y, sz), sz, BOLD, INK)
            y += sz * 1.16
        y += 3
        c.one(self.meta(h, True), x, base(y, 12.5), right - x, 12.5, MEDIUM, INK2)
        y += 12.5 * 1.3 + 3
        if m.state == "now" or (m.state == "next" and (h.starts - self.now).total_seconds() < 3 * 3600):
            lab = "До конца пары" if m.state == "now" else "До начала"
            tb = base(y, 12.5)
            c.text(lab, x, tb, 12.5, MEDIUM, INK2)
            left = int(((h.ends if m.state == "now" else h.starts) - self.now).total_seconds())
            hh, mm, ss = left // 3600, left % 3600 // 60, left % 60
            timer = f"{hh}:{mm:02d}:{ss:02d}" if hh else f"{mm}:{ss:02d}"
            c.text(timer, x + c.tw(lab, 12.5, MEDIUM) + 5, tb, 12.5, BOLD, ACCENT if m.state == "now" else INK)
            y += 17
        if h.changed and h.note:
            c.one(f"Изменение: {h.note}", x, base(y, 12), right - x, 12, SEMIBOLD, RED)
            y += 16
        y += 8
        c.d.rectangle((x * K, y * K, right * K, y * K + K - 1), fill=RULE)
        y += 11
        foot_top = bottom - 12
        fit = max(0, int((foot_top - 10 - y + 6) / 24))
        n = min(len(m.list), fit)
        more = len(m.list) > n > 0
        if more:
            n -= 1
        for les in m.list[:n]:
            self.row(les, x, right, y)
            y += 24
        if more:
            c.text(f"ещё {plural(len(m.list) - n, 'пара', 'пары', 'пар')}", x + 11, base(y, 12), 12, MEDIUM, INK3)
        hw = f"Задания: {data['hw_pending']}" if data.get("hw_pending") else ""
        hw_w = c.tw(hw, 12, MEDIUM) + 10 if hw else 0
        if m.next_day:
            nd = m.next_day
            cnt = sum(1 for x2 in m.live if x2.day == nd.day)
            c.one(f"{cap(day_name(nd.day, m.today))} {plural(cnt, 'пара', 'пары', 'пар')} с {nd.start}",
                  x, bottom, right - x - hw_w, 12, MEDIUM, INK2)
        if hw:
            c.right(hw, right, bottom, 12, MEDIUM, INK2)

    def row(self, les: Lesson, x: float, right: float, top: float) -> None:
        c, m = self.c, self.m
        is_now = m.current is les
        dim = (not is_now and les.ends <= self.now) or les.cancelled
        bl = base(top, 13.5)
        if is_now:
            c.d.rounded_rectangle((x * K, (top + 1) * K, (x + 3) * K, (top + 16) * K), radius=1.5 * K, fill=ACCENT)
        tx = x + 11
        c.text(les.start, tx, bl, 13, SEMIBOLD, INK if is_now else INK3 if dim else INK2)
        room_w = 70 if les.cancelled else 54
        sx = tx + c.tw("00:00", 13, SEMIBOLD) + 12
        c.one(les.title, sx, bl, right - room_w - 8 - sx, 13.5, BOLD if is_now else MEDIUM, INK3 if dim else INK)
        if les.cancelled:
            c.right("отменена", right, bl, 12.5, MEDIUM, INK3)
            return
        r = les.room or "—"
        w = BOLD if is_now or les.changed else SEMIBOLD
        color = RED if les.changed else INK3 if dim else INK if is_now else INK2
        rw = min(c.tw(r, 13, w), room_w)
        c.one(r, right - rw, bl, room_w, 13, w, color, 0.7)


def _cover(photo: Image.Image, w: int, h: int) -> Image.Image:
    k = max(w / photo.width, h / photo.height)
    img = photo.resize((max(w, round(photo.width * k)), max(h, round(photo.height * k))), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def widget_image(photo: Image.Image, w_dp: float, h_dp: float, data: dict, now: datetime) -> Image.Image:
    """Один виджет: фото по центру, затемнение сверху вниз 34 → 60 %, расписание белым."""
    w, h = round(w_dp * K), round(h_dp * K)
    img = _cover(photo, w, h).convert("RGBA")
    shade = Image.new("RGBA", (w, h))
    sd = ImageDraw.Draw(shade)
    for y in range(h):
        sd.line((0, y, w, y), fill=(0, 0, 0, round(255 * (0.34 + 0.26 * y / h))))
    img = Image.alpha_composite(img, shade)
    layer = Image.new("RGBA", (w, h))
    now = (now if now.tzinfo else now.replace(tzinfo=tu.tz())).astimezone(tu.tz())
    r = Renderer(Canvas(layer), data, now)
    if w_dp < 250:
        r.small()
    elif h_dp < 230:
        r.medium()
    else:
        r.large()
    return Image.alpha_composite(img, layer)


def _rounded(img: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius=radius, fill=255)
    img.putalpha(mask)
    return img


def showcase(photo_jpeg: bytes, data: dict, now: datetime) -> bytes:
    """Картинка для бота: большой, средний и маленький виджеты на фото человека, на «обоях»."""
    photo = Image.open(io.BytesIO(photo_jpeg)).convert("RGB")
    W, H = 1488, 828
    # Обоями служит то же фото, размытое и притушенное: так виджеты видны, как на рабочем столе.
    wall = _cover(photo, W, H).filter(ImageFilter.GaussianBlur(30))
    wall = Image.blend(wall, Image.new("RGB", (W, H), (24, 26, 30)), 0.5).convert("RGBA")
    radius = round(22 * K)
    for x, y, w, h in ((48, 60, 338, 354), (764, 60, 338, 158), (764, 452, 158, 158)):
        wi = _rounded(widget_image(photo, w, h, data, now), radius)
        shadow = Image.new("RGBA", (wi.width + 80, wi.height + 80), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle((40, 48, wi.width + 40, wi.height + 48), radius=radius, fill=(0, 0, 0, 110))
        wall.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(16)), (x - 40, y - 40))
        wall.alpha_composite(wi, (x, y))
    out = io.BytesIO()
    wall.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()
