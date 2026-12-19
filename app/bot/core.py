"""Ядро логики бота: структуры экранов и контекст запроса. Не зависит от aiogram, поэтому тестируется."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from app import timeutil as tu
from app.config import Settings
from app.db.repo import Repo

ALL_PERMS = ("users", "schedule", "homework", "teachers", "broadcast", "stats")
PERM_LABELS = {"users": "Пользователи", "schedule": "Расписание",
               "homework": "Задания: статистика и ограничения", "teachers": "Рейтинг", "broadcast": "Рассылки", "stats": "Статистика"}
PAGE = 6


@dataclass
class Btn:
    text: str
    data: str | None = None
    url: str | None = None
    web_app_url: str | None = None
    # Оформление из Bot API 10.x. Старые клиенты просто не покажут цвет, а если
    # библиотека не знает поле — tg.to_markup тихо откатится к обычной кнопке.
    style: str | None = None      # "success" — зелёная, "danger" — красная, "primary" — синяя
    copy: str | None = None       # текст, который кнопка копирует в буфер обмена
    disabled: bool = False        # заголовки и пустые клетки календаря: нажатие ничего не делает


def ok_btn(text: str, data: str) -> Btn:
    return Btn(text, data, style="success")


def danger_btn(text: str, data: str) -> Btn:
    return Btn(text, data, style="danger")


def main_btn(text: str, data: str) -> Btn:
    return Btn(text, data, style="primary")


def label_btn(text: str) -> Btn:
    """Кнопка-подпись: календарные заголовки, «3/7» в листалке и т.п."""
    return Btn(text, "noop", disabled=True)


def month_row(first: date, prev_m: date, next_m: date, prev_data: str, next_data: str) -> list[Btn]:
    """Шапка календаря «‹ Сен · Окт 2026 · Ноя ›». Короткие названия месяцев нужны,
    чтобы ряд из трёх кнопок не развалился на телефоне в три строки (см. tg._mobile_rows)."""
    short = lambda d: tu.MONTHS_NOM[d.month - 1][:3]  # noqa: E731
    return [Btn(f"‹ {short(prev_m)}", prev_data), label_btn(f"{short(first)} {first.year}"),
            Btn(f"{short(next_m)} ›", next_data)]


Kb = list[list[Btn]]


@dataclass
class Screen:
    text: str
    kb: Kb | None = None
    # Telegram Rich Messages — основной формат всех экранов. Для отдельных
    # технических/совместимых сообщений можно явно передать rich=False.
    rich: bool = True
    html_content: bool = False  # исходный HTML длиннее того, что покажет Telegram
    photo_url: str | None = None  # фото с сайта вуза, если есть
    photo_path: str | None = None  # своё фото преподавателя из data/teacher_photos
    photo_bytes: bytes | None = None  # готовая картинка (JPEG), например превью виджета с фоном человека
    # Готовая разметка Rich Messages — когда экрану нужна своя структура (шаги, карточки).
    # Иначе её собирает rich_schedule из text; text в любом случае остаётся запасным видом.
    rich_html: str | None = None


@dataclass
class Out:
    screen: Screen | None = None
    toast: str | None = None
    alert: bool = False
    state: str | None = None
    state_data: dict | None = None
    clear_state: bool = False
    notify: list[tuple[int, Screen]] = field(default_factory=list)
    notify_media: list[tuple] = field(default_factory=list)  # (uid, file_id, тип, подпись)
    notify_timed: list[tuple[int, Screen, int]] = field(default_factory=list)  # (chat_id, экран, удалить через N сек)
    file: tuple[str, bytes, str | None] | None = None
    media: tuple[str, str, str | None, int | None] | None = None  # (file_id, photo/document/chat_photo, подпись, id задания)
    new_message: bool = False   # отправить отдельным сообщением, а не править экран
    broadcast_group: int | None = None  # служебное: массовая отправка


def b(text: str, data: str) -> Btn:
    return Btn(text, data)


def home_btn() -> Btn:
    return Btn("🏠 Меню", "m:home")


def nav(back: str | None = None) -> list[Btn]:
    # «Назад», который ведёт в то же главное меню, — просто лишняя кнопка
    row = []
    if back and back != "m:home":
        row.append(Btn("‹ Назад", back))
    row.append(home_btn())
    return row


def pager(prefix: str, page: int, total: int, size: int = PAGE) -> list[Btn]:
    pages = max(1, -(-total // size))
    if pages <= 1:
        return []
    row = []
    if page > 0:
        row.append(Btn("◀", f"{prefix}:{page - 1}"))
    row.append(label_btn(f"{page + 1}/{pages}"))
    if page < pages - 1:
        row.append(Btn("▶", f"{prefix}:{page + 1}"))
    return row


class Ctx:
    def __init__(self, repo: Repo, cfg: Settings, user: dict, now: datetime | None = None,
                 bot_username: str = "bot"):
        self.repo, self.cfg, self.user = repo, cfg, user
        self.now = now or tu.now_local()
        self.bot_username = bot_username
        self._group: dict | None = None
        self._group_loaded = False
        self.services: dict = {}

    @property
    def uid(self) -> int:
        return int(self.user["id"])

    @property
    def today(self) -> date:
        return self.now.date()

    @property
    def role(self) -> str:
        if self.uid == self.cfg.superadmin_id:
            return "super"
        return self.user.get("role") or "student"

    @property
    def is_admin(self) -> bool:
        return self.role in ("super", "admin")

    @property
    def is_super(self) -> bool:
        return self.role == "super"

    @property
    def can_rate(self) -> bool:
        """Раздел оценок преподавателей. Пока он не открыт для всех (rating_public),
        о нём знает только главный админ: у остальных нет ни кнопки, ни упоминаний."""
        if not self.repo.flag("rating_enabled"):
            return False
        return self.is_super or self.repo.flag("rating_public")

    @property
    def is_head(self) -> bool:
        """Совместимость со старыми обработчиками роли старосты.

        Роль старосты и её полномочия удалены. Старый вызов не должен
        ронять обработчик обновления или случайно выдавать привилегии.
        """
        return False

    @property
    def perms(self) -> set[str]:
        if self.is_super:
            return set(ALL_PERMS)
        if self.role == "admin":
            return {p for p in (self.user.get("admin_perms") or "").split(",") if p}
        return set()

    def can(self, perm: str) -> bool:
        return perm in self.perms

    @property
    def registered(self) -> bool:
        """Доступ к основному кабинету: группа студента или связанный профиль преподавателя.

        ФИО не является обязательным для расписания; подтверждённое ФИО проверяется
        отдельно в разделах, где оно действительно необходимо.
        """
        if self.is_admin:
            return True
        if self.role == "teacher":
            return bool(self.user.get("_teacher_registered"))
        return self.user.get("group_id") is not None

    @property
    def verified(self) -> bool:
        return self.user.get("fio_status") == "verified"

    async def group(self) -> dict | None:
        if not self._group_loaded:
            self._group = await self.repo.get_group(self.user.get("group_id"))
            self._group_loaded = True
        return self._group

    def parity_anchor(self) -> date | None:
        s = self.repo.setting("parity_anchor")
        try:
            return date.fromisoformat(s) if s else None
        except ValueError:
            return None

    def parity(self, d: date) -> str | None:
        return tu.week_parity(d, self.parity_anchor())


def md(text: str) -> str:
    return text


async def daily_quota(repo: Repo, prefix: str, uid: int, limit: int, today_iso: str) -> bool:
    """True, если лимит на сегодня ещё не исчерпан (и занимает одну попытку)."""
    for i in range(1, limit + 1):
        if await repo.first_time(f"{prefix}:{uid}:{today_iso}:{i}"):
            return True
    return False
