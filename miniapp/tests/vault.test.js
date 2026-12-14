'use strict';
const test = require('node:test');
const assert = require('node:assert');
const crypto = require('crypto');
const { Vault, parseKey } = require('../server/vault');

const KEY = crypto.randomBytes(32);
const DAY = 86400e3;

test('конверт открывается тем же пользователем', () => {
  const v = new Vault(KEY, 30 * DAY);
  const c = v.seal(42, 'ivanov', 'p@ss&+=');
  const o = v.open(42, c);
  assert.equal(o.login, 'ivanov');
  assert.equal(o.password, 'p@ss&+=');
});

test('в конверте нет открытого пароля', () => {
  const v = new Vault(KEY, 30 * DAY);
  const c = v.seal(42, 'ivanov', 'SuperSecret123');
  const raw = Buffer.from(c.slice(3), 'base64url').toString('latin1');
  assert.equal(raw.includes('SuperSecret123'), false);
  assert.equal(raw.includes('ivanov'), false);
});

test('чужой пользователь не откроет конверт', () => {
  const v = new Vault(KEY, 30 * DAY);
  const c = v.seal(42, 'ivanov', 'secret');
  assert.throws(() => v.open(43, c), { code: 'vault_invalid' });
});

test('другой ключ сервера не откроет конверт (отзыв всех входов)', () => {
  const c = new Vault(KEY, 30 * DAY).seal(42, 'ivanov', 'secret');
  assert.throws(() => new Vault(crypto.randomBytes(32), 30 * DAY).open(42, c), { code: 'vault_invalid' });
});

test('изменённый конверт отклоняется', () => {
  const v = new Vault(KEY, 30 * DAY);
  const c = v.seal(42, 'ivanov', 'secret');
  const b = Buffer.from(c.slice(3), 'base64url');
  b[b.length - 1] ^= 1;
  assert.throws(() => v.open(42, `v1.${b.toString('base64url')}`), { code: 'vault_invalid' });
  assert.throws(() => v.open(42, 'мусор'), { code: 'vault_invalid' });
  assert.throws(() => v.open(42, null), { code: 'vault_invalid' });
});

test('конверт истекает', () => {
  let t = 0;
  const v = new Vault(KEY, 30 * DAY, () => t);
  const c = v.seal(42, 'ivanov', 'secret');
  t = 31 * DAY;
  assert.throws(() => v.open(42, c), { code: 'vault_expired' });
});

test('разбор ключа из окружения', () => {
  assert.equal(parseKey(KEY.toString('base64')).length, 32);
  assert.equal(parseKey(KEY.toString('hex')).length, 32);
  assert.equal(parseKey('short'), null);
  assert.equal(parseKey(''), null);
});
