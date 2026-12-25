"""Доступ к данным. Все запросы совместимы и с SQLite, и с PostgreSQL."""
from __future__ import annotations

import base64
import binascii
import difflib
import hashlib
import json
import re
import secrets
import time
import zlib
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Iterable

from app.db.core import Database
from app.db.schema import SERIAL_TABLES, TABLES
from app.models import LessonRec
from app.services.fio import FioContext, fio_key, surname_keys
from app.services.names import name_parts, same_person, surname_close  # noqa: F401
from app.timeutil import hhmm_to_min, iso, now_ts, today as local_today, week_parity

DEFAULT_SETTINGS = {
    "rating_enabled": "1",       # показывать раздел «Преподаватели»
    "hw_show_author": "1",       # показывать автора задания (Иванов И.)
    "maintenance": "0",          # режим техработ
    "fio_need_known_surname": "1",  # автоподтверждение ФИО только для фамилий из словарей/справочника/подтверждённых
    "fio_auto_delay_min": "90",  # через сколько минут автопроверка может подтвердить ФИО
    "rate_cooldown_days": "0",   # 0: студент может изменить свою оценку в любое время
    "rate_only_own": "1",        # оценивать можно только своих преподавателей
    "min_votes": "5",            # сколько оценок нужно, чтобы показать среднюю
    "parity_anchor": "",         # любая дата нечётной недели, YYYY-MM-DD
    "hw_daily_limit": "10",      # лимит заданий в сутки от одного пользователя
    "sync_enabled": "1",
    "group_require_start": "0",  # в группе отвечать только тем, кто открыл бота в личке
    "notify_changes": "1",       # глобальный выключатель рассылки «изменения в расписании» (личка и чаты)
    # Выключатели обновления: всё новое можно вернуть к прежнему виду кнопкой в админке, без деплоя.
    "ui_tg_features": "1",       # цветные/неактивные кнопки, «Скопировать», ответы только одному в группе
    "ui_new_schedule": "1",      # новый вид пары, дня и недели
    "ui_new_menu": "1",          # компактное главное меню
    "ui_new_teacher": "1",       # новый кабинет преподавателя
    "consent_required": "1",     # спрашивать согласие на обработку данных при первом входе
    "ui_share": "1",             # кнопка «Поделиться расписанием» на экране недели
    "teacher_week_digest": "1",  # сводка преподавателю по понедельникам
    "group_strict_nlu": "1",     # в чатах группы реагировать только на утверждения, не на вопросы и догадки
    "ui_chat_panel": "1",        # новая панель настроек группового чата (разделы и выбор кнопками)
    "ui_widget": "1",            # «📱 Виджет на телефон» в настройках
    "rating_public": "0",        # оценки преподавателей видны всем (иначе — только главному админу)
}

USER_COLS = {"username", "tg_name", "group_id", "fio", "fio_status", "role", "admin_perms", "head_blocked", "hw_blocked", "banned",
             "bot_blocked", "subgroup", "n_enabled", "fio_submitted_at", "private_started", "n_evening", "n_evening_time", "n_before", "n_changes", "session_notify", "session_notify_days", "last_seen",
             "consent_at", "consent_ver"}
CHAT_COLS = {"title", "group_id", "smart_mode", "autodelete_min", "evening_on", "evening_time", "added_by", "active",
             "wait_min", "changes_on", "pin_on", "notifications_on", "cleanup_on", "private_questions"}

_LOOKALIKE = str.maketrans("abcehkmoptxyis", "авсенкмортхуис")


def canonical_group_name(name: str) -> str | None:
    """Нормализовать название группы, не завися от регистра и разделителей.

    Поддерживает одно- и многобуквенные коды (например, Э-22.1 и МД-22.1),
    латинские буквы-двойники и сокращённую запись подгруппы:
    «э221», «Э 22 1», «мд-221» -> каноническая форма.
    Не принимает произвольный текст, чтобы не привязывать пользователя к неверной группе.
    """
    s = (name or "").strip().lower().replace("ё", "е").translate(_LOOKALIKE).upper()
    # Между номером и подгруппой допустимы точка, дефис, пробел или отсутствие знака.
    match = re.fullmatch(r"\s*([А-Я]{1,4})\s*[-–—]?\s*(\d{2})(?:\s*[.\-–—]?\s*(\d))?\s*", s)
    if not match:
        return None
    letters, number, subgroup = match.groups()
    return f"{letters}-{number}" + (f".{subgroup}" if subgroup is not None else "")


def norm_group(name: str) -> str:
    canonical = canonical_group_name(name)
    if canonical:
        name = canonical
    s = (name or "").lower().replace("ё", "е").translate(_LOOKALIKE)
    return re.sub(r"[^0-9а-я]", "", s)


def teacher_key(name: str) -> str:
    s = (name or "").lower().replace("ё", "е").replace(".", " ")
    toks = s.split()
    i = len(toks)
    while i > 0 and len(toks[i - 1]) == 1:
        i -= 1
    if i < len(toks):
        toks = toks[:i] + ["".join(toks[i:])]
    return " ".join(toks)


def split_teachers(raw: str) -> list[str]:
    parts = re.split(r"[;,/\n]+", raw or "")
    return [" ".join(p.split()) for p in parts if p and p.strip()]


@dataclass
class ApplyResult:
    total: int = 0
    changes: dict[int, list[dict]] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    # Один и тот же при повторах, новый — для каждого нового обновления расписания.
    event_id: str = field(default_factory=lambda: str(time.time_ns()))


class Repo:
    def __init__(self, db: Database):
        self.db = db
        self._settings: dict[str, str] = {}
        self._catalog: tuple[float, list[tuple[str, str]]] | None = None
        self._known: tuple[float, set[str]] | None = None

    # ================= настройки =================
    async def load_settings(self) -> None:
        rows = await self.db.fetchall("SELECT k, v FROM settings")
        self._settings = {r["k"]: r["v"] for r in rows}

    def setting(self, key: str) -> str:
        return self._settings.get(key, DEFAULT_SETTINGS.get(key, ""))

    def flag(self, key: str) -> bool:
        return self.setting(key) == "1"

    def int_setting(self, key: str) -> int:
        try:
            return int(self.setting(key))
        except ValueError:
            return int(DEFAULT_SETTINGS.get(key, "0") or 0)

    async def set_setting(self, key: str, value: str, *, volatile: bool = False) -> None:
        # volatile — служебные отметки (время бэкапа и т.п.), ради них не стоит делать новый бэкап
        await self.db.execute(
            "INSERT INTO settings (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v = excluded.v", key, value,
            volatile=volatile)
        self._settings[key] = value

    async def get_meta(self, key: str) -> str | None:
        return await self.db.scalar("SELECT v FROM meta WHERE k = ?", key)

    async def set_meta(self, key: str, value: str) -> None:
        await self.db.execute(
            "INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v = excluded.v", key, value)

    # ================= пользователи =================
    async def get_user(self, uid: int) -> dict | None:
        return await self.db.fetchone("SELECT * FROM users WHERE id = ?", uid)

    async def touch_user(self, uid: int, username: str | None, name: str | None) -> dict:
        now = now_ts()
        u = await self.get_user(uid)
        username = (username or "").lstrip("@") or None
        name = name or None
        if u is None:
            await self.db.execute(
                "INSERT INTO users (id, username, tg_name, created_at, last_seen) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (id) DO NOTHING", uid, username, name, now, now)
            return await self.get_user(uid)  # type: ignore[return-value]
        if u["username"] != username or u["tg_name"] != name:
            await self.db.execute("UPDATE users SET username = ?, tg_name = ?, last_seen = ? WHERE id = ?",
                                  username, name, now, uid)
            u.update(username=username, tg_name=name, last_seen=now)
        elif now - int(u["last_seen"]) > 600:
            await self.db.execute("UPDATE users SET last_seen = ? WHERE id = ?", now, uid, volatile=True)
            u["last_seen"] = now
        return u

    async def forget_user(self, uid: int) -> None:
        """«Удалить мои данные»: стираем профиль и всё личное, оставляя голый id.

        id остаётся, чтобы не обойти бан или запрет на задания удалением данных.
        Общие задания группы и журнал аудита не трогаем: первое — содержимое
        группы, второе — защита от злоупотреблений (об этом сказано в «Подробнее»).
        """
        async with self.db.tx() as t:
            await t.execute(
                "UPDATE users SET username = NULL, tg_name = NULL, fio = NULL, fio_status = 'none', group_id = NULL, "
                "subgroup = NULL, role = 'student', private_started = 0, fio_submitted_at = NULL, "
                "consent_at = 0, consent_ver = '' WHERE id = ?", (uid,))
            for table in ("fsm", "hw_done", "ratings", "teacher_rating_scores", "teacher_rating_comments",
                          "teacher_review_reactions", "teacher_review_replies", "teacher_accounts",
                          "pending_questions", "support_messages", "support_tickets", "analytics_events",
                          "widget_tokens", "widget_backgrounds", "cabinet_visits"):
                await t.execute(f"DELETE FROM {table} WHERE user_id = ?", (uid,))
            await t.execute("DELETE FROM teacher_review_reactions WHERE review_id IN "
                            "(SELECT id FROM teacher_reviews WHERE user_id = ?)", (uid,))
            await t.execute("DELETE FROM teacher_review_replies WHERE review_id IN "
                            "(SELECT id FROM teacher_reviews WHERE user_id = ?)", (uid,))
            await t.execute("DELETE FROM teacher_reviews WHERE user_id = ?", (uid,))
            # в отметках об отменах осталась подпись с именем — обезличиваем
            await t.execute("UPDATE group_schedule_changes SET author_label = 'студент' WHERE author_id = ?", (uid,))

    # ================= виджет на телефон =================
    async def widget_token(self, uid: int, *, reset: bool = False) -> str:
        """Личный код виджета: выдаёт действующий или создаёт новый (reset — заменить старый)."""
        if not reset:
            token = await self.db.scalar("SELECT token FROM widget_tokens WHERE user_id = ?", uid)
            if token:
                return str(token)
        token = secrets.token_urlsafe(12)  # 16 символов [A-Za-z0-9_-], 96 бит
        await self.db.execute(
            "INSERT INTO widget_tokens (user_id, token, created_at, last_used_at, placed_at, placed_on) "
            "VALUES (?, ?, ?, 0, 0, '') "
            "ON CONFLICT (user_id) DO UPDATE SET token = excluded.token, created_at = excluded.created_at, "
            "last_used_at = 0, placed_at = 0, placed_on = ''", uid, token, now_ts())
        return token

    async def widget_owner(self, token: str) -> dict | None:
        """Чей это код: {'user_id', 'last_used_at', 'placed_at', 'placed_on'} или None, если код сброшен
        или не существует."""
        return await self.db.fetchone(
            "SELECT user_id, last_used_at, placed_at, placed_on FROM widget_tokens WHERE token = ?", token)

    async def widget_touch(self, uid: int, placed: bool = False, phone: str = "ios") -> None:
        """Код забирал расписание; placed — запрос пришёл от виджета, который стоит на экране
        телефона phone («ios» или «and»)."""
        if placed:
            phone = "and" if phone == "and" else "ios"
            await self.db.execute(
                "UPDATE widget_tokens SET last_used_at = ?, placed_at = ?, placed_on = ? WHERE user_id = ?",
                now_ts(), now_ts(), phone, uid)
        else:
            await self.db.execute("UPDATE widget_tokens SET last_used_at = ? WHERE user_id = ?", now_ts(), uid)

    WIDGET_PLACED_TTL = 7 * 86400  # виджет на экране обновляется много раз в день; неделя тишины — его убрали

    async def widget_placed(self, uid: int) -> bool:
        """Виджет стоит на экране телефона: за последнюю неделю он сам забирал расписание по действующему коду."""
        return bool(await self.widget_placed_on(uid))

    async def widget_placed_on(self, uid: int) -> str:
        """На каком телефоне стоит виджет: «ios», «and» или пусто, если его нет на экране."""
        row = await self.db.fetchone("SELECT placed_at, placed_on FROM widget_tokens WHERE user_id = ?", uid)
        at = int((row or {}).get("placed_at") or 0)
        if not (at > 0 and now_ts() - at < self.WIDGET_PLACED_TTL):
            return ""
        return "and" if row.get("placed_on") == "and" else "ios"

    async def widget_bg_version(self, uid: int) -> int:
        """Версия своего фона виджета; 0 — фона нет, виджет рисует рельеф."""
        return int(await self.db.scalar("SELECT ver FROM widget_backgrounds WHERE user_id = ?", uid) or 0)

    async def widget_bg(self, uid: int) -> bytes | None:
        raw = await self.db.scalar("SELECT image FROM widget_backgrounds WHERE user_id = ?", uid)
        if not raw:
            return None
        try:
            return base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            return None

    async def set_widget_bg(self, uid: int, jpeg: bytes) -> int:
        # Версия строго растёт, даже если фото заменили дважды за одну миллисекунду.
        ver = max(int(time.time() * 1000), await self.widget_bg_version(uid) + 1)
        await self.db.execute(
            "INSERT INTO widget_backgrounds (user_id, ver, image, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET ver = excluded.ver, image = excluded.image, "
            "created_at = excluded.created_at", uid, ver, base64.b64encode(jpeg).decode("ascii"), now_ts())
        return ver

    async def clear_widget_bg(self, uid: int) -> None:
        await self.db.execute("DELETE FROM widget_backgrounds WHERE user_id = ?", uid)

    async def widget_stats(self) -> dict:
        """Сколько человек пользуются виджетами: на экране, подключено, свой фон."""
        week = now_ts() - self.WIDGET_PLACED_TTL
        rows = await self.db.fetchall(
            "SELECT placed_on, COUNT(*) AS n FROM widget_tokens WHERE placed_at >= ? GROUP BY placed_on", week)
        android = sum(int(r["n"]) for r in rows if r["placed_on"] == "and")
        placed = sum(int(r["n"]) for r in rows)
        return {
            "placed": placed, "placed_ios": placed - android, "placed_android": android,
            "connected": await self.count("widget_tokens", "last_used_at >= ?", week),
            "codes": await self.count("widget_tokens"),
            "photos": await self.count("widget_backgrounds"),
        }

    # ================= личный кабинет (Mini App) =================
    async def cabinet_seen(self, uid: int, event: str) -> None:
        """Отметка от сервера Mini App: человек открыл кабинет («open») или вошёл в кабинет вуза («login»)."""
        now = now_ts()
        login = now if event == "login" else 0
        await self.db.execute(
            "INSERT INTO cabinet_visits (user_id, first_open, last_open, first_login, last_login) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET "
            "first_open = CASE WHEN cabinet_visits.first_open = 0 THEN excluded.first_open "
            "ELSE cabinet_visits.first_open END, last_open = excluded.last_open, "
            "first_login = CASE WHEN cabinet_visits.first_login = 0 THEN excluded.first_login "
            "ELSE cabinet_visits.first_login END, "
            "last_login = CASE WHEN excluded.last_login > 0 THEN excluded.last_login "
            "ELSE cabinet_visits.last_login END",
            uid, now, now, login, login)

    async def cabinet_stats(self) -> dict:
        now = now_ts()
        return {
            "opened": await self.count("cabinet_visits"),
            "opened_day": await self.count("cabinet_visits", "last_open >= ?", now - 86400),
            "opened_week": await self.count("cabinet_visits", "last_open >= ?", now - 7 * 86400),
            "logged": await self.count("cabinet_visits", "first_login > 0"),
            "logged_week": await self.count("cabinet_visits", "last_login >= ?", now - 7 * 86400),
            "since": int(await self.db.scalar("SELECT MIN(first_open) FROM cabinet_visits") or 0),
        }

    async def ensure_user(self, uid: int) -> dict:
        u = await self.get_user(uid)
        if u:
            return u
        now = now_ts()
        await self.db.execute("INSERT INTO users (id, created_at, last_seen) VALUES (?, ?, ?) ON CONFLICT (id) DO NOTHING",
                              uid, now, now)
        return await self.get_user(uid)  # type: ignore[return-value]

    async def update_user(self, uid: int, **fields: Any) -> None:
        bad = set(fields) - USER_COLS
        if bad or not fields:
            raise ValueError(f"недопустимые поля: {bad}")
        sets = ", ".join(f"{k} = ?" for k in fields)
        await self.db.execute(f"UPDATE users SET {sets} WHERE id = ?", *fields.values(), uid,
                              volatile=set(fields) <= {"last_seen"})

    async def find_user(self, query: str) -> dict | None:
        q = (query or "").strip()
        if not q:
            return None
        if re.fullmatch(r"\d{4,15}", q):
            return await self.get_user(int(q))
        if q.startswith("@") or re.fullmatch(r"[A-Za-z0-9_]{4,32}", q):
            return await self.db.fetchone("SELECT * FROM users WHERE LOWER(username) = ?", q.lstrip("@").lower())
        return None

    async def search_users_by_fio(self, query: str, limit: int = 8) -> list[dict]:
        q = query.lower().replace("ё", "е").strip()
        if len(q) < 2:
            return []
        rows = await self.db.fetchall("SELECT * FROM users WHERE fio IS NOT NULL")
        out = [r for r in rows if q in r["fio"].lower().replace("ё", "е")]
        return out[:limit]

    async def users_with_role(self, role: str) -> list[dict]:
        return await self.db.fetchall("SELECT * FROM users WHERE role = ? ORDER BY id", role)

    async def group_users(self, gid: int) -> list[dict]:
        return await self.db.fetchall("SELECT * FROM users WHERE group_id = ? AND banned = 0", gid)

    async def heads_of_group(self, gid: int) -> list[dict]:
        return await self.db.fetchall("SELECT * FROM users WHERE group_id = ? AND role = 'head'", gid)

    async def pending_fio(self, limit: int = 10, offset: int = 0) -> list[dict]:
        return await self.db.fetchall(
            "SELECT * FROM users WHERE fio_status = 'pending' ORDER BY created_at LIMIT ? OFFSET ?", limit, offset)

    async def count(self, table: str, where: str = "1=1", *params: Any) -> int:
        if table not in TABLES:
            raise ValueError(table)
        return int(await self.db.scalar(f"SELECT COUNT(*) FROM {table} WHERE {where}", *params) or 0)

    async def stats(self) -> dict:
        now = now_ts()
        return {
            "users": await self.count("users"),
            "verified": await self.count("users", "fio_status = 'verified'"),
            "pending": await self.count("users", "fio_status = 'pending'"),
            "banned": await self.count("users", "banned = 1"),
            "dau": await self.count("users", "last_seen >= ?", now - 86400),
            "wau": await self.count("users", "last_seen >= ?", now - 7 * 86400),
            "heads": await self.count("users", "role = 'head'"),
            "admins": await self.count("users", "role = 'admin'"),
            "groups": await self.count("groups"),
            "lessons": await self.count("lessons"),
            "hw": await self.count("homework", "status = 'approved'"),
            "hw_pending": await self.count("homework", "status = 'pending'"),
            "ratings": await self.count("ratings"),
            "teachers": await self.count("teachers"),
        }

    # ================= группы =================
    async def get_group(self, gid: int | None) -> dict | None:
        if gid is None:
            return None
        return await self.db.fetchone("SELECT * FROM groups WHERE id = ?", gid)

    async def get_or_create_group(self, name: str) -> dict:
        clean = canonical_group_name(name) or " ".join(name.split()).upper()
        key = norm_group(clean)
        if not key:
            raise ValueError("пустое название группы")
        g = await self.db.fetchone("SELECT * FROM groups WHERE norm = ?", key)
        if g:
            if canonical_group_name(name) and g["name"] != clean:
                await self.db.execute("UPDATE groups SET name = ? WHERE id = ?", clean, g["id"])
                g = await self.db.fetchone("SELECT * FROM groups WHERE id = ?", g["id"])
            return g
        await self.db.execute("INSERT INTO groups (name, norm, created_at) VALUES (?, ?, ?) ON CONFLICT (norm) DO NOTHING",
                              clean, key, now_ts())
        return await self.db.fetchone("SELECT * FROM groups WHERE norm = ?", key)  # type: ignore[return-value]

    async def all_groups(self) -> list[dict]:
        return await self.db.fetchall("SELECT * FROM groups ORDER BY name")

    async def search_groups(self, query: str, limit: int = 6) -> list[dict]:
        q = norm_group(query)
        if not q:
            return []
        groups = await self.all_groups()
        exact = [g for g in groups if g["norm"] == q]
        if exact:
            return exact
        sub = [g for g in groups if q in g["norm"]]
        if sub:
            return sub[:limit]
        scored = sorted(((difflib.SequenceMatcher(None, q, g["norm"]).ratio(), g) for g in groups),
                        key=lambda x: -x[0])
        return [g for s, g in scored if s >= 0.72][:limit]

    # ================= расписание =================
    def _invalidate_catalog(self) -> None:
        self._catalog = None
        self._known = None

    async def apply_lessons(self, recs: Iterable[LessonRec], manual: bool, guard: bool = True) -> ApplyResult:
        """Заменяет занятия групп на диапазоне дат из recs. Возвращает изменения для уведомлений."""
        by_group: dict[str, list[LessonRec]] = {}
        for r in recs:
            by_group.setdefault(r.group, []).append(r)
        result = ApplyResult()
        if not by_group:
            return result
        mflag = 1 if manual else 0
        today_iso = iso(local_today())
        async with self.db.tx() as t:
            for gname, items in by_group.items():
                clean = canonical_group_name(gname) or " ".join(gname.split()).upper()
                key = norm_group(clean)
                if not key:
                    continue
                g = await t.fetchone("SELECT * FROM groups WHERE norm = ?", (key,))
                if not g:
                    gid = await t.insert("INSERT INTO groups (name, norm, created_at) VALUES (?, ?, ?)",
                                         (clean, key, now_ts()))
                else:
                    gid = g["id"]
                    if canonical_group_name(gname) and g["name"] != clean:
                        await t.execute("UPDATE groups SET name = ? WHERE id = ?", (clean, gid))
                d1 = min(r.day for r in items)
                d2 = max(r.day for r in items)
                old = await t.fetchall(
                    "SELECT * FROM lessons WHERE group_id = ? AND day >= ? AND day <= ? AND manual = ?",
                    (gid, d1, d2, mflag))
                if guard and len(old) >= 10 and len(items) < 0.3 * len(old):
                    result.skipped.append(clean)
                    continue
                old_keys = {(o["day"], o["num"], o["start_t"], o["end_t"], o["subject"], o["teacher"], o["room"],
                             o["kind"], o["subgroup"] or 0) for o in old}
                new_keys = {r.key() for r in items}
                await t.execute("DELETE FROM lessons WHERE group_id = ? AND day >= ? AND day <= ? AND manual = ?",
                                (gid, d1, d2, mflag))
                await t.executemany(
                    "INSERT INTO lessons (group_id, day, num, start_t, end_t, subject, teacher, room, kind, subgroup, manual) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(gid, r.day, r.num, r.start, r.end, r.subject, r.teacher, r.room, r.kind, r.subgroup, mflag)
                     for r in items])
                result.total += len(items)
                for r in items:
                    for tname in split_teachers(r.teacher):
                        k = teacher_key(tname)
                        if k:
                            await t.execute("INSERT INTO teachers (name, norm) VALUES (?, ?) ON CONFLICT (norm) DO NOTHING",
                                            (tname, k))
                if old:
                    changes: list[dict] = []
                    for day in sorted({k[0] for k in old_keys | new_keys}):
                        if day < today_iso:
                            continue
                        rem = sorted(k for k in old_keys - new_keys if k[0] == day)
                        add = sorted(k for k in new_keys - old_keys if k[0] == day)
                        if rem or add:
                            changes.append({"day": day, "removed": rem, "added": add})
                    if changes:
                        result.changes[gid] = changes
        self._invalidate_catalog()
        return result

    async def _merge_group_schedule_changes(self, gid: int, rows: list[dict], d1: str, d2: str) -> list[dict]:
        changes = await self.db.fetchall(
            "SELECT * FROM group_schedule_changes WHERE group_id = ? AND day >= ? AND day <= ? AND status = 'applied' ORDER BY id",
            gid, d1, d2)
        for change in changes:
            if change["action"] in ("cancel", "move"):
                for lesson in rows:
                    if (lesson["day"] == change["day"]
                            and (change["action"] == "move" or int(lesson["num"]) == int(change["lesson_num"]))
                            and lesson["subject"].casefold() == change["subject"].casefold()):
                        lesson["cancelled"] = True
                        lesson["change_author"] = change["author_label"]
            if change["action"] == "room":
                for lesson in rows:
                    if lesson["day"] == change["day"] and int(lesson["num"]) == int(change["lesson_num"]) and lesson["subject"].casefold() == change["subject"].casefold():
                        lesson["room"] = change.get("room") or ""
                        lesson["change_author"] = change["author_label"]
            if change["action"] in ("add", "move"):
                exists = any(l["day"] == change["day"] and int(l["num"]) == int(change["lesson_num"])
                             and l["subject"].casefold() == change["subject"].casefold() for l in rows)
                if not exists:
                    rows.append({"id": -int(change["id"]), "group_id": gid, "day": change["day"],
                                 "num": int(change["lesson_num"]), "start_t": change["start_t"],
                                 "end_t": change["end_t"], "subject": change["subject"], "teacher": "",
                                 "room": "", "kind": "", "subgroup": None, "manual": 0,
                                 "change_author": change["author_label"], "student_added": True})
        # Постоянные переносы: исходная пара убирается из одной чётности,
        # а на противоположной неделе создаётся на выбранном номере пары.
        transfers = await self.db.fetchall(
            "SELECT * FROM persistent_schedule_transfers WHERE group_id = ? AND active = 1 ORDER BY id", gid)
        if transfers:
            parity_anchor_raw = self.setting("parity_anchor")
            try:
                parity_anchor = date.fromisoformat(parity_anchor_raw) if parity_anchor_raw else None
            except ValueError:
                parity_anchor = None

            def _subject_key(value: str) -> str:
                return " ".join((value or "").casefold().replace("ё", "е").split())

            source_rows = await self.db.fetchall(
                "SELECT day, num, subject, teacher, room FROM lessons "
                "WHERE group_id = ? ORDER BY day DESC", gid)

            for rule in transfers:
                if not parity_anchor:
                    continue
                source_parity = "чётная" if rule["source_parity"] == "even" else "нечётная"
                target_parity = "нечётная" if source_parity == "чётная" else "чётная"
                subject_key = _subject_key(rule["subject"])
                weekday = int(rule["weekday"])
                source_num = int(rule["source_num"])
                target_num = int(rule["target_num"])

                # Убираем только точный предмет и номер пары в исходной чётности.
                # Подгрупповые строки одного занятия тоже убираются вместе.
                for day_value in sorted({str(row["day"]) for row in rows}):
                    try:
                        lesson_date = date.fromisoformat(day_value)
                    except ValueError:
                        continue
                    if lesson_date.weekday() != weekday or week_parity(lesson_date, parity_anchor) != source_parity:
                        continue
                    rows[:] = [
                        row for row in rows
                        if not (
                            row["day"] == day_value
                            and int(row["num"]) == source_num
                            and _subject_key(row.get("subject", "")) == subject_key
                        )
                    ]

                # Перенос должен появляться и в полностью пустой день: нельзя
                # выводить список целевых дат только из уже существующих занятий.
                try:
                    range_start = date.fromisoformat(d1)
                    range_end = date.fromisoformat(d2)
                except ValueError:
                    target_day_values = sorted({str(row["day"]) for row in rows})
                else:
                    target_day_values = []
                    current_day = range_start
                    while current_day <= range_end:
                        if (current_day.weekday() == weekday
                                and week_parity(current_day, parity_anchor) == target_parity):
                            target_day_values.append(current_day.isoformat())
                        current_day += timedelta(days=1)

                for day_value in target_day_values:
                    lesson_date = date.fromisoformat(day_value)
                    day_rows = [row for row in rows if row["day"] == day_value]
                    # Не создаём две разные пары в одном временном слоте.
                    # Перенос в занятый слот должен быть исправлен администратором
                    # при настройке правила, а не превращаться в двойное расписание.
                    if any(int(row["num"]) == target_num and not row.get("cancelled")
                           for row in day_rows):
                        continue
                    slot = next((row for row in day_rows
                                 if int(row["num"]) == target_num
                                 and row.get("start_t") and row.get("end_t")), None)
                    if not slot:
                        slot = await self.db.fetchone(
                            "SELECT start_t, end_t FROM lessons WHERE group_id = ? AND num = ? "
                            "AND start_t <> '' AND end_t <> '' ORDER BY day DESC LIMIT 1",
                            gid, target_num)
                    if not slot or not slot.get("start_t") or not slot.get("end_t"):
                        continue

                    # Преподаватель и исходная аудитория берутся из исходной
                    # пары на ближайшей дате исходной чётности.
                    candidates = []
                    for item in source_rows:
                        if (_subject_key(item.get("subject", "")) != subject_key
                                or int(item.get("num", 0)) != source_num):
                            continue
                        try:
                            candidate_day = date.fromisoformat(str(item["day"]))
                        except ValueError:
                            continue
                        if candidate_day.weekday() == weekday and week_parity(candidate_day, parity_anchor) == source_parity:
                            candidates.append((candidate_day, item))
                    if candidates:
                        distance = min(abs((item[0] - lesson_date).days) for item in candidates)
                        nearest = [item for item in candidates if abs((item[0] - lesson_date).days) == distance]
                        past_days = [item[0] for item in nearest if item[0] <= lesson_date]
                        chosen_day = max(past_days) if past_days else min(item[0] for item in nearest)
                        chosen = [item for day, item in nearest if day == chosen_day]
                    else:
                        chosen = []
                    teacher = "; ".join(dict.fromkeys(
                        str(item.get("teacher") or "").strip() for item in chosen
                        if str(item.get("teacher") or "").strip()))
                    source_rooms = list(dict.fromkeys(
                        str(item.get("room") or "").strip() for item in chosen
                        if str(item.get("room") or "").strip()))
                    mode = str(rule.get("room_mode") or "keep")
                    if mode == "exact":
                        room = str(rule.get("room") or "").strip()
                    elif mode == "tentative":
                        room = str(rule.get("room") or "").strip()
                        if room:
                            room += " (возможен; уточняйте информацию в вашей группе)"
                    elif mode == "none":
                        room = ""
                    else:
                        room = "; ".join(source_rooms)
                    note = str(rule.get("note") or "").strip()
                    if note:
                        room = f"{room} · {note}" if room else note
                    rows.append({
                        "id": -(int(rule["id"]) * 100000 + lesson_date.toordinal()),
                        "group_id": gid, "day": day_value, "num": target_num,
                        "start_t": slot["start_t"], "end_t": slot["end_t"],
                        "subject": rule["subject"], "teacher": teacher, "room": room,
                        "kind": "Перенесённое занятие", "subgroup": None, "manual": 0,
                        "persistent_transfer": True,
                    })
        rows.sort(key=lambda l: (l["day"], l["start_t"], l["num"], bool(l.get("persistent_rule")), l["id"]))
        return rows

    async def lessons_day(self, gid: int, day: str, subgroup: int | None = None) -> list[dict]:
        rows = await self.db.fetchall("SELECT * FROM lessons WHERE group_id = ? AND day = ? ORDER BY start_t, num, id",
                                      gid, day)
        rows = [r for r in rows if subgroup is None or r["subgroup"] is None or r["subgroup"] == subgroup]
        return await self._merge_group_schedule_changes(gid, rows, day, day)

    async def lessons_range(self, gid: int, d1: str, d2: str, subgroup: int | None = None) -> list[dict]:
        rows = await self.db.fetchall(
            "SELECT * FROM lessons WHERE group_id = ? AND day >= ? AND day <= ? ORDER BY day, start_t, num, id",
            gid, d1, d2)
        rows = [r for r in rows if subgroup is None or r["subgroup"] is None or r["subgroup"] == subgroup]
        return await self._merge_group_schedule_changes(gid, rows, d1, d2)

    async def days_with_lessons(self, gid: int, d1: str, d2: str) -> set[str]:
        rows = await self.db.fetchall(
            "SELECT DISTINCT day FROM lessons WHERE group_id = ? AND day >= ? AND day <= ?", gid, d1, d2)
        changed = await self.db.fetchall(
            "SELECT DISTINCT day FROM group_schedule_changes WHERE group_id = ? AND day >= ? AND day <= ? AND status = 'applied' AND action IN ('add', 'move')",
            gid, d1, d2)
        result = {r["day"] for r in rows} | {r["day"] for r in changed}
        transfers = await self.db.fetchall(
            "SELECT weekday, source_parity FROM persistent_schedule_transfers "
            "WHERE group_id = ? AND active = 1", gid)
        if not transfers:
            return result
        parity_anchor_raw = self.setting("parity_anchor")
        try:
            parity_anchor = date.fromisoformat(parity_anchor_raw) if parity_anchor_raw else None
            range_start = date.fromisoformat(d1)
            range_end = date.fromisoformat(d2)
        except ValueError:
            return result
        if not parity_anchor:
            return result

        for rule in transfers:
            source_parity = "чётная" if rule["source_parity"] == "even" else "нечётная"
            target_parity = "нечётная" if source_parity == "чётная" else "чётная"
            weekday = int(rule["weekday"])
            current_day = range_start
            while current_day <= range_end:
                if (current_day.weekday() == weekday
                        and week_parity(current_day, parity_anchor) == target_parity):
                    result.add(current_day.isoformat())
                current_day += timedelta(days=1)
        return result

    async def create_group_schedule_change(self, *, gid: int, chat_id: int, day: str, num: int,
                                           action: str, subject: str, start: str = "", end: str = "", room: str = "",
                                           author_id: int, author_label: str, message_id: int) -> int:
        if action not in ("cancel", "add", "move", "room") or not 1 <= int(num) <= 12:
            raise ValueError("invalid group schedule change")
        return await self.db.insert(
            "INSERT INTO group_schedule_changes (group_id, chat_id, day, lesson_num, action, subject, start_t, end_t, room, "
            "author_id, author_label, source_message_id, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
            gid, chat_id, day, num, action, subject, start, end, room, author_id, author_label, message_id, now_ts())

    async def get_group_schedule_change(self, change_id: int) -> dict | None:
        return await self.db.fetchone("SELECT * FROM group_schedule_changes WHERE id = ?", change_id)

    async def decide_group_schedule_change(self, change_id: int, decided_by: int, approve: bool) -> bool:
        """Решение админа по предложению — одной транзакцией, повторно не применится."""
        status = "applied" if approve else "rejected"
        n = await self.db.execute(
            "UPDATE group_schedule_changes SET status = ?, decided_at = ? "
            "WHERE id = ? AND status = 'pending'",
            status, now_ts(), change_id, volatile=True)
        return n > 0

    async def get_lesson(self, lid: int) -> dict | None:
        return await self.db.fetchone("SELECT * FROM lessons WHERE id = ?", lid)

    async def add_manual_lesson(self, gid: int, rec: LessonRec) -> int:
        lid = await self.db.insert(
            "INSERT INTO lessons (group_id, day, num, start_t, end_t, subject, teacher, room, kind, subgroup, manual) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
            gid, rec.day, rec.num, rec.start, rec.end, rec.subject, rec.teacher, rec.room, rec.kind, rec.subgroup)
        for tname in split_teachers(rec.teacher):
            k = teacher_key(tname)
            if k:
                await self.db.execute("INSERT INTO teachers (name, norm) VALUES (?, ?) ON CONFLICT (norm) DO NOTHING",
                                      tname, k)
        self._invalidate_catalog()
        return lid

    async def delete_manual_lesson(self, lid: int) -> bool:
        n = await self.db.execute("DELETE FROM lessons WHERE id = ? AND manual = 1", lid)
        self._invalidate_catalog()
        return n > 0

    async def manual_lessons(self, gid: int, from_day: str, limit: int = 10) -> list[dict]:
        return await self.db.fetchall(
            "SELECT * FROM lessons WHERE group_id = ? AND manual = 1 AND day >= ? ORDER BY day, start_t LIMIT ?",
            gid, from_day, limit)

    async def upcoming_subjects(self, gid: int, d1: str, d2: str) -> list[str]:
        rows = await self.db.fetchall(
            "SELECT DISTINCT subject FROM lessons WHERE group_id = ? AND day >= ? AND day <= ? ORDER BY subject",
            gid, d1, d2)
        return [r["subject"] for r in rows]

    async def subject_catalog(self) -> list[tuple[str, str]]:
        if self._catalog and time.time() - self._catalog[0] < 120:
            return self._catalog[1]
        subj = await self.db.fetchall("SELECT DISTINCT subject FROM lessons")
        rule_subjects = await self.db.fetchall(
            "SELECT DISTINCT subject FROM persistent_schedule_rules WHERE active = 1")
        transfer_subjects = await self.db.fetchall(
            "SELECT DISTINCT subject FROM persistent_schedule_transfers WHERE active = 1")
        known_subjects = {row["subject"] for row in subj}
        subj.extend({"subject": row["subject"]} for row in rule_subjects + transfer_subjects
                    if row["subject"] not in known_subjects)
        al = await self.db.fetchall("SELECT alias, subject FROM aliases")
        cat: dict[str, str] = {s["subject"].lower(): s["subject"] for s in subj}
        acr: dict[str, str | None] = {}
        for s_ in subj:  # аббревиатуры: «Маркшейдерско-геодезические приборы» -> «мгп»
            words = [w for w in re.split(r"[\s\-–—,.()/]+", s_["subject"].lower().replace("ё", "е"))
                     if w and w not in ("и", "в", "на", "по", "для", "с", "к", "о", "об", "а", "от", "из")]
            short = "".join(w[0] for w in words)
            if len(words) >= 3 and len(short) >= 3:
                acr[short] = None if short in acr and acr[short] != s_["subject"] else s_["subject"]
        for short, subject in acr.items():
            if subject and short not in cat:
                cat[short] = subject
        for a in al:
            cat[a["alias"].lower()] = a["subject"]
        out = list(cat.items())
        self._catalog = (time.time(), out)
        return out

    async def add_alias(self, alias: str, subject: str) -> None:
        await self.db.execute(
            "INSERT INTO aliases (alias, subject) VALUES (?, ?) ON CONFLICT (alias) DO UPDATE SET subject = excluded.subject",
            alias.lower().strip(), subject.strip())
        self._invalidate_catalog()

    async def list_aliases(self) -> list[dict]:
        return await self.db.fetchall("SELECT alias, subject FROM aliases ORDER BY alias")

    async def del_alias(self, alias: str) -> None:
        await self.db.execute("DELETE FROM aliases WHERE alias = ?", alias.lower().strip())
        self._invalidate_catalog()

    async def upcoming_kind(self, gid: int, from_day: str, kinds: tuple[str, ...], limit: int = 10) -> list[dict]:
        rows = await self.db.fetchall(
            "SELECT * FROM lessons WHERE group_id = ? AND day >= ? ORDER BY day, start_t", gid, from_day)
        out = [r for r in rows if any(k in r["kind"].lower().replace("ё", "е") for k in kinds)]
        return out[:limit]

    async def import_session_events(self, events: list[dict], source_hash: str, source: str = "admin_file") -> int:
        """Заменяет события источника в пределах дат файла только для затронутых групп."""
        if not events:
            return 0
        grouped: dict[int, list[dict]] = {}
        for event in events:
            group = await self.get_or_create_group(event["group"])
            grouped.setdefault(int(group["id"]), []).append(event)
        imported = 0
        async with self.db.tx() as tx:
            for gid, items in grouped.items():
                first, last = min(x["day"] for x in items), max(x["day"] for x in items)
                await tx.execute(
                    "DELETE FROM session_events WHERE group_id = ? AND day >= ? AND day <= ? AND source = ?",
                    (gid, first, last, source))
                for item in items:
                    await tx.execute(
                        "INSERT INTO session_events (group_id, day, start_t, end_t, subject, teacher, room, kind, "
                        "subgroup, source, source_hash, imported_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (gid, item["day"], item.get("start"), item.get("end"), item["subject"],
                         item.get("teacher", ""), item.get("room", ""), item.get("kind") or "Экзамен/зачёт",
                         item.get("subgroup"), source, source_hash, now_ts()))
                    imported += 1
        return imported

    async def upcoming_session_events(self, gid: int, from_day: str, limit: int = 100) -> list[dict]:
        return await self.db.fetchall(
            "SELECT id, day, start_t, end_t, subject, teacher, room, kind, subgroup, source "
            "FROM session_events WHERE group_id = ? AND day >= ? ORDER BY day, COALESCE(start_t, ''), subject LIMIT ?",
            gid, from_day, limit)

    async def session_start_day(self, gid: int, from_day: str, subgroup: int | None = None) -> str | None:
        """Первая дата зачёта/экзамена в предстоящей сессии по расписанию и импорту."""
        imported = await self.db.fetchall(
            "SELECT day, kind FROM session_events WHERE group_id = ? AND day >= ? "
            "AND (subgroup IS NULL OR ? IS NULL OR subgroup = ?) ORDER BY day",
            gid, from_day, subgroup, subgroup)
        assessment_kinds = ("экзамен", "зачет", "дифференц", "аттестация")
        candidates = [
            row["day"] for row in imported
            if any(token in (row.get("kind") or "").casefold().replace("ё", "е")
                   for token in assessment_kinds)
        ]
        end_day = iso(date.fromisoformat(from_day) + timedelta(days=365))
        lessons = await self.lessons_range(gid, from_day, end_day, subgroup)
        for lesson in lessons:
            if lesson.get("cancelled"):
                continue
            kind = (lesson.get("kind") or "").casefold().replace("ё", "е")
            if any(token in kind for token in assessment_kinds):
                candidates.append(lesson["day"])
        return min(candidates) if candidates else None

    async def next_lessons(self, gid: int, from_day: str, days: int = 21, subgroup: int | None = None) -> list[dict]:
        d2 = iso(date.fromisoformat(from_day) + timedelta(days=days))
        return await self.lessons_range(gid, from_day, d2, subgroup)

    # ================= снимки =================
    async def save_snapshot(self, source: str, recs: list[LessonRec]) -> bool:
        data = sorted([[r.group, *r.key()] for r in recs])
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        h = hashlib.sha1(raw.encode()).hexdigest()
        last = await self.db.fetchone("SELECT hash FROM snapshots ORDER BY id DESC LIMIT 1")
        if last and last["hash"] == h:
            return False
        payload = base64.b64encode(zlib.compress(raw.encode(), 6)).decode()
        await self.db.insert("INSERT INTO snapshots (ts, source, hash, payload) VALUES (?, ?, ?, ?)",
                             now_ts(), source, h, payload)
        await self.db.execute(
            "DELETE FROM snapshots WHERE id NOT IN (SELECT id FROM snapshots ORDER BY id DESC LIMIT 5)")
        return True

    async def list_snapshots(self) -> list[dict]:
        return await self.db.fetchall("SELECT id, ts, source, hash FROM snapshots ORDER BY id DESC")

    async def load_snapshot(self, sid: int) -> list[LessonRec] | None:
        row = await self.db.fetchone("SELECT payload FROM snapshots WHERE id = ?", sid)
        if not row:
            return None
        data = json.loads(zlib.decompress(base64.b64decode(row["payload"])).decode())
        out = []
        for g, day, num, start, end, subject, teacher, room, kind, sub in data:
            out.append(LessonRec(g, day, num, start, end, subject, teacher, room, kind, sub or None))
        return out

    # ================= преподаватели и оценки =================
    async def teacher_ids_for_group(self, gid: int) -> set[int]:
        rows = await self.db.fetchall("SELECT DISTINCT teacher FROM lessons WHERE group_id = ? AND teacher <> ''", gid)
        keys = {teacher_key(n) for r in rows for n in split_teachers(r["teacher"])}
        if not keys:
            return set()
        allt = await self.db.fetchall("SELECT id, norm FROM teachers")
        return {t["id"] for t in allt if t["norm"] in keys}

    async def list_teachers(self, offset: int, limit: int, ids: set[int] | None = None) -> tuple[list[dict], int]:
        where, params = "t.hidden = 0", []
        if ids is not None:
            if not ids:
                return [], 0
            where += " AND t.id IN (" + ",".join("?" * len(ids)) + ")"
            params = sorted(ids)
        total = int(await self.db.scalar(f"SELECT COUNT(*) FROM teachers t WHERE {where}", *params) or 0)
        rows = await self.db.fetchall(
            "SELECT t.id AS id, t.name AS name, COUNT(CASE WHEN r.stars > 0 THEN r.user_id END) AS cnt, AVG(NULLIF(r.stars, 0)) AS avg "
            f"FROM teachers t LEFT JOIN ratings r ON r.teacher_id = t.id WHERE {where} "
            "GROUP BY t.id, t.name ORDER BY t.name LIMIT ? OFFSET ?", *params, limit, offset)
        for r in rows:
            r["avg"] = float(r["avg"]) if r["avg"] is not None else None
        return rows, total

    async def get_teacher(self, tid: int) -> dict | None:
        r = await self.db.fetchone(
            "SELECT t.id AS id, t.name AS name, t.norm AS norm, t.hidden AS hidden, COUNT(CASE WHEN r.stars > 0 THEN r.user_id END) AS cnt, AVG(NULLIF(r.stars, 0)) AS avg "
            "FROM teachers t LEFT JOIN ratings r ON r.teacher_id = t.id WHERE t.id = ? "
            "GROUP BY t.id, t.name, t.norm, t.hidden", tid)
        if r and r["avg"] is not None:
            r["avg"] = float(r["avg"])
        return r

    async def teacher_account(self, uid: int) -> dict | None:
        return await self.db.fetchone(
            "SELECT ta.user_id, ta.teacher_id, t.name, t.norm FROM teacher_accounts ta "
            "JOIN teachers t ON t.id = ta.teacher_id WHERE ta.user_id = ? AND t.hidden = 0", uid)

    async def set_teacher_account(self, uid: int, teacher_id: int) -> bool:
        teacher = await self.db.fetchone("SELECT id FROM teachers WHERE id = ? AND hidden = 0", teacher_id)
        if not teacher:
            return False
        async with self.db.tx() as tx:
            await tx.execute(
                "INSERT INTO teacher_accounts (user_id, teacher_id, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET teacher_id = excluded.teacher_id, created_at = excluded.created_at",
                (uid, teacher_id, now_ts()))
            await tx.execute("UPDATE users SET role = 'teacher' WHERE id = ?", (uid,))
        return True

    async def switch_teacher_to_student(self, uid: int) -> None:
        await self.db.execute("UPDATE users SET role = 'student' WHERE id = ? AND role = 'teacher'", uid)

    async def teacher_free_room_data(self, day: str, minute: int) -> tuple[list[str], set[str]]:
        """Все известные аудитории и занятые в эту минуту (отменённые пары не считаются)."""
        rows = await self.db.fetchall("SELECT DISTINCT room FROM lessons WHERE room <> '' AND day >= ? ORDER BY room", day)
        rooms = [str(r["room"]).strip() for r in rows if str(r["room"] or "").strip()]
        groups = await self.db.fetchall("SELECT DISTINCT group_id FROM lessons WHERE day = ?", day)
        occupied: set[str] = set()
        for group_row in groups:
            for lesson in await self.lessons_day(int(group_row["group_id"]), day):
                if lesson.get("cancelled"):
                    continue
                start = hhmm_to_min(lesson.get("start_t", ""))
                end = hhmm_to_min(lesson.get("end_t", ""))
                room = str(lesson.get("room") or "").strip()
                if room and start is not None and end is not None and start <= minute < end:
                    occupied.add(room)
        return rooms, occupied

    async def teacher_subjects(self, tnorm: str, limit: int = 6) -> list[str]:
        rows = await self.db.fetchall("SELECT DISTINCT subject, teacher FROM lessons WHERE teacher <> ''")
        subs = sorted({r["subject"] for r in rows if tnorm in {teacher_key(n) for n in split_teachers(r["teacher"])}})
        return subs[:limit]

    async def teachers_by_subject(self, subject: str) -> list[dict]:
        rows = await self.db.fetchall("SELECT DISTINCT teacher FROM lessons WHERE subject = ? AND teacher <> ''", subject)
        keys = {teacher_key(n) for r in rows for n in split_teachers(r["teacher"])}
        if not keys:
            return []
        allt = await self.db.fetchall("SELECT id, name, norm FROM teachers WHERE hidden = 0 ORDER BY name")
        return [t for t in allt if t["norm"] in keys]

    async def search_teachers(self, query: str, limit: int = 8) -> list[dict]:
        q = teacher_key(query)
        if len(q) < 2:
            return []
        allt = await self.db.fetchall("SELECT id, name, norm FROM teachers WHERE hidden = 0 ORDER BY name")
        hits = [t for t in allt if q in t["norm"]]
        if not hits:
            first = q.split(" ")[0]
            scored = sorted(((difflib.SequenceMatcher(None, first, t["norm"].split(" ")[0]).ratio(), t) for t in allt),
                            key=lambda x: -x[0])
            hits = [t for s, t in scored if s >= 0.8]
        return hits[:limit]

    async def teacher_rating_criteria(self, tnorm: str) -> list[dict]:
        """Критерии только по видам занятий, реально встречающимся у преподавателя в расписании."""
        rows = await self.db.fetchall("SELECT DISTINCT kind, teacher FROM lessons WHERE teacher <> '' AND kind <> ''")
        labels = [
            ("lecture", ("лекц",), "Лекции"),
            ("practice", ("практ",), "Практики"),
            ("lab", ("лаб",), "Лабораторные"),
            ("seminar", ("семинар",), "Семинары"),
            ("credit", ("зач",), "Зачёт"),
            ("exam", ("экзам",), "Экзамен"),
            ("coursework", ("курсов",), "Курсовые"),
            ("consultation", ("консульт",), "Консультации"),
        ]
        found: dict[str, str] = {}
        for row in rows:
            if tnorm not in {teacher_key(n) for n in split_teachers(row["teacher"])}:
                continue
            raw = " ".join(str(row.get("kind") or "").lower().replace("ё", "е").split())
            if not raw:
                continue
            match = next(((key, label) for key, needles, label in labels if any(n in raw for n in needles)), None)
            if match:
                found[match[0]] = match[1]
            else:
                key = "kind_" + re.sub(r"[^a-zа-я0-9]+", "_", raw).strip("_")[:24]
                found[key] = str(row["kind"]).strip().capitalize()[:40]
        return [{"key": k, "label": found[k]} for k in sorted(found)]

    async def save_teacher_rating_score(self, uid: int, tid: int, criterion: str, stars: int) -> None:
        if not re.fullmatch(r"[a-zа-я0-9_]{1,40}", criterion) or not 1 <= stars <= 5:
            raise ValueError("invalid teacher rating score")
        await self.db.execute(
            "INSERT INTO teacher_rating_scores (user_id, teacher_id, criterion, stars, updated_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (user_id, teacher_id, criterion) DO UPDATE SET stars = excluded.stars, updated_at = excluded.updated_at",
            uid, tid, criterion, stars, now_ts())

    async def admin_teacher_list(self, offset: int = 0, limit: int = 6, query: str = "", sort: str = "rating") -> tuple[list[dict], int]:
        """Полный административный список, включая скрытых преподавателей."""
        q = teacher_key(query or "")
        where, params = "1 = 1", []
        if q:
            where += " AND t.norm LIKE ?"
            params.append("%" + q + "%")
        total = int(await self.db.scalar(f"SELECT COUNT(*) FROM teachers t WHERE {where}", *params) or 0)
        order = ("t.name ASC" if sort == "name" else
                 "CASE WHEN r.avg IS NULL THEN 1 ELSE 0 END, r.avg DESC, COALESCE(r.cnt, 0) DESC, t.name ASC")
        rows = await self.db.fetchall(
            "SELECT t.id, t.name, t.hidden, COALESCE(r.cnt, 0) AS cnt, r.avg, "
            "COALESCE(s.score_users, 0) AS score_users, COALESCE(s.score_count, 0) AS score_count, "
            "COALESCE(v.review_count, 0) AS review_count "
            "FROM teachers t "
            "LEFT JOIN (SELECT teacher_id, COUNT(*) AS cnt, AVG(stars) AS avg FROM ratings GROUP BY teacher_id) r "
            "ON r.teacher_id = t.id "
            "LEFT JOIN (SELECT teacher_id, COUNT(DISTINCT user_id) AS score_users, COUNT(*) AS score_count "
            "FROM teacher_rating_scores GROUP BY teacher_id) s ON s.teacher_id = t.id "
            "LEFT JOIN (SELECT teacher_id, COUNT(*) AS review_count FROM teacher_reviews "
            "WHERE comment <> '' GROUP BY teacher_id) v ON v.teacher_id = t.id "
            f"WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
            *params, max(1, min(50, limit)), max(0, offset))
        for row in rows:
            row["avg"] = float(row["avg"]) if row["avg"] is not None else None
        return rows, total

    async def admin_teacher_rating_entries(self, tid: int, offset: int = 0, limit: int = 6) -> tuple[list[dict], int]:
        """Одна строка на студента: общая оценка и число сохранённых критериев."""
        total = int(await self.db.scalar(
            "SELECT COUNT(*) FROM (SELECT user_id FROM ratings WHERE teacher_id = ? "
            "UNION SELECT user_id FROM teacher_rating_scores WHERE teacher_id = ?) x", tid, tid) or 0)
        rows = await self.db.fetchall(
            "SELECT x.user_id, u.username, u.tg_name, r.stars, "
            "COALESCE(s.score_count, 0) AS score_count, s.score_avg, "
            "COALESCE(r.updated_at, s.last_updated, 0) AS updated_at "
            "FROM (SELECT user_id FROM ratings WHERE teacher_id = ? "
            "UNION SELECT user_id FROM teacher_rating_scores WHERE teacher_id = ?) x "
            "LEFT JOIN users u ON u.id = x.user_id "
            "LEFT JOIN ratings r ON r.user_id = x.user_id AND r.teacher_id = ? "
            "LEFT JOIN (SELECT user_id, COUNT(*) AS score_count, AVG(stars) AS score_avg, "
            "MAX(updated_at) AS last_updated FROM teacher_rating_scores WHERE teacher_id = ? GROUP BY user_id) s "
            "ON s.user_id = x.user_id "
            "ORDER BY COALESCE(r.updated_at, s.last_updated, 0) DESC, x.user_id "
            "LIMIT ? OFFSET ?", tid, tid, tid, tid, max(1, min(50, limit)), max(0, offset))
        for row in rows:
            row["score_avg"] = float(row["score_avg"]) if row["score_avg"] is not None else None
        return rows, total

    async def delete_teacher_rating(self, uid: int, tid: int) -> bool:
        """Удалить одну оценку студента целиком: общий балл и все критерии преподавателя."""
        async with self.db.tx() as tx:
            exists = await tx.fetchone(
                "SELECT user_id FROM ratings WHERE user_id = ? AND teacher_id = ? "
                "UNION SELECT user_id FROM teacher_rating_scores WHERE user_id = ? AND teacher_id = ?",
                (uid, tid, uid, tid))
            if not exists:
                return False
            await tx.execute("DELETE FROM ratings WHERE user_id = ? AND teacher_id = ?", (uid, tid))
            await tx.execute("DELETE FROM teacher_rating_scores WHERE user_id = ? AND teacher_id = ?", (uid, tid))
        return True

    async def admin_teacher_reviews(self, tid: int, offset: int = 0, limit: int = 5) -> tuple[list[dict], int]:
        total = int(await self.db.scalar(
            "SELECT COUNT(*) FROM teacher_reviews WHERE teacher_id = ? AND comment <> ''", tid) or 0)
        rows = await self.db.fetchall(
            "SELECT r.id, r.user_id, r.comment, r.created_at, u.username, u.tg_name, "
            "(SELECT COUNT(*) FROM teacher_review_replies p WHERE p.review_id = r.id) AS reply_count "
            "FROM teacher_reviews r LEFT JOIN users u ON u.id = r.user_id "
            "WHERE r.teacher_id = ? AND r.comment <> '' ORDER BY r.created_at DESC, r.id DESC LIMIT ? OFFSET ?",
            tid, max(1, min(20, limit)), max(0, offset))
        return rows, total

    async def admin_teacher_review_replies(self, review_id: int, tid: int) -> list[dict]:
        return await self.db.fetchall(
            "SELECT p.id, p.user_id, p.reply, p.created_at, u.username, u.tg_name "
            "FROM teacher_review_replies p JOIN teacher_reviews r ON r.id = p.review_id "
            "LEFT JOIN users u ON u.id = p.user_id "
            "WHERE p.review_id = ? AND r.teacher_id = ? ORDER BY p.created_at ASC, p.id ASC",
            review_id, tid)

    async def delete_teacher_review_reply(self, reply_id: int, review_id: int, tid: int) -> bool:
        async with self.db.tx() as tx:
            row = await tx.fetchone(
                "SELECT p.id FROM teacher_review_replies p JOIN teacher_reviews r ON r.id = p.review_id "
                "WHERE p.id = ? AND p.review_id = ? AND r.teacher_id = ?",
                (reply_id, review_id, tid))
            if not row:
                return False
            await tx.execute("DELETE FROM teacher_review_replies WHERE id = ? AND review_id = ?",
                             (reply_id, review_id))
        return True

    async def teacher_rating_score_summary(self, tid: int) -> list[dict]:
        return await self.db.fetchall(
            "SELECT criterion, AVG(stars) AS avg, COUNT(*) AS cnt FROM teacher_rating_scores "
            "WHERE teacher_id = ? GROUP BY criterion ORDER BY criterion", tid)

    async def my_teacher_rating_scores(self, uid: int, tid: int) -> dict[str, int]:
        rows = await self.db.fetchall(
            "SELECT criterion, stars FROM teacher_rating_scores WHERE user_id = ? AND teacher_id = ?", uid, tid)
        return {r["criterion"]: int(r["stars"]) for r in rows}

    async def save_teacher_rating_comment(self, uid: int, tid: int, comment: str) -> None:
        comment = (comment or "").strip()[:600]
        if not comment:
            return
        await self.db.execute(
            "INSERT INTO teacher_rating_comments (user_id, teacher_id, comment, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (user_id, teacher_id) DO UPDATE SET comment = excluded.comment, created_at = excluded.created_at",
            uid, tid, comment, now_ts())
        await self.db.execute(
            "INSERT INTO teacher_reviews (user_id, teacher_id, comment, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (user_id, teacher_id) DO UPDATE SET comment = excluded.comment, created_at = excluded.created_at",
            uid, tid, comment, now_ts())

    async def public_teacher_rating_comments(self, tid: int, limit: int = 5) -> list[dict]:
        """Публичный запрос намеренно не выбирает user_id и любые идентификаторы автора."""
        return await self.db.fetchall(
            "SELECT comment, created_at FROM teacher_rating_comments WHERE teacher_id = ? "
            "AND comment <> '' ORDER BY created_at DESC LIMIT ?", tid, max(1, min(10, limit)))

    async def admin_teacher_rating_comments(self, tid: int) -> list[dict]:
        """Идентификаторы авторов доступны только административным обработчикам."""
        return await self.db.fetchall(
            "SELECT c.user_id, u.username, u.tg_name, c.comment, c.created_at "
            "FROM teacher_rating_comments c LEFT JOIN users u ON u.id = c.user_id "
            "WHERE c.teacher_id = ? ORDER BY c.created_at DESC", tid)

    async def public_teacher_reviews(self, tid: int, viewer_id: int, limit: int = 5) -> list[dict]:
        """Публичный список без полей автора; возвращает агрегаты реакций и выбор текущего читателя."""
        return await self.db.fetchall(
            """SELECT r.id, r.comment, r.created_at,
               (SELECT COUNT(*) FROM teacher_review_reactions x WHERE x.review_id = r.id AND x.reaction = 1) AS likes,
               (SELECT COUNT(*) FROM teacher_review_reactions x WHERE x.review_id = r.id AND x.reaction = -1) AS dislikes,
               (SELECT reaction FROM teacher_review_reactions x WHERE x.review_id = r.id AND x.user_id = ?) AS my_reaction
               FROM teacher_reviews r WHERE r.teacher_id = ? AND r.comment <> ''
               ORDER BY r.created_at DESC LIMIT ?""",
            viewer_id, tid, max(1, min(10, limit)))

    async def public_teacher_review_count(self, tid: int) -> int:
        return int(await self.db.scalar(
            "SELECT COUNT(*) FROM teacher_reviews WHERE teacher_id = ? AND comment <> ''", tid) or 0)

    async def public_teacher_review_reply_count(self, review_id: int) -> int:
        return int(await self.db.scalar(
            "SELECT COUNT(*) FROM teacher_review_replies WHERE review_id = ?", review_id) or 0)

    async def delete_teacher_review(self, review_id: int, tid: int) -> bool:
        """Удалить отзыв вместе с реакциями и ответами; проверка teacher_id защищает от чужого ID."""
        async with self.db.tx() as t:
            review = await t.fetchone(
                "SELECT user_id FROM teacher_reviews WHERE id = ? AND teacher_id = ?", (review_id, tid))
            if not review:
                return False
            await t.execute("DELETE FROM teacher_review_reactions WHERE review_id = ?", (review_id,))
            await t.execute("DELETE FROM teacher_review_replies WHERE review_id = ?", (review_id,))
            await t.execute("DELETE FROM teacher_rating_comments WHERE user_id = ? AND teacher_id = ?",
                            (review["user_id"], tid))
            await t.execute("DELETE FROM teacher_reviews WHERE id = ? AND teacher_id = ?", (review_id, tid))
        return True

    async def teacher_review(self, review_id: int, tid: int) -> dict | None:
        return await self.db.fetchone(
            "SELECT id, teacher_id, comment FROM teacher_reviews WHERE id = ? AND teacher_id = ?",
            review_id, tid)

    async def set_teacher_review_reaction(self, review_id: int, uid: int, reaction: int) -> tuple[int, int, int]:
        if reaction not in (-1, 1):
            raise ValueError("reaction")
        existing = await self.db.scalar(
            "SELECT reaction FROM teacher_review_reactions WHERE review_id = ? AND user_id = ?",
            review_id, uid)
        if existing is not None and int(existing) == reaction:
            await self.db.execute(
                "DELETE FROM teacher_review_reactions WHERE review_id = ? AND user_id = ?", review_id, uid)
            current = 0
        else:
            await self.db.execute(
                """INSERT INTO teacher_review_reactions (review_id, user_id, reaction, created_at)
                   VALUES (?, ?, ?, ?) ON CONFLICT (review_id, user_id)
                   DO UPDATE SET reaction = excluded.reaction, created_at = excluded.created_at""",
                review_id, uid, reaction, now_ts())
            current = reaction
        likes = int(await self.db.scalar(
            "SELECT COUNT(*) FROM teacher_review_reactions WHERE review_id = ? AND reaction = 1", review_id) or 0)
        dislikes = int(await self.db.scalar(
            "SELECT COUNT(*) FROM teacher_review_reactions WHERE review_id = ? AND reaction = -1", review_id) or 0)
        return likes, dislikes, current

    async def add_teacher_review_reply(self, review_id: int, uid: int, reply: str) -> None:
        reply = (reply or "").strip()
        if not reply or len(reply) > 600:
            raise ValueError("reply")
        await self.db.execute(
            "INSERT INTO teacher_review_replies (review_id, user_id, reply, created_at) VALUES (?, ?, ?, ?)",
            review_id, uid, reply, now_ts())

    async def public_teacher_review_replies(self, review_id: int, limit: int = 5) -> list[dict]:
        """Публичные ответы без идентификаторов авторов."""
        return await self.db.fetchall(
            "SELECT reply, created_at FROM teacher_review_replies WHERE review_id = ? "
            "ORDER BY created_at ASC LIMIT ?", review_id, max(1, min(10, limit)))

    async def admin_teacher_review_details(self, tid: int) -> list[dict]:
        """Личности авторов отзывов и ответов доступны только административному экрану."""
        return await self.db.fetchall(
            """SELECT r.id AS review_id, r.user_id AS review_user_id, ru.username AS review_username,
                      ru.tg_name AS review_tg_name, r.comment, r.created_at,
                      p.user_id AS reply_user_id, pu.username AS reply_username,
                      pu.tg_name AS reply_tg_name, p.reply, p.created_at AS reply_created_at
               FROM teacher_reviews r
               LEFT JOIN users ru ON ru.id = r.user_id
               LEFT JOIN teacher_review_replies p ON p.review_id = r.id
               LEFT JOIN users pu ON pu.id = p.user_id
               WHERE r.teacher_id = ? ORDER BY r.created_at DESC, p.created_at ASC""", tid)

    async def rate_teacher(self, uid: int, tid: int, stars: int, cooldown_days: int) -> tuple[str, int]:
        """('ok'|'same'|'cooldown', осталось_дней)."""
        if not 1 <= stars <= 5:
            raise ValueError("stars")
        now = now_ts()
        row = await self.db.fetchone("SELECT stars, updated_at FROM ratings WHERE user_id = ? AND teacher_id = ?", uid, tid)
        if row:
            if row["stars"] == stars:
                return "same", 0
            # Одна запись на пару пользователь/преподаватель (PRIMARY KEY) исключает
            # дополнительные голоса; повторная отправка обновляет его собственную оценку.
            # Ограничение по времени намеренно не применяется: студент может исправить ошибку.
        await self.db.execute(
            "INSERT INTO ratings (user_id, teacher_id, stars, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (user_id, teacher_id) DO UPDATE SET stars = excluded.stars, updated_at = excluded.updated_at",
            uid, tid, stars, now)
        return "ok", 0

    async def my_rating(self, uid: int, tid: int) -> int | None:
        v = await self.db.scalar("SELECT stars FROM ratings WHERE user_id = ? AND teacher_id = ?", uid, tid)
        return int(v) if v is not None else None

    async def user_ratings(self, uid: int) -> list[dict]:
        return await self.db.fetchall(
            "SELECT t.name AS name, r.stars AS stars, r.updated_at AS updated_at FROM ratings r "
            "JOIN teachers t ON t.id = r.teacher_id WHERE r.user_id = ? ORDER BY r.updated_at DESC", uid)

    async def set_teacher_hidden(self, tid: int, hidden: bool) -> None:
        await self.db.execute("UPDATE teachers SET hidden = ? WHERE id = ?", 1 if hidden else 0, tid)

    async def reset_ratings(self, tid: int) -> int:
        return await self.db.execute("DELETE FROM ratings WHERE teacher_id = ?", tid)

    # ================= задания =================
    async def add_hw(self, gid: int, subject: str, lesson_day: str | None, text: str, due_day: str | None,
                     author_id: int, status: str) -> int:
        return await self.db.insert(
            "INSERT INTO homework (group_id, subject, lesson_day, text, due_day, author_id, status, created_at, media_file_id, media_type, media_name) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL)", gid, subject, lesson_day, text, due_day, author_id, status, now_ts())

    async def update_hw(self, hid: int, *, text: str | None = None, media_file_id: str | None = None,
                        media_type: str | None = None, media_name: str | None = None) -> None:
        await self.db.execute("UPDATE homework SET text = COALESCE(?, text), media_file_id = COALESCE(?, media_file_id), media_type = COALESCE(?, media_type), media_name = COALESCE(?, media_name) WHERE id = ?", text, media_file_id, media_type, media_name, hid)

    async def hw_today_count(self, uid: int) -> int:
        return await self.count("homework", "author_id = ? AND created_at >= ?", uid, now_ts() - 86400)

    async def hw_creation_blocked(self, uid: int) -> bool:
        value = await self.db.scalar("SELECT hw_blocked FROM users WHERE id = ?", uid)
        return bool(value or 0)

    async def admin_homework_stats(self) -> dict[str, int]:
        now = now_ts()
        week_start = now - 7 * 86400
        return {
            "published": await self.count("homework", "status = 'approved'"),
            "last_day": await self.count("homework", "status = 'approved' AND created_at >= ?", now - 86400),
            "last_week": await self.count("homework", "status = 'approved' AND created_at >= ?", week_start),
            "authors_week": int(await self.db.scalar(
                "SELECT COUNT(DISTINCT author_id) FROM homework WHERE status = 'approved' AND created_at >= ?",
                week_start) or 0),
            "blocked_students": await self.count("users", "role = 'student' AND hw_blocked = 1"),
            "legacy_pending": await self.count("homework", "status = 'pending'"),
        }

    async def blocked_hw_users(self, limit: int = 10, offset: int = 0) -> tuple[list[dict], int]:
        total = await self.count("users", "role = 'student' AND hw_blocked = 1")
        rows = await self.db.fetchall(
            "SELECT u.id, u.fio, u.tg_name, u.username, g.name AS group_name "
            "FROM users u LEFT JOIN groups g ON g.id = u.group_id "
            "WHERE u.role = 'student' AND u.hw_blocked = 1 "
            "ORDER BY COALESCE(u.fio, u.tg_name, u.username, ''), u.id LIMIT ? OFFSET ?",
            limit, offset)
        return rows, total

    async def get_hw(self, hid: int) -> dict | None:
        return await self.db.fetchone("SELECT * FROM homework WHERE id = ?", hid)

    async def hw_list_counts(self, gid: int, uid: int, today_iso: str) -> dict[str, int]:
        row = await self.db.fetchone(
            """SELECT COUNT(*) AS total,
               COUNT(CASE WHEN EXISTS (
                   SELECT 1 FROM hw_done d WHERE d.user_id = ? AND d.hw_id = h.id
               ) THEN 1 END) AS done,
               COUNT(CASE WHEN NOT EXISTS (
                   SELECT 1 FROM hw_done d WHERE d.user_id = ? AND d.hw_id = h.id
               ) THEN 1 END) AS active,
               COUNT(CASE WHEN h.due_day IS NOT NULL AND h.due_day < ? AND NOT EXISTS (
                   SELECT 1 FROM hw_done d WHERE d.user_id = ? AND d.hw_id = h.id
               ) THEN 1 END) AS overdue
               FROM homework h WHERE h.group_id = ? AND h.status = 'approved'""",
            uid, uid, today_iso, uid, gid)
        return {key: int((row or {}).get(key) or 0) for key in ("total", "done", "active", "overdue")}

    async def list_hw(self, gid: int, today_iso: str, offset: int, limit: int,
                      uid: int | None = None, mode: str = "all") -> tuple[list[dict], int]:
        cond = "h.group_id = ? AND h.status = 'approved'"
        params: list[Any] = [gid]
        if uid is not None and mode == "active":
            cond += " AND NOT EXISTS (SELECT 1 FROM hw_done d WHERE d.user_id = ? AND d.hw_id = h.id)"
            params.append(uid)
        elif uid is not None and mode == "done":
            cond += " AND EXISTS (SELECT 1 FROM hw_done d WHERE d.user_id = ? AND d.hw_id = h.id)"
            params.append(uid)
        total = int(await self.db.scalar(f"SELECT COUNT(*) FROM homework h WHERE {cond}", *params) or 0)
        rows = await self.db.fetchall(
            f"SELECT h.* FROM homework h WHERE {cond} "
            "ORDER BY CASE WHEN h.due_day IS NOT NULL AND h.due_day < ? THEN 0 "
            "WHEN h.due_day IS NULL THEN 2 ELSE 1 END, h.due_day, h.id LIMIT ? OFFSET ?",
            *params, today_iso, limit, offset)
        return rows, total

    async def hw_for_day(self, gid: int, day: str) -> list[dict]:
        return await self.db.fetchall(
            "SELECT * FROM homework WHERE group_id = ? AND status = 'approved' AND lesson_day = ? ORDER BY id", gid, day)

    async def hw_today_summary(self, gid: int, day: str, limit: int = 4) -> tuple[list[dict], int]:
        """Задания, привязанные к сегодняшним парам или имеющие срок сегодня."""
        where = ("group_id = ? AND status = 'approved' "
                 "AND (lesson_day = ? OR due_day = ?)")
        total = int(await self.db.scalar(f"SELECT COUNT(*) FROM homework WHERE {where}", gid, day, day) or 0)
        rows = await self.db.fetchall(
            f"SELECT * FROM homework WHERE {where} "
            "ORDER BY CASE WHEN due_day = ? THEN 0 ELSE 1 END, id LIMIT ?",
            gid, day, day, day, max(1, min(int(limit), 10)))
        return rows, total

    async def hw_counts_for_day(self, gid: int, day: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for h in await self.hw_for_day(gid, day):
            out[h["subject"]] = out.get(h["subject"], 0) + 1
        return out

    async def hw_for_subject(self, gid: int, subject: str, today_iso: str, limit: int = 5) -> list[dict]:
        return await self.db.fetchall(
            "SELECT * FROM homework WHERE group_id = ? AND subject = ? AND status = 'approved' "
            "AND (due_day IS NULL OR due_day >= ?) ORDER BY id DESC LIMIT ?", gid, subject, today_iso, limit)

    async def pending_hw(self, gid: int | None, limit: int = 10, offset: int = 0) -> tuple[list[dict], int]:
        if gid is None:
            cond, params = "status = 'pending'", []
        else:
            cond, params = "status = 'pending' AND group_id = ?", [gid]
        total = int(await self.db.scalar(f"SELECT COUNT(*) FROM homework WHERE {cond}", *params) or 0)
        rows = await self.db.fetchall(f"SELECT * FROM homework WHERE {cond} ORDER BY id LIMIT ? OFFSET ?",
                                      *params, limit, offset)
        return rows, total

    async def set_hw_status(self, hid: int, status: str, by: int | None) -> None:
        await self.db.execute("UPDATE homework SET status = ?, decided_by = ? WHERE id = ?", status, by, hid)

    async def toggle_hw_done(self, uid: int, hid: int) -> bool:
        n = await self.db.execute("DELETE FROM hw_done WHERE user_id = ? AND hw_id = ?", uid, hid)
        if n:
            return False
        await self.db.execute("INSERT INTO hw_done (user_id, hw_id) VALUES (?, ?) ON CONFLICT DO NOTHING", uid, hid)
        return True

    async def hw_done_set(self, uid: int, hids: list[int]) -> set[int]:
        if not hids:
            return set()
        rows = await self.db.fetchall(
            "SELECT hw_id FROM hw_done WHERE user_id = ? AND hw_id IN (" + ",".join("?" * len(hids)) + ")", uid, *hids)
        return {r["hw_id"] for r in rows}

    # ================= заявки старост =================
    async def request_for_user(self, uid: int) -> dict | None:
        return await self.db.fetchone("SELECT * FROM head_requests WHERE user_id = ? ORDER BY id DESC LIMIT 1", uid)

    async def create_request(self, uid: int, gid: int | None) -> int:
        return await self.db.insert(
            "INSERT INTO head_requests (user_id, group_id, status, created_at) VALUES (?, ?, 'pending', ?)",
            uid, gid, now_ts())

    async def get_request(self, rid: int) -> dict | None:
        return await self.db.fetchone("SELECT * FROM head_requests WHERE id = ?", rid)

    async def pending_requests(self, limit: int = 10) -> list[dict]:
        return await self.db.fetchall(
            "SELECT * FROM head_requests WHERE status = 'pending' ORDER BY id LIMIT ?", limit)

    async def decide_request(self, rid: int, status: str, by: int | None) -> bool:
        n = await self.db.execute(
            "UPDATE head_requests SET status = ?, decided_by = ? WHERE id = ? AND status = 'pending'", status, by, rid)
        return n > 0

    # ================= чаты =================
    async def get_chat(self, chat_id: int) -> dict | None:
        return await self.db.fetchone("SELECT * FROM chats WHERE chat_id = ?", chat_id)

    async def upsert_chat(self, chat_id: int, title: str | None, group_id: int | None, added_by: int | None) -> dict:
        existing = await self.get_chat(chat_id)
        if existing is None:
            await self.db.execute(
                "INSERT INTO chats (chat_id, title, group_id, added_by, active) VALUES (?, ?, ?, ?, 1) "
                "ON CONFLICT (chat_id) DO NOTHING", chat_id, title, group_id, added_by)
        else:
            await self.db.execute("UPDATE chats SET title = ?, active = 1 WHERE chat_id = ?", title, chat_id)
            if group_id is not None and existing["group_id"] is None:
                await self.db.execute("UPDATE chats SET group_id = ?, added_by = ? WHERE chat_id = ?",
                                      group_id, added_by, chat_id)
        return await self.get_chat(chat_id)  # type: ignore[return-value]

    async def update_chat(self, chat_id: int, **fields: Any) -> None:
        bad = set(fields) - CHAT_COLS
        if bad or not fields:
            raise ValueError(f"недопустимые поля: {bad}")
        sets = ", ".join(f"{k} = ?" for k in fields)
        await self.db.execute(f"UPDATE chats SET {sets} WHERE chat_id = ?", *fields.values(), chat_id)

    async def chats_for_group(self, gid: int) -> list[dict]:
        return await self.db.fetchall("SELECT * FROM chats WHERE group_id = ? AND active = 1", gid)

    async def evening_chats(self) -> list[dict]:
        return await self.db.fetchall(
            "SELECT * FROM chats WHERE active = 1 AND notifications_on = 1 AND evening_on = 1 AND group_id IS NOT NULL")

    # ================= закрепы в чатах =================
    async def add_pin(self, chat_id: int, message_id: int, unpin_at: int) -> None:
        await self.db.execute("INSERT INTO pinned_messages (chat_id, message_id, unpin_at) VALUES (?, ?, ?)",
                              chat_id, message_id, unpin_at)

    async def due_pins(self, now: int) -> list[dict]:
        return await self.db.fetchall(
            "SELECT id, chat_id, message_id FROM pinned_messages WHERE unpin_at <= ? ORDER BY id LIMIT 50", now)

    async def delete_pin(self, pin_id: int) -> None:
        await self.db.execute("DELETE FROM pinned_messages WHERE id = ?", pin_id)

    # ================= журнал и служебное =================
    async def audit(self, actor: int | None, action: str, details: str = "") -> None:
        await self.db.execute("INSERT INTO audit (ts, actor, action, details) VALUES (?, ?, ?, ?)",
                              now_ts(), actor, action, details[:500], volatile=True)

    async def unanswered_questions(self, since: int, limit: int = 25) -> tuple[list[dict], int]:
        """Вопросы, на которые бот ответил «Не понял», — без того, кто спрашивал.
        Одинаковые по смыслу («Когда физика?» и «когда физика») склеиваются в одну строку."""
        rows = await self.db.fetchall(
            "SELECT detail, created_at FROM analytics_events WHERE event = 'unanswered' AND created_at >= ?", since)
        groups: dict[str, dict] = {}
        for r in rows:
            text = " ".join(str(r["detail"] or "").split())
            key = text.lower().strip(" ?!.,…")
            if not key:
                continue
            g = groups.setdefault(key, {"text": text, "n": 0, "last": 0})
            g["n"] += 1
            if int(r["created_at"]) >= g["last"]:
                g["last"], g["text"] = int(r["created_at"]), text
        top = sorted(groups.values(), key=lambda g: (-g["n"], -g["last"]))
        return top[:limit], len(rows)

    async def list_audit(self, limit: int = 15, actions: tuple[str, ...] = ()) -> list[dict]:
        if not actions:
            return await self.db.fetchall("SELECT * FROM audit ORDER BY id DESC LIMIT ?", limit)
        # префиксы: ("hw_",) найдёт hw_edit, hw_delete и т.д.
        where = " OR ".join("action LIKE ?" for _ in actions)
        return await self.db.fetchall(f"SELECT * FROM audit WHERE {where} ORDER BY id DESC LIMIT ?",
                                      *[f"{a}%" for a in actions], limit)

    async def first_time(self, key: str) -> bool:
        n = await self.db.execute("INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                                  key, now_ts(), volatile=True)
        return n > 0

    async def cleanup_notif_log(self) -> None:
        await self.db.execute("DELETE FROM notif_log WHERE ts < ?", now_ts() - 5 * 86400, volatile=True)

    # ================= справочник преподавателей вуза =================
    async def replace_directory(self, staff: list[dict], units: list[dict]) -> None:
        """Полностью заменяет справочник (staff: name, unit, url, position; units: name, room, url)."""
        now = now_ts()
        async with self.db.tx() as t:
            existing = await t.fetchall("SELECT name, photo_url FROM staff")
            existing_photos = {
                " ".join((row["name"] or "").casefold().replace("ё", "е").split()): row.get("photo_url") or ""
                for row in existing if row.get("photo_url")
            }
            await t.execute("DELETE FROM staff")
            await t.execute("DELETE FROM units")
            seen: set[str] = set()
            for u in units:
                key = " ".join(u["name"].lower().replace("ё", "е").split())
                if not key or key in seen:
                    continue
                seen.add(key)
                await t.execute("INSERT INTO units (name, norm, room, url, updated_at) VALUES (?, ?, ?, ?, ?)",
                                (" ".join(u["name"].split()), key, u.get("room", ""), u.get("url", ""), now))
            rows = []
            for s_ in staff:
                surname, initials = name_parts(s_["name"])
                if surname:
                    normalized_name = " ".join(s_["name"].casefold().replace("ё", "е").split())
                    photo_url = s_.get("photo_url") or existing_photos.get(normalized_name, "")
                    rows.append((" ".join(s_["name"].split()), surname, initials, s_.get("unit", ""),
                                 s_.get("url", ""), s_.get("position", ""), photo_url, now))
            if rows:
                await t.executemany("INSERT INTO staff (name, surname, initials, unit, url, position, photo_url, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
        self._known = None

    async def update_staff_positions(self, staff: list[dict]) -> int:
        """Сохраняет должности из официального реестра, не удаляя подразделения и другие данные."""
        now = now_ts()
        changed = 0
        async with self.db.tx() as t:
            existing = await t.fetchall("SELECT id, name FROM staff")
            by_name: dict[str, list[int]] = {}
            for row in existing:
                key = " ".join((row["name"] or "").casefold().replace("ё", "е").split())
                by_name.setdefault(key, []).append(int(row["id"]))
            for item in staff:
                name = " ".join((item.get("name") or "").split())
                position = " ".join((item.get("position") or "").split())
                if not name or not position:
                    continue
                key = " ".join(name.casefold().replace("ё", "е").split())
                ids = by_name.get(key, [])
                unit_name = " ".join((item.get("unit") or "").split())
                profile_url = item.get("url") or ""
                if ids:
                    for staff_id in ids:
                        await t.execute(
                            "UPDATE staff SET position = ?, "
                            "unit = CASE WHEN ? <> '' THEN ? ELSE unit END, "
                            "url = CASE WHEN ? <> '' THEN ? ELSE url END, "
                            "photo_url = CASE WHEN ? <> '' THEN ? ELSE photo_url END, updated_at = ? WHERE id = ?",
                            (position, unit_name, unit_name, profile_url, profile_url,
                             item.get("photo_url") or "", item.get("photo_url") or "", now, staff_id))
                else:
                    surname, initials = name_parts(name)
                    if not surname:
                        continue
                    await t.execute(
                        "INSERT INTO staff (name, surname, initials, unit, url, position, photo_url, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (name, surname, initials, unit_name, profile_url, position,
                         item.get("photo_url") or "", now),
                    )
                    by_name[key] = []
                changed += 1
                if unit_name:
                    unit_key = " ".join(unit_name.lower().replace("ё", "е").split())
                    await t.execute(
                        "INSERT INTO units (name, norm, room, url, updated_at) VALUES (?, ?, '', ?, ?) "
                        "ON CONFLICT (norm) DO UPDATE SET "
                        "url = CASE WHEN excluded.url <> '' THEN excluded.url ELSE units.url END, "
                        "updated_at = excluded.updated_at",
                        (unit_name, unit_key, item.get("unit_url") or "", now),
                    )
        self._known = None
        self._fio_ctx = None
        return changed

    async def find_staff(self, surname: str, initials: str = "") -> list[dict]:
        rows = await self.db.fetchall("SELECT * FROM staff ORDER BY name")
        q = (surname.lower().replace("ё", "е"), initials)
        return [r for r in rows if surname_close(q[0], r["surname"]) and same_person((r["surname"], r["initials"]), (r["surname"], q[1]))]

    async def get_unit(self, name: str) -> dict | None:
        key = " ".join((name or "").lower().replace("ё", "е").split())
        return await self.db.fetchone("SELECT * FROM units WHERE norm = ?", key)

    async def directory_counts(self) -> tuple[int, int, int]:
        n_staff = await self.count("staff")
        n_units = await self.count("units")
        n_rooms = await self.count("units", "room <> ''")
        return n_staff, n_units, n_rooms

    async def known_surnames(self) -> set[str]:
        if getattr(self, "_known", None) and time.time() - self._known[0] < 300:
            return self._known[1]
        rows = await self.db.fetchall("SELECT DISTINCT surname FROM staff")
        names = {r["surname"] for r in rows}
        for r in await self.db.fetchall("SELECT norm FROM teachers"):
            names.add(r["norm"].split(" ")[0])
        self._known = (time.time(), names)
        return names

    async def fio_context(self) -> FioContext:
        """Данные для проверки ФИО: реальные фамилии (справочник, расписание, подтверждённые студенты) и преподаватели."""
        cached = getattr(self, "_fio_ctx", None)
        if cached and time.time() - cached[0] < 120:
            base = cached[1]
        else:
            known: set[str] = set()
            for sn in await self.known_surnames():
                known |= surname_keys(sn)
            for r in await self.db.fetchall("SELECT fio FROM users WHERE fio_status = 'verified' AND fio IS NOT NULL"):
                words = (r["fio"] or "").split()
                if words:
                    known |= surname_keys(words[0])
            pairs: set[tuple[str, str]] = set()
            for r in await self.db.fetchall("SELECT surname, initials FROM staff"):
                pairs.add(((r["surname"] or "").lower().replace("ё", "е"),
                           (r["initials"] or "").lower().replace("ё", "е").replace(".", "").replace(" ", "")))
            for r in await self.db.fetchall("SELECT norm FROM teachers"):
                toks = (r["norm"] or "").split(" ")
                if toks and toks[0]:
                    pairs.add((toks[0], "".join(toks[1:])))
            base = FioContext(frozenset(known), frozenset(pairs))
            self._fio_ctx = (time.time(), base)
        return replace(base, require_known_surname=self.flag("fio_need_known_surname"))

    async def fio_duplicate(self, group_id: int | None, fio: str, uid: int) -> bool:
        """В той же группе уже есть другой аккаунт с таким же ФИО (без учёта регистра, «ё» и рода фамилии)."""
        if not group_id or not fio:
            return False
        key = fio_key(fio)
        rows = await self.db.fetchall(
            "SELECT fio FROM users WHERE group_id = ? AND id <> ? AND fio IS NOT NULL", group_id, uid)
        return any(fio_key(r["fio"]) == key for r in rows)

    async def fio_changes_since(self, uid: int, since: int) -> int:
        return int(await self.db.scalar(
            "SELECT COUNT(*) FROM audit WHERE actor = ? AND action = 'fio_changed' AND ts >= ?", uid, since) or 0)

    async def teacher_lessons(self, surname: str, initials: str, d1: str, d2: str) -> list[dict]:
        """Занятия преподавателя у всех групп с учётом отмен, предложенных в групповых чатах."""
        rows = await self.db.fetchall(
            "SELECT l.*, g.name AS gname FROM lessons l JOIN groups g ON g.id = l.group_id "
            "WHERE l.day >= ? AND l.day <= ? AND l.teacher <> '' ORDER BY l.day, l.start_t, l.num", d1, d2)
        want = (surname, initials)
        out = [r for r in rows if any(same_person(name_parts(n), want) for n in split_teachers(r["teacher"]))]
        gids = sorted({int(r["group_id"]) for r in out})
        if gids:
            changes = await self.db.fetchall(
                "SELECT group_id, day, lesson_num, action, subject, author_label FROM group_schedule_changes "
                "WHERE group_id IN (" + ",".join("?" * len(gids)) + ") AND day >= ? AND day <= ? AND status = 'applied' "
                "AND action IN ('cancel', 'move')", *gids, d1, d2)
            for lesson in out:
                for change in changes:
                    if (int(lesson["group_id"]) == int(change["group_id"]) and lesson["day"] == change["day"]
                            and lesson["subject"].casefold() == change["subject"].casefold()
                            and (change["action"] == "move" or int(lesson["num"]) == int(change["lesson_num"]))):
                        lesson["cancelled"] = True
                        lesson["change_author"] = change["author_label"]
                        break
        return out

    # ================= вопросы, ожидающие ответа в чатах =================
    async def add_pending(self, chat_id: int, message_id: int, user_id: int, text: str, intent: str, due_at: int) -> int:
        return await self.db.insert(
            "INSERT INTO pending_questions (chat_id, message_id, user_id, text, intent, created_at, due_at, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'wait')", chat_id, message_id, user_id, text[:300], intent, now_ts(), due_at)

    async def pending_for_chat(self, chat_id: int) -> list[dict]:
        # Учитываем и короткую фазу отправки: иначе новый вопрос может пройти
        # параллельно с уже взятым в работу таким же вопросом.
        return await self.db.fetchall(
            "SELECT * FROM pending_questions WHERE chat_id = ? AND status IN ('wait', 'sending') ORDER BY created_at",
            chat_id)

    async def pending_due(self, now: int) -> list[dict]:
        # sending с истёкшей арендой — восстановление после перезапуска во время отправки.
        return await self.db.fetchall(
            "SELECT * FROM pending_questions WHERE status IN ('wait', 'sending') AND due_at <= ? "
            "ORDER BY due_at LIMIT 50", now)

    async def claim_pending(self, pid: int, now: int) -> bool:
        # Атомарная аренда на 5 минут защищает от двойной отправки и позволяет
        # автоматически повторить задачу, если процесс завершился посреди отправки.
        n = await self.db.execute(
            "UPDATE pending_questions SET status = 'sending', due_at = ? WHERE id = ? "
            "AND ((status = 'wait' AND due_at <= ?) OR (status = 'sending' AND due_at <= ?))",
            now + 300, pid, now, now, volatile=True)
        return n > 0

    async def finish_pending(self, pid: int, delivered: bool, retry_at: int | None = None) -> bool:
        if delivered:
            n = await self.db.execute(
                "UPDATE pending_questions SET status = 'sent' WHERE id = ? AND status = 'sending'",
                pid, volatile=True)
        else:
            n = await self.db.execute(
                "UPDATE pending_questions SET status = 'wait', due_at = ? WHERE id = ? AND status = 'sending'",
                retry_at if retry_at is not None else now_ts() + 60, pid, volatile=True)
        return n > 0

    async def cancel_pending_for_chat(self, chat_id: int) -> int:
        return await self.db.execute(
            "UPDATE pending_questions SET status = 'cancelled' WHERE chat_id = ? AND status IN ('wait', 'sending')",
            chat_id, volatile=True)

    async def set_pending_status(self, pid: int, status: str) -> bool:
        n = await self.db.execute(
            "UPDATE pending_questions SET status = ? WHERE id = ? AND status IN ('wait', 'sending')",
            status, pid, volatile=True)
        return n > 0

    async def purge_pending(self) -> None:
        await self.db.execute("DELETE FROM pending_questions WHERE created_at < ?", now_ts() - 2 * 86400, volatile=True)

    # ---- состояние диалога (переживает перезапуск) ----
    async def get_state(self, uid: int) -> tuple[str | None, dict]:
        row = await self.db.fetchone("SELECT state, data, ts FROM fsm WHERE user_id = ?", uid)
        if not row or now_ts() - int(row["ts"]) > 6 * 3600:
            return None, {}
        try:
            return row["state"], json.loads(row["data"])
        except ValueError:
            return row["state"], {}

    async def set_state(self, uid: int, state: str, data: dict | None = None) -> None:
        await self.db.execute(
            "INSERT INTO fsm (user_id, state, data, ts) VALUES (?, ?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET "
            "state = excluded.state, data = excluded.data, ts = excluded.ts",
            uid, state, json.dumps(data or {}, ensure_ascii=False), now_ts(), volatile=True)

    async def clear_state(self, uid: int) -> None:
        await self.db.execute("DELETE FROM fsm WHERE user_id = ?", uid, volatile=True)

    async def purge_old(self) -> None:
        await self.db.execute("DELETE FROM fsm WHERE ts < ?", now_ts() - 86400, volatile=True)
        await self.purge_pending()
        await self.db.execute("DELETE FROM lessons WHERE day < ?", iso(local_today() - timedelta(days=150)),
                              volatile=True)
        # Счётчики сообщений копятся быстрее всего, а смотрят их только за последнюю неделю.
        # События про чаты (кто и когда добавил бота) и audit не трогаем: они нужны карточкам
        # в админке, а в audit ещё и ручные подтверждения ФИО для автопроверки.
        await self.db.execute("DELETE FROM analytics_events WHERE event IN ('command', 'callback', 'message', 'unanswered') AND created_at < ?",
                              now_ts() - 180 * 86400, volatile=True)

    # ---- стоп-листы ФИО ----
    async def add_stopword(self, word: str, kind: str) -> None:
        w = word.lower().replace("ё", "е").strip()
        if w:
            await self.db.execute(
                "INSERT INTO stopwords (word, kind) VALUES (?, ?) ON CONFLICT (word) DO UPDATE SET kind = excluded.kind", w, kind)

    async def del_stopword(self, word: str) -> None:
        await self.db.execute("DELETE FROM stopwords WHERE word = ?", word.lower().replace("ё", "е").strip())

    async def stoplists(self) -> tuple[frozenset[str], frozenset[str]]:
        rows = await self.db.fetchall("SELECT word, kind FROM stopwords")
        stop = frozenset(r["word"] for r in rows if r["kind"] == "stub")
        bad = frozenset(r["word"] for r in rows if r["kind"] == "bad")
        return stop, bad

    async def list_stopwords(self) -> list[dict]:
        return await self.db.fetchall("SELECT word, kind FROM stopwords ORDER BY kind, word")

    # ================= бэкап =================
    # Фото на фоне виджетов в бэкап не кладём: JPEG почти не сжимается, и уже пара десятков фото
    # раздула бы файл за лимиты Telegram (5 МБ на восстановление, 20 МБ на скачивание ботом).
    # Восстановление пропускает таблицы, которых нет в файле, — фоны в базе остаются как были.
    BACKUP_SKIP = ("widget_backgrounds",)

    async def dump(self) -> dict:
        tables: dict[str, list[dict]] = {}
        async with self.db.snapshot() as t:
            for name in TABLES:
                if name == "meta" or name in self.BACKUP_SKIP:
                    continue
                tables[name] = await t.fetchall(f"SELECT * FROM {name}")
        return {"format": 1, "created": now_ts(), "tables": tables}

    async def table_counts(self) -> dict[str, int]:
        return {name: await self.count(name) for name in TABLES if name != "meta"}

    async def restore(self, data: dict) -> dict[str, int]:
        if data.get("format") != 1 or "tables" not in data:
            raise ValueError("Неизвестный формат бэкапа")
        counts: dict[str, int] = {}
        tables = data["tables"]
        async with self.db.tx() as t:
            for name in TABLES:
                if name == "meta" or name not in tables:
                    continue
                await t.execute(f"DELETE FROM {name}")
                rows = tables[name]
                counts[name] = len(rows)
                # строки одной таблицы почти всегда с одинаковым набором колонок —
                # вставляем пачками, иначе восстановление большой базы тянется минутами
                batches: dict[tuple[str, ...], list[list]] = {}
                for row in rows:
                    cols = tuple(row.keys())
                    batches.setdefault(cols, []).append([row[c] for c in cols])
                for cols, values in batches.items():
                    if not all(re.fullmatch(r"[a-z_]+", c) for c in cols):
                        raise ValueError("Недопустимое имя колонки в бэкапе")
                    sql = f"INSERT INTO {name} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
                    await t.executemany(sql, values)
            if self.db.kind == "pg":
                for name in SERIAL_TABLES:
                    await t.execute(
                        f"SELECT setval(pg_get_serial_sequence('{name}', 'id'), COALESCE((SELECT MAX(id) FROM {name}), 0) + 1, false)")
        await self.load_settings()
        self._invalidate_catalog()
        return counts

    async def is_empty(self) -> bool:
        return await self.count("users") == 0 and await self.count("lessons") == 0
