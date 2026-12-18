"""Уведомления: вечерняя сводка, напоминания перед парой, изменения расписания, сводки в чатах."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from app import timeutil as tu
from app.bot.core import Btn, Screen
from app.db.repo import ApplyResult, Repo, name_parts, split_teachers
from app.services.names import same_person
from app.services import format as fm

log = logging.getLogger(__name__)

SendFn = Callable[[int, Screen], Awaitable[bool | None]]
PinFn = Callable[[int, Screen, int], Awaitable[bool]]  # chat_id, экран, когда открепить (unix-время)
CATCHUP_MIN = 180        # не отправлять вечернюю сводку, если с запланированного времени прошло больше 3 часов
BREAK_FOR_REMINDER = 40  # напоминать перед парой, если до неё не было занятий минимум 40 минут
WEEK_DIGEST_AT = 7 * 60 + 30  # сводка преподавателю на неделю — по понедельникам в 7:30
WINDOW_MIN = 40               # перерыв дольше этого — уже «окно», а не перемена


def _parity(repo: Repo, d) -> str | None:
    s = repo.setting("parity_anchor")
    try:
        return tu.week_parity(d, tu.parse_iso(s)) if s else None
    except ValueError:
        return None


class Notifier:
    def __init__(self, repo: Repo, send: SendFn, pin: PinFn | None = None):
        self.repo, self.send, self.pin = repo, send, pin
        self._changes_lock = asyncio.Lock()

    async def _deliver(self, chat_id: int, screen: Screen) -> bool:
        # None keeps compatibility with simple test senders; False means Telegram
        # explicitly reported that the message was not delivered.
        return (await self.send(chat_id, screen)) is not False

    async def tick(self, now: datetime | None = None) -> None:
        now = now or tu.now_local()
        await self._evening(now)
        await self._before_lesson(now)
        await self._session_reminders(now)
        await self._teacher_evening(now)
        await self._teacher_before_lesson(now)
        await self._teacher_week(now)
        await self._chat_evening(now)

    async def _session_reminders(self, now: datetime) -> None:
        """Напоминает в выбранный пользователем срок; подписка включается вручную."""
        users = await self.repo.db.fetchall(
            "SELECT id, group_id, subgroup, session_notify_days FROM users "
            "WHERE session_notify = 1 AND n_enabled = 1 AND group_id IS NOT NULL "
            "AND banned = 0 AND bot_blocked = 0 AND role <> 'teacher'"
        )
        if not users:
            return

        kinds = ("экзамен", "зачет", "дифференц", "консультац", "аттестация")
        today = tu.iso(now.date())
        cache: dict[int, list[dict]] = {}
        for user in users:
            gid = int(user["group_id"])
            if gid not in cache:
                cache[gid] = await self.repo.upcoming_kind(gid, today, kinds, 100)
                imported = await self.repo.upcoming_session_events(gid, today, 100)
                cache[gid].extend(imported)
            for lesson in cache[gid]:
                if lesson.get("cancelled"):
                    continue
                if (lesson.get("subgroup") is not None and user.get("subgroup") is not None
                        and lesson["subgroup"] != user["subgroup"]):
                    continue
                days_left = (tu.parse_iso(lesson["day"]) - now.date()).days
                raw_lead_days = str(user.get("session_notify_days", "3,1") or "3,1")
                lead_days = {int(value) for value in raw_lead_days.split(",") if value in ("0", "1", "3", "7")}
                if not lead_days:
                    lead_days = {1, 3}
                if days_left not in lead_days:
                    continue
                uid = int(user["id"])
                event_prefix = "file:" if lesson.get("source") else ""
                key = f"session:{event_prefix}{uid}:{lesson['id']}:{days_left}"
                if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                    continue

                lead = {0: "сегодня", 1: "завтра", 3: "через 3 дня", 7: "через 7 дней"}[days_left]
                text = (f"🎓 <b>До сессии {lead}</b>\n\n"
                        f"📅 <b>{tu.DAYS_FULL[tu.parse_iso(lesson['day']).weekday()]}, "
                        f"{tu.fmt_date(tu.parse_iso(lesson['day']))}</b>\n"
                        + ("\n".join(fm._lesson_compact_lines(lesson))
                           if (lesson.get("start_t") and lesson.get("end_t"))
                           or (lesson.get("start") and lesson.get("end")) else
                           f"• <b>{fm.esc(lesson.get('kind') or 'Аттестация')}</b> · {fm.esc(lesson['subject'])}"
                           + (f"\nВремя: {fm.esc(lesson.get('start_t') or lesson.get('start') or lesson.get('end_t') or lesson.get('end'))}"
                              if (lesson.get("start_t") or lesson.get("start") or lesson.get("end_t") or lesson.get("end")) else "")))
                screen = Screen(text, [[Btn("🎓 Моя сессия", "me:session")]], rich=True)
                if await self._deliver(uid, screen):
                    await self.repo.db.execute(
                        "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                        key, tu.now_ts(), volatile=True)

    async def _teacher_accounts(self) -> list[dict]:
        return await self.repo.db.fetchall(
            "SELECT u.id, u.n_enabled, u.n_evening, u.n_evening_time, u.n_before, u.n_changes, "
            "ta.teacher_id, t.name FROM users u JOIN teacher_accounts ta ON ta.user_id = u.id "
            "JOIN teachers t ON t.id = ta.teacher_id "
            "WHERE u.role = 'teacher' AND u.banned = 0 AND u.bot_blocked = 0 AND t.hidden = 0")

    @staticmethod
    def _teacher_schedule_text(title: str, lessons: list[dict]) -> str:
        lines = [title]
        for lesson in lessons:
            lines.append(f"\n📅 <b>{tu.fmt_date(tu.parse_iso(lesson['day']))}</b>")
            lines.extend(fm._lesson_compact_lines(lesson))
            if lesson.get("gname"):
                lines.append(f"👥 Группа: {fm.esc(lesson['gname'])}")
        return "\n".join(lines)

    async def _teacher_evening(self, now: datetime) -> None:
        minutes = now.hour * 60 + now.minute
        today_iso = tu.iso(now.date())
        tomorrow = now.date() + timedelta(days=1)
        for teacher in await self._teacher_accounts():
            if not teacher["n_enabled"] or not teacher["n_evening"]:
                continue
            scheduled = tu.hhmm_to_min(teacher["n_evening_time"])
            if scheduled is None or not (scheduled <= minutes < scheduled + CATCHUP_MIN):
                continue
            key = f"tev:{teacher['id']}:{today_iso}"
            if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                continue
            surname, initials = name_parts(teacher["name"])
            lessons = await self.repo.teacher_lessons(surname, initials, tu.iso(tomorrow), tu.iso(tomorrow))
            lessons = [lesson for lesson in lessons if not lesson.get("cancelled")]
            if not lessons:
                continue
            text = self._teacher_schedule_text("🌙 <b>Ваше расписание на завтра</b>", lessons)
            if not await self._deliver(teacher["id"], Screen(text, [[Btn("📅 Открыть расписание", "p:day:tom")]], rich=True)):
                continue
            await self.repo.db.execute(
                "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                key, tu.now_ts(), volatile=True)

    @staticmethod
    def teacher_week_text(monday, lessons: list[dict]) -> str | None:
        """Сводка на неделю: по дням — сколько пар, с какого по какое время, окна и аудитории.
        Поток из нескольких групп в одно время — это одна пара, а не две."""
        by_day: dict[str, dict[str, dict]] = {}
        for lesson in lessons:
            if lesson.get("cancelled"):
                continue
            slot = by_day.setdefault(lesson["day"], {}).setdefault(lesson["start_t"], dict(lesson, rooms=set()))
            if lesson.get("room"):
                slot["rooms"].add(lesson["room"])
        if not by_day:
            return None
        total = sum(len(v) for v in by_day.values())
        sunday = monday + timedelta(days=6)
        span = (f"{monday.day}–{sunday.day} {tu.MONTHS_GEN[sunday.month - 1]}" if monday.month == sunday.month
                else f"{monday.day} {tu.MONTHS_GEN[monday.month - 1]} – {sunday.day} {tu.MONTHS_GEN[sunday.month - 1]}")
        work_days = len(by_day)
        lines = [f"🗓 <b>Ваша неделя · {span}</b>",
                 f"{fm.plural(total, 'пара', 'пары', 'пар')} за {fm.plural(work_days, 'день', 'дня', 'дней')}", ""]
        free = []
        for i in range(6):
            d = monday + timedelta(days=i)
            slots = sorted(by_day.get(tu.iso(d), {}).values(), key=lambda s: s["start_t"])
            if not slots:
                free.append(tu.DAYS_SHORT[i])
                continue
            n = len(slots)
            lines.append(f"<b>{tu.DAYS_SHORT[i]}, {d:%d.%m}</b> — {fm.plural(n, 'пара', 'пары', 'пар')}, "
                         f"{slots[0]['start_t']}–{slots[-1]['end_t']}")
            extra = []
            for a, b in zip(slots, slots[1:]):
                gap = (tu.hhmm_to_min(b["start_t"]) or 0) - (tu.hhmm_to_min(a["end_t"]) or 0)
                if gap > WINDOW_MIN:
                    extra.append(f"☕ окно {a['end_t']}–{b['start_t']}")
            rooms: list[str] = []
            for s in slots:
                for room in sorted(s["rooms"]):
                    if room not in rooms:
                        rooms.append(room)
            if rooms:
                extra.append("📍 " + ", ".join(fm.esc(r) for r in rooms))
            if extra:
                lines.append("   " + " · ".join(extra))
        if free:
            lines += ["", "Без пар: " + ", ".join(free)]
        lines += ["", "<i>Приходит по понедельникам утром. Отключается вместе со «Сводкой на завтра» в уведомлениях.</i>"]
        return "\n".join(lines)

    async def _teacher_week(self, now: datetime) -> None:
        if not self.repo.flag("teacher_week_digest") or now.weekday() != 0:
            return
        minutes = now.hour * 60 + now.minute
        if not (WEEK_DIGEST_AT <= minutes < WEEK_DIGEST_AT + CATCHUP_MIN):
            return
        monday = now.date()
        for teacher in await self._teacher_accounts():
            if not teacher["n_enabled"] or not teacher["n_evening"]:
                continue
            key = f"twk:{teacher['id']}:{tu.iso(monday)}"
            if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                continue
            surname, initials = name_parts(teacher["name"])
            lessons = await self.repo.teacher_lessons(surname, initials, tu.iso(monday), tu.iso(monday + timedelta(days=6)))
            text = self.teacher_week_text(monday, lessons)
            if text is None:
                continue  # пустую неделю не присылаем
            if not await self._deliver(teacher["id"], Screen(text, [[Btn("📅 Открыть неделю", "p:week:cur")]])):
                continue
            await self.repo.db.execute(
                "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                key, tu.now_ts(), volatile=True)

    async def _teacher_before_lesson(self, now: datetime) -> None:
        minutes = now.hour * 60 + now.minute
        today_iso = tu.iso(now.date())
        for teacher in await self._teacher_accounts():
            before = int(teacher["n_before"] or 0)
            if not teacher["n_enabled"] or before <= 0:
                continue
            surname, initials = name_parts(teacher["name"])
            lessons = await self.repo.teacher_lessons(
                surname, initials, today_iso, tu.iso(now.date() + timedelta(days=1)))
            lessons = [lesson for lesson in lessons if not lesson.get("cancelled")]
            lessons.sort(key=lambda lesson: (lesson["day"], lesson["start_t"], lesson["num"]))
            for index, lesson in enumerate(lessons):
                if lesson["day"] != today_iso:
                    continue
                start = tu.hhmm_to_min(lesson["start_t"])
                if start is None:
                    continue
                until = start - minutes
                if not (0 < until <= before):
                    continue
                previous_end = (tu.hhmm_to_min(lessons[index - 1]["end_t"])
                                if index > 0 and lessons[index - 1]["day"] == today_iso else None)
                if previous_end is not None and start - previous_end < BREAK_FOR_REMINDER:
                    continue
                key = f"tbl:{teacher['id']}:{lesson['id']}:{lesson['day']}"
                if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                    continue
                text = (f"⏰ <b>До вашей пары {tu.fmt_duration(until)}</b>\n"
                        + "\n".join(fm._lesson_compact_lines(lesson)))
                if lesson.get("gname"):
                    text += f"\n👥 Группа: {fm.esc(lesson['gname'])}"
                if not await self._deliver(teacher["id"], Screen(
                        text, [[Btn("📅 Открыть занятие", f"p:day:{lesson['day']}")]], rich=True)):
                    continue
                await self.repo.db.execute(
                    "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                    key, tu.now_ts(), volatile=True)

    # ---------- вечерняя сводка ----------
    async def _evening(self, now: datetime) -> None:
        minutes = now.hour * 60 + now.minute
        today_iso = tu.iso(now.date())
        tomorrow = now.date() + timedelta(days=1)
        users = await self.repo.db.fetchall(
            "SELECT id, group_id, subgroup, n_evening_time FROM users WHERE n_enabled = 1 AND n_evening = 1 AND group_id IS NOT NULL "
            "AND banned = 0 AND bot_blocked = 0 AND role <> 'teacher'")
        cache: dict[tuple, list[dict]] = {}
        for u in users:
            sched = tu.hhmm_to_min(u["n_evening_time"])
            if sched is None or not (sched <= minutes < sched + CATCHUP_MIN):
                continue
            key = f"ev:{u['id']}:{today_iso}"
            if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                continue
            cache_key = (u["group_id"], u["subgroup"])
            if cache_key not in cache:
                cache[cache_key] = await self.repo.lessons_day(u["group_id"], tu.iso(tomorrow), u["subgroup"])
            lessons = cache[cache_key]
            if not lessons:
                continue
            hw = await self.repo.hw_counts_for_day(u["group_id"], tu.iso(tomorrow))
            text = "🌙 <b>Расписание на завтра</b>\n\n" + fm.day_text(tomorrow, lessons, _parity(self.repo, tomorrow), hw)
            kb = [[Btn("📅 Открыть расписание", "s:d:tom")]]
            if await self._deliver(u["id"], Screen(text, kb, rich=True)):
                await self.repo.db.execute(
                    "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                    key, tu.now_ts(), volatile=True)

    # ---------- перед парой ----------
    async def _before_lesson(self, now: datetime) -> None:
        minutes = now.hour * 60 + now.minute
        today_iso = tu.iso(now.date())
        users = await self.repo.db.fetchall(
            "SELECT id, group_id, subgroup, n_before FROM users WHERE n_enabled = 1 AND n_before > 0 AND group_id IS NOT NULL "
            "AND banned = 0 AND bot_blocked = 0 AND role <> 'teacher'")
        cache: dict[int, list[dict]] = {}
        for u in users:
            gid = u["group_id"]
            if gid not in cache:
                cache[gid] = await self.repo.lessons_day(gid, today_iso)
            lessons = [l for l in cache[gid] if not l.get("cancelled") and (l["subgroup"] is None or u["subgroup"] is None or l["subgroup"] == u["subgroup"])]
            for i, l in enumerate(lessons):
                s = tu.hhmm_to_min(l["start_t"])
                if s is None:
                    continue
                until = s - minutes
                if not (0 < until <= u["n_before"]):
                    continue
                prev_end = tu.hhmm_to_min(lessons[i - 1]["end_t"]) if i > 0 else None
                if prev_end is not None and s - prev_end < BREAK_FOR_REMINDER:
                    continue
                key = f"bl:{u['id']}:{l['id']}"
                if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                    continue
                text = f"⏰ <b>Через {tu.fmt_duration(until)}</b>\n" + "\n".join(fm._lesson_compact_lines(l))
                if await self._deliver(u["id"], Screen(text, rich=True)):
                    await self.repo.db.execute(
                        "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                        key, tu.now_ts(), volatile=True)

    # ---------- сводки в групповых чатах ----------
    async def _chat_evening(self, now: datetime) -> None:
        minutes = now.hour * 60 + now.minute
        today_iso = tu.iso(now.date())
        tomorrow = now.date() + timedelta(days=1)
        for c in await self.repo.evening_chats():
            sched = tu.hhmm_to_min(c["evening_time"])
            if sched is None or not (sched <= minutes < sched + CATCHUP_MIN):
                continue
            key = f"cev:{c['chat_id']}:{today_iso}"
            if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                continue
            lessons = await self.repo.lessons_day(c["group_id"], tu.iso(tomorrow))
            if not lessons:
                continue
            text = "🌙 <b>Расписание на завтра</b>\n\n" + fm.day_text(tomorrow, lessons, _parity(self.repo, tomorrow))
            # Держим сводку закреплённой до окончания последней пары этого дня.
            ends = [m for m in (tu.hhmm_to_min(l["end_t"]) for l in lessons
                          if not l.get("cancelled")) if m is not None]
            if self.pin is not None and c.get("pin_on", 1) and ends:
                last_end = max(ends)
                cleanup_at = int(tu.local_to_utc(tomorrow, tu.min_to_hhmm(last_end)).timestamp())
                if cleanup_at > int(now.timestamp()):
                    text += f"\n\n📌 Закреплено до окончания последней пары ({tu.min_to_hhmm(last_end)}), затем сообщение удалится."
                    if await self.pin(c["chat_id"], Screen(text, rich=True), cleanup_at):
                        await self.repo.db.execute(
                            "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                            key, tu.now_ts(), volatile=True)
                        continue
            if await self._deliver(c["chat_id"], Screen(text, rich=True)):
                await self.repo.db.execute(
                    "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                    key, tu.now_ts(), volatile=True)

    # ---------- изменения расписания ----------
    async def notify_changes(self, result: ApplyResult) -> int:
        sent = 0
        if not self.repo.flag("notify_changes"):  # главный выключатель в «Настройки» админ-панели
            return 0
        async with self._changes_lock:
            for gid, changes in result.changes.items():
                group = await self.repo.get_group(gid)
                if not group:
                    continue
                # Ключ сохраняется только после успешной отправки. Если Telegram временно
                # недоступен, следующий проход сможет повторить доставку.
                payload = json.dumps(changes, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]
                event_key = f"sch:{gid}:{result.event_id}:{fingerprint}"
                text = fm.changes_text(group["name"], changes)
                kb = [[Btn("📅 Расписание", "s:d:today")]]
                users = await self.repo.db.fetchall(
                    "SELECT id FROM users WHERE group_id = ? AND role <> 'teacher' AND n_enabled = 1 AND n_changes = 1 AND banned = 0 AND bot_blocked = 0", gid)
                for u in users:
                    uid = int(u["id"])
                    key = f"{event_key}:u:{uid}"
                    if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                        continue
                    if not await self._deliver(uid, Screen(text, kb)):
                        raise RuntimeError(f"Notification delivery failed for user {uid}")
                    await self.repo.db.execute(
                        "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                        key, tu.now_ts(), volatile=True)
                    sent += 1
                for chat in await self.repo.chats_for_group(gid):
                    if not chat.get("notifications_on", 1) or not chat.get("changes_on", 1):
                        continue
                    chat_id = int(chat["chat_id"])
                    key = f"{event_key}:c:{chat_id}"
                    if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                        continue
                    if not await self._deliver(chat_id, Screen(text)):
                        raise RuntimeError(f"Notification delivery failed for chat {chat_id}")
                    await self.repo.db.execute(
                        "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                        key, tu.now_ts(), volatile=True)
                    sent += 1
                changed_people = []
                for item in changes:
                    for field in ("removed", "added"):
                        for changed_lesson in item.get(field, []):
                            if len(changed_lesson) > 5:
                                changed_people.extend(
                                    name_parts(name) for name in split_teachers(str(changed_lesson[5])))
                for teacher in await self._teacher_accounts():
                    if not teacher["n_enabled"] or not teacher["n_changes"]:
                        continue
                    own_name = name_parts(teacher["name"])
                    if not any(same_person(own_name, changed_name) for changed_name in changed_people):
                        continue
                    uid = int(teacher["id"])
                    key = f"{event_key}:t:{uid}"
                    if await self.repo.db.fetchone("SELECT 1 FROM notif_log WHERE k = ?", key):
                        continue
                    teacher_text = ("🔄 <b>Изменения в расписании ваших занятий</b>\n"
                                    f"Группа: <b>{fm.esc(group['name'])}</b>\n\n"
                                    "В одном из ваших занятий появились изменения. "
                                    "Откройте расписание и проверьте время, предмет и аудиторию.")
                    if not await self._deliver(uid, Screen(
                            teacher_text, [[Btn("📅 Проверить расписание", "p:week:cur")]], rich=True)):
                        raise RuntimeError(f"Teacher notification delivery failed for user {uid}")
                    await self.repo.db.execute(
                        "INSERT INTO notif_log (k, ts) VALUES (?, ?) ON CONFLICT (k) DO NOTHING",
                        key, tu.now_ts(), volatile=True)
                    sent += 1
        return sent
