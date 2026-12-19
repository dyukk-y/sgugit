package com.sgugitbot.widget.core;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertTrue;

import java.awt.image.BufferedImage;

import org.junit.Test;

/** Настройки вида: хранение, значения по умолчанию и что каждая из них меняет на картинке. */
public class LookTest {
    static final long NOW = Preview.at("2026-12-18T09:20");

    static AwtGfx draw(float w, float h, Palette p, Look look, WidgetRenderer.Source src) {
        AwtGfx g = new AwtGfx(Math.round(w * 2), Math.round(h * 2));
        WidgetRenderer.render(g, 2, p, Demo.schedule(NOW), src, NOW, false, look);
        return g;
    }

    @Test
    public void defaultsAndRoundTrip() {
        Look l = new Look();
        assertTrue(l.isDefault());
        assertEquals(100, l.opacity);
        assertTrue(l.brand && l.group && l.teacher && l.timer && l.hw);
        l.theme = Look.THEME_DARK; l.back = Look.BACK_PLAIN; l.opacity = 35; l.accent = 3; l.text = Look.TEXT_LARGE;
        l.brand = false; l.hw = false;
        Look r = Look.decode(l.encode());
        assertEquals(l.encode(), r.encode());
        assertFalse(r.isDefault());
        assertEquals(l.encode(), l.copy().encode());
    }

    @Test
    public void brokenValuesFallBackToDefaults() {
        for (String bad : new String[]{null, "", "мусор", "theme=9;back=-1;opacity=150;accent=99;text=7;brand=2",
                "theme=;opacity=abc;;=;brand", new String(new char[2000]).replace('\0', 'x')}) {
            assertTrue(String.valueOf(bad), Look.decode(bad).isDefault());
        }
        Look part = Look.decode("opacity=40;неизвестно=1;brand=0");
        assertEquals(40, part.opacity);
        assertFalse(part.brand);
        assertEquals(Look.THEME_AUTO, part.theme);
    }

    @Test
    public void themeAndAccent() {
        Look l = new Look();
        assertTrue(l.dark(true));
        assertFalse(l.dark(false));
        l.theme = Look.THEME_LIGHT;
        assertFalse(l.dark(true));
        l.theme = Look.THEME_DARK;
        assertTrue(l.dark(false));
        assertEquals(0, l.accentColor(false));            // «как в телефоне» — палитру не трогаем
        l.accent = 2;
        assertNotEquals(0, l.accentColor(false));
        assertNotEquals(l.accentColor(false), l.accentColor(true));
        assertEquals(Look.ACCENT_NAMES.length, Look.accentCount());
    }

    @Test
    public void photoOnlyWhenWanted() {
        Look l = new Look();
        assertTrue(l.wantsPhoto());
        l.back = Look.BACK_RELIEF;
        assertFalse(l.wantsPhoto());
        l.back = Look.BACK_PLAIN;
        assertFalse(l.wantsPhoto());
        l.back = Look.BACK_PHOTO;
        assertTrue(l.wantsPhoto());
    }

    @Test
    public void transparentBackgroundShowsWallpaper() {
        Look l = new Look();
        l.opacity = 0;
        AwtGfx g = draw(360, 170, Palette.LIGHT, l, WidgetRenderer.Source.LIVE);
        assertEquals("угол прозрачный", 0, (g.img.getRGB(2, 2) >>> 24));
        l.opacity = 50;
        int a = draw(360, 170, Palette.LIGHT, l, WidgetRenderer.Source.LIVE).img.getRGB(2, 2) >>> 24;
        assertTrue("полупрозрачный: " + a, a > 100 && a < 160);
        assertEquals(255, draw(360, 170, Palette.LIGHT, new Look(), WidgetRenderer.Source.LIVE).img.getRGB(2, 2) >>> 24);
    }

    @Test
    public void plainBackgroundIsFlat() {
        Look l = new Look();
        l.back = Look.BACK_PLAIN;
        BufferedImage img = draw(360, 380, Palette.LIGHT, l, WidgetRenderer.Source.LIVE).img;
        // Правый край большого виджета — без текста: у рельефа там горизонтали, у однотонного — ровный цвет.
        int x = img.getWidth() - 3;
        for (int y = 3; y < img.getHeight() / 3; y += 5) assertEquals(Palette.LIGHT.bg, img.getRGB(x, y));
        BufferedImage relief = draw(360, 380, Palette.LIGHT, new Look(), WidgetRenderer.Source.LIVE).img;
        boolean differs = false;
        for (int y = 3; y < relief.getHeight() / 3 && !differs; y += 5) differs = relief.getRGB(x, y) != Palette.LIGHT.bg;
        assertTrue("у рельефа фон не ровный", differs);
    }

    @Test
    public void brandCanBeHidden() {
        Look off = new Look();
        off.brand = false;
        for (float[] s : RenderTest.SIZES) {
            assertEquals(java.util.Arrays.toString(s), 0, draw(s[0], s[1], Palette.LIGHT, off, WidgetRenderer.Source.LIVE).avatars);
        }
    }

    @Test
    public void timerCanBeHidden() {
        Look off = new Look();
        off.timer = false;
        AwtGfx g = new AwtGfx(720, 760);
        assertEquals(0, WidgetRenderer.render(g, 2, Palette.LIGHT, Demo.schedule(NOW), WidgetRenderer.Source.LIVE, NOW, false, off).timerUntil);
        assertTrue(WidgetRenderer.render(new AwtGfx(720, 760), 2, Palette.LIGHT, Demo.schedule(NOW), WidgetRenderer.Source.LIVE, NOW, false, new Look()).timerUntil > 0);
    }

    @Test
    public void everyCombinationDrawsInEverySize() {
        long[] moments = {Preview.at("2026-12-18T09:20"), Preview.at("2026-12-18T19:30"), Preview.at("2026-12-20T12:00")};
        int n = 0;
        for (int theme = 0; theme <= 2; theme++)
            for (int back = 0; back <= 3; back++)
                for (int text = 0; text <= 2; text++)
                    for (int mask = 0; mask < 32; mask += 7) {
                        Look l = new Look();
                        l.theme = theme; l.back = back; l.text = text; l.accent = (n++) % Look.accentCount();
                        l.opacity = (n * 13) % 101;
                        l.brand = (mask & 1) != 0; l.group = (mask & 2) != 0; l.teacher = (mask & 4) != 0;
                        l.timer = (mask & 8) != 0; l.hw = (mask & 16) != 0;
                        long now = moments[n % moments.length];
                        for (float[] s : RenderTest.SIZES) {
                            AwtGfx g = new AwtGfx(Math.round(s[0] * 2), Math.round(s[1] * 2));
                            Palette p = back == Look.BACK_PHOTO ? Palette.PHOTO : Palette.of(l.dark(false));
                            WidgetRenderer.Result r = WidgetRenderer.render(g, 2, p, Demo.schedule(now), WidgetRenderer.Source.CACHE, now, false, l);
                            assertTrue(r.nextRedraw > now);
                            assertFalse(r.description.isEmpty());
                        }
                    }
    }

    @Test
    public void largeTextKeepsSizeClass() {
        Look big = new Look();
        big.text = Look.TEXT_LARGE;
        // Маленький виджет с крупным текстом остаётся маленьким (аватарка — в углу, без @имени).
        AwtGfx g = draw(170, 170, Palette.LIGHT, big, WidgetRenderer.Source.LIVE);
        assertEquals(1, g.avatars);
        assertTrue(g.avatarX + g.avatarD <= g.img.getWidth());
        AwtGfx large = draw(360, 380, Palette.LIGHT, big, WidgetRenderer.Source.LIVE);
        assertEquals(1, large.avatars);
    }
}
