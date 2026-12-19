package com.sgugitbot.widget;

import com.sgugitbot.widget.core.Schedule;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

import javax.net.ssl.HttpsURLConnection;

/** Запрос расписания у сервера бота: GET {base}/w/{код}. Только HTTPS, ответ не больше 512 КБ. */
final class Api {
    static final int VERSION = BuildInfo.VERSION_CODE;
    private static final int MAX = 512 * 1024;

    static final class Reply {
        final String json;
        final Schedule schedule;

        Reply(String json, Schedule schedule) {
            this.json = json;
            this.schedule = schedule;
        }
    }

    private Api() {
    }

    /**
     * Ключ уходит в заголовке X-Widget-Key, а не в адресе: адреса оседают в журналах прокси.
     * Если заголовок по дороге срезали (сервер ответил 400 no_key), повторяем прежним способом.
     */
    static Reply fetch(String base, String token, boolean placed) throws IOException {
        try {
            return get(base + "/w/s", token, placed);
        } catch (NoKeyException e) {
            return get(base + "/w/" + token, null, placed);
        }
    }

    /** Своё фото для фона: JPEG до 1 МБ или null, если на сервере его нет (вернули рельеф). */
    static byte[] fetchBg(String base, String token) throws IOException {
        URL url = new URL(base + "/w/bg");
        if (!"https".equals(url.getProtocol())) throw new IOException("только https");
        HttpsURLConnection c = (HttpsURLConnection) url.openConnection();
        try {
            c.setConnectTimeout(8000);
            c.setReadTimeout(15000);
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setRequestProperty("Accept", "image/jpeg");
            c.setRequestProperty("X-Widget-Client", "android/" + VERSION);
            c.setRequestProperty("X-Widget-Key", token);
            int code = c.getResponseCode();
            if (code == HttpURLConnection.HTTP_NOT_FOUND) {
                readQuietly(c.getErrorStream());
                return null;
            }
            if (code != HttpURLConnection.HTTP_OK) throw new IOException("HTTP " + code);
            String type = c.getContentType();
            if (type == null || !type.startsWith("image/jpeg")) throw new IOException("не картинка");
            return bytes(c.getInputStream(), BG_MAX);
        } finally {
            c.disconnect();
        }
    }

    static final int BG_MAX = 1024 * 1024;

    private static byte[] bytes(InputStream in, int max) throws IOException {
        try {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
                if (out.size() > max) throw new IOException("слишком большой ответ");
            }
            return out.toByteArray();
        } finally {
            in.close();
        }
    }

    private static final class NoKeyException extends IOException {
        NoKeyException() {
            super("сервер не получил ключ");
        }
    }

    /** placed — виджет стоит на рабочем столе: после этого бот предлагает поставить свой фон. */
    private static Reply get(String address, String headerKey, boolean placed) throws IOException {
        URL url = new URL(address);
        if (!"https".equals(url.getProtocol())) throw new IOException("только https");
        HttpsURLConnection c = (HttpsURLConnection) url.openConnection();
        try {
            c.setConnectTimeout(8000);
            c.setReadTimeout(10000);
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setRequestProperty("Accept", "application/json");
            c.setRequestProperty("X-Widget-Client", "android/" + VERSION);
            if (headerKey != null) c.setRequestProperty("X-Widget-Key", headerKey);
            if (placed) c.setRequestProperty("X-Widget-Placed", "1");
            int code = c.getResponseCode();
            if (code == 400 && headerKey != null) {
                String err = readQuietly(c.getErrorStream());
                if (err.contains("no_key")) throw new NoKeyException();
            }
            if (code != HttpURLConnection.HTTP_OK) throw new IOException("HTTP " + code);
            String body = read(c.getInputStream());
            Schedule s;
            try {
                s = Schedule.parse(body);
            } catch (Exception e) {
                throw new IOException("непонятный ответ сервера", e);
            }
            return new Reply(body, s);
        } finally {
            c.disconnect();
        }
    }

    private static String readQuietly(InputStream in) {
        if (in == null) return "";
        try {
            return read(in);
        } catch (IOException e) {
            return "";
        }
    }

    private static String read(InputStream in) throws IOException {
        try {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
                if (out.size() > MAX) throw new IOException("слишком большой ответ");
            }
            return out.toString("UTF-8");
        } finally {
            in.close();
        }
    }
}
