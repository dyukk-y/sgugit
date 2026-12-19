#!/usr/bin/env bash
# Сборка Android-приложения виджета без Android Studio и Gradle.
#
#   ./build.sh deps      скачать зависимости в .deps/ (Maven Central, шрифты Roboto)
#   ./build.sh test      юнит-тесты ядра на обычной JVM
#   ./build.sh preview   картинки виджета в build/preview/
#   ./build.sh apk       подписанный APK → sgugit-widget.apk
#   ./build.sh           всё по очереди: test, preview, apk
#
# Нужны: JDK 17+, а также aapt2, dx (dalvik-exchange), zipalign, apksigner —
# в Ubuntu/Debian: apt install aapt dalvik-exchange zipalign apksigner android-sdk-platform-23
#
# Ключ подписи: .keystore/release.jks и .keystore/password (создаются при первой сборке).
# Сохраните их отдельно: обновление приложения ставится поверх только с тем же ключом.
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$PWD
DEPS=$ROOT/.deps
OUT=$ROOT/build
KS_DIR=${KEYSTORE_DIR:-$ROOT/.keystore}
BT=${BUILD_TOOLS:-/usr/lib/android-sdk/build-tools/debian}
AAPT2=${AAPT2:-$BT/aapt2}
DX=${DX:-$BT/dx}
ANDROID23=${ANDROID23:-/usr/lib/android-sdk/platforms/android-23/android.jar}
ANDROID_ALL=$DEPS/android-all-34.jar
JSON=$DEPS/json.jar
JUNIT=$DEPS/junit.jar
HAMCREST=$DEPS/hamcrest.jar
FONTS=$DEPS/fonts
MIN_SDK=26
TARGET_SDK=34

VERSION_CODE=$(sed -n 's/.*VERSION_CODE = \([0-9]*\);.*/\1/p' src/com/sgugitbot/widget/BuildInfo.java)
VERSION_NAME=$(sed -n 's/.*VERSION_NAME = "\([^"]*\)";.*/\1/p' src/com/sgugitbot/widget/BuildInfo.java)

say() { printf '\033[1m%s\033[0m\n' "$*"; }

fetch() { # url файл
  [ -s "$2" ] && return 0
  echo "  ↓ $(basename "$2")"
  curl -fsSL --retry 3 -o "$2.part" "$1" && mv "$2.part" "$2"
}

deps() {
  say "Зависимости → .deps/"
  mkdir -p "$DEPS" "$FONTS"
  local M=https://repo1.maven.org/maven2
  # Классы Android 14 для компиляции (Robolectric публикует их на Maven Central).
  fetch $M/org/robolectric/android-all/14-robolectric-10818077/android-all-14-robolectric-10818077.jar "$ANDROID_ALL"
  fetch $M/org/json/json/20240303/json-20240303.jar "$JSON"
  fetch $M/junit/junit/4.13.2/junit-4.13.2.jar "$JUNIT"
  fetch $M/org/hamcrest/hamcrest-core/1.3/hamcrest-core-1.3.jar "$HAMCREST"
  # Roboto — системный шрифт Android: картинки предпросмотра совпадают с телефоном.
  local w
  for w in 400 500 600 700 800; do
    if [ ! -s "$FONTS/Roboto-$w.ttf" ]; then
      local url
      url=$(curl -fsSL "https://fonts.googleapis.com/css2?family=Roboto:wght@$w" | grep -o 'https://[^)]*\.ttf' | head -1)
      fetch "$url" "$FONTS/Roboto-$w.ttf"
    fi
  done
}

need() { [ -s "$1" ] || { echo "нет $1 — запустите ./build.sh deps" >&2; exit 1; }; }

jvm_classes() {
  need "$JSON"; need "$JUNIT"; need "$HAMCREST"
  rm -rf "$OUT/jvm" && mkdir -p "$OUT/jvm"
  javac -encoding UTF-8 -Xlint:-options --release 8 -nowarn \
    -cp "$JSON:$JUNIT:$HAMCREST" -d "$OUT/jvm" \
    $(find src/com/sgugitbot/widget/core test -name '*.java')
}

run_tests() {
  say "Тесты"
  jvm_classes
  local classes
  classes=$(cd test && find . -name '*Test.java' | sed 's|^\./||; s|\.java$||; s|/|.|g' | sort)
  java -Djava.awt.headless=true -Dfonts.dir="$FONTS" -Davatar=res/drawable-nodpi/bot_avatar.jpg \
    -cp "$OUT/jvm:$JSON:$JUNIT:$HAMCREST" org.junit.runner.JUnitCore $classes
}

preview() {
  say "Картинки → build/preview/"
  jvm_classes
  local J="java -Djava.awt.headless=true -Dfonts.dir=$FONTS -Davatar=res/drawable-nodpi/bot_avatar.jpg -cp $OUT/jvm:$JSON"
  $J com.sgugitbot.widget.core.Preview "$OUT/preview"
  $J com.sgugitbot.widget.core.Preview --picker res/drawable-nodpi/widget_preview.png
  $J com.sgugitbot.widget.core.Preview --showcase "$ROOT/preview.jpg"
  $J com.sgugitbot.widget.core.Preview --looks "$OUT/preview/looks.png"
}

keystore() {
  [ -s "$KS_DIR/release.jks" ] && return 0
  say "Новый ключ подписи → $KS_DIR"
  mkdir -p "$KS_DIR" && chmod 700 "$KS_DIR"
  head -c 24 /dev/urandom | base64 | tr -d '/+=' > "$KS_DIR/password"
  chmod 600 "$KS_DIR/password"
  keytool -genkeypair -keystore "$KS_DIR/release.jks" -storetype PKCS12 -alias sgugit \
    -keyalg EC -groupname secp256r1 -sigalg SHA256withECDSA -validity 18250 \
    -storepass:file "$KS_DIR/password" -dname "CN=SgugitScheduleBot Widget" >/dev/null
}

apk() {
  say "APK $VERSION_NAME ($VERSION_CODE)"
  need "$ANDROID_ALL"; need "$ANDROID23"
  [ -s res/drawable-nodpi/widget_preview.png ] || preview
  local B=$OUT/apk
  rm -rf "$B" && mkdir -p "$B/gen" "$B/cls"
  "$AAPT2" compile --dir res -o "$B/res.zip"
  "$AAPT2" link -I "$ANDROID_ALL" --manifest AndroidManifest.xml -o "$B/base.apk" --java "$B/gen" \
    --min-sdk-version $MIN_SDK --target-sdk-version $TARGET_SDK \
    --version-code "$VERSION_CODE" --version-name "$VERSION_NAME" \
    --no-auto-version "$B/res.zip"
  # java.* — из JDK (--release 8; java.time есть на Android с API 26), android.* — из android-all API 34,
  # недостающие в нём классы — из android.jar API 23.
  javac -encoding UTF-8 -Xlint:-options --release 8 -nowarn \
    -cp "$ANDROID_ALL:$ANDROID23" -d "$B/cls" \
    $(find src "$B/gen" -name '*.java')
  "$DX" --dex --min-sdk-version=$MIN_SDK --output="$B/classes.dex" "$B/cls"
  (cd "$B" && zip -qj base.apk classes.dex)
  zipalign -f -p 4 "$B/base.apk" "$B/aligned.apk"
  keystore
  apksigner sign --ks "$KS_DIR/release.jks" --ks-key-alias sgugit --ks-pass "file:$KS_DIR/password" \
    --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true \
    --out "$ROOT/sgugit-widget.apk" "$B/aligned.apk"
  rm -f "$ROOT/sgugit-widget.apk.idsig"
  apksigner verify "$ROOT/sgugit-widget.apk"
  say "Готово: widgets/android/sgugit-widget.apk ($(du -h "$ROOT/sgugit-widget.apk" | cut -f1))"
  apksigner verify --print-certs "$ROOT/sgugit-widget.apk" | grep -i 'SHA-256 digest' || true
}

case "${1:-all}" in
  deps) deps ;;
  test) run_tests ;;
  preview) preview ;;
  apk) apk ;;
  all) run_tests && preview && apk ;;
  *) echo "использование: $0 [deps|test|preview|apk]" >&2; exit 2 ;;
esac
