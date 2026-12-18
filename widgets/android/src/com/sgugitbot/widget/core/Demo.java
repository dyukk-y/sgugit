package com.sgugitbot.widget.core;

import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZonedDateTime;

/** Пример расписания — пока виджет не подключён к боту. Тот же, что у iPhone. */
public final class Demo {
    private Demo() {
    }

    private static final String[][] SLOTS = {{"08:30", "10:05"}, {"10:15", "11:50"}, {"12:30", "14:05"},
            {"14:15", "15:50"}, {"16:00", "17:35"}};

    private static String[] L(int num, String subject, String kind, String room, String teacher) {
        return new String[]{String.valueOf(num), subject, kind, room, teacher, "", "ok", ""};
    }

    private static String[][][] week() {
        return new String[][][]{
                {L(1, "Высшая математика", "лекция", "301", "Соколова Е. В."), L(2, "Высшая математика", "практика", "418", "Соколова Е. В."), L(3, "Физика", "лабораторная", "205", "Орлов Д. А.")},
                {L(2, "Геодезия", "лекция", "Акт. зал", "Ковалёв П. С."), L(3, "Иностранный язык", "практика", "512", "Белова Н. И."), L(4, "Физическая культура", "практика", "Спортзал", "")},
                {L(1, "Картография", "лекция", "301", "Миронова Т. Г."), L(2, "Геоинформационные системы", "лабораторная", "214", "Зайцев А. О.")},
                {L(1, "Физика", "лекция", "Акт. зал", "Орлов Д. А."), L(2, "Геодезия", "практика", "Полигон", "Ковалёв П. С."), L(3, "Геодезия", "практика", "Полигон", "Ковалёв П. С."), L(4, "История России", "лекция", "301", "Фёдоров И. К.")},
                {L(1, "Геодезия", "лекция", "301", "Ковалёв П. С."),
                        {"2", "Фотограмметрия и дистанционное зондирование", "лабораторная", "214", "Зайцев А. О.", "Фотограмметрия и ДЗЗ", "ok", ""},
                        {"3", "Высшая математика", "практика", "405", "Соколова Е. В.", "", "changed", "перенесли из 418"},
                        {"4", "Иностранный язык", "практика", "512", "Белова Н. И.", "", "cancelled", ""}},
                {L(2, "Картография", "практика", "214", "Миронова Т. Г."), L(3, "Геоинформационные системы", "лекция", "301", "Зайцев А. О.")},
                {},
        };
    }

    public static Schedule schedule(long now) {
        Schedule s = new Schedule();
        s.group = "ПГ-21";
        s.parity = "нечётная";
        s.updatedMs = now;
        s.hwPending = 2;
        LocalDate today = java.time.Instant.ofEpochMilli(now).atZone(Schedule.ZONE).toLocalDate();
        String[][][] week = week();
        for (int i = 0; i < 8; i++) {
            LocalDate d = today.plusDays(i);
            for (String[] r : week[d.getDayOfWeek().getValue() - 1]) {
                Schedule.Lesson l = new Schedule.Lesson();
                int num = Integer.parseInt(r[0]);
                l.date = d; l.num = num; l.subject = r[1]; l.kind = r[2]; l.room = r[3]; l.teacher = r[4];
                l.shortName = r[5]; l.status = r[6]; l.note = r[7];
                l.start = SLOTS[num - 1][0];
                l.end = SLOTS[num - 1][1];
                l.startMs = ZonedDateTime.of(d, LocalTime.parse(l.start), Schedule.ZONE).toInstant().toEpochMilli();
                l.endMs = ZonedDateTime.of(d, LocalTime.parse(l.end), Schedule.ZONE).toInstant().toEpochMilli();
                s.lessons.add(l);
            }
        }
        return s;
    }
}
