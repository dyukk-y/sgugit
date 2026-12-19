package com.sgugitbot.widget.core;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.awt.image.BufferedImage;

import org.junit.Test;

/** Рисование: любые размеры и состояния без исключений; рельеф детерминирован. */
public class RenderTest {
    static final float[][] SIZES = {{110, 110}, {170, 170}, {250, 110}, {360, 170}, {300, 229}, {360, 380}, {420, 600}, {180, 420}};
    static final String[] MOMENTS = {"2026-12-18T06:00", "2026-12-18T09:20", "2026-12-18T10:07", "2026-12-18T14:30",
            "2026-12-19T23:59", "2026-12-20T12:00"};

    @Test
    public void everySizeAndMoment() {
        for (boolean dark : new boolean[]{false, true}) {
            for (String m : MOMENTS) {
                long now = Preview.at(m);
                for (float[] s : SIZES) {
                    AwtGfx g = new AwtGfx(Math.round(s[0] * 2), Math.round(s[1] * 2));
                    WidgetRenderer.Result r = WidgetRenderer.render(g, 2, Palette.of(dark), Demo.schedule(now),
                            WidgetRenderer.Source.DEMO, now, false);
                    assertTrue(r.nextRedraw > now);
                    assertFalse(r.description.isEmpty());
                    assertTrue(r.tap.matches("d\\d{8}|dn|menu"));
                }
            }
        }
    }

    @Test
    public void botSignatureOnceInsideWidget() {
        long now = Preview.at("2026-12-18T09:20");
        Schedule msg = new Schedule();
        msg.messageTitle = "Код виджета больше не действует";
        msg.messageText = "Откройте бота.";
        for (float[] s : SIZES) {
            boolean small = s[0] < 250;
            for (WidgetRenderer.Source src : WidgetRenderer.Source.values()) {
                for (Schedule data : new Schedule[]{Demo.schedule(now), new Schedule()}) {
                    AwtGfx g = new AwtGfx(Math.round(s[0] * 2), Math.round(s[1] * 2));
                    WidgetRenderer.render(g, 2, Palette.of(false), data, src, now, false);
                    boolean large = !small && s[1] >= 230;
                    // «нет сети» важнее подписи; на большом подпись во второй строке остаётся.
                    int expected = src == WidgetRenderer.Source.CACHE && !large ? 0 : 1;
                    assertEquals(java.util.Arrays.toString(s) + " " + src, expected, g.avatars);
                    if (g.avatars > 0) {
                        assertTrue(g.avatarX >= 0 && g.avatarY >= 0);
                        assertTrue(g.avatarX + g.avatarD <= g.img.getWidth() && g.avatarY + g.avatarD <= g.img.getHeight());
                    }
                }
            }
            AwtGfx g = new AwtGfx(Math.round(s[0] * 2), Math.round(s[1] * 2));
            WidgetRenderer.render(g, 2, Palette.of(true), msg, WidgetRenderer.Source.LIVE, now, false);
            assertEquals("сообщение — без подписи", 0, g.avatars);
        }
    }

    @Test
    public void emptyAndMessage() {
        long now = Preview.at("2026-12-18T10:00");
        Schedule msg = new Schedule();
        msg.messageTitle = "Код виджета больше не действует";
        msg.messageText = "Откройте бота и скопируйте новый код.";
        for (float[] s : SIZES) {
            AwtGfx g = new AwtGfx(Math.round(s[0] * 2), Math.round(s[1] * 2));
            assertEquals("dn", WidgetRenderer.render(g, 2, Palette.of(false), new Schedule(), WidgetRenderer.Source.LIVE, now, false).tap);
            assertEquals("menu", WidgetRenderer.render(g, 2, Palette.of(true), msg, WidgetRenderer.Source.CACHE, now, false).tap);
        }
    }

    @Test
    public void longTextDoesNotBreakLayout() {
        long now = Preview.at("2026-12-18T09:20");
        Schedule s = Demo.schedule(now);
        for (Schedule.Lesson l : s.lessons) {
            l.subject = "Очень длинное название дисциплины про инженерную геодезию и маркшейдерию в строительстве";
            l.room = "Учебный геодезический полигон";
            l.teacher = "Константинопольский-Христорождественский К. К.";
        }
        for (float[] sz : SIZES) {
            AwtGfx g = new AwtGfx(Math.round(sz[0] * 2), Math.round(sz[1] * 2));
            WidgetRenderer.render(g, 2, Palette.of(false), s, WidgetRenderer.Source.LIVE, now, false);
        }
    }

    @Test
    public void liveTimerOnlyOnLargeWidget() {
        long now = Preview.at("2026-12-18T09:20");
        AwtGfx big = new AwtGfx(720, 760);
        WidgetRenderer.Result r = WidgetRenderer.render(big, 2, Palette.of(false), Demo.schedule(now), WidgetRenderer.Source.LIVE, now, false);
        assertEquals(Preview.at("2026-12-18T10:05"), r.timerUntil);
        assertTrue(r.timerSize > 0 && r.timerX > 0 && r.timerBaseline > 0);
        AwtGfx small = new AwtGfx(340, 340);
        assertEquals(0, WidgetRenderer.render(small, 2, Palette.of(false), Demo.schedule(now), WidgetRenderer.Source.LIVE, now, false).timerUntil);
    }

    @Test
    public void sameInputSamePicture() {
        long now = Preview.at("2026-12-18T09:20");
        BufferedImage a = Preview.widget(170, 170, false, Demo.schedule(now), WidgetRenderer.Source.DEMO, now);
        BufferedImage b = Preview.widget(170, 170, false, Demo.schedule(now), WidgetRenderer.Source.DEMO, now);
        assertEquals(a.getWidth(), b.getWidth());
        for (int y = 0; y < a.getHeight(); y += 7)
            for (int x = 0; x < a.getWidth(); x += 7) assertEquals(a.getRGB(x, y), b.getRGB(x, y));
    }

    @Test
    public void photoBackgroundEverySize() {
        long now = Preview.at("2026-12-18T09:20");
        java.awt.image.BufferedImage photo = new java.awt.image.BufferedImage(40, 90, java.awt.image.BufferedImage.TYPE_INT_RGB);
        for (float[] s : SIZES) {
            AwtGfx g = new AwtGfx(Math.round(s[0] * 2), Math.round(s[1] * 2));
            g.drawCover(photo);
            WidgetRenderer.Result r = WidgetRenderer.render(g, 2, Palette.PHOTO, Demo.schedule(now), WidgetRenderer.Source.LIVE, now, false);
            assertTrue(r.nextRedraw > now);
        }
    }

    @Test
    public void sunIsUpAtNoonInNovosibirsk() {
        double[] noon = Relief.sunNovosibirsk(Preview.at("2026-06-21T13:00"));
        double[] night = Relief.sunNovosibirsk(Preview.at("2026-06-21T01:30"));
        assertTrue(noon[0] > 50);
        assertTrue(night[0] < 0);
    }

    @Test
    public void sizeClasses() {
        assertEquals(WidgetRenderer.Size.SMALL, WidgetRenderer.sizeFor(170, 170));
        assertEquals(WidgetRenderer.Size.MEDIUM, WidgetRenderer.sizeFor(360, 170));
        assertEquals(WidgetRenderer.Size.LARGE, WidgetRenderer.sizeFor(360, 380));
    }

}
