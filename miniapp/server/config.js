'use strict';
// Настройки берутся только из переменных окружения (на Bothost — из панели).
// Файл .env читается при локальном запуске; в репозиторий он не попадает (.gitignore).

const fs = require('fs');
const path = require('path');
const { parseKey } = require('./vault');

function loadDotEnv() {
  const file = path.join(__dirname, '..', '.env');
  if (!fs.existsSync(file)) return;
  for (const raw of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#') || !line.includes('=')) continue;
    const i = line.indexOf('=');
    const k = line.slice(0, i).trim();
    const v = line.slice(i + 1).trim().replace(/^["']|["']$/g, '');
    if (!(k in process.env)) process.env[k] = v;
  }
}

function int(name, def, min, max) {
  const n = Number.parseInt(process.env[name] || '', 10);
  if (!Number.isFinite(n)) return def;
  return Math.min(max, Math.max(min, n));
}

function bool(name, def) {
  const v = (process.env[name] || '').trim().toLowerCase();
  if (!v) return def;
  return ['1', 'true', 'yes', 'on'].includes(v);
}

function httpsUrl(v) {
  const s = (v || '').trim();
  if (!s) return '';
  try {
    const u = new URL(s);
    if (u.protocol !== 'https:') return '';
    u.hash = ''; u.search = '';
    return u.toString();
  } catch { return ''; }
}

loadDotEnv();

const LOOPBACK = new Set(['127.0.0.1', '::1', 'localhost']);

const config = Object.freeze({
  port: int('PORT', 3000, 1, 65535),

  // Токен того же бота, что открывает мини-приложение. Нужен для двух вещей:
  // проверки подписи Telegram (initData) и отправки уведомлений в чат с ботом.
  botToken: (process.env.BOT_TOKEN || '').trim(),

  // Демо-режим: кабинет на тестовых данных, без обращения к сайту вуза.
  demo: bool('DEMO_MODE', false),

  // Разрешить открывать сайт вне Telegram — только для разработки: работает,
  // лишь когда сервер слушает локальный адрес (HOST=127.0.0.1) или включено демо.
  allowOutsideTelegram: bool('ALLOW_OUTSIDE_TELEGRAM', false) && (bool('DEMO_MODE', false) || LOOPBACK.has((process.env.HOST || '').trim())),

  // Подпись Telegram считается устаревшей через это время (секунды).
  initDataMaxAge: int('INIT_DATA_MAX_AGE', 24 * 3600, 60, 7 * 24 * 3600),

  // Сессия кабинета: сколько живёт без действий и максимум (минуты).
  sessionIdleMin: int('SESSION_IDLE_MIN', 30, 5, 24 * 60),
  sessionMaxMin: int('SESSION_MAX_MIN', 12 * 60, 30, 7 * 24 * 60),

  // Отправлять ли в бота сообщение «Выполнен вход» (защита от чужого входа).
  notifyLogin: bool('NOTIFY_LOGIN', true),

  // Ссылка на открытый исходный код — показывается пользователю на экране входа.
  sourceUrl: httpsUrl(process.env.SOURCE_URL),

  // Адрес мини-приложения (https). Нужен для кнопок под уведомлениями бота:
  // «Открыть работу», «Исправить» и т.п. открывают приложение сразу на нужном экране.
  appUrl: httpsUrl(process.env.APP_URL),

  // Бот, к которому прикреплено приложение (для подписи в интерфейсе).
  botUsername: (process.env.BOT_USERNAME || 'SgugitScheduleBot').trim().replace(/^@/, '').replace(/[^\w]/g, '').slice(0, 64),

  // Сервер за HTTPS-прокси (Bothost): доверять X-Forwarded-For для лимитов.
  trustProxy: bool('TRUST_PROXY', true),

  // Автовход («Запомнить меня»): секретный ключ сервера, 32 байта в base64 или hex.
  // Без него функция выключена. Смена ключа отзывает все сохранённые входы.
  vaultKey: parseKey(process.env.VAULT_KEY || ''),
  vaultKeyRaw: Boolean((process.env.VAULT_KEY || '').trim()),

  // Через сколько дней сохранённый вход перестаёт действовать и пароль нужно ввести снова.
  vaultMaxDays: int('VAULT_MAX_DAYS', 30, 1, 365),

  // Фоновое слежение: сколько дней максимум. 0 — бессрочно, пока студент не выключит.
  watchMaxDays: int('WATCH_MAX_DAYS', 0, 0, 365),
});

function checkConfig(log) {
  const problems = [];
  if (!config.botToken && !config.demo) problems.push('BOT_TOKEN не задан: вход в кабинет работать не будет (нужен для проверки подписи Telegram).');
  if (config.vaultKeyRaw && !config.vaultKey) problems.push('VAULT_KEY задан, но это не 32 байта в base64/hex — автовход выключен.');
  if (!config.vaultKeyRaw) problems.push('VAULT_KEY не задан — автовход («Запомнить меня») выключен.');
  if ((process.env.APP_URL || '').trim() && !config.appUrl) problems.push('APP_URL задан, но это не https-адрес — кнопки под уведомлениями выключены.');
  if (!(process.env.APP_URL || '').trim()) problems.push('APP_URL не задан — уведомления придут без кнопок перехода в приложение.');
  if (bool('ALLOW_OUTSIDE_TELEGRAM', false) && !config.allowOutsideTelegram) problems.push('ALLOW_OUTSIDE_TELEGRAM игнорируется: без демо-режима он работает только с HOST=127.0.0.1.');
  if (config.allowOutsideTelegram && !config.demo) problems.push('ALLOW_OUTSIDE_TELEGRAM включён вне демо-режима — только для локальной проверки.');
  problems.forEach((p) => log.warn(p));
}

module.exports = { config, checkConfig };
