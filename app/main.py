"""Точка входа: python -m app.main"""
from __future__ import annotations

import asyncio
import logging
import shutil
import signal
import time
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot, Dispatcher
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats, ChatAdministratorRights, ErrorEvent

from app import timeutil as tu, widget_server
from app.bot import background, logic_schedule, tg, ui_flags
from app.bot.core import Ctx
from app.config import load_settings
from app.db.core import Database
from app.db.repo import Repo
from app.db.schema import migrate
from app.providers.directory import crawl_official_staff
from app.providers.site import fetch_all_groups
from app.services.directory import DirectorySync
from app.services.notifier import Notifier
from app.services.questions import QuestionService
from app.services.sync import SyncService

log = logging.getLogger("app")

# Все типы апдейтов, которые ловит build_router, — и для polling, и для webhook.
ALLOWED_UPDATES = ["message", "callback_query", "my_chat_member", "inline_query"]
MINIAPP_ENTRY = Path(__file__).resolve().parent.parent / "miniapp" / "app.js"


class CrashWatch:
    """Считает падения Mini App: одно-два можно пережить молча, частые — повод написать админу."""

    def __init__(self, limit: int = 3, window_sec: float = 600, quiet_sec: float = 3600):
        self.limit, self.window, self.quiet = limit, window_sec, quiet_sec
        self.crashes: list[float] = []
        self.last_alert = float("-inf")

    def record(self, now: float) -> bool:
        self.crashes = [t for t in self.crashes if now - t < self.window] + [now]
        if len(self.crashes) >= self.limit and now - self.last_alert >= self.quiet:
            self.last_alert = now
            return True
        return False


async def run_miniapp(alert=None) -> None:
    """Запускает Mini App рядом с ботом и перезапускает Node.js при падении."""
    node = shutil.which("node")
    if not node:
        log.error("Mini App не запущен: в контейнере нет node")
        return
    if not MINIAPP_ENTRY.exists():
        log.error("Mini App не запущен: нет файла %s", MINIAPP_ENTRY)
        return

    watch = CrashWatch()
    while True:
        proc = await asyncio.create_subprocess_exec(node, str(MINIAPP_ENTRY))
        log.info("Mini App запущен, pid %s", proc.pid)
        try:
            code = await proc.wait()
        except asyncio.CancelledError:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 10)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
            raise
        log.error("Mini App завершился с кодом %s, перезапуск через 5 с", code)
        if alert is not None and watch.record(time.monotonic()):
            await alert(f"⚠️ Mini App (личный кабинет) падает: {len(watch.crashes)} раза за 10 минут, "
                        f"последний код {code}. Бот работает, кабинет — с перебоями. Загляните в логи сервера.")
        await asyncio.sleep(5)


def _stop_on_signals(stop: asyncio.Event) -> None:
    """Docker останавливает контейнер сигналом SIGTERM — завершаемся штатно, а не обрывом."""
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows
            pass


async def set_commands(bot: Bot) -> None:
    private = [BotCommand(command="menu", description="Главное меню"), BotCommand(command="today", description="Расписание на сегодня"),
               BotCommand(command="tomorrow", description="Расписание на завтра"), BotCommand(command="week", description="Расписание на неделю"),
               BotCommand(command="next", description="Следующая пара"), BotCommand(command="hw", description="Задания группы"),
               BotCommand(command="help", description="Помощь")]
    # Команды расписания и настройки приватны для вызвавшего участника группы.
    groups = [BotCommand(command="today", description="Расписание на сегодня", is_ephemeral=True),
              BotCommand(command="tomorrow", description="Расписание на завтра", is_ephemeral=True),
              BotCommand(command="week", description="Расписание на неделю", is_ephemeral=True),
              BotCommand(command="next", description="Следующая пара", is_ephemeral=True),
              BotCommand(command="hw", description="Задания группы", is_ephemeral=True),
              BotCommand(command="settings", description="Настройки чата", is_ephemeral=True)]
    try:
        await bot.set_my_commands(private, scope=BotCommandScopeAllPrivateChats())
        await bot.set_my_commands(groups, scope=BotCommandScopeAllGroupChats())
    except TelegramAPIError as e:
        log.warning("Не удалось установить команды бота: %s", e)


async def set_inline_placeholder(bot: Bot, enabled: bool) -> None:
    """Подсказка в строке ввода после @бот: сразу видно, что писать. Только этот параметр —
    остальные настройки бота (как в BotFather) не трогаем."""
    if not enabled or not hasattr(bot, "set_my_settings"):
        return
    try:
        await bot.set_my_settings(inline_query_placeholder="группа и день, например ИС-11 завтра")
    except TelegramAPIError as e:
        log.info("Подсказку инлайн-режима не установили: %s", e)


STARTUP_RETRY_DELAYS = (2, 4, 8, 15, 30)


async def get_me_with_retry(bot: Bot, delays=STARTUP_RETRY_DELAYS):
    """get_me с повторами: при старте api.telegram.org иногда рвёт соединение
    («Connection reset by peer»). Раньше бот падал, оставляя незакрытую сессию,
    и поднимался только после перезапуска контейнера."""
    for attempt, delay in enumerate((*delays, None), start=1):
        try:
            return await bot.get_me()
        except (TelegramNetworkError, asyncio.TimeoutError) as e:
            if delay is None:
                await bot.session.close()
                raise
            log.warning("Telegram недоступен при старте (попытка %s): %s — повтор через %s с", attempt, e, delay)
            await asyncio.sleep(delay)


async def main() -> None:
    cfg = load_settings()
    logging.basicConfig(level=getattr(logging, cfg.log_level, logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    tu.set_timezone(cfg.timezone)
    db = Database(cfg.database_url)
    await db.connect()
    await migrate(db)
    repo = Repo(db)
    await repo.load_settings()
    ui_flags.apply(repo)
    bot = Bot(token=cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        me = await get_me_with_retry(bot)
    except Exception:
        await db.close()
        raise
    try:
        # Права, которые Telegram предложит при добавлении бота админом.
        # Владелец группы всё равно может их поменять.
        await bot.set_my_default_administrator_rights(
            rights=ChatAdministratorRights(
                is_anonymous=False,
                can_manage_chat=True,
                can_delete_messages=True,
                can_pin_messages=True,
                can_manage_video_chats=False,
                can_restrict_members=False,
                can_promote_members=False,
                can_change_info=False,
                can_invite_users=False,
                can_post_stories=False,
                can_edit_stories=False,
                can_delete_stories=False,
                can_send_welcome_messages=False,
            ),
            for_channels=False,
        )
    except TelegramAPIError as e:
        log.warning("Не удалось установить рекомендуемые права бота для групп: %s", e)
    log.info("Бот @%s запущен, БД: %s, главный админ: %s", me.username, db.kind, cfg.superadmin_id)

    sender = tg.Sender(bot, repo)
    notifier = Notifier(repo, sender.send_confirmed, pin=sender.send_pinned)
    app = tg.App(bot=bot, repo=repo, cfg=cfg, sender=sender, services={}, username=me.username or "bot",
                 questions=QuestionService(repo, cfg))

    async def alert(text: str) -> None:
        await background.notify_super(app, text)

    async def fetch_schedule():
        return await fetch_all_groups(cfg.schedule_source_url, tu.today())

    sync = SyncService(repo, fetch_schedule, on_changes=notifier.notify_changes, on_alert=alert)
    directory = DirectorySync(repo, lambda: crawl_official_staff(), on_alert=alert, positions_only=True)
    app.services.update({"sync": sync, "directory": directory, "spawn": app.spawn, "alert": alert, "bot": bot})

    dp = Dispatcher()
    dp.include_router(tg.build_router(app))
    last_error = {"t": 0.0}

    async def on_error(event: ErrorEvent) -> bool:
        log.error("Необработанная ошибка: %r", event.exception, exc_info=event.exception)
        if time.monotonic() - last_error["t"] > 600:  # не чаще раза в 10 минут
            last_error["t"] = time.monotonic()
            await alert(f"⚠️ Ошибка в боте: {type(event.exception).__name__}: {str(event.exception)[:200]}")
        return True

    dp.errors.register(on_error)
    await set_commands(bot)
    await set_inline_placeholder(bot, repo.flag("ui_tg_features"))
    if await repo.is_empty():
        await alert("ℹ️ База данных пуста. Если это не первый запуск, данные могли пропасть при перезапуске: откройте "
                    "/admin → Бэкап → «Восстановить из файла» и пришлите последний бэкап.")
    sender.start()
    tasks = background.start_all(app, sync, directory, notifier)
    miniapp_task = asyncio.create_task(run_miniapp(alert))
    widget_runner = None
    if cfg.widget_url:
        async def ensure_schedule(gid: int) -> None:
            # Тот же щадящий догруз, что при открытии расписания в боте.
            ctx = Ctx(repo, cfg, {"id": 0})
            ctx.services = app.services
            await logic_schedule._ensure_group_schedule(ctx, gid)

        widget_runner = await widget_server.start(repo, cfg.widget_url, cfg.widget_port,
                                                  ensure_schedule=ensure_schedule,
                                                  stats_key=widget_server.internal_key(cfg.bot_token))
    try:
        if cfg.webhook_url:
            await bot.set_webhook(cfg.webhook_url + cfg.webhook_path,
                                  secret_token=cfg.webhook_secret or None,
                                  allowed_updates=ALLOWED_UPDATES)
            web_app = web.Application()
            SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=cfg.webhook_secret or None).register(web_app, path=cfg.webhook_path)
            setup_application(web_app, dp, bot=bot)
            runner = web.AppRunner(web_app)
            await runner.setup()
            site = web.TCPSite(runner, "0.0.0.0", cfg.webhook_port)
            await site.start()
            log.info("Webhook слушает порт %s, путь %s", cfg.webhook_port, cfg.webhook_path)
            stop = asyncio.Event()
            _stop_on_signals(stop)  # в polling это делает aiogram, здесь — сами
            try:
                await stop.wait()
            finally:
                await runner.cleanup()
        else:
            await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES)
    finally:
        if widget_runner is not None:
            await widget_runner.cleanup()
        miniapp_task.cancel()
        await asyncio.gather(miniapp_task, return_exceptions=True)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await sender.stop(drain_sec=5)
        await bot.session.close()
        await db.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
