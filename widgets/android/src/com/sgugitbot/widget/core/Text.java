package com.sgugitbot.widget.core;

import java.util.ArrayList;
import java.util.List;

/** Подбор текста по месту: сначала чуть уменьшаем шрифт, потом переносим по словам, в крайнем случае — многоточие. */
public final class Text {
    public final List<String> lines;
    public final float size;

    private Text(List<String> lines, float size) {
        this.lines = lines;
        this.size = size;
    }

    /** Ширины и размеры — в dp; scale переводит в пиксели холста для измерения. */
    public static float width(Gfx g, float scale, String s, float size, int weight) {
        return g.textWidth(s, size * scale, weight) / scale;
    }

    public static Text fit(Gfx g, float scale, String s, float maxW, float size, int weight, int maxLines, float minScale) {
        s = s == null ? "" : s.trim().replaceAll("\\s+", " ");
        maxLines = Math.max(1, maxLines);
        float min = size * minScale;
        for (float sz = size; sz >= min - 0.01f; sz -= 0.5f) {
            List<String> ls = wrap(g, scale, s, maxW, sz, weight, false);
            if (ls != null && ls.size() <= maxLines) return new Text(ls, sz);
        }
        List<String> ls = wrap(g, scale, s, maxW, min, weight, true);
        if (ls.size() > maxLines) {
            List<String> cut = new ArrayList<String>(ls.subList(0, maxLines));
            cut.set(maxLines - 1, ellipsize(g, scale, cut.get(maxLines - 1) + " " + ls.get(maxLines), maxW, min, weight));
            ls = cut;
        }
        return new Text(ls, min);
    }

    /** Переносит по словам; null — если слово не влезает в строку целиком (и breakWords выключен). */
    static List<String> wrap(Gfx g, float scale, String s, float maxW, float size, int weight, boolean breakWords) {
        List<String> out = new ArrayList<String>();
        if (s.isEmpty()) {
            out.add("");
            return out;
        }
        String cur = "";
        for (String word : s.split(" ")) {
            if (width(g, scale, word, size, weight) > maxW) {
                if (!breakWords) return null;
                if (!cur.isEmpty()) { out.add(cur); cur = ""; }
                String rest = word;
                while (width(g, scale, rest, size, weight) > maxW && rest.length() > 1) {
                    int k = rest.length() - 1;
                    while (k > 1 && width(g, scale, rest.substring(0, k) + "-", size, weight) > maxW) k--;
                    out.add(rest.substring(0, k) + "-");
                    rest = rest.substring(k);
                }
                cur = rest;
                continue;
            }
            String t = cur.isEmpty() ? word : cur + " " + word;
            if (width(g, scale, t, size, weight) <= maxW) cur = t;
            else { out.add(cur); cur = word; }
        }
        if (!cur.isEmpty()) out.add(cur);
        return out;
    }

    public static String ellipsize(Gfx g, float scale, String s, float maxW, float size, int weight) {
        if (width(g, scale, s, size, weight) <= maxW) return s;
        String e = "…";
        int k = s.length();
        while (k > 0 && width(g, scale, s.substring(0, k).trim() + e, size, weight) > maxW) k--;
        return s.substring(0, k).trim() + e;
    }

    /** Одна строка: уменьшаем до minScale, затем многоточие. Возвращает итоговый размер; текст — в out[0]. */
    public static float one(Gfx g, float scale, String s, float maxW, float size, int weight, float minScale, String[] out) {
        for (float sz = size; sz >= size * minScale - 0.01f; sz -= 0.5f) {
            if (width(g, scale, s, sz, weight) <= maxW) {
                out[0] = s;
                return sz;
            }
        }
        float sz = size * minScale;
        out[0] = ellipsize(g, scale, s, maxW, sz, weight);
        return sz;
    }
}
