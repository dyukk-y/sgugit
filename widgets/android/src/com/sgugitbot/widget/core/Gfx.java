package com.sgugitbot.widget.core;

/**
 * Холст, на котором рисуется виджет. Координаты — в пикселях.
 *
 * Вся раскладка и рельеф живут в чистой Java и рисуют только через этот интерфейс:
 * на телефоне его реализует android.graphics, в тестах — java.awt. Поэтому то, что
 * проверяют тесты и что видно на картинках предпросмотра, — тот же самый код.
 */
public interface Gfx {
    int REGULAR = 400, MEDIUM = 500, SEMIBOLD = 600, BOLD = 700, HEAVY = 800;

    int width();

    int height();

    void fillRect(float x, float y, float w, float h, int argb);

    void fillCircle(float cx, float cy, float r, int argb);

    /** Сетка цветов argb[w*h] растягивается на прямоугольник со сглаживанием. */
    void drawPixels(int[] argb, int w, int h, float x, float y, float dw, float dh);

    /** Отрезки: xy = x1,y1,x2,y2, … — count отрезков. */
    void strokeSegments(float[] xy, int count, float width, int argb);

    /** Замкнутый многоугольник по точкам x0,y0,x1,y1,… */
    void strokePolygon(float[] xy, float width, int argb);

    float textWidth(String s, float size, int weight);

    void drawText(String s, float x, float baseline, float size, int weight, int argb);

    /** Аватарка бота в круге диаметром d, левый верхний угол — x, y. */
    void drawAvatar(float x, float y, float d);

    /** Своё фото человека на весь холст (обрезка по центру). Возвращает false, если фото нет. */
    boolean drawBackdrop();

    /** Всё, что нарисовано до endLayer, ложится на холст с прозрачностью alpha (0…1). */
    void beginLayer(float alpha);

    void endLayer();


    /**
     * Обратный отсчёт до момента untilMillis. Телефон ставит сюда живой счётчик
     * (Chronometer), поэтому холст Android ничего не рисует; в тестах рисуется текст.
     */
    void drawTimer(long untilMillis, long nowMillis, float x, float baseline, float size, int weight, int argb);
}
