package com.sgugitbot.widget.core;

import java.time.Instant;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;

/**
 * Что показать сейчас: какая пара главная, какой день, что после неё.
 * Та же логика, что у виджета iPhone (buildModel), и та же, что у бота при нажатии:
 * сегодня — пока пары ещё будут, потом — ближайший день с парами.
 */
public final class Model {
    public enum State { NOW, NEXT, LATER, EMPTY }

    public final long now;
    public final LocalDate today, day;
    public final Schedule.Lesson current, hero, nextDay;
    public final State state;
    /** Пары показанного дня (с отменёнными), пары после главной в тот же день, все неотменённые. */
    public final List<Schedule.Lesson> list = new ArrayList<Schedule.Lesson>(),
            after = new ArrayList<Schedule.Lesson>(), live = new ArrayList<Schedule.Lesson>();

    public Model(Schedule s, long now) {
        this(s, now, false);
    }

    /** forceNext — показывать следующий учебный день, даже если сегодня пары ещё будут. */
    public Model(Schedule s, long now, boolean forceNext) {
        this.now = now;
        this.today = Instant.ofEpochMilli(now).atZone(Schedule.ZONE).toLocalDate();
        for (Schedule.Lesson l : s.lessons) if (!l.cancelled()) live.add(l);
        Schedule.Lesson cur = null, next = null;
        boolean todayLeft = false;
        for (Schedule.Lesson l : live) {
            if (cur == null && l.startMs <= now && now < l.endMs) cur = l;
            if (next == null && l.startMs > now) next = l;
            if (l.date.equals(today) && l.endMs > now) todayLeft = true;
        }
        LocalDate d = todayLeft ? today : next != null ? next.date : today;
        Schedule.Lesson h = cur != null ? cur : next;
        if (forceNext) {
            Schedule.Lesson n = null;
            for (Schedule.Lesson l : live) if (l.date.isAfter(today)) { n = l; break; }
            d = n != null ? n.date : today.plusDays(1);
            h = n;
            cur = null;
        }
        this.current = cur;
        this.day = d;
        this.hero = h;
        if (h == null) state = State.EMPTY;
        else if (h == cur) state = State.NOW;
        else if (h.date.equals(today)) state = State.NEXT;
        else state = State.LATER;
        for (Schedule.Lesson l : s.lessons) if (l.date.equals(d)) list.add(l);
        if (h != null) for (Schedule.Lesson l : live) if (l.date.equals(h.date) && l.startMs >= h.endMs) after.add(l);
        Schedule.Lesson nd = null;
        for (Schedule.Lesson l : live) if (l.date.isAfter(d)) { nd = l; break; }
        this.nextDay = nd;
    }

    public int countOn(LocalDate date) {
        int n = 0;
        for (Schedule.Lesson l : live) if (l.date.equals(date)) n++;
        return n;
    }

    /** Когда перерисовать виджет: начало или конец ближайшей пары, полночь, но не реже раза в 30 минут. */
    public long nextRedraw() {
        long best = now + 30 * 60_000L;
        if (current != null) best = Math.min(best, current.endMs);
        for (Schedule.Lesson l : live) if (l.startMs > now) { best = Math.min(best, l.startMs); break; }
        long midnight = today.plusDays(1).atStartOfDay(Schedule.ZONE).toInstant().toEpochMilli() + 30_000L;
        best = Math.min(best, midnight);
        return Math.max(best + 5_000L, now + 60_000L);
    }

    /** Ссылка в бота для нажатия: этот день (бот сам перепроверит, не закончились ли пары). */
    public String tapPayload() {
        if (hero == null) return "dn";
        return "d" + day.toString().replace("-", "");
    }
}
