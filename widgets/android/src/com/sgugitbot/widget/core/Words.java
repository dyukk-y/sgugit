package com.sgugitbot.widget.core;

import java.time.LocalDate;

/** Слова на виджете: дни, числа, виды занятий. */
public final class Words {
    private Words() {
    }

    private static final String[] WD = {"понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"};
    private static final String[] WD_ACC = {"в понедельник", "во вторник", "в среду", "в четверг", "в пятницу", "в субботу", "в воскресенье"};
    private static final String[] MON = {"января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
            "сентября", "октября", "ноября", "декабря"};

    public static String cap(String s) {
        return s == null || s.isEmpty() ? "" : Character.toUpperCase(s.charAt(0)) + s.substring(1);
    }

    /** «сегодня», «завтра», «в понедельник». */
    public static String dayName(LocalDate day, LocalDate today) {
        if (day.equals(today)) return "сегодня";
        if (day.equals(today.plusDays(1))) return "завтра";
        return WD_ACC[day.getDayOfWeek().getValue() - 1];
    }

    /** «Пятница, 18 декабря». */
    public static String dayTitle(LocalDate day) {
        return cap(WD[day.getDayOfWeek().getValue() - 1]) + ", " + day.getDayOfMonth() + " " + MON[day.getMonthValue() - 1];
    }

    /** «2 января». */
    public static String dayMonth(LocalDate day) {
        return day.getDayOfMonth() + " " + MON[day.getMonthValue() - 1];
    }

    public static String plural(int n, String one, String few, String many) {
        int a = n % 10, b = n % 100;
        if (a == 1 && b != 11) return n + " " + one;
        if (a >= 2 && a <= 4 && (b < 12 || b > 14)) return n + " " + few;
        return n + " " + many;
    }

    public static String pairs(int n) {
        return plural(n, "пара", "пары", "пар");
    }

    public static String kindName(String k) {
        String s = k == null ? "" : k.toLowerCase().trim();
        if (s.contains("лекц")) return "лекция";
        if (s.contains("лаб")) return "лабораторная";
        if (s.contains("практ")) return "практика";
        if (s.contains("семин")) return "семинар";
        return s.isEmpty() ? "занятие" : s;
    }

    /** Обратный отсчёт как у часов: 45:00 или 1:10:00. */
    public static String countdown(long ms) {
        long s = Math.max(0, ms / 1000);
        long h = s / 3600, m = (s % 3600) / 60, sec = s % 60;
        String mm = (m < 10 && h > 0 ? "0" : "") + m;
        String ss = (sec < 10 ? "0" : "") + sec;
        return h > 0 ? h + ":" + mm + ":" + ss : mm + ":" + ss;
    }
}
