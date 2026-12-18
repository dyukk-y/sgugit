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

    static Reply fetch(String base, String token) throws IOException {
        URL url = new URL(base + "/w/" + token);
        if (!"https".equals(url.getProtocol())) throw new IOException("только https");
        HttpsURLConnection c = (HttpsURLConnection) url.openConnection();
        try {
            c.setConnectTimeout(8000);
            c.setReadTimeout(10000);
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setRequestProperty("Accept", "application/json");
            c.setRequestProperty("X-Widget-Client", "android/" + VERSION);
            int code = c.getResponseCode();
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
