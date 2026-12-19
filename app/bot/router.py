"""Маршрутизация: превращает нажатия, тексты и команды в результат Out. Не зависит от aiogram."""
from __future__ import annotations

import re
from datetime import date, timedelta

from app.bot import logic_admin, logic_dean_offices, logic_hw, logic_physical_education, logic_schedule as ls, logic_teacher, logic_teachers, logic_user
from app.bot.core import Btn, Ctx, Out, Screen, home_btn
from app.db.repo import canonical_group_name
from app.services import format as fm
from app.services.nlu import Intent, detect_intent, parse_hw_phrase, parse_when

UNKNOWN_HINT = ("Не понял вопрос 🤔\n"
                "Спросите, например: «какие пары завтра?», «где первая пара?», «когда физика?» "
                "— или нажмите кнопку ниже.")

# состояния, в которых бот ждёт нажатия кнопки, а не текста
BUTTON_STATES = {"hw:pick", "hw:confirm", "reg:fio_confirm", "ad:bc_confirm", "ad:restore_confirm", "hd:bc_confirm", "p:confirm"}


def _parse_group_pair_query(text: str, today: date) -> tuple[str, int, date] | None:
    """Разбирает «ИС-11 пара 2 завтра» в явный запрос пары другой группы."""
    match = re.match(
        r"^(?:расписание\s+(?:группы\s+)?)?([A-Za-zА-Яа-яЁё]{1,4}[- ]?\d{2}(?:[. -]?\d)?)"
        r"\s+(?:пара|пары)\s*№?\s*(\d{1,2})(?:\s+(.+))?$",
        (text or "").strip(), flags=re.I,
    )
    if not match:
        return None
    group = canonical_group_name(match.group(1))
    if not group:
        return None
    number = int(match.group(2))
    if number < 1 or number > 12:
        return None
    day, _ = parse_when(match.group(3) or "", today)
    return group, number, day or today


def _banned(ctx: Ctx) -> Out:
    return Out(screen=Screen(
        "🚫 <b>Ваш аккаунт ограничен.</b>\n\nВы не можете оставлять отзывы и добавлять задания. "
        "Чтобы разобраться и запросить разблокировку, напишите в поддержку.",
        [[Btn("💬 Написать в поддержку", "me:fb")]]))


def _maintenance(ctx: Ctx) -> Out | None:
    if ctx.repo.flag("maintenance") and not ctx.is_admin:
        return Out(screen=Screen("🛠 Идут технические работы. Скоро всё заработает, попробуйте чуть позже."))
    return None


async def handle_callback(ctx: Ctx, data: str) -> Out:
    if ctx.user.get("banned") and not ctx.is_admin:
        parts = data.split(":")
        support_action = ((parts[0] == "me" and len(parts) > 1 and parts[1] in ("fb", "fbnew", "ticket", "ticketreply"))
                          or (parts[0] == "bc" and len(parts) > 1 and parts[1] == "support"))
        if not support_action:
            return _banned(ctx)
    block = _maintenance(ctx)
    if block:
        return block
    parts = data.split(":")
    if parts[0] == "bc" and len(parts) > 1 and parts[1] == "support":
        return await logic_user.on_cb_me(ctx, ["fb"])
    if not ctx.registered and not ctx.is_admin:
        # Личный кабинет преподавателя имеет собственную проверку связанного профиля.
        # Не отправляем его кнопки в студенческую регистрацию: иначе, например,
        # «Расписание на сегодня» ошибочно показывает стартовый экран поиска преподавателя.
        teacher_navigation = ctx.role == "teacher" and parts[0] == "p"
        allowed = (data.startswith("r:") or data.startswith("pe:") or data == "p:register" or data.startswith("p:choose:")
                   or teacher_navigation)
        if not allowed:
            return await logic_user.start(ctx)
    if data == "noop":
        return Out()
    head, rest = parts[0], parts[1:]
    if head == "m":
        return Out(screen=await logic_user.main_menu(ctx), clear_state=True)
    if head == "pe":
        return Out(screen=await logic_physical_education.callback(ctx, data), clear_state=True)
    if head == "p":
        return await logic_teacher.on_cb(ctx, rest)
    if head == "ad":
        return await logic_admin.on_cb(ctx, rest)
    if head == "bc" and rest and rest[0] == "rating":
        return await logic_teachers.on_cb(ctx, ["l", "m", "0"])
    if head == "r":
        return await logic_user.on_cb_register(ctx, rest)
    if head == "me":
        return await logic_user.on_cb_me(ctx, rest)
    if head == "hd":
        return Out(toast="Функции старост отключены", alert=True)
    if ctx.role == "teacher" and head in ("s", "h", "t"):
        return Out(screen=await logic_teacher.menu(ctx), clear_state=True)
    if head in ("s", "h", "t") and not ctx.registered:
        return await logic_user.start(ctx)
    if head == "s":
        act = rest[0] if rest else "d"
        other = _gid(rest[2]) if len(rest) > 2 and act in ("d", "w", "c") else None
        arg = rest[1] if len(rest) > 1 else ("today" if act == "d" else "cur")
        if act == "d":
            return Out(screen=await ls.day_screen(ctx, arg, other), clear_state=True)
        if act == "w":
            return Out(screen=await ls.week_screen(ctx, arg, other), clear_state=True)
        if act == "c":
            return Out(screen=await ls.calendar_screen(ctx, arg, other))
        if act == "n":
            return Out(screen=await ls.next_lesson_screen(ctx))
        if act == "share":
            gid = _gid(arg) or ctx.user.get("group_id")
            own = gid == ctx.user.get("group_id")
            return Out(screen=await ls.share_screen(ctx, gid, "s:w:cur" if own else f"s:w:cur:{gid}"))
        return Out(toast="Неизвестное действие")
    if head == "h":
        return await logic_hw.on_cb_hw(ctx, rest)
    if head == "t":
        return await logic_teachers.on_cb(ctx, rest)
    return Out(toast="Неизвестное действие")


def _gid(s: str) -> int | None:
    return int(s) if s.isdigit() else None


async def handle_text(ctx: Ctx, text: str, text_html: str | None = None) -> Out:
    """Текст в личном чате: ввод для текущего шага или вопрос обычными словами."""
    if ctx.user.get("banned") and not ctx.is_admin:
        state, state_data = await ctx.repo.get_state(ctx.uid)
        if state != "me:fb":
            return _banned(ctx)
    block = _maintenance(ctx)
    if block:
        return block
    if logic_physical_education.is_query(text):
        return Out(screen=await logic_physical_education.list_screen(ctx, text), clear_state=True)
    state, data = await ctx.repo.get_state(ctx.uid)
    if not ctx.registered and not ctx.is_admin:
        registration_state = bool(state and (state.startswith("reg:") or state in ("p:surname", "p:confirm")))
        if not registration_state:
            if logic_dean_offices.is_query(text):
                return Out(screen=logic_dean_offices.screen())
            await ctx.repo.clear_state(ctx.uid)
            return await logic_user.start(ctx)
    if state == "me:wg:bg":
        # Бот ждал фото для фона, а человек написал текст — значит, он уже о другом:
        # перестаём ждать фото и отвечаем на текст как обычно.
        await ctx.repo.clear_state(ctx.uid)
        state, data = None, {}
    if state:
        if state in BUTTON_STATES:
            return Out()
        prefix = state.split(":")[0]
        if prefix == "reg":
            return await logic_user.on_text_register(ctx, state, data, text)
        if prefix == "p":
            return await logic_teacher.on_text(ctx, state, data, text)
        if prefix == "me":
            return await logic_user.on_text_me(ctx, state, data, text)
        if prefix == "hw":
            return await logic_hw.on_text_hw(ctx, state, data, text)
        if prefix == "t":
            return await logic_teachers.on_text(ctx, state, data, text)
        if prefix == "ad":
            return await logic_admin.on_text(ctx, state, data, text, html_text=text_html)
    if logic_physical_education.is_query(text):
        return Out(screen=await logic_physical_education.list_screen(ctx), clear_state=True)
    if logic_dean_offices.is_query(text):
        return Out(screen=logic_dean_offices.screen())
    if ctx.role == "teacher":
        if ctx.repo.flag("ui_new_teacher") and ctx.user.get("_teacher_registered"):
            answered = await logic_teacher.answer_text(ctx, text)
            if answered is not None:
                return answered
        return Out(screen=await logic_teacher.menu(ctx), clear_state=True)
    if not ctx.registered:
        return await logic_user.start(ctx)
    explicit_pair = _parse_group_pair_query(text, ctx.today)
    if explicit_pair:
        group_code, lesson_num, lesson_day = explicit_pair
        candidates = await ctx.repo.search_groups(group_code, 10)
        exact = [row for row in candidates if canonical_group_name(row.get("name", "")) == group_code]
        if not exact:
            return Out(screen=Screen(f"Группу «{fm.esc(group_code)}» не нашёл. Проверьте код группы."))
        if len(exact) > 1:
            return Out(screen=Screen(f"Нашёл несколько вариантов группы «{fm.esc(group_code)}». Уточните полное обозначение."))
        group_row = exact[0]
        answer = await ls.answer_intent(
            ctx, Intent("day", day=lesson_day, num=lesson_num, explicit_day=True),
            int(group_row["id"]), None,
        )
        if answer is not None:
            answer.text = f"🎓 <b>Группа {fm.esc(group_row['name'])}</b>\n" + answer.text
            if answer.kb is None:
                answer.kb = [[home_btn()]]
            return Out(screen=answer)

    gid = ctx.user["group_id"]
    catalog = await ctx.repo.subject_catalog()
    phrase = parse_hw_phrase(text, catalog, ctx.today)
    if phrase:
        return await logic_hw.quick_add(ctx, phrase)
    intent = detect_intent(text, ctx.today, catalog, await ctx.repo.known_surnames())
    if intent is not None:
        answer = await ls.answer_intent(ctx, intent, gid, ctx.user.get("subgroup"))
        if answer is not None:
            if answer.kb is None:
                answer.kb = [[home_btn()]]
            return Out(screen=answer)
    # Короткая подсказка вместо всего главного меню: так ответ не превращается в простыню.
    hint = ctx.repo.setting("unknown_text") or UNKNOWN_HINT
    return Out(screen=Screen(hint, [[Btn("📅 Сегодня", "s:d:today"), Btn("Завтра", "s:d:tom")], [home_btn()]]))


async def handle_document(ctx: Ctx, filename: str, blob: bytes, file_id: str | None = None) -> Out:
    if ctx.user.get("banned") and not ctx.is_admin:
        return _banned(ctx)
    if not ctx.registered and not ctx.is_admin:
        return await logic_user.start(ctx)
    state, data = await ctx.repo.get_state(ctx.uid)
    if state == "me:wg:bg":
        from app.bot import logic_widget
        return await logic_widget.on_photo(ctx, data, blob)
    if state and state.startswith("hw:") and not ctx.verified and not ctx.is_admin:
        if ctx.user.get("fio_status") == "pending":
            prompt = Screen("ФИО уже отправлено на проверку. Раздел откроется после подтверждения.",
                            [[Btn("👤 Профиль", "me:prof")], [home_btn()]])
        else:
            prompt = Screen("Чтобы работать с заданиями, укажите ФИО и дождитесь подтверждения.",
                            [[Btn("✍️ Указать ФИО", "r:redo")], [home_btn()]])
        return Out(screen=prompt, clear_state=True)
    if state and state.startswith("ad:"):
        return await logic_admin.on_document(ctx, state, filename, blob)
    if state == "hw:replace_media" and file_id:
        hid = int(data.get("hid", 0)); hw = await ctx.repo.get_hw(hid)
        if not hw or not (hw["author_id"] == ctx.uid or logic_hw.can_moderate(ctx, hw)):
            return Out(toast="Нет прав", alert=True, clear_state=True)
        await ctx.repo.update_hw(hid, media_file_id=file_id, media_type="document", media_name=filename[:120])
        await ctx.repo.audit(ctx.uid, "hw_replace_media", str(hid))
        out = await logic_hw.view_screen(ctx, hid); out.clear_state = True; return out
    if state in ("hw:text", "hw:confirm") and file_id:
        data.update(media_file_id=file_id, media_type="document", media_name=filename[:120])
        if state == "hw:confirm":
            return Out(screen=logic_hw._preview(ctx, data), state=state, state_data=data)
        data.setdefault("text", filename)
        return Out(screen=Screen("Файл добавлен к черновику. Теперь отправьте текст задания или продолжите кнопкой.",
                                 [[Btn("❌ Отмена", "h:cancel")]]), state=state, state_data=data)
    return Out()


async def handle_photo(ctx: Ctx, file_id: str, caption: str = "", caption_html: str | None = None) -> Out:
    if ctx.user.get("banned") and not ctx.is_admin:
        return _banned(ctx)
    if not ctx.registered and not ctx.is_admin:
        return await logic_user.start(ctx)
    state, data = await ctx.repo.get_state(ctx.uid)
    if state and state.startswith("hw:") and not ctx.verified and not ctx.is_admin:
        if ctx.user.get("fio_status") == "pending":
            prompt = Screen("ФИО уже отправлено на проверку. Раздел откроется после подтверждения.",
                            [[Btn("👤 Профиль", "me:prof")], [home_btn()]])
        else:
            prompt = Screen("Чтобы работать с заданиями, укажите ФИО и дождитесь подтверждения.",
                            [[Btn("✍️ Указать ФИО", "r:redo")], [home_btn()]])
        return Out(screen=prompt, clear_state=True)
    if state == "ad:bc_text" and ctx.can("broadcast"):
        data.update(media_file_id=file_id, media_type="photo")
        if caption.strip():
            data["text"] = caption.strip()[:900]
            data["html_text"] = caption_html or fm.esc(data["text"])
            return await logic_admin._broadcast_preview(ctx, data)
        return Out(screen=Screen("📷 Фото добавлено к рассылке. Теперь отправьте текст подписи или нажмите «Отправить без текста».",
                                 [[Btn("📤 Отправить без текста", "ad:bcp"), Btn("❌ Отмена", "ad:bc")]]),
                   state="ad:bc_text", state_data=data)
    if state == "hw:replace_media":
        hid = int(data.get("hid", 0)); hw = await ctx.repo.get_hw(hid)
        if not hw or not (hw["author_id"] == ctx.uid or logic_hw.can_moderate(ctx, hw)):
            return Out(toast="Нет прав", alert=True, clear_state=True)
        await ctx.repo.update_hw(hid, media_file_id=file_id, media_type="photo", media_name="photo")
        await ctx.repo.audit(ctx.uid, "hw_replace_media", str(hid))
        out = await logic_hw.view_screen(ctx, hid); out.clear_state = True; return out
    if state not in ("hw:text", "hw:confirm"):
        return Out(screen=Screen("Чтобы прикрепить фото, сначала начните добавление задания."))
    data.update(media_file_id=file_id, media_type="photo", media_name="photo")
    if caption.strip():
        data["text"] = caption.strip()[:1000]
        return Out(screen=logic_hw._preview(ctx, data), state="hw:confirm", state_data=data)
    return Out(screen=Screen("Фото добавлено к черновику. Отправьте текст задания следующим сообщением.",
                             [[Btn("❌ Отмена", "h:cancel")]]), state=state, state_data=data)


async def handle_command(ctx: Ctx, name: str, args: str = "") -> Out | None:
    """Команды в личном чате. None - команда не распознана (для скрытых админ-команд)."""
    if ctx.user.get("banned") and not ctx.is_admin:
        return _banned(ctx)
    block = _maintenance(ctx) if name != "admin" else None
    if block:
        return block
    if name == "start":
        if logic_user.SHARED_GROUP.fullmatch(args):
            return await logic_user.open_shared(ctx, int(args[1:]))
        if args == "wa":
            from app.bot import logic_widget
            return await logic_widget.open_android(ctx) or await logic_user.start(ctx)
        if logic_user.WIDGET_LINK.fullmatch(args):
            return await logic_user.open_from_widget(ctx, args)
        if args.startswith("hw_") and args[3:].isdigit() and ctx.registered:
            out = await logic_hw.view_screen(ctx, int(args[3:]))
            return out
        return await logic_user.start(ctx)
    if not ctx.registered and not ctx.is_admin:
        return await logic_user.start(ctx)
    if name in ("menu", "home"):
        return Out(screen=await logic_user.main_menu(ctx, show_intro=True), clear_state=True) if ctx.registered else await logic_user.start(ctx)
    if name == "status" and ctx.is_admin:
        return Out(screen=await logic_admin.status_screen(ctx), clear_state=True)
    if name == "ping" and ctx.is_admin:
        return Out(screen=Screen(f"🏓 Бот отвечает. Ваша роль: {ctx.role}. Время: {ctx.now:%d.%m.%Y %H:%M}."), clear_state=True)
    if name == "admin":
        if not ctx.is_admin:
            return None
        return Out(screen=await logic_admin.menu_screen(ctx), clear_state=True)
    if ctx.role == "teacher":
        if name == "today":
            return Out(screen=await logic_teacher.day_screen(ctx, "today"), clear_state=True)
        if name == "tomorrow":
            return Out(screen=await logic_teacher.day_screen(ctx, "tom"), clear_state=True)
        if name == "week":
            return Out(screen=await logic_teacher.week_screen(ctx, "cur"), clear_state=True)
        if name == "help":
            return await logic_teacher.on_cb(ctx, ["help"])
        return Out(screen=await logic_teacher.menu(ctx), clear_state=True)
    if not ctx.registered:
        return await logic_user.start(ctx)
    if name == "today":
        return Out(screen=await ls.day_screen(ctx, "today"), clear_state=True)
    if name == "tomorrow":
        return Out(screen=await ls.day_screen(ctx, "tom"), clear_state=True)
    if name == "week":
        return Out(screen=await ls.week_screen(ctx, "cur"), clear_state=True)
    if name == "next":
        return Out(screen=await ls.next_lesson_screen(ctx))
    if name == "hw":
        return Out(screen=await logic_hw.list_screen(ctx, 0), clear_state=True)
    if name == "help":
        return Out(screen=Screen(ls.help_text(ctx), [[home_btn()]]))
    return None


# ---------------- группы ----------------
GROUP_COMMANDS = {"today", "tomorrow", "week", "next", "hw", "schedule", "homework"}
GROUP_COMMAND_ALIASES = {"schedule": "today", "homework": "hw"}


async def group_command(ctx: Ctx, gid: int, name: str) -> Screen | None:
    name = GROUP_COMMAND_ALIASES.get(name, name)
    if name == "today":
        return await ls.answer_intent(ctx, Intent("day", day=ctx.today, explicit_day=True), gid, None, allow_kb=False)
    if name == "tomorrow":
        return await ls.answer_intent(ctx, Intent("day", day=ctx.today + timedelta(days=1), explicit_day=True), gid, None,
                                      allow_kb=False)
    if name == "week":
        return await ls.answer_intent(ctx, Intent("week", week_shift=0), gid, None, allow_kb=False)
    if name == "next":
        return await ls.answer_intent(ctx, Intent("next"), gid, None, allow_kb=False)
    if name == "hw":
        return await ls.answer_intent(ctx, Intent("hw"), gid, None, allow_kb=False)
    return None


KEYWORD_INTENTS = {"day", "first", "last", "next", "count", "room", "teacher", "week", "hw", "when_subject", "exam",
                   "subject_day", "find_teacher", "changes"}


async def group_text(ctx: Ctx, gid: int, text: str, mode: str, addressed: bool) -> Screen | None:
    """Ответ на сообщение в группе. mode: off | mention | keywords. addressed - упомянули бота или ответили ему."""
    if logic_physical_education.is_query(text):
        return await logic_physical_education.list_screen(ctx, text)
    if mode == "off":
        return None
    if mode in ("mention", "active") and not addressed:
        return None  # в активном режиме вопросы без обращения обрабатывает QuestionService (с ожиданием)
    if logic_dean_offices.is_query(text):
        return logic_dean_offices.screen()
    catalog = await ctx.repo.subject_catalog()
    intent = detect_intent(text, ctx.today, catalog, await ctx.repo.known_surnames())
    if intent is None:
        return None
    if intent.name in ("greet", "thanks") and not addressed:
        return None
    if not addressed and intent.name not in KEYWORD_INTENTS:
        return None
    return await ls.answer_intent(ctx, intent, gid, None, allow_kb=False)
