package com.sgugitbot.widget.core;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.json.JSONException;
import org.junit.Test;

/** Разбор ответа сервера: формат app/services/widget.py, мусор не роняет виджет. */
public class ScheduleTest {
    static String lesson(int num, String start, String end, String subject, String status) {
        return "{\"num\":" + num + ",\"start\":\"" + start + "\",\"end\":\"" + end + "\","
                + "\"starts_at\":\"2026-12-18T" + start + ":00+07:00\",\"ends_at\":\"2026-12-18T" + end + ":00+07:00\","
                + "\"subject\":\"" + subject + "\",\"teacher\":\"Иванов И. И.\",\"room\":\" 301 \",\"kind\":\"лекция\","
                + "\"status\":\"" + status + "\",\"note\":\"\"}";
    }

    static final String PAYLOAD = "{\"v\":1,\"group\":\"ПГ-21\",\"subgroup\":null,\"parity\":\"нечётная\","
            + "\"updated_at\":\"2026-12-18T09:00:00+07:00\",\"hw_pending\":3,\"apps\":{\"android\":7},\"days\":[{\"date\":\"2026-12-18\",\"lessons\":["
            + lesson(2, "10:15", "11:50", "Картография", "ok") + ","
            + lesson(1, "08:30", "10:05", "Геодезия", "cancelled") + "]}]}";

    @Test
    public void parsesServerPayload() throws Exception {
        Schedule s = Schedule.parse(PAYLOAD);
        assertEquals("ПГ-21", s.group);
        assertEquals(3, s.hwPending);
        assertEquals(7, s.androidVersion);
        assertEquals(2, s.lessons.size());
        assertEquals("Геодезия", s.lessons.get(0).subject); // отсортировано по времени
        assertTrue(s.lessons.get(0).cancelled());
        assertEquals("301", s.lessons.get(0).room);
        assertEquals(Preview.at("2026-12-18T10:15"), s.lessons.get(1).startMs);
    }

    @Test
    public void oldServerWithoutAppsField() throws Exception {
        assertEquals(0, Schedule.parse(PAYLOAD.replace("\"apps\":{\"android\":7},", "")).androidVersion);
        assertEquals(0, Schedule.parse(PAYLOAD.replace("{\"android\":7}", "\"мусор\"")).androidVersion);
    }

    @Test
    public void backgroundVersion() throws Exception {
        assertEquals(0, Schedule.parse(PAYLOAD).bg);                          // нет поля — рельеф
        String with = PAYLOAD.replace("\"hw_pending\":3,", "\"hw_pending\":3,\"bg\":1766000000123,");
        assertEquals(1766000000123L, Schedule.parse(with).bg);
        assertEquals(0, Schedule.parse(with.replace("1766000000123", "-5")).bg);
        assertEquals(0, Schedule.parse(with.replace("1766000000123", "\"мусор\"")).bg);
    }

    @Test
    public void message() throws Exception {
        Schedule s = Schedule.parse("{\"v\":1,\"message\":{\"title\":\"Код больше не действует\",\"text\":\"Откройте бота\"}}");
        assertTrue(s.isMessage());
        assertEquals("Код больше не действует", s.messageTitle);
    }

    @Test
    public void skipsBrokenLessons() throws Exception {
        String bad = "{\"days\":[{\"date\":\"x\",\"lessons\":[]},{\"date\":\"2026-12-18\",\"lessons\":["
                + "{\"subject\":\"без времени\"},"
                + "{\"starts_at\":\"2026-12-18T10:00:00+07:00\",\"ends_at\":\"2026-12-18T09:00:00+07:00\"},"
                + "5,null," + lesson(1, "08:30", "10:05", "Геодезия", "ok") + "]}]}";
        Schedule s = Schedule.parse(bad);
        assertEquals(1, s.lessons.size());
        assertEquals("", s.group);
    }

    @Test
    public void clipsHugeStrings() throws Exception {
        String big = new String(new char[5000]).replace('\0', 'Ж');
        Schedule s = Schedule.parse(PAYLOAD.replace("Картография", big));
        assertEquals(120, s.lessons.get(1).subject.length());
    }

    @Test(expected = JSONException.class)
    public void rejectsNotSchedule() throws Exception {
        Schedule.parse("{\"ok\":true}");
    }

    @Test(expected = JSONException.class)
    public void rejectsHtml() throws Exception {
        Schedule.parse("<html>502</html>");
    }
}
