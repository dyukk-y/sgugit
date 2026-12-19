package com.sgugitbot.widget;

import android.content.Context;
import android.content.SharedPreferences;

import com.sgugitbot.widget.core.Pairing;
import com.sgugitbot.widget.core.Schedule;

/**
 * Что приложение хранит — только в своей закрытой папке, без резервных копий в облако:
 * адрес сервера бота, личный код, последнее полученное расписание и своё фото для фона.
 */
final class Store {
    private static final String NAME = "widget";
    private final SharedPreferences prefs;
    private final Context app;

    Store(Context c) {
        app = c.getApplicationContext();
        prefs = app.getSharedPreferences(NAME, Context.MODE_PRIVATE);
    }

    boolean linked() {
        return Pairing.validToken(token()) && base().startsWith("https://");
    }

    String base() {
        return prefs.getString("base", "");
    }

    String token() {
        return prefs.getString("token", "");
    }

    void link(Pairing p) {
        prefs.edit().putString("base", p.base).putString("token", p.token).remove("json").putLong("fetched", 0)
                .putLong("failed", 0).putLong("bg", 0).apply();
        Background.clear(app);
    }

    void unlink() {
        prefs.edit().clear().apply();
        Background.clear(app);
    }

    /** Версия скачанного фото для фона (0 — фото нет, на фоне рельеф). */
    long bgVersion() {
        return prefs.getLong("bg", 0);
    }

    void bgSaved(long ver) {
        prefs.edit().putLong("bg", ver).apply();
    }

    String json() {
        return prefs.getString("json", null);
    }

    long fetchedAt() {
        return prefs.getLong("fetched", 0);
    }

    /** Когда последняя попытка обновиться не удалась (0 — удалась). */
    long failedAt() {
        return prefs.getLong("failed", 0);
    }

    void saved(String json, long now) {
        prefs.edit().putString("json", json).putLong("fetched", now).putLong("failed", 0).apply();
    }

    void failed(long now) {
        prefs.edit().putLong("failed", now).apply();
    }

    /** Расписание из кэша; устаревшее больше чем на неделю не показываем. */
    Schedule cached(long now) {
        String j = json();
        if (j == null || now - fetchedAt() > 7 * 86400_000L) return null;
        try {
            return Schedule.parse(j);
        } catch (Exception e) {
            return null;
        }
    }
}
