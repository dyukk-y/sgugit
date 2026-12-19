package com.sgugitbot.widget;

/** Версия приложения. build.sh берёт её отсюда для манифеста; сервер бота сообщает о новой версии. */
public final class BuildInfo {
    public static final int VERSION_CODE = 5;
    public static final String VERSION_NAME = "1.4";

    private BuildInfo() {
    }
}
