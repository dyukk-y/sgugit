"""Настройки группового чата. Не зависит от aiogram."""
from __future__ import annotations

import re

from app.bot.core import Btn, Kb, Screen
from app.db.repo import Repo
from app.services import format as fm

SMART_MODES = ["off", "mention", "keywords", "active"]
SMART_LABEL = {"off": "выключены", "mention": "по упоминанию и ответу боту", "keywords": "сразу по ключевым фразам",
               "active": "активный: отвечу, если никто не ответил"}
SHORT_SMART = {"off": "выкл", "mention": "по упоминанию", "keywords": "по ключевым фразам", "active": "активный"}
WAIT_VALUES = [15, 30, 60, 120]
AUTODEL = [0, 1, 5, 15, 60]
EVENING_TIMES = ["19:00", "20:00", "21:00", "22:00"]


def can_manage(user: dict | None, chat: dict, super_id: int, tg_admin: bool = False) -> bool:
    """Управлять чатом может добавивший бота, админ бота или админ чата в Telegram."""
    if user is None:
        return tg_admin
    uid = user["id"]
    if uid == super_id or uid == chat.get("added_by") or tg_admin:
        return True
    if user.get("role") == "admin":
        return True
    return False


def _onoff(on: bool) -> str:
    return "ВКЛ ✅" if on else "ВЫКЛ ⬜"


async def screen(repo: Repo, chat: dict) -> Screen:
    """Настройки чата. Каждая настройка — отдельная кнопка на всю ширину с текущим значением в подписи:
    на телефоне кнопки в несколько колонок обрезают текст, поэтому колонок нет."""
    g = await repo.get_group(chat.get("group_id"))
    cid = chat["chat_id"]
    ad = chat["autodelete_min"]
    ev_on, ch_on, pin_on = bool(chat["evening_on"]), bool(chat.get("changes_on", 1)), bool(chat.get("pin_on", 1))
    all_on = bool(chat.get("notifications_on", 1))
    cleanup_on = bool(chat.get("cleanup_on", 0))
    private_on = bool(chat.get("private_questions", 0))
    text = ("<b>Настройки чата</b>\n"
            f"Группа: {fm.esc(g['name']) if g else 'не привязана'}\n\n"
            "Нажмите на пункт, чтобы переключить его. Текущее значение написано на кнопке.\n\n"
            f"🌙 Вечерняя сводка на завтра: {'в ' + chat['evening_time'] if ev_on else 'выкл'}\n"
            f"📌 Закреп сводки: {'до начала первой пары' if ev_on and pin_on else 'выкл'}\n"
            f"🔔 Все групповые уведомления: {'включены' if all_on else 'выключены'}\n"
            f"📩 Ответы на вопросы о расписании: {'в личные сообщения' if private_on else 'в группу'}\n"
            f"🧹 Очистка вопросов после последней пары: {'включена' if cleanup_on else 'выключена'}\n"
            f"🔔 Изменения расписания (переносы, отмены и новые пары): {'присылать' if ch_on else 'не присылать'}\n"
            f"💬 Умные ответы: {SMART_LABEL.get(chat['smart_mode'], chat['smart_mode'])}")
    if ev_on and pin_on:
        text += "\n\nℹ️ Для закрепа боту нужно право «Закреплять сообщения» (сделайте его администратором)."
    kb: Kb = [
        [Btn(f"🌙 Сводка: {_onoff(ev_on)}", f"cs:{cid}:ev")],
        [Btn(f"🕘 Время сводки: {chat['evening_time']}", f"cs:{cid}:et")],
        [Btn(f"📌 Закреп сводки: {_onoff(pin_on)}", f"cs:{cid}:pn")],
        [Btn(f"🔔 Уведомления группы: {_onoff(all_on)}", f"cs:{cid}:no")],
        [Btn(f"📩 Ответы о расписании: {'в личку' if private_on else 'в группу'}", f"cs:{cid}:pq")],
        [Btn(f"🧹 Очистка вопросов: {_onoff(cleanup_on)}", f"cs:{cid}:cl")],
        [Btn(f"🔔 Изменения расписания: {_onoff(ch_on)}", f"cs:{cid}:ch")],
        [Btn(f"💬 Умные ответы: {SHORT_SMART.get(chat['smart_mode'], chat['smart_mode'])}", f"cs:{cid}:sm")],
        [Btn(f"⏳ Ожидание ответа: {chat.get('wait_min', 60)} мин", f"cs:{cid}:wt")],
        [Btn(f"🧹 Удаление ответов: {'выкл' if not ad else f'{ad} мин'}", f"cs:{cid}:ad")],
        [Btn("🔗 Привязать группу", f"cs:{cid}:grp")],
    ]
    return Screen(text, kb)


def _next(values: list, current) -> object:
    try:
        return values[(values.index(current) + 1) % len(values)]
    except ValueError:
        return values[0]


async def apply(repo: Repo, chat: dict, user: dict | None, act: str) -> str | None:
    """Применяет действие. Возвращает текст всплывающего уведомления при отказе, иначе None."""
    cid = chat["chat_id"]
    if act == "grp":
        if not user or not user.get("group_id"):
            return "Сначала зарегистрируйтесь в боте и выберите группу"
        if chat.get("group_id") != user["group_id"]:
            await repo.update_chat(cid, group_id=user["group_id"])
            # Ожидающие вопросы относятся к прежней группе и не должны получить
            # ответ уже по расписанию другой группы.
            await repo.cancel_pending_for_chat(cid)
    elif act == "sm":
        mode = _next(SMART_MODES, chat["smart_mode"])
        await repo.update_chat(cid, smart_mode=mode)
        if mode != "active":
            await repo.cancel_pending_for_chat(cid)
    elif act == "wt":
        await repo.update_chat(cid, wait_min=_next(WAIT_VALUES, chat.get("wait_min", 60)))
    elif act == "ad":
        await repo.update_chat(cid, autodelete_min=_next(AUTODEL, chat["autodelete_min"]))
    elif act == "ev":
        if chat.get("group_id") is None:
            return "Сначала привяжите группу"
        await repo.update_chat(cid, evening_on=0 if chat["evening_on"] else 1)
    elif act == "et":
        await repo.update_chat(cid, evening_time=_next(EVENING_TIMES, chat["evening_time"]))
    elif act == "ch":
        await repo.update_chat(cid, changes_on=0 if chat.get("changes_on", 1) else 1)
    elif act == "no":
        await repo.update_chat(cid, notifications_on=0 if chat.get("notifications_on", 1) else 1)
    elif act == "pq":
        await repo.update_chat(cid, private_questions=0 if chat.get("private_questions", 0) else 1)
    elif act == "cl":
        await repo.update_chat(cid, cleanup_on=0 if chat.get("cleanup_on", 0) else 1)
    elif act == "pn":
        await repo.update_chat(cid, pin_on=0 if chat.get("pin_on", 1) else 1)
    else:
        return "Неизвестное действие"
    return None


# ================= Новая панель: главный экран и разделы =================
# Каждый раздел — один экран: две-три строки простыми словами и выбор кнопками, текущий вариант
# отмечен ✅. Действия cs:<chat>:<act> без двоеточий внутри: v_* — открыть раздел, остальное — выбор.
# Прежние действия (ev, et, sm…) из старых панелей в чатах продолжают работать — см. apply().

SMART_SUMMARY = {"off": "отвечаю только на команды",
                 "mention": "отвечаю, когда меня упомянут или ответят на моё сообщение",
                 "keywords": "отвечаю сразу, как увижу вопрос о расписании"}
SMART_CHOICES = [("mention", "Когда упомянут или ответят мне"),
                 ("keywords", "Сразу, если вопрос о расписании"),
                 ("active", "Если никто не ответил"),
                 ("off", "Только на команды")]


def new_ui(repo: Repo) -> bool:
    return repo.flag("ui_chat_panel")


def _pick(label: str, on: bool, data: str) -> Btn:
    return Btn(("✅ " if on else "") + label, data)


def _smart_text(chat: dict) -> str:
    mode = chat.get("smart_mode") or "mention"
    if mode == "active":
        return f"отвечаю, если за {chat.get('wait_min', 60)} мин никто из группы не ответил"
    return SMART_SUMMARY.get(mode, SMART_SUMMARY["mention"])


def _rights_warnings(chat: dict, rights: dict | None) -> list[str]:
    """Чего не хватает боту для уже включённых функций. rights=None — права узнать не удалось: молчим."""
    if rights is None:
        return []
    out = []
    pin_needed = chat.get("evening_on") and chat.get("pin_on", 1)
    delete_needed = chat.get("cleanup_on", 0) or chat.get("autodelete_min", 0)
    if pin_needed and not rights.get("pin"):
        out.append("⚠️ Сводка не закрепится: дайте боту право «Закреплять сообщения».")
    if delete_needed and not rights.get("delete"):
        out.append("⚠️ Сообщения не удалятся: дайте боту право «Удалять сообщения».")
    if out:
        out.append("Права выдаются так: профиль чата → «Изменить» → «Администраторы» → бот.")
    return out


async def main_screen(repo: Repo, chat: dict, rights: dict | None = None) -> Screen:
    g = await repo.get_group(chat.get("group_id"))
    cid = chat["chat_id"]
    all_on = bool(chat.get("notifications_on", 1))
    ev_on = bool(chat.get("evening_on")) and all_on
    lines = ["<b>⚙️ Настройки чата</b>"]
    if g:
        lines.append(f"👥 Группа: <b>{fm.esc(g['name'])}</b>")
    else:
        lines.append("👥 Группа: не привязана — без неё бот не знает, чьё расписание показывать")
    if ev_on:
        pin = ", закрепляю до первой пары" if chat.get("pin_on", 1) else ""
        lines.append(f"🌙 Сводка на завтра: каждый вечер в {chat['evening_time']}{pin}")
    else:
        lines.append("🌙 Сводка на завтра: выключена")
    where = ", ответ — в личные сообщения" if chat.get("private_questions", 0) else ""
    lines.append(f"💬 Вопросы: {_smart_text(chat)}{where}")
    if not all_on:
        lines.append("🔕 Уведомления: выключены — сводка и изменения расписания не приходят")
    else:
        lines.append(f"🔔 Изменения расписания: {'сообщаю' if chat.get('changes_on', 1) else 'не сообщаю'}")
    ad = int(chat.get("autodelete_min") or 0)
    clean = []
    if ad:
        clean.append(f"ответы удаляю через {ad} мин")
    if chat.get("cleanup_on", 0):
        clean.append("вопросы о парах убираю после занятий")
    lines.append(f"🧹 Чистота чата: {', '.join(clean) if clean else 'ничего не удаляю'}")
    warn = _rights_warnings(chat, rights)
    if warn:
        lines += ["", *warn]
    lines += ["", "Что настроить?"]
    kb: Kb = [
        [Btn("👥 Группа", f"cs:{cid}:v_grp"), Btn("🌙 Сводка", f"cs:{cid}:v_ev")],
        [Btn("💬 Вопросы", f"cs:{cid}:v_q"), Btn("🔔 Уведомления", f"cs:{cid}:v_no")],
        [Btn("🧹 Чистота чата", f"cs:{cid}:v_cl")],
    ]
    return Screen("\n".join(lines), kb)


def _back(cid: int) -> list[Btn]:
    return [Btn("◀️ К настройкам", f"cs:{cid}:open")]


async def group_screen(repo: Repo, chat: dict, user: dict | None, bot_username: str = "", confirm: bool = False) -> Screen:
    cid = chat["chat_id"]
    g = await repo.get_group(chat.get("group_id"))
    mine = await repo.get_group(user.get("group_id")) if user and user.get("group_id") else None
    if confirm and mine:
        text = (f"<b>👥 Привязать чат к группе {fm.esc(mine['name'])}?</b>\n"
                "Бот будет показывать в этом чате её расписание, сводку и изменения."
                + ("\nВопросы, которые бот ещё не успел ответить, отменятся." if g and g["id"] != mine["id"] else ""))
        return Screen(text, [[Btn("✅ Да, привязать", f"cs:{cid}:grpok"), Btn("Отмена", f"cs:{cid}:v_grp")]])
    lines = ["<b>👥 Группа чата</b>"]
    lines.append(f"Сейчас: <b>{fm.esc(g['name'])}</b>" if g else "Сейчас: не привязана.")
    kb: Kb = []
    if mine and (not g or g["id"] != mine["id"]):
        lines.append(f"\nМожно привязать вашу группу — <b>{fm.esc(mine['name'])}</b>, как она указана у вас в боте.")
        kb.append([Btn(f"🔗 Привязать {mine['name']}", f"cs:{cid}:grpask")])
    elif mine:
        lines.append("\nЭто ваша группа — менять ничего не нужно ✅")
    else:
        lines.append("\nЧтобы привязать группу, выберите её у себя в личных сообщениях с ботом, "
                     "затем вернитесь сюда и снова откройте настройки.")
        if bot_username:
            kb.append([Btn("👤 Открыть бота", url=f"https://t.me/{bot_username}?start=group_access")])
    kb.append(_back(cid))
    return Screen("\n".join(lines), kb)


async def evening_screen(repo: Repo, chat: dict, rights: dict | None = None) -> Screen:
    cid = chat["chat_id"]
    lines = ["<b>🌙 Вечерняя сводка</b>",
             "Каждый вечер бот присылает в чат расписание на завтра и может закрепить его до начала первой пары."]
    kb: Kb = []
    if chat.get("group_id") is None:
        lines.append("\nСначала привяжите группу чата — сводке нужно знать, чьё это расписание.")
        kb += [[Btn("👥 Группа чата", f"cs:{cid}:v_grp")], _back(cid)]
        return Screen("\n".join(lines), kb)
    on, pin, now = bool(chat.get("evening_on")), bool(chat.get("pin_on", 1)), chat.get("evening_time")
    if not chat.get("notifications_on", 1):
        lines.append("\n🔕 Сейчас уведомления чата выключены, поэтому сводка не придёт. Включить — в «🔔 Уведомления».")
    kb.append([_pick("Присылать", on, f"cs:{cid}:ev1"), _pick("Не присылать", not on, f"cs:{cid}:ev0")])
    if on:
        lines.append("\nВо сколько присылать:")
        kb.append([_pick(t, t == now, f"cs:{cid}:et{t.replace(':', '')}") for t in EVENING_TIMES])
        lines.append("Закреплять сводку:")
        kb.append([_pick("Закреплять", pin, f"cs:{cid}:pn1"), _pick("Не закреплять", not pin, f"cs:{cid}:pn0")])
    warn = _rights_warnings({**chat, "cleanup_on": 0, "autodelete_min": 0}, rights)
    if warn:
        lines += ["", *warn]
    kb.append(_back(cid))
    return Screen("\n".join(lines), kb)


async def questions_screen(repo: Repo, chat: dict) -> Screen:
    cid = chat["chat_id"]
    mode, wait = chat.get("smart_mode") or "mention", chat.get("wait_min", 60)
    private = bool(chat.get("private_questions", 0))
    lines = ["<b>💬 Вопросы в чате</b>",
             "Когда бот отвечает на вопросы вроде «какие завтра пары?» или «где следующая пара?». "
             "Команды /today, /tomorrow, /week, /next и /hw работают всегда."]
    kb: Kb = [[_pick(label, mode == m, f"cs:{cid}:sm_{m}")] for m, label in SMART_CHOICES]
    if mode == "active":
        lines.append(f"\nСколько ждать, пока ответит кто-то из группы: сейчас {wait} мин.")
        kb.append([_pick(f"{w} мин", w == wait, f"cs:{cid}:wt{w}") for w in WAIT_VALUES])
    lines.append("\nКуда присылать ответ:")
    kb.append([_pick("В чат", not private, f"cs:{cid}:pq0"), _pick("В личные сообщения", private, f"cs:{cid}:pq1")])
    kb.append(_back(cid))
    return Screen("\n".join(lines), kb)


async def notify_screen(repo: Repo, chat: dict) -> Screen:
    cid = chat["chat_id"]
    all_on, ch = bool(chat.get("notifications_on", 1)), bool(chat.get("changes_on", 1))
    lines = ["<b>🔔 Уведомления</b>",
             "Сообщения, которые бот присылает в чат сам: вечерняя сводка и изменения расписания. "
             "На вопросы и команды бот отвечает в любом случае."]
    kb: Kb = [[_pick("Включены", all_on, f"cs:{cid}:no1"), _pick("Выключены", not all_on, f"cs:{cid}:no0")]]
    if all_on:
        lines.append("\nСообщать о переносах, отменах и новых парах:")
        kb.append([_pick("Сообщать", ch, f"cs:{cid}:ch1"), _pick("Не сообщать", not ch, f"cs:{cid}:ch0")])
    kb.append(_back(cid))
    return Screen("\n".join(lines), kb)


async def clean_screen(repo: Repo, chat: dict, rights: dict | None = None) -> Screen:
    cid = chat["chat_id"]
    ad, cl = int(chat.get("autodelete_min") or 0), bool(chat.get("cleanup_on", 0))
    lines = ["<b>🧹 Чистота чата</b>",
             "Чтобы ответы бота не засоряли переписку, их можно удалять автоматически.",
             "\nУдалять ответы бота через:"]
    kb: Kb = [[_pick("Не удалять" if a == 0 else f"{a} мин", a == ad, f"cs:{cid}:ad{a}") for a in AUTODEL]]
    lines.append("Вопросы о парах на сегодня и завтра вместе с ответами — убирать после последней пары этого дня:")
    kb.append([_pick("Убирать", cl, f"cs:{cid}:cl1"), _pick("Не убирать", not cl, f"cs:{cid}:cl0")])
    warn = _rights_warnings({**chat, "evening_on": 0}, rights)
    if warn:
        lines += ["", *warn]
    kb.append(_back(cid))
    return Screen("\n".join(lines), kb)


VIEWS = {"v_grp": "grp", "v_ev": "ev", "v_q": "q", "v_no": "no", "v_cl": "cl"}


def _choice(act: str) -> tuple[str, dict] | None:
    """Выбор из новой панели → (раздел, поля). None — это не выбор."""
    m = re.fullmatch(r"(ev|pn|no|ch|pq|cl)([01])", act)
    if m:
        field = {"ev": "evening_on", "pn": "pin_on", "no": "notifications_on", "ch": "changes_on",
                 "pq": "private_questions", "cl": "cleanup_on"}[m[1]]
        view = {"ev": "ev", "pn": "ev", "no": "no", "ch": "no", "pq": "q", "cl": "cl"}[m[1]]
        return view, {field: int(m[2])}
    m = re.fullmatch(r"et(\d{2})(\d{2})", act)
    if m and f"{m[1]}:{m[2]}" in EVENING_TIMES:
        return "ev", {"evening_time": f"{m[1]}:{m[2]}"}
    m = re.fullmatch(r"sm_(\w+)", act)
    if m and m[1] in SMART_MODES:
        return "q", {"smart_mode": m[1]}
    m = re.fullmatch(r"wt(\d+)", act)
    if m and int(m[1]) in WAIT_VALUES:
        return "q", {"wait_min": int(m[1])}
    m = re.fullmatch(r"ad(\d+)", act)
    if m and int(m[1]) in AUTODEL:
        return "cl", {"autodelete_min": int(m[1])}
    return None


async def _view(repo: Repo, chat: dict, view: str, user: dict | None, rights: dict | None, bot_username: str) -> Screen:
    if view == "grp":
        return await group_screen(repo, chat, user, bot_username)
    if view == "ev":
        return await evening_screen(repo, chat, rights)
    if view == "q":
        return await questions_screen(repo, chat)
    if view == "no":
        return await notify_screen(repo, chat)
    if view == "cl":
        return await clean_screen(repo, chat, rights)
    return await main_screen(repo, chat, rights)


async def handle(repo: Repo, chat: dict, user: dict | None, act: str, *, rights: dict | None = None,
                 bot_username: str = "") -> tuple[str | None, Screen | None]:
    """Нажатие в панели чата → (текст всплывающего уведомления, экран). Экран None — ничего не менять."""
    cid = chat["chat_id"]
    if not new_ui(repo):  # выключатель в админке: прежняя панель
        if act == "open":
            return None, await screen(repo, chat)
        problem = await apply(repo, chat, user, act)
        if problem:
            return problem, None
        return None, await screen(repo, await repo.get_chat(cid) or chat)
    if act == "open":
        return None, await main_screen(repo, chat, rights)
    if act in VIEWS:
        return None, await _view(repo, chat, VIEWS[act], user, rights, bot_username)
    if act in ("grpask", "grpok"):
        if not user or not user.get("group_id"):
            return "Сначала выберите свою группу в личных сообщениях с ботом", await group_screen(repo, chat, user, bot_username)
        if act == "grpask":
            return None, await group_screen(repo, chat, user, bot_username, confirm=True)
        await apply(repo, chat, user, "grp")
        chat = await repo.get_chat(cid) or chat
        return None, await main_screen(repo, chat, rights)
    choice = _choice(act)
    if choice:
        view, fields = choice
        if fields.get("evening_on") and chat.get("group_id") is None:
            return "Сначала привяжите группу чата", None
        await repo.update_chat(cid, **fields)
        if "smart_mode" in fields and fields["smart_mode"] != "active":
            await repo.cancel_pending_for_chat(cid)  # ожидающие ответы были только для активного режима
        chat = await repo.get_chat(cid) or chat
        return None, await _view(repo, chat, view, user, rights, bot_username)
    problem = await apply(repo, chat, user, act)  # кнопки из старых панелей
    if problem:
        return problem, None
    return None, await main_screen(repo, await repo.get_chat(cid) or chat, rights)
