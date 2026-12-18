FROM node:24-bookworm-slim AS node_runtime

FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Node.js нужен для Mini App; Python остаётся основным runtime Telegram-бота.
COPY --from=node_runtime /usr/local/bin/node /usr/local/bin/node

COPY requirements.txt ./requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-rus poppler-utils libstdc++6 libatomic1 bash \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY miniapp/app.js ./miniapp/app.js
COPY miniapp/server ./miniapp/server
COPY miniapp/public ./miniapp/public
# Виджет iPhone: бот раздаёт этот файл по адресу /w/w.js
COPY widgets/iphone/sgugit-widget.js ./widgets/iphone/sgugit-widget.js
COPY widgets/iphone/preview.jpg ./widgets/iphone/preview.jpg
# Виджет Android: бот присылает приложение файлом (исходники — widgets/android)
COPY widgets/android/sgugit-widget.apk ./widgets/android/sgugit-widget.apk
COPY widgets/android/preview.jpg ./widgets/android/preview.jpg
COPY data/group_url_candidates.json ./data/group_url_candidates.json
RUN mkdir -p /app/data/backups

CMD ["python", "-m", "app.main"]
