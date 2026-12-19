package com.sgugitbot.widget.core;

import java.awt.Color;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.RoundRectangle2D;
import java.awt.image.BufferedImage;
import java.io.File;
import java.time.LocalDateTime;
import java.time.ZonedDateTime;

/**
 * Картинки предпросмотра без телефона: тот же код раскладки, холст java.awt.
 * Запуск: см. widgets/android/build.sh preview.
 */
public final class Preview {
    static final float SCALE = 2.75f; // ≈ 440 dpi, как у большинства телефонов

    public static BufferedImage widget(float wDp, float hDp, boolean dark, Schedule data, WidgetRenderer.Source src, long now) {
        AwtGfx g = new AwtGfx(Math.round(wDp * SCALE), Math.round(hDp * SCALE));
        WidgetRenderer.render(g, SCALE, Palette.of(dark), data, src, now, false);
        return g.img;
    }

    static long at(String local) {
        return ZonedDateTime.of(LocalDateTime.parse(local), Schedule.ZONE).toInstant().toEpochMilli();
    }

    /** Лист: строки — моменты дня, в строке маленький, средний и большой виджеты. */
    public static BufferedImage sheet(String[] moments, boolean dark, Schedule fixed) {
        float[][] sizes = {{170, 170}, {360, 170}, {360, 380}};
        int gap = Math.round(24 * SCALE), pad = Math.round(28 * SCALE);
        int rowH = Math.round(380 * SCALE);
        int w = pad * 2 + Math.round((170 + 360 + 360) * SCALE) + gap * 2;
        int h = pad * 2 + moments.length * rowH + (moments.length - 1) * gap;
        BufferedImage out = new BufferedImage(w, h, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = out.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
        g.setColor(dark ? new Color(0x0E1116) : new Color(0xB9C9C0));
        g.fillRect(0, 0, w, h);
        int y = pad;
        for (String m : moments) {
            long now = at(m);
            Schedule data = fixed != null ? fixed : Demo.schedule(now);
            WidgetRenderer.Source src = fixed != null ? WidgetRenderer.Source.LIVE : WidgetRenderer.Source.DEMO;
            int x = pad;
            for (float[] s : sizes) {
                BufferedImage wi = widget(s[0], s[1], dark, data, src, now);
                Graphics2D g2 = (Graphics2D) g.create();
                g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
                g2.setClip(new RoundRectangle2D.Float(x, y, wi.getWidth(), wi.getHeight(), 28 * SCALE, 28 * SCALE));
                g2.drawImage(wi, x, y, null);
                g2.dispose();
                x += wi.getWidth() + gap;
            }
            y += rowH + gap;
        }
        g.dispose();
        return out;
    }

    /** Картинка для списка виджетов в лаунчере: 2×2, пример расписания, скруглённые углы. */
    static void pickerImage(File out) throws Exception {
        long now = at("2026-12-18T10:05");
        BufferedImage wi = widget(170, 170, false, Demo.schedule(now), WidgetRenderer.Source.DEMO, now);
        BufferedImage img = new BufferedImage(wi.getWidth(), wi.getHeight(), BufferedImage.TYPE_INT_ARGB);
        Graphics2D g = img.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
        g.fill(new RoundRectangle2D.Float(0, 0, wi.getWidth(), wi.getHeight(), 32 * SCALE, 32 * SCALE));
        g.setComposite(java.awt.AlphaComposite.SrcIn);
        g.drawImage(wi, 0, 0, null);
        g.dispose();
        out.getParentFile().mkdirs();
        javax.imageio.ImageIO.write(img, "png", out);
    }

    /** Картинка для кнопки «👀 Как это выглядит» в боте: большой, средний и два маленьких (светлый и тёмный). */
    static void showcase(File out) throws Exception {
        float k = 2f;
        long now = at("2026-12-14T09:20");
        int w = 1528, h = 828;
        BufferedImage img = new BufferedImage(w, h, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = img.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BICUBIC);
        // Обои в духе Android: мягкий зелёно-серый градиент.
        g.setPaint(new java.awt.GradientPaint(0, 0, new Color(0xC9D6C3), w, h, new Color(0x8FA3A8)));
        g.fillRect(0, 0, w, h);
        Object[][] items = {
                {64f, 60f, 338f, 354f, false},
                {788f, 60f, 338f, 158f, false},
                {788f, 448f, 158f, 158f, false},
                {1148f, 448f, 158f, 158f, true},
        };
        for (Object[] it : items) {
            float x = (Float) it[0], y = (Float) it[1], ww = (Float) it[2], hh = (Float) it[3];
            boolean dark = (Boolean) it[4];
            AwtGfx wg = new AwtGfx(Math.round(ww * k), Math.round(hh * k));
            WidgetRenderer.render(wg, k, Palette.of(dark), Demo.schedule(now), WidgetRenderer.Source.DEMO, now, false);
            int iw = wg.img.getWidth(), ih = wg.img.getHeight();
            for (int i = 12; i > 0; i--) { // мягкая тень
                g.setColor(new Color(0, 0, 0, 5));
                g.fill(new RoundRectangle2D.Float(x - i * 0.6f, y + 6 - i * 0.3f, iw + i * 1.2f, ih + i * 1.2f, 56 + i, 56 + i));
            }
            Graphics2D g2 = (Graphics2D) g.create();
            g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
            g2.setClip(new RoundRectangle2D.Float(x, y, iw, ih, 56, 56));
            g2.drawImage(wg.img, Math.round(x), Math.round(y), null);
            g2.dispose();
        }
        g.dispose();
        out.getParentFile().mkdirs();
        javax.imageio.ImageWriter wr = javax.imageio.ImageIO.getImageWritersByFormatName("jpeg").next();
        javax.imageio.ImageWriteParam prm = wr.getDefaultWriteParam();
        prm.setCompressionMode(javax.imageio.ImageWriteParam.MODE_EXPLICIT);
        prm.setCompressionQuality(0.9f);
        out.delete(); // иначе от прежнего файла останется хвост
        try (javax.imageio.stream.ImageOutputStream os = javax.imageio.ImageIO.createImageOutputStream(out)) {
            wr.setOutput(os);
            wr.write(null, new javax.imageio.IIOImage(img, null, null), prm);
        }
        wr.dispose();
    }

    /** Лист «вид виджета»: одни и те же данные с разными настройками, на подложке-обоях. */
    static void looks(File out) throws Exception {
        long now = at("2026-12-18T09:20");
        String[] names = {"Как есть", "Тёмная, синий", "Однотонный, фиолетовый", "Прозрачный 0%", "Полупрозрачный 60%, светлая",
                "Крупный текст", "Мельче, без лишнего", "Своё фото"};
        Look[] ls = new Look[names.length];
        for (int i = 0; i < ls.length; i++) ls[i] = new Look();
        ls[1].theme = Look.THEME_DARK; ls[1].accent = 2;
        ls[2].back = Look.BACK_PLAIN; ls[2].accent = 3;
        ls[3].opacity = 0; ls[3].theme = Look.THEME_LIGHT;
        ls[4].opacity = 60; ls[4].theme = Look.THEME_LIGHT; ls[4].accent = 5;
        ls[5].text = Look.TEXT_LARGE;
        ls[6].text = Look.TEXT_SMALL; ls[6].brand = false; ls[6].group = false; ls[6].teacher = false; ls[6].hw = false; ls[6].timer = false;
        ls[7].back = Look.BACK_PHOTO;
        float k = 2f;
        int cols = 2, cellW = Math.round((360 + 170 + 18) * k) + 40, cellH = Math.round(380 * k) + 90;
        int w = cols * cellW + 40, h = ((names.length + cols - 1) / cols) * cellH + 40;
        BufferedImage img = new BufferedImage(w, h, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = img.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING, RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
        g.setPaint(new java.awt.GradientPaint(0, 0, new Color(0x8FA9B4), w, h, new Color(0xD9C9A3)));
        g.fillRect(0, 0, w, h);
        BufferedImage photo = new BufferedImage(400, 300, BufferedImage.TYPE_INT_RGB);
        Graphics2D pg = photo.createGraphics();
        pg.setPaint(new java.awt.GradientPaint(0, 0, new Color(0x2E5E8C), 400, 300, new Color(0xE08A3C)));
        pg.fillRect(0, 0, 400, 300);
        pg.setColor(new Color(0x1E3B2A));
        pg.fillOval(-60, 180, 300, 200);
        pg.fillOval(180, 200, 320, 180);
        pg.dispose();
        for (int i = 0; i < names.length; i++) {
            int x0 = 20 + (i % cols) * cellW, y0 = 20 + (i / cols) * cellH;
            g.setColor(new Color(0x15171A));
            g.setFont(AwtGfx.font(Gfx.SEMIBOLD).deriveFont(30f));
            g.drawString(names[i], x0 + 10, y0 + 40);
            float[][] sz = {{360, 380}, {170, 170}};
            int x = x0 + 10;
            for (float[] s2 : sz) {
                AwtGfx wg = new AwtGfx(Math.round(s2[0] * k), Math.round(s2[1] * k));
                Palette p = Palette.of(ls[i].dark(false));
                if (ls[i].back == Look.BACK_PHOTO) { wg.backdrop = photo; p = Palette.PHOTO; }
                WidgetRenderer.render(wg, k, p, Demo.schedule(now), WidgetRenderer.Source.LIVE, now, false, ls[i]);
                Graphics2D g2 = (Graphics2D) g.create();
                g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
                g2.setClip(new RoundRectangle2D.Float(x, y0 + 60, wg.img.getWidth(), wg.img.getHeight(), 44, 44));
                g2.drawImage(wg.img, x, y0 + 60, null);
                g2.dispose();
                x += wg.img.getWidth() + Math.round(18 * k);
            }
        }
        g.dispose();
        out.getParentFile().mkdirs();
        javax.imageio.ImageIO.write(img, "png", out);
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 2 && "--looks".equals(args[0])) {
            looks(new File(args[1]));
            return;
        }
        if (args.length == 2 && "--showcase".equals(args[0])) {
            showcase(new File(args[1]));
            return;
        }
        if (args.length == 2 && "--picker".equals(args[0])) {
            pickerImage(new File(args[1]));
            return;
        }
        File dir = new File(args.length > 0 ? args[0] : ".");
        dir.mkdirs();
        String[] day = {"2026-12-18T09:20", "2026-12-18T11:58", "2026-12-18T19:30"};
        javax.imageio.ImageIO.write(sheet(day, false, null), "png", new File(dir, "preview-light.png"));
        javax.imageio.ImageIO.write(sheet(day, true, null), "png", new File(dir, "preview-dark.png"));
        Schedule msg = new Schedule();
        msg.messageTitle = "Код виджета больше не действует";
        msg.messageText = "Откройте бота: ⚙️ Настройки → 📱 Виджет на телефон и скопируйте новый код.";
        javax.imageio.ImageIO.write(sheet(new String[]{"2026-12-18T09:20"}, false, msg), "png", new File(dir, "preview-message.png"));
        System.out.println("preview: " + dir.getAbsolutePath());
    }
}
