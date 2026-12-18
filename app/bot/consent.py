"""Согласие на обработку персональных данных (152-ФЗ).

Показываем один раз, в личке, до первого действия. Меняется текст — поднимаем
CONSENT_VERSION, и экран увидят ещё раз. Выключатель — consent_required в админке.
Оператор назван «администрация бота» — без имён: связь через «Поддержку».
"""
from __future__ import annotations

from app import timeutil as tu
from app.bot.core import Btn, Ctx, Out, Screen, ok_btn

CONSENT_VERSION = "1"

SHORT = (
    "Прежде чем начать 👋\n\n"
    "Чтобы показывать расписание и присылать напоминания, бот хранит ваш Telegram ID и имя, "
    "выбранную группу и настройки уведомлений. ФИО — только если укажете его сами (нужно для заданий).\n\n"
    "Данные нужны только для работы бота и никому не передаются. "
    "Удалить их можно в любой момент: «Настройки → Удалить мои данные».\n\n"
    "Нажимая «Принимаю», вы соглашаетесь на обработку этих данных."
)

FULL = (
    "<b>Обработка персональных данных</b>\n\n"
    "<b>Кто обрабатывает.</b> Администрация бота. Связаться можно через «Поддержку» в настройках.\n\n"
    "<b>Что храним.</b> Telegram ID, имя и username из Telegram; учебную группу и подгруппу; "
    "настройки уведомлений; ФИО — если вы его указали; ваши обращения в поддержку; "
    "задания, которые вы добавили для группы; технический журнал действий.\n\n"
    "<b>Зачем.</b> Показывать расписание вашей группы, присылать сводки и напоминания, "
    "открывать задания группы после проверки ФИО, отвечать на обращения, защищать бота от злоупотреблений.\n\n"
    "<b>Кому передаём.</b> Никому. Расписание бот берёт с открытого сайта вуза, "
    "ваши данные туда не отправляются.\n\n"
    "<b>Сколько храним.</b> Пока вы пользуетесь ботом. Технические записи о нажатиях — до 180 дней.\n\n"
    "<b>Ваши права.</b> Узнать, какие данные хранятся, исправить их или удалить. "
    "Удаление — кнопкой «Настройки → Удалить мои данные»: профиль, ФИО, группа, настройки, обращения "
    "и оценки стираются сразу. Задания, добавленные для группы, остаются у группы без вашего имени; "
    "журнал безопасности хранится для защиты от злоупотреблений.\n\n"
    "<b>Как отозвать согласие.</b> Удалите данные кнопкой в настройках и перестаньте пользоваться ботом. "
    "При следующем входе бот снова спросит согласие."
)


def needed(ctx: Ctx) -> bool:
    if not ctx.repo.flag("consent_required"):
        return False
    return (ctx.user.get("consent_ver") or "") != CONSENT_VERSION


def screen(full: bool = False, after: str = "") -> Screen:
    # after — куда человек шёл до согласия (ссылка на расписание группы, g42);
    # носим его в кнопках, чтобы после «Принимаю» не потерять.
    sfx = f":{after}" if after else ""
    if full:
        return Screen(FULL, [[ok_btn("✅ Принимаю", f"pd:ok{sfx}")], [Btn("‹ Назад", f"pd:short{sfx}")]])
    return Screen(SHORT, [[ok_btn("✅ Принимаю", f"pd:ok{sfx}"), Btn("Подробнее", f"pd:more{sfx}")]])


def _after(parts: list[str]) -> str:
    from app.bot import logic_user
    tail = parts[1] if len(parts) > 1 else ""
    return tail if logic_user.SHARED_GROUP.fullmatch(tail) or logic_user.WIDGET_LINK.fullmatch(tail) else ""


async def on_cb(ctx: Ctx, parts: list[str]) -> Out:
    act = parts[0] if parts else ""
    after = _after(parts)
    if act == "more":
        return Out(screen=screen(full=True, after=after))
    if act == "ok":
        now = tu.now_ts()
        await ctx.repo.update_user(ctx.uid, consent_at=now, consent_ver=CONSENT_VERSION)
        ctx.user.update(consent_at=now, consent_ver=CONSENT_VERSION)
        await ctx.repo.audit(ctx.uid, "consent", CONSENT_VERSION)
        from app.bot import logic_user
        if after and logic_user.WIDGET_LINK.fullmatch(after):
            out = await logic_user.open_from_widget(ctx, after)
        elif after:
            out = await logic_user.open_shared(ctx, int(after[1:]))
        elif ctx.registered:
            return Out(screen=await logic_user.main_menu(ctx), toast="Спасибо!")
        else:
            out = await logic_user.start(ctx)
        out.toast = "Спасибо!"
        return out
    return Out(screen=screen(after=after))
