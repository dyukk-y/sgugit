"""Фоновые задачи: синхронизация, уведомления, ожидающие вопросы, бэкапы, уборка."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Awaitable, Callable

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import BufferedInputFile, InputMediaDocument

from app import timeutil as tu
from app.bot import tg
from app.services import backup as bk
from app.services.directory import DirectorySync
from app.services.notifier import Notifier
from app.services.fio_verify import auto_verify_pending
from app.bot.core import Screen
from app.services.sync import SyncService

log = logging.getLogger(__name__)


def _sync_is_fresh(last_ok: int, max_age: int, now: int | None = None) -> bool:
    """Whether persisted schedule data is recent enough to skip startup fetching."""
    if last_ok <= 0 or max_age <= 0:
        return False
    current = tu.now_ts() if now is None else now
    return max(0, current - last_ok) < max_age


async def _forever(name: str, interval: float, job: Callable[[], Awaitable[None]], first_delay: float = 0) -> None:
    """Запускает job по кругу; ошибка одной итерации не останавливает задачу."""
    if first_delay:
        await asyncio.sleep(first_delay)
    while True:
        try:
            await job()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("Ошибка в фоновой задаче %s", name)
        await asyncio.sleep(interval)


async def notify_super(app: tg.App, text: str) -> None:
    try:
        await app.bot.send_message(app.cfg.superadmin_id, text[:4000])
    except TelegramAPIError as e:
        log.warning("Не удалось написать главному админу: %s", e)


async def push_backup(app: tg.App, reason: str) -> None:
    """Бэкап живёт в ОДНОМ сообщении у главного админа: первый раз бот присылает файл, дальше каждый час
    заменяет файл в этом же сообщении (edit_message_media) и дописывает строку в историю в подписи.
    Telegram хранит в сообщении только один файл, поэтому предыдущие версии лежат в BACKUP_DIR на сервере."""
    repo, cfg = app.repo, app.cfg
    name, blob = await bk.make_backup(repo)
    try:
        await bk.verify_backup(blob)
    except ValueError as e:
        # файл всё равно сохраняем и отправляем: частичная копия лучше никакой
        log.error("Бэкап не прошёл проверку: %s", e)
        await notify_super(app, f"⚠️ Свежий бэкап не прошёл проверку ({e}). Файл сохранён, но на него лучше не "
                                "рассчитывать — проверьте логи и сделайте бэкап вручную.")
    try:
        bk.save_local(cfg.backup_dir, name, blob, keep=72)
    except OSError:
        log.warning("Локальная копия бэкапа не сохранена")
    try:
        history = json.loads(repo.setting("backup_history") or "[]")
    except ValueError:
        history = []
    history.append(f"{tu.now_local():%d.%m %H:%M} — {reason}")
    history = history[-10:]
    caption = ("💾 Резервная копия базы (файл обновляется в этом сообщении)\n"
               f"Последнее обновление: {history[-1]}\n\nИстория:\n" + "\n".join(f"• {h}" for h in reversed(history)))[:1000]
    msg_id = int(repo.setting("backup_msg_id") or 0)
    if msg_id:
        try:
            await app.bot.edit_message_media(
                chat_id=cfg.superadmin_id, message_id=msg_id,
                media=InputMediaDocument(media=BufferedInputFile(blob, filename=name), caption=caption))
            await _backup_delivered(repo, history)
            return
        except TelegramAPIError as e:
            # сообщение удалено или недоступно для правки — отправим новое и дальше будем править его
            log.info("Бэкап: правка сообщения не удалась (%s), отправляю новое", e)
    try:
        sent = await app.bot.send_document(cfg.superadmin_id, BufferedInputFile(blob, filename=name), caption=caption)
    except TelegramAPIError as e:
        log.warning("Бэкап не отправлен: %s", e)
        return
    await repo.set_setting("backup_msg_id", str(sent.message_id), volatile=True)
    await _backup_delivered(repo, history)


async def _backup_delivered(repo, history: list[str]) -> None:
    await repo.set_setting("backup_history", json.dumps(history, ensure_ascii=False), volatile=True)
    await repo.set_setting("backup_last_ok", str(tu.now_ts()), volatile=True)


BACKUP_STALE_SEC = 26 * 3600
BACKUP_ALERT_EVERY_SEC = 6 * 3600


async def check_backup_age(app: tg.App, now: int | None = None) -> bool:
    """Если бэкап давно не доходил до админа — сказать об этом, но не чаще раза в 6 часов."""
    repo = app.repo
    current = tu.now_ts() if now is None else now
    last_ok = int(repo.setting("backup_last_ok") or 0)
    if not last_ok or current - last_ok < BACKUP_STALE_SEC:
        return False
    if current - int(repo.setting("backup_stale_alert") or 0) < BACKUP_ALERT_EVERY_SEC:
        return False
    await repo.set_setting("backup_stale_alert", str(current), volatile=True)
    hours = (current - last_ok) // 3600
    await notify_super(app, f"⚠️ Бэкап не доходит уже {hours} ч. Проверьте, что бот может писать вам, "
                            "и сделайте копию вручную: /admin → Бэкапы.")
    return True


async def check_integrity(app: tg.App) -> str | None:
    """Раз в неделю спрашиваем у SQLite, всё ли с файлом базы в порядке. Только чтение."""
    repo = app.repo
    if repo.db.kind != "sqlite":
        return None
    year, week, _ = tu.today().isocalendar()
    if not await repo.first_time(f"integrity:{year}-{week}"):
        return None
    rows = await repo.db.fetchall("PRAGMA integrity_check")
    verdict = "; ".join(str(next(iter(r.values()))) for r in rows[:5]) or "нет ответа"
    if verdict != "ok":
        log.error("PRAGMA integrity_check: %s", verdict)
        await notify_super(app, "⚠️ Проверка целостности базы нашла проблемы: " + verdict[:500] +
                                "\nНичего не удаляйте и сделайте бэкап: /admin → Бэкапы.")
    return verdict


CLEANUP_RETRY_SEC = 300


async def process_due_pins(app: tg.App, now: int | None = None) -> None:
    """Открепляет сообщения; временные ошибки оставляют задачу на повтор."""
    current = tu.now_ts() if now is None else int(now)
    for row in await app.repo.due_pins(current):
        try:
            await app.bot.unpin_chat_message(
                int(row["chat_id"]), message_id=int(row["message_id"])
            )
        except (TelegramBadRequest, TelegramForbiddenError) as exc:
            # Сообщение уже нельзя открепить (удалено, бот потерял доступ/права).
            log.info("Закреп %s в чате %s больше недоступен: %s",
                     row["message_id"], row["chat_id"], exc)
        except TelegramAPIError as exc:
            log.warning("Временная ошибка открепления %s в чате %s; повторим позже: %s",
                        row["message_id"], row["chat_id"], exc)
            await app.repo.db.execute(
                "UPDATE pinned_messages SET unpin_at = ? WHERE id = ?",
                current + CLEANUP_RETRY_SEC, row["id"],
            )
            continue
        await app.repo.delete_pin(row["id"])


async def process_scheduled_deletions(app: tg.App, now: int | None = None) -> None:
    """Удаляет запланированные сообщения и повторяет попытку после временных ошибок API."""
    current = tu.now_ts() if now is None else int(now)
    rows = await app.repo.db.fetchall(
        "SELECT id, chat_id, message_id FROM scheduled_deletions "
        "WHERE delete_at <= ? ORDER BY id LIMIT 100",
        current,
    )
    for row in rows:
        try:
            await app.bot.delete_message(int(row["chat_id"]), int(row["message_id"]))
        except (TelegramBadRequest, TelegramForbiddenError) as exc:
            # Telegram окончательно отказал: повторять удаление бессмысленно.
            log.info("Сообщение %s в чате %s больше нельзя удалить: %s",
                     row["message_id"], row["chat_id"], exc)
        except TelegramAPIError as exc:
            log.warning("Временная ошибка удаления %s в чате %s; повторим позже: %s",
                        row["message_id"], row["chat_id"], exc)
            await app.repo.db.execute(
                "UPDATE scheduled_deletions SET delete_at = ? WHERE id = ?",
                current + CLEANUP_RETRY_SEC, row["id"],
            )
            continue
        await app.repo.db.execute("DELETE FROM scheduled_deletions WHERE id = ?", row["id"])


def start_all(app: tg.App, sync: SyncService, directory: DirectorySync, notifier: Notifier) -> list[asyncio.Task]:
    repo, cfg = app.repo, app.cfg
    state = {"hourly": 0.0}

    async def sync_job() -> None:
        if not repo.flag("sync_enabled"):
            return
        # Не скачиваем все страницы групп при каждом перезапуске процесса:
        # используем расписание из БД, если последняя успешная синхронизация
        # была в пределах штатного интервала обновления.
        last_ok = int(repo.setting("sync_last_ok") or 0)
        max_age = cfg.sync_interval_min * 60
        if _sync_is_fresh(last_ok, max_age):
            log.info("Стартовая синхронизация пропущена: сохранённое расписание ещё актуально")
            return
        await sync.run_once()

    async def directory_job() -> None:
        # Должности берём из отдельной официальной таблицы и сохраняем в БД.
        # Проверяем сайт не чаще раза в 7 дней; после ошибки повторяем не чаще раза в сутки.
        now = tu.now_ts()
        last_ok = int(repo.setting("dir_positions_last_ok") or 0)
        # Ссылки на персональные карточки и кафедры появились позже должностей.
        # Старый dir_positions_last_ok не доказывает, что эти поля уже загружены.
        last_links_ok = int(repo.setting("dir_official_links_last_ok") or 0)
        last_try = int(repo.setting("dir_positions_last_try") or 0)
        last_links_try = int(repo.setting("dir_official_links_last_try") or 0)
        positions_due = now - last_ok >= 7 * 86400
        links_due = now - last_links_ok >= 7 * 86400
        positions_retry_due = positions_due and now - last_try >= 86400
        links_retry_due = links_due and now - last_links_try >= 86400
        if positions_retry_due or links_retry_due:
            if positions_due:
                await repo.set_setting("dir_positions_last_try", str(now))
            if links_due:
                await repo.set_setting("dir_official_links_last_try", str(now))
            ok, msg = await directory.run_once()
            if ok:
                await repo.set_setting("dir_official_links_last_ok", str(now))
            else:
                log.warning("Официальный справочник преподавателей не обновлён: %s", msg)

    async def notify_job() -> None:
        await notifier.tick()

    async def questions_job() -> None:
        await tg.answer_due_questions(app)

    async def auto_verify_fio_job() -> None:
        # Подтверждаем только уверенные случаи (строгая проверка + реальная фамилия); сомнительные остаются админам.
        async def notify(uid: int, text: str) -> None:
            await app.sender.enqueue(uid, Screen(text))

        await auto_verify_pending(repo, notify)

    async def send_backup(reason: str) -> None:
        await push_backup(app, reason)

    async def backup_job() -> None:
        now = tu.now_local()
        if not repo.setting("backup_msg_id"):  # первый запуск: файл придёт отдельным сообщением, дальше оно правится
            repo.db.dirty = False
            state["hourly"] = time.monotonic()
            await send_backup("первый запуск")
            return
        if now.hour >= 3 and await repo.first_time(f"bk:{tu.iso(now.date())}"):
            await send_backup("ежедневная")
            app.repo.db.dirty = False
            state["hourly"] = time.monotonic()
            return
        if repo.db.kind == "sqlite" and repo.db.dirty and time.monotonic() - state["hourly"] > 3300:
            repo.db.dirty = False  # сбрасываем до копирования: изменения во время копирования пометят базу снова
            state["hourly"] = time.monotonic()
            await send_backup("после изменений")

    async def unpin_job() -> None:
        await process_due_pins(app)

    async def scheduled_deletions_job() -> None:
        await process_scheduled_deletions(app)

    async def housekeeping_job() -> None:
        await repo.cleanup_notif_log()
        await repo.purge_old()
        await check_backup_age(app)
        await check_integrity(app)

    specs = [
        ("sync", cfg.sync_interval_min * 60, sync_job, 0),
        ("directory", 3600, directory_job, 90),
        ("notify", 30, notify_job, 10),
        ("questions", 30, questions_job, 20),
        ("fio_auto_verify", 600, auto_verify_fio_job, 60),
        ("backup", 300, backup_job, 120),
        ("housekeeping", 3600, housekeeping_job, 300),
        ("scheduled_deletions", 30, scheduled_deletions_job, 15),
        ("unpin", 30, unpin_job, 25),
    ]
    return [asyncio.create_task(_forever(n, i, j, d), name=n) for n, i, j, d in specs]
