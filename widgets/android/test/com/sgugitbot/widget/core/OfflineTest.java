package com.sgugitbot.widget.core;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import java.time.LocalDate;

import org.junit.Test;

/** Без интернета: сохранённое расписание живёт само — дни, пары, чётность, горизонт. */
public class OfflineTest {
    @Test
    public void horizonFromServerOrFallback() throws Exception {
        String with = ScheduleTest.PAYLOAD.replace("\"hw_pending\":3,", "\"hw_pending\":3,\"horizon\":\"2027-01-01\",");
        assertEquals(LocalDate.parse("2027-01-01"), Schedule.parse(with).coveredUntil());
        // Старый сервер без поля: день обновления + 14.
        assertEquals(LocalDate.parse("2027-01-01"), Schedule.parse(ScheduleTest.PAYLOAD).coveredUntil());
        assertEquals(LocalDate.parse("2027-01-01"), Schedule.parse(with.replace("2027-01-01\"", "мусор\"")).coveredUntil());
    }

    @Test
    public void parityFlipsEveryWeek() throws Exception {
        Schedule s = Schedule.parse(ScheduleTest.PAYLOAD);   // обновлено в пятницу 18.12, неделя нечётная
        assertEquals("нечётная", s.parityOn(LocalDate.parse("2026-12-18")));
        assertEquals("нечётная", s.parityOn(LocalDate.parse("2026-12-20")));   // воскресенье — та же неделя
        assertEquals("чётная", s.parityOn(LocalDate.parse("2026-12-21")));
        assertEquals("нечётная", s.parityOn(LocalDate.parse("2026-12-28")));
        assertEquals("чётная", s.parityOn(LocalDate.parse("2026-12-14").minusDays(1)));   // неделей раньше
        assertEquals("чётная", s.parityOn(LocalDate.parse("2027-01-04")));     // через Новый год
        Schedule none = Schedule.parse(ScheduleTest.PAYLOAD.replace("\"нечётная\"", "null"));
        assertEquals("", none.parityOn(LocalDate.parse("2026-12-21")));
        Schedule odd = Schedule.parse(ScheduleTest.PAYLOAD.replace("\"нечётная\"", "\"верхняя\""));
        assertEquals("верхняя", odd.parityOn(LocalDate.parse("2026-12-21")));   // незнакомое — как есть
    }

    @Test
    public void cachedScheduleRunsTheDayWithoutNetwork() {
        // Скачано в понедельник утром; дальше сети нет — виджет сам переходит между парами и днями.
        long fetched = Preview.at("2026-12-14T07:00");
        Schedule s = Demo.schedule(fetched);
        long[] later = {Preview.at("2026-12-14T09:00"), Preview.at("2026-12-14T19:00"), Preview.at("2026-12-17T10:20")};
        for (long now : later) {
            Model m = new Model(s, now);
            assertNotNull(m.hero);
            assertTrue(m.hero.endMs > now);
        }
        Model thursday = new Model(s, Preview.at("2026-12-17T10:20"));
        assertEquals(LocalDate.parse("2026-12-17"), thursday.day);
    }

    @Test
    public void offlineLabelIsCalmAndEmptyTextIsHonest() {
        long now = Preview.at("2026-12-26T12:00");
        Schedule s = new Schedule();
        s.updatedMs = Preview.at("2026-12-18T09:00");
        s.horizon = LocalDate.parse("2027-01-01");
        AwtGfx g = new AwtGfx(720, 760);
        WidgetRenderer.Result r = WidgetRenderer.render(g, 2, Palette.LIGHT, s, WidgetRenderer.Source.CACHE, now, false);
        assertEquals("Пар нет до 1 января", r.description);
        WidgetRenderer.Result live = WidgetRenderer.render(new AwtGfx(720, 760), 2, Palette.LIGHT, s, WidgetRenderer.Source.LIVE, now, false);
        assertEquals("Пар нет в ближайшие две недели", live.description);
        assertFalse(r.description.contains("нет сети"));
    }
}
