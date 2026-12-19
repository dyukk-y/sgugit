"""Внутренний HTTP-сервер виджетов iPhone и Android.

Слушает только 127.0.0.1: снаружи его не видно. Публичный адрес — у Mini App
(Node.js, miniapp/server/index.js): запросы /w/… он пересылает сюда.

GET /w/w.js     — сам виджет iPhone (app/services/widget.app_script);
GET /w/s        — расписание человека в JSON, ключ в заголовке X-Widget-Key;
GET /w/<ключ>   — то же для виджетов, которые передают ключ в адресе (прежний способ);
GET /w/bg       — своё фото человека на фоне виджета (JPEG), ключ в заголовке X-Widget-Key.
POST /internal/cabinet — отметка для статистики от сервера Mini App: {"uid", "event": "open"|"login"},
                  подпись в X-Internal-Key (из BOT_TOKEN). Снаружи недоступен: Mini App пересылает
                  сюда только GET /w/….

Защита: ключ — 96 случайных бит, подобрать его нельзя, а попытки ещё и ограничены:
с одного адреса не больше MISS_PER_IP неверных ключей за 10 минут. Остальные лимиты
рассчитаны на общежития и Wi-Fi кампуса, где сотни телефонов выходят с одного IP:
по адресу — с большим запасом, по ключу — строго (виджет ходит раз в 15–60 минут).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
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
RATE_PER_IP = 600        # запросов в минуту с одного адреса (общежитие, Wi-Fi кампуса)
RATE_PER_KEY = 20        # запросов в минуту с одним ключом: виджет ходит раз в 15–60 минут
MISS_WINDOW = 600
MISS_PER_IP = 30         # неверных ключей с одного адреса за 10 минут — дальше только 429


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

    def blocked(self, key: str, now: float) -> bool:
        """Лимит уже исчерпан (без новой отметки) — для счёта неудачных попыток."""
        return len([t for t in self.hits.get(key, []) if now - t < self.window]) >= self.limit


def _json(data: dict, status: int = 200) -> web.Response:
    return web.Response(status=status, text=json.dumps(data, ensure_ascii=False),
                        content_type="application/json", charset="utf-8",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


CABINET_EVENTS = ("open", "login")


def internal_key(bot_token: str) -> str:
    """Подпись отметок от сервера Mini App — тот же расчёт, что в miniapp/server/stats.js."""
    return hmac.new(bot_token.encode(), b"sgugit-cabinet-stats", hashlib.sha256).hexdigest() if bot_token else ""


def build_app(repo: Repo, base_url: str, *, ensure_schedule: Callable[[int], Awaitable[None]] | None = None,
              now: Callable[[], object] | None = None, stats_key: str = "") -> web.Application:
    """ensure_schedule(group_id) подтягивает расписание группы, если его ещё не скачивали;
    stats_key — подпись отметок «открыл кабинет» от сервера Mini App (пусто — не принимаем)."""
    by_ip, by_key, misses = RateLimit(), RateLimit(RATE_PER_KEY), RateLimit(MISS_PER_IP, MISS_WINDOW)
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

    async def owner_of(request: web.Request, token: str) -> int | web.Response:
        """Чей ключ: id человека или готовый ответ (лимит, неверный ключ)."""
        ip = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip() or (request.remote or "")
        moment = time.monotonic()
        if misses.blocked(ip, moment) or not by_ip.allow(ip, moment):
            return _json({"error": "rate_limited"}, 429)
        owner = await repo.widget_owner(token) if widget.TOKEN_RE.fullmatch(token) else None
        if owner is None:
            misses.allow(ip, moment)
            return _json(widget.REVOKED)
        uid = int(owner["user_id"])
        if not by_key.allow(str(uid), moment):
            return _json({"error": "rate_limited"}, 429)
        # «Стою на экране» сообщают только сами виджеты: скрипт, запущенный в Scriptable, и
        # приложение Android без виджета на рабочем столе заголовок не шлют.
        placed = request.headers.get(widget.PLACED_HEADER, "") == "1"
        # Приложение Android представляется в X-Widget-Client, скрипт iPhone — нет.
        phone = "and" if request.headers.get(widget.CLIENT_HEADER, "").startswith("android/") else "ios"
        now = tu.now_ts()
        if (now - int(owner.get("last_used_at") or 0) >= TOUCH_EVERY
                or (placed and (now - int(owner.get("placed_at") or 0) >= TOUCH_EVERY
                                or owner.get("placed_on") != phone))):
            await repo.widget_touch(uid, placed, phone)
        return uid

    async def answer(request: web.Request, token: str) -> web.Response:
        try:
            uid = await owner_of(request, token)
            if isinstance(uid, web.Response):
                return uid
            if ensure_schedule is not None:
                user = await repo.get_user(uid)
                if user and user.get("group_id") and not loading:
                    load_in_background(int(user["group_id"]))
            return _json(await widget.payload(repo, uid, clock()))
        except Exception:  # noqa: BLE001 - виджет покажет сохранённое расписание
            log.exception("Виджет: ошибка при сборке расписания")
            return _json({"error": "internal"}, 503)

    async def background(request: web.Request) -> web.Response:
        token = request.headers.get(widget.KEY_HEADER, "").strip()
        if not token:
            return _json({"error": "no_key"}, 400)
        try:
            uid = await owner_of(request, token)
            if isinstance(uid, web.Response):
                # Ответ «код не действует» — JSON для расписания; картинке нужен статус ошибки.
                return uid if uid.status != 200 else _json({"error": "revoked"}, 403)
            image = await repo.widget_bg(uid)
        except Exception:  # noqa: BLE001 - виджет оставит прежний фон
            log.exception("Виджет: ошибка при выдаче фона")
            return _json({"error": "internal"}, 503)
        if image is None:
            return _json({"error": "no_bg"}, 404)
        return web.Response(body=image, content_type="image/jpeg",
                            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    async def cabinet(request: web.Request) -> web.Response:
        sent = request.headers.get("X-Internal-Key", "")
        if not stats_key or not hmac.compare_digest(sent.encode(), stats_key.encode()):
            return _json({"error": "forbidden"}, 403)
        try:
            data = json.loads(await request.content.read(512) or b"{}")
            uid, event = data.get("uid"), data.get("event")
        except (ValueError, AttributeError):
            return _json({"error": "bad_request"}, 400)
        if type(uid) is not int or not 0 < uid < 2 ** 53 or event not in CABINET_EVENTS:
            return _json({"error": "bad_request"}, 400)
        try:
            await repo.cabinet_seen(uid, event)
        except Exception:  # noqa: BLE001 - счёт не важнее работы кабинета
            log.exception("Статистика кабинета: не удалось записать отметку")
            return _json({"error": "internal"}, 503)
        return web.Response(status=204)

    async def by_header(request: web.Request) -> web.Response:
        token = request.headers.get(widget.KEY_HEADER, "").strip()
        if not token:
            # Заголовок срезал какой-то прокси: без поля message виджет не сотрёт расписание
            # и повторит запрос прежним способом — с ключом в адресе.
            return _json({"error": "no_key"}, 400)
        return await answer(request, token)

    async def by_path(request: web.Request) -> web.Response:
        return await answer(request, request.match_info["token"])

    app = web.Application()
    app.router.add_get(widget.SCRIPT_URL, script)
    app.router.add_get("/w/s", by_header)
    app.router.add_get(widget.BG_URL, background)  # раньше /w/{token}: иначе «bg» сочтут ключом
    app.router.add_get("/w/{token}", by_path)
    app.router.add_post("/internal/cabinet", cabinet)
    return app


async def start(repo: Repo, base_url: str, port: int, *,
                ensure_schedule: Callable[[int], Awaitable[None]] | None = None,
                stats_key: str = "") -> web.AppRunner | None:
    runner = web.AppRunner(build_app(repo, base_url, ensure_schedule=ensure_schedule, stats_key=stats_key),
                           access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", port).start()
    except OSError as e:
        log.error("Виджет не запущен: порт %s занят (%s)", port, e)
        await runner.cleanup()
        return None
    log.info("Виджеты: внутренний порт %s, адрес %s/w/", port, base_url)
    return runner
