package com.sgugitbot.widget;

import android.app.Activity;
import android.content.Context;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.LayerDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.CompoundButton;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;

import com.sgugitbot.widget.core.Look;
import com.sgugitbot.widget.core.Schedule;
import com.sgugitbot.widget.core.WidgetRenderer;

/**
 * «Вид виджета»: всё, что можно поменять, на одном экране, с живым превью сверху.
 * Каждое изменение сразу сохраняется и через мгновение перерисовывает виджеты на рабочем столе.
 */
public final class SettingsActivity extends Activity {
    /** Превью: маленький, средний и большой виджеты (dp). */
    private static final float[][] SIZES = {{170, 170}, {360, 170}, {360, 380}};
    private static final int SMALL = 0, MEDIUM = 1, LARGE = 2;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private Store store;
    private Look look;
    private Bitmap photo, avatar;
    private boolean hasPhoto;
    private int previewSize = MEDIUM;
    private RadioGroup sizeGroup;
    private View reset;
    private boolean pending;

    private final Runnable applyToWidgets = new Runnable() {
        @Override
        public void run() {
            pending = false;
            final Context app = getApplicationContext();
            new Thread(new Runnable() {
                @Override
                public void run() {
                    ScheduleWidget.redrawAll(app);
                }
            }, "sgugit-look").start();
        }
    };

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
        setContentView(R.layout.activity_settings);
        store = new Store(this);
        look = store.look();
        hasPhoto = store.linked() && Background.exists(this);
        photo = hasPhoto ? Background.load(this) : null;
        hasPhoto = photo != null;
        avatar = ScheduleWidget.avatar(this);
        if (saved != null) previewSize = Math.max(SMALL, Math.min(LARGE, saved.getInt("size", MEDIUM)));
        findViewById(R.id.back).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                finish();
            }
        });
        sizeGroup = chips((ViewGroup) findViewById(R.id.preview_size), new int[]{R.string.look_size_small,
                R.string.look_size_medium, R.string.look_size_large}, previewSize, new Pick() {
            @Override
            public void picked(int i) {
                previewSize = i;
                renderPreview();
            }
        });
        build();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putInt("size", previewSize);
    }

    @Override
    protected void onResume() {
        super.onResume();
        ui.removeCallbacks(tick);
        ui.post(tick);
    }

    @Override
    protected void onPause() {
        ui.removeCallbacks(tick);
        // Ушли с экрана — применяем сразу, не дожидаясь паузы.
        if (pending) {
            ui.removeCallbacks(applyToWidgets);
            applyToWidgets.run();
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        if (photo != null) photo.recycle();
        if (avatar != null) avatar.recycle();
        super.onDestroy();
    }

    // ── Изменения ──────────────────────────────────────────────────────

    private void changed() {
        store.setLook(look);
        renderPreview();
        reset.setVisibility(look.isDefault() ? View.GONE : View.VISIBLE);
        ui.removeCallbacks(applyToWidgets);
        pending = true;
        ui.postDelayed(applyToWidgets, 400);
    }

    /** Настройка только для большого виджета — показываем большой, чтобы было видно, что поменялось. */
    private void showLarge() {
        if (previewSize != LARGE) sizeGroup.check(sizeGroup.getChildAt(LARGE).getId());
    }

    private boolean isDark() {
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
    }

    private void renderPreview() {
        ImageView iv = findViewById(R.id.preview);
        float density = getResources().getDisplayMetrics().density;
        float[] sz = SIZES[previewSize];
        // Превью вписано в рамку 168 dp высотой: большой виджет — уменьшенный, но той же раскладки.
        float k = Math.min(1f, 168f / sz[1]);
        float scale = density * k;
        AndroidGfx g = new AndroidGfx(Math.round(sz[0] * scale), Math.round(sz[1] * scale));
        g.avatar = avatar;
        long now = System.currentTimeMillis();
        Object[] d = ScheduleWidget.data(this, now);
        WidgetRenderer.Result r = ScheduleWidget.paint(this, g, scale, isDark(), look, (Schedule) d[0],
                (WidgetRenderer.Source) d[1], now, photo);
        g.roundCorners(18 * scale);
        iv.setImageBitmap(g.bitmap);
        iv.setContentDescription(r.description);
    }

    // ── Экран ──────────────────────────────────────────────────────────

    private void build() {
        LinearLayout box = findViewById(R.id.options);
        box.removeAllViews();

        section(box, R.string.look_section_style);

        label(box, R.string.look_theme, null);
        chips(box, new int[]{R.string.look_theme_auto, R.string.look_theme_light, R.string.look_theme_dark},
                look.theme, new Pick() {
                    @Override
                    public void picked(int i) {
                        look.theme = i;
                        changed();
                    }
                });

        label(box, R.string.look_back, null);
        int backIdx = look.back == Look.BACK_PLAIN ? 1
                : look.back == Look.BACK_PHOTO || (look.back == Look.BACK_AUTO && hasPhoto) ? (hasPhoto ? 2 : 0) : 0;
        RadioGroup back = chips(box, new int[]{R.string.look_back_relief, R.string.look_back_plain, R.string.look_back_photo},
                backIdx, new Pick() {
                    @Override
                    public void picked(int i) {
                        look.back = i == 0 ? Look.BACK_RELIEF : i == 1 ? Look.BACK_PLAIN : Look.BACK_PHOTO;
                        changed();
                    }
                });
        back.getChildAt(2).setEnabled(hasPhoto);
        if (!hasPhoto) note(box, store.linked() ? R.string.look_photo_none : R.string.look_photo_demo);

        final TextView opValue = label(box, R.string.look_opacity, opacityText(look.opacity));
        SeekBar op = new SeekBar(this);
        op.setMax(20);
        op.setProgress(Math.round(look.opacity / 5f));
        op.setContentDescription(getString(R.string.look_opacity));
        op.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar s, int p, boolean fromUser) {
                if (!fromUser) return;
                look.opacity = p * 5;
                opValue.setText(opacityText(look.opacity));
                changed();
            }

            @Override public void onStartTrackingTouch(SeekBar s) { }

            @Override public void onStopTrackingTouch(SeekBar s) { }
        });
        LinearLayout.LayoutParams opLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(40));
        opLp.topMargin = dp(4);
        box.addView(op, opLp);
        note(box, R.string.look_opacity_hint);

        final TextView acValue = label(box, R.string.look_accent, Look.ACCENT_NAMES[look.accent]);
        box.addView(accents(acValue));
        note(box, R.string.look_accent_hint);

        label(box, R.string.look_text, null);
        chips(box, new int[]{R.string.look_text_small, R.string.look_text_normal, R.string.look_text_large},
                look.text, new Pick() {
                    @Override
                    public void picked(int i) {
                        look.text = i;
                        changed();
                    }
                });

        section(box, R.string.look_section_show);
        toggle(box, R.string.look_brand, R.string.look_brand_hint, look.brand, false, new Flip() {
            @Override
            public void flip(boolean on) {
                look.brand = on;
            }
        });
        TextView sub = new TextView(this);
        sub.setText(R.string.look_large);
        sub.setTextColor(getColor(R.color.accent));
        sub.setTextSize(14);
        sub.setTypeface(AndroidGfx.typeface(com.sgugitbot.widget.core.Gfx.MEDIUM));
        LinearLayout.LayoutParams subLp = wrapLp();
        subLp.topMargin = dp(22);
        box.addView(sub, subLp);
        toggle(box, R.string.look_group, R.string.look_group_hint, look.group, true, new Flip() {
            @Override
            public void flip(boolean on) {
                look.group = on;
            }
        });
        toggle(box, R.string.look_teacher, R.string.look_teacher_hint, look.teacher, true, new Flip() {
            @Override
            public void flip(boolean on) {
                look.teacher = on;
            }
        });
        toggle(box, R.string.look_timer, R.string.look_timer_hint, look.timer, true, new Flip() {
            @Override
            public void flip(boolean on) {
                look.timer = on;
            }
        });
        toggle(box, R.string.look_hw, R.string.look_hw_hint, look.hw, true, new Flip() {
            @Override
            public void flip(boolean on) {
                look.hw = on;
            }
        });

        Button r = new Button(this, null, 0, R.style.Btn_Tonal);
        r.setText(R.string.look_reset);
        LinearLayout.LayoutParams rLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(52));
        rLp.topMargin = dp(28);
        box.addView(r, rLp);
        r.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                look = new Look();
                build();
                changed();
            }
        });
        reset = r;
        reset.setVisibility(look.isDefault() ? View.GONE : View.VISIBLE);
        note(box, R.string.look_note).setPadding(0, dp(16), 0, 0);
        renderPreview();
    }

    private String opacityText(int v) {
        return v == 0 ? "прозрачный" : v + "%";
    }

    // ── Кирпичики ──────────────────────────────────────────────────────

    private interface Pick {
        void picked(int i);
    }

    private interface Flip {
        void flip(boolean on);
    }

    private int dp(float v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private LinearLayout.LayoutParams wrapLp() {
        return new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
    }

    private void section(LinearLayout box, int title) {
        TextView t = new TextView(this);
        t.setText(title);
        t.setTextColor(getColor(R.color.ink));
        t.setTextSize(20);
        LinearLayout.LayoutParams lp = wrapLp();
        lp.topMargin = dp(28);
        box.addView(t, lp);
    }

    /** Подпись настройки; value — текущее значение справа (или null). */
    private TextView label(LinearLayout box, int title, String value) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.BOTTOM);
        TextView t = new TextView(this);
        t.setText(title);
        t.setTextColor(getColor(R.color.ink));
        t.setTextSize(16);
        t.setTypeface(AndroidGfx.typeface(com.sgugitbot.widget.core.Gfx.MEDIUM));
        row.addView(t, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        TextView v = new TextView(this);
        v.setTextColor(getColor(R.color.ink3));
        v.setTextSize(14);
        if (value != null) v.setText(value);
        row.addView(v, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        LinearLayout.LayoutParams lp = wrapLp();
        lp.topMargin = dp(20);
        box.addView(row, lp);
        return v;
    }

    private TextView note(LinearLayout box, int text) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextColor(getColor(R.color.ink3));
        t.setTextSize(13);
        t.setLineSpacing(0, 1.15f);
        LinearLayout.LayoutParams lp = wrapLp();
        lp.topMargin = dp(6);
        box.addView(t, lp);
        return t;
    }

    /** Ряд кнопок-выборов одинаковой ширины. */
    private RadioGroup chips(ViewGroup parent, int[] labels, int checked, final Pick pick) {
        final RadioGroup g = new RadioGroup(this);
        g.setOrientation(RadioGroup.HORIZONTAL);
        for (int i = 0; i < labels.length; i++) {
            RadioButton b = new RadioButton(this);
            b.setId(View.generateViewId());
            b.setTag(i);
            b.setButtonDrawable(null);
            b.setBackgroundResource(R.drawable.chip);
            b.setTextColor(getColorStateList(R.color.chip_text));
            b.setTextSize(14);
            b.setGravity(Gravity.CENTER);
            b.setMaxLines(2);
            b.setEllipsize(TextUtils.TruncateAt.END);
            b.setPadding(dp(6), dp(8), dp(6), dp(8));
            b.setMinHeight(dp(40));
            b.setText(labels[i]);
            RadioGroup.LayoutParams lp = new RadioGroup.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1);
            if (i > 0) lp.setMarginStart(dp(8));
            g.addView(b, lp);
            if (i == checked) b.setChecked(true);
        }
        g.setOnCheckedChangeListener(new RadioGroup.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(RadioGroup group, int id) {
                View v = group.findViewById(id);
                if (v != null && ((RadioButton) v).isChecked()) pick.picked((Integer) v.getTag());
            }
        });
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(10);
        parent.addView(g, lp);
        return g;
    }

    /** Кружки цветов: первый — цвет телефона. */
    private View accents(final TextView value) {
        HorizontalScrollView sc = new HorizontalScrollView(this);
        sc.setHorizontalScrollBarEnabled(false);
        RadioGroup g = new RadioGroup(this);
        g.setOrientation(RadioGroup.HORIZONTAL);
        boolean dark = isDark();
        for (int i = 0; i < Look.accentCount(); i++) {
            RadioButton b = new RadioButton(this);
            b.setId(View.generateViewId());
            b.setTag(i);
            b.setButtonDrawable(null);
            int c = i == 0 ? getColor(R.color.accent) : Look.accentSample(i, dark);
            b.setBackground(swatch(c, i == 0));
            b.setContentDescription(Look.ACCENT_NAMES[i]);
            b.setText(i == 0 ? "A" : "");
            b.setTextColor(getColor(R.color.on_accent));
            b.setTextSize(13);
            b.setGravity(Gravity.CENTER);
            RadioGroup.LayoutParams lp = new RadioGroup.LayoutParams(dp(44), dp(44));
            if (i > 0) lp.setMarginStart(dp(10));
            g.addView(b, lp);
            if (i == look.accent) b.setChecked(true);
        }
        g.setOnCheckedChangeListener(new RadioGroup.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(RadioGroup group, int id) {
                View v = group.findViewById(id);
                if (v == null || !((RadioButton) v).isChecked()) return;
                look.accent = (Integer) v.getTag();
                value.setText(Look.ACCENT_NAMES[look.accent]);
                changed();
            }
        });
        sc.addView(g);
        LinearLayout.LayoutParams lp = wrapLp();
        lp.topMargin = dp(12);
        sc.setLayoutParams(lp);
        return sc;
    }

    /** Кружок цвета; выбранный — с кольцом вокруг. */
    private android.graphics.drawable.Drawable swatch(int color, boolean phone) {
        GradientDrawable fill = new GradientDrawable();
        fill.setShape(GradientDrawable.OVAL);
        fill.setColor(color);
        GradientDrawable ring = new GradientDrawable();
        ring.setShape(GradientDrawable.OVAL);
        ring.setColor(0);
        ring.setStroke(dp(2), getColor(R.color.ink));
        LayerDrawable checked = new LayerDrawable(new android.graphics.drawable.Drawable[]{ring, fill});
        checked.setLayerInset(1, dp(5), dp(5), dp(5), dp(5));
        GradientDrawable plain = new GradientDrawable();
        plain.setShape(GradientDrawable.OVAL);
        plain.setColor(color);
        LayerDrawable normal = new LayerDrawable(new android.graphics.drawable.Drawable[]{plain});
        normal.setLayerInset(0, dp(5), dp(5), dp(5), dp(5));
        StateListDrawable s = new StateListDrawable();
        s.addState(new int[]{android.R.attr.state_checked}, checked);
        s.addState(new int[]{}, normal);
        return s;
    }

    /** Строка с переключателем; нажатие на всю строку переключает. */
    private void toggle(LinearLayout box, int title, int hint, boolean on, final boolean largeOnly, final Flip flip) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinimumHeight(dp(56));
        row.setBackgroundResource(R.drawable.row_press);
        LinearLayout texts = new LinearLayout(this);
        texts.setOrientation(LinearLayout.VERTICAL);
        TextView t = new TextView(this);
        t.setText(title);
        t.setTextColor(getColor(R.color.ink));
        t.setTextSize(16);
        texts.addView(t);
        TextView h = new TextView(this);
        h.setText(hint);
        h.setTextColor(getColor(R.color.ink3));
        h.setTextSize(13);
        texts.addView(h);
        LinearLayout.LayoutParams tl = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1);
        tl.setMarginEnd(dp(12));
        row.addView(texts, tl);
        final Switch sw = new Switch(this);
        sw.setChecked(on);
        sw.setContentDescription(getString(title));
        row.addView(sw);
        sw.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton b, boolean v) {
                flip.flip(v);
                if (largeOnly) showLarge();
                changed();
            }
        });
        row.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                sw.toggle();
            }
        });
        LinearLayout.LayoutParams lp = wrapLp();
        lp.topMargin = dp(6);
        box.addView(row, lp);
    }
}
