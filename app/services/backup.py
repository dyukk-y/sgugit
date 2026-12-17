"""Резервные копии: JSON-дамп всех таблиц, сжатый gzip. Работает для SQLite и PostgreSQL."""
from __future__ import annotations

import glob
import gzip
import json
import os
from datetime import datetime

from app.db.repo import Repo
from app.timeutil import tz

# Таблицы, по которым видно, что бэкап «тот самый»: если их стало заметно меньше,
# при восстановлении стоит остановиться и перепроверить файл.
KEY_TABLES = ("users", "groups", "lessons", "homework", "chats")
TABLE_LABELS = {
    "users": "пользователи",
    "groups": "группы",
    "lessons": "пары",
    "homework": "задания",
    "chats": "чаты",
    "teachers": "преподаватели",
    "support_messages": "обращения",
    "teacher_reviews": "отзывы",
}


async def make_backup(repo: Repo) -> tuple[str, bytes]:
    data = await repo.dump()
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    name = f"backup-{datetime.now(tz()).strftime('%Y%m%d-%H%M')}.json.gz"
    return name, gzip.compress(raw, 6)


def parse_backup(blob: bytes) -> dict:
    try:
        raw = gzip.decompress(blob) if blob[:2] == b"\x1f\x8b" else blob
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as e:
        raise ValueError("Файл не похож на бэкап бота.") from e
    if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("tables"), dict):
        raise ValueError("Неизвестный формат бэкапа.")
    return data


def file_counts(data: dict) -> dict[str, int]:
    return {name: len(rows) for name, rows in data["tables"].items() if isinstance(rows, list)}


async def verify_backup(blob: bytes) -> dict[str, int]:
    """Разворачивает бэкап во временную базу в памяти и сверяет число строк.

    Так мы узнаём о битом файле сразу, а не в тот день, когда он понадобится.
    Рабочую базу не трогает. Ошибку отдаёт как ValueError с понятным текстом.
    """
    from app.db.core import Database
    from app.db.schema import migrate

    data = parse_backup(blob)
    scratch = Database("sqlite:///:memory:")
    await scratch.connect()
    try:
        await migrate(scratch)
        try:
            restored = await Repo(scratch).restore(data)
        except Exception as e:  # noqa: BLE001 — любая ошибка вставки значит, что файл не восстановится
            raise ValueError(f"файл не разворачивается: {type(e).__name__}: {e}") from e
        expected = file_counts(data)
        for name, n in restored.items():
            if expected.get(name) != n:
                raise ValueError(f"в таблице {name} ожидалось {expected.get(name)}, развернулось {n}")
        return restored
    finally:
        await scratch.close()


def diff_lines(current: dict[str, int], incoming: dict[str, int]) -> tuple[list[str], bool]:
    """Строки «сейчас → в файле» для экрана подтверждения и флаг «данных станет заметно меньше»."""
    lines: list[str] = []
    shrinks = False
    names = [n for n in TABLE_LABELS if n in current or n in incoming]
    for name in names:
        now, new = current.get(name, 0), incoming.get(name, 0)
        mark = ""
        if name in KEY_TABLES and now >= 10 and new < now * 0.7:
            mark, shrinks = " 🔻", True
        lines.append(f"{TABLE_LABELS[name]}: {now} → {new}{mark}")
    return lines, shrinks


def save_local(directory: str, name: str, blob: bytes, keep: int = 7) -> str:
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, name)
    with open(path, "wb") as f:
        f.write(blob)
    files = sorted(glob.glob(os.path.join(directory, "backup-*.json.gz")), key=os.path.getmtime)
    for old in files[:-keep]:
        try:
            os.remove(old)
        except OSError:
            pass
    return path
