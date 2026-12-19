package com.sgugitbot.widget.core;

/**
 * Настройки вида виджета: тема, фон, прозрачность, цвет, размер текста и что показывать.
 * Действуют на все виджеты сразу. Хранятся одной строкой «ключ=значение;…» — так их легко
 * проверить в тестах, а неизвестное или битое значение просто заменяется значением по умолчанию.
 */
public final class Look {
    public static final int THEME_AUTO = 0, THEME_LIGHT = 1, THEME_DARK = 2;
    /** AUTO — своё фото, если оно прислано боту, иначе рельеф. */
    public static final int BACK_AUTO = 0, BACK_RELIEF = 1, BACK_PLAIN = 2, BACK_PHOTO = 3;
    public static final int TEXT_SMALL = 0, TEXT_NORMAL = 1, TEXT_LARGE = 2;

    /** Цвет акцента: 0 — как в телефоне (Material You), дальше — свои; у каждого пара для светлой и тёмной темы. */
    public static final String[] ACCENT_NAMES = {"Как в телефоне", "Зелёный", "Синий", "Фиолетовый", "Розовый", "Оранжевый", "Графит"};
    private static final int[][] ACCENTS = {
            {0, 0},
            {0xFF0A7350, 0xFF5CC79B},
            {0xFF1F5FBF, 0xFF8AB4FF},
            {0xFF6B45B8, 0xFFBFA6FF},
            {0xFFB0336A, 0xFFFF92BE},
            {0xFFB25A00, 0xFFFFB46B},
            {0xFF3D434B, 0xFFC9CED6},
    };

    public int theme = THEME_AUTO;
    public int back = BACK_AUTO;
    /** Непрозрачность фона, %: 100 — сплошной, 0 — виджет прозрачный, видны обои. */
    public int opacity = 100;
    public int accent = 0;
    public int text = TEXT_NORMAL;
    public boolean group = true, teacher = true, timer = true, hw = true, brand = true;

    public float textScale() {
        return text == TEXT_SMALL ? 0.9f : text == TEXT_LARGE ? 1.12f : 1f;
    }

    /** Свой цвет акцента для темы или 0 — оставить цвет палитры. */
    public int accentColor(boolean dark) {
        int i = accent >= 0 && accent < ACCENTS.length ? accent : 0;
        return ACCENTS[i][dark ? 1 : 0];
    }

    public static int accentCount() {
        return ACCENTS.length;
    }

    /** Образец цвета для кнопки выбора (для «как в телефоне» — 0). */
    public static int accentSample(int i, boolean dark) {
        return i > 0 && i < ACCENTS.length ? ACCENTS[i][dark ? 1 : 0] : 0;
    }

    /** Тёмная ли картинка: тема телефона (systemDark) или выбранная вручную. */
    public boolean dark(boolean systemDark) {
        return theme == THEME_AUTO ? systemDark : theme == THEME_DARK;
    }

    /** Рисовать ли своё фото, если оно есть. */
    public boolean wantsPhoto() {
        return back == BACK_AUTO || back == BACK_PHOTO;
    }

    public boolean isDefault() {
        return encode().equals(new Look().encode());
    }

    public Look copy() {
        return decode(encode());
    }

    public String encode() {
        return "theme=" + theme + ";back=" + back + ";opacity=" + opacity + ";accent=" + accent + ";text=" + text
                + ";group=" + b(group) + ";teacher=" + b(teacher) + ";timer=" + b(timer) + ";hw=" + b(hw)
                + ";brand=" + b(brand);
    }

    public static Look decode(String s) {
        Look l = new Look();
        if (s == null || s.length() > 1000) return l;
        for (String part : s.split(";")) {
            int eq = part.indexOf('=');
            if (eq <= 0) continue;
            String k = part.substring(0, eq).trim(), v = part.substring(eq + 1).trim();
            int n;
            try {
                n = Integer.parseInt(v);
            } catch (NumberFormatException e) {
                continue;
            }
            switch (k) {
                case "theme": if (n >= THEME_AUTO && n <= THEME_DARK) l.theme = n; break;
                case "back": if (n >= BACK_AUTO && n <= BACK_PHOTO) l.back = n; break;
                case "opacity": if (n >= 0 && n <= 100) l.opacity = n; break;
                case "accent": if (n >= 0 && n < ACCENTS.length) l.accent = n; break;
                case "text": if (n >= TEXT_SMALL && n <= TEXT_LARGE) l.text = n; break;
                case "group": if (n == 0 || n == 1) l.group = n == 1; break;
                case "teacher": if (n == 0 || n == 1) l.teacher = n == 1; break;
                case "timer": if (n == 0 || n == 1) l.timer = n == 1; break;
                case "hw": if (n == 0 || n == 1) l.hw = n == 1; break;
                case "brand": if (n == 0 || n == 1) l.brand = n == 1; break;
                default: break;
            }
        }
        return l;
    }

    private static String b(boolean v) {
        return v ? "1" : "0";
    }
}
