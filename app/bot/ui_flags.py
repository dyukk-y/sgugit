"""Выключатели обновления интерфейса.

Значения лежат в settings и меняются кнопками в админке. Здесь они раскладываются
по модулям, которые смотрят на простые флаги (так быстрее, чем читать настройку
на каждую кнопку). Вызывается при старте и после каждого переключения.
"""
from __future__ import annotations


def apply(repo) -> None:
    from app.bot import tg
    from app.services import format as fm

    tg.NEW_TG_FEATURES = repo.flag("ui_tg_features")
    fm.NEW_LOOK = repo.flag("ui_new_schedule")
