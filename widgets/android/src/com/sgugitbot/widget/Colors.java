package com.sgugitbot.widget;

import android.content.Context;
import android.content.res.Resources;
import android.os.Build;

import com.sgugitbot.widget.core.Palette;

/**
 * Палитра виджета. С Android 12 — из системных тонов (Material You): виджет в цвет обоев,
 * как часы и погода. Светлую и тёмную картинки рисуем всегда обе, поэтому тона берём
 * явно по номерам, а не из текущей темы.
 */
final class Colors {
    private Colors() {
    }

    static Palette palette(Context context, boolean dark) {
        if (Build.VERSION.SDK_INT < 31) return Palette.of(dark);
        try {
            Resources r = context.getResources();
            Palette f = Palette.of(dark);
            if (dark) {
                return new Palette(true,
                        c(r, android.R.color.system_neutral1_900), c(r, android.R.color.system_neutral1_50),
                        c(r, android.R.color.system_neutral2_200), c(r, android.R.color.system_neutral2_400),
                        c(r, android.R.color.system_accent1_200), f.red);
            }
            return new Palette(false,
                    c(r, android.R.color.system_neutral1_10), c(r, android.R.color.system_neutral1_900),
                    c(r, android.R.color.system_neutral2_700), c(r, android.R.color.system_neutral2_500),
                    c(r, android.R.color.system_accent1_600), f.red);
        } catch (Resources.NotFoundException e) {
            // Прошивка без системной палитры — свои цвета.
            return Palette.of(dark);
        }
    }

    private static int c(Resources r, int id) {
        return r.getColor(id, null);
    }
}
