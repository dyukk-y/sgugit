"""Слой Telegram (aiogram 3): отправка, отрисовка экранов, обработчики. Вся логика живёт в router/logic_*."""
from __future__ import annotations

from app import timeutil as tu

import asyncio
import hashlib
import io
import logging
import re
import time
from collections import OrderedDict, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import httpx

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import (BufferedInputFile, CallbackQuery, ChatMemberUpdated, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message, ReplyParameters, InlineQuery, InlineQueryResultArticle, InlineQueryResultPhoto, InputTextMessageContent, InputRichMessage, WebAppInfo,
                           InputMediaPhoto, InputRichMessageMedia)

from app.bot import logic_chat, logic_physical_education, router as logic_router, runtime
from app.bot.core import Btn, Ctx, Kb, Out, Screen
from app.config import Settings
from app.db.repo import Repo
from app.services import format as fm
from app.services import chat_signals
from app.services.group_schedule_changes import parse_group_change, update_pinned_room_text
from app.bot.logic_hw import capture_group_assignment
from app.services.rich_schedule import schedule_rich_html

log = logging.getLogger(__name__)


def _rich_html(scr: Screen, text: str) -> str:
    """Разметка Rich Messages для экрана: своя, если экран её задал, иначе из текста."""
    return scr.rich_html or schedule_rich_html(text)
MAX_TEXT = 4096
MAX_UPLOAD = 5 * 1024 * 1024
MAX_RESTORE = 20 * 1024 * 1024  # бэкап для восстановления: столько бот вообще может скачать из Telegram
_TEACHER_PHOTO_CACHE: OrderedDict[str, bytes] = OrderedDict()
_TEACHER_PHOTO_CACHE_LIMIT = 24 * 1024 * 1024
_TEACHER_PHOTO_CACHE_SIZE = 0


async def _github_teacher_photo(url: str) -> bytes:
    """Скачивает фото преподавателя; небольшой кэш в памяти, чтобы не качать каждый раз."""
    global _TEACHER_PHOTO_CACHE_SIZE
    cached = _TEACHER_PHOTO_CACHE.get(url)
    if cached is not None:
        _TEACHER_PHOTO_CACHE.move_to_end(url)
        return cached
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        response = await client.get(url)
        response.raise_for_status()
    payload = response.content
    if not payload or len(payload) > MAX_UPLOAD:
        raise ValueError("портрет пустой или превышает лимит Telegram")
    if not response.headers.get("content-type", "").lower().startswith("image/jpeg"):
        raise ValueError("GitHub вернул не JPEG-файл")
    _TEACHER_PHOTO_CACHE[url] = payload
    _TEACHER_PHOTO_CACHE_SIZE += len(payload)
    while _TEACHER_PHOTO_CACHE_SIZE > _TEACHER_PHOTO_CACHE_LIMIT and _TEACHER_PHOTO_CACHE:
        _, removed = _TEACHER_PHOTO_CACHE.popitem(last=False)
        _TEACHER_PHOTO_CACHE_SIZE -= len(removed)
    return payload


async def _answer_inline_query(query: InlineQuery, results: list) -> None:
    """Telegram может закрыть inline query, пока БД/сеть ещё отвечают. Не роняем dispatcher."""
    try:
        await query.answer(results[:50], cache_time=15, is_personal=True)
    except TelegramBadRequest as exc:
        if _is(exc, "query is too old", "response timeout expired", "query id is invalid"):
            log.debug("Inline query expired before answer: %s", query.id)
            return
        log.warning("Не удалось ответить на inline query %s: %s", query.id, exc)
    except TelegramAPIError:
        log.exception("Ошибка Telegram при ответе на inline query %s", query.id)


MOBILE_SHORT_BTN = 6
MOBILE_PAIR_MAX = 13


def _mobile_rows(kb: Kb) -> Kb:
    """Компактно группирует короткие кнопки, не дробя навигацию на лишние ряды."""
    out: Kb = []
    pending: list[Btn] = []

    def flush() -> None:
        while pending:
            out.append(pending[:3])
            del pending[:3]

    for row in kb:
        lengths = [len(button.text) for button in row]
        if len(row) == 1 and lengths[0] <= MOBILE_SHORT_BTN:
            pending.extend(row)
            if len(pending) >= 3:
                flush()
            continue

        flush()
        if not row:
            continue
        if all(n <= MOBILE_SHORT_BTN for n in lengths) or (
            len(row) == 2 and max(lengths) <= MOBILE_PAIR_MAX
        ) or (
            len(row) == 3 and max(lengths) <= 8
        ):
            out.append(row)
        else:
            out.extend([button] for button in row)

    flush()
    return out


# Цвет, неактивные кнопки и «Скопировать» появились в новых версиях Bot API. Если в контейнере
# окажется старая aiogram, поле просто не передаём — кнопка останется обычной, бот не упадёт.
_BTN_FIELDS = set(getattr(InlineKeyboardButton, "model_fields", {}))
try:
    from aiogram.methods import SendMessage as _SendMessage
    _SEND_FIELDS = set(_SendMessage.model_fields)
except ImportError:  # заглушка aiogram в тестах
    _SEND_FIELDS = set()
# Общий выключатель из админки («Новые возможности Telegram»); выставляется при старте и по кнопке.
NEW_TG_FEATURES = True


def _button(b: Btn) -> InlineKeyboardButton:
    extra: dict = {}
    fancy = NEW_TG_FEATURES
    if fancy and b.style in ("success", "danger", "primary") and "style" in _BTN_FIELDS:
        extra["style"] = b.style
    if b.web_app_url:
        return InlineKeyboardButton(text=b.text, web_app=WebAppInfo(url=b.web_app_url), **extra)
    if b.url:
        return InlineKeyboardButton(text=b.text, url=b.url, **extra)
    if fancy and b.copy and "copy_text" in _BTN_FIELDS:
        from aiogram.types import CopyTextButton
        return InlineKeyboardButton(text=b.text, copy_text=CopyTextButton(text=b.copy[:256]), **extra)
    if fancy and b.disabled and "disabled" in _BTN_FIELDS:
        from aiogram.types import DisabledButton
        return InlineKeyboardButton(text=b.text, disabled=DisabledButton(), **extra)
    data = b.data or "noop"
    if len(data.encode("utf-8")) > 64:
        log.error("callback_data длиннее 64 байт: %s", data)
        data = "noop"
    return InlineKeyboardButton(text=b.text, callback_data=data, **extra)


def to_markup(kb: Kb | None) -> InlineKeyboardMarkup | None:
    if not kb:
        return None
    rows = []
    for row in _mobile_rows(kb):
        btns = []
        for b in row:
            if b.copy and not (NEW_TG_FEATURES and "copy_text" in _BTN_FIELDS) and not b.data:
                continue  # без поддержки копирования кнопке нечего делать — не показываем
            btns.append(_button(b))
        if btns:
            rows.append(btns)
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def _is(e: Exception, *needles: str) -> bool:
    s = str(e).lower()
    return any(n in s for n in needles)


class Sender:
    """Очередь исходящих сообщений с ограничением скорости (лимиты Telegram ~30 сообщений/сек)."""

    def __init__(self, bot: Bot, repo: Repo, rate: float = 20.0):
        self.bot, self.repo, self.rate = bot, repo, rate
        self.q: asyncio.Queue = asyncio.Queue()
        self._busy = False  # сообщение уже взято из очереди и прямо сейчас отправляется
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self._run(), name="sender")

    async def stop(self, drain_sec: float = 0) -> None:
        # При перезапуске даём очереди несколько секунд дослать то, что уже обещали людям.
        if self.task and drain_sec > 0:
            deadline = time.monotonic() + drain_sec
            while (not self.q.empty() or self._busy) and time.monotonic() < deadline and not self.task.done():
                await asyncio.sleep(0.1)
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass

    async def enqueue(self, chat_id: int, screen: Screen) -> None:
        """Поставить сообщение в очередь без ожидания фактической доставки."""
        self.q.put_nowait((chat_id, screen, 0, None))

    async def send_confirmed(self, chat_id: int, screen: Screen) -> bool:
        """Поставить сообщение в общую очередь и дождаться результата Telegram API."""
        if self.task is None or self.task.done():
            await self._send(chat_id, screen)
            return True
        future = asyncio.get_running_loop().create_future()
        self.q.put_nowait((chat_id, screen, 0, future))
        return await future

    async def _run(self) -> None:
        while True:
            chat_id, screen, attempt, completion = await self.q.get()
            delivered = False
            requeued = False
            self._busy = True
            try:
                await self._send(chat_id, screen)
                delivered = True
            except TelegramRetryAfter as e:
                if attempt < 3:
                    await asyncio.sleep(float(e.retry_after) + 1)
                    self.q.put_nowait((chat_id, screen, attempt + 1, completion))
                    requeued = True
                else:
                    log.warning("Лимит Telegram: сообщение %s не доставлено после повторов", chat_id)
            except TelegramForbiddenError:
                await self._mark_unreachable(chat_id)
            except TelegramBadRequest as e:
                if _is(e, "chat not found", "user is deactivated", "bot was blocked", "peer_id_invalid"):
                    await self._mark_unreachable(chat_id)
                else:
                    log.warning("Не отправлено %s: %s", chat_id, e)
            except asyncio.CancelledError:
                if completion is not None and not completion.done():
                    completion.cancel()
                raise
            except Exception:  # noqa: BLE001 - рассылка не должна падать из-за одного получателя
                log.exception("Ошибка отправки %s", chat_id)
            finally:
                self._busy = False
                if completion is not None and not completion.done() and not requeued:
                    completion.set_result(delivered)
            await asyncio.sleep(1.0 / self.rate)

    async def _send(self, chat_id: int, screen: Screen) -> None:
        text = screen.text if screen.html_content else screen.text[:MAX_TEXT]
        markup = to_markup(screen.kb) if chat_id > 0 else None
        try:
            if screen.rich:
                try:
                    await self.bot.send_rich_message(
                        chat_id=chat_id, rich_message=InputRichMessage(html=_rich_html(screen, text)),
                        reply_markup=markup)
                    return
                except TelegramAPIError as e:
                    log.debug("Rich notification недоступно, используем обычный текст: %s", e)
            await self.bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")
        except TelegramBadRequest as e:
            if _is(e, "can't parse entities"):
                log.exception("Не удалось разобрать HTML исходящего сообщения для чата %s", chat_id)
            raise

    async def send_pinned(self, chat_id: int, screen: Screen, unpin_at: int) -> bool:
        """Отправляет сообщение в чат и закрепляет его без звука до unpin_at (открепит фоновая задача).
        True — сообщение доставлено (даже если закрепить не вышло из-за прав), False — отправить не удалось."""
        text = screen.text[:MAX_TEXT]
        try:
            if screen.rich:
                try:
                    msg = await self.bot.send_rich_message(
                        chat_id=chat_id, rich_message=InputRichMessage(html=_rich_html(screen, text)))
                except TelegramAPIError as e:
                    log.debug("Rich pinned notification недоступно, используем обычный текст: %s", e)
                    msg = await self.bot.send_message(chat_id, text, parse_mode="HTML")
            else:
                msg = await self.bot.send_message(chat_id, text, parse_mode="HTML")
        except TelegramBadRequest as e:
            if _is(e, "can't parse entities"):
                log.exception("Не удалось разобрать HTML закрепляемого сообщения в чате %s", chat_id)
            raise
        except TelegramRetryAfter as e:
            await asyncio.sleep(float(e.retry_after) + 1)
            return False
        except TelegramForbiddenError:
            await self._mark_unreachable(chat_id)
            return True  # чат недоступен: повторно в обычную очередь не отправляем
        except TelegramAPIError as e:
            log.warning("Сводка в чат %s не отправлена: %s", chat_id, e)
            return False
        # Планируем удаление сразу после отправки, даже если закрепить не получится.
        await self.repo.db.execute(
            "INSERT INTO scheduled_deletions (chat_id, message_id, delete_at) VALUES (?, ?, ?)",
            chat_id, msg.message_id, unpin_at)
        try:
            await self.bot.pin_chat_message(chat_id, msg.message_id, disable_notification=True)
        except TelegramAPIError as e:
            log.info("Не удалось закрепить сводку в чате %s (нужно право закреплять сообщения): %s", chat_id, e)
            return True
        await self.repo.add_pin(chat_id, msg.message_id, unpin_at)
        return True

    async def _mark_unreachable(self, chat_id: int) -> None:
        try:
            if chat_id > 0:
                await self.repo.update_user(chat_id, bot_blocked=1)
            else:
                await self.repo.update_chat(chat_id, active=0)
        except Exception:  # noqa: BLE001
            log.exception("Не удалось пометить получателя недоступным")


@dataclass
class App:
    bot: Bot
    repo: Repo
    cfg: Settings
    sender: Sender
    services: dict[str, Any]
    username: str
    questions: Any = None
    anchors: dict[int, int] = field(default_factory=dict)
    photo_anchors: dict[int, int] = field(default_factory=dict)
    locks: dict[int, asyncio.Lock] = field(default_factory=lambda: defaultdict(asyncio.Lock))
    last_group_answer: dict[tuple[int, str], float] = field(default_factory=dict)
    tasks: set = field(default_factory=set)
    processed_private_messages: set[tuple[int, int]] = field(default_factory=set)

    def spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)


async def safe_delete(message: Message | None) -> None:
    if message is None:
        return
    try:
        await message.delete()
    except TelegramAPIError:
        pass


async def _send_screen_message(bot: Bot, chat_id: int, scr: Screen,
                             reply_markup=None, reply_parameters=None) -> Message:
    """Отправляет экран в Rich Messages с безопасным HTML-fallback."""
    text = scr.text if scr.html_content else scr.text[:MAX_TEXT]
    # Не передаём необязательные аргументы со значением None: это сохраняет
    # совместимость с legacy-адаптерами Bot и тестовыми заглушками.
    send_kwargs = {}
    if reply_markup is not None:
        send_kwargs["reply_markup"] = reply_markup
    if reply_parameters is not None:
        send_kwargs["reply_parameters"] = reply_parameters

    rich_sender = getattr(bot, "send_rich_message", None)
    if scr.rich and callable(rich_sender):
        try:
            return await rich_sender(
                chat_id=chat_id, rich_message=InputRichMessage(html=_rich_html(scr, text)),
                **send_kwargs)
        except TelegramAPIError as e:
            log.debug("Rich send недоступен, используем HTML: %s", e)
    return await bot.send_message(chat_id, text, parse_mode="HTML", **send_kwargs)


async def _send_teacher_photo_message(bot: Bot, chat_id: int, photo, text: str,
                                    markup, rich: bool) -> Message:
    """Отправляет портрет и карточку одним сообщением, сохраняя Rich Messages."""
    rich_sender = getattr(bot, "send_rich_message", None)
    if rich and callable(rich_sender):
        rich_html = schedule_rich_html(text)
        rich_html = f'<img src="tg://photo?id=teacher_photo"/>\n{rich_html}'
        rich_message = InputRichMessage(
            html=rich_html,
            media=[InputRichMessageMedia(
                id="teacher_photo", media=InputMediaPhoto(media=photo)
            )],
        )
        try:
            return await rich_sender(
                chat_id=chat_id, rich_message=rich_message, reply_markup=markup)
        except TelegramAPIError as exc:
            log.warning("Не удалось отправить Rich Messages с фото преподавателя %s: %s",
                        chat_id, exc)
    return await bot.send_photo(
        chat_id, photo, caption=text, parse_mode="HTML", reply_markup=markup)


async def _edit(app: App, chat_id: int, message_id: int, scr: Screen) -> bool:
    text = scr.text if scr.html_content else scr.text[:MAX_TEXT]
    markup = to_markup(scr.kb)
    if scr.rich:
        try:
            await app.bot.edit_message_text(chat_id=chat_id, message_id=message_id,
                                            rich_message=InputRichMessage(html=_rich_html(scr, text)),
                                            reply_markup=markup)
            return True
        except TelegramAPIError as e:
            log.debug("Rich edit недоступен, используем обычный текст: %s", e)
    try:
        await app.bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=markup, parse_mode="HTML")
        return True
    except TelegramBadRequest as e:
        if _is(e, "message is not modified"):
            return True
        if _is(e, "can't parse entities"):
            log.error("Не удалось разобрать HTML при редактировании сообщения %s в чате %s", message_id, chat_id)
            return False
        return False


async def render(app: App, chat_id: int, out: Out, source: Message | None = None) -> None:
    """Показывает экран; фото преподавателя остаётся частью карточки и корректно удаляется при навигации."""
    scr = out.screen
    if scr is None:
        return
    if not hasattr(app, "photo_anchors"):
        app.photo_anchors = {}
    old = app.anchors.get(chat_id)
    old_photo = app.photo_anchors.get(chat_id)
    target = None
    if not out.new_message and not (scr.photo_url or scr.photo_path or scr.photo_bytes):
        target = source.message_id if source is not None else old
    if target is not None and await _edit(app, chat_id, target, scr):
        app.anchors[chat_id] = target
        if old_photo is not None:
            try:
                await app.bot.delete_message(chat_id, old_photo)
            except TelegramAPIError:
                pass
            app.photo_anchors.pop(chat_id, None)
        return

    text = scr.text if scr.html_content else scr.text[:MAX_TEXT]
    if scr.photo_path or scr.photo_bytes:
        photo_msg = None
        try:
            if scr.photo_bytes:
                payload, filename = scr.photo_bytes, "preview.jpg"
            else:
                with open(scr.photo_path, "rb") as photo_file:
                    payload = photo_file.read(MAX_UPLOAD + 1)
                filename = scr.photo_path.rsplit("/", 1)[-1]
            if not payload or len(payload) > MAX_UPLOAD:
                raise ValueError("локальный портрет пустой или превышает лимит Telegram")
            photo = BufferedInputFile(payload, filename=filename)
            # Фото встраивается в Rich Message: сохраняются новый стиль и единая клавиатура.
            photo_msg = await _send_teacher_photo_message(
                app.bot, chat_id, photo, text, to_markup(scr.kb), scr.rich)
            app.anchors[chat_id] = photo_msg.message_id
            app.photo_anchors.pop(chat_id, None)
            for stale in {old, old_photo, source.message_id if source is not None else None} - {
                    None, photo_msg.message_id}:
                try:
                    await app.bot.delete_message(chat_id, stale)
                except TelegramAPIError:
                    pass
            return
        except Exception as exc:  # noqa: BLE001 - отсутствие файла не скрывает карточку
            if photo_msg is not None:
                try:
                    await app.bot.delete_message(chat_id, photo_msg.message_id)
                except TelegramAPIError:
                    pass
            log.warning("Не удалось отправить локальное фото преподавателя %s: %s", chat_id, exc)

    allowed_photo_url = (
        scr.photo_url.startswith("https://sgugit.ru/") or
        scr.photo_url.startswith("https://www.sgugit.ru/") or
        (scr.photo_url.startswith(
            "https://raw.githubusercontent.com/dyukk-y/sgugit/main/data/teacher_photos/"
        ) and scr.photo_url.lower().endswith(".jpg"))
    ) if scr.photo_url else False
    if scr.photo_url and allowed_photo_url:
        photo_msg = None
        try:
            photo_source = scr.photo_url
            if scr.photo_url.startswith(
                    "https://raw.githubusercontent.com/dyukk-y/sgugit/main/data/teacher_photos/"):
                payload = await _github_teacher_photo(scr.photo_url)
                photo_source = BufferedInputFile(payload, filename="teacher.jpg")
            # Фото встраивается в Rich Message: сохраняются новый стиль и единая клавиатура.
            photo_msg = await _send_teacher_photo_message(
                app.bot, chat_id, photo_source, text, to_markup(scr.kb), scr.rich)
            app.anchors[chat_id] = photo_msg.message_id
            app.photo_anchors.pop(chat_id, None)
            for stale in {old, old_photo, source.message_id if source is not None else None} - {
                    None, photo_msg.message_id}:
                try:
                    await app.bot.delete_message(chat_id, stale)
                except TelegramAPIError:
                    pass
            return
        except (TelegramAPIError, httpx.HTTPError, ValueError) as exc:
            # Недоступное фото не должно мешать отправке полной текстовой карточки.
            if photo_msg is not None:
                try:
                    await app.bot.delete_message(chat_id, photo_msg.message_id)
                except TelegramAPIError:
                    pass
            log.warning("Не удалось отправить фото преподавателя %s: %s", chat_id, exc)

    try:
        if scr.rich:
            try:
                msg = await app.bot.send_rich_message(
                    chat_id=chat_id, rich_message=InputRichMessage(html=_rich_html(scr, text)),
                    reply_markup=to_markup(scr.kb))
            except TelegramAPIError as e:
                log.debug("Rich send недоступен, используем обычный текст: %s", e)
                msg = await app.bot.send_message(chat_id, text, reply_markup=to_markup(scr.kb), parse_mode="HTML")
        else:
            msg = await app.bot.send_message(chat_id, text, reply_markup=to_markup(scr.kb), parse_mode="HTML")
    except TelegramBadRequest as e:
        if _is(e, "can't parse entities"):
            log.exception("Не удалось разобрать HTML экрана для чата %s", chat_id)
        raise
    app.anchors[chat_id] = msg.message_id
    app.photo_anchors.pop(chat_id, None)
    for stale in {old, old_photo, source.message_id if source is not None else None} - {None, msg.message_id}:
        try:
            await app.bot.delete_message(chat_id, stale)
        except TelegramAPIError:
            pass


def _photo_file_id(value) -> str | None:
    """Только file_id обычного фото (PhotoSize).

    file_id аватарки чата (ChatPhoto) в sendPhoto не принимается — такую
    картинку надо скачать и загрузить заново.
    """
    return value if isinstance(value, str) and value else None


async def _send_chat_photo(bot: Bot, chat_id: int, file_id: str, caption: str | None = None) -> None:
    """Аватарку чата скачиваем и отправляем как обычное фото."""
    buffer = io.BytesIO()
    await bot.download(file_id, destination=buffer)
    payload = buffer.getvalue()
    if not payload:
        raise ValueError("Telegram вернул пустой файл аватарки группы")
    await bot.send_photo(
        chat_id, BufferedInputFile(payload, filename="group-avatar.jpg"),
        caption=(caption or None), parse_mode="HTML",
    )


async def _homework_media_problem(app: App, chat_id: int, homework_id: int | None) -> None:
    """Старое вложение не открывается — объясняем и даём кнопку заменить."""
    markup = None
    if homework_id is not None:
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🔄 Заменить вложение",
                                 callback_data=f"h:editfield:{homework_id}:media")
        ]])
    try:
        await app.bot.send_message(
            chat_id,
            "⚠️ Не удалось отправить вложение этого задания: Telegram сохранил его "
            "в неподходящем формате. Автор или администратор может заменить вложение.",
            reply_markup=markup,
        )
    except TelegramAPIError:
        log.warning("Не удалось показать сообщение о повреждённом вложении в чате %s", chat_id)


async def deliver_side_effects(app: App, chat_id: int, out: Out) -> None:
    for uid, scr in out.notify:
        await app.sender.enqueue(uid, scr)
    for uid, scr, delay in out.notify_timed:
        text = scr.text if scr.html_content else scr.text[:MAX_TEXT]
        markup = to_markup(scr.kb)
        try:
            if scr.rich:
                try:
                    msg = await app.bot.send_rich_message(
                        chat_id=uid, rich_message=InputRichMessage(html=_rich_html(scr, text)),
                        reply_markup=markup)
                except TelegramAPIError as e:
                    log.debug("Rich timed notification недоступно, используем HTML: %s", e)
                    msg = await app.bot.send_message(uid, text, reply_markup=markup, parse_mode="HTML")
            else:
                msg = await app.bot.send_message(uid, text, reply_markup=markup, parse_mode="HTML")
        except TelegramBadRequest as e:
            if _is(e, "can't parse entities"):
                log.exception("Не удалось разобрать HTML уведомления для пользователя %s", uid)
            raise
        await app.repo.db.execute(
            "INSERT INTO scheduled_deletions (chat_id, message_id, delete_at) VALUES (?, ?, ?)",
            uid, msg.message_id, tu.now_ts() + max(60, int(delay)))
    for item in out.notify_media:
        uid, file_id, kind, caption, *extra = item
        markup = to_markup(extra[0]) if extra and extra[0] else None
        try:
            if kind == "photo":
                photo_id = _photo_file_id(file_id)
                if not photo_id:
                    log.warning("Пропущена фото-рассылка: вместо file_id получен неподдерживаемый объект %s", type(file_id).__name__)
                    continue
                await app.bot.send_photo(uid, photo_id, caption=(caption or None), parse_mode="HTML", reply_markup=markup)
            else:
                await app.bot.send_document(uid, file_id, caption=(caption or None), parse_mode="HTML", reply_markup=markup)
        except TelegramAPIError:
            log.info("Не удалось доставить медиа-рассылку пользователю %s", uid)
        await asyncio.sleep(0.05)  # ограничиваем скорость массовой отправки медиа
    if out.media:
        file_id, kind, caption, *media_extra = out.media
        homework_id = media_extra[0] if media_extra and isinstance(media_extra[0], int) else None
        try:
            if kind == "chat_photo":
                # id аватарки нельзя сразу отдать в sendPhoto, только скачать.
                # Сначала большая, если не вышло — маленькая.
                candidates = [file_id]
                if media_extra and isinstance(media_extra[-1], str) and media_extra[-1] not in candidates:
                    candidates.append(media_extra[-1])
                last_error = None
                for candidate in candidates:
                    if not candidate:
                        continue
                    try:
                        await _send_chat_photo(app.bot, chat_id, candidate, caption)
                        last_error = None
                        break
                    except (TelegramAPIError, ValueError, OSError) as exc:
                        last_error = exc
                if last_error is not None:
                    raise last_error
            elif kind == "photo":
                photo_id = _photo_file_id(file_id)
                if not photo_id:
                    log.warning("Пропущено фото-вложение: ожидался PhotoSize.file_id, получен %s",
                                type(file_id).__name__)
                    await _homework_media_problem(app, chat_id, homework_id)
                    return
                await app.bot.send_photo(chat_id, photo_id, caption=(caption or None), parse_mode="HTML")
            else:
                await app.bot.send_document(chat_id, file_id, caption=(caption or None), parse_mode="HTML")
        except TelegramBadRequest as exc:
            if kind == "photo" and _is(exc, "can't use file of type chatphoto as photo"):
                # Попытка автоматического восстановления старых записей: ChatPhoto
                # можно скачать через getFile и загрузить как обычное фото.
                try:
                    await _send_chat_photo(app.bot, chat_id, file_id, caption)
                    log.warning("У задания %s автоматически восстановлено вложение ChatPhoto", homework_id)
                except (TelegramAPIError, ValueError):
                    log.exception("Не удалось восстановить ChatPhoto-вложение задания %s", homework_id)
                    await _homework_media_problem(app, chat_id, homework_id)
            else:
                log.exception("Не удалось отправить вложение задания")
        except (TelegramAPIError, ValueError):
            log.exception("Не удалось отправить вложение задания")
    if out.file:
        name, blob, caption = out.file
        try:
            await app.bot.send_document(chat_id, BufferedInputFile(blob, filename=name), caption=caption)
        except TelegramAPIError:
            log.exception("Не удалось отправить файл")


LOCK_WAIT_SEC = 20


async def _private_user_registered(app: App, user) -> bool:
    row = await app.repo.get_user(user.id)
    if not row:
        return False
    if row.get("role") == "teacher":
        row["_teacher_registered"] = bool(await app.repo.teacher_account(user.id))
    return Ctx(app.repo, app.cfg, row, bot_username=app.username).registered


async def run_process(app: App, user, **kw) -> Out:
    """Обновления одного человека обрабатываются по очереди. Но если прошлое действие зависло (долгая
    синхронизация, сеть), новое не должно молча ждать бесконечно — человек увидит, что бот занят."""
    lock = app.locks[user.id]
    try:
        await asyncio.wait_for(lock.acquire(), timeout=LOCK_WAIT_SEC)
    except asyncio.TimeoutError:
        log.warning("Обновление пользователя %s ждёт предыдущее действие больше %s с", user.id, LOCK_WAIT_SEC)
        return Out(screen=Screen("⏳ Предыдущее действие ещё выполняется. Подождите немного и повторите.",
                                 [[Btn("🏠 Меню", "m:home")]]), toast="Бот ещё занят предыдущим действием")
    try:
        event_name = "command" if kw.get("command") else ("callback" if kw.get("callback") else "message")
        detail = str(kw.get("command") or kw.get("text") or kw.get("callback") or "")[:80]
        try:
            await app.repo.db.execute("INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, ?, ?, ?)",
                                      user.id, event_name, detail, tu.now_ts())
        except Exception:
            log.debug("Analytics event write failed", exc_info=True)
        out = await runtime.process(app.repo, app.cfg, user.id, user.username, user.full_name,
                                    services=app.services, bot_username=app.username, **kw)
        if kw.get("text") and out.screen and "Не понял вопрос" in out.screen.text:
            try:
                await app.repo.db.execute("INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, 'unanswered', ?, ?)",
                                          user.id, str(kw.get("text"))[:120], tu.now_ts())
            except Exception:
                log.debug("Analytics event write failed", exc_info=True)
        return out
    finally:
        lock.release()


def _claim_private_message(app: App, message: Message) -> bool:
    """Защита от повторной обработки одного и того же апдейта двумя обработчиками."""
    key = (message.chat.id, message.message_id)
    if key in app.processed_private_messages:
        return False
    app.processed_private_messages.add(key)
    if len(app.processed_private_messages) > 5000:
        # Достаточно сохранить недавние ID; старые апдейты Telegram повторно не присылает бесконечно.
        app.processed_private_messages.clear()
        app.processed_private_messages.add(key)
    return True


class AntiSpamMiddleware(BaseMiddleware):
    """Многоуровневая защита от флудa: лимиты, повторы и временное охлаждение.

    Счётчики живут в памяти процесса; это защита от пользовательского флуда,
    а не замена Telegram rate limits. Обычные нажатия кнопок имеют отдельный лимит.
    """

    def __init__(self, exempt_ids: set[int] | None = None, is_admin=None):
        self.exempt_ids = exempt_ids or set()
        self.is_admin = is_admin  # async (uid) -> bool: админы бота не попадают под ограничения
        self.strike_at: dict[tuple[int, str], float] = {}
        self.events: dict[tuple[int, str], deque] = defaultdict(deque)
        self.repeats: dict[tuple[int, str], deque] = defaultdict(deque)
        self.muted_until: dict[tuple[int, str], float] = {}
        self.strikes: dict[tuple[int, str], int] = defaultdict(int)
        self.warned_at: dict[tuple[int, str], float] = {}
        self.last_signature: dict[tuple[int, str], str] = {}

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None or user.id in self.exempt_ids:
            return await handler(event, data)

        chat = getattr(event, "chat", None)
        if chat is None:
            msg = getattr(event, "message", None)
            chat = getattr(msg, "chat", None)
        chat_type = getattr(chat, "type", "private")
        scope = "callback" if isinstance(event, CallbackQuery) else (
            "group" if chat_type in ("group", "supergroup") else "private")
        # Лимиты групп изолированы: флуд в одной группе не замедляет человека в другой.
        key = (user.id, f"group:{chat.id}" if scope == "group" and chat is not None else scope)
        now = time.monotonic()

        # Пропускаем события во время временного ограничения.
        muted = self.muted_until.get(key, 0.0)
        if now < muted:
            await self._ack(event, key, now, muted - now, warn=True)  # раз в 15 с объясняем, почему бот молчит
            return None
        if muted:
            self.muted_until.pop(key, None)

        q = self.events[key]
        while q and now - q[0] > 10.0:
            q.popleft()

        # Кнопки лимитируются отдельно, чтобы не мешать обычной навигации.
        if scope == "callback":
            limit, window = 18, 5.0
        elif scope == "group":
            limit, window = 7, 5.0
        else:
            limit, window = 8, 5.0
        recent = sum(1 for stamp in q if now - stamp <= window)

        signature = ""
        if scope != "callback":
            text = getattr(event, "text", None) or getattr(event, "caption", None) or ""
            if text:
                signature = " ".join(text.casefold().split())[:300]
            elif getattr(event, "photo", None):
                signature = "[photo]"
            elif getattr(event, "document", None):
                signature = "[document]:" + str(getattr(event.document, "file_name", ""))
            if signature:
                rq = self.repeats[key]
                while rq and now - rq[0][0] > 20.0:
                    rq.popleft()
                same = sum(1 for _, sig in rq if sig == signature)
                rq.append((now, signature))
                repeat_spam = same >= 2
            else:
                repeat_spam = False
        else:
            repeat_spam = False

        if recent >= limit or repeat_spam:
            if self.is_admin is not None and await self.is_admin(user.id):
                return await handler(event, data)
            if now - self.strike_at.get(key, 0.0) > 1800.0:  # полчаса без нарушений — счётчик обнуляется
                self.strikes[key] = 0
            self.strike_at[key] = now
            self.strikes[key] += 1
            cooldown = (10.0 if self.strikes[key] == 1 else
                        30.0 if self.strikes[key] == 2 else 120.0)
            self.muted_until[key] = now + cooldown
            await self._ack(event, key, now, cooldown, warn=True)
            log.info("Антиспам: user=%s scope=%s cooldown=%ss reason=%s",
                     user.id, scope, int(cooldown), "repeat" if repeat_spam else "rate")
            return None

        q.append(now)
        if len(self.events) > 20000:
            # Очистка всех связанных индексов ограничивает память при большом числе чатов.
            self.events.clear()
            self.repeats.clear()
            self.warned_at.clear()
            self.strike_at.clear()
            self.muted_until.clear()
            self.strikes.clear()
            self.last_signature.clear()
        return await handler(event, data)

    async def _ack(self, event, key, now: float, remaining: float, warn: bool = False) -> None:
        if isinstance(event, CallbackQuery):
            try:
                await event.answer("Слишком часто. Подождите немного.", show_alert=False)
            except TelegramAPIError:
                pass
            return
        # Не засоряем групповой чат предупреждениями; личному пользователю
        # показываем предупреждение не чаще раза в 15 секунд.
        chat = getattr(event, "chat", None)
        if not warn or getattr(chat, "type", "private") != "private":
            return
        if now - self.warned_at.get(key, 0.0) < 15.0:
            return
        self.warned_at[key] = now
        try:
            await event.answer(
                f"🛡️ Сработала защита от спама. Подождите {max(1, int(remaining))} сек. "
                "и продолжайте пользоваться ботом спокойным темпом."
            )
        except (TelegramAPIError, AttributeError):
            pass


def _cmd_parts(text: str) -> tuple[str, str]:
    head, _, args = text.partition(" ")
    name = head[1:].split("@")[0].lower()
    return name, args.strip()



_INLINE_MODIFIERS = {
    "сегодня": "today", "завтра": "tomorrow", "послезавтра": "aftertomorrow",
    "неделя": "week", "наделю": "week", "week": "week",
}
_INLINE_WEEKDAYS = {
    "пн": 0, "понедельник": 0, "вт": 1, "вторник": 1, "ср": 2, "среда": 2,
    "чт": 3, "четверг": 3, "пт": 4, "пятница": 4, "сб": 5, "суббота": 5,
    "вс": 6, "воскресенье": 6,
}


_INLINE_DATE = re.compile(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?")


def _inline_date(token: str, today: date) -> date | None:
    """«25.11» или «25.11.2027». Без года — текущий год (так и «29.02» работает в високосный)."""
    m = _INLINE_DATE.fullmatch(token)
    if not m:
        return None
    day, month, year = int(m[1]), int(m[2]), int(m[3]) if m[3] else today.year
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_inline_query(raw: str, today: date) -> tuple[str, str, date]:
    """Разбирает «группа [сегодня|завтра|неделя|дата|день недели]»."""
    parts = raw.strip().split()
    if not parts:
        return "", "choices", today
    token = parts[-1].casefold().replace("ё", "е")
    mode = _INLINE_MODIFIERS.get(token)
    selected = today
    if mode is None and token in _INLINE_WEEKDAYS:
        selected = today + timedelta(days=(_INLINE_WEEKDAYS[token] - today.weekday()) % 7)
        mode = "day"
    if mode is None:
        parsed = _inline_date(token, today)
        if parsed is not None:
            selected, mode = parsed, "day"
    if mode is None:
        return raw.strip(), "choices", today
    group = " ".join(parts[:-1]).strip()
    if not group:
        return raw.strip(), "choices", today
    if mode == "today":
        selected, mode = today, "day"
    elif mode == "tomorrow":
        selected, mode = today + timedelta(days=1), "day"
    elif mode == "aftertomorrow":
        selected, mode = today + timedelta(days=2), "day"
    return group, mode, selected



def _looks_like_group_query(value: str) -> bool:
    """Код группы содержит цифры; фамилии не должны запускать поиск групп."""
    return bool(re.fullmatch(r"[A-Za-zА-Яа-яЁё]{1,8}[- ]?\d{1,4}(?:[. -]\d{1,3})?", value.strip()))


def _parse_inline_lesson_query(raw: str, today: date) -> tuple[str, str, date, int | None]:
    """Разбирает «ИС-11 пара 2 завтра» и возвращает фильтр номера пары."""
    group_input = re.sub(r"^расписание\s+(?:группы\s+)?", "", raw.strip(), flags=re.I)
    match = re.search(r"\b(?:пара|пары)\s*№?\s*(\d{1,2})\b", group_input, flags=re.I)
    lesson_num = int(match.group(1)) if match else None
    cleaned = (group_input[:match.start()] + " " + group_input[match.end():]).strip() if match else group_input
    group, mode, selected = _parse_inline_query(cleaned, today)
    if lesson_num is not None and mode == "choices":
        mode, selected = "day", today
    return group, mode, selected, lesson_num


def _is_explicit_inline_teacher_query(raw: str) -> bool:
    return bool(re.match(r"^(?:преподаватель|препод|расписание\s+преподавателя)\s+", raw.strip(), flags=re.I))


def _inline_teacher_query(raw: str) -> str:
    """Удаляет разговорный префикс перед фамилией преподавателя."""
    return re.sub(
        r"^(?:расписание(?:\s+преподавателя)?|преподаватель|препод)\s+",
        "", raw.strip(), flags=re.I,
    ).strip()


def _inline_teacher_photo_caption(text: str) -> str:
    """Короткая подпись портрета с именем и началом расписания (лимит Telegram — 1024)."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    caption = "\n".join(lines[:6])
    if len(caption) > 1024:
        caption = lines[0] if lines else "Преподаватель СГУГиТ"
    return caption[:1024]


def _teacher_result_id(name: str) -> str:
    """id для inline-результата: ASCII и не длиннее 64 байт (лимит Telegram)."""
    digest = hashlib.sha1(name.casefold().encode("utf-8")).hexdigest()[:20]
    return f"teacher-{digest}"


def _inline_pretty_schedule(text: str) -> str:
    """Преобразует текст расписания в компактные карточки, не смешивая разные блоки."""
    lines = text.splitlines()
    out: list[str] = ["📚 <b>РАСПИСАНИЕ</b>"]
    i = 0
    lesson_head = re.compile(r"^(?:<s>)?<b>(\d{1,2})(?: пара)?</b> ·\s*(.+?)–(.+?)(?:</s>)?$")
    section_starts = ("🏛 ", "🚪 ", "🧑‍🏫 ", "▶️ ", "⏭ ", "⏭️ ", "📅 ")
    while i < len(lines):
        line = lines[i].strip()
        match = lesson_head.match(line)
        if match:
            number, start_time, end_time = match.groups()
            cancelled = line.startswith("<s>")
            card = [f"⏰ <b>{fm.esc(start_time)}–{fm.esc(end_time)}</b>  ·  <b>ПАРА {int(number):02d}</b>"]
            i += 1
            detail: list[str] = []
            while i < len(lines) and lines[i].strip() and len(detail) < 4:
                current = lines[i].strip()
                if lesson_head.match(current) or current.startswith(section_starts):
                    break
                detail.append(current)
                i += 1
            if detail:
                subject = detail[0]
                if subject.startswith("📘 "):
                    # "📘 " — два символа Python, а не четыре: прежний срез терял
                    # первые две буквы названия предмета.
                    subject = "📖 <b>" + subject[2:] + "</b>"
                card.append(subject)
                for item in detail[1:]:
                    # Аудитория может быть не отдельной строкой, а последним полем
                    # общей строки метаданных (тип · преподаватель · аудитория).
                    item = re.sub(r"📍 (?!<b>)(.+?)(?= +· +|$)", r"📍 <b>\1</b>", item)
                    card.append(item)
            if cancelled:
                card.append("❌ <b>ЗАНЯТИЕ ОТМЕНЕНО</b>")
            out.append("<blockquote>" + "\n".join(card) + "</blockquote>")
            continue
        if line.startswith(("▶️ ", "⏭ ", "⏭️ ")):
            out.append("<blockquote>" + line + "</blockquote>")
        elif line.startswith("Группа "):
            out.append("🎓 <b>" + line + "</b>")
        elif line.startswith(("🏛 ", "🚪 ")):
            section = [line]
            i += 1
            if i < len(lines) and lines[i].strip() and not lines[i].strip().startswith(section_starts):
                section.append(lines[i].strip())
                i += 1
            out.append("<blockquote>" + "\n".join(section) + "</blockquote>")
            continue
        elif line.startswith("📅 <b>"):
            out.append("\n" + line)
        else:
            out.append(lines[i])
        i += 1
    rendered = "\n".join(out)
    if len(rendered) <= MAX_TEXT:
        return rendered
    # Запасной вариант — простой текст, чтобы не разрезать HTML-тег пополам.
    plain = re.sub(r"<[^>]*>", "", text).strip()
    escaped = fm.esc(plain)
    while len(escaped) > MAX_TEXT - 100 and plain:
        plain = plain[:max(1, int(len(plain) * 0.8))]
        escaped = fm.esc(plain)
    return "📚 <b>РАСПИСАНИЕ</b>\n\n" + escaped + "\n<i>Текст сокращён.</i>"

def build_router(app: App) -> Router:
    r = Router(name="main")
    async def _is_bot_admin(uid: int) -> bool:
        row = await app.repo.get_user(uid)
        return bool(row and row.get("role") == "admin")

    spam = AntiSpamMiddleware({app.cfg.superadmin_id}, _is_bot_admin)
    r.message.outer_middleware(spam)
    r.callback_query.outer_middleware(spam)
    private = F.chat.type == "private"
    group = F.chat.type.in_({"group", "supergroup"})

    async def _track_group_event(message: Message, event: str, action: str) -> None:
        chat = await app.repo.get_chat(message.chat.id)
        if not chat:
            return
        title = message.chat.title or chat.get("title") or "Без названия"
        if title != chat.get("title"):
            previous = str(chat.get("title") or "Без названия")[:80]
            await app.repo.update_chat(message.chat.id, title=title)
            try:
                await app.repo.db.execute(
                    "INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, 'group_renamed', ?, ?)",
                    message.from_user.id if message.from_user else None,
                    f"chat_id={message.chat.id};title={title[:80]};previous={previous}", tu.now_ts())
            except Exception:
                log.debug("Не удалось записать переименование группы %s", message.chat.id, exc_info=True)
        detail = f"chat_id={message.chat.id};title={title[:80]};action={action[:40]}"
        try:
            await app.repo.db.execute(
                "INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, ?, ?, ?)",
                message.from_user.id if message.from_user else None, event, detail, tu.now_ts())
        except Exception:
            log.debug("Не удалось записать активность группы %s", message.chat.id, exc_info=True)

    if hasattr(r, "inline_query"):
        # ---------------- Inline mode: быстрый выбор вида расписания прямо в любом чате ----------------
        @r.inline_query()
        async def inline_schedule(query: InlineQuery) -> None:
            try:
                await asyncio.wait_for(_inline_schedule_impl(query), timeout=7.0)
            except asyncio.TimeoutError:
                log.warning("Inline query timed out: %s", query.id)
                await _answer_inline_query(query, [InlineQueryResultArticle(
                    id="inline-timeout", title="Запрос занял слишком много времени",
                    description="Уточните группу, дату или фамилию преподавателя",
                    input_message_content=InputTextMessageContent(
                        message_text="Не успел собрать расписание. Уточните запрос и попробуйте ещё раз.",
                        parse_mode="HTML"))])
            except Exception:
                log.exception("Ошибка обработки inline query %s", query.id)
                await _answer_inline_query(query, [InlineQueryResultArticle(
                    id="inline-error", title="Не удалось собрать расписание",
                    description="Попробуйте уточнить запрос или повторить позже",
                    input_message_content=InputTextMessageContent(
                        message_text="Не удалось загрузить расписание. Попробуйте ещё раз чуть позже.",
                        parse_mode="HTML"))])

        async def _inline_schedule_impl(query: InlineQuery) -> None:
            raw = (query.query or "").strip()
            today = tu.now_local().date()
            group_query, mode, selected_day, lesson_num = _parse_inline_lesson_query(raw, today)

            teacher_query = _inline_teacher_query(raw)
            explicit_teacher = _is_explicit_inline_teacher_query(raw)
            # Коды учебных групп содержат номер (например, ИС-11). Обычную фамилию
            # нельзя отправлять в нечёткий поиск групп: он может перехватить запрос.
            group_like = _looks_like_group_query(group_query)
            if not raw and query.from_user is not None:
                user = await app.repo.get_user(query.from_user.id)
                own_group = await app.repo.get_group(user["group_id"]) if user and user.get("group_id") else None
                groups = [own_group] if own_group else []
            else:
                groups = []

            # «преподаватель Иванов» — явный поиск преподавателя.
            # Обычную фамилию без кода группы также сначала проверяем в справочнике и расписании.
            if raw and (explicit_teacher or not group_like):
                from app.bot import logic_find
                from app.bot.core import Ctx
                teacher_input = teacher_query if explicit_teacher else raw
                teacher_input, teacher_mode, teacher_day = _parse_inline_query(teacher_input, today)
                inline_ctx = Ctx(app.repo, app.cfg, {"id": query.from_user.id, "role": "student"})
                teacher_screen = await logic_find.teacher_answer(
                    inline_ctx, teacher_input, teacher_day if teacher_mode == "day" else None)
                teacher_text = teacher_screen.text[:MAX_TEXT]
                not_found = ("не нашёл ни в расписании" in teacher_text
                             or "не нашёл ни в расписании, ни в справочнике" in teacher_text)
                if not not_found:
                    clean_name = teacher_input or teacher_query or raw
                    article = InlineQueryResultArticle(
                        id=_teacher_result_id(clean_name),
                        title=f"👨‍🏫 {clean_name[:55]}",
                        description="Преподаватель · расписание, аудитория и подразделение",
                        input_message_content=InputTextMessageContent(
                            message_text=_inline_pretty_schedule(teacher_text),
                            parse_mode="HTML", disable_web_page_preview=True))
                    teacher_results = [article]
                    photo_url = teacher_screen.photo_url
                    if isinstance(photo_url, str) and photo_url.startswith(("https://sgugit.ru/", "https://www.sgugit.ru/")):
                        teacher_results.insert(0, InlineQueryResultPhoto(
                            id=_teacher_result_id(clean_name + "-photo"),
                            photo_url=photo_url,
                            thumbnail_url=photo_url,
                            title=f"🧑‍🏫 {clean_name[:55]}",
                            description="Фотография преподавателя и краткая карточка",
                            caption=_inline_teacher_photo_caption(teacher_text),
                            parse_mode="HTML"))
                    await _answer_inline_query(query, teacher_results)
                    return

            # Нечёткий поиск групп выполняем только для строк, похожих на код группы.
            if not groups and group_like and not explicit_teacher:
                groups = await app.repo.search_groups(group_query, 10)

            if not groups:
                if not raw:
                    hint = ("Выберите формат расписания своей группы или введите фамилию преподавателя. "
                            "Примеры: ИС-11, ИС-11 завтра, ИС-11 неделя, преподаватель Иванов.")
                    title = "📅 Расписание вашей группы" if query.from_user else "📅 Расписание группы"
                else:
                    hint = f"Не нашёл группу или преподавателя «{fm.esc(group_query or raw)}». Проверьте запрос."
                    title = "Ничего не найдено"
                result = InlineQueryResultArticle(
                    id="inline-help", title=title, description=hint[:180],
                    input_message_content=InputTextMessageContent(
                        message_text="📅 <b>Расписание СГУГиТ</b>\n\n" + hint,
                        parse_mode="HTML", disable_web_page_preview=True))
                await _answer_inline_query(query, [result])
                return

            async def build_group_results(group_row: dict) -> list:
                if not group_row:
                    return []
                gid = int(group_row["id"])
                title = str(group_row["name"])
                views = ([( "day", "Сегодня", today), ("day", "Завтра", today + timedelta(days=1)),
                          ("week", "На неделю", tu.monday_of(today))]
                         if mode == "choices" else
                         [(mode, "На неделю" if mode == "week" else tu.fmt_date(selected_day), selected_day)])

                # Для трёх быстрых вариантов загружаем диапазон недели одним запросом,
                # а не делаем отдельный SQL-запрос для каждого дня и недели.
                if mode == "choices":
                    monday = tu.monday_of(today)
                    sunday = monday + timedelta(days=6)
                    end_day = max(sunday, today + timedelta(days=1))
                    week_lessons = await app.repo.lessons_range(gid, tu.iso(monday), tu.iso(end_day))
                else:
                    view, label, day = views[0]
                    if view == "week":
                        monday = tu.monday_of(day)
                        week_lessons = await app.repo.lessons_range(gid, tu.iso(monday), tu.iso(monday + timedelta(days=6)))
                    else:
                        week_lessons = await app.repo.lessons_day(gid, tu.iso(day))

                built = []
                for view, label, day in views:
                    if view == "week":
                        monday = tu.monday_of(day)
                        lessons = [l for l in week_lessons if tu.iso(monday) <= l["day"] <= tu.iso(monday + timedelta(days=6))]
                        if lesson_num is not None:
                            lessons = [l for l in lessons if int(l.get("num") or 0) == lesson_num]
                        body = fm.week_text(monday, lessons, group_name=title)
                        if monday <= today <= monday + timedelta(days=6):
                            today_lessons = [l for l in lessons if l["day"] == tu.iso(today)]
                            current, upcoming = fm.now_status(today_lessons, tu.now_local())
                            status = (f"▶️ <b>Сейчас идёт: {fm.esc(current['subject'])}</b> · до {fm.esc(current['end_t'])}"
                                      if current else
                                      f"⏭ <b>Следующая: {fm.esc(upcoming['subject'])}</b> · {fm.esc(upcoming['start_t'])}–{fm.esc(upcoming['end_t'])}"
                                      if upcoming else "")
                            if status:
                                parts = body.splitlines()
                                parts.insert(2, status)
                                body = "\n".join(parts)
                    else:
                        lessons = [l for l in week_lessons if l["day"] == tu.iso(day)]
                        if lesson_num is not None:
                            lessons = [l for l in lessons if int(l.get("num") or 0) == lesson_num]
                        body = fm.day_text(day, lessons, group_name=title)
                        if day == today:
                            current, upcoming = fm.now_status(lessons, tu.now_local())
                            status = (f"▶️ <b>Сейчас идёт: {fm.esc(current['subject'])}</b> · до {fm.esc(current['end_t'])}"
                                      if current else
                                      f"⏭ <b>Следующая: {fm.esc(upcoming['subject'])}</b> · {fm.esc(upcoming['start_t'])}–{fm.esc(upcoming['end_t'])}"
                                      if upcoming else "")
                            if status:
                                parts = body.splitlines()
                                parts.insert(2, status)
                                body = "\n".join(parts)
                    body = _inline_pretty_schedule(body)
                    count = len(lessons)
                    built.append(InlineQueryResultArticle(
                        id=f"g{gid}-{view}-{tu.iso(day)}" + (f"-p{lesson_num}" if lesson_num is not None else ""),
                        title=f"{title} · " + (f"пара {lesson_num} · {label}" if lesson_num is not None else label),
                        description=(f"{fm.plural(count, 'занятие', 'занятия', 'занятий')} · нажмите, чтобы отправить" if count else
                                     "Занятий нет · нажмите, чтобы отправить"),
                        input_message_content=InputTextMessageContent(
                            message_text=body, parse_mode="HTML", disable_web_page_preview=True)))
                return built

            # Не ждём каждую группу и каждый день последовательно: медленные запросы
            # к БД не должны съедать весь короткий срок жизни inline query.
            batches = await asyncio.gather(*(build_group_results(g) for g in groups if g))
            results = [item for batch in batches for item in batch]
            await _answer_inline_query(query, results)

    # ---------------- личные сообщения ----------------
    @r.message(private, F.text.startswith("/"))
    async def private_command(message: Message) -> None:
        if message.from_user is None or not _claim_private_message(app, message):
            return
        name, args = _cmd_parts(message.text or "")

        out = await run_process(app, message.from_user, command=name, args=args)
        if out.screen is None and not out.file and not out.notify and not out.notify_timed and not out.toast:
            # неизвестная или скрытая команда (например, /admin у обычного студента): как обычный текст
            out = await run_process(app, message.from_user, text=message.text or "", text_html=message.html_text or message.text or "")
        # Сначала гарантированно показываем ответ, и только потом удаляем /start или другую команду.
        await render(app, message.chat.id, out)
        await deliver_side_effects(app, message.chat.id, out)
        await safe_delete(message)

    @r.message(private, F.text)
    async def private_text(message: Message) -> None:
        if message.from_user is None or not _claim_private_message(app, message):
            return
        out = await run_process(app, message.from_user, text=message.text or "", text_html=message.html_text or message.text or "")
        await render(app, message.chat.id, out)
        await deliver_side_effects(app, message.chat.id, out)
        await safe_delete(message)

    @r.message(private, F.photo)
    async def private_photo(message: Message) -> None:
        if message.from_user is None or not message.photo:
            return
        if not await _private_user_registered(app, message.from_user):
            out = await run_process(app, message.from_user, command="start")
            await render(app, message.chat.id, out)
            await deliver_side_effects(app, message.chat.id, out)
            await safe_delete(message)
            return
        state, _ = await app.repo.get_state(message.from_user.id)
        # Фото, которое бот разбирает сам (скан расписания сессии, фон виджета), — скачиваем.
        if state in ("ad:session_import", "me:wg:bg"):
            photo = message.photo[-1]
            if (photo.file_size or 0) > MAX_UPLOAD:
                out = Out(screen=Screen("Фото слишком большое (максимум 5 МБ)."))
            else:
                buf = io.BytesIO()
                try:
                    await app.bot.download(photo, destination=buf)
                    name = "session-scan.jpg" if state == "ad:session_import" else "widget-bg.jpg"
                    out = await run_process(app, message.from_user, document=(name, buf.getvalue()))
                except TelegramAPIError:
                    out = Out(screen=Screen("Не удалось скачать фото, попробуйте ещё раз."))
            await render(app, message.chat.id, out)
            await deliver_side_effects(app, message.chat.id, out)
            await safe_delete(message)
            return
        out = await run_process(app, message.from_user, attachment_file_id=message.photo[-1].file_id,
                                attachment_kind="photo", attachment_caption=message.caption or "",
                                attachment_caption_html=message.html_caption or message.caption or "")
        await render(app, message.chat.id, out)
        await deliver_side_effects(app, message.chat.id, out)
        await safe_delete(message)

    @r.message(private, F.document)
    async def private_document(message: Message) -> None:
        if message.from_user is None or message.document is None:
            return
        if not await _private_user_registered(app, message.from_user):
            out = await run_process(app, message.from_user, command="start")
            await render(app, message.chat.id, out)
            await deliver_side_effects(app, message.chat.id, out)
            await safe_delete(message)
            return
        doc = message.document
        limit = MAX_UPLOAD
        if (doc.file_size or 0) > MAX_UPLOAD and message.from_user.id == app.cfg.superadmin_id:
            state, _ = await app.repo.get_state(message.from_user.id)
            if state == "ad:restore":
                limit = MAX_RESTORE
        if (doc.file_size or 0) > limit:
            out = Out(screen=Screen(f"Файл слишком большой (максимум {limit // (1024 * 1024)} МБ)."))
        else:
            buf = io.BytesIO()
            try:
                await app.bot.download(doc, destination=buf)
                out = await run_process(app, message.from_user, document=(doc.file_name or "file", buf.getvalue()), attachment_file_id=getattr(doc, "file_id", None))
            except TelegramAPIError:
                out = Out(screen=Screen("Не удалось скачать файл, попробуйте ещё раз."))
        await render(app, message.chat.id, out)
        await deliver_side_effects(app, message.chat.id, out)
        await safe_delete(message)

    @r.message(private)
    async def private_other(message: Message) -> None:
        if message.from_user and not await _private_user_registered(app, message.from_user):
            out = await run_process(app, message.from_user, command="start")
            await render(app, message.chat.id, out)
            await deliver_side_effects(app, message.chat.id, out)
        await safe_delete(message)  # стикеры, фото и прочее: держим чат чистым

    # ---------------- кнопки ----------------
    @r.callback_query(F.data.startswith("gsc:"))
    async def group_schedule_change_cb(cb: CallbackQuery) -> None:
        msg = cb.message
        if cb.data is None or not isinstance(msg, Message) or msg.chat.type not in ("group", "supergroup"):
            await _safe_answer(cb)
            return
        parts = cb.data.split(":")
        if len(parts) != 3 or parts[1] not in ("ok", "no") or not parts[2].isdigit():
            await _safe_answer(cb)
            return
        change_id = int(parts[2])
        change = await app.repo.get_group_schedule_change(change_id)
        if not change or change["chat_id"] != msg.chat.id:
            await _safe_answer(cb, "Изменение не найдено или уже обработано", True)
            return
        # Предложить изменение может любой участник, но применять его к общему
        # расписанию должны только администраторы/добавивший бота.
        chat = await app.repo.get_chat(msg.chat.id)
        user = await app.repo.get_user(cb.from_user.id)
        tg_admin = await _is_tg_admin(app, msg.chat.id, cb.from_user.id)
        if not chat or not logic_chat.can_manage(user, chat, app.cfg.superadmin_id, tg_admin):
            await _safe_answer(cb, "Подтвердить изменение могут только администраторы чата", True)
            return
        approved = parts[1] == "ok"
        changed = await app.repo.decide_group_schedule_change(change_id, cb.from_user.id, approved)
        if not changed:
            await _safe_answer(cb, "Это предложение уже обработано", True)
            return
        if approved:
            action_text = {"cancel": "отменено", "move": "перенесено", "add": "добавлено", "room": f"переведено в аудиторию {fm.esc(change.get('room') or '')}"}[change["action"]]
            if change["action"] == "room":
                try:
                    chat_info = await app.bot.get_chat(msg.chat.id)
                    pinned = getattr(chat_info, "pinned_message", None)
                    pinned_text = getattr(pinned, "text", None) if pinned else None
                    if pinned_text:
                        updated_text, _ = update_pinned_room_text(
                            pinned_text, change["day"], int(change["lesson_num"]),
                            change["subject"], change.get("room") or "")
                        if updated_text is not None:
                            try:
                                await app.bot.edit_message_text(
                                    chat_id=msg.chat.id, message_id=pinned.message_id,
                                    rich_message=InputRichMessage(html=schedule_rich_html(updated_text)),
                                    reply_markup=getattr(pinned, "reply_markup", None))
                            except TelegramAPIError:
                                await app.bot.edit_message_text(
                                    updated_text, chat_id=msg.chat.id, message_id=pinned.message_id,
                                    parse_mode="HTML", reply_markup=getattr(pinned, "reply_markup", None))
                except TelegramAPIError as exc:
                    log.debug("Pinned schedule was not updated in chat %s: %s", msg.chat.id, exc)
                except Exception:
                    log.exception("Unexpected error while updating pinned schedule in chat %s", msg.chat.id)
            text = (f"✅ Предложение одобрено администрацией: занятие «{fm.esc(change['subject'])}» "
                    f"{tu.fmt_date(tu.parse_iso(change['day']))}, пара №{change['lesson_num']} — {action_text}."
                    "\n"
                    f"<i>Источник: {fm.esc(change['author_label'])}.</i> "
                    "Решение зафиксировано. Само расписание на сайте СГУГиТ автоматически не изменяется.")
        else:
            text = "Изменение отклонено. Расписание не менялось."
        try:
            await msg.edit_text(text, reply_markup=None)
        except TelegramAPIError:
            await _reply_group(app, msg, text, await app.repo.get_chat(msg.chat.id))
        await _safe_answer(cb, "Готово")


    @r.callback_query(F.data.startswith("ghw:"))
    async def group_homework_undo_cb(cb: CallbackQuery) -> None:
        """«✖ Не задание»: убрать запись, которую бот ошибочно сделал из сообщения в чате."""
        msg = cb.message
        if cb.data is None or not isinstance(msg, Message) or msg.chat.type not in ("group", "supergroup"):
            await _safe_answer(cb)
            return
        parts = cb.data.split(":")
        if len(parts) != 3 or parts[1] != "no" or not parts[2].isdigit():
            await _safe_answer(cb)
            return
        hid = int(parts[2])
        chat = await app.repo.get_chat(msg.chat.id)
        hw = await app.repo.get_hw(hid)
        if not chat or not hw or hw.get("group_id") != chat.get("group_id"):
            await _safe_answer(cb, "Запись не найдена", True)
            return
        if hw.get("status") == "deleted":
            await _safe_answer(cb, "Запись уже убрана", True)
            return
        uid = cb.from_user.id
        if hw.get("author_id") != uid and uid != app.cfg.superadmin_id:
            user = await app.repo.get_user(uid)
            tg_admin = await _is_tg_admin(app, msg.chat.id, uid)
            if not logic_chat.can_manage(user, chat, app.cfg.superadmin_id, tg_admin):
                await _safe_answer(cb, "Убрать запись может автор сообщения или администратор чата", True)
                return
        await app.repo.set_hw_status(hid, "deleted", uid)
        await app.repo.audit(uid, "hw_delete", f"{hid} chat")
        text = f"🗑 Убрал запись по предмету «{fm.esc(hw.get('subject') or '')}»: это было не задание."
        try:
            await msg.edit_text(text, reply_markup=None)
        except TelegramAPIError:
            pass
        await _safe_answer(cb, "Убрал")

    @r.callback_query(F.data.startswith("cs:"))
    async def chat_settings_cb(cb: CallbackQuery) -> None:
        # Панель групповых настроек открывается из лички: там тоже нельзя обходить регистрацию.
        if (isinstance(cb.message, Message) and cb.message.chat.type == "private"
                and not await _private_user_registered(app, cb.from_user)):
            out = await run_process(app, cb.from_user, command="start")
            await render(app, cb.message.chat.id, out, source=cb.message)
            await deliver_side_effects(app, cb.message.chat.id, out)
            await _safe_answer(cb)
            return
        try:
            await _chat_settings_action(app, cb)
        finally:
            try:
                await cb.answer()
            except TelegramAPIError:
                pass

    @r.callback_query(F.data.startswith("pe:"))
    async def physical_education_callback(cb: CallbackQuery) -> None:
        msg = cb.message
        if cb.data is None or not isinstance(msg, Message):
            await _safe_answer(cb)
            return
        user = await app.repo.get_user(cb.from_user.id)
        if user is None:
            user = {"id": cb.from_user.id, "role": "student", "group_id": None}
        ctx = Ctx(app.repo, app.cfg, user)
        try:
            scr = await logic_physical_education.callback(ctx, cb.data)
            await render(app, msg.chat.id, Out(screen=scr), source=msg)
        except Exception:
            await _safe_answer(cb, "Не удалось обновить список, попробуйте ещё раз", True)
            raise
        await _safe_answer(cb)

    @r.callback_query()
    async def on_callback(cb: CallbackQuery) -> None:
        msg = cb.message
        if cb.data is None or not isinstance(msg, Message) or msg.chat.type != "private":
            await _safe_answer(cb)
            return
        try:
            out = await run_process(app, cb.from_user, callback=cb.data)
        except Exception:
            await _safe_answer(cb, "Что-то пошло не так, попробуйте ещё раз", True)
            raise
        await render(app, msg.chat.id, out, source=msg)
        await deliver_side_effects(app, msg.chat.id, out)
        await _safe_answer(cb, out.toast, out.alert)

    # ---------------- группы ----------------
    @r.my_chat_member()
    async def bot_membership(event: ChatMemberUpdated) -> None:
        if event.chat.type not in ("group", "supergroup"):
            return
        new = getattr(event.new_chat_member.status, "value", event.new_chat_member.status)
        old = getattr(event.old_chat_member.status, "value", event.old_chat_member.status)
        if new in ("left", "kicked"):
            chat = await app.repo.get_chat(event.chat.id)
            if chat:
                await app.repo.update_chat(event.chat.id, active=0)
                await app.repo.cancel_pending_for_chat(event.chat.id)
                detail = f"chat_id={event.chat.id};title={(event.chat.title or chat.get('title') or 'Без названия')[:80]};by={event.from_user.id if event.from_user else 'unknown'}"
                try:
                    await app.repo.db.execute(
                        "INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, 'group_removed', ?, ?)",
                        event.from_user.id if event.from_user else None, detail, tu.now_ts())
                except Exception:
                    log.debug("Не удалось записать удаление бота из группы %s", event.chat.id, exc_info=True)
            return
        if old in ("left", "kicked") and new in ("member", "administrator"):
            adder = await app.repo.get_user(event.from_user.id) if event.from_user else None
            gid = adder.get("group_id") if adder else None
            chat = await app.repo.upsert_chat(event.chat.id, event.chat.title, gid, event.from_user.id if event.from_user else None)
            adder_username = (event.from_user.username or "").replace(";", "") if event.from_user else ""
            adder_name = " ".join(filter(None, (
                event.from_user.first_name if event.from_user else "",
                event.from_user.last_name if event.from_user else "",
            ))).replace(";", "")
            detail = (
                f"chat_id={event.chat.id};title={(event.chat.title or 'Без названия')[:80]};"
                f"by={event.from_user.id if event.from_user else 'unknown'};"
                f"by_username={adder_username};by_name={adder_name}"
            )
            try:
                await app.repo.db.execute(
                    "INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, 'group_added', ?, ?)",
                    event.from_user.id if event.from_user else None, detail, tu.now_ts())
            except Exception:
                log.debug("Не удалось записать добавление бота в группу %s", event.chat.id, exc_info=True)
            group = await app.repo.get_group(chat.get("group_id"))
            if logic_chat.new_ui(app.repo):
                text, markup = _welcome(app, event.chat.id, group)
            else:
                text, markup = _welcome_classic(app, group)
            try:
                await app.bot.send_message(event.chat.id, text, reply_markup=markup)
            except TelegramAPIError:
                log.warning("Не удалось отправить приветствие в чат %s", event.chat.id)

    @r.message(group, F.pinned_message)
    async def remove_own_pin_notice(message: Message) -> None:
        # При закрепе Telegram пишет служебное «бот закрепил сообщение».
        # Удаляем только свои такие уведомления, закрепы админов не трогаем.
        if message.from_user is None or message.from_user.id != app.bot.id:
            return
        if message.pinned_message is None:
            return
        await safe_delete(message)

    @r.message(group, F.new_chat_title)
    async def group_title_changed(message: Message) -> None:
        chat = await app.repo.get_chat(message.chat.id)
        if not chat:
            return
        title = message.new_chat_title or message.chat.title or "Без названия"
        previous = str(chat.get("title") or "Без названия")[:80]
        await app.repo.update_chat(message.chat.id, title=title)
        try:
            await app.repo.db.execute(
                "INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, 'group_renamed', ?, ?)",
                message.from_user.id if message.from_user else None,
                f"chat_id={message.chat.id};title={title[:80]};previous={previous}", tu.now_ts())
        except Exception:
            log.debug("Не удалось записать переименование группы %s", message.chat.id, exc_info=True)

    @r.message(group, F.new_chat_photo)
    async def group_photo_changed(message: Message) -> None:
        chat = await app.repo.get_chat(message.chat.id)
        if not chat:
            return
        title = message.chat.title or chat.get("title") or "Без названия"
        try:
            await app.repo.db.execute(
                "INSERT INTO analytics_events (user_id, event, detail, created_at) VALUES (?, 'group_photo_changed', ?, ?)",
                message.from_user.id if message.from_user else None,
                f"chat_id={message.chat.id};title={title[:80]}", tu.now_ts())
        except Exception:
            log.debug("Не удалось записать изменение аватарки группы %s", message.chat.id, exc_info=True)

    @r.message(group, F.text.startswith("/"))
    async def group_command(message: Message) -> None:
        if message.from_user is None or message.from_user.is_bot:
            return
        name, args = _cmd_parts(message.text or "")
        # команда адресована другому боту?
        head = (message.text or "").split(" ")[0]
        if "@" in head and head.split("@")[1].lower() != app.username.lower():
            return
        await _track_group_event(message, "group_command", name)
        chat = await app.repo.get_chat(message.chat.id)
        if name not in {"start", "help"} and app.repo.flag("group_require_start"):
            user_row = await app.repo.get_user(message.from_user.id)
            if not user_row or not user_row.get("private_started"):
                link = f"https://t.me/{app.username}?start=group_access"
                await _reply_group(app, message,
                    "Чтобы пользоваться ботом в группе, сначала откройте его в личных сообщениях и нажмите /start.\n"
                    f"👉 <a href=\"{link}\">Запустить бота</a>", chat)
                return
        if name == "settings":
            await _send_chat_settings(app, message, chat)
            return
        if name in {"start", "help"}:
            chat = await _bind_adder_group_if_ready(app, chat, message.from_user.id)
            if chat and chat.get("group_id"):
                g = await app.repo.get_group(chat["group_id"])
                group_name = fm.esc(g["name"]) if g else "неизвестная группа"
                text = (f"🤖 <b>Бот расписания СГУГиТ</b>\nГруппа чата: <b>{group_name}</b>\n\n"
                        "📅 /today — сегодня\n🌅 /tomorrow — завтра\n🗓 /week — неделя\n"
                        "⏭ /next — следующая пара\n📝 /hw — задания\n⚙️ /settings — настройки\n\n"
                        f"Можно написать @{app.username} и задать вопрос обычным языком.")
            else:
                text = ("🤖 <b>Бот расписания СГУГиТ</b>\nЧат пока не привязан к учебной группе.\n"
                        f"Откройте /settings и нажмите {_bind_hint(app)}.\n"
                        "Если вы добавили бота, но ещё не зарегистрированы, сначала откройте бота в личных сообщениях "
                        "и пройдите регистрацию.")
            await _reply_group(app, message, text, chat)
            return
        if name == "group":
            chat = await _bind_adder_group_if_ready(app, chat, message.from_user.id)
            g = await app.repo.get_group(chat.get("group_id")) if chat and chat.get("group_id") else None
            if g:
                text = f"👥 Группа этого чата: <b>{fm.esc(g['name'])}</b>\nНастройки: /settings"
            else:
                text = f"Группа чата пока не выбрана. Откройте /settings и нажмите {_bind_hint(app)}."
            await _reply_group(app, message, text, chat)
            return
        if name not in logic_router.GROUP_COMMANDS:
            return
        chat = await _bind_adder_group_if_ready(app, chat, message.from_user.id)
        if not chat or not chat.get("group_id"):
            await _reply_group(app, message, f"Чат пока не привязан к группе. Откройте /settings и нажмите {_bind_hint(app)}.", chat)
            return
        ctx = Ctx(app.repo, app.cfg, {"id": message.from_user.id, "group_id": None, "subgroup": None, "role": "student"})
        scr = await logic_router.group_command(ctx, chat["group_id"], name)
        if scr:
            cleanup_day = (tu.today() + timedelta(days=1)) if name == "tomorrow" else (tu.today() if name == "today" else None)
            scheduled = False
            if cleanup_day and chat.get("cleanup_on", 0) and message.ephemeral_message_id is None:
                delete_at = await _group_cleanup_timestamp(app, chat["group_id"], cleanup_day)
                if delete_at:
                    sent = await _reply_group(app, message, scr.text, chat, auto_delete=False, rich=scr.rich)
                    if sent:
                        await _schedule_group_cleanup(app, message.chat.id, message.message_id, sent.message_id, delete_at)
                        scheduled = True
            if not scheduled:
                await _reply_group(app, message, scr.text, chat, rich=scr.rich)

    @r.message(group, F.text)
    async def group_text(message: Message) -> None:
        if message.from_user is None or message.from_user.is_bot or not message.text:
            return
        chat = await app.repo.get_chat(message.chat.id)
        if not chat or not chat.get("group_id"):
            return

        text = message.text
        mention = re.compile(rf"(?<![\w@])@{re.escape(app.username)}(?![\w])", re.IGNORECASE)
        addressed = bool(mention.search(text))
        rt = message.reply_to_message
        if rt is not None and rt.from_user is not None and rt.from_user.id == app.bot.id:
            addressed = True
        if app.repo.flag("group_require_start"):
            user_row = await app.repo.get_user(message.from_user.id)
            if not user_row or not user_row.get("private_started"):
                if addressed:
                    link = f"https://t.me/{app.username}?start=group_access"
                    await _reply_group(app, message,
                        "Чтобы задавать вопросы боту в группе, сначала откройте его в личных сообщениях и нажмите /start.\n"
                        f'👉 <a href="{link}">Запустить бота</a>', chat)
                return

        # Домашние задания распознаются независимо от режима умных ответов.
        # Запись создаётся только при явном маркере задания и совпадении предмета с расписанием группы.
        captured = await capture_group_assignment(
            Ctx(app.repo, app.cfg, {"id": message.from_user.id, "group_id": None,
                                    "subgroup": None, "role": "student"}),
            chat["group_id"], message.text, message.from_user.id)
        if captured:
            if not captured.get("duplicate"):
                due = (f" · срок {tu.fmt_date(tu.parse_iso(captured['due_day']))}"
                       if captured.get("due_day") else "")
                lesson = (f" · к паре {tu.fmt_date(tu.parse_iso(captured['lesson_day']))}"
                          if captured.get("lesson_day") else "")
                if app.repo.flag("group_strict_nlu") and captured.get("id"):
                    # Показываем, что именно записано, и даём убрать ошибочную запись одной кнопкой.
                    snippet = " ".join(str(captured.get("text") or "").split())
                    snippet = snippet if len(snippet) <= 90 else snippet[:89].rstrip() + "…"
                    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                        text="✖ Не задание", callback_data=f"ghw:no:{captured['id']}")]])
                    await _reply_group(app, message,
                        f"📝 Записал задание по предмету <b>{fm.esc(captured['subject'])}</b>{due}{lesson}:\n"
                        f"«{fm.esc(snippet)}»\n"
                        "Оно появится в разделе «Задания» и рядом с парой.", chat, reply_markup=kb)
                else:
                    await _reply_group(app, message,
                        f"📝 Записал задание по предмету <b>{fm.esc(captured['subject'])}</b>{due}{lesson}. "
                        "Оно появится в разделе «Задания» и рядом с соответствующей парой.", chat)
            # Одно сообщение не должно одновременно создавать задание и запускать
            # распознавание вопроса/изменения расписания.
            return
        # Отмены и переносы ловим всегда, независимо от умных ответов.
        # Обычные вопросы при smart_mode = off по-прежнему молчат.

        active = chat["smart_mode"] == "active" and app.questions is not None
        if active:  # ответ человека может закрыть ожидающий вопрос
            await app.questions.mark_answers(message.chat.id, message.from_user.id, text,
                                             rt.message_id if rt is not None else None)
        if addressed:
            text = mention.sub("", text).strip()
        if len(text) > 300:
            return
        ctx = Ctx(app.repo, app.cfg, {"id": message.from_user.id, "group_id": None, "subgroup": None, "role": "student"})
        draft = clarification = None
        strict = app.repo.flag("group_strict_nlu")
        if (not strict or chat_signals.is_statement(text)) and "?" not in text and not re.search(r"\b(что|какие|кто|когда|почему|где|может|ли)\b", text.lower()) and re.search(r"\b(не будет|не состоится|отмен\w*|не провод\w*|снял\w*|убрал\w*|будет|будут|добав\w*|постав\w*|перенес\w*|перенос|замен\w*|начнется|начинается|появ\w*|назнач\w*|переставил\w*|аудитор\w*|ауд\.|кабинет\w*|каб\.|вместо|поменя\w*|перевел\w*|переместил\w*)\b", text.lower()):
            catalog = await app.repo.subject_catalog()
            from_day = tu.iso(ctx.today - timedelta(days=30))
            to_day = tu.iso(ctx.today + timedelta(days=90))
            lessons = await app.repo.lessons_range(chat["group_id"], from_day, to_day)
            draft, clarification = parse_group_change(text, ctx.today, catalog, lessons, strict=strict)
        if clarification:
            await _reply_group(app, message, clarification, chat)
            return
        if draft:
            author_label = ("@" + message.from_user.username) if message.from_user.username else (message.from_user.full_name or str(message.from_user.id))
            change_id = await app.repo.create_group_schedule_change(
                gid=chat["group_id"], chat_id=message.chat.id, day=draft.day, num=draft.num,
                action=draft.action, subject=draft.subject, start=draft.start, end=draft.end, room=draft.room,
                author_id=message.from_user.id, author_label=author_label, message_id=message.message_id)
            verb = {"cancel": "отменить", "move": "перенести", "add": "добавить", "room": "изменить аудиторию на " + draft.room}[draft.action]
            preview = (f"Понял предложение: {verb} «{fm.esc(draft.subject)}» "
                       f"{tu.fmt_date(tu.parse_iso(draft.day))}, пара №{draft.num} "
                       f"({draft.start}–{draft.end})" + (f", аудитория {fm.esc(draft.room)}" if draft.action == "room" else "") + ".\n"
                       f"Источник: {fm.esc(author_label)}.\n\nПодтвердить изменение общего расписания группы?")
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"gsc:ok:{change_id}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"gsc:no:{change_id}")
            ]])
            try:
                sent = await message.reply(preview, reply_markup=kb)
                minutes = (chat or {}).get("autodelete_min", 0)
                if minutes:
                    app.spawn(_delete_later(sent, minutes * 60))
            except TelegramAPIError:
                await app.repo.decide_group_schedule_change(change_id, message.from_user.id, False)
            return
        if chat["smart_mode"] == "off" and not logic_physical_education.is_query(text):
            return
        request_text = text
        scr = await logic_router.group_text(ctx, chat["group_id"], text, chat["smart_mode"], addressed)
        if scr is not None:
            await _track_group_event(message, "group_question", "question")
        if scr is None:
            if active and not addressed:  # вопрос без обращения к боту: ждём, ответят ли люди
                await app.questions.consider(chat, message.from_user.id, message.message_id, text)
            return
        if chat.get("private_questions", 0) and re.search(
                r"\b(расписан\w*|пара|пары|занят\w*|аудитор\w*|предмет\w*|кто ведет|кто ведёт|где проходит|сегодня|завтра|послезавтра)\b",
                request_text.casefold()):
            try:
                await _send_screen_message(app.bot, message.from_user.id, scr)
            except TelegramForbiddenError:
                link = f"https://t.me/{app.username}?start=group_access"
                await _reply_group(app, message,
                    f"Чтобы получить ответ приватно, сначала откройте бота в личных сообщениях: <a href=\"{link}\">открыть бота</a>.", chat)
            except TelegramAPIError:
                await _reply_group(app, message, "Не удалось отправить ответ в личные сообщения. Попробуйте открыть бота и повторить вопрос.", chat)
            else:
                await _reply_group(app, message, "📩 Ответ отправлен вам в личные сообщения.", chat)
            return
        key = (message.chat.id, scr.text[:40])
        now = time.monotonic()
        if now - app.last_group_answer.get(key, 0) < 20:
            return  # антифлуд: одинаковый ответ в чат не чаще раза в 20 секунд
        app.last_group_answer[key] = now  # временная отметка защищает и от параллельных одинаковых запросов
        while len(app.last_group_answer) > 5000:
            app.last_group_answer.pop(next(iter(app.last_group_answer)), None)
        cleanup_day = None
        if chat.get("cleanup_on", 0) and re.search(r"\bзавтра\b", request_text.casefold()) and (
                "расписание" in scr.text.casefold() or "📅" in scr.text):
            cleanup_day = tu.today() + timedelta(days=1)
        if cleanup_day:
            delete_at = await _group_cleanup_timestamp(app, chat["group_id"], cleanup_day)
            if delete_at:
                sent = await _reply_group(app, message, scr.text, chat, auto_delete=False, rich=scr.rich)
                if sent:
                    await _schedule_group_cleanup(app, message.chat.id, message.message_id, sent.message_id, delete_at)
                    return
        sent = await _reply_group(app, message, scr.text, chat, rich=scr.rich)
        if sent is None and app.last_group_answer.get(key) == now:
            # Не блокируем повторный запрос после временной ошибки Telegram.
            app.last_group_answer.pop(key, None)

    return r


async def _safe_answer(cb: CallbackQuery, text: str | None = None, alert: bool = False) -> None:
    try:
        await cb.answer(text=text, show_alert=alert)
    except TelegramAPIError:
        pass


async def _reply_group(app: App, message: Message, text: str, chat: dict | None,
                      auto_delete: bool = True, rich: bool = False,
                      reply_markup: InlineKeyboardMarkup | None = None) -> Message | None:
    try:
        if rich:
            try:
                sent = await message.reply_rich(InputRichMessage(html=schedule_rich_html(text)))
            except TelegramAPIError as e:
                log.debug("Rich reply недоступен, используем обычный текст: %s", e)
                sent = await message.reply(text[:MAX_TEXT], parse_mode="HTML")
        elif reply_markup is not None:
            sent = await message.reply(text[:MAX_TEXT], parse_mode="HTML", reply_markup=reply_markup)
        else:
            sent = await message.reply(text[:MAX_TEXT], parse_mode="HTML")
    except TelegramBadRequest as e:
        if not _is(e, "can't parse entities"):
            log.warning("Ответ в группе не отправлен: %s", e)
            return
        log.exception("Не удалось разобрать HTML ответа в чате %s", message.chat.id)
        return None
    except TelegramAPIError as e:
        log.warning("Ответ в группе не отправлен: %s", e)
        return None
    minutes = (chat or {}).get("autodelete_min", 0)
    # Эфемерные ответы Telegram исчезают сами; у них нет обычного message_id для планировщика.
    if auto_delete and minutes and sent.ephemeral_message_id is None:
        await app.repo.db.execute(
            "INSERT INTO scheduled_deletions (chat_id, message_id, delete_at) VALUES (?, ?, ?)",
            int(message.chat.id), int(sent.message_id), tu.now_ts() + max(60, int(minutes) * 60))
    return sent


async def _group_cleanup_timestamp(app: App, group_id: int, day) -> int | None:
    lessons = await app.repo.lessons_day(group_id, tu.iso(day))
    ends = [tu.hhmm_to_min(l["end_t"]) for l in lessons if not l.get("cancelled")]
    ends = [minute for minute in ends if minute is not None]
    if not ends:
        return None
    when = tu.local_to_utc(day, tu.min_to_hhmm(max(ends)))
    timestamp = int(when.timestamp())
    return timestamp if timestamp > tu.now_ts() else None


async def _schedule_group_cleanup(app: App, chat_id: int, source_message_id: int,
                                  answer_message_id: int, delete_at: int) -> None:
    # Удаляем только исходный запрос и ответ бота. Сервисное уведомление Telegram
    # о закреплении сообщения не регистрируется здесь и остаётся в истории чата.
    for message_id in {int(source_message_id), int(answer_message_id)}:
        await app.repo.db.execute(
            "INSERT INTO scheduled_deletions (chat_id, message_id, delete_at) VALUES (?, ?, ?)",
            int(chat_id), message_id, int(delete_at))


async def _delete_later(message: Message, seconds: int) -> None:
    await asyncio.sleep(seconds)
    await safe_delete(message)


async def _is_tg_admin(app: App, chat_id: int, uid: int) -> bool:
    try:
        member = await app.bot.get_chat_member(chat_id, uid)
    except TelegramAPIError:
        return False
    return getattr(member.status, "value", member.status) in ("creator", "administrator")


async def _bind_adder_group_if_ready(app: App, chat: dict | None, uid: int) -> dict | None:
    """Если добавивший бота зарегистрировался позже, автоматически привязываем его группу."""
    if chat is None or chat.get("group_id") is not None or chat.get("added_by") != uid:
        return chat
    user = await app.repo.get_user(uid)
    if user and user.get("group_id"):
        await app.repo.update_chat(chat["chat_id"], group_id=user["group_id"])
        return await app.repo.get_chat(chat["chat_id"])
    return chat


async def _send_chat_settings(app: App, message: Message, chat: dict | None) -> None:
    if message.from_user is None:
        return
    if chat is None:
        chat = await app.repo.upsert_chat(message.chat.id, message.chat.title, None, None)
    chat = await _bind_adder_group_if_ready(app, chat, message.from_user.id)
    user = await app.repo.get_user(message.from_user.id)
    tg_admin = await _is_tg_admin(app, message.chat.id, message.from_user.id)
    if not logic_chat.can_manage(user, chat, app.cfg.superadmin_id, tg_admin):
        await _reply_group(app, message, "Настройки доступны администраторам группы и пользователю, который добавил бота.", chat)
        return
    if logic_chat.new_ui(app.repo):
        scr = await logic_chat.main_screen(app.repo, chat, await _bot_rights(app, message.chat.id))
    else:
        scr = await logic_chat.screen(app.repo, chat)
    # Настройки видит только тот, кто их открыл; если Telegram не умеет — по-старому, всем.
    if await _send_only_to(app, message, scr, message.from_user.id):
        return
    await _send_screen_message(app.bot, message.chat.id, scr, reply_markup=to_markup(scr.kb))


def _bind_hint(app: App) -> str:
    """Как называется путь к привязке группы в той панели, что сейчас включена."""
    return "«👥 Группа»" if logic_chat.new_ui(app.repo) else "«🔗 Привязать группу»"


def _welcome_classic(app: App, group: dict | None) -> tuple[str, InlineKeyboardMarkup]:
    """Прежнее приветствие — для выключателя «Новая панель настроек чата»."""
    if group:
        text = (f"👋 <b>Бот расписания СГУГиТ подключён!</b>\n"
                f"Чат привязан к группе <b>{fm.esc(group['name'])}</b>\n\n"
                "📅 <b>Что умею</b>\n"
                "• Расписание на сегодня, завтра и всю неделю (с типом занятия: лекция, практика, лабораторная).\n"
                "• Следующая пара и время до неё.\n"
                "• Задания группы.\n"
                "• Поиск преподавателя и подсказки по расписанию.\n\n"
                "💬 Ответьте на сообщение бота или упомяните его и задайте вопрос обычными словами: "
                "«какие завтра пары?», «что у нас на неделе?», «какая следующая пара?».\n\n"
                "⚙️ Для управления чатом нажмите единственную кнопку под этим сообщением — откроется личный бот, а в нём панель настроек. "
                "Команды /today, /tomorrow, /week, /next и /hw позволяют быстро запросить данные прямо в чате.\n"
                "🔧 В панели можно включить вечернюю сводку, закреп и автоматическую очистку вопросов. "
                "Для закрепа нужно право «Закреплять сообщения», а для удаления команд участников — «Удалять сообщения».\n\n"
                "ℹ️ В стандартном режиме Telegram бот видит команды, упоминания и ответы на его сообщения. "
                "Чтобы понимать любые сообщения чата, отключите Group Privacy в @BotFather или выдайте боту права администратора.")
    else:
        text = ("👋 <b>Бот расписания СГУГиТ добавлен!</b>\n\n"
                "Чтобы включить расписание, привяжите к чату учебную группу. "
                "Откройте личный бот кнопкой ниже, чтобы зарегистрироваться, затем вернитесь в чат. "
                "Если добавивший уже выбрал группу, привязка выполнится автоматически.\n\n"
                "После настройки бот покажет расписание на день и неделю, тип занятия, следующую пару "
                "и задания. Можно задавать вопросы обычными словами, отвечая на сообщение бота.\n\n"
                "Команды /settings, /today, /tomorrow, /week, /next и /hw остаются запасным вариантом.")
    # Небольшие кнопки под приветствием: открыть личного бота для настройки
    # или сразу вставить расписание этой группы через Telegram Inline Mode.
    if group:
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="📅 Вставить расписание",
                switch_inline_query_current_chat=group["name"],
            ),
            InlineKeyboardButton(
                text="⚙️ Настроить",
                url=f"https://t.me/{app.username}?start=group_access",
            ),
        ]])
    else:
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="👤 Настроить бота",
                url=f"https://t.me/{app.username}?start=group_access",
            )
        ]])
    return text, markup


def _welcome(app: App, chat_id: int, group: dict | None) -> tuple[str, InlineKeyboardMarkup]:
    """Короткое приветствие при добавлении в чат: что уже готово, что попробовать, где настройки."""
    settings = InlineKeyboardButton(text="⚙️ Настройки", callback_data=f"cs:{chat_id}:new")
    if group:
        text = (f"👋 <b>Бот расписания СГУГиТ в чате</b>\n"
                f"Чат привязан к группе <b>{fm.esc(group['name'])}</b>.\n\n"
                "<b>Попробуйте</b>\n"
                "• /today — пары на сегодня, /tomorrow — на завтра, /next — следующая пара\n"
                f"• Упомяните @{app.username} и спросите обычными словами: «какие завтра пары?»\n\n"
                "Вечернюю сводку, ответы на вопросы и уборку чата настраивают админы чата — кнопка «⚙️ Настройки».")
        return text, InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="📅 Вставить расписание", switch_inline_query_current_chat=group["name"]),
            settings,
        ]])
    text = ("👋 <b>Бот расписания СГУГиТ в чате</b>\n"
            "Осталось выбрать группу — без неё бот не знает, чьё расписание показывать.\n\n"
            "1. Откройте бота в личных сообщениях, чтобы зарегистрироваться и выбрать свою группу.\n"
            "2. Вернитесь сюда: «⚙️ Настройки» → «👥 Группа».")
    return text, InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="👤 Открыть бота", url=f"https://t.me/{app.username}?start=group_access"),
        settings,
    ]])


async def _send_panel(app: App, chat_id: int, scr: Screen, receiver_id: int) -> None:
    """Новая панель настроек по кнопке «⚙️ Настройки»: видна только нажавшему, если Telegram умеет."""
    if NEW_TG_FEATURES and "ephemeral_message_parameters" in _SEND_FIELDS:
        from aiogram.types import EphemeralMessageParameters
        try:
            await app.bot.send_message(chat_id, scr.text[:MAX_TEXT], reply_markup=to_markup(scr.kb), parse_mode="HTML",
                                       ephemeral_message_parameters=EphemeralMessageParameters(receiver_user_id=receiver_id))
            return
        except TelegramAPIError as e:
            log.info("Эфемерная панель в чате %s не отправлена, отвечаем всем: %s", chat_id, e)
    await _send_screen_message(app.bot, chat_id, scr, reply_markup=to_markup(scr.kb))


async def _bot_rights(app: App, chat_id: int) -> dict | None:
    """Что бот может в чате: закреплять и удалять сообщения. None — Telegram не ответил, предупреждать не о чем."""
    try:
        me = await app.bot.get_chat_member(chat_id, app.bot.id)
    except TelegramAPIError:
        return None
    status = getattr(me.status, "value", me.status)
    if status == "creator":
        return {"pin": True, "delete": True}
    if status != "administrator":
        return {"pin": False, "delete": False}
    return {"pin": bool(getattr(me, "can_pin_messages", False)), "delete": bool(getattr(me, "can_delete_messages", False))}


async def _send_only_to(app: App, message: Message, scr: Screen, receiver_id: int) -> bool:
    """Эфемерное сообщение в группе: видно одному человеку. False — отправить не вышло."""
    if not NEW_TG_FEATURES or "ephemeral_message_parameters" not in _SEND_FIELDS:
        return False
    from aiogram.types import EphemeralMessageParameters
    params = EphemeralMessageParameters(receiver_user_id=receiver_id)
    reply = message.as_reply_parameters(allow_sending_without_reply=True) if message.ephemeral_message_id else None
    try:
        await app.bot.send_message(message.chat.id, scr.text[:MAX_TEXT], reply_markup=to_markup(scr.kb),
                                   parse_mode="HTML", reply_parameters=reply, ephemeral_message_parameters=params)
        return True
    except TelegramAPIError as e:
        log.info("Эфемерное сообщение в чате %s не отправлено, отвечаем всем: %s", message.chat.id, e)
        return False


async def _edit_settings_panel(app: App, msg: Message, receiver_id: int, scr: Screen) -> bool:
    """Панель настроек бывает обычной или эфемерной — у второй message_id = 0, правится отдельным методом."""
    if not msg.ephemeral_message_id:
        return await _edit(app, msg.chat.id, msg.message_id, scr)
    try:
        await app.bot.edit_ephemeral_message_text(
            chat_id=msg.chat.id, receiver_user_id=receiver_id, ephemeral_message_id=msg.ephemeral_message_id,
            text=scr.text[:MAX_TEXT], parse_mode="HTML", reply_markup=to_markup(scr.kb))
        return True
    except TelegramBadRequest as e:
        return _is(e, "message is not modified")
    except TelegramAPIError:
        return False


async def _chat_settings_action(app: App, cb: CallbackQuery) -> None:
    msg = cb.message
    if cb.data is None or not isinstance(msg, Message):
        return
    parts = cb.data.split(":")
    if len(parts) != 3:
        return
    try:
        cid = int(parts[1])
    except ValueError:
        return
    if cid != msg.chat.id:
        return
    chat = await app.repo.get_chat(cid)
    if chat is None:
        return
    user = await app.repo.get_user(cb.from_user.id)
    tg_admin = await _is_tg_admin(app, cid, cb.from_user.id)
    if not logic_chat.can_manage(user, chat, app.cfg.superadmin_id, tg_admin):
        await _safe_answer(cb, "Нет прав на настройки этого чата", True)
        return
    rights = await _bot_rights(app, cid) if logic_chat.new_ui(app.repo) else None
    if parts[2] == "new":
        chat = await _bind_adder_group_if_ready(app, chat, cb.from_user.id) or chat
        scr = (await logic_chat.main_screen(app.repo, chat, rights) if logic_chat.new_ui(app.repo)
               else await logic_chat.screen(app.repo, chat))
        await _send_panel(app, cid, scr, cb.from_user.id)
        return
    problem, scr = await logic_chat.handle(app.repo, chat, user, parts[2], rights=rights, bot_username=app.username)
    if problem:
        await _safe_answer(cb, problem, True)
    if scr is None:
        return
    if not await _edit_settings_panel(app, msg, cb.from_user.id, scr):
        log.warning("Не удалось обновить экран настроек чата %s", cid)


async def answer_due_questions(app: App) -> int:
    """Отвечает на вопросы; помечает доставку только после успешного ответа Telegram."""
    if app.questions is None:
        return 0
    sent_count = 0
    for p, scr in await app.questions.due_answers():
        chat = await app.repo.get_chat(p["chat_id"])
        reply = ReplyParameters(message_id=p["message_id"], allow_sending_without_reply=True)
        try:
            try:
                sent = await _send_screen_message(
                    app.bot, p["chat_id"], scr, reply_parameters=reply)
            except TelegramBadRequest as e:
                if not _is(e, "can't parse entities"):
                    raise
                log.exception("Не удалось разобрать HTML отложенного ответа для чата %s", p["chat_id"])
                raise
        except TelegramForbiddenError:
            await app.repo.update_chat(p["chat_id"], active=0)
            await app.repo.finish_pending(p["id"], True)
            continue
        except TelegramRetryAfter as e:
            retry_at = tu.now_ts() + max(60, int(float(e.retry_after)) + 5)
            await app.repo.finish_pending(p["id"], False, retry_at)
            log.warning("Лимит Telegram в чате %s; повтор вопроса отложен", p["chat_id"])
            continue
        except TelegramBadRequest as e:
            if _is(e, "chat not found", "bot was kicked", "bot is not a member", "peer_id_invalid"):
                await app.repo.update_chat(p["chat_id"], active=0)
                await app.repo.finish_pending(p["id"], True)
            else:
                await app.repo.finish_pending(p["id"], False, tu.now_ts() + 60)
                log.warning("Временная ошибка ответа в чате %s; повторим позже: %s", p["chat_id"], e)
            continue
        except TelegramAPIError as e:
            await app.repo.finish_pending(p["id"], False, tu.now_ts() + 60)
            log.warning("Ответ на вопрос в чате %s не отправлен; повторим позже: %s", p["chat_id"], e)
            continue
        await app.repo.finish_pending(p["id"], True)
        sent_count += 1
        minutes = (chat or {}).get("autodelete_min", 0)
        if minutes:
            app.spawn(_delete_later(sent, minutes * 60))
    return sent_count
