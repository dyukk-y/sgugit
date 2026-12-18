package com.sgugitbot.widget.core;

/** Цвета топографической карты: тушь, коричневый горизонталей, синий гидрографии, зелёный растительности, красный отметок. */
public final class Palette {
    public final boolean dark;
    public final int bg, ink, ink2, ink3, contour, light, shadow, warm, blue, green, purple, brown, red, rule;
    public final float contourA, indexA, bandA, hiA, loA;
    public final int[] bands;

    private Palette(boolean dark, int bg, int ink, int ink2, int ink3, int contour, float contourA, float indexA,
                    int[] bands, float bandA, int light, int shadow, float hiA, float loA, int warm,
                    int blue, int green, int purple, int brown, int red, int rule) {
        this.dark = dark;
        this.bg = bg; this.ink = ink; this.ink2 = ink2; this.ink3 = ink3;
        this.contour = contour; this.contourA = contourA; this.indexA = indexA;
        this.bands = bands; this.bandA = bandA;
        this.light = light; this.shadow = shadow; this.hiA = hiA; this.loA = loA; this.warm = warm;
        this.blue = blue; this.green = green; this.purple = purple; this.brown = brown; this.red = red; this.rule = rule;
    }

    public static final Palette PAPER = new Palette(false,
            0xFFFBFAF5, 0xFF1D1B17, 0xFF57524A, 0xFF8C857A, 0xFFA65A22, 0.22f, 0.42f,
            new int[]{0xFFCFE0C3, 0xFFDCE7C9, 0xFFECE9CF, 0xFFF0E0C2, 0xFFE9D0AE, 0xFFDFC19E}, 0.42f,
            0xFFFFFFFF, 0xFF5A3E28, 0.55f, 0.26f, 0xFFF7D7A8,
            0xFF1F6FB2, 0xFF3D7A35, 0xFF6A3D9A, 0xFF8A4B1C, 0xFFC2361B, 0x1F1D1B17);

    public static final Palette NIGHT = new Palette(true,
            0xFF16181A, 0xFFEDE9E0, 0xFFB3ACA0, 0xFF7C766C, 0xFFC4834D, 0.17f, 0.32f,
            new int[]{0xFF15201A, 0xFF18221B, 0xFF1D221B, 0xFF22201A, 0xFF28201A, 0xFF2D221B}, 0.85f,
            0xFFFFE7C4, 0xFF000000, 0.12f, 0.55f, 0xFF3B2413,
            0xFF5FA3E0, 0xFF7DBB6A, 0xFFA884DA, 0xFFC98F5E, 0xFFFF6A4D, 0x24EDE9E0);

    public static Palette of(boolean dark) {
        return dark ? NIGHT : PAPER;
    }

    /** Цвет вида занятия, как условные знаки: лекция — синий, практика — зелёный, лабораторная — фиолетовый. */
    public int kind(String k) {
        String s = k == null ? "" : k.toLowerCase();
        if (s.contains("лекц")) return blue;
        if (s.contains("практ") || s.contains("семин")) return green;
        if (s.contains("лаб")) return purple;
        return brown;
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
