package com.sgugitbot.widget;

import android.graphics.Bitmap;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PorterDuff;
import android.graphics.PorterDuffXfermode;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.os.Build;

import com.sgugitbot.widget.core.Gfx;

/** Холст виджета на android.graphics. */
final class AndroidGfx implements Gfx {
    final Bitmap bitmap;
    private final Canvas canvas;
    /** Аватарка бота для подписи на виджете; null — подпись без картинки. */
    Bitmap avatar;
    /** Своё фото для фона; null — фото нет. */
    Bitmap backdrop;
    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG), stroke = new Paint(Paint.ANTI_ALIAS_FLAG),
            text = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.SUBPIXEL_TEXT_FLAG);

    AndroidGfx(int w, int h) {
        bitmap = Bitmap.createBitmap(Math.max(1, w), Math.max(1, h), Bitmap.Config.ARGB_8888);
        canvas = new Canvas(bitmap);
        stroke.setStyle(Paint.Style.STROKE);
        stroke.setStrokeCap(Paint.Cap.ROUND);
        stroke.setStrokeJoin(Paint.Join.ROUND);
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

    @Override public void drawPixels(int[] argb, int w, int h, float x, float y, float dw, float dh) {
        Bitmap b = Bitmap.createBitmap(argb, w, h, Bitmap.Config.ARGB_8888);
        Paint p = new Paint(Paint.FILTER_BITMAP_FLAG | Paint.DITHER_FLAG);
        canvas.drawBitmap(b, null, new RectF(x, y, x + dw, y + dh), p);
        b.recycle();
    }

    @Override public void strokeSegments(float[] xy, int count, float width, int argb) {
        stroke.setColor(argb);
        stroke.setStrokeWidth(width);
        canvas.drawLines(xy, 0, count * 4, stroke);
    }

    @Override public void strokePolygon(float[] xy, float width, int argb) {
        Path p = new Path();
        p.moveTo(xy[0], xy[1]);
        for (int i = 2; i < xy.length; i += 2) p.lineTo(xy[i], xy[i + 1]);
        p.close();
        stroke.setColor(argb);
        stroke.setStrokeWidth(width);
        canvas.drawPath(p, stroke);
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

    @Override
    public boolean drawBackdrop() {
        if (backdrop == null || backdrop.isRecycled()) return false;
        drawCover(backdrop);
        return true;
    }

    @Override
    public void beginLayer(float alpha) {
        int a = Math.round(Math.max(0f, Math.min(1f, alpha)) * 255);
        canvas.saveLayerAlpha(0, 0, bitmap.getWidth(), bitmap.getHeight(), a);
    }

    @Override
    public void endLayer() {
        canvas.restore();
    }

    /** Фото на весь холст с обрезкой по центру, как centerCrop. */
    void drawCover(Bitmap photo) {
        float k = Math.max(bitmap.getWidth() / (float) photo.getWidth(), bitmap.getHeight() / (float) photo.getHeight());
        float w = photo.getWidth() * k, h = photo.getHeight() * k;
        float x = (bitmap.getWidth() - w) / 2, y = (bitmap.getHeight() - h) / 2;
        canvas.drawBitmap(photo, null, new RectF(x, y, x + w, y + h), new Paint(Paint.FILTER_BITMAP_FLAG | Paint.DITHER_FLAG));
    }

    @Override
    public void drawAvatar(float x, float y, float d) {
        if (avatar == null || avatar.isRecycled()) return;
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
        BitmapShader sh = new BitmapShader(avatar, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP);
        Matrix m = new Matrix();
        m.setScale(d / avatar.getWidth(), d / avatar.getHeight());
        m.postTranslate(x, y);
        sh.setLocalMatrix(m);
        p.setShader(sh);
        canvas.drawCircle(x + d / 2, y + d / 2, d / 2, p);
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
