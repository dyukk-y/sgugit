package com.sgugitbot.widget;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.res.Resources;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.util.TypedValue;
import android.view.View;
import android.widget.RemoteViews;

import com.sgugitbot.widget.core.Demo;
import com.sgugitbot.widget.core.Look;
import com.sgugitbot.widget.core.Palette;
import com.sgugitbot.widget.core.Schedule;
import com.sgugitbot.widget.core.WidgetRenderer;

/**
 * Виджет на рабочем столе.
 *
 * Обновление: система будит его раз в 30 минут (updatePeriodMillis) — тогда берём свежее
 * расписание с сервера; кроме того, сами перерисовываемся в начале и в конце пары и в полночь
 * (точный будильник, который не будит телефон). Картинка рисуется в двух темах сразу,
 * лаунчер сам показывает нужную, когда телефон переключает светлую и тёмную тему.
 *
 * Без интернета виджет работает сам: расписание на две недели вперёд лежит в кэше, текущая
 * и следующая пара, смена дня и чётность недели считаются на телефоне. Не вышло обновиться —
 * система разбудит нас, как только появится сеть (NetJob).
 */
public final class ScheduleWidget extends AppWidgetProvider {
    static final String TAG = "SgugitWidget";
    static final String ACTION_REDRAW = "com.sgugitbot.widget.REDRAW";
    static final String ACTION_REFRESH = "com.sgugitbot.widget.REFRESH";
    private static final long STALE = 25 * 60_000L;

    @Override
    public void onUpdate(Context context, AppWidgetManager mgr, int[] ids) {
        work(context, true);
    }

    @Override
    public void onAppWidgetOptionsChanged(Context context, AppWidgetManager mgr, int id, Bundle options) {
        work(context, false);
    }

    @Override
    public void onDisabled(Context context) {
        AlarmManager am = (AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
        if (am != null) am.cancel(redrawIntent(context));
    }

    /** Работа вне главного потока; goAsync даёт до 10 секунд — сеть ограничена 8+10 с, поэтому сначала рисуем из кэша. */
    private void work(Context context, boolean fetch) {
        work(context, fetch, goAsync());
    }

    static void work(final Context context, final boolean fetch, final PendingResult pr) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    Store store = new Store(context);
                    long now = System.currentTimeMillis();
                    boolean stale = now - store.fetchedAt() > STALE;
                    if (fetch || stale) {
                        if (store.json() != null || !store.linked()) redrawAll(context);
                        refresh(context, store);
                    }
                    redrawAll(context);
                } catch (Throwable t) {
                    Log.w(TAG, "виджет не обновился", t);
                } finally {
                    pr.finish();
                }
            }
        }, "sgugit-widget").start();
    }

    /** Свежие данные с сервера; при ошибке остаётся прежнее расписание с пометкой «нет сети». */
    static boolean refresh(Context context, Store store) {
        if (!store.linked()) return false;
        long now = System.currentTimeMillis();
        try {
            Api.Reply r = Api.fetch(store.base(), store.token(), placed(context));
            store.saved(r.json, now);
            NetJob.cancel(context);
            // Своё фото на фоне: только по настоящему расписанию, не по служебному сообщению.
            if (!r.schedule.isMessage()) Background.sync(context, store, r.schedule.bg);
            return true;
        } catch (Exception e) {
            Log.i(TAG, "нет связи с сервером бота: " + e.getMessage());
            store.failed(now);
            NetJob.schedule(context);
            return false;
        }
    }

    /** Хоть один виджет добавлен на рабочий стол. */
    static boolean placed(Context context) {
        try {
            int[] ids = AppWidgetManager.getInstance(context)
                    .getAppWidgetIds(new ComponentName(context, ScheduleWidget.class));
            return ids != null && ids.length > 0;
        } catch (RuntimeException e) {
            return false;
        }
    }

    static void redrawAll(Context context) {
        AppWidgetManager mgr = AppWidgetManager.getInstance(context);
        int[] ids = mgr.getAppWidgetIds(new ComponentName(context, ScheduleWidget.class));
        long next = Long.MAX_VALUE;
        Store store = new Store(context);
        Look look = store.look();
        Bitmap photo = ids.length > 0 && store.linked() && look.wantsPhoto() ? Background.load(context) : null;
        Bitmap avatar = ids.length > 0 ? avatar(context) : null;
        try {
            for (int id : ids) {
                try {
                    next = Math.min(next, draw(context, mgr, id, 1, photo, avatar, look));
                } catch (RuntimeException e) {
                    // Чаще всего — лаунчер не принял картинки по размеру: рисуем вдвое меньше.
                    Log.w(TAG, "виджет " + id + ": пробую картинку поменьше", e);
                    try {
                        next = Math.min(next, draw(context, mgr, id, 0.25, photo, avatar, look));
                    } catch (Throwable t) {
                        Log.w(TAG, "не удалось нарисовать виджет " + id, t);
                    }
                }
            }
        } finally {
            if (photo != null) photo.recycle();
            if (avatar != null) avatar.recycle();
        }
        if (ids.length > 0 && next != Long.MAX_VALUE) schedule(context, next);
    }

    /** Данные для показа: подключено — кэш (или «пример», пока ничего не скачано); иначе — пример. */
    static Object[] data(Context context, long now) {
        Store store = new Store(context);
        if (!store.linked()) return new Object[]{Demo.schedule(now), WidgetRenderer.Source.DEMO};
        Schedule s = store.cached(now);
        if (s == null) {
            Schedule wait = new Schedule();
            wait.messageTitle = store.json() == null ? "Загружаю расписание…" : "Расписание устарело";
            wait.messageText = "Подключитесь к интернету — виджет обновится сам.";
            return new Object[]{wait, WidgetRenderer.Source.LIVE};
        }
        // Сохранённое расписание кончилось: дальше без сети виджет не видит — честно говорим об этом.
        java.time.LocalDate today = java.time.Instant.ofEpochMilli(now).atZone(Schedule.ZONE).toLocalDate();
        java.time.LocalDate until = s.isMessage() ? null : s.coveredUntil();
        if (until != null && today.isAfter(until)) {
            Schedule old = new Schedule();
            old.messageTitle = "Расписание устарело";
            old.messageText = "Нет связи с сервером бота с " + com.sgugitbot.widget.core.Words.dayMonth(
                    java.time.Instant.ofEpochMilli(store.fetchedAt()).atZone(Schedule.ZONE).toLocalDate())
                    + ". Подключитесь к интернету — виджет обновится сам.";
            return new Object[]{old, WidgetRenderer.Source.CACHE};
        }
        boolean offline = store.failedAt() > 0 && now - store.fetchedAt() > 45 * 60_000L;
        return new Object[]{s, offline ? WidgetRenderer.Source.CACHE : WidgetRenderer.Source.LIVE};
    }

    /** Аватарка бота для подписи на виджете (144×144); не вышло — подпись без картинки. */
    static Bitmap avatar(Context context) {
        try {
            return BitmapFactory.decodeResource(context.getResources(), R.drawable.bot_avatar);
        } catch (RuntimeException e) {
            return null;
        } catch (OutOfMemoryError e) {
            return null;
        }
    }

    /** Палитра: на своём фото — белый текст под затемнением, иначе — цвета телефона и рельеф. */
    static Palette palette(Context context, boolean dark, Bitmap photo) {
        return photo != null ? Palette.PHOTO : Colors.palette(context, dark);
    }

    /**
     * Одна картинка виджета с настройками вида: её же показывают превью в приложении и экран настроек.
     * systemDark — тема телефона (для «как в телефоне»), photo — своё фото или null.
     */
    static WidgetRenderer.Result paint(Context context, AndroidGfx g, float scale, boolean systemDark, Look look,
                                       Schedule s, WidgetRenderer.Source src, long now, Bitmap photo) {
        Bitmap bg = src == WidgetRenderer.Source.DEMO || !look.wantsPhoto() ? null : photo;
        g.backdrop = bg;
        return WidgetRenderer.render(g, scale, palette(context, look.dark(systemDark), bg), s, src, now, false, look);
    }

    private static long draw(Context context, AppWidgetManager mgr, int id, double share, Bitmap photo, Bitmap avatar,
                             Look look) {
        Resources res = context.getResources();
        float density = res.getDisplayMetrics().density;
        Bundle o = mgr.getAppWidgetOptions(id);
        // Портретная ориентация: ширина — минимальная, высота — максимальная (так считает лаунчер).
        int wDp = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH, 0);
        int hDp = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT, 0);
        if (wDp <= 0 || hDp <= 0) { wDp = 170; hDp = 170; }
        // Лимит памяти картинок виджета — полтора экрана; две темы берут не больше 60% от него.
        android.util.DisplayMetrics dm = res.getDisplayMetrics();
        double budget = Math.min(1_000_000.0, dm.widthPixels * (double) dm.heightPixels * 0.6 / 2) * share;
        float scale = Math.min(density, (float) Math.sqrt(budget / (wDp * hDp)));
        int w = Math.round(wDp * scale), h = Math.round(hDp * scale);
        long now = System.currentTimeMillis();
        Object[] d = data(context, now);
        Schedule s = (Schedule) d[0];
        WidgetRenderer.Source src = (WidgetRenderer.Source) d[1];

        RemoteViews rv = new RemoteViews(context.getPackageName(), R.layout.widget);
        WidgetRenderer.Result light = null;
        for (int t = 0; t < 2; t++) {
            boolean dark = t == 1;
            AndroidGfx g = new AndroidGfx(w, h);
            g.avatar = avatar;
            WidgetRenderer.Result r = paint(context, g, scale, dark, look, s, src, now, photo);
            if (Build.VERSION.SDK_INT < 31) g.roundCorners(16 * scale);
            rv.setImageViewBitmap(dark ? R.id.img_dark : R.id.img_light, g.bitmap);
            int timer = dark ? R.id.timer_dark : R.id.timer_light;
            if (r.timerUntil > now) {
                // Живой обратный отсчёт: его ведёт сам лаунчер, без перерисовок раз в секунду.
                float k = density / scale;
                rv.setViewVisibility(timer, View.VISIBLE);
                rv.setTextViewTextSize(timer, TypedValue.COMPLEX_UNIT_PX, r.timerSize * k);
                rv.setTextColor(timer, r.timerColor);
                rv.setViewPadding(timer, Math.round(r.timerX * k), Math.round(r.timerBaseline * k - r.timerSize * k * 0.93f), 0, 0);
                long base = SystemClock.elapsedRealtime() + (r.timerUntil - now);
                rv.setChronometer(timer, base, null, true);
                rv.setChronometerCountDown(timer, true);
            } else {
                rv.setViewVisibility(timer, View.GONE);
            }
            if (!dark) light = r;
        }
        rv.setContentDescription(R.id.root, light.description);
        Intent open;
        if (src == WidgetRenderer.Source.DEMO) {
            open = new Intent(context, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            rv.setOnClickPendingIntent(R.id.root, PendingIntent.getActivity(context, 1, open,
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
        } else {
            open = new Intent(Intent.ACTION_VIEW, Uri.parse("https://t.me/" + WidgetRenderer.BOT + "?start=" + light.tap))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            rv.setOnClickPendingIntent(R.id.root, PendingIntent.getActivity(context, 2, open,
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
        }
        mgr.updateAppWidget(id, rv);
        return light.nextRedraw;
    }

    private static PendingIntent redrawIntent(Context context) {
        Intent i = new Intent(context, Tick.class).setAction(ACTION_REDRAW);
        return PendingIntent.getBroadcast(context, 3, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    /**
     * Перерисовка к началу или концу пары. Точный будильник без пробуждения телефона:
     * при выключенном экране он ждёт, пока экран включат, и срабатывает сразу. Если точные
     * будильники запрещены, остаётся неточный (система может сдвинуть его до 10 минут).
     */
    private static void schedule(Context context, long at) {
        AlarmManager am = (AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
        if (am == null) return;
        PendingIntent pi = redrawIntent(context);
        boolean exact = Build.VERSION.SDK_INT < 31 || am.canScheduleExactAlarms();
        try {
            // Модель уже кладёт 5 секунд запаса после границы пары; точному будильнику хватит секунды.
            if (exact) am.setExact(AlarmManager.RTC, Math.max(System.currentTimeMillis() + 1000, at - 4000), pi);
            else am.setWindow(AlarmManager.RTC, at, 60_000L, pi);
        } catch (SecurityException e) {
            am.setWindow(AlarmManager.RTC, at, 60_000L, pi);
        }
    }

    /** Нажатие «Обновить» в приложении и подключение: скачать и перерисовать все виджеты. */
    static void requestRefresh(Context context) {
        context.sendBroadcast(new Intent(context, Tick.class).setAction(ACTION_REFRESH));
    }
}
