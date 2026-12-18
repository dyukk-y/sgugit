package com.sgugitbot.widget.core;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

import java.time.LocalDate;

import org.junit.Test;

/** Какая пара главная и куда ведёт нажатие — те же случаи, что в тестах бота (tests/test_widget.py). */
public class ModelTest {
    static long at(String local) {
        return Preview.at(local);
    }

    // 2026-12-18 — пятница: 4 пары, четвёртая отменена; суббота — 2 пары; воскресенье пусто.
    static Schedule demo(String local) {
        return Demo.schedule(at(local));
    }

    @Test
    public void duringLessonShowsItAsNow() {
        long now = at("2026-12-18T09:20");
        Model m = new Model(demo("2026-12-18T09:20"), now);
        assertEquals(Model.State.NOW, m.state);
        assertEquals("Геодезия", m.hero.subject);
        assertSame(m.hero, m.current);
        assertEquals("d20261218", m.tapPayload());
    }

    @Test
    public void breakShowsNextToday() {
        long now = at("2026-12-18T12:00");
        Model m = new Model(Demo.schedule(now), now);
        assertEquals(Model.State.NEXT, m.state);
        assertEquals("Высшая математика", m.hero.subject);
        assertTrue(m.hero.changed());
        assertEquals(LocalDate.of(2026, 12, 18), m.day);
    }

    @Test
    public void cancelledLastLessonDoesNotKeepTheDay() {
        // После третьей пары остаётся только отменённая — показываем завтра.
        long now = at("2026-12-18T14:30");
        Model m = new Model(Demo.schedule(now), now);
        assertEquals(Model.State.LATER, m.state);
        assertEquals(LocalDate.of(2026, 12, 19), m.day);
        assertEquals("Картография", m.hero.subject);
        assertEquals("d20261219", m.tapPayload());
    }

    @Test
    public void eveningJumpsToNextDayWithLessons() {
        long now = at("2026-12-19T20:00"); // суббота вечером, в воскресенье пар нет
        Model m = new Model(Demo.schedule(now), now);
        assertEquals(LocalDate.of(2026, 12, 21), m.day);
        assertEquals(Model.State.LATER, m.state);
    }

    @Test
    public void emptyScheduleTapsNextDay() {
        Model m = new Model(new Schedule(), at("2026-12-18T10:00"));
        assertEquals(Model.State.EMPTY, m.state);
        assertNull(m.hero);
        assertEquals("dn", m.tapPayload());
    }

    @Test
    public void listKeepsCancelledButCountSkipsIt() {
        long now = at("2026-12-18T09:00");
        Model m = new Model(Demo.schedule(now), now);
        assertEquals(4, m.list.size());
        assertEquals(3, m.countOn(LocalDate.of(2026, 12, 18)));
        assertEquals(2, m.after.size());
    }

    @Test
    public void forceNextSkipsToday() {
        long now = at("2026-12-18T09:20");
        Model m = new Model(Demo.schedule(now), now, true);
        assertEquals(LocalDate.of(2026, 12, 19), m.day);
        assertNull(m.current);
    }

    @Test
    public void redrawAtLessonBoundaries() {
        long now = at("2026-12-18T09:40");
        Model m = new Model(Demo.schedule(now), now);
        assertEquals(at("2026-12-18T10:05") + 5_000L, m.nextRedraw());
        long late = at("2026-12-18T23:50");
        Model n = new Model(Demo.schedule(late), late);
        assertEquals(at("2026-12-19T00:00") + 35_000L, n.nextRedraw());
        long idle = at("2026-12-20T09:00");
        Model o = new Model(Demo.schedule(idle), idle);
        assertEquals(idle + 30 * 60_000L + 5_000L, o.nextRedraw());
    }

    @Test
    public void redrawNeverSoonerThanAMinute() {
        long now = at("2026-12-18T10:04:30");
        Model m = new Model(Demo.schedule(now), now);
        assertTrue(m.nextRedraw() >= now + 60_000L);
    }
}
