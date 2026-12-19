package com.sgugitbot.widget.core;

import javax.imageio.ImageIO;
import java.awt.AlphaComposite;
import java.awt.Color;
import java.awt.Font;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.Ellipse2D;
import java.awt.geom.Rectangle2D;
import java.awt.image.BufferedImage;
import java.io.File;
import java.util.HashMap;
import java.util.Map;

/** Холст на java.awt для тестов и картинок предпросмотра. Шрифт — Roboto, как на Android. */
public final class AwtGfx implements Gfx {
    public final BufferedImage img;
    private final Graphics2D g;
    private static final Map<Integer, Font> FONTS = new HashMap<Integer, Font>();

    public AwtGfx(int w, int h) {
        img = new BufferedImage(w, h, BufferedImage.TYPE_INT_ARGB);
        g = img.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING, RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_FRACTIONALMETRICS, RenderingHints.VALUE_FRACTIONALMETRICS_ON);
        g.setRenderingHint(RenderingHints.KEY_STROKE_CONTROL, RenderingHints.VALUE_STROKE_PURE);
    }

    static synchronized Font font(int weight) {
        Font f = FONTS.get(weight);
        if (f == null) {
            String dir = System.getProperty("fonts.dir", "");
            File file = new File(dir, "Roboto-" + weight + ".ttf");
            try {
                f = file.isFile() ? Font.createFont(Font.TRUETYPE_FONT, file)
                        : new Font(Font.SANS_SERIF, weight >= Gfx.SEMIBOLD ? Font.BOLD : Font.PLAIN, 10);
            } catch (Exception e) {
                f = new Font(Font.SANS_SERIF, Font.PLAIN, 10);
            }
            FONTS.put(weight, f);
        }
        return f;
    }

    private static Color c(int argb) {
        return new Color(argb, true);
    }

    @Override public int width() { return img.getWidth(); }

    @Override public int height() { return img.getHeight(); }

    @Override public void fillRect(float x, float y, float w, float h, int argb) {
        g.setColor(c(argb));
        g.fill(new Rectangle2D.Float(x, y, w, h));
    }

    @Override public void fillCircle(float cx, float cy, float r, int argb) {
        g.setColor(c(argb));
        g.fill(new Ellipse2D.Float(cx - r, cy - r, 2 * r, 2 * r));
    }

    @Override public float textWidth(String s, float size, int weight) {
        g.setFont(font(weight).deriveFont(size));
        return (float) g.getFontMetrics().getStringBounds(s, g).getWidth();
    }

    @Override public void drawText(String s, float x, float baseline, float size, int weight, int argb) {
        g.setFont(font(weight).deriveFont(size));
        g.setColor(c(argb));
        g.drawString(s, x, baseline);
    }

    @Override public void drawTimer(long until, long now, float x, float baseline, float size, int weight, int argb) {
        drawText(Words.countdown(until - now), x, baseline, size, weight, argb);
    }

    public void save(File f) throws Exception {
        g.setComposite(AlphaComposite.SrcOver);
        ImageIO.write(img, "png", f);
    }
}
