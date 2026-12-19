package com.sgugitbot.widget.core;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

/**
 * Ответ сервера бота (GET /w/&lt;ключ&gt;), тот же, что получает виджет iPhone.
 * Всё, что пришло по сети, проверяется: странная запись пропускается, а не роняет виджет.
 */
public final class Schedule {
    /** Расписание СГУГиТ живёт по новосибирскому времени, где бы ни был телефон. */
    public static final ZoneId ZONE = ZoneId.of("Asia/Novosibirsk");

    public static final class Lesson {
        public LocalDate date;
        public int num;
        public String start = "", end = "", subject = "", shortName = "", teacher = "", room = "", kind = "",
                status = "ok", note = "";
        public long startMs, endMs;

        public boolean cancelled() {
            return "cancelled".equals(status);
        }

        public boolean changed() {
            return "changed".equals(status) || "added".equals(status);
        }

        public String title() {
            return !shortName.isEmpty() ? shortName : !subject.isEmpty() ? subject : "Занятие";
        }
    }

    public String group = "", parity = "";
    public long updatedMs;
    /** До какого дня включительно в ответе есть расписание (null — старый сервер: день обновления + 14). */
    public LocalDate horizon;
    public int hwPending;
    /** Версия своего фото на фоне (0 — геодезический рельеф). */
    public long bg;
    /** Последняя версия приложения для Android, которую раздаёт бот (0 — не сообщил). */
    public int androidVersion;
    public final List<Lesson> lessons = new ArrayList<Lesson>();
    /** Вместо расписания — сообщение: ключ сброшен, бот остановлен, нет группы. */
    public String messageTitle, messageText;

    public boolean isMessage() {
        return messageTitle != null;
    }

    public static Schedule parse(String json) throws JSONException {
        JSONObject o = new JSONObject(json);
        Schedule s = new Schedule();
        JSONObject msg = o.optJSONObject("message");
        if (msg != null) {
            s.messageTitle = clip(msg.optString("title", "Откройте бота"), 80);
            s.messageText = clip(msg.optString("text", ""), 240);
            return s;
        }
        JSONArray days = o.optJSONArray("days");
        if (days == null) throw new JSONException("нет поля days");
        s.group = clip(o.optString("group", ""), 24);
        s.parity = clip(o.optString("parity", ""), 16);
        if ("null".equals(s.parity)) s.parity = "";
        s.hwPending = Math.max(0, Math.min(999, o.optInt("hw_pending", 0)));
        s.bg = Math.max(0, o.optLong("bg", 0));
        JSONObject apps = o.optJSONObject("apps");
        if (apps != null) s.androidVersion = Math.max(0, Math.min(1_000_000, apps.optInt("android", 0)));
        s.updatedMs = instant(o.optString("updated_at", ""), 0);
        try {
            String h = o.optString("horizon", "");
            if (!h.isEmpty()) s.horizon = LocalDate.parse(h);
        } catch (RuntimeException e) {
            s.horizon = null;
        }
        for (int i = 0; i < days.length() && i < 31; i++) {
            JSONObject d = days.optJSONObject(i);
            if (d == null) continue;
            LocalDate date;
            try {
                date = LocalDate.parse(d.optString("date", ""));
            } catch (RuntimeException e) {
                continue;
            }
            JSONArray ls = d.optJSONArray("lessons");
            if (ls == null) continue;
            for (int j = 0; j < ls.length() && j < 16; j++) {
                JSONObject l = ls.optJSONObject(j);
                if (l == null) continue;
                Lesson x = new Lesson();
                x.date = date;
                x.num = l.optInt("num", 0);
                x.start = clip(l.optString("start", ""), 5);
                x.end = clip(l.optString("end", ""), 5);
                x.subject = clip(l.optString("subject", ""), 120);
                x.shortName = clip(l.optString("short", ""), 60);
                x.teacher = clip(l.optString("teacher", ""), 60);
                x.room = clip(l.optString("room", "").trim(), 24);
                x.kind = clip(l.optString("kind", ""), 24);
                x.status = clip(l.optString("status", "ok"), 12);
                x.note = clip(l.optString("note", ""), 80);
                x.startMs = instant(l.optString("starts_at", ""), -1);
                x.endMs = instant(l.optString("ends_at", ""), -1);
                if (x.startMs < 0 || x.endMs <= x.startMs) continue;
                s.lessons.add(x);
            }
        }
        Collections.sort(s.lessons, new Comparator<Lesson>() {
            @Override
            public int compare(Lesson a, Lesson b) {
                return Long.compare(a.startMs, b.startMs);
            }
        });
        return s;
    }

    /** Последний день, который точно есть в расписании: без сети дальше виджет не видит. */
    public LocalDate coveredUntil() {
        if (horizon != null) return horizon;
        LocalDate d = updatedMs > 0 ? java.time.Instant.ofEpochMilli(updatedMs).atZone(ZONE).toLocalDate() : null;
        LocalDate last = lessons.isEmpty() ? null : lessons.get(lessons.size() - 1).date;
        LocalDate byDate = d != null ? d.plusDays(14) : null;
        if (byDate == null) return last;
        return last != null && last.isAfter(byDate) ? last : byDate;
    }

    /**
     * Чётность недели для дня d. Сервер присылает её на день обновления; через неделю она
     * меняется — считаем сами, чтобы без сети и в соседних неделях она оставалась верной.
     */
    public String parityOn(LocalDate d) {
        if (parity.isEmpty() || d == null || updatedMs <= 0) return parity;
        boolean odd = "нечётная".equals(parity), even = "чётная".equals(parity);
        if (!odd && !even) return parity;
        LocalDate from = java.time.Instant.ofEpochMilli(updatedMs).atZone(ZONE).toLocalDate();
        long weeks = java.time.temporal.ChronoUnit.WEEKS.between(monday(from), monday(d));
        boolean flip = Math.abs(weeks) % 2 == 1;
        return odd != flip ? "нечётная" : "чётная";
    }

    private static LocalDate monday(LocalDate d) {
        return d.minusDays(d.getDayOfWeek().getValue() - 1);
    }

    private static String clip(String s, int max) {
        if (s == null || "null".equals(s)) return "";
        return s.length() > max ? s.substring(0, max) : s;
    }

    private static long instant(String s, long fallback) {
        try {
            return OffsetDateTime.parse(s).toInstant().toEpochMilli();
        } catch (RuntimeException e) {
            return fallback;
        }
    }
}
