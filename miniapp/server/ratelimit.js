'use strict';
// Простой ограничитель частоты (скользящее окно) в памяти.
// Защищает от перебора паролей через наш сервер и от лишней нагрузки на сайт вуза.

class RateLimiter {
  constructor({ limit, windowMs, now = () => Date.now() }) {
    this.limit = limit;
    this.windowMs = windowMs;
    this.now = now;
    this.hits = new Map();
    this.timer = setInterval(() => this.sweep(), windowMs);
    this.timer.unref();
  }

  /** true — можно; false — лимит исчерпан. retryAfter — через сколько секунд можно снова. */
  take(key) {
    const t = this.now();
    const arr = (this.hits.get(key) || []).filter((x) => t - x < this.windowMs);
    if (arr.length >= this.limit) {
      this.hits.set(key, arr);
      return { ok: false, retryAfter: Math.ceil((this.windowMs - (t - arr[0])) / 1000) };
    }
    arr.push(t);
    this.hits.set(key, arr);
    return { ok: true };
  }

  reset(key) { this.hits.delete(key); }

  sweep() {
    const t = this.now();
    for (const [k, arr] of this.hits) {
      const rest = arr.filter((x) => t - x < this.windowMs);
      if (rest.length) this.hits.set(k, rest); else this.hits.delete(k);
    }
  }
}

module.exports = { RateLimiter };
