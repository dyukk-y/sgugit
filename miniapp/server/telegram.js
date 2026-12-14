'use strict';
// Работа с Telegram:
// 1) проверка подписи initData — так сервер точно знает, какой пользователь Telegram открыл приложение;
// 2) отправка сообщений в личный чат с ботом через Bot API.
// Документация: https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app

const crypto = require('crypto');

/**
 * Проверяет строку initData, которую Telegram передаёт мини-приложению.
 * Возвращает { ok: true, user, authDate } или { ok: false, reason }.
 */
function validateInitData(initData, botToken, maxAgeSec, nowSec = Math.floor(Date.now() / 1000)) {
  if (!botToken) return { ok: false, reason: 'no_token' };
  if (typeof initData !== 'string' || initData.length === 0 || initData.length > 4096) {
    return { ok: false, reason: 'empty' };
  }

  let params;
  try { params = new URLSearchParams(initData); } catch { return { ok: false, reason: 'malformed' }; }

  const hash = params.get('hash');
  if (!hash || !/^[0-9a-f]{64}$/.test(hash)) return { ok: false, reason: 'no_hash' };
  params.delete('hash');

  // data_check_string: пары key=value, отсортированные по ключу, через \n
  const dataCheckString = [...params.entries()]
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([k, v]) => `${k}=${v}`)
    .join('\n');

  const secretKey = crypto.createHmac('sha256', 'WebAppData').update(botToken).digest();
  const expected = crypto.createHmac('sha256', secretKey).update(dataCheckString).digest();
  const given = Buffer.from(hash, 'hex');
  if (given.length !== expected.length || !crypto.timingSafeEqual(given, expected)) {
    return { ok: false, reason: 'bad_signature' };
  }

  const authDate = Number(params.get('auth_date'));
  if (!Number.isFinite(authDate) || authDate <= 0) return { ok: false, reason: 'no_auth_date' };
  if (nowSec - authDate > maxAgeSec) return { ok: false, reason: 'expired' };
  if (authDate - nowSec > 300) return { ok: false, reason: 'from_future' };

  let user;
  try { user = JSON.parse(params.get('user') || 'null'); } catch { user = null; }
  if (!user || !Number.isSafeInteger(user.id) || user.id <= 0) return { ok: false, reason: 'no_user' };

  return {
    ok: true,
    authDate,
    user: { id: user.id, firstName: String(user.first_name || '').slice(0, 64), lang: user.language_code || '' },
  };
}

/** Экранирование для parse_mode=HTML */
function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

/**
 * Отправляет сообщение пользователю в чат с ботом.
 * Бот может писать только тем, кто уже запускал его (/start), — это ограничение Telegram.
 */
async function sendMessage(botToken, chatId, html, { buttons, silent = false, timeoutMs = 8000 } = {}) {
  if (!botToken) return { ok: false, reason: 'no_token' };
  const body = {
    chat_id: chatId,
    text: html,
    parse_mode: 'HTML',
    link_preview_options: { is_disabled: true },
  };
  if (silent) body.disable_notification = true;
  if (buttons && buttons.length) body.reply_markup = { inline_keyboard: buttons };

  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(`https://api.telegram.org/bot${botToken}/sendMessage`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: ctrl.signal,
    });
    const data = await res.json().catch(() => ({}));
    return data.ok ? { ok: true } : { ok: false, reason: data.description || `http_${res.status}` };
  } catch (e) {
    return { ok: false, reason: e.name === 'AbortError' ? 'timeout' : 'network' };
  } finally {
    clearTimeout(t);
  }
}

module.exports = { validateInitData, sendMessage, escapeHtml };
