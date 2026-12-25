"""Админ-панель: управление всей экосистемой бота через кнопки."""
from __future__ import annotations

import asyncio
from datetime import datetime
import logging

from app import timeutil as tu
from app.bot.core import ALL_PERMS, PERM_LABELS, Btn, Ctx, Kb, Out, Screen, home_btn, nav, pager
from app.bot import logic_persistent_schedule as persistent_schedule, ui_flags
from app.providers import importer
from app.services import backup as bk
from app.services import export as ex
from app.services import format as fm
from app.services.fio import describe_reasons, validate_fio

log = logging.getLogger(__name__)

PAGE = 6
SESSION_FILE_MAX_BYTES = 15 * 1024 * 1024
SESSION_PARSE_TIMEOUT_SEC = 180
DEFAULT_ADMIN_PERMS = ("users", "homework", "teachers", "stats")
BOOL_SETTINGS = {
    "hw_show_author": "Показывать автора задания",
    "maintenance": "Режим техработ",
    "fio_need_known_surname": "Автоподтверждение ФИО только для известных фамилий",
    "sync_enabled": "Автосинхронизация расписания",
    "notify_changes": "Рассылать «изменения в расписании»",
    "group_require_start": "В группе требовать запуск бота в личке",
}
INT_SETTINGS = {
    "hw_daily_limit": "Заданий в сутки от одного студента",
    "fio_auto_delay_min": "Автопроверка ФИО через (мин)",
}
# Выключатели обновления: каждый пункт можно вернуть к прежнему виду без деплоя.
UI_SWITCHES = {
    "ui_new_schedule": ("Новый вид расписания", "«3 пара · 14:00», «идёт сейчас», свёрнутые прошедшие дни"),
    "ui_new_menu": ("Справка и уведомления", "приветствие один раз, короткая справка, компактные уведомления"),
    "ui_new_teacher": ("Новый кабинет преподавателя", "мои группы, изменения, аудитории по парам, вопросы словами"),
    "ui_tg_features": ("Новые кнопки Telegram", "цвет, неактивные подписи, «Скопировать»"),
    "consent_required": ("Согласие при первом входе", "экран 152-ФЗ в личке"),
    "teacher_week_digest": ("Сводка преподавателю на неделю", "по понедельникам в 7:30: пары по дням, окна, аудитории"),
    "ui_share": ("Поделиться расписанием", "кнопка на экране недели, ссылка сразу открывает группу"),
    "group_strict_nlu": ("Строгое распознавание в чатах", "задания и переносы только из утверждений, вопросы и слухи не трогаем"),
    "ui_chat_panel": ("Новая панель настроек чата", "/settings в группе: разделы, выбор кнопками, проверка прав бота"),
    "ui_widget": ("Виджет на телефон", "кнопка в настройках: виджет расписания для iPhone"),
    "rating_public": ("Оценки преподавателей для всех", "пока выключено, раздел видите только вы"),
}
AUDIT_FILTERS = {
    "all": ("Все", ()),
    "set": ("Настройки", ("setting", "rating_toggle", "ui_text", "interface_text", "parity_anchor")),
    "bk": ("Бэкапы", ("backup", "restore", "export", "import", "snapshot", "session_import")),
    "fio": ("ФИО", ("fio", "register")),
    "hw": ("Задания", ("hw_",)),
    "me": ("Личные данные", ("consent", "forget_me", "self_delete")),
}
_RESTORE: dict[int, dict] = {}


async def _keep_safety_copy(ctx: Ctx, name: str, blob: bytes) -> bool:
    """Кладёт копию на диск и отправляет админу. Достаточно, чтобы сработал хотя бы один способ."""
    ok = False
    try:
        bk.save_local(ctx.cfg.backup_dir, name, blob, keep=72)
        ok = True
    except OSError:
        log.warning("Страховочная копия перед восстановлением не записана на диск")
    bot = ctx.services.get("bot")
    if bot is not None:
        from aiogram.types import BufferedInputFile
        try:
            await bot.send_document(ctx.uid, BufferedInputFile(blob, filename=name),
                                    caption="💾 Копия базы перед восстановлением")
            ok = True
        except Exception:  # noqa: BLE001 — сеть/Telegram; копия на диске всё равно может быть
            log.warning("Страховочная копия не отправлена админу", exc_info=True)
    return ok


def _deny() -> Out:
    return Out(toast="Недоступно", alert=True)


def _need(ctx: Ctx, perm: str | None = None, sup: bool = False) -> bool:
    if not ctx.is_admin:
        return False
    if sup:
        return ctx.is_super
    return perm is None or ctx.can(perm)


def _user_label(u: dict) -> str:
    name = u.get("fio") or u.get("tg_name") or "без имени"
    return f"{name[:22]} · {u['id']}"


def _rating_author(row: dict) -> str:
    return str(("@" + row["username"]) if row.get("username") else
               row.get("tg_name") or row.get("user_id") or row.get("uid") or "неизвестен")


async def _admin_rating_list_screen(ctx: Ctx, page: int = 0, sort: str = "rating") -> Screen:
    sort = sort if sort in ("name", "rating") else "rating"
    rows, total = await ctx.repo.admin_teacher_list(page * PAGE, PAGE, sort=sort)
    enabled = ctx.repo.flag("rating_enabled")
    own_only = ctx.repo.flag("rate_only_own")
    min_votes = ctx.repo.int_setting("min_votes") or 5
    lines = ["<b>⭐ Рейтинг преподавателей</b>",
             f"Раздел для студентов: {'включён' if enabled else 'скрыт'}",
             f"Оценивать можно: {'только своих преподавателей' if own_only else 'всех преподавателей'}",
             f"Порог показа средней оценки: <b>{min_votes}</b> голосов",
             f"Преподавателей: <b>{total}</b>",
             "Список включает и скрытых преподавателей."]
    kb: Kb = [[Btn("🙈 Скрыть раздел у всех" if enabled else "👁 Показать раздел", f"ad:rte:{sort}:{page}")],
              [Btn("🔎 Найти преподавателя", f"ad:rts:{sort}:{page}"),
               Btn("↕️ Сортировка: " + ("по имени" if sort == "name" else "по рейтингу"),
                   f"ad:rt:{'rating' if sort == 'name' else 'name'}:0")]]
    if ctx.is_super:
        kb.extend([
            [Btn("🔒 Оценивать только своих: " + ("вкл" if own_only else "выкл"), f"ad:rto:{sort}:{page}")],
            [Btn(f"⚙️ Порог средней: {min_votes} голосов", f"ad:rtv:{sort}:{page}")],
        ])
    for row in rows:
        avg = f"{row['avg']:.2f}/5" if row["avg"] is not None else "нет оценок"
        status = "🙈 " if row["hidden"] else ""
        label = f"{status}{row['name'][:22]} · {avg} ({row['cnt']})"
        kb.append([Btn(label[:60], f"ad:rtc:{row['id']}:{sort}:{page}")])
    if not rows:
        lines.append("\nПока нет преподавателей.")
    page_buttons = pager(f"ad:rt:{sort}", page, total, PAGE)
    if page_buttons:
        kb.append(page_buttons)
    kb.append(nav("ad:menu"))
    return Screen("\n".join(lines), kb)


async def _admin_teacher_card(ctx: Ctx, tid: int, sort: str = "rating", page: int = 0) -> Out:
    t = await ctx.repo.get_teacher(tid)
    if not t:
        return Out(toast="Преподаватель не найден", alert=True)
    _, rating_count = await ctx.repo.admin_teacher_rating_entries(tid, 0, 1)
    _, review_count = await ctx.repo.admin_teacher_reviews(tid, 0, 1)
    summaries = await ctx.repo.teacher_rating_score_summary(tid)
    criteria = {item["key"]: item["label"] for item in await ctx.repo.teacher_rating_criteria(t["norm"])}
    avg = f"{t['avg']:.2f}/5" if t["avg"] is not None else "—"
    lines = [f"<b>{fm.esc(t['name'])}</b>",
             f"Общая оценка: <b>{avg}</b> · голосов: <b>{t['cnt']}</b>",
             f"Записей оценивания: {rating_count} · отзывов: {review_count}",
             f"Статус: {'скрыт 🙈' if t['hidden'] else 'виден 👁'}",
             "", "<b>Оценки по видам занятий</b>"]
    if summaries:
        for item in summaries:
            label = criteria.get(item["criterion"], item["criterion"])
            lines.append(f"• {fm.esc(label)}: <b>{float(item['avg']):.2f}/5</b> · {item['cnt']}")
    else:
        lines.append("Пока нет оценок по критериям.")
    kb: Kb = [[Btn("👁 Показать" if t["hidden"] else "🙈 Скрыть", f"ad:rth:{tid}:{sort}:{page}")],
              [Btn(f"📊 Оценки студентов · {rating_count}", f"ad:rae:{tid}:0")],
              [Btn(f"💬 Отзывы и комментарии · {review_count}", f"ad:rrv:{tid}:0")],
              nav(f"ad:rt:{sort}:{page}")]
    return Out(screen=Screen("\n".join(lines), kb))


async def _admin_rating_entries_screen(ctx: Ctx, tid: int, page: int = 0) -> Out:
    t = await ctx.repo.get_teacher(tid)
    if not t:
        return Out(toast="Преподаватель не найден", alert=True)
    rows, total = await ctx.repo.admin_teacher_rating_entries(tid, page * PAGE, PAGE)
    lines = [f"<b>Оценки студентов · {fm.esc(t['name'])}</b>", f"Записей: <b>{total}</b>",
             "Удаление одной записи убирает общий балл этого студента и все его критерии."]
    kb: Kb = []
    for row in rows:
        who = _rating_author(row)
        overall = f"{row['stars']}/5" if row["stars"] is not None else "не завершена"
        score_avg = f"{row['score_avg']:.2f}/5" if row["score_avg"] is not None else "—"
        stamp = datetime.fromtimestamp(int(row["updated_at"]), tu.tz()).strftime("%d.%m.%Y")
        lines.append(f"\n<b>{fm.esc(who)}</b> · ID <code>{row['user_id']}</code>"
                     f"\nОбщая: {overall} · по критериям: {score_avg} ({row['score_count']}) · {stamp}")
        kb.append([Btn(f"🗑 Удалить оценку · {str(who)[:22]}",
                       f"ad:radc:{tid}:{row['user_id']}:{page}")])
    if not rows:
        lines.append("\nОценок пока нет.")
    page_buttons = pager(f"ad:rae:{tid}", page, total, PAGE)
    if page_buttons:
        kb.append(page_buttons)
    kb.append(nav(f"ad:rtc:{tid}:rating:0"))
    return Out(screen=Screen("\n".join(lines)[:3800], kb))


async def _admin_reviews_screen(ctx: Ctx, tid: int, page: int = 0) -> Out:
    t = await ctx.repo.get_teacher(tid)
    if not t:
        return Out(toast="Преподаватель не найден", alert=True)
    rows, total = await ctx.repo.admin_teacher_reviews(tid, page * 4, 4)
    lines = [f"<b>Отзывы и комментарии · {fm.esc(t['name'])}</b>", f"Всего: <b>{total}</b>"]
    kb: Kb = []
    for row in rows:
        who = _rating_author(row)
        stamp = datetime.fromtimestamp(int(row["created_at"]), tu.tz()).strftime("%d.%m.%Y %H:%M")
        lines.append(f"\n<b>{fm.esc(who)}</b> · ID <code>{row['user_id']}</code> · {stamp}"
                     f"\n{fm.esc(row['comment'])}")
        kb.append([Btn("🗑 Удалить отзыв", f"ad:rrdc:{tid}:{row['id']}:{page}")])
        if row["reply_count"]:
            kb.append([Btn(f"↳ Ответы · {row['reply_count']}",
                           f"ad:rrp:{tid}:{row['id']}:{page}")])
    if not rows:
        lines.append("\nОтзывов и комментариев пока нет.")
    page_buttons = pager(f"ad:rrv:{tid}", page, total, 4)
    if page_buttons:
        kb.append(page_buttons)
    kb.append(nav(f"ad:rtc:{tid}:rating:0"))
    return Out(screen=Screen("\n".join(lines)[:3800], kb))


async def _admin_review_replies_screen(ctx: Ctx, tid: int, review_id: int, page: int = 0) -> Out:
    t = await ctx.repo.get_teacher(tid)
    review = await ctx.repo.teacher_review(review_id, tid)
    if not t or not review:
        return Out(toast="Отзыв уже недоступен", alert=True)
    replies = await ctx.repo.admin_teacher_review_replies(review_id, tid)
    lines = [f"<b>Ответы на отзыв · {fm.esc(t['name'])}</b>", fm.esc(review["comment"])]
    kb: Kb = []
    for row in replies:
        who = _rating_author(row)
        stamp = datetime.fromtimestamp(int(row["created_at"]), tu.tz()).strftime("%d.%m.%Y %H:%M")
        lines.append(f"\n<b>{fm.esc(who)}</b> · ID <code>{row['user_id']}</code> · {stamp}"
                     f"\n↳ {fm.esc(row['reply'])}")
        kb.append([Btn("🗑 Удалить ответ", f"ad:rrpc:{tid}:{review_id}:{row['id']}:{page}")])
    if not replies:
        lines.append("\nОтветов пока нет.")
    kb.append(nav(f"ad:rrv:{tid}:{page}"))
    return Out(screen=Screen("\n".join(lines)[:3800], kb))


async def menu_screen(ctx: Ctx) -> Screen:
    rows: Kb = []
    pend_fio = await ctx.repo.count("users", "fio_status = 'pending'") if ctx.can("users") else 0
    unread = int(await ctx.repo.db.scalar(
        "SELECT COUNT(*) FROM support_messages WHERE sender_role = 'user' AND seen = 0") or 0) if ctx.is_admin else 0

    def pair(left: Btn | None, right: Btn | None = None) -> None:
        row = [x for x in (left, right) if x is not None]
        if row:
            rows.append(row)

    pair(Btn("🩺 Состояние", "ad:status"),
         Btn("📊 Статистика", "ad:stats") if ctx.can("stats") else None)
    pair(Btn("👥 Люди", "ad:u") if ctx.can("users") else None,
         Btn(f"🛡 ФИО · {pend_fio}", "ad:fq:0") if ctx.can("users") else None)
    pair(Btn("🗓 Расписание", "ad:sch") if ctx.can("schedule") else None,
         Btn("📝 Задания", "ad:hw") if ctx.can("homework") else None)
    pair(Btn("🏘 Чаты", "ad:groups"), Btn(f"💬 Диалоги · {unread}", "ad:msg:0"))
    pair(Btn("📣 Рассылка", "ad:bc") if ctx.can("broadcast") else None,
         Btn("💾 Бэкапы", "ad:bk") if ctx.is_super else None)
    # Оценки преподавателей пока скрыты от студентов — в меню только у главного админа
    rating = Btn("⭐ Рейтинг", "ad:rt") if ctx.can("teachers") and (ctx.is_super or ctx.repo.flag("rating_public")) else None
    pair(Btn("🎛 Выключатели", "ad:switches") if ctx.is_super else None, rating)
    pair(Btn("🧰 Ещё", "ad:tools") if ctx.is_super or ctx.can("users") else None)
    rows.append([home_btn()])
    return Screen("<b>⚙️ Панель управления</b>\nВыберите раздел", rows)


def _switches_screen(ctx: Ctx) -> Screen:
    lines = ["<b>🎛 Выключатели</b>", "Новое из обновления. Выключите пункт — он вернётся к прежнему виду сразу, без перезапуска.", ""]
    kb: Kb = []
    for key, (label, hint) in UI_SWITCHES.items():
        on = ctx.repo.flag(key)
        lines.append(f"{'🟢' if on else '⚪️'} <b>{label}</b> — {hint}")
        kb.append([Btn(f"{label} · {'вкл' if on else 'выкл'}", f"ad:ui:{key}", style="success" if on else None)])
    kb.append(nav("ad:menu"))
    return Screen("\n".join(lines), kb)


async def unanswered_screen(ctx: Ctx, days: int) -> Screen:
    """Чему бота доучить: живые вопросы, на которые он не нашёл ответа.
    Кто спрашивал, не показываем — для разбора это не нужно."""
    items, total = await ctx.repo.unanswered_questions(tu.now_ts() - days * 86400)
    period = "неделю" if days == 7 else "30 дней"
    lines = [f"<b>🤔 Что бот не понял за {period}</b>"]
    if not items:
        lines.append("Таких вопросов нет — бот понял всё 🎉")
    else:
        lines.append(f"Всего {total}, похожие склеены. Сверху — что спрашивали чаще.")
        lines.append("")
        for it in items:
            text = it["text"] if len(it["text"]) <= 90 else it["text"][:89] + "…"
            times = f" ×{it['n']}" if it["n"] > 1 else ""
            lines.append(f"• «{fm.esc(text)}»{times}")
        lines += ["", "<i>Кто спрашивал, здесь не видно. Старше полугода записи стираются сами.</i>"]
    chips = [Btn("7 дней", "ad:unk:7", style="primary" if days == 7 else None),
             Btn("30 дней", "ad:unk:30", style="primary" if days == 30 else None)]
    return Screen("\n".join(lines), [chips, nav("ad:stats")])


async def status_screen(ctx: Ctx) -> Screen:
    """Короткая сводка «всё ли в порядке»: синхронизация, бэкап, очередь дел."""
    repo = ctx.repo
    now = tu.now_ts()

    def ago(ts: int) -> str:
        if not ts:
            return "ещё не было"
        minutes = max(0, (now - ts) // 60)
        when = datetime.fromtimestamp(ts, tu.tz()).strftime("%d.%m %H:%M")
        return f"{when} ({tu.fmt_duration(int(minutes))} назад)" if minutes < 48 * 60 else when

    sync_ok = int(repo.setting("sync_last_ok") or 0)
    fails = repo.int_setting("sync_fail_count") if repo.setting("sync_fail_count") else 0
    backup_ok = int(repo.setting("backup_last_ok") or 0)
    sync_mark = "🟢" if sync_ok and now - sync_ok < 6 * 3600 and not fails else "🟠"
    backup_mark = "🟢" if backup_ok and now - backup_ok < 26 * 3600 else "🟠"
    lines = ["<b>🩺 Состояние</b>", "",
             f"{sync_mark} Расписание с сайта: {ago(sync_ok)}" + (f" · сбоев подряд: {fails}" if fails else "")]
    if fails and repo.setting("sync_last_error"):
        lines.append(f"<i>{fm.esc(repo.setting('sync_last_error')[:160])}</i>")
    lines.append(f"{backup_mark} Последний бэкап: {ago(backup_ok)}")
    if repo.flag("maintenance"):
        lines.append("🟠 Включён режим техработ")
    if not repo.flag("sync_enabled"):
        lines.append("🟠 Автосинхронизация выключена")
    pend = await repo.count("users", "fio_status = 'pending'")
    unread = int(await repo.db.scalar("SELECT COUNT(*) FROM support_messages WHERE sender_role = 'user' AND seen = 0") or 0)
    dau = await repo.count("users", "last_seen >= ?", now - 86400)
    lines += ["", f"Пользователей за сутки: <b>{dau}</b>",
              f"ФИО на проверке: <b>{pend}</b> · непрочитанных обращений: <b>{unread}</b>",
              f"База: {'SQLite' if repo.db.kind == 'sqlite' else 'PostgreSQL'}"]
    off = [label for key, (label, _) in UI_SWITCHES.items() if key != "rating_public" and not repo.flag(key)]
    if off:
        lines.append("Выключено из обновления: " + ", ".join(off))
    kb: Kb = [[Btn("🔄 Обновить", "ad:status")]]
    if ctx.is_super:
        kb.append([Btn("💾 Бэкапы", "ad:bk"), Btn("🎛 Выключатели", "ad:switches")])
    kb.append(nav("ad:menu"))
    return Screen("\n".join(lines), kb)


async def _tools_screen(ctx: Ctx) -> Screen:
    rows: Kb = []
    if ctx.can("users"):
        rows.append([Btn("✍️ Словари", "ad:dict")])
    if ctx.is_super:
        rows.extend([
            [Btn("📝 Тексты интерфейса", "ad:uitext")],
            [Btn("⚙️ Настройки", "ad:set"), Btn("🧾 Журнал действий", "ad:aud")],
            [Btn("💾 Бэкап", "ad:bk"), Btn("📤 Экспорт", "ad:ex")],
            [Btn("🔐 Администраторы", "ad:adm")],
        ])
    rows.append(nav("ad:menu"))
    return Screen("<b>🧰 Инструменты</b>\nДополнительное управление ботом", rows)


async def _groups_screen(ctx: Ctx, page: int = 0, query: str = "") -> Screen:
    repo = ctx.repo
    all_total = int(await repo.db.scalar("SELECT COUNT(*) FROM chats") or 0)
    active_total = int(await repo.db.scalar("SELECT COUNT(*) FROM chats WHERE active = 1") or 0)
    bound = int(await repo.db.scalar("SELECT COUNT(*) FROM chats WHERE active = 1 AND group_id IS NOT NULL") or 0)
    recent = int(await repo.db.scalar(
        "SELECT COUNT(*) FROM analytics_events WHERE event IN ('group_command','group_question') AND created_at >= ?",
        tu.now_ts() - 7 * 86400) or 0)
    chat_rows = await repo.db.fetchall(
        "SELECT * FROM chats ORDER BY active DESC, title")
    matched = [item for item in chat_rows
               if not query or query.casefold() in (item.get("title") or "").casefold()]
    total = len(matched)
    rows = matched[page * PAGE:(page + 1) * PAGE]
    lines = [
        "<b>🏘 Группы бота</b>",
        "<b>📊 Обзор</b>",
        f"🗂 Всего: <b>{all_total}</b> · 🟢 активных: <b>{active_total}</b> · ⚪ отключённых: <b>{all_total - active_total}</b>",
        f"🔗 Привязано к учебным группам: <b>{bound}</b>",
        "<b>📈 Активность</b>",
        f"💬 Обращений к боту за 7 дней: <b>{recent}</b>",
        "",
        "Откройте группу, чтобы посмотреть аватарку, участников и историю",
    ]
    kb: Kb = []
    bot = getattr(ctx, "services", {}).get("bot")
    for chat in rows:
        title = (chat.get("title") or "Без названия").strip()
        members = "—"
        if bot and chat.get("active"):
            try:
                members = str(await bot.get_chat_member_count(chat["chat_id"]))
            except Exception:
                pass
        label = f"{'🟢' if chat.get('active') else '⚪'} {title[:22]} · {members}👤"
        kb.append([Btn(label, f"ad:group:{chat['chat_id']}")])
    if not rows:
        lines.append("\nПо этому названию ничего не найдено." if query else "\nПока нет сохранённых групп.")
    navrow = pager("ad:groups", page, total, PAGE)
    if navrow:
        kb.append(navrow)
    kb.append([Btn("🔎 Найти группу", "ad:groupfind"), Btn("🕘 События", "ad:glog:all:0")])
    kb.append(nav("ad:menu"))
    return Screen("\n".join(lines), kb)


async def _group_card(ctx: Ctx, chat_id: int) -> Out:
    repo = ctx.repo
    row = await repo.get_chat(chat_id)
    if not row:
        return Out(screen=Screen("Группа не найдена.", [nav("ad:groups")]))
    bot = getattr(ctx, "services", {}).get("bot")
    title = row.get("title") or "Без названия"
    members = None
    photo_id = None
    small_photo_id = None
    chat_type = "group"
    if bot and row.get("active"):
        try:
            info = await bot.get_chat(chat_id)
            title = info.title or title
            chat_type = {"group": "группа", "supergroup": "супергруппа"}.get(getattr(info.type, "value", info.type), "группа")
            if info.photo:
                photo_id = getattr(info.photo, "big_file_id", None)
                small_photo_id = getattr(info.photo, "small_file_id", None)
            members = await bot.get_chat_member_count(chat_id)
            if title != row.get("title"):
                await repo.update_chat(chat_id, title=title)
        except Exception:
            log.exception("Не удалось получить сведения о группе %s", chat_id)
    group = await repo.get_group(row.get("group_id")) if row.get("group_id") else None
    added_event = await repo.db.fetchone(
        "SELECT detail, created_at FROM analytics_events "
        "WHERE event = 'group_added' AND detail LIKE ? ORDER BY id DESC LIMIT 1",
        f"%chat_id={chat_id};%")
    added_by_text = "неизвестно (нет сохранённой записи о добавлении)"
    if added_event:
        added_meta = dict(
            part.split("=", 1) for part in str(added_event.get("detail") or "").split(";")
            if "=" in part
        )
        added_username = added_meta.get("by_username", "").strip().lstrip("@")
        added_name = added_meta.get("by_name", "").strip()
        if added_username:
            added_by_text = f"@{added_username}" + (f" · {added_name}" if added_name else "")
        elif added_name:
            added_by_text = added_name
        elif added_meta.get("by"):
            added_by_text = f"ID {added_meta['by']} (username не был передан Telegram)"
        added_at = datetime.fromtimestamp(int(added_event["created_at"]), tu.tz()).strftime("%d.%m.%Y %H:%M")
        added_by_text += f" · {added_at}"
    elif row.get("added_by"):
        adder = await repo.get_user(int(row["added_by"]))
        if adder:
            added_by_text = (f"@{adder['username']}" if adder.get("username")
                             else adder.get("tg_name") or f"ID {row['added_by']}")
        else:
            added_by_text = f"ID {row['added_by']} (имя не сохранено)"
    since = tu.now_ts() - 7 * 86400
    usage = int(await repo.db.scalar(
        "SELECT COUNT(*) FROM analytics_events WHERE event IN ('group_command','group_question') AND detail LIKE ? AND created_at >= ?",
        f"%chat_id={chat_id};%", since) or 0)
    total_usage = int(await repo.db.scalar(
        "SELECT COUNT(*) FROM analytics_events WHERE event IN ('group_command','group_question') AND detail LIKE ?",
        f"%chat_id={chat_id};%") or 0)
    last = await repo.db.fetchone(
        "SELECT created_at FROM analytics_events WHERE detail LIKE ? ORDER BY id DESC LIMIT 1",
        f"%chat_id={chat_id};%")
    last_s = datetime.fromtimestamp(int(last["created_at"]), tu.tz()).strftime("%d.%m.%Y %H:%M") if last else "нет данных"
    on_off = lambda value: "вкл" if value else "выкл"
    smart_mode = {"active": "активный", "mention": "по упоминанию", "off": "выключен"}.get(row.get("smart_mode"), str(row.get("smart_mode") or "—"))
    cleanup = f"{int(row.get('autodelete_min') or 0)} мин." if row.get("cleanup_on") else "выкл"
    evening = f"вкл · {row.get('evening_time') or '20:00'}" if row.get("evening_on") else "выкл"
    lines = [
        f"<b>🏘 {fm.esc(title)}</b>",
        f"Тип: {fm.esc(str(chat_type))} · статус: {'🟢 активен' if row.get('active') else '⚪ отключён'}",
        f"Участников: <b>{members if members is not None else ('бот удалён из чата' if not row.get('active') else 'нет данных')}</b>",
        f"ID: <code>{chat_id}</code>",
        f"Кто добавил бота: <b>{fm.esc(added_by_text)}</b>",
        f"Учебная группа: <b>{fm.esc(group['name']) if group else 'не привязана'}</b>",
        "",
        "<b>📈 Использование</b>",
        f"Запросов за 7 дней: <b>{usage}</b> · всего учтено: <b>{total_usage}</b>",
        f"Последняя активность: {last_s}",
        "",
        "<b>⚙️ Настройки чата</b>",
        f"Уведомления: {on_off(row.get('notifications_on'))} · изменения расписания: {on_off(row.get('changes_on'))}",
        f"Вечерняя сводка: {evening} · автоудаление: {cleanup}",
        f"Закрепление: {on_off(row.get('pin_on'))} · приватные ответы: {on_off(row.get('private_questions'))}",
        f"Режим вопросов: {fm.esc(smart_mode)} · ожидание ответа: {int(row.get('wait_min') or 0)} мин.",
    ]
    kb = [[Btn("📊 История событий", f"ad:glog:{chat_id}:0")],
          [Btn("◀ К списку групп", "ad:groups")], nav("ad:menu")]
    out = Out(screen=Screen("\n".join(lines), kb))
    if photo_id or small_photo_id:
        out.media = (photo_id or small_photo_id, "chat_photo", f"🏘 {fm.esc(title)}", None, small_photo_id)
    return out


async def _groups_log(ctx: Ctx, chat_id: int | None = None, page: int = 0) -> Screen:
    if chat_id is None:
        where, params = "WHERE event IN ('group_command','group_question','group_added','group_removed','group_renamed','group_photo_changed')", ()
        heading = "🕘 <b>События групп</b>"
    else:
        where, params = "WHERE event IN ('group_command','group_question','group_added','group_removed','group_renamed','group_photo_changed') AND detail LIKE ?", (f"%chat_id={chat_id};%",)
        heading = f"🕘 <b>История группы · {chat_id}</b>"
    total = int(await ctx.repo.db.scalar(f"SELECT COUNT(*) FROM analytics_events {where}", *params) or 0)
    events = await ctx.repo.db.fetchall(
        f"SELECT user_id, event, detail, created_at FROM analytics_events {where} ORDER BY id DESC LIMIT ? OFFSET ?",
        *params, 10, page * 10)
    lines = [heading]
    for item in events:
        when = datetime.fromtimestamp(int(item["created_at"]), tu.tz()).strftime("%d.%m %H:%M")
        detail = str(item.get("detail") or "")
        title = detail.split("title=", 1)[1].split(";", 1)[0] if "title=" in detail else "группа"
        action = {
            "group_command": "команда",
            "group_question": "вопрос",
            "group_added": "бот добавлен",
            "group_removed": "бот удалён",
            "group_renamed": "название изменено",
            "group_photo_changed": "аватарка изменена",
        }.get(item["event"], "событие")
        actor_id = item.get("user_id")
        actor = await ctx.repo.get_user(int(actor_id)) if actor_id else None
        metadata = dict(
            part.split("=", 1) for part in detail.split(";")
            if "=" in part
        )
        saved_username = metadata.get("by_username", "").strip().lstrip("@")
        saved_name = metadata.get("by_name", "").strip()
        actor_label = (
            f"@{saved_username}" if saved_username else
            saved_name or
            (actor.get("tg_name") or (f"@{actor['username']}" if actor.get("username") else str(actor_id)) if actor else str(actor_id or ""))
        )
        actor_suffix = f" · добавил: {fm.esc(str(actor_label)[:40])}" if actor_label and item["event"] == "group_added" else (
            f" · инициатор: {fm.esc(str(actor_label)[:40])}"
            if actor_label and item["event"] in ("group_removed", "group_renamed", "group_photo_changed") else ""
        )
        lines.append(f"• {when} · {fm.esc(title[:35])} · {action}{actor_suffix}")
    if not events:
        lines.append("\nПока нет записанных событий. Новая статистика начнёт собираться после обновления.")
    kb: Kb = []
    pages = pager(f"ad:glog:{chat_id if chat_id is not None else 'all'}", page, total, 10)
    if pages:
        kb.append(pages)
    kb.append([Btn("◀ К списку групп", "ad:groups")])
    kb.append(nav("ad:menu"))
    return Screen("\n".join(lines), kb)


# ---------------- карточка пользователя ----------------
async def user_card(ctx: Ctx, uid: int) -> Out:
    u = await ctx.repo.get_user(uid)
    if not u:
        return Out(toast="Пользователь не найден", alert=True)
    g = await ctx.repo.get_group(u.get("group_id"))
    seen = datetime.fromtimestamp(int(u["last_seen"]), tu.tz()).strftime("%d.%m.%Y %H:%M")
    reg = datetime.fromtimestamp(int(u["created_at"]), tu.tz()).strftime("%d.%m.%Y")
    is_target_super = uid == ctx.cfg.superadmin_id
    role = {"admin": "админ"}.get(u["role"], "студент")
    if is_target_super and not ctx.is_super:
        role = "студент"  # главный админ скрыт от остальных
    lines = [f"<b>{fm.esc(u.get('fio') or 'ФИО не указано')}</b>",
             f"ID: <code>{uid}</code>" + (f" · @{fm.esc(u['username'])}" if u.get("username") else ""),
             f"Группа: {fm.esc(g['name']) if g else '—'}",
             f"ФИО: {u['fio_status']}", f"Роль: {role}",
             f"Бан: {'да 🚫' if u['banned'] else 'нет'}",
             f"Регистрация: {reg} · активность: {seen}"]
    if u["role"] == "student":
        lines.append(f"Создание заданий: {'запрещено 🚫' if u.get('hw_blocked') else 'разрешено ✅'}")
    kb: Kb = []
    if u["fio_status"] == "pending" and u.get("fio") and not (is_target_super and not ctx.is_super):
        chk = validate_fio(u["fio"], *await ctx.repo.stoplists(), ctx=await ctx.repo.fio_context())
        if chk.verdict == "reject":
            lines.append(f"Автопроверка: отклонила бы ({fm.esc(chk.message)})")
        elif chk.confident:
            lines.append("Автопроверка: все проверки пройдены, подтвердится после паузы")
        else:
            lines.append(f"Нужна ручная проверка: {fm.esc(describe_reasons(chk.code) or 'не хватает данных')}")
    if is_target_super and not ctx.is_super:
        kb.append(nav("ad:u"))
        return Out(screen=Screen("\n".join(x for x in lines if x), kb))
    protected = is_target_super or (u["role"] == "admin" and not ctx.is_super) or uid == ctx.uid
    if ctx.can("users") and not protected:
        kb.append([Btn("✅ Разбанить" if u["banned"] else "🚫 Забанить", f"ad:ub:{uid}")])
    if ctx.can("homework") and not protected and u["role"] == "student":
        label = "🔓 Разрешить создавать задания" if u.get("hw_blocked") else "🚫 Запретить создавать задания"
        kb.append([Btn(label, f"ad:hwb:{uid}")])
    if ctx.can("users"):
        if u["fio_status"] == "pending":
            kb.append([Btn("✅ Подтвердить ФИО", f"ad:ufo:{uid}:ok"), Btn("🔄 Сбросить ФИО", f"ad:ufo:{uid}:reset")])
        elif u.get("fio"):
            kb.append([Btn("🔄 Сбросить ФИО", f"ad:ufo:{uid}:reset")])
    kb.append(nav("ad:menu"))
    return Out(screen=Screen("\n".join(x for x in lines if x), kb))


async def _fio_verified_screen(ctx: Ctx, method: str, page: int = 0) -> Screen:
    """История подтверждённых ФИО с явным источником решения."""
    method = "auto" if method == "auto" else "manual"
    action = "fio_auto_verified" if method == "auto" else "fio_ok"
    total = int(await ctx.repo.db.scalar("SELECT COUNT(*) FROM audit WHERE action = ?", action) or 0)
    rows = await ctx.repo.db.fetchall(
        "SELECT a.ts, u.id AS uid, u.fio, u.group_id "
        "FROM audit a JOIN users u ON u.id = CASE "
        "WHEN a.action = 'fio_auto_verified' THEN a.actor ELSE CAST(a.details AS BIGINT) END "
        "WHERE a.action = ? ORDER BY a.id DESC LIMIT ? OFFSET ?",
        action, PAGE, page * PAGE)
    title = "🤖 Автоматическая проверка" if method == "auto" else "👤 Ручная проверка"
    lines = [f"<b>{title}</b>", f"Подтверждено: <b>{total}</b>", ""]
    kb: Kb = []
    for row in rows:
        group = await ctx.repo.get_group(row.get("group_id"))
        stamp = datetime.fromtimestamp(int(row["ts"]), tu.tz()).strftime("%d.%m.%Y %H:%M")
        fio = row.get("fio") or "ФИО не указано"
        lines.append(f"• <b>{fm.esc(fio)}</b> · {fm.esc(group['name'] if group else '—')} · {stamp}")
        kb.append([Btn(f"{fio[:24]} · {row['uid']}", f"ad:u:{row['uid']}")])
    if not rows:
        lines.append("Записей пока нет.")
    navrow = pager(f"ad:fvh:{method}", page, total, PAGE)
    if navrow:
        kb.append(navrow)
    kb.append([Btn("🤖 Автоматически", "ad:fvh:auto:0"), Btn("👤 Вручную", "ad:fvh:manual:0")])
    kb.append(nav("ad:fq:0"))
    return Screen("\n".join(lines), kb)


async def _resolve_user(ctx: Ctx, text: str) -> dict | None:
    u = await ctx.repo.find_user(text)
    if u:
        return u
    found = await ctx.repo.search_users_by_fio(text, 1)
    return found[0] if found else None


# ---------------- обработка нажатий ----------------
async def on_cb(ctx: Ctx, parts: list[str]) -> Out:
    if not ctx.is_admin:
        return _deny()
    act = parts[0] if parts else "menu"
    repo = ctx.repo
    arg = parts[1] if len(parts) > 1 else ""
    arg2 = parts[2] if len(parts) > 2 else ""

    if act.startswith(("ps", "pt")):
        return await persistent_schedule.on_cb(ctx, parts)

    if act == "menu":
        return Out(screen=await menu_screen(ctx), clear_state=True)
    if act == "tools":
        return Out(screen=await _tools_screen(ctx))
    if act == "groups":
        page = int(arg) if arg.isdigit() else 0
        return Out(screen=await _groups_screen(ctx, page))
    if act == "groupfind":
        return Out(screen=Screen("Отправьте название группы или его часть.", [nav("ad:groups")]),
                   state="ad:group_search", state_data={})
    if act == "group" and arg.lstrip("-").isdigit():
        return await _group_card(ctx, int(arg))
    if act == "glog":
        target = None if arg in ("", "all") else (int(arg) if arg.lstrip("-").isdigit() else None)
        page = int(arg2) if arg2.isdigit() else 0
        return Out(screen=await _groups_log(ctx, target, page))
    if act in {"rq", "rqd", "hm", "uh", "uc"}:
        return Out(toast="Эта функция больше не поддерживается", alert=True)
    if act == "uitext":
        if not ctx.is_super:
            return _deny()
        items = [("interface_main_text", "Текст главного экрана"), ("sponsor_button_title", "Название кнопки спонсора"), ("sponsor_button_url", "Ссылка кнопки спонсора"), ("unknown_text", "Текст при неизвестном вопросе"), ("welcome_text", "Приветствие при регистрации")]
        kb = [[Btn(label, f"ad:uitextedit:{key}")] for key, label in items]
        kb.append(nav("ad:menu"))
        return Out(screen=Screen("<b>Редактор текстов интерфейса</b>\nВыберите элемент. Для ссылки спонсора укажите полный https:// или t.me URL.", kb))
    if act == "uitextedit" and arg in {"interface_main_text", "sponsor_button_title", "sponsor_button_url", "unknown_text", "welcome_text"}:
        if not ctx.is_super:
            return _deny()
        current = repo.setting(arg) or "(не задано)"
        return Out(screen=Screen(f"Текущее значение:\n<code>{fm.esc(current[:1200])}</code>\n\nОтправьте новое значение одним сообщением. Чтобы очистить, отправьте дефис — будет использоваться значение по умолчанию.", [nav("ad:uitext")]), state="ad:uitext", state_data={"key": arg})

    # ---- обращения пользователей: единый диалог на каждого пользователя ----
    if act == "msg":
        page = int(arg) if arg.isdigit() else 0
        rows = await repo.db.fetchall(
            "SELECT user_id, MAX(id) AS last_id, SUM(CASE WHEN sender_role = 'user' AND seen = 0 THEN 1 ELSE 0 END) AS unread "
            "FROM support_messages GROUP BY user_id ORDER BY last_id DESC LIMIT 8 OFFSET ?", page * 8)
        total = int(await repo.db.scalar("SELECT COUNT(DISTINCT user_id) FROM support_messages") or 0)
        kb: Kb = []
        lines = ["<b>💬 Диалоги с пользователями</b>", "Выберите пользователя, чтобы прочитать историю и ответить."]
        for row in rows:
            u = await repo.get_user(int(row["user_id"]))
            label = (u.get("fio") or u.get("tg_name") or str(row["user_id"])) if u else str(row["user_id"])
            unread_n = int(row.get("unread") or 0)
            kb.append([Btn(("🟢 " if unread_n else "⚪ ") + f"{label[:24]} · {unread_n} новых", f"ad:msgread:{row['user_id']}")])
        if not rows:
            lines.append("\nПока обращений нет.")
        if total > 8:
            kb.append(pager("ad:msg", page, total, 8))
        kb.append(nav("ad:menu"))
        return Out(screen=Screen("\n".join(lines), kb))
    if act == "msgread" and arg.isdigit():
        uid = int(arg)
        u = await repo.get_user(uid)
        if not u:
            return Out(toast="Пользователь не найден", alert=True)
        await repo.db.execute("UPDATE support_messages SET seen = 1 WHERE user_id = ? AND sender_role = 'user'", uid)
        tickets = await repo.db.fetchall("SELECT id, created_at, status FROM support_tickets WHERE user_id = ? ORDER BY id DESC LIMIT 10", uid)
        lines = [f"<b>💬 Обращения: {fm.esc(u.get('fio') or u.get('tg_name') or str(uid))}</b>",
                 f"ID: <code>{uid}</code>" + (f" · @{fm.esc(u['username'])}" if u.get("username") else ""),
                 "Выберите номер обращения, чтобы открыть историю и ответить."]
        kb = []
        for t in tickets:
            count = int(await repo.db.scalar("SELECT COUNT(*) FROM support_messages WHERE ticket_id = ?", t["id"]) or 0)
            kb.append([Btn(f"💬 Обращение №{t['id']} · {count} сообщ.", f"ad:msgticket:{uid}:{t['id']}")])
        if not tickets:
            lines.append("\nУ пользователя пока нет обращений.")
        else:
            latest = await repo.db.fetchall("SELECT * FROM support_messages WHERE ticket_id = ? ORDER BY id DESC LIMIT 3", tickets[0]["id"])
            latest.reverse()
            for m in latest:
                who = "👤 Пользователь" if m["sender_role"] == "user" else "🛠 Админ"
                lines.append(f"\n{who}: {fm.esc(m['text'][:250])}")
        kb.append(nav("ad:msg:0"))
        return Out(screen=Screen("\n".join(lines), kb))
    if act == "msgticket" and arg.isdigit() and arg2.isdigit():
        uid, tid = int(arg), int(arg2)
        u = await repo.get_user(uid)
        ticket = await repo.db.fetchone("SELECT id FROM support_tickets WHERE id = ? AND user_id = ?", tid, uid)
        if not u or not ticket:
            return Out(toast="Обращение не найдено", alert=True)
        await repo.db.execute("UPDATE support_messages SET seen = 1 WHERE ticket_id = ? AND sender_role = 'user'", tid)
        history = await repo.db.fetchall("SELECT * FROM support_messages WHERE ticket_id = ? ORDER BY id DESC LIMIT 20", tid)
        history.reverse()
        lines = [f"<b>💬 Обращение №{tid}: {fm.esc(u.get('fio') or u.get('tg_name') or str(uid))}</b>", f"ID: <code>{uid}</code>"]
        for m in history:
            stamp = datetime.fromtimestamp(int(m["created_at"]), tu.tz()).strftime("%d.%m %H:%M")
            who = "👤 Пользователь" if m["sender_role"] == "user" else "🛠 Админ"
            lines.append(f"\n{who} · {stamp}\n{fm.esc(m['text'][:700])}")
        kb = [[Btn("↩️ Ответить", f"ad:msgreply:{uid}:{tid}")], [Btn("🔄 Обновить", f"ad:msgticket:{uid}:{tid}")], [Btn("◀ К обращениям", f"ad:msgread:{uid}")]]
        return Out(screen=Screen("\n".join(lines)[:3900], kb))
    if act == "msgreply" and arg.isdigit():
        uid = int(arg)
        if not await repo.get_user(uid):
            return Out(toast="Пользователь не найден", alert=True)
        ticket = await repo.db.fetchone("SELECT id FROM support_tickets WHERE id = ? AND user_id = ?", int(arg2), uid) if arg2.isdigit() else await repo.db.fetchone("SELECT id FROM support_tickets WHERE user_id = ? ORDER BY id DESC LIMIT 1", uid)
        if not ticket:
            tid = await repo.db.insert("INSERT INTO support_tickets (user_id, created_at, status) VALUES (?, ?, 'open')", uid, tu.now_ts())
        else:
            tid = int(ticket["id"])
        return Out(screen=Screen(f"Напишите ответ в обращение №{tid}. Сообщение придёт пользователю и будет удалено из чата через час; история останется в обращениях.",
                                 [nav(f"ad:msgread:{uid}")]), state="ad:msg_reply", state_data={"uid": uid, "ticket_id": tid})
    # ---- статистика ----
    if act == "stats":
        if not _need(ctx, "stats"):
            return _deny()
        s = await repo.stats()
        last = int(repo.setting("sync_last_ok") or 0)
        last_s = datetime.fromtimestamp(last, tu.tz()).strftime("%d.%m %H:%M") if last else "ещё не было"
        analytics = await repo.db.fetchall("SELECT event, COUNT(*) AS n FROM analytics_events WHERE created_at >= ? GROUP BY event ORDER BY n DESC", tu.now_ts() - 7 * 86400)
        popular = "\n".join(f"• {fm.esc(str(x['event']))}: {x['n']}" for x in analytics[:8]) or "нет данных"
        unanswered = int(await repo.db.scalar("SELECT COUNT(*) FROM analytics_events WHERE event = 'unanswered' AND created_at >= ?", tu.now_ts() - 7 * 86400) or 0)
        messages = int(await repo.db.scalar("SELECT COUNT(*) FROM analytics_events WHERE event = 'message' AND created_at >= ?", tu.now_ts() - 7 * 86400) or 0)
        ratio = (100 * unanswered / max(1, messages))
        cab, wg = await repo.cabinet_stats(), await repo.widget_stats()
        since = (f" · считаем с {datetime.fromtimestamp(cab['since'], tu.tz()).strftime('%d.%m.%Y')}"
                 if cab["since"] else " · счёт начнётся с первого открытия")
        people = (f"<b>👤 Личный кабинет</b>{since}\n"
                  f"Открывали: {cab['opened']} · за неделю: {cab['opened_week']} · за сутки: {cab['opened_day']}\n"
                  f"Входили в кабинет вуза: {cab['logged']} · за неделю: {cab['logged_week']}\n\n"
                  f"<b>📱 Виджеты</b>\n"
                  f"На экране телефона: {wg['placed']} (iPhone: {wg['placed_ios']} · Android: {wg['placed_android']})\n"
                  f"Подключены (забирали расписание за неделю): {wg['connected']} · выдано кодов: {wg['codes']}\n"
                  f"Со своим фото на фоне: {wg['photos']}\n\n")
        text = (f"<b>Статистика</b>\nПользователей: {s['users']} (подтверждено ФИО: {s['verified']}, на проверке: {s['pending']})\n"
                f"Активных за сутки: {s['dau']} · за неделю: {s['wau']}\nАдмины: {s['admins']}\n"
                f"Группы: {s['groups']} · занятий в базе: {s['lessons']}\nПреподавателей: {s['teachers']} · оценок: {s['ratings']}\n"
                f"Опубликовано заданий: {s['hw']}\nЗаблокировано аккаунтов: {s['banned']}\n\n{people}<b>Аналитика за 7 дней</b>\nПопулярные события: {fm.esc(popular)}\nВопросы без ответа: {unanswered} · ориентировочная доля: {ratio:.1f}%\n"
                f"Синхронизация расписания: {last_s}")
        return Out(screen=Screen(text, [[Btn(f"🤔 Что бот не понял · {unanswered}", "ad:unk:7")], nav("ad:menu")]))
    if act == "unk":
        if not _need(ctx, "stats"):
            return _deny()
        return Out(screen=await unanswered_screen(ctx, 30 if arg == "30" else 7))

    # ---- пользователи ----
    if act == "u":
        if not _need(ctx, "users"):
            return _deny()
        if arg.isdigit():
            return await user_card(ctx, int(arg))
        return Out(screen=Screen("Введите @username, Telegram ID или часть ФИО.", [nav("ad:menu")]),
                   state="ad:user_search", state_data={})
    if act == "hwfind":
        if not _need(ctx, "homework"):
            return _deny()
        return Out(screen=Screen("Введите @username, Telegram ID или часть ФИО студента, которому нужно изменить доступ к созданию заданий.", [nav("ad:hw")]),
                   state="ad:hw_user_search", state_data={})
    if act == "hwuser" and arg.isdigit():
        if not _need(ctx, "homework"):
            return _deny()
        u = await repo.get_user(int(arg))
        if not u:
            return Out(toast="Пользователь не найден", alert=True)
        return await user_card(ctx, int(arg))
    if act == "hwblocked":
        if not _need(ctx, "homework"):
            return _deny()
        page = int(arg) if arg.isdigit() else 0
        rows, total = await repo.blocked_hw_users(PAGE, page * PAGE)
        lines = ["<b>🚫 Студенты без права создавать задания</b>", f"Всего: <b>{total}</b>"]
        kb: Kb = []
        for row in rows:
            who = row.get("tg_name") or (f"@{row['username']}" if row.get("username") else "без имени")
            group = row.get("group_name") or "без группы"
            lines.append(f"\n{fm.esc(who[:28])} · {fm.esc(group[:18])} · ID <code>{row['id']}</code>")
            kb.append([Btn(f"Открыть · {who[:22]}", f"ad:hwuser:{row['id']}")])
        if not rows:
            lines.append("\nНет студентов с ограничением.")
        page_buttons = pager("ad:hwblocked", page, total, PAGE)
        if page_buttons:
            kb.append(page_buttons)
        kb.append(nav("ad:hw"))
        return Out(screen=Screen("\n".join(lines)[:3800], kb))
    if act == "hwb" and arg.isdigit():
        if not _need(ctx, "homework"):
            return _deny()
        uid = int(arg)
        u = await repo.get_user(uid)
        if not u or u.get("role") != "student" or uid in (ctx.cfg.superadmin_id, ctx.uid):
            return _deny()
        blocked = not bool(u.get("hw_blocked"))
        await repo.update_user(uid, hw_blocked=1 if blocked else 0)
        await repo.audit(ctx.uid, "hw_create_block" if blocked else "hw_create_unblock", str(uid))
        out = await user_card(ctx, uid)
        message = ("🚫 Администрация запретила вам создавать новые задания. Уже опубликованные задания остаются доступными группе."
                   if blocked else "✅ Вам снова разрешено создавать задания.")
        out.notify = [(uid, Screen(message))]
        return out
    if act == "ub" and arg.isdigit():
        if not _need(ctx, "users"):
            return _deny()
        uid = int(arg)
        u = await repo.get_user(uid)
        if not u or uid == ctx.cfg.superadmin_id or uid == ctx.uid or (u["role"] == "admin" and not ctx.is_super):
            return _deny()
        banned = not bool(u["banned"])
        await repo.update_user(uid, banned=1 if banned else 0)
        await repo.audit(ctx.uid, "ban" if banned else "unban", str(uid))
        out = await user_card(ctx, uid)
        if banned:
            out.notify = [(uid, Screen("🚫 <b>Ваш аккаунт ограничен администрацией.</b>\n\nВы временно не можете оставлять отзывы и добавлять задания.\n\nЕсли считаете, что это ошибка, нажмите кнопку ниже и напишите в поддержку. Администратор рассмотрит обращение и сможет снять блокировку.", [[Btn("💬 Написать в поддержку", "me:fb")]]))]
        else:
            out.notify = [(uid, Screen("✅ Ограничение аккаунта снято. Вы снова можете оставлять отзывы и добавлять задания."))]
        return out
    if act == "ufo" and arg.isdigit() and arg2 in ("ok", "reset"):
        if not _need(ctx, "users"):
            return _deny()
        uid = int(arg)
        u = await repo.get_user(uid)
        if not u:
            return Out(toast="Пользователь не найден", alert=True)
        out: Out
        if arg2 == "ok" and u.get("fio"):
            await repo.update_user(uid, fio_status="verified")
            out = await user_card(ctx, uid)
            opens = "задания и оценки преподавателей" if repo.flag("rating_public") and repo.flag("rating_enabled") else "задания"
            out.notify = [(uid, Screen(f"✅ Ваше ФИО подтверждено. Теперь доступны {opens}."))]
        else:
            await repo.update_user(uid, fio=None, fio_status="none")
            out = await user_card(ctx, uid)
            out.notify = [(uid, Screen("Администратор попросил указать ФИО заново. Нажмите /start."))]
        await repo.audit(ctx.uid, f"fio_{arg2}", str(uid))
        return out
    if act == "fvh":
        if not _need(ctx, "users"):
            return _deny()
        method = arg if arg in ("auto", "manual") else "auto"
        page = int(arg2) if arg2.isdigit() else 0
        if len(parts) > 3 and parts[3].isdigit():
            page = int(parts[3])
        return Out(screen=await _fio_verified_screen(ctx, method, page))
    if act == "fq":
        if not _need(ctx, "users"):
            return _deny()
        page = int(arg) if arg.isdigit() else 0
        total = await repo.count("users", "fio_status = 'pending'")
        rows = await repo.pending_fio(PAGE, page * PAGE)
        kb: Kb = []
        for u in rows:
            g = await repo.get_group(u.get("group_id"))
            kb.append([Btn(f"{(u.get('fio') or '')[:24]} · {g['name'] if g else '—'}", f"ad:u:{u['id']}")])
        if total > PAGE:
            kb.append(pager("ad:fq", page, total, PAGE))
        auto_total = int(await repo.db.scalar("SELECT COUNT(*) FROM audit WHERE action = 'fio_auto_verified'") or 0)
        manual_total = int(await repo.db.scalar("SELECT COUNT(*) FROM audit WHERE action = 'fio_ok'") or 0)
        kb.append([Btn(f"🤖 Авто · {auto_total}", "ad:fvh:auto:0"),
                   Btn(f"👤 Вручную · {manual_total}", "ad:fvh:manual:0")])
        kb.append(nav("ad:menu"))
        return Out(screen=Screen(f"<b>ФИО на проверке: {total}</b>" + ("" if rows else "\nОчередь пуста.") +
                                 "\nНиже — история уже подтверждённых ФИО по способу проверки.", kb))

    # ---- расписание ----
    if act == "sch":
        if not _need(ctx, "schedule"):
            return _deny()
        last = int(repo.setting("sync_last_ok") or 0)
        last_s = datetime.fromtimestamp(last, tu.tz()).strftime("%d.%m.%Y %H:%M") if last else "ещё не было"
        err = repo.setting("sync_last_error")
        text = (f"<b>Расписание</b>\nИсточник: {fm.esc(ctx.cfg.schedule_source_url)}\nПоследняя успешная синхронизация: {last_s}\n"
                f"Последнее число занятий: {repo.setting('sync_last_count') or '—'}\n"
                f"Неудач подряд: {repo.setting('sync_fail_count') or 0}" + (f"\nОшибка: {fm.esc(err)}" if err else "") +
                f"\nЧётность недель: {'настроена' if repo.setting('parity_anchor') else 'не настроена'}")
        kb = [[Btn("🔄 Синхронизировать сейчас", "ad:sync")],
              [Btn("📥 Загрузить расписание", "ad:imp"), Btn("🎓 Загрузить сессию", "ad:sessimp")],
              [Btn("➕ Группы", "ad:grp"), Btn("🕘 Снимки", "ad:snap"), Btn("📅 Чётность", "ad:par")],
              [Btn("👥 Справочник преподавателей", "ad:dir")]]
        if ctx.is_super:
            kb.append([Btn("🔁 Переносы между неделями", "ad:pt")])
        kb.append(nav("ad:menu"))
        return Out(screen=Screen(text, kb))
    if act == "sessimp":
        if not _need(ctx, "schedule"):
            return _deny()
        return Out(screen=Screen(
            "<b>🎓 Импорт расписания сессии</b>\n"
            "Пришлите XLSX, CSV, DOCX, PDF или фото/скан PNG/JPG.\n\n"
            "Нужны колонки: <b>Группа · Дата · Предмет</b>. Время, преподаватель, аудитория, вид аттестации и подгруппа — дополнительные.\n"
            "Бот распознает документ и покажет предварительный просмотр. Публикация произойдёт только после вашего подтверждения.",
            [nav("ad:sch")]), state="ad:session_import", state_data={})
    if act == "sessok":
        if not _need(ctx, "schedule"):
            return _deny()
        state, data = await repo.get_state(ctx.uid)
        if state != "ad:session_preview" or not data.get("events") or not data.get("digest"):
            return Out(screen=Screen("Предпросмотр устарел. Загрузите файл ещё раз.", [nav("ad:sch")]), clear_state=True)
        count = await repo.import_session_events(data["events"], data["digest"])
        await repo.audit(ctx.uid, "session_import", f"{data.get('filename', 'file')}:{count}")
        return Out(screen=Screen(f"🎓 Импортировано событий сессии: <b>{count}</b>.\nОни доступны студентам соответствующих групп.", [nav("ad:sch")]), clear_state=True)
    if act == "sesscancel":
        return Out(screen=Screen("Импорт отменён. Ничего не опубликовано.", [nav("ad:sch")]), clear_state=True)
    if act == "sync":
        if not _need(ctx, "schedule"):
            return _deny()
        sync = ctx.services.get("sync")
        if sync is None:
            return Out(toast="Синхронизация недоступна", alert=True)
        spawn, alert = ctx.services.get("spawn"), ctx.services.get("alert")
        if spawn and alert:  # в боте: запускаем в фоне, иначе долгая синхронизация держит очередь админа
            async def _job() -> None:
                r = await sync.run_once()
                await repo.audit(ctx.uid, "sync_now", r.message[:200])
                await alert(("✅ " if r.ok else "⚠️ ") + "Синхронизация: " + r.message)
            spawn(_job())
            return Out(screen=Screen("🔄 Синхронизация запущена в фоне. Результат пришлю сообщением — бот пока работает как обычно.",
                                     [nav("ad:sch")]))
        rep = await sync.run_once()
        await repo.audit(ctx.uid, "sync_now", rep.message[:200])
        text = ("✅ " if rep.ok else "⚠️ ") + fm.esc(rep.message)
        if not rep.ok:
            text += "\n\nБот продолжает показывать сохранённое расписание. Можно загрузить файл вручную."
        return Out(screen=Screen(text, [nav("ad:sch")]))
    if act == "dir":
        if not _need(ctx, "schedule"):
            return _deny()
        n_staff, n_units, n_rooms = await repo.directory_counts()
        last = int(repo.setting("dir_last_ok") or 0)
        last_s = datetime.fromtimestamp(last, tu.tz()).strftime("%d.%m.%Y %H:%M") if last else "ещё не было"
        err = repo.setting("dir_error")
        text = (f"<b>Справочник преподавателей</b>\nИсточник: {fm.esc(ctx.cfg.directory_url)} "
                f"(режим: {'файл' if repo.setting('dir_source') == 'file' else 'сайт'})\n"
                f"Преподавателей: {n_staff} · подразделений: {n_units} · с кабинетом: {n_rooms}\n"
                f"Обновлено: {last_s}" + (f"\nОшибка: {fm.esc(err)}" if err else "") +
                "\n\nСправочник нужен, чтобы отвечать «где найти преподавателя»: подразделение и кабинет.")
        kb = [[Btn("🔄 Обновить с сайта", "ad:dirsync")], [Btn("📥 Загрузить файлом", "ad:dirimp")], nav("ad:sch")]
        return Out(screen=Screen(text, kb))
    if act == "dirsync":
        if not _need(ctx, "schedule"):
            return _deny()
        svc = ctx.services.get("directory")
        if svc is None:
            return Out(toast="Недоступно", alert=True)
        spawn, alert = ctx.services.get("spawn"), ctx.services.get("alert")
        if spawn and alert:
            async def _djob() -> None:
                ok2, msg2 = await svc.run_once()
                await repo.audit(ctx.uid, "dir_sync", msg2[:200])
                await alert(("✅ " if ok2 else "⚠️ ") + "Справочник: " + msg2)
            spawn(_djob())
            return Out(screen=Screen("🔄 Обновление справочника запущено в фоне. Результат пришлю сообщением.", [nav("ad:dir")]))
        ok, msg = await svc.run_once()
        await repo.audit(ctx.uid, "dir_sync", msg[:200])
        text = ("✅ " if ok else "⚠️ ") + fm.esc(msg)
        if not ok:
            text += "\n\nБот продолжает использовать сохранённый справочник. Можно загрузить его файлом."
        return Out(screen=Screen(text, [nav("ad:dir")]))
    if act == "dirimp":
        if not _need(ctx, "schedule"):
            return _deny()
        return Out(screen=Screen("Пришлите файл .xlsx или .csv с колонками: <code>ФИО;Подразделение;Кабинет</code> "
                                 "(подробнее в docs/IMPORT_FORMAT.md). Автообновление с сайта после этого отключится, "
                                 "пока вы не нажмёте «Обновить с сайта».", [nav("ad:dir")]),
                   state="ad:dir_import", state_data={})
    if act == "imp":
        if not _need(ctx, "schedule"):
            return _deny()
        return Out(screen=Screen("Пришлите файл .xlsx или .csv с расписанием. Колонки: группа, дата, пара, начало, конец, "
                                 "предмет, преподаватель, аудитория, тип, подгруппа (подробнее в docs/IMPORT_FORMAT.md).",
                                 [nav("ad:sch")]), state="ad:import", state_data={})
    if act == "grp":
        if not _need(ctx, "schedule"):
            return _deny()
        return Out(screen=Screen("Введите названия групп через запятую или с новой строки, например: ИС-11, ИС-12.",
                                 [nav("ad:sch")]), state="ad:group_add", state_data={})
    if act == "snap":
        if not _need(ctx, "schedule"):
            return _deny()
        snaps = await repo.list_snapshots()
        kb = [[Btn(f"↩ {datetime.fromtimestamp(int(s['ts']), tu.tz()).strftime('%d.%m %H:%M')} · {s['source']}",
                   f"ad:snr:{s['id']}")] for s in snaps[:5]]
        kb.append(nav("ad:sch"))
        return Out(screen=Screen("<b>Снимки расписания</b>\nОткат заменяет данные сайта выбранным снимком "
                                 "(ручные пары не затрагиваются)." + ("" if snaps else "\nСнимков пока нет."), kb))
    if act == "snr" and arg.isdigit():
        if not _need(ctx, "schedule"):
            return _deny()
        if arg2 != "y":
            return Out(screen=Screen("Откатить расписание к этому снимку?",
                                     [[Btn("Да, откатить", f"ad:snr:{arg}:y"), Btn("Отмена", "ad:snap")]]))
        sync = ctx.services.get("sync")
        ok = bool(sync) and await sync.rollback(int(arg))
        await repo.audit(ctx.uid, "snapshot_rollback", arg)
        return Out(screen=Screen("Откат выполнен ✅" if ok else "Снимок не найден.", [nav("ad:sch")]))
    if act == "par":
        if not _need(ctx, "schedule"):
            return _deny()
        return Out(screen=Screen("Введите дату любого дня <b>нечётной</b> недели (ДД.ММ.ГГГГ). «-» отключает показ чётности.",
                                 [nav("ad:sch")]), state="ad:parity", state_data={})

    # ---- задания ----
    if act == "hw":
        if not _need(ctx, "homework"):
            return _deny()
        stats = await repo.admin_homework_stats()
        lines = [
            "<b>📝 Задания · статистика</b>",
            f"Опубликовано всего: <b>{stats['published']}</b>",
            f"За последние 24 часа: <b>{stats['last_day']}</b>",
            f"За 7 дней: <b>{stats['last_week']}</b>",
            f"Студентов публиковали за 7 дней: <b>{stats['authors_week']}</b>",
            f"Ограничено студентов: <b>{stats['blocked_students']}</b>",
        ]
        if stats["legacy_pending"]:
            lines.append(f"Старых неопубликованных заданий: <b>{stats['legacy_pending']}</b>")
        kb = [[Btn("🔎 Найти студента", "ad:hwfind")],
              [Btn(f"🚫 Ограниченные студенты · {stats['blocked_students']}", "ad:hwblocked:0")],
              nav("ad:menu")]
        return Out(screen=Screen("\n".join(lines), kb))

    # ---- рейтинг преподавателей: единая точка управления ----
    if act == "rt":
        if not _need(ctx, "teachers"):
            return _deny()
        sort = arg if arg in ("name", "rating") else "rating"
        page = int(arg2) if arg2.isdigit() else (int(arg) if arg.isdigit() else 0)
        return Out(screen=await _admin_rating_list_screen(ctx, page, sort))
    if act == "rte":
        if not _need(ctx, "teachers"):
            return _deny()
        new = "0" if repo.flag("rating_enabled") else "1"
        await repo.set_setting("rating_enabled", new)
        await repo.audit(ctx.uid, "rating_toggle", new)
        sort = arg if arg in ("name", "rating") else "rating"
        page = int(arg2) if arg2.isdigit() else 0
        return Out(screen=await _admin_rating_list_screen(ctx, page, sort))
    if act == "rto":
        if not _need(ctx, sup=True):
            return _deny()
        new = "0" if repo.flag("rate_only_own") else "1"
        await repo.set_setting("rate_only_own", new)
        await repo.audit(ctx.uid, "setting", f"rate_only_own={new}")
        sort = arg if arg in ("name", "rating") else "rating"
        page = int(arg2) if arg2.isdigit() else 0
        return Out(screen=await _admin_rating_list_screen(ctx, page, sort))
    if act == "rtv":
        if not _need(ctx, sup=True):
            return _deny()
        sort = arg if arg in ("name", "rating") else "rating"
        page = int(arg2) if arg2.isdigit() else 0
        return Out(screen=Screen(
            f"Сколько оценок нужно для показа средней оценки преподавателя? Сейчас: {repo.int_setting('min_votes') or 5}. Введите число от 1 до 365.",
            [nav(f"ad:rt:{sort}:{page}")]),
            state="ad:rating_min_votes", state_data={"sort": sort, "page": page})
    if act == "rts":
        if not _need(ctx, "teachers"):
            return _deny()
        sort = arg if arg in ("name", "rating") else "rating"
        page = int(arg2) if arg2.isdigit() else 0
        return Out(screen=Screen("Введите фамилию или часть имени преподавателя. В поиске учитываются и скрытые преподаватели.",
                                 [nav(f"ad:rt:{sort}:{page}")]),
                   state="ad:teacher_search", state_data={"sort": sort, "page": page})
    if act == "rtc" and arg.isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        sort = arg2 if arg2 in ("name", "rating") else "rating"
        page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        return await _admin_teacher_card(ctx, int(arg), sort, page)
    if act == "rth" and arg.isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        t = await repo.get_teacher(int(arg))
        if not t:
            return Out(toast="Преподаватель не найден", alert=True)
        await repo.set_teacher_hidden(t["id"], not t["hidden"])
        await repo.audit(ctx.uid, "teacher_hide", f"{t['id']}:{not t['hidden']}")
        sort = arg2 if arg2 in ("name", "rating") else "rating"
        page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        return await _admin_teacher_card(ctx, int(arg), sort, page)
    if act == "rae" and arg.isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        page = int(arg2) if arg2.isdigit() else 0
        return await _admin_rating_entries_screen(ctx, int(arg), page)
    if act == "radc" and len(parts) >= 4 and parts[1].isdigit() and parts[2].isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        tid, uid = int(parts[1]), int(parts[2])
        page = int(parts[3]) if parts[3].isdigit() else 0
        return Out(screen=Screen(
            "Удалить оценку этого студента у преподавателя? Будут удалены его общий балл и оценки по всем критериям.",
            [[Btn("🗑 Да, удалить", f"ad:radel:{tid}:{uid}:{page}:y"),
              Btn("Отмена", f"ad:rae:{tid}:{page}")]]))
    if act == "radel" and len(parts) >= 5 and parts[1].isdigit() and parts[2].isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        tid, uid = int(parts[1]), int(parts[2])
        page = int(parts[3]) if parts[3].isdigit() else 0
        if parts[4] != "y":
            return Out(toast="Подтвердите удаление", alert=True)
        deleted = await repo.delete_teacher_rating(uid, tid)
        if deleted:
            await repo.audit(ctx.uid, "teacher_rating_delete", f"{tid}:{uid}")
        out = await _admin_rating_entries_screen(ctx, tid, page)
        out.toast = "Оценка удалена" if deleted else "Оценка уже отсутствует"
        return out
    if act == "rrv" and arg.isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        page = int(arg2) if arg2.isdigit() else 0
        return await _admin_reviews_screen(ctx, int(arg), page)
    if act == "rrp" and len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        tid, review_id = int(parts[1]), int(parts[2])
        page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        return await _admin_review_replies_screen(ctx, tid, review_id, page)
    if act == "rrdc" and len(parts) >= 4 and parts[1].isdigit() and parts[2].isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        tid, review_id = int(parts[1]), int(parts[2])
        page = int(parts[3]) if parts[3].isdigit() else 0
        return Out(screen=Screen(
            "Удалить этот отзыв вместе со всеми ответами и реакциями? Действие нельзя отменить.",
            [[Btn("🗑 Да, удалить", f"ad:rrdel:{tid}:{review_id}:{page}:y"),
              Btn("Отмена", f"ad:rrv:{tid}:{page}")]]))
    if act == "rrdel" and len(parts) >= 5 and parts[1].isdigit() and parts[2].isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        tid, review_id = int(parts[1]), int(parts[2])
        page = int(parts[3]) if parts[3].isdigit() else 0
        if parts[4] != "y":
            return Out(toast="Подтвердите удаление", alert=True)
        deleted = await repo.delete_teacher_review(review_id, tid)
        if deleted:
            await repo.audit(ctx.uid, "teacher_review_delete", f"{review_id}:{tid}")
        out = await _admin_reviews_screen(ctx, tid, page)
        out.toast = "Отзыв и связанные данные удалены" if deleted else "Отзыв уже отсутствует"
        return out
    if act == "rrpc" and len(parts) >= 5 and parts[1].isdigit() and parts[2].isdigit() and parts[3].isdigit():
        if not _need(ctx, "teachers"):
            return _deny()
        tid, review_id, reply_id = int(parts[1]), int(parts[2]), int(parts[3])
        page = int(parts[4]) if parts[4].isdigit() else 0
        return Out(screen=Screen(
            "Удалить только этот ответ на отзыв?",
            [[Btn("🗑 Да, удалить", f"ad:rrpd:{tid}:{review_id}:{reply_id}:{page}:y"),
              Btn("Отмена", f"ad:rrp:{tid}:{review_id}:{page}")]]))
    if act == "rrpd" and len(parts) >= 6 and all(parts[i].isdigit() for i in (1, 2, 3, 4)):
        if not _need(ctx, "teachers"):
            return _deny()
        tid, review_id, reply_id = int(parts[1]), int(parts[2]), int(parts[3])
        page = int(parts[4])
        if parts[5] != "y":
            return Out(toast="Подтвердите удаление", alert=True)
        deleted = await repo.delete_teacher_review_reply(reply_id, review_id, tid)
        if deleted:
            await repo.audit(ctx.uid, "teacher_review_reply_delete", f"{tid}:{review_id}:{reply_id}")
        out = await _admin_review_replies_screen(ctx, tid, review_id, page)
        out.toast = "Ответ удалён" if deleted else "Ответ уже отсутствует"
        return out
    if act == "rtr":
        return Out(toast="Общий сброс оценок отключён. Удаляйте записи по отдельности в карточке преподавателя.", alert=True)

    # ---- рассылка ----
    if act == "bc":
        if not _need(ctx, "broadcast"):
            return _deny()
        kb = [[Btn("👥 Всем пользователям", "ad:bca:all")], [Btn("🏫 Конкретной группе", "ad:bca:grp")], nav("ad:menu")]
        return Out(screen=Screen("<b>📣 Рассылка</b>\nВыберите аудиторию. Можно отправить текст или фото с подписью. После предпросмотра бот попросит подтвердить отправку.", kb), clear_state=True)
    if act == "bca":
        if not _need(ctx, "broadcast"):
            return _deny()
        if arg == "grp":
            return Out(screen=Screen("Введите название группы.", [nav("ad:bc")]), state="ad:bc_group", state_data={})
        if arg == "all":
            return Out(screen=Screen("Напишите текст рассылки одним сообщением.", [nav("ad:bc")]),
                       state="ad:bc_text", state_data={"aud": arg})
    if act == "bcp":
        if not _need(ctx, "broadcast"):
            return _deny()
        state, data = await repo.get_state(ctx.uid)
        if state != "ad:bc_text" or not data.get("media_file_id"):
            return Out(toast="Фото-черновик не найден", alert=True)
        data["text"] = ""
        data["html_text"] = ""
        data.setdefault("buttons", [])
        return await _broadcast_preview(ctx, data)
    if act == "bcb":
        if not _need(ctx, "broadcast"):
            return _deny()
        state, data = await repo.get_state(ctx.uid)
        if state != "ad:bc_confirm":
            return Out(toast="Сначала подготовьте текст рассылки", alert=True)
        buttons = list(data.get("buttons") or [])
        if arg == "url":
            if len(buttons) >= 8:
                return Out(toast="Достигнут лимит в 8 кнопок", alert=True)
            return Out(screen=Screen("Отправьте строку в формате: <code>Название кнопки | https://ссылка</code>"),
                       state="ad:bc_button", state_data=data)
        if arg not in ("support", "rating"):
            return Out(toast="Неизвестный тип кнопки", alert=True)
        if len(buttons) >= 8:
            return Out(toast="Достигнут лимит в 8 кнопок", alert=True)
        if any(item.get("action") == arg for item in buttons):
            return Out(toast="Такая кнопка уже добавлена", alert=True)
        buttons.append({"text": "💬 Обратиться к админу" if arg == "support" else "⭐ Рейтинг преподавателей",
                        "action": arg})
        data["buttons"] = buttons
        return await _broadcast_preview(ctx, data)

    if act == "bcy":
        if not _need(ctx, "broadcast"):
            return _deny()
        state, data = await repo.get_state(ctx.uid)
        if state != "ad:bc_confirm" or (not data.get("text") and not data.get("media_file_id")):
            return Out(toast="Черновик устарел", alert=True)
        recipients = await _recipients(ctx, data)
        if not recipients:
            return Out(screen=Screen("В выбранной аудитории пока нет доступных получателей.", [nav("ad:bc")]),
                       state="ad:bc_confirm", state_data=data)
        body = str(data.get("html_text") or fm.esc(data.get("text", "")))
        if not body and not data.get("media_file_id"):
            return Out(toast="Пустую рассылку отправить нельзя", alert=True)
        markup = _broadcast_markup(data)
        await repo.audit(ctx.uid, "broadcast", f"{data.get('aud')}:{len(recipients)}:buttons={len(data.get('buttons') or [])}")
        out = Out(screen=Screen(f"Рассылка принята в очередь: {len(recipients)} получателей. Доставка будет идти постепенно.", [nav("ad:menu")]),
                  clear_state=True)
        if data.get("media_file_id"):
            caption = body if body.strip() else "Сообщение от администрации"
            out.notify_media = [(uid, data["media_file_id"], data.get("media_type", "photo"), caption, markup)
                                for uid in recipients]
        else:
            out.notify = [(uid, Screen(body, markup, html_content=True)) for uid in recipients]
        return out

    # ---- редактор текстов интерфейса ----
    if act == "uitext":
        if not _need(ctx, sup=True): return _deny()
        keys = {"welcome_text": "Приветствие", "unknown_text": "Подсказка при непонимании", "hw_intro_text": "Подсказка заданий"}
        kb = [[Btn(label, f"ad:utkey:{key}")] for key, label in keys.items()]
        kb.append(nav("ad:set"))
        return Out(screen=Screen("<b>Редактор текстов интерфейса</b>\nВыберите текст. Пустое значение сбрасывает его к стандартному.", kb))
    if act == "utkey" and arg in ("welcome_text", "unknown_text", "hw_intro_text"):
        if not _need(ctx, sup=True): return _deny()
        return Out(screen=Screen("Отправьте новый текст (до 1000 символов). Для сброса отправьте дефис -.", [nav("ad:uitext")]), state="ad:uitext_val", state_data={"key": arg})

    # ---- настройки ----
    if act == "set":
        if not _need(ctx, sup=True):
            return _deny()
        return Out(screen=_settings_screen(ctx))
    if act == "status":
        return Out(screen=await status_screen(ctx))
    if act == "switches":
        if not _need(ctx, sup=True):
            return _deny()
        return Out(screen=_switches_screen(ctx))
    if act == "ui" and arg in UI_SWITCHES:
        if not _need(ctx, sup=True):
            return _deny()
        new = "0" if repo.flag(arg) else "1"
        await repo.set_setting(arg, new)
        await repo.audit(ctx.uid, "setting", f"{arg}={new}")
        ui_flags.apply(repo)
        return Out(screen=_switches_screen(ctx), toast=f"{UI_SWITCHES[arg][0]}: {'вкл' if new == '1' else 'выкл'}")
    if act == "st" and arg in BOOL_SETTINGS:
        if not _need(ctx, sup=True):
            return _deny()
        new = "0" if repo.flag(arg) else "1"
        await repo.set_setting(arg, new)
        await repo.audit(ctx.uid, "setting", f"{arg}={new}")
        return Out(screen=_settings_screen(ctx))
    if act == "sv" and arg in INT_SETTINGS:
        if not _need(ctx, sup=True):
            return _deny()
        return Out(screen=Screen(f"{INT_SETTINGS[arg]}.\nСейчас: {repo.setting(arg)}. Введите число от 1 до 365.",
                                 [nav("ad:set")]), state="ad:set_val", state_data={"key": arg})
    if act == "aud":
        if not _need(ctx, sup=True):
            return _deny()
        flt = arg if arg in AUDIT_FILTERS else "all"
        rows = await repo.list_audit(20, AUDIT_FILTERS[flt][1])
        lines = [f"<b>Журнал действий</b> · {AUDIT_FILTERS[flt][0].lower()}"]
        if not rows:
            lines.append("Записей нет.")
        for r in rows:
            when = datetime.fromtimestamp(int(r["ts"]), tu.tz()).strftime("%d.%m %H:%M")
            lines.append(f"{when} · {r['actor']} · {fm.esc(r['action'])} {fm.esc(r['details'])}")
        chips = [Btn(("✓ " if key == flt else "") + label, f"ad:aud:{key}") for key, (label, _) in AUDIT_FILTERS.items()]
        kb = [chips[i:i + 3] for i in range(0, len(chips), 3)] + [nav("ad:tools")]
        return Out(screen=Screen("\n".join(lines)[:3900], kb))

    # ---- бэкап и экспорт ----
    if act == "bk":
        if not _need(ctx, sup=True):
            return _deny()
        kb = [[Btn("💾 Сделать бэкап сейчас", "ad:bkn")], [Btn("♻️ Восстановить из файла", "ad:bkr")], nav("ad:menu")]
        return Out(screen=Screen("<b>Резервные копии</b>\nБот присылает файл один раз при первом запуске и дальше сам заменяет его в этом же сообщении (раз в сутки и примерно раз в час после изменений) — чат не засоряется. Предыдущие версии хранятся на сервере в папке бэкапов.", kb))
    if act == "bkn":
        if not _need(ctx, sup=True):
            return _deny()
        name, blob = await bk.make_backup(repo)
        await repo.audit(ctx.uid, "backup_manual", name)
        return Out(file=(name, blob, "Резервная копия базы бота"), toast="Бэкап отправлен")
    if act == "bkr":
        if not _need(ctx, sup=True):
            return _deny()
        return Out(screen=Screen("Пришлите файл бэкапа (.json.gz). ⚠️ Восстановление заменит ВСЕ текущие данные.",
                                 [nav("ad:bk")]), state="ad:restore", state_data={})
    if act == "bky":
        if not _need(ctx, sup=True):
            return _deny()
        dump = _RESTORE.pop(ctx.uid, None)
        if not dump:
            return Out(toast="Файл устарел, загрузите заново", alert=True)
        # Страховка: снимок текущей базы до замены. Если файл окажется не тем,
        # можно вернуть всё как было. Без копии восстановление не запускаем.
        safety_name, safety_blob = await bk.make_backup(repo)
        safety_name = safety_name.replace(".json.gz", "-before-restore.json.gz")
        saved = await _keep_safety_copy(ctx, safety_name, safety_blob)
        if not saved:
            _RESTORE[ctx.uid] = dump
            return Out(screen=Screen("Не удалось сохранить страховочную копию текущей базы, поэтому восстановление "
                                     "не запускал. Данные не изменены.", [nav("ad:bk")]), clear_state=True)
        try:
            counts = await repo.restore(dump)
        except Exception as e:  # откат транзакции уже произошёл, данные не тронуты
            return Out(screen=Screen(f"Не удалось восстановить: {fm.esc(str(e)[:200])}\nТекущие данные не изменены.",
                                     [nav("ad:bk")]), clear_state=True)
        await repo.audit(ctx.uid, "restore", f"{sum(counts.values())}; страховка {safety_name}")
        return Out(screen=Screen(f"Восстановлено записей: {sum(counts.values())} ✅\n"
                                 f"Копия базы до восстановления: <code>{fm.esc(safety_name)}</code> — "
                                 "файл выше и на сервере.", [nav("ad:bk")]), clear_state=True)
    if act == "ex":
        if not _need(ctx, sup=True):
            return _deny()
        if arg in ("users", "homework"):
            name, blob = await ex.export_xlsx(repo, arg)
            await repo.audit(ctx.uid, "export", arg)
            return Out(file=(name, blob, "Выгрузка данных"), toast="Файл отправлен")
        kb = [[Btn("👥 Пользователи", "ad:ex:users")],
              [Btn("📝 Задания", "ad:ex:homework")], nav("ad:menu")]
        return Out(screen=Screen("<b>Экспорт в Excel</b>\nФайл придёт сообщением и не хранится на сервере.", kb))

    # ---- админы ----
    if act == "adm":
        if not _need(ctx, sup=True):
            return _deny()
        if arg.isdigit():
            return await _admin_card(ctx, int(arg))
        admins = await repo.users_with_role("admin")
        kb = [[Btn(_user_label(a), f"ad:adm:{a['id']}")] for a in admins[:10]]
        kb.append([Btn("➕ Добавить админа", "ad:adma")])
        kb.append(nav("ad:menu"))
        return Out(screen=Screen(f"<b>Администраторы: {len(admins)}</b>", kb))
    if act == "adma":
        if not _need(ctx, sup=True):
            return _deny()
        return Out(screen=Screen("Введите @username или Telegram ID (человек должен уже запускать бота).", [nav("ad:adm")]),
                   state="ad:admin_add", state_data={})
    if act == "admp" and arg.isdigit() and arg2 in ALL_PERMS:
        if not _need(ctx, sup=True):
            return _deny()
        u = await repo.get_user(int(arg))
        if not u or u["role"] != "admin":
            return _deny()
        perms = {p for p in (u["admin_perms"] or "").split(",") if p}
        perms ^= {arg2}
        await repo.update_user(u["id"], admin_perms=",".join(p for p in ALL_PERMS if p in perms))
        await repo.audit(ctx.uid, "admin_perm", f"{arg}:{arg2}")
        return await _admin_card(ctx, int(arg))
    if act == "admd" and arg.isdigit():
        if not _need(ctx, sup=True):
            return _deny()
        u = await repo.get_user(int(arg))
        if not u or u["role"] != "admin":
            return _deny()
        await repo.update_user(u["id"], role="student", admin_perms="")
        await repo.audit(ctx.uid, "admin_remove", arg)
        out = Out(screen=Screen("Админ снят ✅", [nav("ad:adm")]))
        out.notify = [(u["id"], Screen("Права администратора сняты."))]
        return out

    # ---- словари ----
    if act == "dict":
        if not _need(ctx, "users"):
            return _deny()
        kb = [[Btn("🚫 Заглушка ФИО", "ad:sw:stub"), Btn("🤬 Запрещённая основа", "ad:sw:bad")],
              [Btn("📋 Стоп-лист", "ad:swl")], [Btn("🔤 Синонимы предметов", "ad:al")], nav("ad:menu")]
        return Out(screen=Screen("<b>Словари</b>\nСтоп-листы проверки ФИО и синонимы предметов для вопросов текстом.", kb))
    if act == "sw" and arg in ("stub", "bad"):
        if not _need(ctx, "users"):
            return _deny()
        what = "слово-заглушку (его нельзя использовать в ФИО)" if arg == "stub" else "запрещённую основу слова"
        return Out(screen=Screen(f"Введите {what}.", [nav("ad:dict")]), state="ad:sw_add", state_data={"kind": arg})
    if act == "swl":
        if not _need(ctx, "users"):
            return _deny()
        rows = await repo.list_stopwords()
        kb = [[Btn(f"🗑 {r['word'][:20]} ({r['kind']})", f"ad:swd:{i}")] for i, r in enumerate(rows[:15])]
        kb.append(nav("ad:dict"))
        return Out(screen=Screen("<b>Ваш стоп-лист</b> (встроенные списки не показаны)" + ("" if rows else "\nПусто."), kb))
    if act == "swd" and arg.isdigit():
        if not _need(ctx, "users"):
            return _deny()
        rows = await repo.list_stopwords()
        if int(arg) < len(rows):
            await repo.del_stopword(rows[int(arg)]["word"])
        return await on_cb(ctx, ["swl"])
    if act == "al":
        if not _need(ctx, "users"):
            return _deny()
        rows = await repo.list_aliases()
        kb = [[Btn(f"🗑 {r['alias'][:16]} → {r['subject'][:16]}", f"ad:ald:{i}")] for i, r in enumerate(rows[:15])]
        kb.append([Btn("➕ Добавить синоним", "ad:ala")])
        kb.append(nav("ad:dict"))
        return Out(screen=Screen("<b>Синонимы предметов</b>" + ("" if rows else "\nПока нет."), kb))
    if act == "ala":
        if not _need(ctx, "users"):
            return _deny()
        return Out(screen=Screen("Введите синоним и предмет через «=», например: <code>матеша = Математика</code>",
                                 [nav("ad:al")]), state="ad:alias_add", state_data={})
    if act == "ald" and arg.isdigit():
        if not _need(ctx, "users"):
            return _deny()
        rows = await repo.list_aliases()
        if int(arg) < len(rows):
            await repo.del_alias(rows[int(arg)]["alias"])
        return await on_cb(ctx, ["al"])
    return Out(toast="Неизвестное действие")


def _settings_screen(ctx: Ctx) -> Screen:
    kb: Kb = []
    for key, label in BOOL_SETTINGS.items():
        kb.append([Btn(f"{'✅' if ctx.repo.flag(key) else '⬜'} {label}", f"ad:st:{key}")])
    for key, label in INT_SETTINGS.items():
        if key == "min_votes":
            continue
        kb.append([Btn(f"{label}: {ctx.repo.setting(key)}", f"ad:sv:{key}")])
    kb.append([Btn("📝 Редактор текстов интерфейса", "ad:uitext")])
    kb.append(nav("ad:menu"))
    return Screen("<b>Настройки</b>\nИзменения применяются сразу, перезапуск не нужен.", kb)


async def _admin_card(ctx: Ctx, uid: int) -> Out:
    u = await ctx.repo.get_user(uid)
    if not u or u["role"] != "admin":
        return Out(toast="Не найден", alert=True)
    perms = {p for p in (u["admin_perms"] or "").split(",") if p}
    kb: Kb = [[Btn(f"{'✅' if p in perms else '⬜'} {PERM_LABELS[p]}", f"ad:admp:{uid}:{p}")] for p in ALL_PERMS]
    kb.append([Btn("🗑 Снять с должности", f"ad:admd:{uid}")])
    kb.append(nav("ad:adm"))
    return Out(screen=Screen(f"<b>{fm.esc(u.get('fio') or u.get('tg_name') or str(uid))}</b> · {uid}\n"
                             "Отметьте, что разрешено этому админу. Экспорт, бэкапы, настройки и управление "
                             "админами всегда только у вас.", kb))


def _broadcast_markup(data: dict) -> Kb | None:
    rows: Kb = []
    for item in data.get("buttons", [])[:8]:
        label = str(item.get("text") or "")[:32]
        if item.get("url"):
            rows.append([Btn(label, url=str(item["url"]))])
        elif item.get("action") == "support":
            rows.append([Btn(label, "bc:support")])
        elif item.get("action") == "rating":
            rows.append([Btn(label, "bc:rating")])
    return rows or None


async def _broadcast_preview(ctx: Ctx, data: dict) -> Out:
    count = len(await _recipients(ctx, data))
    body = str(data.get("html_text") or fm.esc(data.get("text", "")))
    if not body and not data.get("media_file_id"):
        body = "<i>Сообщение без текста</i>"
    media = "📷 Вложение будет отправлено вместе с подписью.\n\n" if data.get("media_file_id") else ""
    buttons = _broadcast_markup(data) or []
    buttons.extend([
        [Btn("➕ Добавить URL-кнопку", "ad:bcb:url")],
        [Btn("💬 Кнопка поддержки", "ad:bcb:support"), Btn("⭐ Кнопка рейтинга", "ad:bcb:rating")],
        [Btn(f"✅ Отправить ({count})", "ad:bcy"), Btn("❌ Отмена", "ad:bc")],
    ])
    shown_body = ("📷 Фото и подпись будут отправлены одним сообщением; ниже — клавиатура получателей."
                  if data.get("media_file_id") else body)
    if data.get("aud") == "grp":
        group = await ctx.repo.get_group(int(data.get("gid") or 0))
        audience = f"Группа: {fm.esc(group['name'])}" if group else "Группа не найдена"
    else:
        audience = "Аудитория: все пользователи"
    preview = (f"<b>👁 Предпросмотр рассылки</b>\n{audience}\nПолучателей: {count}\n"
               f"{media}<i>Ниже показано сообщение в том же HTML-формате и с теми же кнопками, "
               f"которые получат пользователи.</i>\n\n{shown_body}")
    if data.get("buttons"):
        labels = "\n".join(f"• {fm.esc(str(item.get('text') or '')[:32])}" for item in data["buttons"][:8])
        preview += f"\n\n<b>Кнопки для получателей · {len(data['buttons'])}/8</b>\n{labels}"
    out = Out(screen=Screen(preview, buttons, html_content=True), state="ad:bc_confirm", state_data=data)
    if data.get("media_file_id"):
        caption = body if body else None
        out.media = (data["media_file_id"], data.get("media_type", "photo"), caption)
    return out


async def _recipients(ctx: Ctx, data: dict) -> list[int]:
    repo = ctx.repo
    aud = data.get("aud")
    if aud == "all":
        rows = await repo.db.fetchall("SELECT id FROM users WHERE banned = 0 AND bot_blocked = 0")
    else:
        rows = await repo.db.fetchall(
            "SELECT id FROM users WHERE group_id = ? AND banned = 0 AND bot_blocked = 0", data.get("gid"))
    return [r["id"] for r in rows]


# ---------------- ввод текста ----------------
async def on_text(ctx: Ctx, state: str, data: dict, text: str, *, html_text: str | None = None) -> Out:
    if not ctx.is_admin:
        return _deny()
    repo = ctx.repo
    if state.startswith(("ad:ps_", "ad:pt_")):
        return await persistent_schedule.on_text(ctx, state, data, text)
    if state == "ad:hw_user_search" and ctx.can("homework"):
        u = await _resolve_user(ctx, text)
        if not u or u.get("role") != "student":
            return Out(screen=Screen("Студента не нашёл. Проверьте @username, Telegram ID или ФИО.", [nav("ad:hw")]),
                       state=state, state_data=data)
        out = await user_card(ctx, int(u["id"]))
        out.clear_state = True
        return out
    if state == "ad:group_search":
        query = text.strip()[:80]
        if len(query) < 2:
            return Out(screen=Screen("Введите хотя бы 2 символа для поиска.", [nav("ad:groups")]),
                       state=state, state_data=data)
        return Out(screen=await _groups_screen(ctx, 0, query), clear_state=True)
    if state == "ad:uitext" and ctx.is_super:
        key = str(data.get("key") or "")
        allowed = {"interface_main_text", "sponsor_button_title", "sponsor_button_url", "unknown_text", "welcome_text"}
        if key not in allowed:
            return Out(screen=Screen("Элемент не найден.", [nav("ad:uitext")]), clear_state=True)
        value = "" if text.strip() == "-" else text.strip()
        if key == "sponsor_button_url" and value and not (value.startswith("https://") or value.startswith("http://") or value.startswith("tg://")):
            return Out(screen=Screen("Ссылка должна начинаться с https://, http:// или tg://", [nav("ad:uitext")]), state=state, state_data=data)
        if len(value) > 3500:
            return Out(screen=Screen("Слишком длинный текст (максимум 3500 символов)."), state=state, state_data=data)
        await repo.set_setting(key, value)
        await repo.audit(ctx.uid, "interface_text_edit", key)
        return Out(screen=Screen("✅ Текст сохранён.", [nav("ad:uitext")]), clear_state=True)
    if state == "ad:msg_reply":
        try:
            uid = int(data.get("uid"))
        except (TypeError, ValueError):
            return Out(screen=Screen("Диалог устарел. Откройте его снова.", [nav("ad:msg:0")]), clear_state=True)
        if not await repo.get_user(uid):
            return Out(screen=Screen("Пользователь не найден.", [nav("ad:msg:0")]), clear_state=True)
        ticket_id = int(data.get("ticket_id") or 0)
        if not ticket_id:
            ticket = await repo.db.fetchone("SELECT id FROM support_tickets WHERE user_id = ? ORDER BY id DESC LIMIT 1", uid)
            if not ticket:
                ticket_id = await repo.db.insert("INSERT INTO support_tickets (user_id, created_at, status) VALUES (?, ?, 'open')", uid, tu.now_ts())
            else:
                ticket_id = int(ticket["id"])
        await repo.db.execute(
            "INSERT INTO support_messages (user_id, sender_role, text, created_at, seen, ticket_id) VALUES (?, 'admin', ?, ?, 1, ?)",
            uid, text[:3000], tu.now_ts(), ticket_id)
        out = Out(screen=Screen("✅ Ответ сохранён и отправлен пользователю. Сообщение в личном чате удалится через час, история останется в обращении.", [nav(f"ad:msgread:{uid}")]), clear_state=True)
        out.notify_timed = [(uid, Screen(f"💬 <b>Ответ администратора · обращение №{ticket_id}</b>\n\n{fm.esc(text[:3000])}\n\nИстория переписки доступна в кнопке «📨 Написать админу»."), 3600)]
        return out
    if state == "ad:user_search" and ctx.can("users"):
        u = await _resolve_user(ctx, text)
        if not u:
            return Out(screen=Screen("Не нашёл. Введите @username, ID или часть ФИО.", [nav("ad:menu")]),
                       state="ad:user_search", state_data={})
        out = await user_card(ctx, u["id"])
        out.clear_state = True
        return out
    if state == "ad:group_add" and ctx.can("schedule"):
        names = [n.strip() for n in text.replace("\n", ",").split(",") if n.strip()][:50]
        done = []
        for n in names:
            try:
                g = await repo.get_or_create_group(n)
                done.append(g["name"])
            except ValueError:
                continue
        await repo.audit(ctx.uid, "groups_add", ",".join(done)[:200])
        return Out(screen=Screen("Группы добавлены: " + (fm.esc(", ".join(done)) or "ничего"), [nav("ad:sch")]), clear_state=True)
    if state == "ad:parity" and ctx.can("schedule"):
        if text.strip() == "-":
            await repo.set_setting("parity_anchor", "")
            return Out(screen=Screen("Чётность недель отключена.", [nav("ad:sch")]), clear_state=True)
        d = importer.parse_day(text.strip())
        if not d:
            return Out(screen=Screen("Не понял дату. Формат: ДД.ММ.ГГГГ", [nav("ad:sch")]), state="ad:parity", state_data={})
        await repo.set_setting("parity_anchor", d)
        await repo.audit(ctx.uid, "parity_anchor", d)
        return Out(screen=Screen(f"Готово: неделя с {d} нечётная.", [nav("ad:sch")]), clear_state=True)
    if state == "ad:rating_min_votes" and ctx.is_super:
        value = text.strip()
        if not value.isdigit() or not 1 <= int(value) <= 365:
            return Out(screen=Screen("Введите целое число от 1 до 365.", [nav("ad:rt")]),
                       state=state, state_data=data)
        await repo.set_setting("min_votes", str(int(value)))
        await repo.audit(ctx.uid, "setting", f"min_votes={int(value)}")
        sort = data.get("sort", "rating") if data.get("sort") in ("name", "rating") else "rating"
        page = int(data.get("page", 0) or 0)
        return Out(screen=await _admin_rating_list_screen(ctx, page, sort), clear_state=True)
    if state == "ad:teacher_search" and ctx.can("teachers"):
        sort = data.get("sort", "rating") if data.get("sort") in ("name", "rating") else "rating"
        page = int(data.get("page", 0) or 0)
        found, total = await repo.admin_teacher_list(0, 30, text, sort)
        if not found:
            return Out(screen=Screen("Не нашёл преподавателей. Попробуйте другую фамилию.", [nav(f"ad:rt:{sort}:{page}")]),
                       state="ad:teacher_search", state_data=data)
        kb = []
        for t in found:
            rating = f"⭐ {t['avg']:.1f}" if t["avg"] is not None else "нет оценок"
            status = "🙈 " if t["hidden"] else ""
            kb.append([Btn(f"{status}{t['name'][:24]} · {rating}",
                           f"ad:rtc:{t['id']}:{sort}:{page}")])
        kb.append(nav(f"ad:rt:{sort}:{page}"))
        return Out(screen=Screen(f"Найдено преподавателей: {total}. Выберите нужного:", kb), clear_state=True)
    if state == "ad:bc_group" and ctx.can("broadcast"):
        groups = await repo.search_groups(text, 1)
        if not groups:
            return Out(screen=Screen("Группа не найдена.", [nav("ad:bc")]), state="ad:bc_group", state_data={})
        return Out(screen=Screen(f"Группа {fm.esc(groups[0]['name'])}. Напишите текст рассылки."),
                   state="ad:bc_text", state_data={"aud": "grp", "gid": groups[0]["id"], "buttons": []})
    if state == "ad:bc_button" and ctx.can("broadcast"):
        parts = text.split("|", 1)
        if len(parts) != 2:
            return Out(screen=Screen("Формат: <code>Название кнопки | https://ссылка</code>"), state=state, state_data=data)
        label, url = parts[0].strip(), parts[1].strip()
        if not label or len(label) > 32 or not url.startswith(("https://", "http://", "tg://")):
            return Out(screen=Screen("Название — 1–32 символа, ссылка должна начинаться с https://, http:// или tg://."),
                       state=state, state_data=data)
        buttons = list(data.get("buttons") or [])
        if len(buttons) >= 8:
            return Out(screen=Screen("Максимум 8 кнопок."), state="ad:bc_confirm", state_data=data)
        buttons.append({"text": label, "url": url})
        data["buttons"] = buttons
        return await _broadcast_preview(ctx, data)
    if state == "ad:bc_text" and ctx.can("broadcast"):
        limit = 900 if data.get("media_file_id") else 3000
        if len(text) > limit:
            return Out(screen=Screen(f"Слишком длинно (максимум {limit} символов для выбранного формата)."),
                       state="ad:bc_text", state_data=data)
        new = dict(data, text=text, html_text=(html_text or fm.esc(text)))
        new.setdefault("buttons", [])
        return await _broadcast_preview(ctx, new)
    if state == "ad:uitext_val" and ctx.is_super:
        key = data.get("key")
        if key not in ("welcome_text", "unknown_text", "hw_intro_text"):
            return Out(screen=Screen("Ключ текста устарел.", [nav("ad:uitext")]), clear_state=True)
        value = "" if text.strip() == "-" else text.strip()
        if len(value) > 1000:
            return Out(screen=Screen("Максимум 1000 символов."), state=state, state_data=data)
        await repo.set_setting(key, value)
        await repo.audit(ctx.uid, "ui_text", key)
        return Out(screen=Screen("Текст сохранён.", [nav("ad:uitext")]), clear_state=True)
    if state == "ad:set_val" and ctx.is_super:
        key = data.get("key")
        if key not in INT_SETTINGS or not text.strip().isdigit() or not 1 <= int(text.strip()) <= 365:
            return Out(screen=Screen("Нужно число от 1 до 365.", [nav("ad:set")]), state="ad:set_val", state_data=data)
        await repo.set_setting(key, str(int(text.strip())))
        await repo.audit(ctx.uid, "setting", f"{key}={text.strip()}")
        return Out(screen=_settings_screen(ctx), clear_state=True)
    if state == "ad:admin_add" and ctx.is_super:
        u = await repo.find_user(text)
        if u is None and text.strip().isdigit():
            u = await repo.ensure_user(int(text.strip()))
        if not u or u["id"] == ctx.cfg.superadmin_id:
            return Out(screen=Screen("Пользователь не найден. Он должен хотя бы раз запустить бота.", [nav("ad:adm")]),
                       state="ad:admin_add", state_data={})
        await repo.update_user(u["id"], role="admin", admin_perms=",".join(DEFAULT_ADMIN_PERMS))
        await repo.audit(ctx.uid, "admin_add", str(u["id"]))
        out = await _admin_card(ctx, u["id"])
        out.clear_state = True
        out.notify = [(u["id"], Screen("Вам выданы права администратора бота. Команда /admin открывает панель."))]
        return out
    if state == "ad:sw_add" and ctx.can("users"):
        word = text.strip().lower()
        if not 2 <= len(word) <= 30 or " " in word:
            return Out(screen=Screen("Нужно одно слово от 2 до 30 букв.", [nav("ad:dict")]), state="ad:sw_add", state_data=data)
        await repo.add_stopword(word, data.get("kind", "stub"))
        await repo.audit(ctx.uid, "stopword_add", word)
        return Out(screen=Screen("Добавлено ✅", [nav("ad:dict")]), clear_state=True)
    if state == "ad:alias_add" and ctx.can("users"):
        if "=" not in text:
            return Out(screen=Screen("Формат: <code>матеша = Математика</code>", [nav("ad:al")]), state="ad:alias_add", state_data={})
        alias, subject = (x.strip() for x in text.split("=", 1))
        if not alias or not subject or len(alias) > 40 or len(subject) > 80:
            return Out(screen=Screen("Проверьте формат: синоним = предмет.", [nav("ad:al")]), state="ad:alias_add", state_data={})
        await repo.add_alias(alias, subject)
        return Out(screen=Screen("Синоним добавлен ✅", [nav("ad:al")]), clear_state=True)
    return Out(screen=await menu_screen(ctx), clear_state=True)


# ---------------- файлы ----------------
async def on_document(ctx: Ctx, state: str, filename: str, data: bytes) -> Out:
    if not ctx.is_admin:
        return _deny()
    repo = ctx.repo
    if state == "ad:session_import" and ctx.can("schedule"):
        from app.providers import session_importer
        if len(data) > SESSION_FILE_MAX_BYTES:
            return Out(screen=Screen("Файл больше 15 МБ. Сожмите скан или пришлите XLSX/DOCX.", [nav("ad:sch")]),
                       state=state, state_data={})
        try:
            # Разбор и особенно OCR — тяжёлая синхронная работа. В отдельном потоке бот
            # продолжает отвечать остальным, пока админ ждёт результат.
            events, errors, digest = await asyncio.wait_for(
                asyncio.to_thread(session_importer.parse_file, filename, data), SESSION_PARSE_TIMEOUT_SEC)
        except asyncio.TimeoutError:
            return Out(screen=Screen("Файл разбирается слишком долго (больше 3 минут). Попробуйте скан почётче, "
                                     "меньше страниц или XLSX/DOCX.", [nav("ad:sch")]), state=state, state_data={})
        except Exception as e:
            return Out(screen=Screen(f"Не удалось распознать файл: {fm.esc(str(e)[:250])}", [nav("ad:sch")]),
                       state=state, state_data={})
        if errors or not events:
            detail = "\n".join(fm.esc(x) for x in errors[:10]) or "События не найдены."
            return Out(screen=Screen("<b>Не удалось подготовить безопасный импорт.</b>\n" + detail +
                                     "\n\nНичего не опубликовано. Проверьте заголовки и качество скана.", [nav("ad:sch")]),
                       state=state, state_data={})
        if len(events) > 500:
            return Out(screen=Screen("В одном файле допускается не более 500 событий. Разделите документ и загрузите частями.", [nav("ad:sch")]),
                       state=state, state_data={})
        groups = sorted({x["group"] for x in events})
        preview = ["<b>🔎 Проверьте распознанную сессию</b>",
                   f"Файл: {fm.esc(filename[:80])}",
                   f"Событий: <b>{len(events)}</b> · групп: <b>{len(groups)}</b>",
                   "Группы: " + fm.esc(", ".join(groups[:25])),
                   "", "<b>Первые события:</b>"]
        for item in events[:12]:
            d = tu.parse_iso(item["day"])
            when = tu.fmt_date(d)
            clock = f" · {item['start']}" if item.get("start") else " · время не указано"
            preview.append(f"• {fm.esc(item['group'])} · {when}{clock} · {fm.esc(item['subject'][:80])}")
        if len(events) > 12:
            preview.append(f"…и ещё {len(events) - 12}")
        preview.append("\nПроверьте особенно даты и соответствие групп. Только подтверждённые данные попадут студентам.")
        return Out(screen=Screen("\n".join(preview),
                                 [[Btn("✅ Подтвердить импорт", "ad:sessok")],
                                  [Btn("❌ Отменить", "ad:sesscancel")]]),
                   state="ad:session_preview",
                   state_data={"events": events, "digest": digest, "filename": filename[:100]})
    if state == "ad:import" and ctx.can("schedule"):
        try:
            recs, errors = importer.parse_file(filename, data)
        except Exception as e:
            return Out(screen=Screen(f"Не удалось прочитать файл: {fm.esc(str(e)[:200])}", [nav("ad:sch")]),
                       state="ad:import", state_data={})
        if errors:
            return Out(screen=Screen("<b>В файле есть ошибки, ничего не загружено:</b>\n" + "\n".join(
                fm.esc(e) for e in errors[:10]) + "\n\nИсправьте и пришлите файл снова.", [nav("ad:sch")]),
                       state="ad:import", state_data={})
        sync = ctx.services.get("sync")
        if sync is None:
            return Out(toast="Сервис недоступен", alert=True)
        await sync.apply_import(recs)
        groups = len({r.group for r in recs})
        await repo.audit(ctx.uid, "import", f"{filename}:{len(recs)}")
        return Out(screen=Screen(f"Загружено занятий: {len(recs)} · групп: {groups} ✅\nОни помечены ✏️ и не "
                                 "перезаписываются автосинхронизацией.", [nav("ad:sch")]), clear_state=True)
    if state == "ad:dir_import" and ctx.can("schedule"):
        from app.providers import directory as dirp

        try:
            staff, units, errors = dirp.parse_directory_file(filename, data)
        except Exception as e:
            return Out(screen=Screen(f"Не удалось прочитать файл: {fm.esc(str(e)[:200])}", [nav("ad:dir")]),
                       state="ad:dir_import", state_data={})
        if errors or not staff:
            return Out(screen=Screen("<b>Ничего не загружено.</b>\n" + "\n".join(fm.esc(e) for e in errors[:10]) +
                                     "\nИсправьте файл и пришлите снова.", [nav("ad:dir")]),
                       state="ad:dir_import", state_data={})
        svc = ctx.services.get("directory")
        if svc is None:
            return Out(toast="Сервис недоступен", alert=True)
        msg = await svc.apply_file(staff, units)
        await repo.audit(ctx.uid, "dir_import", filename[:80])
        return Out(screen=Screen("Справочник загружен ✅\n" + fm.esc(msg), [nav("ad:dir")]), clear_state=True)
    if state == "ad:restore" and ctx.is_super:
        try:
            dump = bk.parse_backup(data)
        except ValueError as e:
            return Out(screen=Screen(fm.esc(str(e)), [nav("ad:bk")]), state="ad:restore", state_data={})
        _RESTORE[ctx.uid] = dump
        when = datetime.fromtimestamp(int(dump.get("created", 0)), tu.tz()).strftime("%d.%m.%Y %H:%M")
        lines, shrinks = bk.diff_lines(await repo.table_counts(), bk.file_counts(dump))
        text = [f"<b>Бэкап от {when}</b>", "Сейчас → в файле:", *lines, ""]
        if shrinks:
            text.append("🔻 <b>Данных станет заметно меньше.</b> Убедитесь, что это нужный файл.")
        text.append("Перед заменой бот сохранит копию текущей базы и пришлёт её вам. Продолжить?")
        kb = [[Btn("⚠️ Да, заменить все данные", "ad:bky")], [Btn("Отмена", "ad:bk")]]
        return Out(screen=Screen("\n".join(text), kb), state="ad:restore_confirm", state_data={})
    return Out(toast="Сейчас файл не нужен", alert=True)
