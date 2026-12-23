(function () {
  'use strict';

  const A = window.APP; // демо-данные
  const tg = window.Telegram && window.Telegram.WebApp;
  const inTelegram = Boolean(tg && tg.initData);

  // --- Состояние ---
  const state = {
    cfg: { demo: false, outsideTelegram: false, sourceUrl: '', sessionIdleMin: 30, sessionMaxMin: 720 },
    mode: null, // 'demo' | 'live' | null (не вошли)
    session: null, // id сессии на нашем сервере (не пароль и не cookie вуза)
    expiresAt: 0,
    sections: {}, // live-данные: { profile: {status, data, message} }
  };

  // Id сессии храним в sessionStorage: он исчезает, когда Telegram закрывает мини-приложение.
  const SS_KEY = 'sc.session';
  const saveSession = () => { try { sessionStorage.setItem(SS_KEY, JSON.stringify({ s: state.session, m: state.mode })); } catch (_) {} };
  const loadSession = () => { try { return JSON.parse(sessionStorage.getItem(SS_KEY) || 'null'); } catch (_) { return null; } };
  const dropSession = () => { try { sessionStorage.removeItem(SS_KEY); } catch (_) {} };

  // --- Хранилище автовхода на телефоне ---
  // Держим только зашифрованный «конверт» от сервера (без ключа его не прочитать).
  // Порядок: SecureStorage (Keychain/Keystore) → DeviceStorage (локально в Telegram).
  // В облако Telegram и в localStorage браузера конверт не кладём.
  const VAULT_KEY = 'sc_vault';
  const DeviceVault = {
    kind: null, // 'secure' | 'device' | null

    _call(store, method, ...args) {
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('timeout')), 4000);
        try {
          store[method](...args, (err, value) => { clearTimeout(timer); err ? reject(new Error(String(err))) : resolve(value); });
        } catch (e) { clearTimeout(timer); reject(e); }
      });
    },

    stores() {
      if (!inTelegram) return [];
      const list = [];
      const v = (x) => (tg.isVersionAtLeast ? tg.isVersionAtLeast(x) : false);
      if (tg.SecureStorage && v('9.0')) list.push(['secure', tg.SecureStorage]);
      if (tg.DeviceStorage && v('9.0')) list.push(['device', tg.DeviceStorage]);
      return list;
    },

    available() { return this.stores().length > 0; },

    async get() {
      for (const [kind, store] of this.stores()) {
        try {
          const val = await this._call(store, 'getItem', VAULT_KEY);
          if (val) { this.kind = kind; return val; }
        } catch (_) { /* хранилище недоступно на этом клиенте — пробуем следующее */ }
      }
      return null;
    },

    async set(value) {
      for (const [kind, store] of this.stores()) {
        try { await this._call(store, 'setItem', VAULT_KEY, value); this.kind = kind; return kind; } catch (_) {}
      }
      return null;
    },

    async remove() {
      for (const [, store] of this.stores()) {
        try { await this._call(store, 'removeItem', VAULT_KEY); } catch (_) {}
      }
      this.kind = null;
    },

    label() {
      return this.kind === 'secure' ? 'защищённое хранилище телефона' : this.kind === 'device' ? 'хранилище Telegram на устройстве' : '';
    },
  };

  // --- Настройки уведомлений: копия в облаке Telegram (CloudStorage) ---
  // Там только галочки (какие уведомления присылать) — ничего личного.
  // Сервер держит их в памяти; после его перезапуска приложение отдаёт копию снова.
  const PREFS_KEY = 'notify_prefs';
  const PREF_DEFAULTS = { login: true, portfolio: true, grades: true, attestation: true, documents: true, receipts: true, quiet: false, watch: false, relogin: false };
  const Prefs = {
    value: null,
    cloud() { return inTelegram && tg.CloudStorage && tg.isVersionAtLeast && tg.isVersionAtLeast('6.9') ? tg.CloudStorage : null; },
    load() {
      return new Promise((resolve) => {
        const c = this.cloud();
        if (!c) { try { this.value = JSON.parse(localStorage.getItem(PREFS_KEY) || 'null'); } catch (_) {} resolve(this.value); return; }
        const t = setTimeout(() => resolve(this.value), 3000);
        try {
          c.getItem(PREFS_KEY, (err, v) => {
            clearTimeout(t);
            if (!err && v) { try { this.value = JSON.parse(v); } catch (_) {} }
            resolve(this.value);
          });
        } catch (_) { clearTimeout(t); resolve(this.value); }
      });
    },
    save(v) {
      this.value = { ...PREF_DEFAULTS, ...v };
      const s = JSON.stringify(this.value);
      const c = this.cloud();
      try { if (c) c.setItem(PREFS_KEY, s); else localStorage.setItem(PREFS_KEY, s); } catch (_) {}
    },
  };

  // --- Согласие на обработку данных (один раз) ---
  // Отметка лежит в облаке Telegram, поэтому на другом телефоне второй раз не спросим.
  // Вне Telegram (или на старом клиенте) — в localStorage браузера.
  const CONSENT_KEY = 'consent_v1';
  const Consent = {
    load() {
      return new Promise((resolve) => {
        const c = Prefs.cloud();
        if (!c) { let v = null; try { v = localStorage.getItem(CONSENT_KEY); } catch (_) {} resolve(Boolean(v)); return; }
        // Облако не ответило — не держим человека на пороге: показываем экран согласия.
        const t = setTimeout(() => resolve(false), 3000);
        try { c.getItem(CONSENT_KEY, (err, v) => { clearTimeout(t); resolve(!err && Boolean(v)); }); } catch (_) { clearTimeout(t); resolve(false); }
      });
    },
    save() {
      const v = String(Math.floor(Date.now() / 1000));
      const c = Prefs.cloud();
      try { if (c) c.setItem(CONSENT_KEY, v); else localStorage.setItem(CONSENT_KEY, v); } catch (_) {}
    },
  };

  // --- Утилиты ---
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const SVG_TAGS = new Set(['svg', 'g', 'path', 'line', 'circle', 'text', 'polygon']);

  // h('div', {class: 'x'}, ...children) — без innerHTML, весь текст через textContent
  function h(tag, attrs, ...kids) {
    const n = SVG_TAGS.has(tag) ? document.createElementNS(SVG_NS, tag) : document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'on') for (const [ev, fn] of Object.entries(v)) n.addEventListener(ev, fn);
      // Стили только через CSSOM: строгий CSP запрещает атрибут style="…"
      else if (k === 'style' && typeof v === 'object') for (const [p, val] of Object.entries(v)) { if (p.startsWith('--')) n.style.setProperty(p, val); else n.style[p] = val; }
      else if (k === 'ref') v(n);
      else n.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      n.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return n;
  }

  const $ = (id) => document.getElementById(id);

  // Анимация — один раз за заход на экран, иначе перерисовки будут мигать
  const fxSeen = new Set();
  const fx = (key) => { if (fxSeen.has(key)) return ''; fxSeen.add(key); return 'fx'; };
  const vars = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [`--${k}`, String(v)]));
  const fmtSize = (b) => (b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} КБ` : `${(b / 1024 / 1024).toFixed(1).replace('.', ',')} МБ`);
  // «2025-11-05T12:30» → «5 ноября 2025, 12:30»
  const fmtWhen = (s, withTime = true) => {
    if (!s) return '';
    const d = new Date(s);
    if (isNaN(d)) return '';
    const date = d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' });
    return withTime && !/T00:00$/.test(s) ? `${date}, ${d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}` : date;
  };
  const fmtTs = (ts) => new Date(ts).toLocaleString('ru-RU', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
  const markCls = (m) => (typeof m === 'number' ? `m${m}` : 'mz');
  const plural = (n, one, few, many) => {
    const a = n % 10, b = n % 100;
    return a === 1 && b !== 11 ? one : a >= 2 && a <= 4 && (b < 10 || b >= 20) ? few : many;
  };
  const fmtTime =(ts) => new Date(ts).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });

  const DAY_SHORT = ['Вс', 'Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб'];
  const DAY_FULL = ['Воскресенье', 'Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота'];

  function haptic(kind) {
    try {
      if (!tg || !tg.HapticFeedback) return;
      if (kind === 'select') tg.HapticFeedback.selectionChanged();
      else if (kind === 'error' || kind === 'success' || kind === 'warning') tg.HapticFeedback.notificationOccurred(kind);
      else tg.HapticFeedback.impactOccurred(kind || 'light');
    } catch (_) {}
  }

  function openExternal(url) {
    if (tg && inTelegram && tg.openLink) tg.openLink(url);
    else window.open(url, '_blank', 'noopener,noreferrer');
  }

  // --- API нашего сервера ---
  async function api(path, body) {
    const headers = { 'Content-Type': 'application/json' };
    if (inTelegram) headers['X-Telegram-Init-Data'] = tg.initData;
    if (state.session) headers['X-Session'] = state.session;
    let res;
    try {
      res = await fetch(path, { method: 'POST', headers, body: JSON.stringify(body || {}), credentials: 'omit', cache: 'no-store' });
    } catch (_) {
      return { ok: false, status: 0, error: 'network', message: 'Нет связи с сервером. Проверьте интернет.' };
    }
    const data = await res.json().catch(() => ({}));
    if (res.status === 401 && data.error === 'no_session') onSessionLost();
    return { ok: res.ok, status: res.status, ...data };
  }

  async function onSessionLost() {
    if (state.mode !== 'live') return;
    state.mode = null; state.session = null; state.sections = {};
    dropSession();
    // Сессия истекла, но автовход сохранён — тихо входим заново
    if (await tryAutoLogin()) { render(true); return; }
    showLogin('Сессия завершилась. Войдите снова.');
  }

  function applyLogin(r) {
    state.session = r.session;
    state.expiresAt = r.expiresAt;
    state.mode = r.demo ? 'demo' : 'live';
    state.sections = {};
    saveSession();
    syncNotify();
  }

  // Сразу после входа отдаём серверу настройки уведомлений: если слежение было включено,
  // а сервер перезапускался, он включит его снова.
  function syncNotify() {
    if (state.mode === 'live') setTimeout(() => section('notify'));
  }

  // Автовход по сохранённому на телефоне конверту. true — вошли.
  let autoBusy = false;
  async function tryAutoLogin() {
    if (!state.cfg.remember || !DeviceVault.available() || autoBusy) return false;
    const sealed = await DeviceVault.get();
    if (!sealed) return false;
    autoBusy = true;
    const r = await api('/api/login/auto', { vault: sealed, prefs: Prefs.value || undefined });
    autoBusy = false;
    if (r.ok) { applyLogin(r); return true; }
    if (['vault_invalid', 'vault_expired', 'vault_stale', 'vault_disabled'].includes(r.error)) {
      await DeviceVault.remove();
    }
    loginNotice = r.message || 'Автовход не удался. Войдите вручную.';
    return false;
  }

  // --- Данные разделов: демо или живые ---
  // Возвращает { status: 'ready'|'loading'|'not_mapped'|'error', data, message }
  function section(name) {
    if (state.mode === 'demo') return { status: 'ready', data: demoSection(name) };
    const s = state.sections[name];
    if (s) return s;
    state.sections[name] = { status: 'loading' };
    const path = { portfolio: '/api/portfolio', disciplines: '/api/portfolio/disciplines', notify: '/api/notify/settings' }[name] || `/api/data/${name}`;
    // Настройки уведомлений: сервер мог перезапуститься и забыть их — отдаём копию с телефона
    (name === 'notify' ? notifyBody() : Promise.resolve(undefined)).then((body) => api(path, body)).then((r) => {
      if (name === 'notify' && r.ok) { state.sections[name] = { status: 'ready', data: r }; render(true); return; }
      if (r.ok && r.data) state.sections[name] = { status: 'ready', data: r.data };
      else if (r.error === 'not_mapped') state.sections[name] = { status: 'not_mapped' };
      else if (r.error !== 'no_session') state.sections[name] = { status: 'error', message: r.message || 'Не удалось загрузить данные' };
      if (state.mode === 'live') render(true);
    });
    return state.sections[name];
  }

  async function notifyBody() {
    if (!Prefs.value) return undefined;
    const body = { prefs: Prefs.value };
    if (Prefs.value.relogin) { const v = await DeviceVault.get(); if (v) body.vault = v; }
    return body;
  }

  function demoSection(name) {
    if (name === 'profile') return A.student;
    if (name === 'grades') return A.grades;
    if (name === 'debts') return A.debts;
    if (name === 'portfolio') return A.portfolio;
    if (name === 'disciplines') return A.portfolio.disciplines;
    if (name === 'attestation') return A.attestation;
    if (name === 'documents') return A.documents;
    if (name === 'teachers') return A.teachers;
    if (name === 'notify') return A.notify;
    return null;
  }

  // Заглушка для раздела, который ещё не готов или не загрузился
  function sectionState(s, title) {
    if (s.status === 'loading') {
      return h('section', { class: 'plate state' },
        h('div', { class: 'aim', 'aria-hidden': 'true' }),
        h('p', null, 'Наводимся на сайт вуза…'));
    }
    if (s.status === 'not_mapped') {
      return h('section', { class: 'plate state' },
        h('h2', { class: 'plate-title' }, title),
        h('p', null, 'Этот раздел ещё подключаем. Вход работает, данные появятся здесь в следующих версиях.'));
    }
    return h('section', { class: 'plate state state-error' },
      h('h2', { class: 'plate-title' }, title),
      h('p', null, s.message || 'Не удалось загрузить данные.'),
      h('button', { class: 'btn-line', type: 'button', on: { click: () => { delete state.sections[Object.keys(state.sections).find((k) => state.sections[k] === s)]; render(true); } } }, 'Повторить'));
  }

  // --- Лимб портфолио ---
  // Работа = деление на дуге 300°, цвет = статус; визир на последней возвращённой
  const C = 150;
  let limbAnimated = false;
  const SWEEP = 300;
  const polar = (deg, r) => {
    const rad = ((deg - 90) * Math.PI) / 180;
    return [C + r * Math.cos(rad), C + r * Math.sin(rad)];
  };
  const arc = (r, a0, a1) => {
    const [x0, y0] = polar(a0, r), [x1, y1] = polar(a1, r);
    return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  };

  function nowInfo() {
    const d = new Date();
    return { d, wd: d.getDay(), min: d.getHours() * 60 + d.getMinutes() };
  }

  function average(items) {
    const nums = items.map((i) => i.mark).filter((m) => typeof m === 'number');
    return nums.length ? nums.reduce((a, b) => a + b, 0) / nums.length : null;
  }

  // Работы по порядку загрузки: старые — в начале дуги, свежие — в конце
  const byCreated = (items) => [...items].sort((a, b) => String(a.createdAt || '').localeCompare(String(b.createdAt || '')));

  function buildLimb(items) {
    const R = 138;
    const boot = !limbAnimated; // «включение прибора» — только при первом показе
    const svg = h('svg', { class: `limb-svg ${boot ? 'boot' : ''}`, viewBox: '0 0 300 300', role: 'img', 'aria-label': 'Работы портфолио по статусам проверки' });
    const idx = (n, i) => { n.style.setProperty('--i', String(i)); return n; };
    const list = byCreated(items);
    const n = Math.max(list.length, 1);
    const step = SWEEP / n;
    const angle = (i) => -SWEEP / 2 + i * step;
    svg.append(h('path', { class: 'ring-outer', d: arc(R + 4, -SWEEP / 2, SWEEP / 2) }));
    // Деления: по одному на работу (при большом числе — реже), подписи через пять
    const every = Math.ceil(n / 60);
    for (let i = 0, k = 0; i <= n; i += every, k++) {
      const major = i % (5 * every) === 0 || i === n;
      const [x0, y0] = polar(angle(i), R), [x1, y1] = polar(angle(i), R - (major ? 13 : 6));
      svg.append(idx(h('line', { class: major ? 'tick tick-lg' : 'tick', x1: x0, y1: y0, x2: x1, y2: y1 }), k));
      if (major && (i % (5 * every) === 0 || n - i > 2 * every)) {
        const [tx, ty] = polar(angle(i), R - 24);
        svg.append(idx(h('text', { class: 'tick-label', x: tx, y: ty }, String(i)), k));
      }
    }
    const PR = R - 44;
    svg.append(h('path', { class: 'slot', d: arc(PR, -SWEEP / 2, SWEEP / 2) }));
    const gap = Math.min(0.8, step * 0.18);
    list.forEach((it, k) => {
      svg.append(idx(h('path', { class: `pair st-${it.status}`, d: arc(PR, angle(k) + gap, angle(k + 1) - gap), pathLength: 1 }), Math.min(k, 30)));
    });
    const rr = 62;
    svg.append(h('circle', { class: 'reticle', cx: C, cy: C, r: rr }));
    svg.append(h('line', { class: 'reticle', x1: C - rr, y1: C, x2: C - 46, y2: C }));
    svg.append(h('line', { class: 'reticle', x1: C + 46, y1: C, x2: C + rr, y2: C }));
    svg.append(h('line', { class: 'reticle', x1: C, y1: C - rr, x2: C, y2: C - 48 }));
    svg.append(h('line', { class: 'reticle', x1: C, y1: C + 48, x2: C, y2: C + rr }));
    // Визир наводится на последнюю возвращённую работу
    const target = list.map((it, k) => [it, k]).reverse().find(([it]) => it.status === 'returned');
    if (target) {
      const hand = h('g', { class: 'hand' },
        h('line', { class: 'index', x1: C, y1: C - (PR - 12), x2: C, y2: C - (R + 2) }),
        h('polygon', { class: 'index-head', points: `${C - 5},${C - R - 12} ${C + 5},${C - R - 12} ${C},${C - R - 2}` }));
      hand.style.transform = `rotate(${angle(target[1] + 0.5)}deg)`;
      if (boot) hand.classList.add('sweep');
      svg.append(hand);
    }
    limbAnimated = true;
    return svg;
  }

  const countBy = (items) => items.reduce((a, it) => { a[it.status] = (a[it.status] || 0) + 1; return a; }, { accepted: 0, review: 0, returned: 0 });

  function limbReadout(items) {
    const c = countBy(items);
    if (!items.length) return { value: '0', label: 'работ в портфолио', sub: 'загрузите первую' };
    if (c.returned) return { value: String(c.returned), label: c.returned === 1 ? 'работу вернули на доработку' : 'работ вернули на доработку', sub: c.review ? `${c.review} на проверке` : '', alert: true };
    if (c.review) return { value: String(c.review), label: 'на проверке у преподавателей', sub: `${c.accepted} принято` };
    return { value: String(c.accepted), label: 'работ принято', sub: 'всё проверено' };
  }

  // Цифры докручиваются при первом показе
  const counted = new Set();
  function countUp(el, target, decimals, key) {
    const fmt = (v) => v.toFixed(decimals).replace('.', ',');
    if (counted.has(key) || window.matchMedia('(prefers-reduced-motion: reduce)').matches) { el.textContent = fmt(target); return el; }
    counted.add(key);
    const from = Math.max(0, target - 2), dur = 900, t0 = performance.now();
    el.textContent = fmt(from);
    const step = (t) => {
      const k = Math.min(1, (t - t0) / dur);
      const e = 1 - Math.pow(1 - k, 4);
      el.textContent = fmt(from + (target - from) * e);
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
    // если вкладка в фоне и кадры не идут — всё равно показать итог
    setTimeout(() => { el.textContent = fmt(target); }, dur + 100);
    return el;
  }

  // --- Живой круглый уровень: пузырёк реагирует на наклон телефона ---
  const LiveLevel = {
    bubble: null, vial: null, bias: [0, 0], cur: [0, 0], target: [0, 0], raf: 0, running: false,

    attach(vial, bubble, bias) {
      this.vial = vial; this.bubble = bubble; this.bias = bias;
      this.cur = [...bias]; this.target = [...bias];
      if (!inTelegram || !tg.Accelerometer || !(tg.isVersionAtLeast && tg.isVersionAtLeast('8.0'))) return;
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      if (!this.running) {
        try {
          tg.Accelerometer.start({ refresh_rate: 60 }, (ok) => { if (ok) this.running = true; });
          tg.onEvent('accelerometerChanged', this.onMove);
        } catch (_) { return; }
      }
      vial.classList.add('live');
      if (!this.raf) this.raf = requestAnimationFrame(this.loop);
    },

    // ускорение в м/с²: наклон вправо — пузырёк уходит влево (к поднятому краю)
    onMove: () => {
      const a = tg.Accelerometer;
      const k = 2.6, max = 19;
      const clamp = (v) => Math.max(-max, Math.min(max, v));
      LiveLevel.target = [clamp(LiveLevel.bias[0] + a.x * k), clamp(LiveLevel.bias[1] - a.y * k)];
    },

    loop: () => {
      const L = LiveLevel;
      if (!L.bubble || !L.bubble.isConnected) { L.stop(); return; }
      // сглаживание, чтобы пузырёк не дёргался
      L.cur = L.cur.map((c, i) => c + (L.target[i] - c) * 0.12);
      L.bubble.style.setProperty('--dx', `${L.cur[0].toFixed(2)}px`);
      L.bubble.style.setProperty('--dy', `${L.cur[1].toFixed(2)}px`);
      L.raf = requestAnimationFrame(L.loop);
    },

    stop() {
      cancelAnimationFrame(this.raf); this.raf = 0;
      if (this.running) {
        try { tg.Accelerometer.stop(); tg.offEvent('accelerometerChanged', this.onMove); } catch (_) {}
        this.running = false;
      }
    },
  };

  // --- Общие блоки ---
  function avgScale(avg, compact) {
    const pct = (v) => `${((v - 2) / 3) * 100}%`;
    const scale = h('div', { class: `scale ${compact ? 'scale-compact' : ''}` });
    scale.append(h('div', { class: 'scale-line' }));
    for (let i = 0; i <= 30; i++) {
      const v = 2 + i / 10;
      const major = i % 10 === 0;
      scale.append(h('div', { class: `scale-tick ${major ? 'lg' : ''}`, style: { left: pct(v) } }));
      if (major && !compact) scale.append(h('div', { class: 'scale-num', style: { left: pct(v) } }, String(v)));
    }
    scale.append(h('div', { class: 'scale-ptr', style: { left: pct(avg) } }));
    return scale;
  }

  function demoBanner() {
    if (state.mode !== 'demo') return null;
    return h('div', { class: 'demo-banner' }, 'Демо-режим: показаны вымышленные данные, а не ваш кабинет.');
  }

  // --- Экраны кабинета ---
  function screenHome() {
    const { d, wd } = nowInfo();
    const prof = section('profile');
    const port = section('portfolio');
    const grades = section('grades');
    const debts = section('debts');
    const dateStr = d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });
    const name = prof.status === 'ready' && prof.data.firstName ? `, ${prof.data.firstName}` : '';
    const out = [
      demoBanner(),
      h('section', { class: 'hello' },
        h('h1', null, `Здравствуйте${name}`),
        h('p', null, `${DAY_FULL[wd]}, ${dateStr}.`)),
    ];

    if (port.status === 'ready') {
      const items = port.data.items;
      const ro = limbReadout(items);
      out.push(h('section', { class: `plate limb ${limbAnimated ? '' : 'boot'}` },
        h('h2', { class: 'plate-title' }, 'Портфолио', h('small', null, `${items.length} ${plural(items.length, 'работа', 'работы', 'работ')}`)),
        h('button', { class: 'limb-wrap limb-btn', type: 'button', 'aria-label': 'Открыть портфолио', on: { click: () => { location.hash = '#/portfolio'; } } },
          buildLimb(items),
          h('div', { class: `readout ${ro.alert ? 'alert' : ''}` },
            h('div', { class: 'readout-value' }, ro.value),
            h('div', { class: 'readout-label' }, ro.label),
            ro.sub && h('div', { class: 'readout-sub' }, ro.sub))),
        h('div', { class: 'limb-legend' },
          h('span', null, h('i', { class: 'lg-accepted' }), 'принято'),
          h('span', null, h('i', { class: 'lg-review' }), 'на проверке'),
          h('span', null, h('i', { class: 'lg-returned' }), 'вернули'))));
      // Что требует внимания — сразу под прибором
      const returned = items.filter((it) => it.status === 'returned');
      if (returned.length) {
        out.push(h('section', { class: 'plate attention' },
          h('h2', { class: 'plate-title' }, 'Нужно исправить', h('small', null, String(returned.length))),
          workList(returned.slice(0, 3), 'home-returned'),
          returned.length > 3 && h('button', { class: 'btn-line', type: 'button', on: { click: () => { portFilter = 'returned'; location.hash = '#/portfolio'; } } }, `Все возвращённые: ${returned.length}`)));
      }
    } else {
      out.push(sectionState(port, 'Портфолио'));
    }

    const gauges = [];
    if (debts.status === 'ready') {
      const n = debts.data.length;
      const off = Math.min(n * 7, 20);
      const bubble = h('div', { class: 'bubble' });
      bubble.style.setProperty('--dx', `${off}px`);
      bubble.style.setProperty('--dy', `${-off * 0.6}px`);
      const vial = h('div', { class: 'vial', 'aria-hidden': 'true' }, bubble);
      // Долги смещают нуль-пункт: при задолженностях пузырёк не встанет в центр
      LiveLevel.attach(vial, bubble, [off, -off * 0.6]);
      gauges.push(h('div', { class: 'plate' },
        vial,
        h('div', { class: 'gauge-label' }, n ? `Задолженностей: ${n}` : 'Задолженностей нет')));
    }
    // последний семестр, где уже есть оценки (текущий может быть ещё пустым)
    const last = grades.status === 'ready' && grades.data.semesters.find((s) => average(s.items));
    if (last) {
      const avg = average(last.items);
      gauges.push(h('div', { class: 'plate' },
        h('div', { class: 'gauge-label' }, `Средний балл, ${last.name}`),
        avg ? countUp(h('div', { class: 'gauge-value' }), avg, 2, 'home-avg') : h('div', { class: 'gauge-value' }, '—'),
        avg && avgScale(avg, true)));
    }
    if (gauges.length) out.push(h('section', { class: 'gauges' }, gauges));

    // Аттестация текущего семестра — коротко
    const att = section('attestation');
    if (att.status === 'ready' && att.data.semesters.length) {
      const s = att.data.semesters[0];
      out.push(h('section', { class: `plate ${s.notAttested ? 'warn' : ''}` },
        h('h2', { class: 'plate-title' }, s.last ? `Аттестация №${s.last}` : 'Аттестации', h('small', null, s.name)),
        h('div', { class: 'att-sum' },
          h('div', null, h('b', null, String(s.notAttested)), h('span', null, `н/а: ${plural(s.notAttested, 'дисциплина', 'дисциплины', 'дисциплин')}`)),
          h('div', null, h('b', null, `${s.missLect}/${s.missPrac}`), h('span', null, 'пропуски: лекции / практика'))),
        h('button', { class: 'btn-line wide', type: 'button', on: { click: () => { location.hash = '#/study'; } } }, 'Открыть журнал аттестаций')));
    }

    out.push(h('section', { class: 'quick' },
      h('button', { class: 'btn-line', type: 'button', on: { click: () => { certDraft = null; location.hash = '#/requests'; } } }, 'Заказать справку'),
      h('button', { class: 'btn-line', type: 'button', on: { click: () => { msgDraft = null; location.hash = '#/requests/message'; } } }, 'Написать преподавателю')));

    // Список задолженностей — если есть
    if (debts.status === 'ready' && debts.data.length) {
      out.push(h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Задолженности'),
        h('ul', { class: 'marks' }, debts.data.map((x) => h('li', { class: 'mark-row' },
          h('div', null, h('div', { class: 'mark-subj' }, x.subject), h('div', { class: 'mark-kind' }, [x.kind, x.semester].filter(Boolean).join(', '))),
          h('div', { class: 'debt-reason' }, x.reason))))));
    }
    return out;
  }

  // --- Учёба: аттестации и зачётка ---
  function studySwitch(tab) {
    return h('div', { class: 'switch', role: 'group', 'aria-label': 'Раздел учёбы' },
      [['att', 'Аттестации', '#/study'], ['book', 'Зачётка', '#/study/book']].map(([id, label, hash]) => h('button', {
        type: 'button', 'aria-pressed': String(tab === id),
        on: { click: () => { if (tab !== id) { haptic('select'); location.replace(hash); } } },
      }, label)));
  }

  function screenStudy(tab) {
    const head = h('section', { class: 'hello' }, h('h1', null, 'Учёба'));
    return [demoBanner(), head, studySwitch(tab), ...(tab === 'book' ? gradesBlocks() : attestationBlocks())];
  }

  const ROMAN = ['', 'I', 'II', 'III', 'IV'];
  const attCls = (m) => (m === 'н/а' ? 'm2' : typeof m === 'number' ? `m${m}` : 'mz');
  let attSem = null;
  let msgDraft = null;

  function attestationBlocks() {
    const a = section('attestation');
    if (a.status !== 'ready') return [sectionState(a, 'Аттестации')];
    const sems = a.data.semesters;
    if (!sems.length) return [h('section', { class: 'plate' }, h('p', { class: 'empty' }, 'Аттестаций пока нет. Они появляются в середине семестра.'))];
    if (attSem == null || attSem >= sems.length) attSem = 0;
    const s = sems[attSem];
    const cols = Math.max(3, s.last);
    const lastDate = s.disciplines.flatMap((d) => d.points).filter((p) => p.number === s.last && p.date).map((p) => p.date).sort().pop();
    return [
      sems.length > 1 && h('div', { class: 'chips', role: 'group', 'aria-label': 'Семестр' },
        sems.map((x, i) => h('button', { class: 'chip', type: 'button', 'aria-pressed': String(i === attSem), on: { click: () => { attSem = i; haptic('select'); render(true); } } }, x.name))),
      h('section', { class: 'gauges gauges-3' },
        h('div', { class: 'plate' }, h('div', { class: 'gauge-label' }, 'Последняя'), h('div', { class: 'gauge-value' }, s.last ? `№${s.last}` : '—'), lastDate && h('div', { class: 'gauge-sub' }, fmtWhen(`${lastDate}T00:00`, false))),
        h('div', { class: `plate ${s.notAttested ? 'warn' : ''}` }, h('div', { class: 'gauge-label' }, 'Не аттестован'), countUp(h('div', { class: 'gauge-value' }), s.notAttested, 0, `att-na-${attSem}`), h('div', { class: 'gauge-sub' }, plural(s.notAttested, 'дисциплина', 'дисциплины', 'дисциплин'))),
        h('div', { class: 'plate' }, h('div', { class: 'gauge-label' }, 'Пропуски'), h('div', { class: 'gauge-value' }, `${s.missLect}/${s.missPrac}`), h('div', { class: 'gauge-sub' }, 'лекции / практика'))),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Журнал аттестаций', h('small', null, s.name)),
        h('div', { class: 'att-head', 'aria-hidden': 'true', style: { '--cols': String(cols) } },
          h('span', null, 'Дисциплина'), ...Array.from({ length: cols }, (_, i) => h('span', null, ROMAN[i + 1] || String(i + 1))), h('span', null, 'Пропуски')),
        h('ul', { class: `att ${fx(`att-${attSem}`)}` }, s.disciplines.map((d, di) => {
          const byN = new Map(d.points.map((p) => [p.number, p]));
          const lastMark = (byN.get(s.last) || {}).mark;
          return h('li', null, h('details', { class: `att-row ${lastMark === 'н/а' ? 'na' : ''}` },
            h('summary', { style: { '--cols': String(cols) } },
              h('span', { class: 'att-subj' }, d.discipline),
              ...Array.from({ length: cols }, (_, i) => {
                const p = byN.get(i + 1);
                return h('span', { class: `att-mark ${p ? attCls(p.mark) : 'empty'}`, style: vars({ i: di, j: i }), 'aria-label': `${ROMAN[i + 1]} аттестация: ${p ? p.mark : 'ещё нет'}` }, p ? String(p.mark) : '·');
              }),
              h('span', { class: 'att-miss' }, d.missLect || d.missPrac ? `${d.missLect}/${d.missPrac}` : '—')),
            h('div', { class: 'att-more' },
              h('table', { class: 'fieldbook' }, h('tbody', null,
                d.teacher && h('tr', null, h('th', { scope: 'row' }, 'Преподаватель'), h('td', null, d.teacher)),
                d.points.map((p) => h('tr', null,
                  h('th', { scope: 'row' }, `${ROMAN[p.number] || p.number} аттестация`),
                  h('td', null, `${p.mark ?? '—'}${p.date ? `, ${fmtWhen(`${p.date}T00:00`, false)}` : ''}${p.missLect || p.missPrac ? `; пропуски ${p.missLect}/${p.missPrac}` : ''}`))))),
              d.teacherId && h('button', { class: 'btn-mini', type: 'button', on: { click: () => {
                msgDraft = { teacherId: d.teacherId, teacherName: d.teacher, theme: d.discipline, text: '', busy: false, status: '', statusCls: '' };
                location.hash = '#/requests/message';
              } } }, 'Написать преподавателю'))));
        }))),
    ];
  }

  let selectedSem = null;
  function gradesBlocks() {
    const g = section('grades');
    if (g.status !== 'ready') return [sectionState(g, 'Зачётка')];
    const sems = g.data.semesters;
    if (!sems.length) return [h('section', { class: 'plate' }, h('p', { class: 'empty' }, 'Оценок пока нет.'))];
    if (selectedSem == null) selectedSem = Math.max(0, sems.findIndex((s) => average(s.items)));
    const sem = sems[Math.min(selectedSem, sems.length - 1)];
    const avg = average(sem.items);
    const markClass = (m) => (typeof m === 'number' ? `m${m}` : 'mz');
    return [
      h('div', { class: 'chips', role: 'group', 'aria-label': 'Семестр' },
        sems.map((s, i) => h('button', {
          class: 'chip', type: 'button', 'aria-pressed': String(s === sem),
          on: { click: () => { selectedSem = i; haptic('select'); render(true); } },
        }, s.name))),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Средний балл', h('small', null, avg ? avg.toFixed(2).replace('.', ',') : '—')),
        avg ? avgScale(avg, false) : h('p', { class: 'empty' }, 'Числовых оценок пока нет.')),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Ведомость', h('small', null, `${sem.items.length} дисциплин`)),
        h('ul', { class: 'marks' }, sem.items.map((it) =>
          h('li', { class: 'mark-row' },
            h('div', null, h('div', { class: 'mark-subj' }, it.subject), h('div', { class: 'mark-kind' }, it.kind)),
            h('div', { class: `mark-val ${markClass(it.mark)}` }, String(it.mark)))))),
    ];
  }

  // --- Портфолио ---
  const STATUS = {
    accepted: { label: 'Принято', long: 'Работа принята', cls: 'st-accepted' },
    review: { label: 'На проверке', long: 'Ждёт проверки преподавателя', cls: 'st-review' },
    returned: { label: 'Вернули', long: 'Возвращена на доработку', cls: 'st-returned' },
  };
  const HISTORY = { sent: 'Отправлена на проверку', returned: 'Возвращена с замечаниями', accepted: 'Принята', other: 'Изменение' };
  let portTab = 'work';
  let portFilter = 'all';
  let portNotice = '';

  function workList(items, key = 'works') {
    return h('ul', { class: `works ${fx(key)}` }, items.map((it, idx) => {
      const st = STATUS[it.status] || STATUS.review;
      const last = it.history[it.history.length - 1];
      return h('li', { style: vars({ i: Math.min(idx, 12) }) }, h('button', { class: `work-row ${st.cls}`, type: 'button', on: { click: () => { location.hash = `#/portfolio/${it.id}`; } } },
        h('span', { class: `work-marker ${st.cls}`, 'aria-hidden': 'true' }),
        h('span', { class: 'work-main' },
          h('span', { class: 'work-title' }, it.title),
          h('span', { class: 'work-meta' }, [it.type, it.discipline].filter(Boolean).join(' · ')),
          it.status === 'returned' && it.comment && h('span', { class: 'work-comment' }, it.comment.length > 140 ? `${it.comment.slice(0, 140)}…` : it.comment)),
        h('span', { class: 'work-side' },
          it.mark != null && it.mark !== '' ? h('span', { class: `mark-val sm ${markCls(it.mark)}` }, String(it.mark)) : h('span', { class: `work-status ${st.cls}` }, st.label),
          last && last.at && h('span', { class: 'work-date' }, fmtWhen(last.at, false)))));
    }));
  }

  function watchPlate(data) {
    const n = section('notify');
    const on = n.status === 'ready' ? Boolean(n.data.watching) : Boolean(data.watching);
    return h('button', { class: `watch-link ${on ? 'on' : ''}`, type: 'button', on: { click: () => { location.hash = '#/notify'; } } },
      h('span', { class: 'watch-dot', 'aria-hidden': 'true' }),
      h('span', null, on ? 'Бот сообщит, когда работу проверят' : 'Уведомления о проверке выключены'),
      h('b', null, 'Настроить'));
  }

  function screenPortfolio() {
    const p = section('portfolio');
    const head = h('section', { class: 'hello' }, h('h1', null, 'Портфолио'), h('p', null, 'Работы и достижения — те же, что в официальном кабинете.'));
    if (p.status !== 'ready') return [demoBanner(), head, sectionState(p, 'Портфолио')];
    const data = p.data;
    const inTab = data.items.filter((it) => it.section === portTab);
    const c = countBy(inTab);
    if (portFilter !== 'all' && !c[portFilter]) portFilter = 'all';
    const shown = portFilter === 'all' ? inTab : inTab.filter((it) => it.status === portFilter);
    const notice = portNotice;
    portNotice = '';
    const tabs = [['work', 'Учебная деятельность'], ['achievement', 'Достижения']];
    return [
      demoBanner(), head,
      notice && h('div', { class: 'notice ok' }, notice),
      h('div', { class: 'switch', role: 'group', 'aria-label': 'Раздел портфолио' },
        tabs.map(([id, label]) => h('button', {
          type: 'button', 'aria-pressed': String(portTab === id),
          on: { click: () => { portTab = id; portFilter = 'all'; haptic('select'); render(true); } },
        }, label, h('small', null, String(data.items.filter((it) => it.section === id).length))))),
      h('button', { class: 'btn-staff', type: 'button', on: { click: () => { draftReset('new'); location.hash = '#/portfolio/new'; } } },
        h('span', null, portTab === 'work' ? 'Загрузить работу' : 'Добавить достижение')),
      watchPlate(data),
      inTab.length > 0 && h('div', { class: 'chips', role: 'group', 'aria-label': 'Статус проверки' },
        [['all', 'Все', inTab.length], ['returned', 'Вернули', c.returned], ['review', 'На проверке', c.review], ['accepted', 'Принято', c.accepted]]
          .map(([id, label, n]) => h('button', {
            class: `chip ${id === 'all' ? '' : STATUS[id].cls}`, type: 'button', 'aria-pressed': String(portFilter === id), disabled: id !== 'all' && !n,
            on: { click: () => { portFilter = id; haptic('select'); render(true); } },
          }, label, h('b', null, String(n))))),
      h('section', { class: 'plate' },
        shown.length ? workList(shown, `port-${portTab}-${portFilter}`) : h('p', { class: 'empty' }, portTab === 'work'
          ? 'Здесь появятся курсовые, рефераты, отчёты по практике и лабораторные. Загрузите первую работу кнопкой выше.'
          : 'Сюда добавляют дипломы, грамоты и сертификаты: учебные, научные, спортивные, творческие.')),
    ];
  }

  // Файлы
  async function downloadFile(f) {
    if (state.mode === 'demo') { showAlert('В демо-режиме файлов нет — это вымышленные работы.'); return; }
    haptic('light');
    const r = await api('/api/portfolio/file', { href: f.href });
    if (!r.ok) { showAlert(r.message || 'Не удалось подготовить файл.'); return; }
    const url = new URL(r.url, location.href).href;
    if (inTelegram && tg.downloadFile && tg.isVersionAtLeast && tg.isVersionAtLeast('8.0')) tg.downloadFile({ url, file_name: r.name });
    else if (inTelegram) openExternal(url);
    else { const a = h('a', { href: url, download: r.name }); document.body.append(a); a.click(); a.remove(); }
  }

  function fileList(files) {
    return h('ul', { class: 'files' }, files.map((f) => h('li', null,
      h('span', { class: 'file-ico', 'aria-hidden': 'true' }, (f.name.split('.').pop() || '').slice(0, 4)),
      h('span', { class: 'file-name' }, f.name),
      h('button', { class: 'btn-mini', type: 'button', on: { click: () => downloadFile(f) } }, 'Скачать'))));
  }

  function timeline(history) {
    if (!history.length) return h('p', { class: 'empty' }, 'Истории пока нет.');
    return h('ol', { class: 'timeline' }, [...history].reverse().map((ev) => h('li', { class: `tl-${ev.kind}` },
      h('div', { class: 'tl-head' }, h('b', null, HISTORY[ev.kind] || HISTORY.other), ev.mark != null && ev.mark !== '' && h('span', { class: `mark-val sm ${markCls(ev.mark)}` }, String(ev.mark))),
      ev.at && h('div', { class: 'tl-date' }, fmtWhen(ev.at)),
      ev.comment && h('p', { class: 'tl-comment' }, ev.comment),
      ev.files.length > 0 && h('div', { class: 'tl-files' }, ev.files.map((f) => h('button', { class: 'link', type: 'button', on: { click: () => downloadFile(f) } }, f.name))))));
  }

  function notFound(text) {
    return [demoBanner(), h('section', { class: 'hello' }, h('h1', null, text)),
      h('button', { class: 'btn-line wide', type: 'button', on: { click: () => { location.hash = '#/portfolio'; } } }, 'К портфолио')];
  }

  function screenWork(id) {
    const p = section('portfolio');
    if (p.status !== 'ready') return [demoBanner(), h('section', { class: 'hello' }, h('h1', null, 'Работа')), sectionState(p, 'Портфолио')];
    const it = p.data.items.find((x) => String(x.id) === String(id));
    if (!it) return notFound('Работа не найдена');
    const st = STATUS[it.status] || STATUS.review;
    const canFix = it.section === 'work' && it.status !== 'accepted';
    const rows = [
      [it.section === 'work' ? 'Вид работы' : 'Вид деятельности', it.type],
      ['Дисциплина', it.discipline], ['Преподаватель', it.teacher],
      ['Загружена', fmtWhen(it.createdAt)], ['Оценка', it.mark != null && it.mark !== '' ? String(it.mark) : null],
    ].filter(([, v]) => v);
    const notice = portNotice;
    portNotice = '';
    return [
      demoBanner(),
      notice && h('div', { class: 'notice ok' }, notice),
      h('section', { class: 'hello' }, h('p', { class: 'kicker' }, it.section === 'work' ? 'Учебная работа' : 'Достижение'), h('h1', { class: 'h-work' }, it.title)),
      h('section', { class: `plate status-plate ${st.cls}` },
        h('div', { class: 'status-head' }, h('span', { class: `work-marker ${st.cls}`, 'aria-hidden': 'true' }), h('b', null, st.long)),
        it.status === 'returned' && h('div', { class: 'remark' },
          h('div', { class: 'remark-label' }, 'Замечание преподавателя'),
          h('p', null, it.comment || 'Преподаватель не оставил комментария. Уточните на занятии или напишите ему.')),
        canFix && h('button', { class: 'btn-staff', type: 'button', on: { click: () => { draftReset('fix', it); location.hash = `#/portfolio/${it.id}/fix`; } } },
          h('span', null, it.status === 'returned' ? 'Исправить и отправить снова' : 'Заменить файлы или описание'))),
      h('section', { class: 'plate' }, h('h2', { class: 'plate-title' }, 'Данные работы'),
        h('table', { class: 'fieldbook' }, h('tbody', null, rows.map(([k, v]) => h('tr', null, h('th', { scope: 'row' }, k), h('td', null, v)))))),
      it.description && h('section', { class: 'plate' }, h('h2', { class: 'plate-title' }, 'Описание'), h('p', { class: 'descr' }, it.description)),
      it.files.length > 0 && h('section', { class: 'plate' }, h('h2', { class: 'plate-title' }, 'Файлы', h('small', null, 'последняя версия')), fileList(it.files)),
      h('section', { class: 'plate' }, h('h2', { class: 'plate-title' }, 'История проверки'), timeline(it.history)),
      h('div', { class: 'actions' },
        h('button', { class: 'btn-line', type: 'button', on: { click: () => { location.hash = '#/portfolio'; } } }, 'К портфолио'),
        h('button', { class: 'btn-line', type: 'button', on: { click: () => openExternal('https://lko.sgugit.ru/portfolio') } }, 'Официальный кабинет')),
    ];
  }

  // Форма: новая работа / исправление
  // Черновик живёт вне DOM, чтобы перерисовка экрана не стирала введённое
  let draft = null;
  function draftReset(mode, it) {
    draft = {
      mode, id: it ? it.id : null,
      section: it ? it.section : portTab,
      typeId: it && it.typeId ? String(it.typeId) : '',
      title: '',
      disciplineId: it && it.disciplineId ? String(it.disciplineId) : '',
      teacherId: '',
      description: it ? it.description : '',
      files: [],
      keep: it ? it.files.map((f) => f.id) : [],
      busy: false, status: '', statusCls: '',
    };
  }

  function confirmBox(text) {
    return new Promise((ok) => {
      if (inTelegram && tg.showConfirm && tg.isVersionAtLeast && tg.isVersionAtLeast('6.2')) tg.showConfirm(text, (yes) => ok(Boolean(yes)));
      else ok(window.confirm(text));
    });
  }

  function askConfirm(text) {
    if (inTelegram && tg.showConfirm && tg.isVersionAtLeast && tg.isVersionAtLeast('6.2')) {
      return new Promise((resolve) => { try { tg.showConfirm(text, (ok) => resolve(Boolean(ok))); } catch (_) { resolve(window.confirm(text)); } });
    }
    return Promise.resolve(window.confirm(text));
  }

  function showAlert(text) {
    if (inTelegram && tg.showAlert && tg.isVersionAtLeast && tg.isVersionAtLeast('6.2')) tg.showAlert(text);
    else window.alert(text);
  }

  function uploadForm(path, fd, onProgress) {
    return new Promise((resolve) => {
      const x = new XMLHttpRequest();
      x.open('POST', path);
      if (inTelegram) x.setRequestHeader('X-Telegram-Init-Data', tg.initData);
      if (state.session) x.setRequestHeader('X-Session', state.session);
      x.timeout = 5 * 60e3;
      x.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
      x.onload = () => {
        let data = {};
        try { data = JSON.parse(x.responseText); } catch (_) {}
        if (x.status === 401 && data.error === 'no_session') onSessionLost();
        // Страница ошибки хостинга вместо нашего JSON: сервер мог успеть отправить работу
        if (x.status >= 500 && !data.error) data.message = 'Ответ сервера не дошёл. Работа могла уже отправиться — откройте портфолио и проверьте, прежде чем отправлять снова.';
        resolve({ ok: x.status >= 200 && x.status < 300, status: x.status, ...data });
      };
      x.onerror = () => resolve({ ok: false, message: 'Нет связи с сервером. Проверьте интернет.' });
      x.ontimeout = () => resolve({ ok: false, message: 'Отправка заняла слишком много времени. Попробуйте файлы поменьше.' });
      x.send(fd);
    });
  }

  function screenWorkForm(mode, id) {
    const p = section('portfolio');
    const title = mode === 'new' ? 'Новая запись' : 'Исправление работы';
    if (p.status !== 'ready') return [demoBanner(), h('section', { class: 'hello' }, h('h1', null, title)), sectionState(p, 'Портфолио')];
    const data = p.data;
    const item = mode === 'fix' ? data.items.find((x) => String(x.id) === String(id)) : null;
    if (mode === 'fix' && !item) return notFound('Работа не найдена');
    if (!draft || draft.mode !== mode || (mode === 'fix' && String(draft.id) !== String(item.id))) draftReset(mode, item);
    const D = draft;
    const work = D.section === 'work';
    const L = data.limits || { fileBytes: 20 * 1048576, totalBytes: 50 * 1048576, files: 10, title: 300, description: 3000 };
    let statusEl, teacherSel;

    const setStatus = (t, cls) => { D.status = t; D.statusCls = cls || ''; if (statusEl) { statusEl.textContent = t; statusEl.className = `form-status ${cls || ''}`; } };
    const keptFiles = item ? item.files.filter((f) => D.keep.includes(f.id)) : [];
    const totalNew = () => D.files.reduce((a, f) => a + f.size, 0);

    function addFiles(list) {
      const errs = [];
      for (const f of list) {
        if (D.files.length + keptFiles.length >= L.files) { errs.push(`Не больше ${L.files} файлов.`); break; }
        if (f.size > L.fileBytes) { errs.push(`«${f.name}» больше 20 МБ — кабинет не примет.`); continue; }
        if (!f.size) { errs.push(`«${f.name}» пустой.`); continue; }
        if (totalNew() + f.size > L.totalBytes) { errs.push('Вместе файлы больше 50 МБ.'); break; }
        if (D.files.some((x) => x.name === f.name && x.size === f.size)) continue;
        D.files.push(f);
      }
      D.status = errs.join(' '); D.statusCls = errs.length ? 'err' : '';
      haptic(errs.length ? 'warning' : 'light');
      render(true);
    }

    async function submit() {
      if (D.busy) return;
      const meta = { section: D.section, typeId: Number(D.typeId) || null, description: D.description.trim() };
      if (!meta.typeId) return fail(work ? 'Выберите вид работы.' : 'Выберите вид деятельности.');
      if (mode === 'new') {
        meta.title = D.title.trim();
        if (!meta.title) return fail('Напишите название.');
        if (work) {
          meta.disciplineId = Number(D.disciplineId) || null;
          meta.teacherId = D.teacherId;
          if (!meta.disciplineId) return fail('Выберите дисциплину.');
          if (!meta.teacherId) return fail('Выберите преподавателя.');
        }
      } else {
        meta.id = item.id;
        meta.disciplineId = Number(D.disciplineId) || item.disciplineId;
        meta.keepFileIds = D.keep;
      }
      if (!meta.description) return fail('Напишите описание: о чём работа, что сделано.');
      if (!D.files.length && !(mode === 'fix' && D.keep.length)) return fail('Прикрепите хотя бы один файл.');

      const who = work && mode === 'new' ? (data.teachers.find((t) => String(t.id) === String(D.teacherId)) || {}).name : item && item.teacher;
      const ok = await confirmBox(mode === 'new'
        ? `Отправить «${meta.title}» в официальный кабинет${who ? ` на проверку: ${who}` : ''}? Удалить запись потом можно только в официальном кабинете.`
        : `Отправить исправленную работу «${item.title}» на повторную проверку?`);
      if (!ok) return;

      D.busy = true;
      setStatus('Отправляем…', '');
      render(true);
      // Экран перерисовывается — берём элементы из документа, а не из замыкания
      const onProgress = (k) => {
        const bar = document.querySelector('.upload-staff');
        if (!bar) return;
        bar.style.setProperty('--p', String(k));
        bar.querySelector('span').textContent = k < 1 ? `Загружаем файлы: ${Math.round(k * 100)}%` : 'Передаём в кабинет вуза…';
      };

      let r;
      if (state.mode === 'demo') {
        for (let k = 0; k <= 10; k++) { onProgress(k / 10); await new Promise((t) => setTimeout(t, 90)); }
        r = { ok: true };
        demoSaveWork(meta, D, item);
      } else {
        const fd = new FormData();
        fd.append('meta', JSON.stringify(meta));
        D.files.forEach((f) => fd.append('f', f, f.name));
        r = await uploadForm(mode === 'new' ? '/api/portfolio/add' : '/api/portfolio/resubmit', fd, onProgress);
      }

      if (!r.ok) {
        D.busy = false;
        haptic('error');
        setStatus(r.message || 'Не удалось отправить. Попробуйте ещё раз.', 'err');
        render(true);
        return;
      }
      haptic('success');
      if (state.mode !== 'demo') delete state.sections.portfolio; // перечитать с сайта вуза
      portTab = D.section;
      portNotice = mode === 'new'
        ? 'Отправлено. Работа появилась в кабинете со статусом «на проверке».'
        : 'Исправленная работа отправлена на повторную проверку.';
      const back = mode === 'new' ? '#/portfolio' : `#/portfolio/${item.id}`;
      draft = null;
      location.hash = back;
    }

    function fail(text) { haptic('error'); setStatus(text, 'err'); return undefined; }

    // Дисциплины грузятся отдельно: кабинет собирает список долго
    const ds = work ? section('disciplines') : { status: 'ready', data: [] };
    const disciplines = ds.status === 'ready' ? ds.data : [];
    // сначала текущий семестр, потом прошлые
    const groups = [];
    for (const d of disciplines) {
      const g = d.current ? 'Текущий семестр' : (d.semester ? `${d.semester} семестр` : 'Другие');
      let grp = groups.find((x) => x.label === g);
      if (!grp) { grp = { label: g, items: [] }; groups.push(grp); }
      grp.items.push(d);
    }
    const discKnown = disciplines.some((d) => String(d.id) === D.disciplineId);

    const onDiscipline = (v) => {
      D.disciplineId = v;
      const d = disciplines.find((x) => String(x.id) === v);
      if (d && d.teacherId && mode === 'new') {
        D.teacherId = String(d.teacherId);
        if (teacherSel) teacherSel.value = D.teacherId;
      }
    };
    if (mode === 'new' && work && D.disciplineId && !D.teacherId) onDiscipline(D.disciplineId);

    const select = (label, value, onChange, options, ref) => h('label', { class: 'field' },
      h('span', null, label),
      h('select', { disabled: D.busy, on: { change: (e) => onChange(e.target.value) }, ref: (n) => { if (ref) ref(n); setTimeout(() => { n.value = value; }); } }, options));
    const opt = (v, text) => h('option', { value: String(v) }, text);

    const fileRows = [
      ...keptFiles.map((f) => h('li', null,
        h('span', { class: 'file-ico', 'aria-hidden': 'true' }, (f.name.split('.').pop() || '').slice(0, 4)),
        h('span', { class: 'file-name' }, f.name, h('small', null, 'уже в кабинете')),
        h('button', { class: 'btn-mini', type: 'button', disabled: D.busy, on: { click: () => { D.keep = D.keep.filter((x) => x !== f.id); haptic('light'); render(true); } } }, 'Убрать'))),
      ...D.files.map((f, i) => h('li', null,
        h('span', { class: 'file-ico new', 'aria-hidden': 'true' }, (f.name.split('.').pop() || '').slice(0, 4)),
        h('span', { class: 'file-name' }, f.name, h('small', null, fmtSize(f.size))),
        h('button', { class: 'btn-mini', type: 'button', disabled: D.busy, on: { click: () => { D.files.splice(i, 1); haptic('light'); render(true); } } }, 'Убрать'))),
    ];
    const removedOld = item ? item.files.filter((f) => !D.keep.includes(f.id)) : [];

    const drop = h('label', {
      class: 'dropzone', for: 'pf-files',
      on: {
        dragover: (e) => { e.preventDefault(); e.currentTarget.classList.add('over'); },
        dragleave: (e) => e.currentTarget.classList.remove('over'),
        drop: (e) => { e.preventDefault(); e.currentTarget.classList.remove('over'); if (!D.busy) addFiles([...e.dataTransfer.files]); },
      },
    },
    h('b', null, 'Выбрать файлы'),
    h('span', null, `PDF, Word, архивы, фото — до 20 МБ каждый, вместе до 50 МБ, не больше ${L.files} файлов.`));

    return [
      demoBanner(),
      h('section', { class: 'hello' },
        h('h1', null, title),
        h('p', null, mode === 'new' ? 'Запись уйдёт в официальный кабинет — преподаватель увидит её у себя.' : `«${item.title}»`)),
      mode === 'fix' && item.status === 'returned' && item.comment && h('section', { class: 'plate status-plate st-returned' },
        h('div', { class: 'remark' }, h('div', { class: 'remark-label' }, 'Что просил исправить преподаватель'), h('p', null, item.comment))),
      h('form', { class: `plate login work-form ${D.busy ? 'busy' : ''}`, novalidate: true, on: { submit: (e) => { e.preventDefault(); submit(); } } },
        mode === 'new' && h('div', { class: 'switch', role: 'group', 'aria-label': 'Раздел' },
          [['work', 'Учебная работа'], ['achievement', 'Достижение']].map(([sid, label]) => h('button', {
            type: 'button', 'aria-pressed': String(D.section === sid), disabled: D.busy,
            on: { click: () => { if (D.section !== sid) { D.section = sid; D.typeId = ''; haptic('select'); render(true); } } },
          }, label))),
        select(work ? 'Вид работы' : 'Вид деятельности', D.typeId, (v) => { D.typeId = v; },
          [opt('', 'Выберите…'), ...(work ? data.workTypes : data.achievementTypes).map((t) => opt(t.id, t.name))]),
        mode === 'new' && h('label', { class: 'field' },
          h('span', null, 'Название'),
          h('input', { type: 'text', maxlength: String(L.title), value: D.title, disabled: D.busy, placeholder: work ? 'Например: Нивелирование IV класса' : 'Например: Диплом II степени, олимпиада по геодезии', on: { input: (e) => { D.title = e.target.value; } } })),
        work && select('Дисциплина', D.disciplineId, onDiscipline, [
          opt('', ds.status === 'loading' ? 'Загружаем дисциплины…' : 'Выберите…'),
          !discKnown && item && item.disciplineId && opt(item.disciplineId, item.discipline || 'Текущая дисциплина'),
          ...groups.map((g) => h('optgroup', { label: g.label }, g.items.map((d) => opt(d.id, d.name)))),
        ]),
        work && ds.status === 'error' && h('p', { class: 'form-status err' }, ds.message || 'Не удалось загрузить дисциплины.', ' ',
          h('button', { class: 'link', type: 'button', on: { click: () => { delete state.sections.disciplines; render(true); } } }, 'Повторить')),
        work && mode === 'new' && select('Преподаватель', D.teacherId, (v) => { D.teacherId = v; },
          [opt('', 'Выберите…'), ...data.teachers.map((t) => opt(t.id, t.name))], (n) => { teacherSel = n; }),
        h('label', { class: 'field' },
          h('span', null, 'Описание'),
          h('textarea', { rows: '4', maxlength: String(L.description), disabled: D.busy, placeholder: 'Коротко: тема, что сделано, вариант', on: { input: (e) => { D.description = e.target.value; } } }, D.description)),
        h('div', { class: 'field' },
          h('span', null, mode === 'fix' ? 'Файлы работы' : 'Файлы'),
          fileRows.length > 0 && h('ul', { class: 'files' }, fileRows),
          removedOld.length > 0 && h('p', { class: 'hint' }, 'Убраны из работы: ', removedOld.map((f, i) => [i ? ', ' : '', h('button', { class: 'link', type: 'button', on: { click: () => { D.keep.push(f.id); render(true); } } }, `вернуть «${f.name}»`)])),
          h('input', { id: 'pf-files', class: 'visually-hidden', type: 'file', multiple: true, disabled: D.busy, on: { change: (e) => { addFiles([...e.target.files]); e.target.value = ''; } } }),
          !D.busy && drop),
        D.busy && h('div', { class: 'upload-staff' },
          h('div', { class: 'upload-fill' }),
          h('span', null, 'Готовим файлы…')),
        h('button', { class: 'btn-staff', type: 'submit', disabled: D.busy }, h('span', null, mode === 'new' ? 'Отправить на проверку' : 'Отправить снова')),
        h('p', { class: 'form-status', role: 'status', ref: (n) => { statusEl = n; n.textContent = D.status; n.className = `form-status ${D.statusCls}`; } })),
      !D.busy && h('button', { class: 'btn-quiet', type: 'button', on: { click: () => { draft = null; history.length > 1 ? history.back() : (location.hash = '#/portfolio'); } } }, 'Отменить'),
    ];
  }

  // Демо: «отправка» только меняет вымышленные данные в браузере
  function demoSaveWork(meta, D, item) {
    const now = new Date();
    const at = `${now.toISOString().slice(0, 10)}T${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
    const files = D.files.map((f, i) => ({ id: Date.now() + i, name: f.name, href: '' }));
    const types = D.section === 'work' ? A.portfolio.workTypes : A.portfolio.achievementTypes;
    if (item) {
      const kept = item.files.filter((f) => D.keep.includes(f.id));
      item.description = meta.description;
      item.files = [...kept, ...files];
      item.status = 'review'; item.comment = '';
      item.history.push({ at, kind: 'sent', comment: '', mark: null, files: item.files });
      return;
    }
    const disc = A.portfolio.disciplines.find((d) => d.id === meta.disciplineId);
    const teacher = A.portfolio.teachers.find((t) => String(t.id) === String(meta.teacherId));
    A.portfolio.items.unshift({
      id: Date.now(), section: D.section, title: meta.title, description: meta.description,
      type: (types.find((t) => t.id === meta.typeId) || {}).name || '', typeId: meta.typeId,
      discipline: disc ? disc.name : '', disciplineId: meta.disciplineId || null,
      teacher: teacher ? teacher.name : '', teacherId: meta.teacherId || null,
      createdAt: at, status: 'review', mark: null, comment: '', files,
      history: [{ at, kind: 'sent', comment: '', mark: null, files }],
    });
  }

  // --- Справки и связь с преподавателями ---
  let reqNotice = '';

  function screenRequests() {
    const d = section('documents');
    const notice = reqNotice;
    reqNotice = '';
    const out = [
      demoBanner(),
      h('section', { class: 'hello' }, h('h1', null, 'Справки и связь'), h('p', null, 'Заявки и сообщения уходят в официальный кабинет от вашего имени — только после вашего подтверждения.')),
      notice && h('div', { class: 'notice ok' }, notice),
    ];
    if (d.status !== 'ready') return [...out, sectionState(d, 'Справки')];
    out.push(h('section', { class: 'plate' },
      h('h2', { class: 'plate-title' }, 'Заказать справку'),
      h('ul', { class: 'orders' }, d.data.kinds.map((k) => h('li', null,
        h('button', { class: 'order-row', type: 'button', on: { click: () => { certDraft = null; location.hash = `#/requests/cert/${k.kind}`; } } },
          h('span', { class: 'order-ico', 'aria-hidden': 'true' }),
          h('span', { class: 'work-main' },
            h('span', { class: 'work-title' }, k.title),
            h('span', { class: 'work-meta' }, `Готовится ${k.prepare}`)),
          h('span', { class: 'order-go', 'aria-hidden': 'true' }, '+')))))));

    const hist = d.data.history;
    out.push(h('section', { class: 'plate' },
      h('h2', { class: 'plate-title' }, 'Мои заявки', h('small', null, hist.length ? String(hist.length) : '')),
      hist.length ? h('ul', { class: `works ${fx('req-hist')}` }, hist.slice(0, 20).map((x, idx) => h('li', { style: vars({ i: Math.min(idx, 12) }) }, h('div', { class: `work-row ${x.ready ? 'st-accepted' : 'st-review'}` },
        h('span', { class: `work-marker ${x.ready ? 'st-accepted' : 'st-review'}`, 'aria-hidden': 'true' }),
        h('span', { class: 'work-main' },
          h('span', { class: 'work-title' }, x.type),
          h('span', { class: 'work-meta' }, `${x.count} шт.${x.email ? ', на почту' : ''}`)),
        h('span', { class: 'work-side' },
          h('span', { class: `work-status ${x.ready ? 'st-accepted' : 'st-review'}` }, x.status),
          x.createdAt && h('span', { class: 'work-date' }, fmtWhen(x.createdAt, false)))))))
        : h('p', { class: 'empty' }, 'Заявок пока не было.'),
      hist.some((x) => x.ready) && h('p', { class: 'hint' }, `Готовые справки выдают в МИЦ, ауд. 319а, главный корпус.`)));

    out.push(h('section', { class: 'plate' },
      h('h2', { class: 'plate-title' }, 'Написать преподавателю'),
      h('p', { class: 'descr' }, 'Сообщение уйдёт через официальный кабинет — так же, как со страницы «Сообщения» на lko.sgugit.ru.'),
      h('button', { class: 'btn-line wide', type: 'button', on: { click: () => { msgDraft = null; location.hash = '#/requests/message'; } } }, 'Написать сообщение')));
    return out;
  }

  // Заказ справки
  let certDraft = null;

  function screenCertForm(kind) {
    const d = section('documents');
    if (d.status !== 'ready') return [demoBanner(), h('section', { class: 'hello' }, h('h1', null, 'Справка')), sectionState(d, 'Справки')];
    const k = d.data.kinds.find((x) => x.kind === kind);
    if (!k) return [h('section', { class: 'hello' }, h('h1', null, 'Нет такой справки')), h('button', { class: 'btn-line wide', type: 'button', on: { click: () => { location.hash = '#/requests'; } } }, 'К справкам')];
    if (!certDraft || certDraft.kind !== kind) certDraft = { kind, count: 1, email: k.emailDefault, organ: '', from: '', to: '', busy: false, status: '', statusCls: '' };
    const D = certDraft;
    const step = kind === 'step';
    let statusEl, countEl;
    const setStatus = (t, cls) => { D.status = t; D.statusCls = cls || ''; if (statusEl) { statusEl.textContent = t; statusEl.className = `form-status ${cls || ''}`; } };
    const fail = (t) => { haptic('error'); setStatus(t, 'err'); };

    // ММ.ГГГГ: точку ставим сами, лишнее отбрасываем
    const monthInput = (label, key, hint) => h('label', { class: 'field' },
      h('span', null, label),
      h('input', { type: 'text', inputmode: 'numeric', maxlength: '7', placeholder: hint, value: D[key], disabled: D.busy, autocomplete: 'off',
        on: { input: (e) => {
          const digits = e.target.value.replace(/\D/g, '').slice(0, 6);
          e.target.value = digits.length > 2 ? `${digits.slice(0, 2)}.${digits.slice(2)}` : digits;
          D[key] = e.target.value;
        } } }));

    const setCount = (n) => {
      const v = Math.max(1, Math.min(10, n));
      if (v === D.count) { haptic('warning'); if (countEl) { countEl.classList.remove('stop'); void countEl.offsetWidth; countEl.classList.add('stop'); } return; }
      const up = v > D.count;
      D.count = v;
      haptic('select');
      if (!countEl) return;
      countEl.textContent = String(v);
      countEl.classList.remove('roll-up', 'roll-down'); void countEl.offsetWidth; countEl.classList.add(up ? 'roll-up' : 'roll-down');
    };

    async function submit() {
      if (D.busy) return;
      if (step) {
        if (D.organ.trim().length < 2) return fail('Укажите организацию, куда нужна справка.');
        const re = /^(0[1-9]|1[0-2])\.(\d{4})$/;
        const a = re.exec(D.from), b = re.exec(D.to);
        if (!a || !b) return fail('Период — в формате ММ.ГГГГ, например 09.2026.');
        if (`${a[2]}${a[1]}` > `${b[2]}${b[1]}`) return fail('Начало периода позже конца.');
      }
      const what = `«${k.title}», ${D.count} шт.${D.email ? ', с отправкой на почту СГУГиТ' : ''}${step ? ` для «${D.organ.trim()}» за ${D.from} – ${D.to}` : ''}`;
      if (!(await confirmBox(`Заказать ${what} в официальном кабинете от вашего имени?`))) return;
      D.busy = true; setStatus('Отправляем заявку…'); render(true);
      const body = { kind, count: D.count, email: D.email, organ: D.organ.trim(), from: D.from, to: D.to };
      let r;
      if (state.mode === 'demo') {
        await new Promise((t) => setTimeout(t, 500));
        r = { ok: true };
        A.documents.history.unshift({ id: Date.now(), type: k.title, status: 'Принята', ready: false, count: D.count, email: D.email, createdAt: new Date().toISOString().slice(0, 16) });
      } else {
        r = await api('/api/documents/order', body);
      }
      if (!r.ok) { D.busy = false; fail(r.message || 'Не удалось отправить заявку.'); render(true); return; }
      haptic('success');
      if (state.mode !== 'demo') delete state.sections.documents;
      reqNotice = `Заявка отправлена: ${k.title}, ${D.count} шт. Готовится ${k.prepare}, забрать — ${k.place}.`;
      certDraft = null;
      location.hash = '#/requests';
    }

    return [
      demoBanner(),
      h('section', { class: 'hello' }, h('p', { class: 'kicker' }, 'Заявка в МИЦ'), h('h1', { class: 'h-work' }, k.title)),
      h('section', { class: 'plate' },
        h('table', { class: 'fieldbook' }, h('tbody', null,
          h('tr', null, h('th', { scope: 'row' }, 'Срок'), h('td', null, k.prepare)),
          h('tr', null, h('th', { scope: 'row' }, 'Где забрать'), h('td', null, k.place)))),
        k.note && h('p', { class: 'hint warn-text' }, k.note)),
      h('form', { class: `plate login ${D.busy ? 'busy' : ''}`, novalidate: true, on: { submit: (e) => { e.preventDefault(); submit(); } } },
        step && h('label', { class: 'field' },
          h('span', null, 'Организация, куда нужна справка'),
          h('input', { type: 'text', maxlength: '300', value: D.organ, disabled: D.busy, placeholder: 'Например: Отдел соцзащиты Ленинского района', on: { input: (e) => { D.organ = e.target.value; } } })),
        step && h('div', { class: 'field-pair' }, monthInput('Период с', 'from', 'ММ.ГГГГ'), monthInput('по', 'to', 'ММ.ГГГГ')),
        h('div', { class: 'field' },
          h('span', null, 'Количество'),
          h('div', { class: 'stepper' },
            h('button', { type: 'button', 'aria-label': 'Меньше', disabled: D.busy, on: { click: () => setCount(D.count - 1) } }, '−'),
            h('output', { ref: (n) => { countEl = n; }, 'aria-live': 'polite' }, String(D.count)),
            h('button', { type: 'button', 'aria-label': 'Больше', disabled: D.busy, on: { click: () => setCount(D.count + 1) } }, '+'),
            h('small', null, 'от 1 до 10'))),
        h('button', {
          class: 'level-toggle', type: 'button', role: 'switch', 'aria-checked': String(D.email), disabled: D.busy,
          on: { click: (e) => { D.email = !D.email; e.currentTarget.setAttribute('aria-checked', String(D.email)); haptic('select'); } },
        },
        h('span', { class: 'level-vial', 'aria-hidden': 'true' }, h('span', { class: 'level-bubble' })),
        h('span', { class: 'level-text' }, h('b', null, 'Отправить справку на почту СГУГиТ'), k.emailNote && h('span', null, k.emailNote))),
        h('button', { class: 'btn-staff', type: 'submit', disabled: D.busy }, h('span', null, D.busy ? 'Отправляем…' : 'Заказать справку')),
        h('p', { class: 'form-status', role: 'status', ref: (n) => { statusEl = n; n.textContent = D.status; n.className = `form-status ${D.statusCls}`; } })),
      !D.busy && h('button', { class: 'btn-quiet', type: 'button', on: { click: () => { certDraft = null; location.hash = '#/requests'; } } }, 'Отменить'),
    ];
  }

  // Сообщение преподавателю
  function screenMessage() {
    const t = section('teachers');
    const head = h('section', { class: 'hello' }, h('h1', null, 'Сообщение преподавателю'));
    if (t.status !== 'ready') return [demoBanner(), head, sectionState(t, 'Преподаватели')];
    if (!msgDraft) msgDraft = { teacherId: '', teacherName: '', theme: '', text: '', busy: false, status: '', statusCls: '', q: '' };
    const D = msgDraft;
    const list = t.data;
    const chosen = list.find((x) => x.id === D.teacherId) || (D.teacherId && D.teacherName ? { id: D.teacherId, name: D.teacherName } : null);
    let statusEl, counter, results;
    const setStatus = (s, cls) => { D.status = s; D.statusCls = cls || ''; if (statusEl) { statusEl.textContent = s; statusEl.className = `form-status ${cls || ''}`; } };
    const fail = (s) => { haptic('error'); setStatus(s, 'err'); };

    const norm = (s) => s.toLowerCase().replace(/ё/g, 'е');
    const fillResults = () => {
      if (!results) return;
      const q = norm(D.q.trim());
      const found = q.length < 2 ? [] : list.filter((x) => norm(x.name).includes(q)).slice(0, 8);
      results.replaceChildren(...found.map((x) => h('li', null, h('button', { type: 'button', class: 'pick', on: { click: () => { D.teacherId = x.id; D.teacherName = x.name; D.q = ''; haptic('select'); render(true); } } }, x.name))));
      if (q.length >= 2 && !found.length) results.append(h('li', { class: 'empty' }, 'Никого не нашли. Проверьте фамилию.'));
    };

    async function submit() {
      if (D.busy) return;
      if (!chosen) return fail('Выберите преподавателя.');
      if (!D.theme.trim()) return fail('Напишите тему.');
      if (D.text.trim().length < 10) return fail('Текст сообщения — от 10 символов.');
      if (!(await confirmBox(`Отправить сообщение «${D.theme.trim()}» преподавателю ${chosen.name} от вашего имени?`))) return;
      D.busy = true; setStatus('Отправляем…'); render(true);
      const r = state.mode === 'demo'
        ? (await new Promise((ok) => setTimeout(ok, 500)), { ok: true })
        : await api('/api/messages/send', { teacherId: chosen.id, theme: D.theme.trim(), text: D.text.trim() });
      if (!r.ok) { D.busy = false; fail(r.message || 'Не удалось отправить.'); render(true); return; }
      haptic('success');
      reqNotice = `Сообщение «${D.theme.trim()}» отправлено: ${chosen.name}.${state.mode === 'demo' ? ' (Демо: на самом деле ничего не отправлено.)' : ''}`;
      msgDraft = null;
      location.hash = '#/requests';
    }

    return [
      demoBanner(), head,
      h('form', { class: `plate login ${D.busy ? 'busy' : ''}`, novalidate: true, on: { submit: (e) => { e.preventDefault(); submit(); } } },
        h('div', { class: 'field' },
          h('span', null, 'Кому'),
          chosen
            ? h('div', { class: 'chosen' }, h('b', null, chosen.name), !D.busy && h('button', { class: 'btn-mini', type: 'button', on: { click: () => { D.teacherId = ''; D.teacherName = ''; render(true); } } }, 'Изменить'))
            : [
              h('input', { type: 'search', placeholder: 'Начните вводить фамилию', value: D.q, autocomplete: 'off', 'aria-label': 'Поиск преподавателя',
                on: { input: (e) => { D.q = e.target.value; fillResults(); } } }),
              h('ul', { class: 'picks', ref: (n) => { results = n; setTimeout(fillResults); } }),
            ]),
        h('label', { class: 'field' },
          h('span', null, 'Тема'),
          h('input', { type: 'text', maxlength: '150', value: D.theme, disabled: D.busy, placeholder: 'Например: Пересдача лабораторной №3', on: { input: (e) => { D.theme = e.target.value; } } })),
        h('label', { class: 'field' },
          h('span', null, 'Сообщение'),
          h('textarea', { rows: '6', maxlength: '3000', disabled: D.busy, placeholder: 'Здравствуйте! …', on: { input: (e) => { D.text = e.target.value; if (counter) counter.textContent = `${e.target.value.length} / 3000`; } } }, D.text),
          h('small', { class: 'counter', ref: (n) => { counter = n; } }, `${D.text.length} / 3000`)),
        h('p', { class: 'hint' }, 'Сообщение уходит через официальный кабинет от вашей учётной записи. Списка отправленных сообщений в кабинете нет — сохраните текст, если он важен.'),
        h('button', { class: 'btn-staff', type: 'submit', disabled: D.busy }, h('span', null, D.busy ? 'Отправляем…' : 'Отправить сообщение')),
        h('p', { class: 'form-status', role: 'status', ref: (n) => { statusEl = n; n.textContent = D.status; n.className = `form-status ${D.statusCls}`; } })),
      !D.busy && h('button', { class: 'btn-quiet', type: 'button', on: { click: () => { msgDraft = null; history.length > 1 ? history.back() : (location.hash = '#/requests'); } } }, 'Отменить'),
    ];
  }

  // --- Уведомления ---
  const NOTIFY_KINDS = [
    ['portfolio', 'Проверка работ', 'Работу приняли или вернули с замечаниями. В сообщении — комментарий и кнопка «Исправить».', true],
    ['grades', 'Оценки в зачётке', 'Появилась новая оценка или изменилась старая.', true],
    ['attestation', 'Аттестации и пропуски', 'Выставили аттестацию: оценки, «н/а», пропуски.', true],
    ['documents', 'Готовность справок', 'Заявка на справку перешла в статус «Готово».', true],
    ['receipts', 'Квитанции о действиях', 'Подтверждение каждой отправки от вашего имени: работы, заявки, сообщения.', false],
    ['login', 'Входы в кабинет', 'Сообщим о каждом входе по паролю — если это были не вы, сразу увидите.', false],
  ];

  function screenNotify() {
    const n = section('notify');
    const bot = `@${state.cfg.bot || 'SgugitScheduleBot'}`;
    const head = h('section', { class: 'hello' }, h('h1', null, 'Уведомления'), h('p', null, `Приходят в чат с ${bot}. Под каждым — кнопки, которые открывают нужный экран.`));
    if (n.status !== 'ready') return [demoBanner(), head, sectionState(n, 'Уведомления')];
    const data = n.data;
    const prefs = { ...PREF_DEFAULTS, ...(data.prefs || {}) };
    let statusEl;
    const say = (t, cls) => { if (statusEl) { statusEl.textContent = t; statusEl.className = `form-status ${cls || ''}`; } };

    async function setPref(key, val) {
      prefs[key] = val;
      data.prefs = { ...prefs };
      Prefs.save(prefs);
      haptic('select');
      render(true);
      if (state.mode === 'live') {
        const r = await api('/api/notify/settings', { prefs });
        if (!r.ok) { haptic('error'); showAlert(r.message || 'Не удалось сохранить настройку.'); }
      }
    }

    async function setWatch(on) {
      haptic('select');
      prefs.watch = on;
      data.prefs = { ...prefs };
      Prefs.save(prefs); // помнить на телефоне: после перезапуска сервера включим снова
      if (state.mode === 'demo') { data.watching = on; data.watchUntil = null; render(true); return; }
      const r = await api('/api/notify/watch', { on });
      if (r.ok) { Object.assign(data, { watching: r.watching, paused: r.paused, watchUntil: r.watchUntil }); haptic('success'); } else { haptic('error'); showAlert(r.message || 'Не получилось изменить настройку.'); }
      render(true);
    }

    // Сначала пузырёк доезжает до нуль-пункта, потом сохраняем и перерисовываем
    const toggle = (on, title, text, onClick, extra) => h('button', {
      class: `level-toggle ${extra || ''}`, type: 'button', role: 'switch', 'aria-checked': String(on),
      on: { click: (e) => {
        const btn = e.currentTarget;
        if (btn.classList.contains('flip')) return;
        btn.setAttribute('aria-checked', String(!on));
        btn.classList.add('flip');
        if (!on) ringBell();
        setTimeout(() => onClick(!on), reduceMotion() ? 0 : 420);
      } },
    },
    h('span', { class: 'level-vial', 'aria-hidden': 'true' }, h('span', { class: 'level-bubble' })),
    h('span', { class: 'level-text' }, h('b', null, title), h('span', null, text)));

    async function setRelogin(on) {
      haptic('select');
      if (state.mode === 'demo') { prefs.relogin = on; data.prefs = { ...prefs }; data.relogin = on; render(true); return; }
      let vaultToken;
      if (on) {
        const ok = await askConfirm('Сервер будет держать в памяти ваш зашифрованный пароль, пока функция включена, и сам войдёт в кабинет, если вуз завершит сессию. '
          + 'На диск ничего не пишется; выключение, «Выйти» или перезапуск сервера стирают его. Включить?');
        if (!ok) { render(true); return; }
        vaultToken = await DeviceVault.get();
        if (!vaultToken) { showAlert('Сначала включите автовход в профиле.'); render(true); return; }
      }
      const r = await api('/api/notify/relogin', { on, vault: vaultToken });
      if (r.ok) {
        prefs.relogin = Boolean(r.relogin);
        data.prefs = { ...prefs };
        Object.assign(data, { relogin: r.relogin, paused: r.paused });
        Prefs.save(prefs);
        haptic('success');
      } else { haptic('error'); showAlert(r.message || 'Не получилось изменить настройку.'); }
      render(true);
    }

    const watching = Boolean(data.watching);
    const canRelogin = Boolean(data.reloginAvailable) && (state.mode === 'demo' || DeviceVault.available());
    return [
      demoBanner(), head,
      h('section', { class: `plate watch-plate ${watching ? 'on' : ''}` },
        h('h2', { class: 'plate-title' }, 'Фоновое слежение', h('small', null, watching ? (data.paused ? 'на паузе' : 'включено') : 'выключено')),
        toggle(watching, 'Следить, пока приложение закрыто',
          watching
            ? (data.paused
              ? (data.relogin ? 'На паузе: сайт вуза сейчас не пускает. Пробуем войти снова каждые 5 минут.' : 'На паузе: сайт вуза завершил сессию. Продолжится само, когда вы снова откроете приложение.')
              : `Раз в 15 минут смотрим кабинет и пишем о новом. ${data.watchUntil ? `До ${fmtTs(data.watchUntil)}.` : 'Бессрочно — пока не выключите.'}`)
            : 'Без этого бот напишет только о том, что заметит, пока приложение открыто. Для слежения сервер держит в памяти ключ сессии вуза — не пароль, — пока вы не выключите.',
          setWatch, 'master'),
        watching && canRelogin && h('div', { class: 'toggles sep' },
          (DeviceVault.kind || state.mode === 'demo')
            ? toggle(Boolean(data.relogin), 'Входить заново самому',
              data.relogin
                ? 'Если вуз завершит сессию, сервер войдёт снова, и уведомления не прервутся. Ваш зашифрованный пароль лежит в памяти сервера, пока это включено.'
                : 'Сейчас, если вуз завершит сессию, слежение встанет на паузу до вашего входа. Включите — и сервер будет входить сам. Для этого он держит в памяти ваш зашифрованный пароль.',
              setRelogin)
            : h('p', { class: 'descr' }, 'Чтобы слежение не прерывалось, когда вуз завершает сессию, сначала включите автовход. ',
              h('button', { class: 'link', type: 'button', on: { click: () => { location.hash = '#/profile/autologin'; } } }, 'Включить автовход')))),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Что присылать'),
        h('div', { class: 'toggles' }, NOTIFY_KINDS.map(([key, title, text]) => toggle(prefs[key], title, text, (v) => setPref(key, v)))),
        h('div', { class: 'toggles sep' }, toggle(prefs.quiet, 'Тихо ночью', 'С 23:00 до 8:00 по Новосибирску сообщения приходят без звука.', (v) => setPref('quiet', v)))),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Как это выглядит'),
        tgPreview(bot),
        h('div', { class: 'actions' },
          state.mode === 'live' && h('button', { class: 'btn-line', type: 'button', on: { click: async (e) => {
            e.currentTarget.disabled = true;
            const r = await api('/api/notify/test');
            say(r.ok ? `Отправили пробное сообщение в чат с ${bot}.` : (r.message || 'Не получилось отправить.'), r.ok ? 'ok' : 'err');
            haptic(r.ok ? 'success' : 'error');
          } } }, 'Прислать пробное уведомление')),
        h('p', { class: 'form-status', role: 'status', ref: (x) => { statusEl = x; } })),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Честно о сообщениях'),
        h('ul', { class: 'plain' },
          h('li', null, 'Бот пишет только то, что включено на этой странице. Никакой рекламы и рассылок.'),
          h('li', null, `Бот может писать, только если вы запускали ${bot}. Это правило Telegram.`),
          h('li', null, 'Настройки — это просто галочки. Они хранятся в облаке Telegram у вас и в памяти нашего сервера, без личных данных.'),
          h('li', null, 'Кнопки под сообщениями открывают это приложение. Ссылок на сторонние сайты, кроме официального кабинета, там нет.'))),
    ];
  }

  const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Колокольчик на вкладке профиля качается, когда что-то включили
  function ringBell() {
    const icon = document.querySelector('.knob[data-id="profile"] .knob-icon svg');
    if (!icon) return;
    icon.classList.remove('ring'); void icon.getBoundingClientRect(); icon.classList.add('ring');
  }

  // Пример сообщения бота; появляется, когда до него долистали
  function tgPreview(bot) {
    const cls = fx('tg-preview');
    return h('div', {
      class: `tg-preview ${cls ? 'wait' : ''}`, 'aria-label': 'Пример уведомления в Telegram',
      ref: (n) => {
        if (!cls) return;
        if (!('IntersectionObserver' in window)) { n.classList.replace('wait', 'fx'); return; }
        const io = new IntersectionObserver((ents) => {
          if (ents.some((x) => x.isIntersecting)) { n.classList.replace('wait', 'fx'); haptic('light'); io.disconnect(); }
        }, { threshold: 0.4 });
        setTimeout(() => io.observe(n));
      },
    },
      h('div', { class: 'tg-from' }, bot),
      h('div', { class: 'tg-bubble' },
        h('p', null, '↩️ ', h('b', null, 'Работу вернули на доработку')),
        h('p', null, '«Уравнивание нивелирного хода IV класса»', h('br'), 'Лабораторная работа · Геодезия'),
        h('p', { class: 'tg-quote' }, '💬 В таблице превышений перепутаны знаки на станциях 4–6.')),
      h('div', { class: 'tg-buttons' },
        h('span', null, '✏️ Исправить и отправить'),
        h('span', null, 'Открыть работу'),
        h('span', null, '⚙️ Настроить уведомления')));
  }

  // --- О сервисе ---
  function screenAbout() {
    const bot = `@${state.cfg.bot || 'SgugitScheduleBot'}`;
    const li = (b, t) => h('li', null, h('b', null, b), h('span', null, t));
    return [
      h('section', { class: 'hello brand-hello' },
        h('div', { class: `brand-big ${fx('about-mark')}`, 'aria-hidden': 'true' },
          h('span', { class: 'orbit' }), h('img', { src: 'bot-avatar.jpg', alt: '', width: 112, height: 112 })),
        h('h1', null, bot),
        h('p', null, 'Бот присылает расписание, а здесь — всё остальное из кабинета: портфолио, аттестации, зачётка, справки и сообщения преподавателям.')),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Откуда данные'),
        h('p', { class: 'descr' }, 'Из официального кабинета, в момент просмотра. Все действия отправляем туда же. Если что-то расходится — прав официальный кабинет.')),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Наши правила'),
        h('ol', { class: 'steps' },
          li('Ничего не делаем без вас.', 'Каждая отправка — работа, заявка на справку, сообщение — только после подтверждения на экране.'),
          li('Отчитываемся о каждом действии.', 'После отправки бот присылает квитанцию: что, куда и когда ушло от вашего имени.'),
          li('Ничего не удаляем.', 'Удалить работу или заявку можно только в официальном кабинете — мы такой кнопки не делаем.'),
          li('Не храним пароль и данные.', 'Пароль не сохраняется на сервере; оценки, работы и личные данные не записываются.'),
          li('Не следим и не продаём.', 'Нет рекламы, счётчиков и аналитики. Данные не передаются третьим лицам.'))),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Кто это сделал'),
        h('p', { class: 'descr' }, `Студенческий проект. СГУГиТ его не делал и за него не отвечает.${state.cfg.sourceUrl ? ' Код открыт — любой может проверить, что сервис делает то, что написано.' : ''}`),
        h('div', { class: 'actions' },
          state.cfg.sourceUrl && h('button', { class: 'btn-line', type: 'button', on: { click: () => openExternal(state.cfg.sourceUrl) } }, 'Исходный код'),
          h('button', { class: 'btn-line', type: 'button', on: { click: () => { location.hash = '#/privacy'; } } }, 'Как защищены данные'),
          h('button', { class: 'btn-line', type: 'button', on: { click: () => openExternal('https://lko.sgugit.ru') } }, 'Официальный кабинет'))),
      h('button', { class: 'btn-line wide', type: 'button', on: { click: () => (history.length > 1 ? history.back() : (location.hash = '#/home')) } }, 'Назад'),
    ];
  }

    // Подпись к «Уведомлениям» в профиле: что сейчас со слежением
  function notifyMeta() {
    const n = section('notify');
    if (n.status !== 'ready') return 'Что присылает бот и когда';
    if (n.data.watching) return n.data.paused ? 'Слежение на паузе — продолжится при входе' : n.data.relogin ? 'Слежение включено, входит заново само' : 'Слежение включено';
    return 'Бот пишет, пока приложение открыто';
  }

  function requestsPlate() {
    const d = section('documents');
    const last = d.status === 'ready' ? d.data.history[0] : null;
    const row = (cls, title, meta, onClick) => h('li', null, h('button', { class: 'order-row', type: 'button', on: { click: onClick } },
      h('span', { class: cls, 'aria-hidden': 'true' }),
      h('span', { class: 'work-main' }, h('span', { class: 'work-title' }, title), meta && h('span', { class: 'work-meta' }, meta)),
      h('span', { class: 'order-go', 'aria-hidden': 'true' }, '›')));
    return h('section', { class: 'plate' },
      h('h2', { class: 'plate-title' }, 'Сервисы'),
      h('ul', { class: 'orders' },
        row('order-ico', 'Справки', last ? `Последняя: ${last.type.toLowerCase()} — ${last.status.toLowerCase()}` : 'Заказать и посмотреть заявки', () => { location.hash = '#/requests'; }),
        row('order-ico msg', 'Написать преподавателю', 'Через официальный кабинет', () => { msgDraft = null; location.hash = '#/requests/message'; }),
        row('order-ico bell', 'Уведомления', notifyMeta(), () => { location.hash = '#/notify'; })));
  }

  function screenProfile() {
    const p = section('profile');
    const out = [demoBanner(), h('section', { class: 'hello' }, h('h1', null, 'Профиль'))];
    if (p.status === 'ready') {
      const s = p.data;
      const rows = [
        ['Группа', s.group, true], ['Курс', s.course && String(s.course), true], ['Зачётная книжка', s.recordBook, true],
        ['Институт', s.institute], ['Направление', s.direction], ['Профиль', s.profile], ['Уровень', s.level],
        ['Форма обучения', s.form], ['Основа обучения', s.basis], ['Почта', s.email],
        ['Библиотека', s.libraryDebt ? 'есть задолженность по литературе' : null],
      ].filter(([, v]) => v);
      out.push(
        h('section', { class: 'plate' },
          h('div', { class: 'person' },
            h('div', { class: 'person-mark', 'aria-hidden': 'true' }, (s.lastName || ' ')[0] + (s.firstName || ' ')[0]),
            h('div', null,
              h('div', { class: 'person-name' }, `${s.lastName || ''} ${s.firstName || ''}`.trim()),
              h('div', { class: 'person-sub' }, s.middleName || '')))),
        requestsPlate(),
        h('section', { class: 'plate' },
          h('h2', { class: 'plate-title' }, 'Полевой журнал', h('small', null, 'данные студента')),
          h('table', { class: 'fieldbook' }, h('tbody', null, rows.map(([k, v, tech]) =>
            h('tr', null, h('th', { scope: 'row' }, k), h('td', { class: tech ? 'tech' : null }, v)))))));
    } else {
      out.push(sectionState(p, 'Данные студента'));
    }
    out.push(sessionPlate());
    return out;
  }

  // Сессия и выход
  function sessionPlate() {
    let status = null;
    const setStatus = (t, cls) => { status.textContent = t; status.className = `form-status ${cls || ''}`; };
    const live = state.mode === 'live';
    return h('section', { class: 'plate' },
      h('h2', { class: 'plate-title' }, 'Сессия и безопасность'),
      h('table', { class: 'fieldbook' }, h('tbody', null,
        h('tr', null, h('th', { scope: 'row' }, 'Режим'), h('td', null, live ? 'Вход в кабинет СГУГиТ' : 'Демо, без входа')),
        live && state.expiresAt && h('tr', null, h('th', { scope: 'row' }, 'Сессия активна до'), h('td', { class: 'tech' }, fmtTime(state.expiresAt))),
        h('tr', null, h('th', { scope: 'row' }, 'Автовход'), h('td', null, DeviceVault.kind ? `Включён: ${DeviceVault.label()}` : 'Выключен')),
        h('tr', null, h('th', { scope: 'row' }, 'Пароль'), h('td', null, !DeviceVault.kind ? 'Не хранится нигде'
          : section('notify').data && section('notify').data.relogin ? 'На телефоне и в памяти сервера (вход заново), зашифрован' : 'Только на телефоне, зашифрован')))),
      h('div', { class: 'actions' },
        h('button', { class: 'btn-line', type: 'button', on: { click: () => { location.hash = '#/about'; } } }, 'О сервисе'),
        live && !DeviceVault.kind && state.cfg.remember && DeviceVault.available() && h('button', {
          class: 'btn-staff', type: 'button', on: { click: () => { location.hash = '#/profile/autologin'; } },
        }, h('span', null, 'Включить автовход')),
        DeviceVault.kind && h('button', {
          class: 'btn-line', type: 'button',
          on: { click: async () => {
            await DeviceVault.remove();
            // без конверта на телефоне вход заново тоже не нужен
            if (live) await api('/api/notify/relogin', { on: false });
            if (Prefs.value && Prefs.value.relogin) Prefs.save({ ...Prefs.value, relogin: false });
            delete state.sections.notify;
            haptic('success');
            render(true);
          } },
        }, 'Отключить автовход'),
        h('button', { class: 'btn-line', type: 'button', on: { click: () => { location.hash = '#/privacy'; } } }, 'Как защищены данные'),
        h('button', { class: 'btn-danger', type: 'button', on: { click: logout } }, live ? 'Выйти и удалить сессию' : 'Выйти из демо')),
      h('p', { class: 'form-status', ref: (n) => { status = n; } }));
  }

  // --- Конфиденциальность ---
  function screenPrivacy() {
    const idle = state.cfg.sessionIdleMin, max = Math.round(state.cfg.sessionMaxMin / 60);
    const item = (title, text) => h('li', null, h('b', null, title), h('span', null, text));
    return [
      h('section', { class: 'hello' }, h('h1', null, 'Как защищены данные'),
        h('p', null, 'Коротко: пароль мы не храним, данные кабинета не сохраняем, сессию можно удалить одной кнопкой.')),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Что происходит при входе'),
        h('ol', { class: 'steps' },
          item('Пароль уходит по защищённому соединению.', 'С телефона на наш сервер по HTTPS, а оттуда сразу на auth.sgugit.ru — тот же адрес, куда его отправляет официальная страница входа.'),
          item('Пароль не сохраняется на сервере.', 'Его нет ни в базе (базы у сервиса нет), ни в журналах. После проверки он стирается из памяти сервера. Без автовхода его нет и на телефоне.'),
          item('Остаётся только ключ сессии вуза.', `Он хранится в оперативной памяти сервера в зашифрованном виде и удаляется через ${idle} мин без действий, максимум через ${max} ч, по кнопке «Выйти» или при перезапуске сервера.`),
          item('Бот сообщает о каждом входе.', 'Если в кабинет вошли не вы, вы сразу увидите это в чате с ботом.'))),
      state.cfg.remember && h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Автовход («Запомнить меня»)'),
        h('ul', { class: 'plain' },
          h('li', null, 'Включается только по вашей галочке при входе.'),
          h('li', null, 'Логин и пароль шифруются на сервере и отдаются телефону. Хранятся только на телефоне — в защищённом хранилище Telegram (Keychain на iPhone, Keystore на Android).'),
          h('li', null, 'Ключ расшифровки есть только у сервера, а сам зашифрованный пароль сервер не хранит. Ни телефон, ни сервер по отдельности прочитать пароль не могут.'),
          h('li', null, 'Сохранённые данные привязаны к вашему аккаунту Telegram: на чужом аккаунте они бесполезны.'),
          h('li', null, `Через ${state.cfg.vaultMaxDays} дней автовход отключается сам, пароль нужно ввести заново.`),
          h('li', null, 'Отключить: «Профиль» → «Отключить автовход» или «Выйти». Если смените пароль в кабинете, автовход тоже перестанет работать.'))),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Уведомления и фоновое слежение'),
        h('ul', { class: 'plain' },
          h('li', null, 'Что присылать, решаете вы — во вкладке «Уведомления». Настройки — просто галочки, без личных данных.'),
          h('li', null, 'Фоновое слежение включается только переключателем. Пока оно включено, сервер держит в оперативной памяти сессию кабинета вуза — ключ доступа, а не пароль. Он зашифрован и не пишется на диск.'),
          h('li', null, 'Раз в 15 минут сервер смотрит только включённые разделы (работы, оценки, аттестации, справки) и запоминает короткие отметки «что уже видели» — без названий и текстов.'),
          h('li', null, 'Каждые 5 минут сервер делает короткий запрос к кабинету, чтобы сессия вуза не засыпала.'),
          h('li', null, 'Слежение работает, пока вы его не выключите или не выйдете. Если вуз всё же завершил сессию — ключ стирается, и слежение ждёт, пока вы снова откроете приложение.'),
          h('li', null, 'Исключение — переключатель «Входить заново самому» (по умолчанию выключен, нужен автовход). Пока он включён, в памяти сервера лежит ваш зашифрованный пароль — тот же конверт, что на телефоне, — и сервер сам входит в кабинет, когда вуз закрыл сессию. На диск он не пишется; выключение, «Отключить автовход», «Выйти» или перезапуск сервера его стирают.'))),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Действия от вашего имени'),
        h('ul', { class: 'plain' },
          h('li', null, 'Отправка работы, заявка на справку и сообщение преподавателю уходят в официальный кабинет только после подтверждения на экране.'),
          h('li', null, 'После каждой отправки бот присылает квитанцию. Текст сообщений преподавателю в квитанцию не попадает — только кому и тема.'),
          h('li', null, 'Удалять что-либо в кабинете сервис не умеет — сознательно.'))),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Что мы не делаем'),
        h('ul', { class: 'plain' },
          h('li', null, 'Не храним оценки, работы и личные данные: они загружаются с сайта вуза, пока вы смотрите кабинет.'),
          h('li', null, 'Не храним ваши файлы: при загрузке работа проходит через память сервера прямо в кабинет вуза, при скачивании — обратно к вам.'),
          h('li', null, 'Не подключаем счётчики, рекламу и аналитику. Шрифты и скрипты лежат на нашем сервере; внешний только SDK Telegram.'),
          h('li', null, 'Не передаём данные третьим лицам и не используем их для чего-либо, кроме показа вам.'),
          h('li', null, 'Не пускаем чужих: каждый запрос подписан Telegram, и сессия привязана к вашему аккаунту.'))),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Если хотите перестраховаться'),
        h('ul', { class: 'plain' },
          h('li', null, 'Нажмите «Выйти и удалить сессию», когда закончили.'),
          h('li', null, 'Смените пароль в официальном кабинете — после этого старая сессия у нас станет недействительной.'),
          state.cfg.sourceUrl && h('li', null, 'Проверьте исходный код: ',
            h('a', { href: state.cfg.sourceUrl, on: { click: (e) => { e.preventDefault(); openExternal(state.cfg.sourceUrl); } } }, 'открытый репозиторий'), '.'))),
      h('button', { class: 'btn-line wide', type: 'button', on: { click: () => history.length > 1 ? history.back() : (location.hash = '#/home') } }, 'Назад'),
    ];
  }

  // --- Вход ---
  let loginNotice = '';

  function showLogin(notice) {
    loginNotice = notice || '';
    state.mode = null;
    if (location.hash !== '#/login') location.hash = '#/login';
    else render(false);
  }

  function screenLogin(opts = {}) {
    const enabling = Boolean(opts.enable); // из профиля: войти ещё раз, чтобы включить автовход
    let loginInput, passInput, status, submit, eye, form;
    const idle = state.cfg.sessionIdleMin;

    const setStatus = (text, cls) => { status.textContent = text; status.className = `form-status ${cls || ''}`; };

    async function onSubmit(e) {
      e.preventDefault();
      const login = loginInput.value.trim();
      const password = passInput.value;
      if (login.length < 4 || password.length < 4) { setStatus('Введите логин и пароль от кабинета СГУГиТ.', 'err'); haptic('error'); return; }
      submit.disabled = true;
      submit.classList.add('busy');
      setStatus('Проверяем на сайте вуза…', '');
      const wantRemember = canRemember && (enabling || rememberOn);
      const r = await api('/api/login', { login, password, remember: wantRemember, prefs: Prefs.value || undefined });
      passInput.value = ''; // не держим пароль в поле дольше, чем нужно
      submit.disabled = false;
      submit.classList.remove('busy');
      if (!r.ok) {
        setStatus(r.message || 'Не удалось войти. Попробуйте ещё раз.', 'err');
        haptic('error');
        form.classList.remove('shake'); void form.offsetWidth; form.classList.add('shake');
        passInput.focus();
        return;
      }
      haptic('success');
      // короткая анимация и переход в кабинет
      form.classList.add('locked');
      form.append(h('div', { class: 'lock', 'aria-hidden': 'true' }));
      await new Promise((ok) => setTimeout(ok, window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 520));
      applyLogin(r);
      loginNotice = '';
      if (r.vault) {
        const kind = await DeviceVault.set(r.vault);
        if (!kind && tg && tg.showAlert) tg.showAlert('Вход выполнен, но телефон не дал сохранить автовход. В следующий раз введите пароль снова.');
      } else if (!wantRemember) {
        await DeviceVault.remove();
      }
      // Пришли по кнопке из бота (например, «Исправить») — после входа открываем именно этот экран
      const target = enabling ? '#/profile' : /^#\/[\w/]+$/.test(location.hash) && location.hash !== '#/login' ? location.hash : '#/home';
      go(target);
    }

    // «Запомнить меня» доступен, если сервер умеет автовход и телефон даёт хранилище
    const canRemember = Boolean(state.cfg.remember) && DeviceVault.available();
    let rememberOn = true;
    const toggle = !enabling && canRemember && h('button', {
      class: 'level-toggle', type: 'button', role: 'switch', 'aria-checked': 'true',
      on: { click: (e) => {
        rememberOn = !rememberOn;
        e.currentTarget.setAttribute('aria-checked', String(rememberOn));
        haptic('select');
      } },
    },
    h('span', { class: 'level-vial', 'aria-hidden': 'true' }, h('span', { class: 'level-bubble' })),
    h('span', { class: 'level-text' },
      h('b', null, 'Запомнить меня на этом телефоне'),
      h('span', null, `Дальше вход без пароля, ${state.cfg.vaultMaxDays} дней. Пароль хранится зашифрованным только на телефоне, ключ — на сервере.`)));

    return [
      h('section', { class: 'hello' },
        h('h1', null, enabling ? 'Включить автовход' : 'Вход в кабинет'),
        h('p', null, enabling
          ? `Введите пароль ещё раз. Дальше приложение будет входить само при каждом открытии, ${state.cfg.vaultMaxDays} дней.`
          : 'Логин и пароль те же, что на auth.sgugit.ru.')),
      enabling && !canRemember && h('div', { class: 'notice' }, 'На этом устройстве Telegram не даёт защищённого хранилища, поэтому автовход недоступен.'),
      loginNotice && h('div', { class: 'notice' }, loginNotice),
      h('form', { class: 'plate login', autocomplete: 'on', novalidate: true, on: { submit: onSubmit }, ref: (n) => { form = n; } },
        h('label', { class: 'field' },
          h('span', null, 'Логин или почта'),
          h('input', { type: 'text', name: 'username', autocomplete: 'username', autocapitalize: 'none', spellcheck: 'false', inputmode: 'email', maxlength: '128', required: true, ref: (n) => { loginInput = n; } })),
        h('label', { class: 'field' },
          h('span', null, 'Пароль'),
          h('div', { class: 'field-row' },
            h('input', { type: 'password', name: 'password', autocomplete: 'current-password', maxlength: '256', required: true, ref: (n) => { passInput = n; } }),
            h('button', {
              class: 'eye', type: 'button', 'aria-label': 'Показать пароль', 'aria-pressed': 'false', ref: (n) => { eye = n; },
              on: { click: () => {
                const show = passInput.type === 'password';
                passInput.type = show ? 'text' : 'password';
                eye.setAttribute('aria-pressed', String(show));
                eye.setAttribute('aria-label', show ? 'Скрыть пароль' : 'Показать пароль');
              } },
            }, h('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, h('circle', { cx: 12, cy: 12, r: 8 }), h('path', { d: 'M12 4v16M4 12h16' }))))),
        toggle,
        h('button', { class: 'btn-staff', type: 'submit', ref: (n) => { submit = n; } }, h('span', null, enabling ? 'Включить автовход' : 'Войти')),
        h('p', { class: 'form-status', role: 'status', ref: (n) => { status = n; } })),
      h('section', { class: 'plate' },
        h('h2', { class: 'plate-title' }, 'Что будет с паролем'),
        h('ol', { class: 'steps' },
          h('li', null, h('b', null, 'Уходит на сайт вуза по HTTPS.'), h('span', null, 'Через наш сервер на auth.sgugit.ru — туда же, куда его отправляет официальная страница.')),
          h('li', null, h('b', null, 'На сервере не сохраняется.'), h('span', null, canRemember
            ? 'Ни в базе, ни в журналах. С автовходом — только зашифрованным на вашем телефоне.'
            : 'Ни в базе, ни в журналах, ни на телефоне.')),
          h('li', null, h('b', null, 'Сессия живёт недолго.'), h('span', null, `Удаляется через ${idle} мин без действий или по кнопке «Выйти».`)),
          h('li', null, h('b', null, 'Бот сообщит о входе.'), h('span', null, 'Если входили не вы, вы сразу узнаете.'))),
        h('div', { class: 'actions' },
          h('button', { class: 'btn-line', type: 'button', on: { click: () => { location.hash = '#/privacy'; } } }, 'Подробнее о защите'),
          state.cfg.sourceUrl && h('button', { class: 'btn-line', type: 'button', on: { click: () => openExternal(state.cfg.sourceUrl) } }, 'Исходный код'),
          h('button', { class: 'btn-line', type: 'button', on: { click: () => openExternal('https://auth.sgugit.ru/auth') } }, 'Официальный кабинет'))),
      !enabling && h('button', { class: 'btn-quiet', type: 'button', on: { click: enterDemo } }, 'Посмотреть демо без входа'),
    ];
  }

  function screenNoTelegram() {
    return [
      h('section', { class: 'hello' },
        h('h1', null, 'Откройте через Telegram'),
        h('p', null, 'Кабинет работает только внутри бота: так сервер знает, что запрос пришёл именно от вас.')),
      h('section', { class: 'plate' },
        h('p', null, 'Найдите бота в Telegram и нажмите кнопку «Кабинет» в меню. Без Telegram можно посмотреть демо на вымышленных данных.'),
        h('div', { class: 'actions' }, h('button', { class: 'btn-line', type: 'button', on: { click: enterDemo } }, 'Посмотреть демо'))),
    ];
  }

  function enterDemo() {
    state.mode = 'demo';
    state.session = null;
    state.sections = {};
    haptic('light');
    go('#/home');
  }

  // Переход по адресу. Если адрес тот же (например, вход открылся поверх #/home),
  // события hashchange не будет — перерисовываем сами, иначе экран «застывает».
  function go(hash) {
    if (location.hash === hash) render(false);
    else location.hash = hash;
  }

  async function logout() {
    haptic('medium');
    const hadSession = Boolean(state.session);
    if (hadSession) await api('/api/logout');
    // Выход = полный выход: автовход тоже забываем
    const hadVault = Boolean(DeviceVault.kind);
    await DeviceVault.remove();
    state.mode = null; state.session = null; state.sections = {}; state.expiresAt = 0;
    dropSession();
    showLogin(hadSession
      ? `Вы вышли. Сессия на сервере удалена${hadVault ? ', автовход на телефоне отключён' : ''}.`
      : 'Вы вышли из демо.');
  }

  // --- Навигация ---
  const ICONS = {
    home: 'M12 3v3M8 6h8l-1 6H9zM12 12v3M6 21l6-6 6 6M12 15v6',
    portfolio: 'M3 7h7l2 2h9v11H3zM3 11h18M9 15h6',
    study: 'M8 3h8v18H8zM8 7h4M8 11h4M8 15h4M8 19h4',
    requests: 'M6 3h9l3 3v15H6zM9 9h6M9 13h6M9 17h3',
    notify: 'M12 3a6 6 0 0 0-6 6v4l-2 3h16l-2-3V9a6 6 0 0 0-6-6zM10 19a2 2 0 0 0 4 0',
    profile: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 21a7.5 7.5 0 0 1 15 0',
  };
  const TABS = [
    { id: 'home', label: 'Сегодня', screen: screenHome },
    { id: 'portfolio', label: 'Портфолио', screen: screenPortfolio },
    { id: 'study', label: 'Учёба', screen: () => screenStudy('att') },
    { id: 'profile', label: 'Профиль', screen: screenProfile },
  ];
  const turns = {};

  function routeId() { return location.hash.replace('#/', '') || 'home'; }

  function buildKnobs() {
    const nav = $('knobs');
    nav.replaceChildren(...TABS.map((r, k) => {
      turns[r.id] = 0;
      return h('button', {
        class: 'knob', type: 'button', 'data-id': r.id, style: vars({ k }),
        on: { click: (e) => {
          turns[r.id] += 90; // винт проворачивается на четверть оборота
          e.currentTarget.style.setProperty('--turn', `${turns[r.id]}deg`);
          // три щелчка за поворот
          haptic('light');
          setTimeout(() => haptic('select'), 110);
          setTimeout(() => haptic('select'), 220);
          if (routeId() !== r.id) location.hash = `#/${r.id}`;
        } },
      },
      h('span', { class: 'knob-body' },
        h('span', { class: 'knob-cap' }),
        h('span', { class: 'knob-icon' }, h('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, h('path', { d: ICONS[r.id] })))),
      h('span', { class: 'knob-floor', 'aria-hidden': 'true' }, String(k + 1)),
      h('span', { class: 'knob-label' }, r.label));
    }));
  }

  function resolveScreen() {
    const id = routeId();
    if (id === 'privacy') return { id, screen: screenPrivacy, nav: Boolean(state.mode) };
    if (id === 'about' && !state.mode) return { id, screen: screenAbout, nav: false };
    if (!state.mode) {
      if (!inTelegram && !state.cfg.outsideTelegram) return { id: 'notg', screen: screenNoTelegram, nav: false };
      return { id: 'login', screen: screenLogin, nav: false };
    }
    // Портфолио: #/portfolio/new, #/portfolio/<id>, #/portfolio/<id>/fix
    const pm = id.match(/^portfolio\/(new|\d+)(?:\/(fix))?$/);
    if (pm) {
      const screen = pm[1] === 'new' ? () => screenWorkForm('new') : pm[2] ? () => screenWorkForm('fix', pm[1]) : () => screenWork(pm[1]);
      return { id: 'portfolio', screen, nav: true, sub: true };
    }
    if (id === 'study/book' || id === 'grades') return { id: 'study', screen: () => screenStudy('book'), nav: true };
    // Справки и сообщения живут в профиле (кнопка с группой в шапке)
    const cm = id.match(/^requests\/cert\/(\w+)$/);
    if (cm) return { id: 'profile', screen: () => screenCertForm(cm[1]), nav: true, sub: true };
    if (id === 'requests/message') return { id: 'profile', screen: screenMessage, nav: true, sub: true };
    if (id === 'requests') return { id: 'profile', screen: screenRequests, nav: true, sub: true };
    if (id === 'notify') return { id: 'profile', screen: screenNotify, nav: true, sub: true };
    if (id === 'profile/autologin') return { id: 'profile', screen: () => screenLogin({ enable: true }), nav: true, sub: true };
    if (id === 'about') return { id: 'about', screen: screenAbout, nav: true, sub: true };
    const tab = TABS.find((t) => t.id === id) || TABS[0];
    return { id: tab.id, screen: tab.screen, nav: true };
  }

  function render(stay) {
    const r = resolveScreen();
    const view = $('view');
    if (!stay) fxSeen.clear();
    // На ПК главные экраны — в две колонки, формы и подробности — в одну
    view.dataset.layout = r.sub || ['login', 'notg', 'privacy'].includes(r.id) ? 'flow' : 'grid';
    view.dataset.screen = r.id;

    const fl = r.nav ? TABS.findIndex((t) => t.id === r.id) : (r.id === 'login' || r.id === 'notg' ? 0 : -1);
    let dir = 0;
    if (fl >= 0) { dir = Plan.go(fl); setFloorBadge(fl, dir); }

    view.replaceChildren(...r.screen().filter(Boolean));
    if (!stay) window.scrollTo(0, 0);
    Plan.update(view, stay, stay ? 0 : dir);

    const nav = $('knobs');
    if (nav.hidden && r.nav) { nav.classList.add('boot'); setTimeout(() => nav.classList.remove('boot'), 1600); }
    nav.hidden = !r.nav;
    document.body.classList.toggle('no-nav', !r.nav);
    document.querySelectorAll('.knob').forEach((k) => {
      if (k.dataset.id === r.id) k.setAttribute('aria-current', 'page'); else k.removeAttribute('aria-current');
    });

    // Чип в шапке: группа студента, ведёт в профиль
    const prof = state.mode ? section('profile') : null;
    const chip = $('group-chip');
    chip.hidden = !state.mode;
    if (!chip.hidden) {
      const label = prof && prof.status === 'ready' && prof.data.group ? prof.data.group : 'Профиль';
      chip.textContent = label;
      chip.setAttribute('aria-label', `Профиль${label !== 'Профиль' ? `, группа ${label}` : ''}`);
      if (r.id === 'profile') chip.setAttribute('aria-current', 'page'); else chip.removeAttribute('aria-current');
    }
    updateBackButton(r);
  }
  function updateBackButton(r) {
    if (!tg || !tg.BackButton) return;
    if (r.id === 'privacy' || r.id === 'about' || r.sub) tg.BackButton.show(); else tg.BackButton.hide();
  }

  // --- Тема и старт ---
  function applyTheme() {
    // тема всегда тёмная, светлую тему Telegram не повторяем
    document.documentElement.dataset.theme = 'dark';
    if (!tg) return;
    const css = getComputedStyle(document.documentElement);
    try {
      tg.setHeaderColor(css.getPropertyValue('--paper').trim());
      tg.setBackgroundColor(css.getPropertyValue('--paper').trim());
      tg.setBottomBarColor && tg.setBottomBarColor(css.getPropertyValue('--enamel-2').trim());
    } catch (_) {}
  }

  // --- План этажа ---
  // Вкладка — этаж, блок на экране — помещение. Стены рисуются в промежутках между
  // блоками, поэтому на текст не попадают. Блоки и их стены появляются по мере прокрутки.
  const Plan = (() => {
    const NS = 'http://www.w3.org/2000/svg';
    const DOOR_X = 22, DOOR_W = 26; // как вырез в рамке .plate::before
    let svg = null, floor = -1, queued = false, sig = '', io = null;
    let walls = new WeakMap(); // блок верхнего уровня → его стены

    const offsetIn = (node, root) => {
      let x = 0, y = 0, n = node;
      while (n && n !== root) { x += n.offsetLeft; y += n.offsetTop; n = n.offsetParent; }
      return n === root ? { x, y } : null;
    };
    const topLevel = (n, view) => { while (n && n.parentElement !== view) n = n.parentElement; return n; };
    const svgPath = (d, cls) => {
      const p = document.createElementNS(NS, 'path');
      p.setAttribute('d', d); p.setAttribute('class', cls); p.setAttribute('pathLength', '1');
      return p;
    };

    function draw() {
      const shell = svg.parentElement, view = $('view');
      const vo = offsetIn(view, shell);
      const rooms = [...view.querySelectorAll(':scope > .plate, :scope > .gauges > .plate')]
        .map((n) => ({ n, o: offsetIn(n, shell) }))
        .filter(({ n, o }) => o && n.offsetWidth > 40 && n.offsetHeight > 30);
      if (!vo || !rooms.length) { svg.replaceChildren(); svg.setAttribute('height', 0); sig = ''; return; }

      const t = parseFloat(getComputedStyle(view).getPropertyValue('--wall-half')) || 7;
      const W = shell.offsetWidth;
      // Высота — по низу здания, а не по прокрутке: иначе слой сам растягивал бы страницу
      const H = vo.y + view.offsetHeight + t + 8;
      const s = `${W}|${rooms.map(({ n, o }) => `${o.x},${o.y},${n.offsetWidth},${n.offsetHeight}`).join(';')}`;
      if (s === sig) return;
      sig = s;

      svg.setAttribute('width', W); svg.setAttribute('height', H); svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
      const g = document.createElementNS(NS, 'g');
      const outer = vo.x - t - 6, top = vo.y - t - 6;
      const o = svgPath(`M${outer} ${top}h${view.offsetWidth + 2 * (t + 6)}v${view.offsetHeight + 2 * (t + 6)}h${-(view.offsetWidth + 2 * (t + 6))}Z`, 'pl-outer');
      g.appendChild(o);
      walls = new WeakMap();
      for (const { n, o: p } of rooms) {
        const w = n.offsetWidth, hgt = n.offsetHeight;
        const x0 = p.x - t, y0 = p.y - t, x1 = p.x + w + t, y1 = p.y + hgt + t;
        const d0 = p.x + DOOR_X, d1 = d0 + DOOR_W;
        const band = svgPath(`M${x0} ${y0}H${d0}V${p.y}H${x0}Z M${d1} ${y0}H${x1}V${p.y}H${d1}Z `
          + `M${x0} ${p.y + hgt}H${x1}V${y1}H${x0}Z M${x0} ${p.y}H${p.x}V${p.y + hgt}H${x0}Z M${p.x + w} ${p.y}H${x1}V${p.y + hgt}H${p.x + w}Z`, 'pl-band');
        const line = svgPath(`M${d1} ${y0}H${x1}V${y1}H${x0}V${y0}H${d0}M${d0} ${y0}V${p.y}M${d1} ${y0}V${p.y}`, 'pl-wall');
        const owner = topLevel(n, view);
        if (owner && owner.classList.contains('in')) { band.classList.add('in'); line.classList.add('in'); }
        if (owner) walls.set(owner, [...(walls.get(owner) || []), band, line]);
        g.append(band, line);
      }
      svg.replaceChildren(g);
    }

    function schedule() {
      if (queued || !svg) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; draw(); });
    }

    // Блоки проявляются, когда до них долистали; вместе с ними возводятся их стены
    function reveal(view, dir, instant) {
      if (io) io.disconnect();
      // верхние блоки и строки длинных списков (работы, журнал)
      const items = [...view.children, ...view.querySelectorAll('.works > li, .att > li')];
      const show = (n) => {
        n.classList.add('in');
        for (const p of walls.get(n) || []) p.classList.add('in');
      };
      items.forEach((n, k) => {
        n.classList.add('reveal');
        if (dir) n.classList.add(dir > 0 ? 'from-up' : 'from-down');
        if (n.parentElement === view) n.style.setProperty('--k', String(Math.min(k, 6)));
      });
      // При перерисовке (догрузились данные) видимое показываем сразу, без повторной анимации
      const rest = items.filter((n) => {
        if (!instant || n.getBoundingClientRect().top > window.innerHeight) return true;
        n.classList.add('now'); show(n); return false;
      });
      if (!('IntersectionObserver' in window)) { rest.forEach(show); return; }
      io = new IntersectionObserver((entries) => {
        for (const e of entries) if (e.isIntersecting) { show(e.target); io.unobserve(e.target); }
      }, { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });
      rest.forEach((n) => io.observe(n));
    }

    return {
      init() {
        svg = $('blueprint');
        if (!svg) return;
        window.addEventListener('resize', schedule);
        if ('ResizeObserver' in window) new ResizeObserver(schedule).observe($('view'));
        document.addEventListener('toggle', schedule, true); // строки журнала раскрываются
      },
      /** Переход на этаж f. Возвращает направление: 1 — вверх, -1 — вниз, 0 — тот же этаж. */
      go(f) {
        const dir = floor < 0 ? 0 : Math.sign(f - floor);
        floor = f;
        return dir;
      },
      /** Новый экран: блоки появляются при прокрутке. stay — перерисовка без анимации. */
      update(view, stay, dir) {
        reveal(view, dir, stay);
        sig = '';
        schedule();
      },
    };
  })();

  // Табло лифта в шапке: номер этажа и стрелка движения
  function setFloorBadge(fl, dir) {
    const b = $('floor');
    if (!b) return;
    b.hidden = !state.mode;
    const num = b.querySelector('b'), arr = b.querySelector('i');
    arr.textContent = dir > 0 ? '▲' : dir < 0 ? '▼' : '';
    b.classList.toggle('moving', Boolean(dir));
    b.setAttribute('aria-label', `Этаж ${fl + 1}`);
    if (num.textContent !== String(fl + 1)) {
      num.classList.remove('flip'); void num.offsetWidth; num.classList.add('flip');
      num.textContent = String(fl + 1);
    }
    clearTimeout(setFloorBadge.t);
    setFloorBadge.t = setTimeout(() => { b.classList.remove('moving'); arr.textContent = ''; }, 900);
  }

  function renderDisclaimer() {
    const d = A.meta.disclaimer;
    $('disclaimer').replaceChildren(
      h('p', null, h('strong', null, 'Неофициальный сервис. '), d[0].replace(/^(Это н|Н)еофициальный сервис\.\s*/, '')),
      ...d.slice(1).map((t) => h('p', null, t)),
      h('p', null, h('a', { href: '#/about' }, 'О сервисе'), ' · ', h('a', { href: '#/privacy' }, 'Как защищены данные')));
  }

  // Экран согласия при первом входе. Пока не нажали «Принимаю», дальше не идём.
  function askConsent() {
    return new Promise((resolve) => {
      const more = h('ul', { class: 'plain', hidden: true },
        h('li', null, 'Кто обрабатывает: администрация бота. Связаться — через «Поддержку» в боте.'),
        h('li', null, 'Логин и пароль кабинета вуза используются только для входа и не сохраняются на сервере.'),
        h('li', null, 'Данные кабинета (оценки, работы, справки) загружаются с сайта вуза, пока вы их смотрите, и не записываются.'),
        h('li', null, 'Сервер держит в памяти только зашифрованный ключ сессии и удаляет его при выходе или по таймеру.'),
        h('li', null, 'В облаке Telegram хранятся галочки уведомлений и эта отметка о согласии — ничего личного.'),
        h('li', null, 'Данные не передаются третьим лицам. Отозвать согласие — кнопкой «Выйти» и удалением данных в боте.'));
      const moreBtn = h('button', { class: 'btn-line', type: 'button', on: { click: () => { more.hidden = !more.hidden; moreBtn.textContent = more.hidden ? 'Подробнее' : 'Свернуть'; } } }, 'Подробнее');
      $('view').replaceChildren(
        h('section', { class: 'hello' }, h('h1', null, 'Прежде чем начать'),
          h('p', null, 'Чтобы показать ваш личный кабинет, приложение передаёт логин и пароль на сайт вуза и временно держит сессию входа. Ничего не сохраняем и никому не передаём.')),
        h('section', { class: 'plate' }, more,
          h('p', null, 'Нажимая «Принимаю», вы соглашаетесь на обработку этих данных.'),
          h('button', { class: 'btn-staff', type: 'button', on: { click: () => { Consent.save(); haptic('light'); resolve(); } } }, h('span', null, 'Принимаю')),
          moreBtn));
    });
  }

  async function boot() {
    if (tg) {
      tg.ready();
      tg.expand();
      try { tg.disableVerticalSwipes && tg.disableVerticalSwipes(); } catch (_) {}
      tg.onEvent && tg.onEvent('themeChanged', applyTheme);
      tg.BackButton && tg.BackButton.onClick(() => history.back());
    }
    applyTheme();
    Plan.init();
    renderDisclaimer();
    buildKnobs();
    // шапка с фоном после прокрутки
    const onScroll = () => document.body.classList.toggle('scrolled', window.scrollY > 8);
    window.addEventListener('scroll', onScroll, { passive: true });
    $('group-chip').addEventListener('click', () => { haptic('light'); if (routeId() !== 'profile') location.hash = '#/profile'; });
    $('brand').addEventListener('click', (e) => {
      const av = e.currentTarget.querySelector('.avatar');
      av.classList.remove('wave'); void av.getBoundingClientRect(); av.classList.add('wave');
      haptic('light');
      if (routeId() !== 'about') location.hash = '#/about';
    });

    // Кнопка из уведомления бота: приложение открыто по ссылке ?go=<экран>.
    // Принимаем только известные экраны, параметр сразу убираем из адреса.
    const go0 = new URLSearchParams(location.search).get('go');
    if (go0 && /^(home|portfolio|portfolio\/\d{1,9}|portfolio\/\d{1,9}\/fix|study|study\/book|requests|notify|profile|privacy)$/.test(go0)) {
      try { history.replaceState(null, '', location.pathname + `#/${go0}`); } catch (_) { location.hash = `#/${go0}`; }
    }
    await Prefs.load();
    // вне Telegram кабинет не открывается и данные не обрабатываются — спрашивать незачем
    if (inTelegram && !(await Consent.load())) await askConsent();

    try {
      const r = await fetch('/api/config', { cache: 'no-store', credentials: 'omit' });
      if (r.ok) Object.assign(state.cfg, await r.json());
    } catch (_) {}

    // Восстанавливаем сессию после перезагрузки страницы (пока Telegram не закрыл приложение)
    const saved = loadSession();
    if (saved && saved.s) {
      state.session = saved.s;
      const r = await api('/api/session');
      if (r.ok) { state.mode = r.demo ? 'demo' : 'live'; state.expiresAt = r.expiresAt; syncNotify(); } else { state.session = null; dropSession(); }
    }

    // Нет сессии — пробуем автовход по сохранённому на телефоне конверту
    if (!state.mode && state.cfg.remember && DeviceVault.available()) {
      $('view').replaceChildren(
        h('section', { class: 'hello' }, h('h1', null, 'Входим…'), h('p', null, 'Автовход по данным, сохранённым на этом телефоне.')),
        h('section', { class: 'plate state' }, h('div', { class: 'aim', 'aria-hidden': 'true' }), h('p', null, 'Наводимся на сайт вуза…')));
      await tryAutoLogin();
      if (state.mode && routeId() === 'login') location.replace('#/home');
    } else if (state.mode && state.cfg.remember) {
      await DeviceVault.get(); // узнаём, включён ли автовход, для экрана профиля
    }

    window.addEventListener('hashchange', () => render(false));
    render(false);

    // Раз в минуту обновляем главный экран (лимб и обратный отсчёт)
    setInterval(() => { if (state.mode && routeId() === 'home') render(true); }, 60000);
  }

  boot();
})();
