package com.sgugitbot.widget.core;

import javax.imageio.ImageIO;
import java.awt.AlphaComposite;
import java.awt.BasicStroke;
import java.awt.Color;
import java.awt.Font;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.Ellipse2D;
import java.awt.geom.Line2D;
import java.awt.geom.Path2D;
import java.awt.geom.Rectangle2D;
import java.awt.image.BufferedImage;
import java.io.File;
import java.util.HashMap;
import java.util.Map;

/** Холст на java.awt для тестов и картинок предпросмотра. Шрифт — Roboto, как на Android. */
public final class AwtGfx implements Gfx {
    public final BufferedImage img;
    private Graphics2D g;
    /** Своё фото для фона (для превью и тестов). */
    public BufferedImage backdrop;
    private final java.util.ArrayDeque<Object[]> layers = new java.util.ArrayDeque<Object[]>();
    private static BufferedImage avatar;
    private static boolean avatarTried;
    private static final Map<Integer, Font> FONTS = new HashMap<Integer, Font>();

    public AwtGfx(int w, int h) {
        img = new BufferedImage(w, h, BufferedImage.TYPE_INT_ARGB);
        g = img.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING, RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_FRACTIONALMETRICS, RenderingHints.VALUE_FRACTIONALMETRICS_ON);
        g.setRenderingHint(RenderingHints.KEY_STROKE_CONTROL, RenderingHints.VALUE_STROKE_PURE);
    }

    /** Сколько раз рисовали аватарку и где (для тестов). */
    public int avatars;
    public float avatarX, avatarY, avatarD;

    @Override
    public void drawAvatar(float x, float y, float d) {
        avatars++;
        avatarX = x; avatarY = y; avatarD = d;
        synchronized (AwtGfx.class) {
            if (!avatarTried) {
                avatarTried = true;
                try {
                    avatar = ImageIO.read(new File(System.getProperty("avatar", "res/drawable-nodpi/bot_avatar.jpg")));
                } catch (Exception e) {
                    avatar = null;
                }
            }
        }
        if (avatar == null) { fillCircle(x + d / 2, y + d / 2, d / 2, 0xFF888888); return; }
        Graphics2D g2 = (Graphics2D) g.create();
        g2.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BICUBIC);
        g2.setClip(new Ellipse2D.Float(x, y, d, d));
        g2.drawImage(avatar, Math.round(x), Math.round(y), Math.round(d), Math.round(d), null);
        g2.dispose();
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

    @Override public void drawPixels(int[] argb, int w, int h, float x, float y, float dw, float dh) {
        BufferedImage b = new BufferedImage(w, h, BufferedImage.TYPE_INT_ARGB);
        b.setRGB(0, 0, w, h, argb, 0, w);
        Graphics2D g2 = (Graphics2D) g.create();
        g2.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR);
        g2.drawImage(b, Math.round(x), Math.round(y), Math.round(dw), Math.round(dh), null);
        g2.dispose();
    }

    @Override public void strokeSegments(float[] xy, int count, float width, int argb) {
        g.setColor(c(argb));
        g.setStroke(new BasicStroke(width, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND));
        Path2D.Float p = new Path2D.Float();
        for (int i = 0; i < count; i++) {
            p.append(new Line2D.Float(xy[i * 4], xy[i * 4 + 1], xy[i * 4 + 2], xy[i * 4 + 3]), false);
        }
        g.draw(p);
    }

    @Override public void strokePolygon(float[] xy, float width, int argb) {
        Path2D.Float p = new Path2D.Float();
        p.moveTo(xy[0], xy[1]);
        for (int i = 2; i < xy.length; i += 2) p.lineTo(xy[i], xy[i + 1]);
        p.closePath();
        g.setColor(c(argb));
        g.setStroke(new BasicStroke(width, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND));
        g.draw(p);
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

    /** Фото на весь холст с обрезкой по центру (для превью с фоном человека). */
    public void drawCover(BufferedImage photo) {
        float k = Math.max(img.getWidth() / (float) photo.getWidth(), img.getHeight() / (float) photo.getHeight());
        int w = Math.round(photo.getWidth() * k), h = Math.round(photo.getHeight() * k);
        Graphics2D g2 = (Graphics2D) g.create();
        g2.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BICUBIC);
        g2.drawImage(photo, (img.getWidth() - w) / 2, (img.getHeight() - h) / 2, w, h, null);
        g2.dispose();
    }

    @Override
    public boolean drawBackdrop() {
        if (backdrop == null) return false;
        drawCover(backdrop);
        return true;
    }

    /** Слой: рисуем в отдельную картинку, в endLayer кладём её с прозрачностью. */
    @Override
    public void beginLayer(float alpha) {
        BufferedImage layer = new BufferedImage(img.getWidth(), img.getHeight(), BufferedImage.TYPE_INT_ARGB);
        Graphics2D lg = layer.createGraphics();
        lg.setRenderingHints(g.getRenderingHints());
        layers.push(new Object[]{g, layer, Math.max(0f, Math.min(1f, alpha))});
        g = lg;
    }

    @Override
    public void endLayer() {
        Object[] top = layers.pop();
        g.dispose();
        g = (Graphics2D) top[0];
        Graphics2D g2 = (Graphics2D) g.create();
        g2.setComposite(AlphaComposite.getInstance(AlphaComposite.SRC_OVER, (Float) top[2]));
        g2.drawImage((BufferedImage) top[1], 0, 0, null);
        g2.dispose();
    }

    public void save(File f) throws Exception {
        g.setComposite(AlphaComposite.SrcOver);
        ImageIO.write(img, "png", f);
    }
}
