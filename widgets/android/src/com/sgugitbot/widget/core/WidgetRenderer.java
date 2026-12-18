package com.sgugitbot.widget.core;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;

/**
 * Раскладка виджета: маленький (2×2), средний (4×2) и большой (4×4), как у iPhone.
 * Все размеры — в dp, на холст уходят умноженными на scale.
 */
public final class WidgetRenderer {
    public static final String BOT = "SgugitScheduleBot";

    public enum Size { SMALL, MEDIUM, LARGE }

    public enum Source { LIVE, CACHE, DEMO }

    /** Что получилось: куда ведёт нажатие и где стоит живой счётчик (в пикселях). */
    public static final class Result {
        public String tap = "dn";
        public long timerUntil;
        public float timerX, timerBaseline, timerSize;
        public int timerColor;
        public long nextRedraw;
        public String description = "";
    }

    public static Size sizeFor(float wDp, float hDp) {
        if (wDp < 250) return Size.SMALL;
        if (hDp < 230) return Size.MEDIUM;
        return Size.LARGE;
    }

    private final Gfx g;
    private final float s, W, H;
    private final Palette p;
    private final Schedule data;
    private final Source src;
    private final long now;
    private final Result res = new Result();

    private WidgetRenderer(Gfx g, float scale, Palette p, Schedule data, Source src, long now) {
        this.g = g;
        this.s = scale;
        this.W = g.width() / scale;
        this.H = g.height() / scale;
        this.p = p;
        this.data = data;
        this.src = src;
        this.now = now;
    }

    public static Result render(Gfx g, float scale, Palette p, Schedule data, Source src, long now, boolean forceNext) {
        WidgetRenderer r = new WidgetRenderer(g, scale, p, data, src, now);
        r.draw(forceNext);
        return r.res;
    }

    private void draw(boolean forceNext) {
        Size size = sizeFor(W, H);
        float[] peak = size == Size.SMALL ? new float[]{0.84f, 0.14f}
                : size == Size.MEDIUM ? new float[]{0.9f, 0.18f} : new float[]{0.84f, 0.1f};
        Relief.draw(g, p, W, H, s, "sgugit-" + size.name().toLowerCase(Locale.ROOT), peak[0], peak[1],
                size == Size.LARGE, now);
        res.nextRedraw = now + 30 * 60_000L;
        if (data.isMessage()) {
            message(size == Size.SMALL);
            res.tap = "menu";
            res.description = data.messageTitle + ". " + data.messageText;
            return;
        }
        Model m = new Model(data, now, forceNext);
        res.tap = m.tapPayload();
        res.nextRedraw = m.nextRedraw();
        res.description = describe(m);
        if (size == Size.SMALL) small(m);
        else if (size == Size.MEDIUM) medium(m);
        else large(m);
    }

    // ── примитивы ──────────────────────────────────────────────
    private void text(String t, float x, float baseline, float size, int weight, int color) {
        g.drawText(t, x * s, baseline * s, size * s, weight, color);
    }

    private float tw(String t, float size, int weight) {
        return Text.width(g, s, t, size, weight);
    }

    private static float base(float top, float size) {
        return top + size * 0.95f;
    }

    /** Текст, прижатый к правому краю right. */
    private void textRight(String t, float right, float baseline, float size, int weight, int color) {
        text(t, right - tw(t, size, weight), baseline, size, weight, color);
    }

    private String stateText(Model m) {
        if (m.state == Model.State.NOW) return "Сейчас";
        if (m.state == Model.State.NEXT) return "Далее";
        return Words.cap(Words.dayName(m.hero.date, m.today));
    }

    private int stateColor(Model m) {
        return m.state == Model.State.NOW ? p.red : m.state == Model.State.NEXT ? p.blue : p.ink2;
    }

    private static String whenText(Model m) {
        return m.state == Model.State.NOW ? "до " + m.hero.end : "в " + m.hero.start;
    }

    private String status() {
        if (src == Source.DEMO) return "пример";
        if (src == Source.CACHE) return "нет сети";
        if (data.updatedMs > 0) {
            SimpleDateFormat f = new SimpleDateFormat("HH:mm", Locale.ROOT);
            f.setTimeZone(TimeZone.getTimeZone(Schedule.ZONE));
            return "обновлено " + f.format(new Date(data.updatedMs));
        }
        return "";
    }

    /** Подпись: аватарка и @SgugitScheduleBot слева, состояние данных справа. */
    private void signature(float x, float right, float top, boolean withStatus) {
        g.drawAvatar(x * s, top * s, 16 * s);
        String[] o = new String[1];
        String st = withStatus ? status() : "";
        float stW = st.isEmpty() ? 0 : tw(st, 10, Gfx.MEDIUM) + 8;
        float sz = Text.one(g, s, "@" + BOT, right - x - 21 - stW, 10, Gfx.SEMIBOLD, 0.8f, o);
        text(o[0], x + 21, top + 11.5f, sz, Gfx.SEMIBOLD, p.ink2);
        if (!st.isEmpty()) textRight(st, right, top + 11.5f, 10, Gfx.MEDIUM, src == Source.CACHE ? p.red : p.ink3);
    }

    /** «Где»: знак пункта ГГС, «ауд.» и номер крупно; справа — время. Возвращает высоту строки. */
    private float whereRow(Schedule.Lesson l, Model m, float x, float right, float top, float icon, float size, boolean time) {
        boolean changed = "changed".equals(l.status);
        int color = changed ? p.red : p.ink;
        float mid = top + size * 0.62f;
        Relief.point(g, (x + icon / 2) * s, mid * s, icon * s, icon * 0.12f * s, color);
        float cx = x + icon + 5;
        String room = l.room.isEmpty() ? "—" : l.room;
        boolean num = Character.isDigit(room.charAt(0));
        String when = time ? whenText(m) : "";
        float whenW = when.isEmpty() ? 0 : tw(when, size * 0.72f, Gfx.SEMIBOLD) + 8;
        float bl = top + size * 0.98f;
        if (num) {
            text("ауд.", cx, bl, size * 0.62f, Gfx.SEMIBOLD, p.ink2);
            cx += tw("ауд.", size * 0.62f, Gfx.SEMIBOLD) + 5;
        }
        String[] o = new String[1];
        float rs = Text.one(g, s, room, right - cx - whenW, num ? size : size * 0.8f, num ? Gfx.HEAVY : Gfx.BOLD, 0.6f, o);
        text(o[0], cx, bl, rs, num ? Gfx.HEAVY : Gfx.BOLD, color);
        if (!when.isEmpty()) textRight(when, right, bl, size * 0.72f, Gfx.SEMIBOLD, p.ink2);
        return size * 1.25f;
    }

    /** Заголовок, предмет и вид занятия главной пары. Возвращает нижнюю границу. */
    private float hero(Model m, float x, float right, float top, float label, float subj, int maxLines, float meta,
                       float gap, boolean whenTop, boolean teacher, float limit) {
        Schedule.Lesson l = m.hero;
        float bl = base(top, label);
        text(stateText(m), x, bl, label, Gfx.BOLD, stateColor(m));
        if (whenTop) textRight(whenText(m), right, bl, label, Gfx.BOLD, p.ink);
        else if (l.num > 0) textRight(l.num + " пара", right, bl, label - 1, Gfx.SEMIBOLD, p.ink3);
        float y = top + label * 1.2f + gap;
        float lh = subj * 1.12f;
        int lines = Math.max(1, Math.min(maxLines, (int) ((limit - y - meta * 1.4f) / lh)));
        Text t = Text.fit(g, s, l.title(), right - x, subj, Gfx.BOLD, lines, 0.72f);
        float tlh = t.size * 1.12f;
        for (String ln : t.lines) {
            text(ln, x, base(y, t.size), t.size, Gfx.BOLD, p.ink);
            y += tlh;
        }
        y += 2;
        String k = Words.kindName(l.kind);
        if (teacher && !l.teacher.isEmpty()) k = k + ", " + l.teacher;
        String[] o = new String[1];
        float ks = Text.one(g, s, k, right - x, meta, Gfx.SEMIBOLD, 0.85f, o);
        text(o[0], x, base(y, ks), ks, Gfx.SEMIBOLD, p.kind(l.kind));
        return y + meta * 1.3f;
    }

    // ── размеры ────────────────────────────────────────────────
    private void small(Model m) {
        float x = 14, right = W - 14, sig = H - 12 - 16;
        if (m.hero == null) { empty(m, true); return; }
        float whereTop = sig - 8 - 20 * 1.25f;
        hero(m, x, right, 14, 12, 18, 3, 11.5f, 4, true, false, whereTop - 2);
        whereRow(m.hero, m, x, right, whereTop, 13, 20, false);
        signature(x, right, sig, false);
    }

    private void medium(Model m) {
        float x = 15, right = W - 15, sig = H - 12 - 16;
        if (m.hero == null) { empty(m, false); return; }
        float content = right - x;
        float leftW = (content - 29) * 0.56f;
        float bodyTop = 14, bodyBottom = sig - 6;
        float whereTop = bodyBottom - 19 * 1.25f;
        hero(m, x, x + leftW, bodyTop, 12, 18, 2, 11.5f, 4, false, false, whereTop - 2);
        whereRow(m.hero, m, x, x + leftW, whereTop, 13, 19, true);

        float rx = x + leftW + 14;
        g.fillRect(rx * s, bodyTop * s, Math.max(1, s), (bodyBottom - bodyTop) * s, p.rule);
        float cx = rx + 15, cr = right;
        List<Schedule.Lesson> rest = m.after;
        float y = bodyTop;
        String head = !rest.isEmpty()
                ? (m.hero.date.equals(m.today) ? "Потом сегодня" : "Потом " + Words.dayName(m.hero.date, m.today))
                : "Больше пар нет";
        text(head, cx, base(y, 11.5f), 11.5f, Gfx.BOLD, p.ink2);
        y += 11.5f * 1.2f + 7;
        String[] o = new String[1];
        int shown = 0;
        for (Schedule.Lesson l : rest) {
            if (y + 31 > bodyBottom || shown == 3) break;
            float ss = Text.one(g, s, l.title(), cr - cx, 13, Gfx.SEMIBOLD, 0.8f, o);
            text(o[0], cx, base(y, 13), ss, Gfx.SEMIBOLD, p.ink);
            y += 16;
            g.fillCircle((cx + 3) * s, (y + 6) * s, 3 * s, p.kind(l.kind));
            String meta = l.start + ", ауд. " + (l.room.isEmpty() ? "—" : l.room);
            float ms = Text.one(g, s, meta, cr - cx - 10, 11, Gfx.MEDIUM, 0.85f, o);
            text(o[0], cx + 10, base(y, 11), ms, Gfx.MEDIUM, l.changed() ? p.red : p.ink2);
            y += 14 + 7;
            shown++;
        }
        if (rest.isEmpty() && m.nextDay != null) {
            String nd = Words.cap(Words.dayName(m.nextDay.date, m.today)) + " с " + m.nextDay.start;
            float ns = Text.one(g, s, nd, cr - cx, 12, Gfx.SEMIBOLD, 0.8f, o);
            text(o[0], cx, base(y, 12), ns, Gfx.SEMIBOLD, p.ink);
            y += 16;
            Text t = Text.fit(g, s, m.nextDay.title(), cr - cx, 12, Gfx.SEMIBOLD, 2, 0.85f);
            for (String ln : t.lines) {
                text(ln, cx, base(y, t.size), t.size, Gfx.SEMIBOLD, p.ink2);
                y += t.size * 1.2f;
            }
        }
        signature(x, right, sig, true);
    }

    private void large(Model m) {
        float x = 16, right = W - 16, sig = H - 12 - 16;
        String[] o = new String[1];
        float ts = Text.one(g, s, Words.dayTitle(m.hero != null ? m.day : m.today), right - x, 18, Gfx.BOLD, 0.8f, o);
        text(o[0], x, base(16, ts), ts, Gfx.BOLD, p.ink);
        float y = 16 + 22;
        String meta = data.group;
        if (!data.parity.isEmpty()) meta = (meta.isEmpty() ? "" : meta + ", ") + data.parity + " неделя";
        if (!meta.isEmpty()) {
            text(meta, x, base(y, 11.5f), 11.5f, Gfx.MEDIUM, p.ink2);
            y += 15;
        }
        if (m.hero == null) {
            float mid = (y + sig) / 2 - 20;
            text("Пар нет", x, base(mid, 24), 24, Gfx.BOLD, p.ink);
            text("В ближайшие две недели занятий не найдено", x, base(mid + 32, 13), 13, Gfx.MEDIUM, p.ink2);
            signature(x, right, sig, true);
            return;
        }
        Schedule.Lesson L = m.hero;
        y += 14;
        y = hero(m, x, right, y, 13, 22, 2, 12, 3, false, true, y + 13 * 1.2f + 3 + 22 * 1.12f * 2 + 12 * 1.4f);
        y += 5;
        y += whereRow(L, m, x, right, y, 15, 22, true);
        boolean soon = m.state == Model.State.NOW || (m.state == Model.State.NEXT && L.startMs - now < 3 * 3600_000L);
        if (soon) {
            String lab = m.state == Model.State.NOW ? "До конца пары" : "До начала";
            float bl = base(y, 11.5f);
            text(lab, x, bl, 11.5f, Gfx.MEDIUM, p.ink2);
            float tx = x + tw(lab, 11.5f, Gfx.MEDIUM) + 4;
            long until = m.state == Model.State.NOW ? L.endMs : L.startMs;
            g.drawTimer(until, now, tx * s, bl * s, 11.5f * s, Gfx.BOLD, p.ink);
            res.timerUntil = until;
            res.timerX = tx * s;
            res.timerBaseline = bl * s;
            res.timerSize = 11.5f * s;
            res.timerColor = p.ink;
            y += 15;
        }
        if (L.changed() && !L.note.isEmpty()) {
            float ns = Text.one(g, s, "Изменение: " + L.note, right - x, 11.5f, Gfx.SEMIBOLD, 0.85f, o);
            text(o[0], x, base(y, 11.5f), ns, Gfx.SEMIBOLD, p.red);
            y += 15;
        }
        y += 9;
        g.fillRect(x * s, y * s, (right - x) * s, Math.max(1, s), p.rule);
        y += 10;

        float bottomTop = sig - 7 - 15;
        int fit = Math.max(0, (int) ((bottomTop - 4 - y + 8) / 24));
        List<Schedule.Lesson> list = m.list;
        int n = Math.min(list.size(), fit);
        boolean more = list.size() > n && n > 0;
        if (more) n--;
        for (int i = 0; i < n; i++) {
            station(list.get(i), m, x, right, y);
            y += 24;
        }
        if (more) text("ещё " + Words.pairs(list.size() - n), x + 19, base(y, 12), 12, Gfx.MEDIUM, p.ink3);

        if (m.nextDay != null) {
            String nd = Words.cap(Words.dayName(m.nextDay.date, m.today)) + " " + Words.pairs(m.countOn(m.nextDay.date))
                    + " с " + m.nextDay.start;
            float hwW = data.hwPending > 0 ? tw("Задания: " + data.hwPending, 11.5f, Gfx.MEDIUM) + 10 : 0;
            float ns = Text.one(g, s, nd, right - x - hwW, 11.5f, Gfx.MEDIUM, 0.85f, o);
            text(o[0], x, base(bottomTop, 11.5f), ns, Gfx.MEDIUM, p.ink2);
        }
        if (data.hwPending > 0) textRight("Задания: " + data.hwPending, right, base(bottomTop, 11.5f), 11.5f, Gfx.MEDIUM, p.ink2);
        signature(x, right, sig, true);
    }

    /** Строка пары в журнале дня: знак, время, предмет, аудитория. */
    private void station(Schedule.Lesson l, Model m, float x, float right, float top) {
        boolean isNow = m.current == l;
        boolean dim = (!isNow && l.endMs <= now) || l.cancelled();
        float bl = base(top, 13.5f);
        int ic = isNow ? p.red : dim ? p.ink3 : p.kind(l.kind);
        Relief.point(g, (x + 5.5f) * s, (top + 8.5f) * s, 11 * s, 1.3f * s, ic);
        text(l.start, x + 19, bl, 12.5f, Gfx.SEMIBOLD, isNow ? p.ink : dim ? p.ink3 : p.ink2);
        float roomW = l.cancelled() ? 66 : 50;
        float sx = x + 19 + 38 + 8;
        String[] o = new String[1];
        float ss = Text.one(g, s, l.title(), right - roomW - 6 - sx, 13.5f, isNow ? Gfx.BOLD : Gfx.SEMIBOLD, 0.85f, o);
        text(o[0], sx, bl, ss, isNow ? Gfx.BOLD : Gfx.SEMIBOLD, dim ? p.ink3 : p.ink);
        if (l.cancelled()) {
            textRight("отменена", right, bl, 12, Gfx.SEMIBOLD, p.ink3);
            return;
        }
        String room = l.room.isEmpty() ? "—" : l.room;
        int w = isNow || l.changed() ? Gfx.BOLD : Gfx.SEMIBOLD;
        float rs = Text.one(g, s, room, roomW, 12.5f, w, 0.7f, o);
        textRight(o[0], right, bl, rs, w, l.changed() ? p.red : dim ? p.ink3 : p.ink2);
    }

    private void empty(Model m, boolean small) {
        float x = 14, right = W - 14, sig = H - 12 - 16;
        float mid = (14 + sig) / 2 - 18;
        text("Пар нет", x, base(mid, small ? 22 : 24), small ? 22 : 24, Gfx.BOLD, p.ink);
        text("в ближайшие две недели", x, base(mid + 30, 12.5f), 12.5f, Gfx.MEDIUM, p.ink2);
        signature(x, right, sig, !small);
    }

    private void message(boolean small) {
        float x = 14, right = W - 14, sig = H - 12 - 16;
        Text t = Text.fit(g, s, data.messageTitle, right - x, small ? 15 : 17, Gfx.BOLD, 3, 0.8f);
        Text b = Text.fit(g, s, data.messageText, right - x, small ? 11.5f : 12.5f, Gfx.REGULAR, small ? 4 : 3, 0.85f);
        float h = t.lines.size() * t.size * 1.18f + 4 + b.lines.size() * b.size * 1.3f;
        float y = Math.max(14, (14 + sig - h) / 2);
        for (String ln : t.lines) { text(ln, x, base(y, t.size), t.size, Gfx.BOLD, p.ink); y += t.size * 1.18f; }
        y += 4;
        for (String ln : b.lines) {
            if (y + b.size > sig - 4) break;
            text(ln, x, base(y, b.size), b.size, Gfx.REGULAR, p.ink2);
            y += b.size * 1.3f;
        }
        signature(x, right, sig, false);
    }

    /** Текст для TalkBack: виджет — картинка, поэтому смысл проговариваем словами. */
    private String describe(Model m) {
        if (m.hero == null) return "Пар нет в ближайшие две недели";
        Schedule.Lesson l = m.hero;
        String room = l.room.isEmpty() ? "" : ", аудитория " + l.room;
        return stateText(m) + ": " + l.subject + ", " + Words.kindName(l.kind) + room + ", " + l.start + "–" + l.end;
    }
}
