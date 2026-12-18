package com.sgugitbot.widget.core;

/**
 * Живой рельеф — фон виджета, тот же, что у iPhone.
 *
 * Поле высот из семи «холмов» медленно смещается во времени: каждое обновление
 * виджета — следующий кадр. Горизонтали строятся марширующими квадратами (каждая
 * пятая утолщена), высоты окрашены послойно, склоны освещены настоящим солнцем
 * над Новосибирском, на вершине — пункт ГГС с отметкой высоты.
 *
 * Все размеры здесь в dp; scale переводит их в пиксели холста.
 */
public final class Relief {
    private static final double RAD = Math.PI / 180;

    /** Генератор как в JS-версии (LCG Numerical Recipes), чтобы рельеф совпадал на iPhone и Android. */
    static final class Rng {
        private long s;

        Rng(long seed) {
            s = seed & 0xFFFFFFFFL;
        }

        double next() {
            s = (s * 1664525L + 1013904223L) & 0xFFFFFFFFL;
            return s / 4294967296.0;
        }

        double in(double a, double b) {
            return a + next() * (b - a);
        }
    }

    /** FNV-1a, как seedOf() в JS. */
    public static long seedOf(String str) {
        int h = (int) 2166136261L;
        for (int i = 0; i < str.length(); i++) h = (h ^ str.charAt(i)) * 16777619;
        return h & 0xFFFFFFFFL;
    }

    /** Поле высот: сумма гауссовых холмов и лёгкой волны. */
    public static final class Field {
        final double[] hx, hy, ha, hs2;
        final double D, k1, k2, f1, f2;

        public Field(double w, double h, long seed, double peakX, double peakY, double hours) {
            Rng r = new Rng(seed);
            D = Math.max(w, h);
            int n = 7;
            double[] x = new double[n], y = new double[n], a = new double[n], s = new double[n], rx = new double[n],
                    ry = new double[n], px = new double[n], py = new double[n], pa = new double[n], ph = new double[n];
            x[0] = peakX * w; y[0] = peakY * h; a[0] = 1; s[0] = 0.3 * D; rx[0] = 0.05 * D; ry[0] = 0.04 * D;
            px[0] = r.in(5, 9); py[0] = r.in(6, 11); pa[0] = r.in(7, 13); ph[0] = r.next() * 6.28;
            for (int i = 1; i < n; i++) {
                x[i] = r.next() * w; y[i] = r.next() * h; a[i] = r.next() * 0.9 - 0.35; s[i] = r.in(0.12, 0.4) * D;
                rx[i] = r.in(0.08, 0.2) * D; ry[i] = r.in(0.08, 0.2) * D; px[i] = r.in(4, 14); py[i] = r.in(4, 14);
                pa[i] = r.in(5, 16); ph[i] = r.next() * 6.28;
            }
            hx = new double[n]; hy = new double[n]; ha = new double[n]; hs2 = new double[n];
            for (int i = 0; i < n; i++) {
                hx[i] = x[i] + rx[i] * Math.sin(hours / px[i] + ph[i]);
                hy[i] = y[i] + ry[i] * Math.cos(hours / py[i] + ph[i] * 1.3);
                ha[i] = a[i] * (1 + 0.22 * Math.sin(hours / pa[i] + ph[i] * 0.7));
                hs2[i] = 2 * s[i] * s[i];
            }
            k1 = r.next() * 6.28 + hours / r.in(9, 17);
            k2 = r.next() * 6.28 + hours / r.in(9, 17);
            f1 = r.in(2, 4);
            f2 = r.in(2, 4);
        }

        public double at(double x, double y) {
            double v = 0.07 * Math.sin((x / D) * f1 * 3.14 + k1) * Math.cos((y / D) * f2 * 3.14 + k2);
            for (int i = 0; i < hx.length; i++) {
                double dx = x - hx[i], dy = y - hy[i];
                v += ha[i] * Math.exp(-(dx * dx + dy * dy) / hs2[i]);
            }
            return v;
        }
    }

    /** Высота и азимут Солнца (упрощённые формулы NOAA), градусы; азимут от севера по часовой. */
    public static double[] sun(long millis, double lat, double lon) {
        double d = millis / 86400000.0 - 10957.5;
        double g = (357.529 + 0.98560028 * d) * RAD;
        double q = 280.459 + 0.98564736 * d;
        double L = (q + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * RAD;
        double e = (23.439 - 0.00000036 * d) * RAD;
        double ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L));
        double dec = Math.asin(Math.sin(e) * Math.sin(L));
        double gmst = (((18.697374558 + 24.06570982441908 * d) % 24) + 24) % 24;
        double H = (gmst * 15 + lon) * RAD - ra;
        double phi = lat * RAD;
        double alt = Math.asin(Math.sin(phi) * Math.sin(dec) + Math.cos(phi) * Math.cos(dec) * Math.cos(H));
        double az = Math.atan2(-Math.sin(H), Math.tan(dec) * Math.cos(phi) - Math.sin(phi) * Math.cos(H));
        return new double[]{alt / RAD, ((az / RAD) + 360) % 360};
    }

    public static double[] sunNovosibirsk(long millis) {
        return sun(millis, 55.03, 82.92);
    }

    /** Свет: днём — от Солнца; ночью — условный с северо-запада, как на картах, но приглушённый. */
    static final class Light {
        double lx, ly, lz, power, warm;

        Light(long millis) {
            double[] s = sunNovosibirsk(millis);
            double alt = s[0], az = s[1];
            power = 1;
            if (s[0] < -6) {
                az = 315; alt = 40; power = 0.4;
            } else if (s[0] < 4) {
                double k = (s[0] + 6) / 10;
                alt = Math.max(s[0], 8);
                power = 0.4 + 0.6 * k;
            }
            double el = Math.max(alt, 9) * RAD;
            warm = Math.max(0, Math.min(1, 1 - Math.abs(s[0] - 3) / 9));
            lx = Math.cos(el) * Math.sin(az * RAD);
            ly = -Math.cos(el) * Math.cos(az * RAD);
            lz = Math.sin(el);
        }
    }

    private static double clamp(double v, double a, double b) {
        return Math.max(a, Math.min(b, v));
    }

    /**
     * Рисует карту на весь холст.
     *
     * @param w, h  размер виджета в dp
     * @param scale пикселей в dp
     * @param peakX, peakY где вершина (доли ширины и высоты)
     * @param label ставить ли пункт ГГС с отметкой
     * @return рабочий цвет фона (с тёплым оттенком на закате)
     */
    public static int draw(Gfx g, Palette p, float w, float h, float scale, String seedKey,
                           float peakX, float peakY, boolean label, long millis) {
        double hours = millis / 3600e3;
        Field f = new Field(w, h, seedOf(seedKey), peakX, peakY, hours);
        Light light = new Light(millis);
        int bg = Palette.mix(p.bg, p.warm, (float) (light.warm * 0.22));
        g.fillRect(0, 0, g.width(), g.height(), bg);

        // Отмывка и послойная окраска: сетка 2×2 dp, растягивается со сглаживанием.
        // Слева, под текстом, отмывка спокойнее; к правому краю — в полную силу.
        double cs = 2;
        int gw = (int) Math.ceil(w / cs), gh = (int) Math.ceil(h / cs);
        int[] px = new int[gw * gh];
        double EX = 90;
        for (int j = 0; j < gh; j++) {
            for (int i = 0; i < gw; i++) {
                double cx = i * cs + cs / 2, cy = j * cs + cs / 2;
                double v = f.at(cx, cy);
                double gx = (f.at(cx + 1, cy) - f.at(cx - 1, cy)) * EX / 2;
                double gy = (f.at(cx, cy + 1) - f.at(cx, cy - 1)) * EX / 2;
                double dot = (-gx * light.lx - gy * light.ly + light.lz) / Math.sqrt(gx * gx + gy * gy + 1);
                double calm = 0.35 + 0.65 * clamp((cx / w - 0.25) / 0.6, 0, 1);
                double sh = clamp((dot - light.lz) * light.power * calm * 16, -10, 10) / 10;
                int band = (int) clamp(Math.floor((v + 0.25) / 0.24), 0, 5);
                int c = Palette.mix(bg, p.bands[band], p.bandA);
                c = sh > 0 ? Palette.mix(c, p.light, (float) (sh * p.hiA)) : Palette.mix(c, p.shadow, (float) (-sh * p.loA));
                px[j * gw + i] = c;
            }
        }
        g.drawPixels(px, gw, gh, 0, 0, (float) (gw * cs * scale), (float) (gh * cs * scale));

        // Горизонтали через 0,075 условной высоты, каждая пятая — утолщённая.
        int contour = Palette.mix(p.contour, p.warm, (float) (light.warm * 0.25));
        double step = 4;
        int nx = (int) Math.ceil(w / step) + 1, ny = (int) Math.ceil(h / step) + 1;
        double[] grid = new double[nx * ny];
        for (int j = 0; j < ny; j++) for (int i = 0; i < nx; i++) grid[j * nx + i] = f.at(i * step, j * step);
        float[] seg = new float[4 * 2 * nx * ny];
        for (int k = 0; ; k++) {
            double lv = -0.6 + k * 0.075;
            if (lv > 1.3 + 1e-9) break;
            int n = march(grid, nx, ny, step, lv, seg, scale);
            if (n == 0) continue;
            boolean index = k % 5 == 0;
            g.strokeSegments(seg, n, (index ? 1.1f : 0.6f) * scale, Palette.alpha(contour, index ? p.indexA : p.contourA));
        }

        if (label) {
            // Пункт ГГС на текущей вершине; отметка высоты меняется вместе с рельефом.
            double bx = peakX * w, by = peakY * h, bv = -9;
            double R = 0.16 * Math.max(w, h), ox = bx, oy = by;
            // Только над заголовком пары: отметка не должна налезать на текст.
            for (double y = Math.max(10, oy - R); y <= Math.min(Math.min(h * 0.3, 46), oy + R); y += 3) {
                for (double x = Math.max(w * 0.66, ox - R); x <= Math.min(w - 12, ox + R); x += 3) {
                    double v = f.at(x, y);
                    if (v > bv) { bv = v; bx = x; by = y; }
                }
            }
            point(g, (float) bx * scale, (float) by * scale, 9 * scale, 1.1f * scale, Palette.alpha(p.ink, 0.8f));
            String mark = String.format(java.util.Locale.ROOT, "%.1f", 120 + bv * 110).replace('.', ',');
            g.drawText(mark, (float) (bx - 32) * scale, (float) (by + 2) * scale, 8 * scale, Gfx.SEMIBOLD,
                    Palette.alpha(p.ink, 0.75f));
        }
        return bg;
    }

    /** Марширующие квадраты для одного уровня: отрезки в пикселях, возвращает их число. */
    static int march(double[] v, int nx, int ny, double step, double L, float[] out, float scale) {
        int n = 0;
        for (int j = 0; j < ny - 1; j++) {
            for (int i = 0; i < nx - 1; i++) {
                double a = v[j * nx + i], b = v[j * nx + i + 1], c = v[(j + 1) * nx + i + 1], d = v[(j + 1) * nx + i];
                int idx = (a > L ? 8 : 0) | (b > L ? 4 : 0) | (c > L ? 2 : 0) | (d > L ? 1 : 0);
                if (idx == 0 || idx == 15) continue;
                double x = i * step, y = j * step;
                double tx = x + lerp(a, b, L) * step, ty = y;
                double rx = x + step, ry = y + lerp(b, c, L) * step;
                double bx = x + lerp(d, c, L) * step, by = y + step;
                double lx = x, ly = y + lerp(a, d, L) * step;
                switch (idx) {
                    case 1: case 14: n = put(out, n, lx, ly, bx, by, scale); break;
                    case 2: case 13: n = put(out, n, bx, by, rx, ry, scale); break;
                    case 3: case 12: n = put(out, n, lx, ly, rx, ry, scale); break;
                    case 4: case 11: n = put(out, n, tx, ty, rx, ry, scale); break;
                    case 6: case 9: n = put(out, n, tx, ty, bx, by, scale); break;
                    case 7: case 8: n = put(out, n, lx, ly, tx, ty, scale); break;
                    case 5: n = put(out, n, lx, ly, tx, ty, scale); n = put(out, n, bx, by, rx, ry, scale); break;
                    case 10: n = put(out, n, lx, ly, bx, by, scale); n = put(out, n, tx, ty, rx, ry, scale); break;
                    default: break;
                }
            }
        }
        return n;
    }

    private static double lerp(double va, double vb, double L) {
        double d = vb - va;
        return d == 0 ? 0.5 : (L - va) / d;
    }

    private static int put(float[] out, int n, double x1, double y1, double x2, double y2, float s) {
        int o = n * 4;
        out[o] = (float) x1 * s; out[o + 1] = (float) y1 * s; out[o + 2] = (float) x2 * s; out[o + 3] = (float) y2 * s;
        return n + 1;
    }

    /** Знак пункта ГГС: треугольник с точкой в центре. */
    public static void point(Gfx g, float cx, float cy, float size, float lw, int argb) {
        float h = size * 0.866f;
        g.strokePolygon(new float[]{cx, cy - h * 0.62f, cx + size / 2, cy + h * 0.38f, cx - size / 2, cy + h * 0.38f}, lw, argb);
        g.fillCircle(cx, cy, Math.max(lw * 0.8f, size * 0.12f), argb);
    }
}
