package com.sgugitbot.widget.core;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;

import org.junit.Test;

public class PairingTest {
    static final String TOKEN = "AbCdEfGh_123-xyz";

    @Test
    public void roundTrip() {
        String code = Pairing.build("https://example.com", TOKEN);
        assertEquals("sgugitbot://link?u=https%3A%2F%2Fexample.com&k=" + TOKEN, code);
        Pairing p = Pairing.parse(code);
        assertEquals("https://example.com", p.base);
        assertEquals(TOKEN, p.token);
        assertEquals("example.com", p.host());
    }

    @Test
    public void findsCodeInsideCopiedText() {
        Pairing p = Pairing.parse("Код для виджета:\n  sgugitbot://link?u=https%3A%2F%2FBot.Example.com%2F&k=" + TOKEN + "  \nспасибо");
        assertNotNull(p);
        assertEquals("https://bot.example.com", p.base);
    }

    @Test
    public void keepsPort() {
        assertEquals("https://example.com:8443",
                Pairing.parse("sgugitbot://link?k=" + TOKEN + "&u=https%3A%2F%2Fexample.com%3A8443").base);
    }

    @Test
    public void rejectsWhatIsNotACode() {
        String[] bad = {
                null, "", "привет", "https://example.com/w/" + TOKEN,
                "sgugitbot://link?u=http%3A%2F%2Fexample.com&k=" + TOKEN,          // без TLS
                "sgugitbot://link?u=https%3A%2F%2Fexample.com%2Fpath&k=" + TOKEN,  // путь
                "sgugitbot://link?u=https%3A%2F%2Fuser%40example.com&k=" + TOKEN,  // логин в адресе
                "sgugitbot://link?u=https%3A%2F%2Fexample.com&k=short",
                "sgugitbot://link?u=https%3A%2F%2Fexample.com&k=" + TOKEN + "%2F..",
                "sgugitbot://link?u=https%3A%2F%2Fexample.com",
                "sgugitbot://link?k=" + TOKEN,
                "sgugitbot://link?u=%E0%A4%A&k=" + TOKEN,                          // сломанная кодировка
                "sgugitbot://link?u=https%3A%2F%2Fexample.com&k=" + TOKEN + new String(new char[700]).replace('\0', 'a'),
        };
        for (String s : bad) assertNull(s, Pairing.parse(s));
    }

    @Test
    public void tokenRule() {
        assertEquals(true, Pairing.validToken(TOKEN));
        assertEquals(false, Pairing.validToken("abc"));
        assertEquals(false, Pairing.validToken(null));
        assertEquals(false, Pairing.validToken("aaaaaaaaaaaaaaaa/"));
    }
}
