"""Своё фото на фоне виджета.

Человек присылает боту любое фото. Перед сохранением оно:
- проверяется: это правда картинка, не огромная по пикселям (защита от «бомб»), не крошечная;
- поворачивается по EXIF, как его видно в галерее;
- уменьшается до MAX_SIDE по длинной стороне и пересохраняется в JPEG без метаданных:
  геометка, модель телефона и время съёмки на сервер не попадают.

Хранится в базе (widget_backgrounds), отдаётся только виджету с личным ключом (/w/bg).
"""
from __future__ import annotations

import io
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_SIDE = 1440            # хватает на большой виджет на любом телефоне
MAX_BYTES = 450 * 1024     # прокси Mini App пропускает ответы виджету до 1 МБ
MIN_SIDE = 200             # меньше — на виджете будет мыло
MAX_PIXELS = 60_000_000    # 60 Мп: больше не бывает даже у камер телефонов
FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "MPO"}


class BadImage(ValueError):
    """Текст исключения — для человека: бот покажет его как есть."""


def prepare(blob: bytes) -> bytes:
    """Готовит присланное фото для виджета. BadImage — если это не подходящая картинка."""
    if not blob:
        raise BadImage("Файл пустой. Пришлите фото ещё раз.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(blob))
            if img.format not in FORMATS:
                raise BadImage("Такой формат не подходит. Пришлите обычное фото — JPEG или PNG.")
            if img.width * img.height > MAX_PIXELS:
                raise BadImage("Фото слишком большое по размеру. Пришлите его как обычное фото, не файлом.")
            img.seek(0)
            img.load()
    except BadImage:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombWarning,
            Image.DecompressionBombError) as e:
        raise BadImage("Не получилось открыть картинку. Отправьте её как фото, а не файлом — "
                       "так Telegram примет любое изображение.") from e
    img = ImageOps.exif_transpose(img)
    if min(img.width, img.height) < MIN_SIDE:
        raise BadImage(f"Фото слишком маленькое: нужно хотя бы {MIN_SIDE}×{MIN_SIDE} точек.")
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        img = Image.new("RGB", rgba.size, (0, 0, 0))
        img.paste(rgba, mask=rgba.getchannel("A"))
    else:
        img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    for quality in (86, 80, 72, 64, 56):
        out = io.BytesIO()
        # Без exif= и icc_profile=: метаданные исходника в новый файл не переходят.
        img.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
        if out.tell() <= MAX_BYTES:
            return out.getvalue()
    img.thumbnail((1080, 1080), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=60, optimize=True, progressive=True)
    return out.getvalue()
