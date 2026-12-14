'use strict';
const test = require('node:test');
const assert = require('node:assert');
const crypto = require('crypto');
const { validateInitData, escapeHtml } = require('../server/telegram');

const TOKEN = '123456:TEST-token-not-real';

// Собирает initData так же, как это делает Telegram
function sign(fields, token = TOKEN) {
  const p = new URLSearchParams(fields);
  const dcs = [...p.entries()].sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, v]) => `${k}=${v}`).join('\n');
  const secret = crypto.createHmac('sha256', 'WebAppData').update(token).digest();
  p.set('hash', crypto.createHmac('sha256', secret).update(dcs).digest('hex'));
  return p.toString();
}

const now = 1_800_000_000;
const user = JSON.stringify({ id: 42, first_name: 'Иван', language_code: 'ru' });

test('принимает корректную подпись', () => {
  const r = validateInitData(sign({ auth_date: String(now - 10), user, query_id: 'q' }), TOKEN, 3600, now);
  assert.equal(r.ok, true);
  assert.equal(r.user.id, 42);
  assert.equal(r.user.firstName, 'Иван');
});

test('отклоняет подделанные данные', () => {
  const good = sign({ auth_date: String(now), user });
  const forged = good.replace(encodeURIComponent('"id":42'), encodeURIComponent('"id":43'));
  assert.notEqual(good, forged);
  assert.equal(validateInitData(forged, TOKEN, 3600, now).reason, 'bad_signature');
});

test('отклоняет подпись другим токеном', () => {
  const r = validateInitData(sign({ auth_date: String(now), user }, '999:other'), TOKEN, 3600, now);
  assert.equal(r.reason, 'bad_signature');
});

test('отклоняет устаревшие данные', () => {
  const r = validateInitData(sign({ auth_date: String(now - 7200), user }), TOKEN, 3600, now);
  assert.equal(r.reason, 'expired');
});

test('отклоняет пустое и мусор', () => {
  assert.equal(validateInitData('', TOKEN, 3600, now).ok, false);
  assert.equal(validateInitData('a=b', TOKEN, 3600, now).reason, 'no_hash');
  assert.equal(validateInitData('hash=zz', TOKEN, 3600, now).reason, 'no_hash');
  assert.equal(validateInitData('x'.repeat(5000), TOKEN, 3600, now).ok, false);
});

test('без токена бота ничего не принимается', () => {
  assert.equal(validateInitData(sign({ auth_date: String(now), user }), '', 3600, now).reason, 'no_token');
});

test('экранирует HTML для сообщений бота', () => {
  assert.equal(escapeHtml('<b>&"'), '&lt;b&gt;&amp;&quot;');
});
