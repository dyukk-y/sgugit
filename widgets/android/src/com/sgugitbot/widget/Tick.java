package com.sgugitbot.widget;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/**
 * Внутренние сигналы виджету: перерисоваться к началу пары и обновиться по кнопке.
 * Приёмник закрыт для других приложений (exported=false), в отличие от самого виджета,
 * которому лаунчер обязан достучаться.
 */
public final class Tick extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        String a = intent.getAction();
        if (ScheduleWidget.ACTION_REDRAW.equals(a)) {
            ScheduleWidget.work(context, false, goAsync());
        } else if (ScheduleWidget.ACTION_REFRESH.equals(a)) {
            ScheduleWidget.work(context, true, goAsync());
        } else if (Intent.ACTION_MY_PACKAGE_REPLACED.equals(a)
                || Intent.ACTION_TIME_CHANGED.equals(a) || Intent.ACTION_TIMEZONE_CHANGED.equals(a)) {
            // Будильники сбрасываются после перезагрузки и смены времени — расставляем заново.
            ScheduleWidget.work(context, false, goAsync());
        }
    }
}
