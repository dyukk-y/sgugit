package com.sgugitbot.widget;

import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.PorterDuff;
import android.graphics.PorterDuffXfermode;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.os.Build;

import com.sgugitbot.widget.core.Gfx;

/** Холст виджета на android.graphics. */
final class AndroidGfx implements Gfx {
    final Bitmap bitmap;
    private final Canvas canvas;
    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG),
            text = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.SUBPIXEL_TEXT_FLAG);

    AndroidGfx(int w, int h) {
        bitmap = Bitmap.createBitmap(Math.max(1, w), Math.max(1, h), Bitmap.Config.ARGB_8888);
        canvas = new Canvas(bitmap);
    }

    private static final android.util.SparseArray<Typeface> FACES = new android.util.SparseArray<Typeface>();

    static synchronized Typeface typeface(int weight) {
        Typeface t = FACES.get(weight);
        if (t == null) {
            t = makeTypeface(weight);
            FACES.put(weight, t);
        }
        return t;
    }

    private static Typeface makeTypeface(int weight) {
        if (Build.VERSION.SDK_INT >= 28) return Typeface.create(Typeface.DEFAULT, weight, false);
        if (weight >= SEMIBOLD) return Typeface.create("sans-serif", Typeface.BOLD);
        if (weight >= MEDIUM) return Typeface.create("sans-serif-medium", Typeface.NORMAL);
        return Typeface.create("sans-serif", Typeface.NORMAL);
    }

    @Override public int width() { return bitmap.getWidth(); }

    @Override public int height() { return bitmap.getHeight(); }

    @Override public void fillRect(float x, float y, float w, float h, int argb) {
        fill.setColor(argb);
        canvas.drawRect(x, y, x + w, y + h, fill);
    }

    @Override public void fillCircle(float cx, float cy, float r, int argb) {
        fill.setColor(argb);
        canvas.drawCircle(cx, cy, r, fill);
    }

    @Override public float textWidth(String s, float size, int weight) {
        text.setTypeface(typeface(weight));
        text.setTextSize(size);
        return text.measureText(s);
    }

    @Override public void drawText(String s, float x, float baseline, float size, int weight, int argb) {
        text.setTypeface(typeface(weight));
        text.setTextSize(size);
        text.setColor(argb);
        canvas.drawText(s, x, baseline, text);
    }

    /** Живой счётчик ставит RemoteViews (Chronometer) — на картинке его нет. */
    @Override public void drawTimer(long until, long now, float x, float baseline, float size, int weight, int argb) {
    }

    /** Скругляет углы (до Android 12 лаунчер сам этого не делает). */
    void roundCorners(float r) {
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setXfermode(new PorterDuffXfermode(PorterDuff.Mode.DST_IN));
        Bitmap mask = Bitmap.createBitmap(bitmap.getWidth(), bitmap.getHeight(), Bitmap.Config.ALPHA_8);
        Canvas mc = new Canvas(mask);
        Paint mp = new Paint(Paint.ANTI_ALIAS_FLAG);
        mc.drawRoundRect(new RectF(0, 0, bitmap.getWidth(), bitmap.getHeight()), r, r, mp);
        canvas.drawBitmap(mask, 0, 0, p);
        mask.recycle();
    }
}
