"""Распознавание расписания сессии из таблиц, документов, PDF и сканов.

Импорт намеренно консервативный: строки без группы, даты или дисциплины не публикуются.
Время необязательно и никогда не подставляется автоматически.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date, datetime

from app.providers import importer

ALIASES = {
    "group": ("группа", "группы", "учебная группа", "группа обучающихся", "group", "гр"),
    "day": ("дата", "день", "число", "дата проведения", "date"),
    "subject": ("предмет", "дисциплина", "наименование дисциплины", "экзамен", "subject"),
    "start": ("время", "время проведения", "начало", "время начала", "start"),
    "end": ("конец", "окончание", "время окончания", "end"),
    "teacher": ("преподаватель", "экзаменатор", "фио экзаменатора", "teacher"),
    "room": ("аудитория", "ауд", "кабинет", "место проведения", "room"),
    "kind": ("вид", "тип", "форма контроля", "форма аттестации", "аттестация", "kind"),
    "subgroup": ("подгруппа", "subgroup"),
}
REQUIRED = ("group", "day", "subject")


def _header(row: list[str]) -> dict[str, int] | None:
    result: dict[str, int] = {}
    for i, cell in enumerate(row):
        key = re.sub(r"\s+", " ", str(cell).strip().lower().replace("ё", "е"))
        for field, names in ALIASES.items():
            if key in names and field not in result:
                result[field] = i
    return result if all(k in result for k in REQUIRED) else None


def _rows_from_text(text: str) -> list[list[str]]:
    lines = [x.strip(" |\t\r") for x in text.splitlines()]
    lines = [x for x in lines if x]
    if not lines:
        return []
    # OCR can preserve table separators, tabs, or repeated spaces.
    out = []
    for line in lines:
        if "|" in line:
            cells = [x.strip() for x in line.split("|")]
        elif "\t" in line:
            cells = [x.strip() for x in line.split("\t")]
        else:
            cells = [x.strip() for x in re.split(r"\s{2,}", line)]
        if len(cells) >= 3:
            out.append(cells)
    return out


def _ocr_fallback_rows(text: str) -> list[list[str]]:
    """Распознаёт типичную строку скана: группа + полная дата + название дисциплины."""
    group_re = re.compile(r"(?<![А-ЯЁA-Z0-9])[А-ЯЁA-Z]{1,5}[-–]?[0-9]{1,3}(?:[./][0-9]{1,3})?(?![А-ЯЁA-Z0-9])", re.I)
    date_re = re.compile(r"(?<![0-9])[0-3]?[0-9][./][01]?[0-9][./](?:19|20)[0-9]{2}(?![0-9])")
    rows = [["Группа", "Дата", "Предмет"]]
    for line in text.splitlines():
        gm, dm = group_re.search(line), date_re.search(line)
        if not gm or not dm:
            continue
        subject = line
        for match in sorted((gm, dm), key=lambda x: x.start(), reverse=True):
            subject = subject[:match.start()] + " " + subject[match.end():]
        subject = re.sub(r"\s+", " ", subject).strip(" .,:;|—-")
        if len(subject) >= 3:
            rows.append([gm.group(0).replace("–", "-"), dm.group(0), subject])
    return rows if len(rows) > 1 else []


def _read_xlsx(data: bytes) -> list[list[str]]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    rows: list[list[str]] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            cells = [importer._s(v) for v in row]
            if any(cells):
                rows.append(cells)
    wb.close()
    return rows


def _read_docx(data: bytes) -> list[list[str]]:
    from docx import Document
    doc = Document(io.BytesIO(data))
    rows = [[cell.text.strip() for cell in row.cells] for table in doc.tables for row in table.rows]
    if not rows:
        rows = _rows_from_text("\n".join(p.text for p in doc.paragraphs))
    return rows


# Bothost Basic — 1 ГБ на всё сразу. Скан в 220 dpi на 30 страниц легко съедает память
# и минуты процессора, поэтому распознаём ограниченный объём и честно говорим об этом.
OCR_MAX_PAGES = 10
OCR_PAGE_TIMEOUT_SEC = 40
OCR_MAX_SIDE_PX = 3000


def _ocr(image) -> str:
    from PIL import ImageOps, ImageEnhance
    import pytesseract
    image = ImageOps.grayscale(image)
    if max(image.size) > OCR_MAX_SIDE_PX:
        image.thumbnail((OCR_MAX_SIDE_PX, OCR_MAX_SIDE_PX))
    image = ImageEnhance.Contrast(image).enhance(1.7)
    try:
        return pytesseract.image_to_string(image, lang="rus+eng", config="--psm 6", timeout=OCR_PAGE_TIMEOUT_SEC)
    except RuntimeError as exc:  # pytesseract так сообщает о таймауте
        raise ValueError("Страница распознаётся слишком долго. Попробуйте скан почётче или XLSX/DOCX.") from exc


def _ocr_image(data: bytes) -> str:
    from PIL import Image
    return _ocr(Image.open(io.BytesIO(data)).convert("RGB"))


def _read_pdf(data: bytes) -> list[list[str]]:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    pages = [page.extract_text() or "" for page in reader.pages]
    text = "\n".join(pages).strip()
    if len(re.sub(r"\s", "", text)) < 30:
        try:
            from pdf2image import convert_from_bytes
            import pytesseract  # noqa: F401 — проверяем, что OCR вообще установлен
        except ImportError as exc:
            raise ValueError("PDF похож на скан. Для OCR нужны Tesseract и Poppler; попробуйте XLSX или DOCX.") from exc
        if len(reader.pages) > OCR_MAX_PAGES:
            raise ValueError(f"Скан на {len(reader.pages)} стр. — распознаю не больше {OCR_MAX_PAGES}. "
                             "Разделите файл или пришлите XLSX/DOCX.")
        chunks = [_ocr(image) for image in convert_from_bytes(data, dpi=220, last_page=OCR_MAX_PAGES)]
        text = "\n".join(chunks)
    rows = _rows_from_text(text)
    return rows if any(_header(row) for row in rows[:30]) else _ocr_fallback_rows(text)


def _parse_rows(rows: list[list[str]]) -> tuple[list[dict], list[str]]:
    rows = [[str(c).strip() for c in row] for row in rows if any(str(c).strip() for c in row)]
    if not rows:
        return [], ["В документе не найдено таблиц или распознанного текста."]
    mapping = None
    header_idx = -1
    for i, row in enumerate(rows[:30]):
        mapping = _header(row)
        if mapping:
            header_idx = i
            break
    if mapping is None:
        return [], ["Не удалось уверенно определить колонки. Нужны заголовки «Группа», «Дата», «Предмет/Дисциплина»."]
    result, errors = [], []
    for n, row in enumerate(rows[header_idx + 1:], header_idx + 2):
        if _header(row):
            continue
        def get(field: str) -> str:
            idx = mapping.get(field)
            return row[idx].strip() if idx is not None and idx < len(row) else ""
        group, day_raw, subject = get("group"), get("day"), get("subject")
        day = importer.parse_day(day_raw)
        if not group or day is None or not subject:
            if any((group, day_raw, subject)):
                errors.append(f"Строка {n}: не распознаны группа, дата или предмет.")
            continue
        start = importer.parse_time(get("start")) if get("start") else None
        end = importer.parse_time(get("end")) if get("end") else None
        if start and end and end <= start:
            errors.append(f"Строка {n}: время распознано неоднозначно; проверьте строку.")
            continue
        sub_raw = get("subgroup")
        subgroup = int(sub_raw) if sub_raw in ("1", "2", "3") else None
        if sub_raw and subgroup is None:
            errors.append(f"Строка {n}: неизвестная подгруппа «{sub_raw}».")
            continue
        kind = get("kind") or "Экзамен/зачёт"
        result.append({
            "group": group, "day": day, "subject": subject,
            "start": start, "end": end, "teacher": get("teacher"),
            "room": get("room"), "kind": kind, "subgroup": subgroup,
        })
    if not result and not errors:
        errors.append("Не найдено ни одной строки с группой, датой и дисциплиной.")
    return result, errors[:20]


def parse_file(filename: str, data: bytes) -> tuple[list[dict], list[str], str]:
    name = filename.lower()
    digest = hashlib.sha256(data).hexdigest()
    if name.endswith(".xlsx"):
        rows = _read_xlsx(data)
    elif name.endswith((".csv", ".txt")):
        rows = importer.read_csv(data)
    elif name.endswith(".docx"):
        rows = _read_docx(data)
    elif name.endswith(".pdf"):
        rows = _read_pdf(data)
    elif name.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")):
        text = _ocr_image(data)
        rows = _rows_from_text(text)
        if not any(_header(row) for row in rows[:30]):
            rows = _ocr_fallback_rows(text)
    else:
        raise ValueError("Форматы сессии: XLSX, CSV, DOCX, PDF, PNG, JPG, TIFF.")
    events, errors = _parse_rows(rows)
    return events, errors, digest
