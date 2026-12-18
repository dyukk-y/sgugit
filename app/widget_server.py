"""Внутренний HTTP-сервер виджета iPhone.

Слушает только 127.0.0.1: снаружи его не видно. Публичный адрес — у Mini App
(Node.js, miniapp/server/index.js): запросы /w/… он пересылает сюда.

GET /w/w.js     — сам виджет (app/services/widget.app_script);
GET /w/<ключ>   — расписание человека в JSON (app/services/widget.payload).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable

from aiohttp import web

from app import timeutil as tu
from app.db.repo import Repo
from app.services import widget

log = logging.getLogger("app.widget")

TOUCH_EVERY = 3600       # «последний раз виджет заходил» обновляем не чаще раза в час
RATE_WINDOW = 60
RATE_PER_IP = 60         # запросов в минуту с одного адреса: виджет ходит раз в 15–60 минут


class RateLimit:
    def __init__(self, limit: int = RATE_PER_IP, window: float = RATE_WINDOW):
        self.limit, self.window = limit, window
        self.hits: dict[str, list[float]] = {}

    def allow(self, key: str, now: float) -> bool:
        if len(self.hits) > 10000:  # не копим память на тысячах разовых адресов
            self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < self.window}
        recent = [t for t in self.hits.get(key, []) if now - t < self.window]
        if len(recent) >= self.limit:
            self.hits[key] = recent
            return False
        recent.append(now)
        self.hits[key] = recent
        return True


def _json(data: dict, status: int = 200) -> web.Response:
    return web.Response(status=status, text=json.dumps(data, ensure_ascii=False),
                        content_type="application/json", charset="utf-8",
                        headers={"Cache-Control": "no-store"})


def build_app(repo: Repo, base_url: str, *, ensure_schedule: Callable[[int], Awaitable[None]] | None = None,
              now: Callable[[], object] | None = None) -> web.Application:
    """ensure_schedule(group_id) подтягивает расписание группы, если его ещё не скачивали."""
    limits = RateLimit()
    clock = now or tu.now_local
    loading: set[asyncio.Task] = set()

    def load_in_background(gid: int) -> None:
        # Загрузка с сайта вуза может идти минуту, а виджет ждёт ответа секунды:
        # отвечаем тем, что уже есть, свежее расписание виджет заберёт при следующем обновлении.
        async def run() -> None:
            try:
                await ensure_schedule(gid)
            except Exception as e:  # noqa: BLE001
                log.warning("Виджет: не удалось подтянуть расписание группы: %s", e)
        task = asyncio.create_task(run())
        loading.add(task)
        task.add_done_callback(loading.discard)

    async def script(request: web.Request) -> web.Response:
        # Читаем файл на каждый запрос: он маленький, а правка виджета сразу доходит до всех.
        return web.Response(text=widget.app_script(base_url), content_type="text/javascript", charset="utf-8",
                            headers={"Cache-Control": "no-cache"})

    async def schedule(request: web.Request) -> web.Response:
        ip = request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or (request.remote or "")
        if not limits.allow(ip, time.monotonic()):
            return _json({"error": "rate_limited"}, 429)
        token = request.match_info["token"]
        if not widget.TOKEN_RE.fullmatch(token):
            return _json(widget.REVOKED)
        try:
            owner = await repo.widget_owner(token)
            if owner is None:
                return _json(widget.REVOKED)
            uid = int(owner["user_id"])
            if tu.now_ts() - int(owner.get("last_used_at") or 0) >= TOUCH_EVERY:
                await repo.widget_touch(uid)
            if ensure_schedule is not None:
                user = await repo.get_user(uid)
                if user and user.get("group_id") and not loading:
                    load_in_background(int(user["group_id"]))
            return _json(await widget.payload(repo, uid, clock()))
        except Exception:  # noqa: BLE001 - виджет покажет сохранённое расписание
            log.exception("Виджет: ошибка при сборке расписания")
            return _json({"error": "internal"}, 503)

    app = web.Application()
    app.router.add_get(widget.SCRIPT_URL, script)
    app.router.add_get("/w/{token}", schedule)
    return app


async def start(repo: Repo, base_url: str, port: int, *,
                ensure_schedule: Callable[[int], Awaitable[None]] | None = None) -> web.AppRunner | None:
    runner = web.AppRunner(build_app(repo, base_url, ensure_schedule=ensure_schedule), access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", port).start()
    except OSError as e:
        log.error("Виджет не запущен: порт %s занят (%s)", port, e)
        await runner.cleanup()
        return None
    log.info("Виджет iPhone: внутренний порт %s, адрес %s/w/", port, base_url)
    return runner
