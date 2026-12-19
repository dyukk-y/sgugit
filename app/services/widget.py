"""Виджет расписания на телефон: iPhone (приложение Scriptable) и Android (своё приложение).

Как это устроено:
- человек в боте нажимает «⚙️ Настройки → 📱 Виджет на телефон → iPhone» и копирует
  короткий код (loader_code): в нём личный ключ и адрес, откуда скачать сам виджет;
- код скачивает widgets/iphone/sgugit-widget.js (app_script) и запускает его, поэтому
  виджет обновляется у всех сразу, переустанавливать ничего не нужно;
- виджет раз в 15–60 минут спрашивает /w/<ключ> и получает расписание (payload).

На Android — приложение widgets/android (sgugit-widget.apk): бот присылает файл и код
подключения sgugitbot://link?u=<адрес сервера>&k=<ключ> (android_code); приложение берёт
его из буфера обмена и ходит за расписанием на тот же /w/<ключ>.

После подключения фон виджета можно заменить своим фото (app/services/widget_bg.py):
в ответе приходит его версия "bg", само фото — GET /w/bg с тем же ключом.

Ключ — единственный способ получить данные: без бота виджет показывает только пример.
Человек остановил бота, удалил данные или сбросил ключ — виджет показывает сообщение
вместо расписания.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from app import timeutil as tu
from app.db.repo import Repo

WIDGET_DIR = Path(__file__).resolve().parent.parent.parent / "widgets" / "iphone"
SCRIPT_PATH = WIDGET_DIR / "sgugit-widget.js"
PREVIEW_PATH = WIDGET_DIR / "preview.jpg"   # картинка для кнопки «👀 Как это выглядит»
ANDROID_DIR = WIDGET_DIR.parent / "android"
APK_PATH = ANDROID_DIR / "sgugit-widget.apk"
APK_NAME = "SgugitScheduleBot-widget.apk"
ANDROID_PREVIEW_PATH = ANDROID_DIR / "preview.jpg"
# Версия APK (как в widgets/android/.../BuildInfo.java — тест следит, чтобы совпадали).
# Уходит в ответ виджету: приложение само предложит обновиться, если его версия старше.
ANDROID_VERSION = 5
ANDROID_VERSION_NAME = "1.4"
PLACED_HEADER = "X-Widget-Placed"  # «1» — запрос от виджета, который стоит на экране телефона
CLIENT_HEADER = "X-Widget-Client"  # «android/4» — приложение Android; скрипт iPhone его не шлёт
KEY_HEADER = "X-Widget-Key"   # ключ в заголовке, а не в адресе: адреса оседают в журналах прокси
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")
DAYS_AHEAD = 14          # две недели: хватает, чтобы после выходных и праздников показать следующий учебный день
SCRIPT_URL = "/w/w.js"   # сам виджет; /w/<ключ> — расписание
BG_URL = "/w/bg"         # своё фото на фоне виджета, ключ — в заголовке
COPY_LIMIT = 256         # Telegram: текст кнопки «Скопировать» не длиннее 256 символов
SCRIPT_MARK = "SgugitScheduleBot"  # по этой строке код проверяет, что скачал виджет, а не страницу ошибки Wi-Fi
APP_STORE_URL = "https://apps.apple.com/app/scriptable/id1405459188"


def message(title: str, text: str) -> dict:
    """Ответ вместо расписания: виджет покажет текст и сотрёт сохранённое расписание."""
    return {"v": 1, "message": {"title": title, "text": text}}


REVOKED = message("Код виджета больше не действует",
                  "Откройте бота: ⚙️ Настройки → 📱 Виджет на телефон — там новый код и инструкция.")
NO_GROUP = message("Выберите группу в боте",
                   "Откройте @SgugitScheduleBot и укажите группу — виджет сразу покажет расписание.")
BOT_STOPPED = message("Бот остановлен",
                      "Вы остановили @SgugitScheduleBot. Запустите его снова — и виджет снова покажет расписание.")


def loader_code(token: str, base_url: str) -> str:
    """Код, который человек вставляет в Scriptable: скачивает свежий виджет и запускает его,
    без сети — сохранённую копию. Должен влезать в 256 символов — лимит кнопки «Скопировать»."""
    return (f'const K="{token}";let f=FileManager.local(),p=f.documentsDirectory()+"/sgugit.js",c;'
            f'try{{c=await new Request("{base_url}{SCRIPT_URL}").loadString();'
            f'c.includes("{SCRIPT_MARK}")&&f.writeString(p,c)}}catch{{}}await eval(f.readString(p))')


def android_code(token: str, base_url: str) -> str:
    """Код подключения для приложения на Android (тот же формат разбирает Pairing.java)."""
    return f"sgugitbot://link?u={quote(base_url, safe='')}&k={token}"


def apk_size() -> str:
    """Размер файла приложения для кнопки: «212 КБ»; пусто, если файла нет."""
    try:
        size = APK_PATH.stat().st_size
    except OSError:
        return ""
    return f"{size / 1048576:.1f} МБ".replace(".", ",") if size >= 1048576 else f"{max(1, round(size / 1024))} КБ"


def apk() -> tuple[bytes, str] | None:
    """Файл приложения и его SHA-256 — чтобы при желании сверить, что файл не подменили."""
    try:
        blob = APK_PATH.read_bytes()
    except OSError:
        return None
    return blob, hashlib.sha256(blob).hexdigest()


def app_script(base_url: str) -> str:
    """Виджет для загрузчика: тот же файл, но с адресом сервера и внутри async-функции —
    загрузчик запускает его через eval и ждёт окончания."""
    src = SCRIPT_PATH.read_text(encoding="utf-8")
    src = src.replace('const API = "https://example.com/w/";', f'const API = "{base_url}/w/";', 1)
    return "(async () => {\n" + src + "\n})();\n"


def _status(lesson: dict) -> tuple[str, str]:
    if lesson.get("cancelled"):
        return "cancelled", "пару отменили"
    if lesson.get("student_added") or lesson.get("persistent_transfer"):
        return "added", "пару добавили в расписание"
    if lesson.get("change_author"):
        return "changed", f"аудитория {lesson['room']}" if lesson.get("room") else "изменилась аудитория"
    return "ok", ""


def _lesson(lesson: dict, day: date) -> dict:
    status, note = _status(lesson)
    start, end = lesson.get("start_t") or "", lesson.get("end_t") or ""
    return {
        "num": int(lesson.get("num") or 0),
        "start": start,
        "end": end,
        "starts_at": tu.local_to_utc(day, start).isoformat(),
        "ends_at": tu.local_to_utc(day, end).isoformat(),
        "subject": lesson.get("subject") or "",
        "teacher": lesson.get("teacher") or "",
        "room": lesson.get("room") or "",
        "kind": lesson.get("kind") or "",
        "status": status,
        "note": note,
    }


async def payload(repo: Repo, uid: int, now: datetime) -> dict:
    """Расписание человека для виджета: сегодня и две недели вперёд."""
    user = await repo.get_user(uid)
    if not user:
        return REVOKED
    if user.get("bot_blocked"):
        return BOT_STOPPED
    gid = user.get("group_id")
    group = await repo.get_group(gid) if gid else None
    if group is None:
        return NO_GROUP
    today = now.astimezone(tu.tz()).date()
    sub = user.get("subgroup")
    rows = await repo.lessons_range(int(gid), tu.iso(today), tu.iso(today + timedelta(days=DAYS_AHEAD)), sub)
    days: dict[str, list[dict]] = {}
    for row in rows:
        if not row.get("start_t") or not row.get("end_t"):
            continue
        days.setdefault(row["day"], []).append(_lesson(row, tu.parse_iso(row["day"])))
    anchor_raw = repo.setting("parity_anchor")
    try:
        anchor = date.fromisoformat(anchor_raw) if anchor_raw else None
    except ValueError:
        anchor = None
    hw = await repo.hw_list_counts(int(gid), uid, tu.iso(today))
    return {
        "v": 1,
        "group": group["name"],
        "subgroup": sub,
        "parity": tu.week_parity(today, anchor),
        "updated_at": now.astimezone(tu.tz()).isoformat(),
        # До какого дня включительно здесь расписание: без сети виджет живёт на нём сам.
        "horizon": tu.iso(today + timedelta(days=DAYS_AHEAD)),
        "hw_pending": hw["active"],
        "apps": {"android": ANDROID_VERSION},
        # Своё фото на фоне: версия меняется при замене, 0 — рельеф. Само фото — GET /w/bg.
        "bg": await repo.widget_bg_version(uid),
        "days": [{"date": day, "lessons": lessons} for day, lessons in sorted(days.items())],
    }
