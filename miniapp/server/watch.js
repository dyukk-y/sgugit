'use strict';
// Фоновое слежение за кабинетом (проверка работ, оценки, аттестации, справки) —
// включается студентом явно, в «Уведомлениях».
//
// Что держим, пока слежение включено: сессию кабинета вуза (cookie, НЕ пароль) —
// в оперативной памяти, зашифрованной ключом процесса, и снимки «ключ → статус/оценка».
// Ничего не пишется на диск.
//
// Каждые 5 минут — короткий запрос, чтобы сессия вуза не засыпала; раз в 15 минут — полная проверка.
// Если вуз всё же закрыл сессию: при разрешённом «входить заново» (relogin) входим сами,
// иначе слежение встаёт на паузу до следующего входа студента.
// Слежение заканчивается, когда студент выключил его или вышел, прошло maxMs (если задан)
// или сервер перезапустился.

const crypto = require('crypto');

const EXPIRED = new Set(['upstream_expired', 'no_token']);

class Watcher {
  /**
   * @param {object} o
   * @param {(upstream, userId) => Promise<any>} o.load — загрузить свежие данные
   * @param {(userId, data) => void} o.onItems — передать их дальше (там сравнение и уведомления)
   * @param {(userId, reason) => void} o.onStop — слежение остановилось или встало на паузу
   * @param {(upstream) => Promise<void>} [o.ping] — лёгкий запрос, чтобы сессия вуза не истекла
   * @param {(userId) => Promise<object|null>} [o.relogin] — войти заново; null — не получилось или не разрешено
   * @param {(userId) => void} [o.onResume] — слежение снова работает после паузы (вход без студента)
   */
  constructor({ load, onItems, onStop, ping, relogin, onResume, tickMs = 5 * 60e3, loadMs = 15 * 60e3, maxMs = 7 * 86400e3, now = Date.now }) {
    this.load = load; this.onItems = onItems; this.onStop = onStop;
    this.ping = ping; this.relogin = relogin; this.onResume = onResume;
    this.tickMs = tickMs; this.loadMs = loadMs; this.maxMs = maxMs; this.now = now;
    this.key = crypto.randomBytes(32);
    this.map = new Map();
    this.timer = null;
  }

  encrypt(obj) {
    const iv = crypto.randomBytes(12);
    const c = crypto.createCipheriv('aes-256-gcm', this.key, iv);
    const ct = Buffer.concat([c.update(JSON.stringify(obj), 'utf8'), c.final()]);
    return Buffer.concat([iv, c.getAuthTag(), ct]);
  }

  decrypt(buf) {
    const d = crypto.createDecipheriv('aes-256-gcm', this.key, buf.subarray(0, 12));
    d.setAuthTag(buf.subarray(12, 28));
    return JSON.parse(Buffer.concat([d.update(buf.subarray(28)), d.final()]).toString('utf8'));
  }

  has(userId) { return this.map.has(userId); }
  /** Время окончания (мс) или null — бессрочно; 0 — слежение выключено. */
  until(userId) { const e = this.map.get(userId); return e ? (Number.isFinite(e.until) ? e.until : null) : 0; }
  /** Слежение включено, но ждёт нового входа: сайт вуза закрыл сессию. */
  paused(userId) { const e = this.map.get(userId); return Boolean(e && e.paused); }
  get size() { return this.map.size; }

  enable(userId, upstream) {
    const prev = this.map.get(userId);
    // maxMs = 0 — бессрочно, пока студент не выключит (или не выйдет, или сервер не перезапустится)
    const until = prev ? prev.until : (this.maxMs ? this.now() + this.maxMs : Infinity);
    this.map.set(userId, { blob: this.encrypt({ jar: upstream.jar }), until, busy: false, paused: false, due: this.now() + this.loadMs });
    this.start();
  }

  /** После нового входа — подхватить свежую сессию вуза (и снять паузу), если слежение включено.
   *  @returns {boolean} true — слежение стояло на паузе и сейчас продолжилось */
  refresh(userId, upstream) {
    const e = this.map.get(userId);
    if (!e) return false;
    const resumed = e.paused;
    e.blob = this.encrypt({ jar: upstream.jar }); e.paused = false;
    return resumed;
  }

  disable(userId) { return this.map.delete(userId); }

  start() {
    if (this.timer) return;
    this.timer = setInterval(() => { this.tick().catch(() => {}); }, this.tickMs);
    this.timer.unref();
  }

  async tick() {
    const t = this.now();
    await Promise.all([...this.map].map(([userId, e]) => this.step(userId, e, t)));
    if (!this.map.size) this.stop();
  }

  async step(userId, e, t) {
    if (e.busy) return;
    if (t > e.until) { this.map.delete(userId); if (!e.paused) this.onStop(userId, 'expired'); return; }
    e.busy = true;
    try {
      const wasPaused = e.paused;
      let upstream = wasPaused ? await this.again(userId, e) : this.decrypt(e.blob);
      if (!upstream) return;
      if (wasPaused && this.onResume) this.onResume(userId);
      try {
        await this.visit(userId, e, upstream, t);
      } catch (err) {
        if (!err || !EXPIRED.has(err.code)) throw err;
        upstream = await this.again(userId, e);
        if (upstream) await this.visit(userId, e, upstream, t, true);
        else if (!e.paused) { e.blob = null; e.paused = true; this.onStop(userId, 'upstream_expired'); }
      }
    } catch (_) {
      // временные ошибки сайта вуза — попробуем на следующем шаге
    } finally {
      e.busy = false;
    }
  }

  // Полная проверка, когда подошло время (или сразу после нового входа), иначе — короткий запрос
  async visit(userId, e, upstream, t, force = false) {
    if (force || t >= e.due || !this.ping) {
      const items = await this.load(upstream, userId);
      e.due = t + this.loadMs;
      e.blob = this.encrypt({ jar: upstream.jar }); // cookie могли обновиться
      if (this.map.get(userId) === e) this.onItems(userId, items);
    } else {
      await this.ping(upstream);
      e.blob = this.encrypt({ jar: upstream.jar });
    }
  }

  // Новый вход без студента — только если он это разрешил
  async again(userId, e) {
    if (!this.relogin) return null;
    const upstream = await this.relogin(userId).catch(() => null);
    if (!upstream || this.map.get(userId) !== e) return null;
    e.blob = this.encrypt({ jar: upstream.jar }); e.paused = false;
    return upstream;
  }

  stop() { clearInterval(this.timer); this.timer = null; }
}

module.exports = { Watcher };
