package com.sgugitbot.widget.core;

/**
 * Цвета виджета. Ровная поверхность, три ступени текста и один акцент: акцентом
 * помечено только то, что идёт сейчас. Красный — изменения и отмены.
 *
 * Рельеф на фоне рисуется теми же цветами: горизонтали — акцентом, отмывка склонов —
 * светом и тенью поверх фона. Поэтому на Android 12+, где поверхность и акцент берутся
 * из системной палитры (Material You), и рельеф в цвет обоев.
 *
 * Здесь — запасные цвета для старых телефонов и тестов, и палитра для фото человека.
 */
public final class Palette {
    public final boolean dark, photo;
    public final int bg, ink, ink2, ink3, accent, red, rule;
    /** Рельеф: свет и тень склонов с их силой, горизонтали и утолщённые (каждая пятая), подкраска высот. */
    public final int light, shadow;
    public final float hiA, loA, contourA, indexA, tintA;

    public Palette(boolean dark, int bg, int ink, int ink2, int ink3, int accent, int red) {
        this(dark, false, bg, ink, ink2, ink3, accent, red, alpha(ink, dark ? 0.16f : 0.12f));
    }

    private Palette(boolean dark, boolean photo, int bg, int ink, int ink2, int ink3, int accent, int red, int rule) {
        this.dark = dark;
        this.photo = photo;
        this.bg = bg;
        this.ink = ink;
        this.ink2 = ink2;
        this.ink3 = ink3;
        this.accent = accent;
        this.red = red;
        this.rule = rule;
        this.light = 0xFFFFFFFF;
        this.shadow = dark ? 0xFF000000 : ink;
        this.hiA = dark ? 0.07f : 0.6f;
        this.loA = dark ? 0.45f : 0.11f;
        this.contourA = dark ? 0.24f : 0.22f;
        this.indexA = dark ? 0.42f : 0.4f;
        this.tintA = dark ? 0.07f : 0.06f;
    }

    public static final Palette LIGHT = new Palette(false,
            0xFFFFFFFF, 0xFF15171A, 0xFF4A4F57, 0xFF858B94, 0xFF0A7350, 0xFFC8341A);

    public static final Palette DARK = new Palette(true,
            0xFF1B1D20, 0xFFEEEFF1, 0xFFB4B8BF, 0xFF7F858E, 0xFF5CC79B, 0xFFFF7A5E);

    /** Фон — фото человека под затемнением: текст белый в любой теме телефона. */
    public static final Palette PHOTO = new Palette(true, true,
            0xFF000000, 0xFFFFFFFF, 0xD6FFFFFF, 0xA8FFFFFF, 0xFF8BE8BE, 0xFFFFA08A, 0x47FFFFFF);

    /** Та же палитра со своим цветом акцента (0 — без изменений). */
    public Palette withAccent(int argb) {
        if (argb == 0 || argb == accent) return this;
        return new Palette(dark, photo, bg, ink, ink2, ink3, argb, red, rule);
    }

    public static Palette of(boolean dark) {
        return dark ? DARK : LIGHT;
    }

    public static int alpha(int argb, float a) {
        int base = (argb >>> 24) & 0xFF;
        return (Math.round(base * a) << 24) | (argb & 0xFFFFFF);
    }

    public static int mix(int a, int b, float t) {
        t = Math.max(0f, Math.min(1f, t));
        int r = Math.round(((a >> 16) & 255) + (((b >> 16) & 255) - ((a >> 16) & 255)) * t);
        int g = Math.round(((a >> 8) & 255) + (((b >> 8) & 255) - ((a >> 8) & 255)) * t);
        int bl = Math.round((a & 255) + ((b & 255) - (a & 255)) * t);
        return 0xFF000000 | (r << 16) | (g << 8) | bl;
    }
}
