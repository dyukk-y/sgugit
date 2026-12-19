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
        findViewById(R.id.look).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                startActivity(new Intent(MainActivity.this, SettingsActivity.class));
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
            bindRows();
            ((TextView) findViewById(R.id.bg_hint)).setText(ScheduleWidget.placed(this) ? R.string.bg_ready : R.string.bg_later);
        } else {
            updateClipHint();
        }
        renderPreview();
    }

    /** Сведения о подключении: группа, когда обновлено, сервер; отдельной строкой — если обновиться не удалось. */
    private void bindRows() {
        long now = System.currentTimeMillis();
        Schedule s = store.cached(now);
        String group = s != null && !s.isMessage() ? s.group : "";
        findViewById(R.id.row_group).setVisibility(group.isEmpty() ? View.GONE : View.VISIBLE);
        ((TextView) findViewById(R.id.group)).setText(group);
        long at = store.fetchedAt();
        String updated;
        if (at > 0) {
            boolean today = Instant.ofEpochMilli(at).atZone(Schedule.ZONE).toLocalDate()
                    .equals(Instant.ofEpochMilli(now).atZone(Schedule.ZONE).toLocalDate());
            updated = today ? "сегодня в " + HM.format(Instant.ofEpochMilli(at)) : DHM.format(Instant.ofEpochMilli(at));
        } else {
            updated = getString(R.string.not_loaded);
        }
        ((TextView) findViewById(R.id.updated)).setText(updated);
        ((TextView) findViewById(R.id.server)).setText(host(store.base()));
        findViewById(R.id.failed).setVisibility(store.failedAt() > at ? View.VISIBLE : View.GONE);
    }

    private static String host(String base) {
        return base.startsWith("https://") ? base.substring(8) : base;
    }

    private boolean isDark() {
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
    }

    // ── Картинки ─────────────────────────────────────────────────────────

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
        AndroidGfx g = new AndroidGfx(Math.round(wDp * density), Math.round(hDp * density));
        com.sgugitbot.widget.core.Look look = store.look();
        Bitmap photo = src == WidgetRenderer.Source.DEMO || !look.wantsPhoto() ? null : Background.load(this);
        Bitmap avatar = ScheduleWidget.avatar(this);
        g.avatar = avatar;
        WidgetRenderer.Result r = ScheduleWidget.paint(this, g, density, isDark(), look, s, src, now, photo);
        if (photo != null) photo.recycle();
        if (avatar != null) avatar.recycle();
        // Прозрачный фон — показываем на подложке «как обои», иначе его не видно.
        iv.setBackgroundResource(look.opacity < 100 ? R.drawable.preview_wall : R.drawable.preview_frame);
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
