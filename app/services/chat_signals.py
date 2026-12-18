"""Утверждение, вопрос или слух — по тексту сообщения в чате группы.

Бот в чате что-то записывает или предлагает только по утверждениям:
«Завтра физики не будет», «Дз по экологии: доклад». Вопросы («перенесли?»,
«а что задали по физике»), догадки («вроде отменили») и пересказы он
пропускает — в живом чате их большинство, и реагировать на них незачем.
"""
from __future__ import annotations

import re

_WORD = re.compile(r"[а-яa-z0-9]+")
# «что-то», «кто-нибудь» — одно слово: «Что-то пошло не так» не вопрос, «Кто-нибудь знает» — вопрос
_PARTICLE = re.compile(r"([а-я]+)-(то|нибудь|либо|ка)\b")

# «Что/кто/где…» в начале или в конце фразы — почти всегда вопрос, даже без «?».
# В середине это обычно союз: «Напоминаю, что завтра физики не будет».
_QUESTION_WORDS = {
    "кто", "когда", "где", "куда", "откуда", "почему", "зачем", "сколько",
    "какой", "какая", "какое", "какие", "каким", "какую", "какого", "каком", "ктонибудь", "ктолибо",
}
_WHAT = {"что", "чо", "че", "шо", "чего", "чем", "чтонибудь", "чтолибо"}
_LEAD = {"а", "и", "ну", "так", "слушайте", "слушай", "ребят", "ребята", "народ", "кстати"}
_ALWAYS_QUESTION = {"ли", "разве", "неужели", "подскажите", "подскажи", "напомните", "напомни", "интересно"}
_QUESTION_PHRASES = re.compile(r"\b(?:или нет|или как|или что|кто знает|ктонибудь знает|не знаете|не в курсе)\b")

# Догадки и слухи: человек сам не уверен — записывать с его слов нельзя.
_HEDGES = {
    "вроде", "вродь", "кажется", "кажись", "наверное", "наверно", "походу", "видимо",
    "говорят", "слышал", "слышала", "слышали", "якобы", "мб", "может", "возможно",
    "вдруг", "бы", "хз", "надеюсь", "наверн",
}
_HEDGE_PHRASES = re.compile(r"\b(?:не знаю|не уверен\w*|не помню|если бы|а если|может быть)\b")


def words(text: str) -> list[str]:
    return _WORD.findall(_PARTICLE.sub(r"\1\2", (text or "").lower().replace("ё", "е")))


def is_question(text: str) -> bool:
    raw = text or ""
    if "?" in raw:
        return True
    toks = words(raw)
    if not toks:
        return False
    low = " ".join(toks)
    if any(t in _ALWAYS_QUESTION for t in toks) or _QUESTION_PHRASES.search(low):
        return True
    head = toks[:3]
    if any(t in _QUESTION_WORDS for t in head) or toks[-1] in _QUESTION_WORDS | _WHAT:
        return True
    # «что» — вопрос только в самом начале, в том числе после «а», «ну», «ребят»
    i = 0
    while i < len(toks) and toks[i] in _LEAD:
        i += 1
    return i < len(toks) and toks[i] in _WHAT


def is_hedged(text: str) -> bool:
    toks = words(text)
    return any(t in _HEDGES for t in toks) or bool(_HEDGE_PHRASES.search(" ".join(toks)))


def is_statement(text: str) -> bool:
    """Твёрдое утверждение: не вопрос и не догадка."""
    return bool((text or "").strip()) and not is_question(text) and not is_hedged(text)
