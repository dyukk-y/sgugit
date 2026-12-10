from datetime import datetime

from app.bot.logic_physical_education import _dedupe_lessons, _today_status, is_query


def test_today_status_current_and_next_lesson():
    lessons = [
        {"num": 1, "start_t": "08:30", "end_t": "10:00", "subject": "Физическая культура"},
        {"num": 2, "start_t": "10:15", "end_t": "11:45", "subject": "Физическая культура"},
    ]
    status, current, upcoming = _today_status(lessons, datetime(2026, 12, 10, 9, 0))
    assert status == "сейчас идёт пара"
    assert current["num"] == 1
    assert upcoming["num"] == 2


def test_today_status_next_lesson_when_no_current():
    lessons = [{"num": 3, "start_t": "12:00", "end_t": "13:30", "subject": "Физическая культура"}]
    status, current, upcoming = _today_status(lessons, datetime(2026, 12, 10, 10, 0))
    assert status == "следующая пара сегодня в 12:00"
    assert current is None
    assert upcoming["num"] == 3


def test_today_status_no_more_lessons_and_cancelled_are_ignored():
    lessons = [
        {"num": 1, "start_t": "08:30", "end_t": "10:00", "cancelled": False},
        {"num": 2, "start_t": "10:15", "end_t": "11:45", "cancelled": True},
    ]
    status, current, upcoming = _today_status(lessons, datetime(2026, 12, 10, 13, 0))
    assert status == "сегодня пары уже закончились"
    assert current is None
    assert upcoming is None


def test_today_status_empty_schedule():
    status, current, upcoming = _today_status([], datetime(2026, 12, 10, 9, 0))
    assert status == "сегодня в вузе по расписанию пар нет"
    assert current is None
    assert upcoming is None



def test_physical_education_query_phrases():
    from app.bot.logic_physical_education import is_query

    assert is_query("кто сейчас в вузе из преподавателей физкультуры")
    assert is_query("кто из преподавателей физической культуры сегодня в вузе")
    assert is_query("кто сейчас в вузе из преподавателей геодезии")
    assert is_query("кто из преподавателей математики сегодня в университете")
    assert not is_query("кто из преподавателей математики сегодня ведёт пары")
    assert not is_query("кто ведёт физику")



def test_duplicate_subgroup_rows_are_rendered_as_one_lesson():
    lessons = [
        {"num": 1, "start_t": "08:30", "end_t": "10:00", "subject": "Математика",
         "gname": "МД-11", "room": "101", "subgroup": 1},
        {"num": 1, "start_t": "08:30", "end_t": "10:00", "subject": "Математика",
         "gname": "МД-11", "room": "101", "subgroup": 2},
        {"num": 2, "start_t": "10:15", "end_t": "11:45", "subject": "Математика",
         "gname": "МД-11", "room": "101", "subgroup": None},
    ]
    unique = _dedupe_lessons(lessons)
    assert [lesson["num"] for lesson in unique] == [1, 2]
    assert len(unique) == 2


def test_duplicate_lesson_rows_keep_distinct_groups():
    lessons = [
        {"num": 1, "start_t": "08:30", "end_t": "10:00", "subject": "Математика",
         "gname": "МД-11", "room": "101", "subgroup": 1},
        {"num": 1, "start_t": "08:30", "end_t": "10:00", "subject": "Математика",
         "gname": "МД-12", "room": "102", "subgroup": 2},
    ]
    unique = _dedupe_lessons(lessons)
    assert len(unique) == 1
    assert unique[0]["gname"] == "МД-11, МД-12"
    assert unique[0]["room"] == "101, 102"
