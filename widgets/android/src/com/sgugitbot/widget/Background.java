package com.sgugitbot.widget;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.Log;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;

/**
 * Своё фото на фоне виджета. Человек присылает его боту, сервер отдаёт по личному ключу
 * (GET /w/bg), приложение хранит копию в своей закрытой папке и рисует виджет поверх неё.
 * Версию фото сервер присылает в расписании (поле bg): поменялась — скачиваем заново,
 * стала 0 — удаляем файл, и на фоне снова рельеф.
 */
final class Background {
    private static final String FILE = "bg.jpg";
    private static final int MAX_SIDE = 4096;
    private static final int DECODE_SIDE = 1600;

    private Background() {
    }

    private static File file(Context c) {
        return new File(c.getFilesDir(), FILE);
    }

    /** Своё фото уже скачано. */
    static boolean exists(Context c) {
        File f = file(c);
        return f.isFile() && f.length() > 0;
    }

    static void clear(Context c) {
        File f = file(c);
        if (f.exists() && !f.delete()) Log.w(ScheduleWidget.TAG, "не удалось удалить фон");
    }

    /** Приводит фото к версии из расписания. Ошибка сети — оставляем прежнее, попробуем в следующий раз. */
    static void sync(Context c, Store store, long ver) {
        if (ver == store.bgVersion() && (ver == 0 || file(c).exists())) return;
        if (ver <= 0) {
            clear(c);
            store.bgSaved(0);
            return;
        }
        try {
            byte[] jpeg = Api.fetchBg(store.base(), store.token());
            if (jpeg == null) {
                clear(c);
                store.bgSaved(0);
                return;
            }
            if (!valid(jpeg)) throw new IOException("сервер прислал не фото");
            File tmp = new File(c.getFilesDir(), FILE + ".tmp");
            FileOutputStream out = new FileOutputStream(tmp);
            try {
                out.write(jpeg);
                out.getFD().sync();
            } finally {
                out.close();
            }
            if (!tmp.renameTo(file(c))) {
                tmp.delete();
                throw new IOException("не удалось сохранить фон");
            }
            store.bgSaved(ver);
        } catch (IOException e) {
            Log.i(ScheduleWidget.TAG, "фон не скачался: " + e.getMessage());
        }
    }

    private static boolean valid(byte[] jpeg) {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length, o);
        return o.outWidth > 0 && o.outHeight > 0 && o.outWidth <= MAX_SIDE && o.outHeight <= MAX_SIDE;
    }

    /** Фото для рисования или null — тогда на фоне рельеф. Вызывающий освобождает картинку (recycle). */
    static Bitmap load(Context c) {
        File f = file(c);
        if (!f.isFile() || f.length() > Api.BG_MAX) return null;
        try {
            BitmapFactory.Options o = new BitmapFactory.Options();
            o.inJustDecodeBounds = true;
            BitmapFactory.decodeFile(f.getPath(), o);
            if (o.outWidth <= 0 || o.outHeight <= 0 || o.outWidth > MAX_SIDE || o.outHeight > MAX_SIDE) return null;
            int sample = 1;
            while (Math.max(o.outWidth, o.outHeight) / (sample * 2) >= DECODE_SIDE) sample *= 2;
            BitmapFactory.Options d = new BitmapFactory.Options();
            d.inSampleSize = sample;
            d.inPreferredConfig = Bitmap.Config.ARGB_8888;
            return BitmapFactory.decodeFile(f.getPath(), d);
        } catch (OutOfMemoryError e) {
            Log.w(ScheduleWidget.TAG, "не хватило памяти на фон", e);
            return null;
        }
    }
}
