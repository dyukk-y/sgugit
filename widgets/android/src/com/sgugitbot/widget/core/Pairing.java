package com.sgugitbot.widget.core;

import java.io.UnsupportedEncodingException;
import java.net.URLDecoder;
import java.util.regex.Pattern;

/**
 * Код подключения из бота: sgugitbot://link?u=https%3A%2F%2Fexample.com&amp;k=ЛИЧНЫЙ_КЛЮЧ.
 * Приходит либо из буфера обмена, либо по ссылке. Всё, что не похоже на код, отбрасывается.
 */
public final class Pairing {
    public static final String SCHEME = "sgugitbot";
    private static final Pattern TOKEN = Pattern.compile("[A-Za-z0-9_-]{16,64}");
    private static final Pattern ORIGIN = Pattern.compile("https://[A-Za-z0-9.-]{1,253}(:[0-9]{1,5})?");

    public final String base, token;

    private Pairing(String base, String token) {
        this.base = base;
        this.token = token;
    }

    /** Хост сервера — его показываем человеку перед подключением. */
    public String host() {
        return base.substring("https://".length());
    }

    public static Pairing parse(String raw) {
        if (raw == null) return null;
        String s = raw.trim();
        int at = s.indexOf(SCHEME + "://link?");
        if (at < 0 || s.length() > 600) return null;
        s = s.substring(at + (SCHEME + "://link?").length());
        int end = 0;
        while (end < s.length() && !Character.isWhitespace(s.charAt(end))) end++;
        s = s.substring(0, end);
        String u = null, k = null;
        for (String part : s.split("&")) {
            int eq = part.indexOf('=');
            if (eq <= 0) continue;
            String key = part.substring(0, eq), val = decode(part.substring(eq + 1));
            if (val == null) return null;
            if ("u".equals(key)) u = val;
            else if ("k".equals(key)) k = val;
        }
        if (u == null || k == null) return null;
        while (u.endsWith("/")) u = u.substring(0, u.length() - 1);
        if (!ORIGIN.matcher(u).matches() || !TOKEN.matcher(k).matches()) return null;
        return new Pairing(u.toLowerCase(java.util.Locale.ROOT), k);
    }

    public static String build(String base, String token) {
        try {
            return SCHEME + "://link?u=" + java.net.URLEncoder.encode(base, "UTF-8") + "&k=" + token;
        } catch (UnsupportedEncodingException e) {
            throw new IllegalStateException(e);
        }
    }

    private static String decode(String v) {
        try {
            return URLDecoder.decode(v, "UTF-8");
        } catch (UnsupportedEncodingException | IllegalArgumentException e) {
            return null;
        }
    }

    public static boolean validToken(String t) {
        return t != null && TOKEN.matcher(t).matches();
    }
}
