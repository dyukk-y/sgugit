#!/usr/bin/env bash
# Один контейнер Bothost: HTTP Mini App + Telegram long-polling bot.
set -Eeuo pipefail

node /app/miniapp/app.js &
MINIAPP_PID=$!

python -m app.main &
BOT_PID=$!

shutdown() {
  trap - EXIT
  kill -TERM "$BOT_PID" "$MINIAPP_PID" 2>/dev/null || true
  wait "$BOT_PID" 2>/dev/null || true
  wait "$MINIAPP_PID" 2>/dev/null || true
}
trap shutdown EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

# Если один из двух сервисов завершился, контейнер перезапускается целиком.
set +e
wait -n "$MINIAPP_PID" "$BOT_PID"
status=$?
set -e
exit "$status"
