package com.sgugitbot.widget.core;

import java.util.List;
import java.util.Locale;

/**
 * Раскладка виджета: маленький (2×2), средний (4×2) и большой (4×4), как у iPhone.
 * Все размеры — в dp, на холст уходят умноженными на scale.
 *
 * Главное на виджете — номер аудитории: его ищут глазами на бегу по коридору,
 * поэтому он самый крупный. Время, предмет и вид занятия — под ним, по убыванию.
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
    private final Size size;
    private final Palette p;
    private final Schedule data;
    private final Source src;
    private final long now;
    private final Look look;
    private final Result res = new Result();

    private WidgetRenderer(Gfx g, float scale, Palette p, Schedule data, Source src, long now, Look look) {
        this.g = g;
        this.look = look;
        // Размер виджета — по настоящим dp; крупный текст — тот же виджет, нарисованный «ближе»:
        // всё крупнее, а раскладка сама ужимается под меньшую ширину в dp.
        this.size = sizeFor(g.width() / scale, g.height() / scale);
        this.s = scale * look.textScale();
        this.W = g.width() / s;
        this.H = g.height() / s;
        this.p = p.withAccent(look.accentColor(p.dark));
        this.data = data;
        this.src = src;
        this.now = now;
    }

    public static Result render(Gfx g, float scale, Palette p, Schedule data, Source src, long now, boolean forceNext) {
        return render(g, scale, p, data, src, now, forceNext, new Look());
    }

    public static Result render(Gfx g, float scale, Palette p, Schedule data, Source src, long now, boolean forceNext,
                                Look look) {
        WidgetRenderer r = new WidgetRenderer(g, scale, p, data, src, now, look != null ? look : new Look());
        r.draw(forceNext);
        return r.res;
    }

    private void draw(boolean forceNext) {
        background(size);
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

    /**
     * Фон: по умолчанию — живой рельеф; если человек поставил своё фото, телефон уже
     * нарисовал его на холсте, а здесь поверх ложится затемнение, чтобы белый текст читался.
     */
    private void background(Size size) {
        float alpha = Math.max(0, Math.min(100, look.opacity)) / 100f;
        if (alpha <= 0) return;                    // прозрачный виджет: видны обои
        boolean layer = alpha < 1;
        if (layer) g.beginLayer(alpha);
        try {
            backgroundOpaque(size);
        } finally {
            if (layer) g.endLayer();
        }
    }

    private void backgroundOpaque(Size size) {
        if (p.photo) {
            g.drawBackdrop();
            int h = g.height(), step = Math.max(1, Math.round(s));
            for (int y = 0; y < h; y += step) {
                float t = y / (float) h;
                g.fillRect(0, y, g.width(), Math.min(step, h - y), Palette.alpha(0xFF000000, 0.34f + 0.26f * t));
            }
            return;
        }
        if (look.back == Look.BACK_PLAIN) {
            g.fillRect(0, 0, g.width(), g.height(), p.bg);
            return;
        }
        float[] peak = size == Size.SMALL ? new float[]{0.84f, 0.14f}
                : size == Size.MEDIUM ? new float[]{0.9f, 0.18f} : new float[]{0.84f, 0.1f};
        Relief.draw(g, p, W, H, s, "sgugit-" + size.name().toLowerCase(Locale.ROOT), peak[0], peak[1],
                size == Size.LARGE, now);
    }

    // ── примитивы ──────────────────────────────────────────────
    private void text(String t, float x, float baseline, float size, int weight, int color) {
        g.drawText(t, x * s, baseline * s, size * s, weight, color);
    }

    private float tw(String t, float size, int weight) {
        return Text.width(g, s, t, size, weight);
    }

    /** Базовая линия строки, чей верх — top. */
    private static float base(float top, float size) {
        return top + size * 0.95f;
    }

    private void textRight(String t, float right, float baseline, float size, int weight, int color) {
        text(t, right - tw(t, size, weight), baseline, size, weight, color);
    }

    /** Одна строка, ужатая в ширину: сначала мельче, потом многоточие. */
    private void fitText(String t, float x, float baseline, float maxW, float size, int weight, int color, float minScale) {
        String[] o = new String[1];
        float sz = Text.one(g, s, t, maxW, size, weight, minScale, o);
        text(o[0], x, baseline, sz, weight, color);
    }

    private String stateText(Model m) {
        if (m.state == Model.State.NOW) return "Сейчас";
        if (m.state == Model.State.NEXT) return "Далее";
        return Words.cap(Words.dayName(m.hero.date, m.today));
    }

    /** Акцентом помечено только то, что идёт прямо сейчас. */
    private int stateColor(Model m) {
        return m.state == Model.State.NOW ? p.accent : m.state == Model.State.LATER ? p.ink2 : p.ink;
    }

    private static String span(Schedule.Lesson l) {
        return l.start + "–" + l.end;
    }

    private static String whenText(Model m) {
        return m.state == Model.State.NOW ? "до " + m.hero.end : "в " + m.hero.start;
    }

    private static String room(Schedule.Lesson l) {
        return l.room.isEmpty() ? "—" : l.room;
    }

    /**
     * Пометка вместо подписи бота: «без сети» — показано сохранённое расписание. Оно верное
     * (пары, время, чётность виджет считает сам), поэтому пометка спокойная, серая.
     */
    private String status() {
        return src == Source.CACHE ? "без сети" : "";
    }

    private int statusColor() {
        return p.ink3;
    }

    /** Аватарка бота в правом нижнем углу (маленький виджет, узкие места). */
    private void avatarAt(float right, float baseline) {
        if (look.brand) g.drawAvatar((right - AVATAR) * s, (baseline - BRAND_SIZE * 0.36f - AVATAR / 2) * s, AVATAR * s);
    }

    /** «в ближайшие две недели»; без сети — до какого дня расписание сохранено. */
    private String horizonText() {
        java.time.LocalDate until = src == Source.CACHE ? data.coveredUntil() : null;
        java.time.LocalDate today = java.time.Instant.ofEpochMilli(now).atZone(Schedule.ZONE).toLocalDate();
        if (until == null || !until.isBefore(today.plusDays(13))) return "в ближайшие две недели";
        return "до " + Words.dayMonth(until);
    }

    // ── Подпись бота: аватарка и @имя, серым и мелко — на месте строки состояния ──
    static final String HANDLE = "@" + BOT;
    private static final float BRAND_SIZE = 10.5f, AVATAR = 14, AVATAR_GAP = 4;

    private float brandWidth() {
        return AVATAR + AVATAR_GAP + tw(HANDLE, BRAND_SIZE, Gfx.MEDIUM);
    }

    /** Подпись с левым краем в x на базовой линии baseline; не шире maxW (иначе только аватарка). */
    private void brand(float x, float baseline, float maxW) {
        if (!look.brand) return;
        float ay = baseline - BRAND_SIZE * 0.36f - AVATAR / 2;
        g.drawAvatar(x * s, ay * s, AVATAR * s);
        float tx = x + AVATAR + AVATAR_GAP;
        if (maxW - AVATAR - AVATAR_GAP >= tw(HANDLE, BRAND_SIZE, Gfx.MEDIUM) * 0.85f) {
            fitText(HANDLE, tx, baseline, maxW - AVATAR - AVATAR_GAP, BRAND_SIZE, Gfx.MEDIUM, p.ink3, 0.85f);
        }
    }

    /** Подпись, прижатая к правому краю right. */
    private void brandRight(float right, float baseline) {
        brand(right - brandWidth(), baseline, brandWidth());
    }

    /** Строка состояния: «Сейчас» слева, время справа. */
    private void stateRow(Model m, float x, float right, float top, float size) {
        float bl = base(top, size);
        String st = stateText(m);
        text(st, x, bl, size, Gfx.SEMIBOLD, stateColor(m));
        String t = span(m.hero);
        float room = right - x - tw(st, size, Gfx.SEMIBOLD) - 8;
        if (tw(t, size, Gfx.MEDIUM) > room) t = whenText(m);
        if (tw(t, size, Gfx.MEDIUM) <= room) textRight(t, right, bl, size, Gfx.MEDIUM, p.ink2);
    }

    /**
     * Аудитория крупно: «ауд.» мелко и номер. Название вместо номера («Спортзал», «Полигон»)
     * набирается мельче, чтобы влезло. Возвращает базовую линию.
     */
    private float roomRow(Schedule.Lesson l, float x, float right, float top, float size) {
        String r = room(l);
        boolean num = Character.isDigit(r.charAt(0));
        int color = l.changed() ? p.red : l.room.isEmpty() ? p.ink3 : p.ink;
        float bl = top + size * 0.86f;
        float cx = x;
        if (num) {
            float ls = Math.max(11, size * 0.34f);
            text("ауд.", cx, bl, ls, Gfx.SEMIBOLD, p.ink2);
            cx += tw("ауд.", ls, Gfx.SEMIBOLD) + Math.max(4, size * 0.12f);
            fitText(r, cx, bl, right - cx, size, Gfx.HEAVY, color, 0.6f);
        } else {
            fitText(r, cx, bl, right - cx, size * 0.66f, Gfx.BOLD, color, 0.6f);
        }
        return bl;
    }

    /** Предмет в несколько строк, сколько поместится до limit. Возвращает низ текста. */
    private float subject(Schedule.Lesson l, float x, float right, float top, float size, int maxLines, float limit) {
        float lh = size * 1.16f;
        int lines = Math.max(1, Math.min(maxLines, (int) ((limit - top) / lh)));
        Text t = Text.fit(g, s, l.title(), right - x, size, Gfx.BOLD, lines, 0.78f);
        float y = top;
        for (String ln : t.lines) {
            text(ln, x, base(y, t.size), t.size, Gfx.BOLD, p.ink);
            y += t.size * 1.16f;
        }
        return y;
    }

    private String meta(Schedule.Lesson l, boolean teacher) {
        String k = Words.kindName(l.kind);
        return teacher && !l.teacher.isEmpty() ? k + ", " + l.teacher : k;
    }

    /**
     * Главная пара. Сверху «где»: состояние, время и аудитория. Снизу «что»: предмет
     * и вид занятия, прижатые к bottom; metaRight оставляет место для пометки справа.
     */
    private void hero(Model m, float x, float right, float metaRight, float top, float bottom, float label,
                      float roomSize, float subj, int maxLines, float metaSize, boolean teacher) {
        Schedule.Lesson l = m.hero;
        stateRow(m, x, right, top, label);
        float bl = roomRow(l, x, right, top + label * 1.25f + 5, roomSize);
        float metaTop = bottom - metaSize * 0.95f;
        float avail = metaTop - 4 - (bl + roomSize * 0.34f);
        int lines = Math.max(1, Math.min(maxLines, (int) (avail / (subj * 1.16f))));
        Text t = Text.fit(g, s, l.title(), right - x, subj, Gfx.BOLD, lines, 0.78f);
        float y = metaTop - 4 - t.lines.size() * t.size * 1.16f;
        for (String ln : t.lines) {
            text(ln, x, base(y, t.size), t.size, Gfx.BOLD, p.ink);
            y += t.size * 1.16f;
        }
        fitText(meta(l, teacher), x, bottom, metaRight - x, metaSize, Gfx.MEDIUM, p.ink2, 0.85f);
    }

    // ── размеры ────────────────────────────────────────────────
    private void small(Model m) {
        float x = 14, right = W - 14, bottom = H - 14;
        if (m.hero == null) { empty(true); return; }
        // Маленький виджет тесный: вместо подписи — только аватарка бота в углу.
        String st = status();
        float corner = !st.isEmpty() ? tw(st, BRAND_SIZE, Gfx.MEDIUM) + 8 : look.brand ? AVATAR + 8 : 0;
        hero(m, x, right, right - corner, 14, bottom, 12.5f, 36, 14.5f, 3, 11.5f, false);
        if (!st.isEmpty()) textRight(st, right, bottom, BRAND_SIZE, Gfx.MEDIUM, statusColor());
        else avatarAt(right, bottom);
    }

    private void medium(Model m) {
        float x = 16, right = W - 16, top = 15, bottom = H - 14;
        if (m.hero == null) { empty(false); return; }
        float leftW = (right - x - 29) * 0.55f;
        hero(m, x, x + leftW, x + leftW, top, bottom, 12.5f, 38, 15, 2, 11.5f, false);

        float rx = x + leftW + 14;
        g.fillRect(rx * s, (top + 1) * s, Math.max(1, s), (bottom - top - 1) * s, p.rule);
        float cx = rx + 15, cr = right;
        String st = status();
        // внизу колонки — подпись бота или «без сети»; без них список занимает всю высоту
        float listBottom = st.isEmpty() && !look.brand ? bottom : bottom - 18;
        List<Schedule.Lesson> rest = m.after;
        String head = !rest.isEmpty()
                ? (m.hero.date.equals(m.today) ? "Потом сегодня" : "Потом " + Words.dayName(m.hero.date, m.today))
                : "Больше пар нет";
        float y = top;
        fitText(head, cx, base(y, 12.5f), cr - cx, 12.5f, Gfx.SEMIBOLD, p.ink3, 0.85f);
        y += 12.5f * 1.25f + 7;
        int shown = 0;
        for (Schedule.Lesson l : rest) {
            if (y + 33 > listBottom + 2 || shown == 3) break;
            float bl = base(y, 13);
            text(l.start, cx, bl, 13, Gfx.SEMIBOLD, p.ink);
            String r = room(l);
            float rw = Math.min(tw(r, 13, Gfx.BOLD), (cr - cx) * 0.45f);
            fitText(r, cr - rw, bl, rw, 13, Gfx.BOLD, l.changed() ? p.red : p.ink, 0.7f);
            y += 17;
            fitText(l.title(), cx, base(y, 12), cr - cx, 12, Gfx.REGULAR, p.ink2, 0.9f);
            y += 16 + 8;
            shown++;
        }
        if (rest.isEmpty() && m.nextDay != null) {
            String nd = Words.cap(Words.dayName(m.nextDay.date, m.today)) + " с " + m.nextDay.start;
            fitText(nd, cx, base(y, 13), cr - cx, 13, Gfx.SEMIBOLD, p.ink, 0.8f);
            y += 18;
            Text t = Text.fit(g, s, m.nextDay.title(), cr - cx, 12, Gfx.REGULAR, 2, 0.85f);
            for (String ln : t.lines) {
                text(ln, cx, base(y, t.size), t.size, Gfx.REGULAR, p.ink2);
                y += t.size * 1.25f;
            }
        }
        if (!st.isEmpty()) fitText(st, cx, bottom, cr - cx, BRAND_SIZE, Gfx.MEDIUM, statusColor(), 0.85f);
        else brand(cx, bottom, cr - cx);
    }

    private void large(Model m) {
        float x = 16, right = W - 16, bottom = H - 14;
        String st = status();
        float stW = st.isEmpty() ? 0 : tw(st, 10.5f, Gfx.MEDIUM) + 10;
        fitText(Words.dayTitle(m.hero != null ? m.day : m.today), x, base(16, 16), right - x - stW, 16, Gfx.BOLD, p.ink, 0.8f);
        if (!st.isEmpty()) textRight(st, right, base(16, 16), 10.5f, Gfx.MEDIUM, statusColor());
        float y = 16 + 21;
        String meta = "";
        if (look.group) {
            meta = data.group;
            String parity = data.parityOn(m.hero != null ? m.day : m.today);
            if (!parity.isEmpty()) meta = (meta.isEmpty() ? "" : meta + ", ") + parity + " неделя";
        }
        // Подпись бота — справа во второй строке: дата в первой строке остаётся во всю ширину.
        if (!meta.isEmpty() || look.brand) {
            float bw = look.brand ? brandWidth() : 0;
            boolean full = look.brand && right - x - bw - 10 >= Math.min(tw(meta, 12, Gfx.MEDIUM), (right - x) * 0.4f);
            float metaW = right - x - (full ? bw + 10 : look.brand ? AVATAR + 10 : 0);
            if (!meta.isEmpty()) fitText(meta, x, base(y, 12), metaW, 12, Gfx.MEDIUM, p.ink2, 0.85f);
            if (full) brandRight(right, base(y, 12));
            else avatarAt(right, base(y, 12));
            y += 16;
        } else {
            y -= 2;
        }
        if (m.hero == null) {
            float mid = (y + bottom) / 2 - 20;
            text("Пар нет", x, base(mid, 24), 24, Gfx.BOLD, p.ink);
            fitText(Words.cap(horizonText()) + " занятий не найдено", x, base(mid + 32, 13), right - x, 13, Gfx.MEDIUM, p.ink2, 0.8f);
            return;
        }
        Schedule.Lesson L = m.hero;
        y += 14;
        stateRow(m, x, right, y, 13);
        y += 13 * 1.25f + 5;
        float bl = roomRow(L, x, right, y, 46);
        y = subject(L, x, right, bl + 46 * 0.3f, 19, 2, bl + 46 * 0.3f + 19 * 1.16f * 2);
        y += 3;
        fitText(meta(L, look.teacher), x, base(y, 12.5f), right - x, 12.5f, Gfx.MEDIUM, p.ink2, 0.85f);
        y += 12.5f * 1.3f + 3;
        boolean soon = look.timer
                && (m.state == Model.State.NOW || (m.state == Model.State.NEXT && L.startMs - now < 3 * 3600_000L));
        if (soon) {
            String lab = m.state == Model.State.NOW ? "До конца пары" : "До начала";
            float tb = base(y, 12.5f);
            text(lab, x, tb, 12.5f, Gfx.MEDIUM, p.ink2);
            float tx = x + tw(lab, 12.5f, Gfx.MEDIUM) + 5;
            long until = m.state == Model.State.NOW ? L.endMs : L.startMs;
            int tc = m.state == Model.State.NOW ? p.accent : p.ink;
            g.drawTimer(until, now, tx * s, tb * s, 12.5f * s, Gfx.BOLD, tc);
            res.timerUntil = until;
            res.timerX = tx * s;
            res.timerBaseline = tb * s;
            res.timerSize = 12.5f * s;
            res.timerColor = tc;
            y += 17;
        }
        if (L.changed() && !L.note.isEmpty()) {
            fitText("Изменение: " + L.note, x, base(y, 12), right - x, 12, Gfx.SEMIBOLD, p.red, 0.85f);
            y += 16;
        }
        y += 8;
        g.fillRect(x * s, y * s, (right - x) * s, Math.max(1, s), p.rule);
        y += 11;

        float footTop = bottom - 12;
        int fit = Math.max(0, (int) ((footTop - 10 - y + 6) / 24));
        List<Schedule.Lesson> list = m.list;
        int n = Math.min(list.size(), fit);
        boolean more = list.size() > n && n > 0;
        if (more) n--;
        for (int i = 0; i < n; i++) {
            row(list.get(i), m, x, right, y);
            y += 24;
        }
        if (more) text("ещё " + Words.pairs(list.size() - n), x + 11, base(y, 12), 12, Gfx.MEDIUM, p.ink3);

        String hw = look.hw && data.hwPending > 0 ? "Задания: " + data.hwPending : "";
        float hwW = hw.isEmpty() ? 0 : tw(hw, 12, Gfx.MEDIUM) + 10;
        if (m.nextDay != null) {
            String nd = Words.cap(Words.dayName(m.nextDay.date, m.today)) + " " + Words.pairs(m.countOn(m.nextDay.date))
                    + " с " + m.nextDay.start;
            fitText(nd, x, bottom, right - x - hwW, 12, Gfx.MEDIUM, p.ink2, 0.85f);
        }
        if (!hw.isEmpty()) textRight(hw, right, bottom, 12, Gfx.MEDIUM, p.ink2);
    }

    /** Строка дня: время, предмет, аудитория. Идущая пара отмечена полосой акцента. */
    private void row(Schedule.Lesson l, Model m, float x, float right, float top) {
        boolean isNow = m.current == l;
        boolean dim = (!isNow && l.endMs <= now) || l.cancelled();
        float bl = base(top, 13.5f);
        if (isNow) {
            float bx = x, by = top + 1, bh = 15, bw = 3;
            g.fillRect(bx * s, (by + bw / 2) * s, bw * s, (bh - bw) * s, p.accent);
            g.fillCircle((bx + bw / 2) * s, (by + bw / 2) * s, bw / 2 * s, p.accent);
            g.fillCircle((bx + bw / 2) * s, (by + bh - bw / 2) * s, bw / 2 * s, p.accent);
        }
        float tx = x + 11;
        text(l.start, tx, bl, 13, Gfx.SEMIBOLD, isNow ? p.ink : dim ? p.ink3 : p.ink2);
        float roomW = l.cancelled() ? 70 : 54;
        float sx = tx + tw("00:00", 13, Gfx.SEMIBOLD) + 12;
        int sw = isNow ? Gfx.BOLD : Gfx.MEDIUM;
        fitText(l.title(), sx, bl, right - roomW - 8 - sx, 13.5f, sw, dim ? p.ink3 : p.ink, 0.85f);
        if (l.cancelled()) {
            textRight("отменена", right, bl, 12.5f, Gfx.MEDIUM, p.ink3);
            return;
        }
        String r = room(l);
        int w = isNow || l.changed() ? Gfx.BOLD : Gfx.SEMIBOLD;
        String[] o = new String[1];
        float rs = Text.one(g, s, r, roomW, 13, w, 0.7f, o);
        textRight(o[0], right, bl, rs, w, l.changed() ? p.red : dim ? p.ink3 : isNow ? p.ink : p.ink2);
    }

    private void empty(boolean small) {
        float x = 14, right = W - 14, bottom = H - 14;
        float mid = (14 + bottom) / 2 - 18;
        text("Пар нет", x, base(mid, small ? 22 : 24), small ? 22 : 24, Gfx.BOLD, p.ink);
        fitText(horizonText(), x, base(mid + 30, 12.5f), right - x, 12.5f, Gfx.MEDIUM, p.ink2, 0.8f);
        String st = status();
        if (!st.isEmpty()) fitText(st, x, bottom, right - x, BRAND_SIZE, Gfx.MEDIUM, statusColor(), 0.85f);
        else if (small) avatarAt(right, bottom);
        else brand(x, bottom, right - x);
    }

    private void message(boolean small) {
        float x = 14, right = W - 14, bottom = H - 14;
        Text t = Text.fit(g, s, data.messageTitle, right - x, small ? 15 : 17, Gfx.BOLD, 3, 0.8f);
        Text b = Text.fit(g, s, data.messageText, right - x, small ? 11.5f : 12.5f, Gfx.REGULAR, small ? 5 : 4, 0.85f);
        float h = t.lines.size() * t.size * 1.18f + 5 + b.lines.size() * b.size * 1.3f;
        float y = Math.max(14, (14 + bottom - h) / 2);
        for (String ln : t.lines) { text(ln, x, base(y, t.size), t.size, Gfx.BOLD, p.ink); y += t.size * 1.18f; }
        y += 5;
        for (String ln : b.lines) {
            if (y + b.size > bottom) break;
            text(ln, x, base(y, b.size), b.size, Gfx.REGULAR, p.ink2);
            y += b.size * 1.3f;
        }
    }

    /** Текст для TalkBack: виджет — картинка, поэтому смысл проговариваем словами. */
    private String describe(Model m) {
        if (m.hero == null) return "Пар нет " + horizonText();
        Schedule.Lesson l = m.hero;
        String room = l.room.isEmpty() ? "" : ", аудитория " + l.room;
        return stateText(m) + ": " + l.subject + ", " + Words.kindName(l.kind) + room + ", " + l.start + "–" + l.end;
    }
}
