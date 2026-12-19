package com.sgugitbot.widget.core;

/**
 * Холст, на котором рисуется виджет. Координаты — в пикселях.
 *
 * Вся раскладка живёт в чистой Java и рисует только через этот интерфейс:
 * на телефоне его реализует android.graphics, в тестах — java.awt. Поэтому то, что
 * проверяют тесты и что видно на картинках предпросмотра, — тот же самый код.
 */
public interface Gfx {
    int REGULAR = 400, MEDIUM = 500, SEMIBOLD = 600, BOLD = 700, HEAVY = 800;

    int width();

    int height();

    void fillRect(float x, float y, float w, float h, int argb);

    void fillCircle(float cx, float cy, float r, int argb);

    float textWidth(String s, float size, int weight);

    void drawText(String s, float x, float baseline, float size, int weight, int argb);

    /**
     * Обратный отсчёт до момента untilMillis. Телефон ставит сюда живой счётчик
     * (Chronometer), поэтому холст Android ничего не рисует; в тестах рисуется текст.
     */
    void drawTimer(long untilMillis, long nowMillis, float x, float baseline, float size, int weight, int argb);
}
