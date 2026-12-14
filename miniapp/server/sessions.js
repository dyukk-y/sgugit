'use strict';
// Хранилище сессий кабинета — ТОЛЬКО в оперативной памяти процесса.
//
// Что лежит в сессии: cookie, которые сайт вуза выдал после входа (без них нельзя
// запрашивать страницы кабинета), и Telegram ID владельца. Пароль сюда не попадает никогда.
//
// Защита:
// - cookie зашифрованы AES-256-GCM ключом, который генерируется при старте и нигде не сохраняется;
// - идентификатор сессии — 256 бит случайности, сравнивается за постоянное время;
// - сессия привязана к Telegram ID: чужой ID с тем же идентификатором получит отказ;
// - сессия удаляется при выходе, после простоя, по максимальному сроку и при перезапуске сервера.

const crypto = require('crypto');

class SessionStore {
  constructor({ idleMs, maxMs, now = () => Date.now() }) {
    this.idleMs = idleMs;
    this.maxMs = maxMs;
    this.now = now;
    this.key = crypto.randomBytes(32); // живёт только в памяти этого процесса
    this.map = new Map(); // sha256(sessionId) → запись
    this.byUser = new Map(); // tgUserId → ключ записи (одна активная сессия на пользователя)
    this.timer = setInterval(() => this.sweep(), 60 * 1000);
    this.timer.unref();
  }

  static hashId(id) {
    return crypto.createHash('sha256').update(String(id)).digest('hex');
  }

  encrypt(obj) {
    const iv = crypto.randomBytes(12);
    const c = crypto.createCipheriv('aes-256-gcm', this.key, iv);
    const enc = Buffer.concat([c.update(JSON.stringify(obj), 'utf8'), c.final()]);
    return Buffer.concat([iv, c.getAuthTag(), enc]);
  }

  decrypt(buf) {
    const iv = buf.subarray(0, 12);
    const tag = buf.subarray(12, 28);
    const d = crypto.createDecipheriv('aes-256-gcm', this.key, iv);
    d.setAuthTag(tag);
    return JSON.parse(Buffer.concat([d.update(buf.subarray(28)), d.final()]).toString('utf8'));
  }

  /** Создаёт сессию, удаляя предыдущую сессию этого пользователя. Возвращает id для клиента. */
  create(tgUserId, upstream) {
    this.destroyUser(tgUserId);
    const id = crypto.randomBytes(32).toString('base64url');
    const key = SessionStore.hashId(id);
    const t = this.now();
    this.map.set(key, { tgUserId, created: t, last: t, blob: this.encrypt(upstream) });
    this.byUser.set(tgUserId, key);
    return { id, expiresAt: t + this.maxMs };
  }

  /** Находит живую сессию по id и Telegram ID. Возвращает { upstream, save(), meta } или null. */
  get(id, tgUserId) {
    if (typeof id !== 'string' || id.length < 40 || id.length > 64) return null;
    const key = SessionStore.hashId(id);
    const rec = this.map.get(key);
    if (!rec) return null;
    const t = this.now();
    if (t - rec.last > this.idleMs || t - rec.created > this.maxMs) {
      this.destroyKey(key);
      return null;
    }
    if (rec.tgUserId !== tgUserId) return null; // сессия чужая — не раскрываем, что она существует
    rec.last = t;
    const upstream = this.decrypt(rec.blob);
    return {
      upstream,
      save: () => { rec.blob = this.encrypt(upstream); },
      meta: { created: rec.created, expiresAt: Math.min(rec.created + this.maxMs, t + this.idleMs) },
    };
  }

  destroy(id) {
    if (typeof id !== 'string') return false;
    return this.destroyKey(SessionStore.hashId(id));
  }

  destroyKey(key) {
    const rec = this.map.get(key);
    if (!rec) return false;
    rec.blob.fill(0);
    this.map.delete(key);
    if (this.byUser.get(rec.tgUserId) === key) this.byUser.delete(rec.tgUserId);
    return true;
  }

  destroyUser(tgUserId) {
    const key = this.byUser.get(tgUserId);
    return key ? this.destroyKey(key) : false;
  }

  sweep() {
    const t = this.now();
    for (const [key, rec] of this.map) {
      if (t - rec.last > this.idleMs || t - rec.created > this.maxMs) this.destroyKey(key);
    }
  }

  get size() { return this.map.size; }

  close() { clearInterval(this.timer); for (const k of [...this.map.keys()]) this.destroyKey(k); }
}

module.exports = { SessionStore };
