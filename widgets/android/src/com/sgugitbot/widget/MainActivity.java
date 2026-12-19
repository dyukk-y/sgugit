package com.sgugitbot.widget;

import android.app.Activity;
import android.app.AlertDialog;
import android.appwidget.AppWidgetManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.TextView;
import android.widget.Toast;

import com.sgugitbot.widget.core.Pairing;
import com.sgugitbot.widget.core.Palette;
import com.sgugitbot.widget.core.Relief;
import com.sgugitbot.widget.core.Schedule;
import com.sgugitbot.widget.core.WidgetRenderer;

import java.time.Instant;
import java.time.format.DateTimeFormatter;

/**
 * Единственный экран: как подключить расписание и как выглядит виджет.
 * Код подключения берётся из буфера обмена (только по нажатию) или из ссылки sgugitbot://link,
 * и перед сохранением человек видит, к какому серверу подключается.
 */
public final class MainActivity extends Activity {
    private static final DateTimeFormatter HM = DateTimeFormatter.ofPattern("HH:mm").withZone(Schedule.ZONE);
    private static final DateTimeFormatter DHM = DateTimeFormatter.ofPattern("d.MM, HH:mm").withZone(Schedule.ZONE);

    private final Handler ui = new Handler(Looper.getMainLooper());
    private Store store;
    private Bitmap avatar;
    private boolean busy;

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            renderPreview();
            ui.postDelayed(this, 60_000L);
        }
    };

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        setContentView(R.layout.activity_main);
        store = new Store(this);
        avatar = BitmapFactory.decodeResource(getResources(), R.drawable.bot_avatar);

        // Лаунчер открыл нас при добавлении виджета: сразу соглашаемся, иначе он уберёт виджет.
        Intent in = getIntent();
        if (in != null && AppWidgetManager.ACTION_APPWIDGET_CONFIGURE.equals(in.getAction())) {
            int id = in.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID);
            setResult(RESULT_OK, new Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id));
            ScheduleWidget.requestRefresh(this);
        }

        ((TextView) findViewById(R.id.version)).setText(getString(R.string.version, BuildInfo.VERSION_NAME));
        findViewById(R.id.open_bot).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                openUrl("https://t.me/" + WidgetRenderer.BOT + "?start=wa");
            }
        });
        findViewById(R.id.update_open).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                openUrl("https://t.me/" + WidgetRenderer.BOT + "?start=wa");
            }
        });
        findViewById(R.id.paste).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                pasteFromClipboard();
            }
        });
        findViewById(R.id.pin).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                pin();
            }
        });
        findViewById(R.id.refresh).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                refresh();
            }
        });
        findViewById(R.id.unlink).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                confirmUnlink();
            }
        });
        View pinBtn = findViewById(R.id.pin);
        boolean canPin = AppWidgetManager.getInstance(this).isRequestPinAppWidgetSupported();
        pinBtn.setVisibility(canPin ? View.VISIBLE : View.GONE);
        findViewById(R.id.pin_hint).setVisibility(canPin ? View.GONE : View.VISIBLE);

        handleLink(in);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleLink(intent);
    }

    @Override
    protected void onResume() {
        super.onResume();
        drawHeader();
        bind();
        ui.removeCallbacks(tick);
        ui.post(tick);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        // Android 10+ отдаёт буфер обмена только окну в фокусе; смотрим лишь описание, не текст.
        if (hasFocus) updateClipHint();
    }

    @Override
    protected void onPause() {
        ui.removeCallbacks(tick);
        super.onPause();
    }

    // ── Состояние ────────────────────────────────────────────────────────

    private void bind() {
        boolean linked = store.linked();
        findViewById(R.id.setup).setVisibility(linked ? View.GONE : View.VISIBLE);
        findViewById(R.id.linked).setVisibility(linked ? View.VISIBLE : View.GONE);
        Schedule cached = linked ? store.cached(System.currentTimeMillis()) : null;
        boolean outdated = cached != null && cached.androidVersion > BuildInfo.VERSION_CODE;
        findViewById(R.id.update).setVisibility(outdated ? View.VISIBLE : View.GONE);
        if (linked) {
            ((TextView) findViewById(R.id.status)).setText(statusText());
        } else {
            updateClipHint();
        }
        renderPreview();
    }

    private String statusText() {
        StringBuilder sb = new StringBuilder();
        long now = System.currentTimeMillis();
        Schedule s = store.cached(now);
        if (s != null && !s.isMessage() && !s.group.isEmpty()) sb.append("Группа ").append(s.group).append(". ");
        long at = store.fetchedAt();
        if (at > 0) {
            boolean today = Instant.ofEpochMilli(at).atZone(Schedule.ZONE).toLocalDate()
                    .equals(Instant.ofEpochMilli(now).atZone(Schedule.ZONE).toLocalDate());
            sb.append("Обновлено ").append(today ? "в " + HM.format(Instant.ofEpochMilli(at)) : DHM.format(Instant.ofEpochMilli(at)))
                    .append(". ");
        } else {
            sb.append("Расписание ещё не загружено. ");
        }
        if (store.failedAt() > at) sb.append("Последняя попытка обновиться не удалась — проверьте интернет. ");
        sb.append("Сервер: ").append(host(store.base())).append('.');
        return sb.toString();
    }

    private static String host(String base) {
        return base.startsWith("https://") ? base.substring(8) : base;
    }

    private boolean isDark() {
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
    }

    // ── Картинки ─────────────────────────────────────────────────────────

    /** Шапка — та же топокарта, что на виджете, с пунктом ГГС; меняется со временем суток. */
    private void drawHeader() {
        final ImageView iv = findViewById(R.id.relief);
        iv.post(new Runnable() {
            @Override
            public void run() {
                int w = iv.getWidth(), h = iv.getHeight();
                if (w <= 0 || h <= 0) return;
                float density = getResources().getDisplayMetrics().density;
                float scale = Math.min(density, (float) Math.sqrt(1_200_000.0 / (w * (double) h) * density * density));
                int bw = Math.round(w / density * scale), bh = Math.round(h / density * scale);
                AndroidGfx g = new AndroidGfx(bw, bh, avatar);
                Palette p = Palette.of(isDark());
                Relief.draw(g, p, w / density, h / density, scale, "sgugit-app", 0.82f, 0.38f, true, System.currentTimeMillis());
                // Низ шапки растворяется в фоне экрана, под заголовком карта спокойнее.
                fadeBottom(g, p.bg, bh, scale);
                iv.setImageBitmap(g.bitmap);
            }
        });
    }

    private static void fadeBottom(AndroidGfx g, int bg, int bh, float scale) {
        int band = Math.round(90 * scale);
        for (int i = 0; i < band; i++) {
            float t = (float) i / band;
            g.fillRect(0, bh - band + i, g.width(), 1, Palette.alpha(bg, t * t * 0.92f));
        }
    }

    private void renderPreview() {
        final ImageView iv = findViewById(R.id.preview);
        if (iv.getWidth() == 0) {
            iv.post(new Runnable() {
                @Override
                public void run() {
                    if (iv.getWidth() > 0) renderPreview();
                }
            });
        }
        TextView cap = findViewById(R.id.preview_caption);
        long now = System.currentTimeMillis();
        Object[] d = ScheduleWidget.data(this, now);
        Schedule s = (Schedule) d[0];
        WidgetRenderer.Source src = (WidgetRenderer.Source) d[1];
        cap.setText(src == WidgetRenderer.Source.DEMO ? R.string.preview_caption_demo : R.string.preview_caption);
        float density = getResources().getDisplayMetrics().density;
        // Ширина — как у карточки на экране (в пределах среднего виджета), высота — 2 ряда рабочего стола.
        float wDp = iv.getWidth() > 0 ? Math.max(260, Math.min(420, iv.getWidth() / density)) : 340, hDp = 160;
        AndroidGfx g = new AndroidGfx(Math.round(wDp * density), Math.round(hDp * density), avatar);
        WidgetRenderer.Result r = WidgetRenderer.render(g, density, Palette.of(isDark()), s, src, now, false);
        iv.setImageBitmap(g.bitmap);
        iv.setContentDescription(r.description);
    }

    // ── Подключение ──────────────────────────────────────────────────────

    private void updateClipHint() {
        View hint = findViewById(R.id.clip_hint);
        if (store.linked()) {
            hint.setVisibility(View.GONE);
            return;
        }
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        boolean text = false;
        try {
            ClipDescription desc = cm != null ? cm.getPrimaryClipDescription() : null;
            text = desc != null && (desc.hasMimeType(ClipDescription.MIMETYPE_TEXT_PLAIN)
                    || desc.hasMimeType(ClipDescription.MIMETYPE_TEXT_URILIST));
        } catch (SecurityException ignored) {
            // Нет фокуса — подсказки просто не будет.
        }
        hint.setVisibility(text ? View.VISIBLE : View.GONE);
    }

    private void pasteFromClipboard() {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        String raw = null;
        try {
            ClipData clip = cm != null ? cm.getPrimaryClip() : null;
            if (clip != null && clip.getItemCount() > 0) {
                CharSequence cs = clip.getItemAt(0).coerceToText(this);
                if (cs != null) raw = cs.toString();
            }
        } catch (SecurityException ignored) {
            raw = null;
        }
        Pairing p = Pairing.parse(raw);
        if (p == null) {
            new AlertDialog.Builder(this).setMessage(R.string.no_code).setPositiveButton(android.R.string.ok, null).show();
            return;
        }
        confirmLink(p);
    }

    private void handleLink(Intent in) {
        if (in == null || !Intent.ACTION_VIEW.equals(in.getAction())) return;
        Uri u = in.getData();
        if (u == null) return;
        // Ссылку не обрабатываем повторно, например после поворота экрана.
        in.setAction(null);
        Pairing p = Pairing.parse(u.toString());
        if (p == null) {
            Toast.makeText(this, R.string.no_code, Toast.LENGTH_LONG).show();
            return;
        }
        confirmLink(p);
    }

    private void confirmLink(final Pairing p) {
        if (store.linked() && p.base.equals(store.base()) && p.token.equals(store.token())) {
            Toast.makeText(this, R.string.linked_toast, Toast.LENGTH_SHORT).show();
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle(R.string.confirm_title)
                .setMessage(store.linked() && !p.base.equals(store.base())
                        ? getString(R.string.confirm_replace, host(store.base()), p.host())
                        : getString(R.string.confirm_text, p.host()))
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.confirm_yes, new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        store.link(p);
                        clearClipboardIfOurs();
                        Toast.makeText(MainActivity.this, R.string.linked_toast, Toast.LENGTH_SHORT).show();
                        bind();
                        refresh();
                    }
                })
                .show();
    }

    /** Код больше не нужен в буфере обмена — убираем, чтобы его не вставили куда-то ещё. */
    private void clearClipboardIfOurs() {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm == null) return;
        try {
            ClipData clip = cm.getPrimaryClip();
            if (clip == null || clip.getItemCount() == 0) return;
            CharSequence cs = clip.getItemAt(0).coerceToText(this);
            if (cs != null && Pairing.parse(cs.toString()) != null) {
                if (android.os.Build.VERSION.SDK_INT >= 28) cm.clearPrimaryClip();
                else cm.setPrimaryClip(ClipData.newPlainText("", ""));
            }
        } catch (SecurityException ignored) {
            // не страшно
        }
    }

    private void confirmUnlink() {
        new AlertDialog.Builder(this)
                .setTitle(R.string.unlink_title)
                .setMessage(R.string.unlink_text)
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.unlink_yes, new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        store.unlink();
                        ScheduleWidget.requestRefresh(MainActivity.this);
                        bind();
                    }
                })
                .show();
    }

    // ── Действия ─────────────────────────────────────────────────────────

    private void refresh() {
        if (busy || !store.linked()) return;
        busy = true;
        final Button b = findViewById(R.id.refresh);
        b.setEnabled(false);
        b.setText(R.string.refreshing);
        final Context app = getApplicationContext();
        new Thread(new Runnable() {
            @Override
            public void run() {
                final boolean ok = ScheduleWidget.refresh(app, new Store(app));
                ScheduleWidget.redrawAll(app);
                ui.post(new Runnable() {
                    @Override
                    public void run() {
                        busy = false;
                        if (isFinishing() || isDestroyed()) return;
                        b.setEnabled(true);
                        b.setText(R.string.refresh);
                        Toast.makeText(MainActivity.this, ok ? R.string.refreshed : R.string.refresh_failed,
                                ok ? Toast.LENGTH_SHORT : Toast.LENGTH_LONG).show();
                        bind();
                    }
                });
            }
        }, "sgugit-refresh").start();
    }

    private void pin() {
        AppWidgetManager mgr = AppWidgetManager.getInstance(this);
        boolean ok = false;
        try {
            ok = mgr.isRequestPinAppWidgetSupported()
                    && mgr.requestPinAppWidget(new ComponentName(this, ScheduleWidget.class), null, null);
        } catch (IllegalStateException ignored) {
            ok = false;
        }
        if (!ok) {
            new AlertDialog.Builder(this).setMessage(R.string.pin_unsupported).setPositiveButton(android.R.string.ok, null).show();
        }
    }

    private void openUrl(String url) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, R.string.no_telegram, Toast.LENGTH_LONG).show();
        }
    }
}
