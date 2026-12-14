'use strict';
// «Запомнить меня» без хранения пароля на сервере.
//
// Схема с разделённым ключом:
//   - сервер шифрует логин и пароль (AES-256-GCM) ключом, производным от VAULT_KEY и Telegram ID;
//   - зашифрованный «конверт» отдаётся телефону и хранится ТОЛЬКО там
//     (защищённое хранилище Telegram: Keychain на iOS, Keystore на Android);
//   - сервер конверт не сохраняет, телефон не знает ключа.
// Прочитать пароль можно только имея одновременно телефон пользователя и ключ сервера.
//
// Конверт привязан к Telegram ID (AAD): чужой конверт другому пользователю не подойдёт.
// У конверта есть срок годности; смена VAULT_KEY разом отзывает все конверты.

const crypto = require('crypto');

const VERSION = 'v1';

class VaultError extends Error {
  constructor(code) { super(code); this.code = code; }
}

function parseKey(raw) {
  if (!raw) return null;
  const s = raw.trim();
  let buf = null;
  if (/^[0-9a-f]{64}$/i.test(s)) buf = Buffer.from(s, 'hex');
  else {
    try { buf = Buffer.from(s, 'base64'); } catch { buf = null; }
  }
  return buf && buf.length === 32 ? buf : null;
}

class Vault {
  constructor(masterKey, maxAgeMs, now = () => Date.now()) {
    if (!masterKey || masterKey.length !== 32) throw new Error('VAULT_KEY должен быть 32 байта');
    this.master = masterKey;
    this.maxAgeMs = maxAgeMs;
    this.now = now;
  }

  userKey(userId) {
    return Buffer.from(crypto.hkdfSync('sha256', this.master, 'sgugit-vault', `${VERSION}:user:${userId}`, 32));
  }

  seal(userId, login, password) {
    const key = this.userKey(userId);
    const iv = crypto.randomBytes(12);
    const c = crypto.createCipheriv('aes-256-gcm', key, iv);
    c.setAAD(Buffer.from(`${VERSION}:${userId}`));
    const plain = Buffer.from(JSON.stringify({ l: login, p: password, t: this.now() }), 'utf8');
    const ct = Buffer.concat([c.update(plain), c.final()]);
    plain.fill(0);
    key.fill(0);
    return `${VERSION}.${Buffer.concat([iv, c.getAuthTag(), ct]).toString('base64url')}`;
  }

  open(userId, token) {
    if (typeof token !== 'string' || token.length > 2048 || !token.startsWith(`${VERSION}.`)) throw new VaultError('vault_invalid');
    const raw = Buffer.from(token.slice(VERSION.length + 1), 'base64url');
    if (raw.length < 29) throw new VaultError('vault_invalid');
    const key = this.userKey(userId);
    let data;
    try {
      const d = crypto.createDecipheriv('aes-256-gcm', key, raw.subarray(0, 12));
      d.setAAD(Buffer.from(`${VERSION}:${userId}`));
      d.setAuthTag(raw.subarray(12, 28));
      const plain = Buffer.concat([d.update(raw.subarray(28)), d.final()]);
      data = JSON.parse(plain.toString('utf8'));
      plain.fill(0);
    } catch {
      throw new VaultError('vault_invalid');
    } finally {
      key.fill(0);
    }
    if (!data || typeof data.l !== 'string' || typeof data.p !== 'string' || !Number.isFinite(data.t)) throw new VaultError('vault_invalid');
    if (this.now() - data.t > this.maxAgeMs) throw new VaultError('vault_expired');
    return { login: data.l, password: data.p, issuedAt: data.t };
  }
}

module.exports = { Vault, VaultError, parseKey };
