package com.sgugitbot.widget;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.util.Log;

/**
 * «Обновись, как только появится интернет». Ставится, когда обновление не удалось; система
 * запускает его сама при появлении сети (без разрешений и без постоянной работы в фоне).
 * Пока сети нет, виджет живёт на сохранённом расписании.
 */
public final class NetJob extends JobService {
    private static final int ID = 7101;

    static void schedule(Context c) {
        JobScheduler js = (JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (js == null) return;
        try {
            if (js.getPendingJob(ID) != null) return;
            js.schedule(new JobInfo.Builder(ID, new ComponentName(c, NetJob.class))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                    .setBackoffCriteria(60_000L, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
                    .build());
        } catch (RuntimeException e) {
            Log.w(ScheduleWidget.TAG, "не удалось попросить систему подождать сеть", e);
        }
    }

    static void cancel(Context c) {
        JobScheduler js = (JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (js == null) return;
        try {
            if (js.getPendingJob(ID) != null) js.cancel(ID);
        } catch (RuntimeException ignored) {
            // не страшно: задача просто отработает впустую
        }
    }

    @Override
    public boolean onStartJob(final JobParameters params) {
        final Context app = getApplicationContext();
        new Thread(new Runnable() {
            @Override
            public void run() {
                boolean ok = false;
                try {
                    Store store = new Store(app);
                    // Подключено и есть хоть один виджет — иначе обновлять нечего.
                    if (store.linked() && ScheduleWidget.placed(app)) ok = ScheduleWidget.refresh(app, store);
                    else ok = true;
                    ScheduleWidget.redrawAll(app);
                } catch (Throwable t) {
                    Log.w(ScheduleWidget.TAG, "обновление по сети не удалось", t);
                } finally {
                    // Сервер не ответил, хотя сеть есть, — система повторит позже (с паузой).
                    jobFinished(params, !ok);
                }
            }
        }, "sgugit-net").start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return true;
    }
}
