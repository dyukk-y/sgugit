package com.sgugitbot.widget;

/** Версия приложения. build.sh берёт её отсюда для манифеста; сервер бота сообщает о новой версии. */
public final class BuildInfo {
    public static final int VERSION_CODE = 4;
    public static final String VERSION_NAME = "1.3";

    private BuildInfo() {
    }
}
