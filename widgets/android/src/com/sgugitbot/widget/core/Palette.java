package com.sgugitbot.widget.core;

/**
 * Цвета виджета. Ровная поверхность, три ступени текста и один акцент: акцентом
 * помечено только то, что идёт сейчас. Красный — изменения и отмены.
 *
 * На Android 12+ поверхность и акцент берутся из системной палитры (Material You),
 * поэтому виджет в цвет обоев. Здесь — запасные цвета для старых телефонов и тестов.
 */
public final class Palette {
    public final boolean dark;
    public final int bg, ink, ink2, ink3, accent, red, rule;

    public Palette(boolean dark, int bg, int ink, int ink2, int ink3, int accent, int red) {
        this.dark = dark;
        this.bg = bg;
        this.ink = ink;
        this.ink2 = ink2;
        this.ink3 = ink3;
        this.accent = accent;
        this.red = red;
        this.rule = alpha(ink, dark ? 0.16f : 0.12f);
    }

    public static final Palette LIGHT = new Palette(false,
            0xFFFFFFFF, 0xFF15171A, 0xFF4A4F57, 0xFF858B94, 0xFF0A7350, 0xFFC8341A);

    public static final Palette DARK = new Palette(true,
            0xFF1B1D20, 0xFFEEEFF1, 0xFFB4B8BF, 0xFF7F858E, 0xFF5CC79B, 0xFFFF7A5E);

    public static Palette of(boolean dark) {
        return dark ? DARK : LIGHT;
    }

    public static int alpha(int argb, float a) {
        int base = (argb >>> 24) & 0xFF;
        return (Math.round(base * a) << 24) | (argb & 0xFFFFFF);
    }
}
