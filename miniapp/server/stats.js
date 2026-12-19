'use strict';
// Счёт для статистики бота: сколько человек открывали кабинет и входили в него.
// Боту уходит только Telegram ID и событие («open» / «login») — ни логина, ни данных кабинета.
// Бот слушает 127.0.0.1:WIDGET_PORT; запрос подписан ключом из BOT_TOKEN, чтобы отметку
// не мог поставить никто, кроме этого сервера.
const http = require('http');
const crypto = require('crypto');

const EVENTS = new Set(['open', 'login']);
const EVERY_MS = 10 * 60 * 1000; // одно и то же событие одного человека — не чаще раза в 10 минут
const MAX_KEYS = 20000;

function statsKey(botToken) {
  return crypto.createHmac('sha256', String(botToken)).update('sgugit-cabinet-stats').digest('hex');
}

function createCabinetStats({ port, botToken, enabled = true, now = Date.now, timeoutMs = 3000 }) {
  const last = new Map();
  const key = botToken ? statsKey(botToken) : '';

  function forget(t) {
    if (last.size < MAX_KEYS) return;
    for (const [k, at] of last) if (t - at >= EVERY_MS) last.delete(k);
    if (last.size >= MAX_KEYS) last.clear();
  }

  // Возвращает true, если отметка ушла боту (для тестов); ошибки не мешают кабинету.
  function seen(userId, event) {
    const id = Number(userId);
    if (!enabled || !key || !EVENTS.has(event) || !Number.isSafeInteger(id) || id <= 0) return false;
    const t = now();
    const k = `${event}:${id}`;
    if (t - (last.get(k) || -Infinity) < EVERY_MS) return false;
    forget(t);
    last.set(k, t);
    const body = JSON.stringify({ uid: id, event });
    const req = http.request({
      host: '127.0.0.1', port, path: '/internal/cabinet', method: 'POST', timeout: timeoutMs,
      headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body), 'X-Internal-Key': key },
    }, (res) => res.resume());
    req.on('timeout', () => req.destroy());
    req.on('error', () => {});
    req.end(body);
    return true;
  }

  return { seen };
}

module.exports = { createCabinetStats, statsKey };
