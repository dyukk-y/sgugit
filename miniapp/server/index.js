'use strict';
// HTTP-сервер мини-приложения: статика + API.
// Без зависимостей, только встроенные модули Node.js.

const http = require('http');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const { config, checkConfig } = require('./config');
const log = require('./log');
const tg = require('./telegram');
const sgugit = require('./sgugit');
const { SessionStore } = require('./sessions');
const { RateLimiter } = require('./ratelimit');
const { Vault, VaultError } = require('./vault');
const portfolio = require('./portfolio');
const office = require('./office');
const { Watcher } = require('./watch');
const { Notifier } = require('./notify');
const { createCabinetStats } = require('./stats');

const PUBLIC_DIR = path.join(__dirname, '..', 'public');
const MAX_JSON = 4 * 1024;
const MAX_UPLOAD = portfolio.LIMITS.totalBytes + 1024 * 1024; // файлы + поля формы

const sessions = new SessionStore({ idleMs: config.sessionIdleMin * 60e3, maxMs: config.sessionMaxMin * 60e3 });
const loginByUser = new RateLimiter({ limit: 5, windowMs: 10 * 60e3 });
const loginByIp = new RateLimiter({ limit: 20, windowMs: 10 * 60e3 });
// Подбор пароля к одному логину с разных аккаунтов Telegram и адресов
const loginByAccount = new RateLimiter({ limit: 10, windowMs: 60 * 60e3 });
const apiByIp = new RateLimiter({ limit: 300, windowMs: 60e3 });
const apiByUser = new RateLimiter({ limit: 90, windowMs: 60e3 });
const notifyByUser = new RateLimiter({ limit: 3, windowMs: 10 * 60e3 });
const uploadByUser = new RateLimiter({ limit: 10, windowMs: 10 * 60e3 });
const fileByUser = new RateLimiter({ limit: 30, windowMs: 10 * 60e3 });
const orderByUser = new RateLimiter({ limit: 5, windowMs: 60 * 60e3 });
const messageByUser = new RateLimiter({ limit: 10, windowMs: 60 * 60e3 });
// Загрузка и скачивание держат файлы в памяти — ограничиваем одновременные
const heavy = { total: 0, users: new Set(), max: 6 };
const vault = config.vaultKey ? new Vault(config.vaultKey, config.vaultMaxDays * 86400e3) : null;

// --- Заголовки безопасности ---
const CSP = [
  "default-src 'self'",
  "script-src 'self' https://telegram.org",
  "style-src 'self'",
  "img-src 'self' data:",
  "font-src 'self'",
  "connect-src 'self'",
  "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org",
  "base-uri 'none'",
  "form-action 'none'",
  "object-src 'none'",
].join('; ');

function securityHeaders(req) {
  const h = {
    'Content-Security-Policy': CSP,
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'no-referrer',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=(), usb=()',
    'Cross-Origin-Opener-Policy': 'same-origin',
    'Cross-Origin-Resource-Policy': 'same-origin',
  };
  if (req.headers['x-forwarded-proto'] === 'https') h['Strict-Transport-Security'] = 'max-age=31536000';
  return h;
}

function send(req, res, status, body, headers = {}) {
  res.writeHead(status, { ...securityHeaders(req), ...headers });
  res.end(body);
}

function json(req, res, status, obj, extra = {}) {
  send(req, res, status, JSON.stringify(obj), {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    ...extra,
  });
}

function clientIp(req) {
  if (config.trustProxy) {
    const xff = req.headers['x-forwarded-for'];
    if (typeof xff === 'string' && xff) return xff.split(',').pop().trim();
  }
  return req.socket.remoteAddress || 'unknown';
}

// multipart/form-data → FormData (встроенный разбор Node.js), с ограничением размера
function readForm(req, maxBytes) {
  const ct = req.headers['content-type'] || '';
  if (!ct.startsWith('multipart/form-data')) return Promise.reject(Object.assign(new Error('Ожидалась форма с файлами'), { status: 415 }));
  if (Number(req.headers['content-length'] || 0) > maxBytes) return Promise.reject(Object.assign(new Error('Файлы слишком большие: вместе не больше 50 МБ'), { status: 413 }));
  let size = 0;
  const body = new ReadableStream({
    start(ctrl) {
      req.on('data', (c) => {
        size += c.length;
        if (size > maxBytes) { ctrl.error(Object.assign(new Error('Файлы слишком большие: вместе не больше 50 МБ'), { status: 413 })); req.destroy(); return; }
        ctrl.enqueue(new Uint8Array(c));
      });
      req.on('end', () => { try { ctrl.close(); } catch (_) {} });
      req.on('error', (e) => { try { ctrl.error(e); } catch (_) {} });
    },
  });
  return new Request('http://local/', { method: 'POST', headers: { 'content-type': ct }, body, duplex: 'half' })
    .formData()
    .catch((e) => { throw e.status ? e : Object.assign(new Error('Не удалось прочитать файлы'), { status: 400 }); });
}

function readJson(req, maxBytes = MAX_JSON) {
  return new Promise((resolve, reject) => {
    const ct = req.headers['content-type'] || '';
    if (!ct.startsWith('application/json')) return reject(Object.assign(new Error('Ожидался JSON'), { status: 415 }));
    if (Number(req.headers['content-length'] || 0) > maxBytes) return reject(Object.assign(new Error('Слишком большой запрос'), { status: 413 }));
    // медленная отправка тела не должна держать соединение минутами
    const timer = setTimeout(() => { reject(Object.assign(new Error('Запрос не дошёл целиком'), { status: 408 })); req.destroy(); }, 20e3);
    req.on('close', () => clearTimeout(timer));
    let size = 0;
    const chunks = [];
    req.on('data', (c) => {
      size += c.length;
      if (size > maxBytes) { reject(Object.assign(new Error('Слишком большой запрос'), { status: 413 })); req.destroy(); return; }
      chunks.push(c);
    });
    req.on('end', () => {
      try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}')); } catch { reject(Object.assign(new Error('Некорректный JSON'), { status: 400 })); }
    });
    req.on('error', reject);
  });
}

// --- Проверка пользователя Telegram ---
const DEV_USER = { id: 1, firstName: 'Разработчик', lang: 'ru' };

function telegramUser(req) {
  const initData = req.headers['x-telegram-init-data'];
  if (initData) {
    const v = tg.validateInitData(String(initData), config.botToken, config.initDataMaxAge);
    if (v.ok) return v.user;
    log.warn(`Отклонена подпись Telegram: ${v.reason}`);
    return null;
  }
  if (config.allowOutsideTelegram) return DEV_USER;
  return null;
}

// --- Бот ---
function sendBot(userId, html, { buttons, silent } = {}) {
  if (!config.botToken || userId === DEV_USER.id) return;
  tg.sendMessage(config.botToken, userId, html, { buttons, silent }).then((r) => {
    if (!r.ok) log.warn(`Уведомление не доставлено: ${r.reason}`);
  });
}

function nskTime(t) {
  return new Date(t || Date.now()).toLocaleString('ru-RU', { timeZone: 'Asia/Novosibirsk', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
}

// --- Уведомления ---
const notifier = new Notifier({ send: sendBot, appUrl: config.appUrl });

// Что смотрит фоновое слежение — только включённые виды уведомлений
const WATCH_LOADERS = {
  portfolio: (up) => portfolio.items(up),
  grades: (up) => sgugit.grades(up),
  attestation: (up) => office.attestation(up),
  documents: (up) => office.documents(up),
};

async function loadWatched(upstream, userId) {
  const p = notifier.prefs(userId);
  const out = {};
  for (const [kind, load] of Object.entries(WATCH_LOADERS)) {
    if (!p[kind]) continue;
    try { out[kind] = await load(upstream); } catch (e) {
      if (e && (e.code === 'upstream_expired' || e.code === 'no_token')) throw e;
      // временная ошибка одного раздела — остальные всё равно проверим
    }
  }
  return out;
}

// «Входить заново самому» — только по явному согласию студента.
// Держим зашифрованный конверт автовхода (тот же, что лежит на телефоне) в памяти, пока функция включена.
// Расшифровываем лишь в момент входа. Ничего не пишется на диск; перезапуск сервера всё стирает.
const holds = new Map(); // userId → конверт

function dropHold(userId) { holds.delete(userId); }

async function reloginFor(userId) {
  const token = holds.get(userId);
  if (!token || !vault) return null;
  let creds;
  try {
    creds = vault.open(userId, token);
  } catch (e) {
    dropHold(userId);
    notifier.send(userId, null, '🔑 <b>Вход заново больше не работает</b>\n'
      + (e.code === 'vault_expired' ? `Сохранённому входу больше ${config.vaultMaxDays} дней.` : 'Сохранённый вход недействителен.')
      + ' Откройте приложение и войдите с паролем — слежение продолжится.', notifier.rows([notifier.open('Войти', 'notify')]));
    return null;
  }
  try {
    if (!loginByAccount.take(accountKey(creds.login)).ok) return null;
    const upstream = await sgugit.login(creds.login, creds.password);
    loginByAccount.reset(accountKey(creds.login));
    log.info('Слежение: вход в кабинет выполнен заново');
    return upstream;
  } catch (e) {
    if (e instanceof sgugit.UpstreamError && e.code === 'wrong_credentials') {
      dropHold(userId);
      notifier.send(userId, null, '🔑 <b>Не удалось войти заново</b>\nПароль в кабинете изменился. Откройте приложение и войдите с новым паролем.',
        notifier.rows([notifier.open('Войти', 'notify')]));
    }
    return null; // сайт вуза недоступен — попробуем на следующем шаге
  } finally {
    creds.password = '';
  }
}

// Короткий запрос раз в 5 минут, чтобы сессия вуза не засыпала
const pingUpstream = (up) => sgugit.callApi(up, '/cabinet_info', { ru: 'student_get_main_page_info' });

const watcher = new Watcher({
  maxMs: config.watchMaxDays * 86400e3,
  load: loadWatched,
  ping: pingUpstream,
  relogin: reloginFor,
  onItems: (userId, data) => { for (const [kind, d] of Object.entries(data)) notifier.observe(userId, kind, d); },
  onResume: (userId) => watchBack(userId, 'relogin'),
  onStop: (userId, reason) => {
    notifier.send(userId, null, reason === 'expired'
      ? `⏱ <b>Фоновое слежение закончилось</b>\nПрошло ${config.watchMaxDays} дн. Если уведомления ещё нужны — включите снова.`
      : holds.has(userId)
        ? '⏸ <b>Слежение на паузе</b>\nСайт вуза завершил сессию и сейчас не пускает. Попробую войти снова через 5 минут — включать ничего не нужно.'
        : '⏸ <b>Слежение на паузе</b>\nСайт вуза завершил сессию, поэтому новые оценки и проверки сейчас не видно.\n'
          + 'Откройте приложение — слежение продолжится само. Чтобы оно не прерывалось, включите «Входить заново самому» в настройках слежения.',
    notifier.rows([notifier.open('▶️ Продолжить слежение', 'notify')]));
  },
});

// Сообщить, что слежение снова работает
function watchBack(userId, why) {
  notifier.send(userId, null, why === 'restart'
    ? '🔄 <b>Слежение снова включено</b>\nСервер перезапускался и на время забыл его. Вы открыли приложение — продолжаем следить за кабинетом.'
    : why === 'relogin'
      ? '▶️ <b>Слежение продолжилось</b>\nСайт вуза снова пустил — вошли заново сами, как вы разрешили.'
      : '▶️ <b>Слежение продолжилось</b>\nВы вошли снова — смотрим кабинет раз в 15 минут, как раньше.',
  notifier.rows([notifier.open('Настройки слежения', 'notify')]));
}

// --- API ---
const accountKey = (login) => crypto.createHash('sha256').update(login.toLowerCase()).digest('base64url');

function takeLoginLimit(req, res, user, login) {
  const byIp = loginByIp.take(clientIp(req));
  const byUser = loginByUser.take(String(user.id));
  const byAcc = login ? loginByAccount.take(accountKey(login)) : { ok: true };
  if (byIp.ok && byUser.ok && byAcc.ok) return true;
  const retry = Math.max(byIp.retryAfter || 0, byUser.retryAfter || 0, byAcc.retryAfter || 0);
  json(req, res, 429, { error: 'rate_limited', message: `Слишком много попыток входа. Попробуйте через ${Math.ceil(retry / 60)} мин.` }, { 'Retry-After': String(retry) });
  return false;
}

const validCreds = (login, password) => login.length >= 4 && login.length <= 128 && password.length >= 4 && password.length <= 256;

// Общий вход: проверка на сайте вуза → сессия в памяти. Пароль дальше этой функции не уходит.
async function startSession(user, login, password, prefs) {
  const upstream = config.demo ? { demo: true } : await sgugit.login(login, password);
  loginByUser.reset(String(user.id));
  loginByAccount.reset(accountKey(login));
  if (prefs && typeof prefs === 'object') notifier.setPrefs(user.id, prefs);
  const s = sessions.create(user.id, upstream);
  // слежение продолжается с новой сессией вуза; если стояло на паузе — сообщаем
  if (!upstream.demo && watcher.refresh(user.id, upstream)) watchBack(user.id, 'resume');
  return { s, demo: Boolean(upstream.demo) };
}

function loginNotice(user, remember, auto) {
  if (!config.notifyLogin) return;
  notifier.send(user.id, 'login',
    `🔐 <b>${auto ? 'Автовход' : 'Вход'} в кабинет СГУГиТ</b>\n${tg.escapeHtml(nskTime())} (Новосибирск)\n`
    + (remember ? 'Включён автовход на этом устройстве.\n' : '')
    + '\nЕсли это были не вы — откройте «Профиль» → «Выйти», затем смените пароль в официальном кабинете.',
    notifier.rows([notifier.open('Это не я: выйти', 'profile'), notifier.link('Сменить пароль', 'https://auth.sgugit.ru/auth')]));
}

async function apiLogin(req, res, user) {
  const body = await readJson(req);
  const login = typeof body.login === 'string' ? body.login.trim() : '';
  const password = typeof body.password === 'string' ? body.password : '';
  const remember = body.remember === true && Boolean(vault);
  if (!validCreds(login, password)) return json(req, res, 400, { error: 'invalid', message: 'Логин или пароль введены неверно' });
  if (!takeLoginLimit(req, res, user, login)) return;

  const { s, demo } = await startSession(user, login, password, body.prefs);
  // Конверт для автовхода: отдаём телефону и сразу забываем
  const sealed = remember ? vault.seal(user.id, login, password) : undefined;
  log.info(`Вход выполнен${remember ? ' (с автовходом)' : ''}, активных сессий: ${sessions.size}`);
  if (!demo) { loginNotice(user, remember, false); countCabinet(user, 'login'); }
  return json(req, res, 200, { session: s.id, expiresAt: s.expiresAt, demo, vault: sealed, vaultDays: remember ? config.vaultMaxDays : undefined });
}

// Автовход по конверту с телефона. Ошибки конверта → телефон удаляет его и просит войти заново.
async function apiLoginAuto(req, res, user) {
  if (!vault) return json(req, res, 400, { error: 'vault_disabled', message: 'Автовход выключен на сервере. Войдите вручную.' });
  if (!takeLoginLimit(req, res, user)) return;
  const body = await readJson(req, 4 * 1024);
  let creds;
  try {
    creds = vault.open(user.id, body.vault);
  } catch (e) {
    const expired = e instanceof VaultError && e.code === 'vault_expired';
    return json(req, res, 401, {
      error: expired ? 'vault_expired' : 'vault_invalid',
      message: expired ? `Сохранённый вход старше ${config.vaultMaxDays} дней. Введите пароль снова.` : 'Сохранённый вход недействителен. Введите пароль снова.',
    });
  }
  try {
    const { s, demo } = await startSession(user, creds.login, creds.password, body.prefs);
    log.info(`Автовход выполнен, активных сессий: ${sessions.size}`);
    if (!demo) countCabinet(user, 'login');
    return json(req, res, 200, { session: s.id, expiresAt: s.expiresAt, demo });
  } catch (e) {
    // Пароль сменили — конверт больше не нужен
    if (e instanceof sgugit.UpstreamError && e.code === 'wrong_credentials') {
      return json(req, res, 401, { error: 'vault_stale', message: 'Пароль в кабинете изменился. Введите новый пароль.' });
    }
    throw e;
  } finally {
    creds.password = '';
  }
}

function apiLogout(req, res, user) {
  // У пользователя только одна сессия — удаляем её целиком
  const existed = sessions.destroyUser(user.id);
  watcher.disable(user.id);
  dropHold(user.id);
  notifier.forget(user.id);
  if (existed) log.info(`Выход, активных сессий: ${sessions.size}`);
  return json(req, res, 200, { ok: true });
}

function requireSession(req, res, user) {
  const s = sessions.get(String(req.headers['x-session'] || ''), user.id);
  if (!s) { json(req, res, 401, { error: 'no_session', message: 'Сессия завершена. Войдите снова.' }); return null; }
  return s;
}

function apiSession(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  return json(req, res, 200, { ok: true, expiresAt: s.meta.expiresAt, demo: Boolean(s.upstream.demo) });
}

// Разделы только для чтения. watch — вид уведомлений, для которого это же чтение служит снимком.
const SECTIONS = {
  profile: { load: (up) => sgugit.profile(up) },
  grades: { load: (up) => sgugit.grades(up), watch: 'grades' },
  debts: { load: (up) => sgugit.debts(up) },
  attestation: { load: (up) => office.attestation(up), watch: 'attestation' },
  documents: { load: (up) => office.documents(up), watch: 'documents' },
  teachers: { load: (up) => office.teachers(up) },
};

// Обращение к сайту вуза от имени сессии. Если сессия вуза кончилась — закрываем нашу,
// клиент войдёт заново (автовходом, если он включён).
async function withUpstream(req, res, user, s, fn) {
  try {
    const out = await fn(s.upstream);
    s.save();
    return out;
  } catch (e) {
    if (e instanceof sgugit.UpstreamError && (e.code === 'upstream_expired' || e.code === 'no_token')) {
      if (e.code === 'no_token') log.warn(e.message);
      sessions.destroyUser(user.id);
      json(req, res, 401, { error: 'no_session', message: 'Сессия на сайте вуза закончилась. Войдите снова.' });
      return undefined;
    }
    throw e;
  }
}

async function apiSection(req, res, user, section) {
  const s = requireSession(req, res, user);
  if (!s) return;
  if (s.upstream.demo) return json(req, res, 200, { demo: true });
  const def = SECTIONS[section];
  const data = await withUpstream(req, res, user, s, def.load);
  if (data === undefined) return;
  if (def.watch) notifier.observe(user.id, def.watch, data);
  json(req, res, 200, { data });
}

// --- Справки и сообщения: действия от имени студента ---
// Сервер проверяет поля сам (не доверяя форме), отправляет в кабинет и присылает в бот квитанцию.
async function apiOrderCertificate(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  const body = await readJson(req);
  const check = office._internal.certForm(body); // ошибки формы — до лимита и до сайта вуза
  if (s.upstream.demo) return json(req, res, 200, { ok: true, demo: true, ...check.summary });
  if (!orderByUser.take(String(user.id)).ok) return json(req, res, 429, { error: 'rate_limited', message: 'Не больше 5 заявок в час.' });
  const r = await withUpstream(req, res, user, s, (up) => office.orderCertificate(up, body));
  if (r === undefined) return;
  log.info('Справка заказана');
  const extra = [r.organ && `Для: ${tg.escapeHtml(r.organ)}`, r.from && `Период: ${r.from} – ${r.to}`].filter(Boolean).join('\n');
  notifier.send(user.id, 'receipts',
    `🧾 <b>Заявка отправлена в кабинет</b>\n${tg.escapeHtml(r.title)}, ${r.count} шт.${r.email ? ', копия на почту СГУГиТ' : ''}${extra ? `\n${extra}` : ''}\n\nГотовится ${r.prepare}. Забрать: ${tg.escapeHtml(r.place)}.`
    + (notifier.prefs(user.id).documents && watcher.has(user.id) ? '\nНапишу, когда справка будет готова.' : ''),
    notifier.rows([notifier.open('Мои справки', 'requests')]));
  return json(req, res, 200, r);
}

async function apiSendMessage(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  const body = await readJson(req, 16 * 1024);
  office._internal.messageForm(body);
  if (s.upstream.demo) return json(req, res, 200, { ok: true, demo: true });
  if (!messageByUser.take(String(user.id)).ok) return json(req, res, 429, { error: 'rate_limited', message: 'Не больше 10 сообщений в час.' });
  const r = await withUpstream(req, res, user, s, (up) => office.sendMessage(up, body));
  if (r === undefined) return;
  log.info('Сообщение преподавателю отправлено');
  // В квитанции — кому и тема, без текста письма
  notifier.send(user.id, 'receipts',
    `✉️ <b>Сообщение отправлено</b>\nКому: ${tg.escapeHtml(r.teacher)}\nТема: «${tg.escapeHtml(r.theme)}»\n\nОтправлено через официальный кабинет от вашего имени.`,
    notifier.rows());
  return json(req, res, 200, r);
}

// --- Настройки уведомлений ---
function watchState(userId) {
  return { watching: watcher.has(userId), paused: watcher.paused(userId), watchUntil: watcher.until(userId) || null, relogin: holds.has(userId), reloginAvailable: Boolean(vault) };
}

// Принять конверт: только действительный и только этого пользователя
function takeHold(userId, token) {
  if (!vault) return { ok: false, message: 'Вход заново выключен на сервере.' };
  try { vault.open(userId, token).password = ''; } catch (e) {
    return { ok: false, message: e.code === 'vault_expired' ? `Сохранённому входу больше ${config.vaultMaxDays} дней — войдите с паролем заново.` : 'Сначала включите автовход в профиле.' };
  }
  holds.set(userId, token);
  return { ok: true };
}

async function apiRelogin(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  const body = await readJson(req);
  if (s.upstream.demo) return json(req, res, 200, { ok: true, demo: true, relogin: body.on === true });
  if (body.on !== true) {
    dropHold(user.id);
    notifier.setPrefs(user.id, { ...notifier.prefs(user.id), relogin: false });
    return json(req, res, 200, { ok: true, ...watchState(user.id) });
  }
  if (!watcher.has(user.id)) return json(req, res, 400, { error: 'invalid', message: 'Сначала включите фоновое слежение.' });
  const r = takeHold(user.id, body.vault);
  if (!r.ok) return json(req, res, 400, { error: 'invalid', message: r.message });
  notifier.setPrefs(user.id, { ...notifier.prefs(user.id), relogin: true });
  log.info(`Вход заново разрешён, всего: ${holds.size}`);
  notifier.send(user.id, null, '🔑 <b>Вход заново включён</b>\nЕсли сайт вуза завершит сессию, сервер сам войдёт снова, и уведомления не прервутся.\n\n'
    + '<i>Для этого в памяти сервера, пока функция включена, лежит ваш зашифрованный пароль. Выключить можно в настройках слежения или кнопкой «Выйти».</i>',
  notifier.rows());
  return json(req, res, 200, { ok: true, ...watchState(user.id) });
}

async function apiNotifySettings(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  const body = await readJson(req);
  const prefs = body.prefs && typeof body.prefs === 'object' ? notifier.setPrefs(user.id, body.prefs) : notifier.prefs(user.id);
  if (prefs.relogin && !s.upstream.demo && !holds.has(user.id) && typeof body.vault === 'string') takeHold(user.id, body.vault);
  // Слежение было включено, но сервер перезапускался и забыл его — тихо включаем снова
  if (prefs.watch && !s.upstream.demo && !watcher.has(user.id)) {
    const data = await loadWatched(s.upstream, user.id).catch(() => null);
    if (data) {
      for (const [kind, d] of Object.entries(data)) notifier.observe(user.id, kind, d); // запомнить, что уже есть
      watcher.enable(user.id, s.upstream);
      log.info(`Слежение восстановлено, всего: ${watcher.size}`);
      watchBack(user.id, 'restart');
    }
  }
  return json(req, res, 200, { prefs, ...watchState(user.id), buttons: Boolean(config.appUrl), bot: config.botUsername });
}

async function apiWatch(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  const body = await readJson(req);
  if (s.upstream.demo) return json(req, res, 200, { ok: true, demo: true, watching: body.on === true, watchUntil: null });
  notifier.setPrefs(user.id, { ...notifier.prefs(user.id), watch: body.on === true });
  if (body.on === true) {
    const was = watcher.has(user.id);
    // Запоминаем текущее состояние, чтобы сообщать только о новом
    const data = await withUpstream(req, res, user, s, (up) => loadWatched(up, user.id));
    if (data === undefined) return;
    for (const [kind, d] of Object.entries(data)) notifier.observe(user.id, kind, d);
    watcher.enable(user.id, s.upstream);
    if (!was) {
      const p = notifier.prefs(user.id);
      const what = [p.portfolio && 'проверка работ', p.grades && 'оценки в зачётке', p.attestation && 'аттестации', p.documents && 'готовность справок'].filter(Boolean);
      notifier.send(user.id, null,
        `👁 <b>Фоновое слежение включено</b>\nРаз в 15 минут смотрю: ${what.join(', ') || 'ничего (все виды выключены)'}.\n`
        + (watcher.until(user.id) ? `До ${tg.escapeHtml(nskTime(watcher.until(user.id)))}.` : 'Бессрочно — пока не выключите.')
        + '\nЕсли сайт вуза завершит сессию, слежение встанет на паузу и продолжится, когда вы откроете приложение.'
        + '\n\n<i>Для этого сервер держит в памяти ключ сессии вуза — не пароль. Выключить можно в любой момент.</i>',
        notifier.rows());
      log.info(`Слежение включено, всего: ${watcher.size}`);
    }
  } else {
    watcher.disable(user.id);
    dropHold(user.id);
  }
  return json(req, res, 200, { ok: true, ...watchState(user.id) });
}

// --- Портфолио ---
async function apiPortfolio(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  if (s.upstream.demo) return json(req, res, 200, { demo: true });
  const data = await withUpstream(req, res, user, s, (up) => portfolio.get(up));
  if (data === undefined) return;
  notifier.observe(user.id, 'portfolio', data.items);
  return json(req, res, 200, { data: { ...data, ...watchState(user.id) } });
}

// Список дисциплин держим в сессии (в памяти, зашифрованно), пока она жива: кабинет отдаёт его ~17 с
const DISC_TTL = 6 * 3600e3;

async function apiDisciplines(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  if (s.upstream.demo) return json(req, res, 200, { demo: true });
  const c = s.upstream.disc;
  if (c && Date.now() - c.at < DISC_TTL && c.list.length) return json(req, res, 200, { data: c.list });
  const list = await withUpstream(req, res, user, s, async (up) => {
    const l = await portfolio.disciplines(up);
    up.disc = { at: Date.now(), list: l };
    return l;
  });
  if (list === undefined) return;
  return json(req, res, 200, { data: list });
}

async function apiPortfolioUpload(req, res, user, mode) {
  const s = requireSession(req, res, user);
  if (!s) return;
  if (!uploadByUser.take(String(user.id)).ok) return json(req, res, 429, { error: 'rate_limited', message: 'Не больше 10 отправок за 10 минут.' });
  return heavyTask(req, res, user, () => portfolioUpload(req, res, user, s, mode));
}

async function portfolioUpload(req, res, user, s, mode) {
  const form = await readForm(req, MAX_UPLOAD);
  let meta;
  try { meta = JSON.parse(String(form.get('meta') || '{}')); } catch { meta = null; }
  if (!meta || typeof meta !== 'object') return json(req, res, 400, { error: 'invalid', message: 'Некорректные данные формы.' });
  const files = form.getAll('f').filter((f) => f && typeof f === 'object' && typeof f.arrayBuffer === 'function')
    .map((f) => ({ name: f.name, size: f.size, blob: f }));
  if (s.upstream.demo) return json(req, res, 200, { ok: true, demo: true, text: 'Демо: работа не отправлена в кабинет.' });

  const r = await withUpstream(req, res, user, s, (up) => (mode === 'add' ? portfolio.add(up, meta, files) : portfolio.resubmit(up, meta, files)));
  if (r === undefined) return;
  log.info(`Портфолио: ${mode === 'add' ? 'новая работа' : 'исправленная работа'} отправлена (${files.length} файл.)`);
  const title = String((mode === 'add' ? meta.title : r.title) || '');
  notifier.send(user.id, 'receipts',
    `📤 <b>${mode === 'add' ? 'Работа отправлена на проверку' : 'Исправленная работа отправлена'}</b>${title ? `\n«${tg.escapeHtml(title.slice(0, 300))}»` : ''}\nНовых файлов: ${files.length}${r.kept ? `, оставлено прежних: ${r.kept}` : ''}\n\nОтправлено в официальный кабинет от вашего имени.`
    + (notifier.prefs(user.id).portfolio && watcher.has(user.id) ? ' Напишу, когда преподаватель проверит.' : ''),
    notifier.rows([mode === 'resubmit' && meta.id ? notifier.open('Открыть работу', `portfolio/${Number(meta.id)}`) : notifier.open('Портфолио', 'portfolio')]));
  return json(req, res, 200, r);
}

// Ссылки на скачивание: одноразовые, живут 2 минуты. Нужны, потому что Telegram скачивает
// файл по обычной ссылке, без наших заголовков. Ссылка несёт копию cookie вуза — поэтому коротко.
const fileLinks = new Map();
setInterval(() => { const t = Date.now(); for (const [k, v] of fileLinks) if (v.exp < t) fileLinks.delete(k); }, 60e3).unref();

async function apiFileLink(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  if (!fileByUser.take(String(user.id)).ok) return json(req, res, 429, { error: 'rate_limited', message: 'Слишком много скачиваний. Подождите немного.' });
  const body = await readJson(req);
  if (s.upstream.demo) return json(req, res, 400, { error: 'demo', message: 'В демо файлов нет.' });
  const href = String(body.href || '');
  // Разрешаем только файлы из портфолио этого же студента
  const items = await withUpstream(req, res, user, s, (up) => portfolio.items(up));
  if (items === undefined) return;
  const file = items.flatMap((it) => it.history.flatMap((h) => h.files)).find((f) => f.href === href);
  if (!file) return json(req, res, 404, { error: 'not_found', message: 'Файл не найден в вашем портфолио.' });
  const token = crypto.randomBytes(24).toString('base64url');
  fileLinks.set(token, { userId: user.id, jar: JSON.parse(JSON.stringify(s.upstream.jar)), href, name: file.name, exp: Date.now() + 120e3 });
  return json(req, res, 200, { url: `/api/file/${token}`, name: file.name });
}

// Не больше одной тяжёлой операции на пользователя и нескольких на весь сервер
async function heavyTask(req, res, user, fn) {
  const key = String(user.id);
  if (heavy.users.has(key) || heavy.total >= heavy.max) {
    return json(req, res, 429, { error: 'busy', message: 'Сервер занят другой загрузкой. Попробуйте через минуту.' });
  }
  heavy.users.add(key); heavy.total++;
  try { return await fn(); } finally { heavy.users.delete(key); heavy.total--; }
}

async function serveFile(req, res, token) {
  const link = fileLinks.get(token);
  fileLinks.delete(token); // одноразовая
  if (!link || link.exp < Date.now()) return send(req, res, 410, 'Ссылка устарела. Нажмите «Скачать» ещё раз.', { 'Content-Type': 'text/plain; charset=utf-8' });
  return heavyTask(req, res, { id: link.userId }, () => sendFile(req, res, link));
}

async function sendFile(req, res, link) {
  const r = await portfolio.download({ jar: link.jar }, link.href);
  const name = link.name.replace(/[\r\n"]/g, '_');
  send(req, res, 200, req.method === 'HEAD' ? undefined : r.body, {
    'Content-Type': 'application/octet-stream', // всегда скачивание, браузер ничего не исполняет
    'Content-Disposition': `attachment; filename="${encodeURIComponent(name)}"; filename*=UTF-8''${encodeURIComponent(name)}`,
    'Content-Security-Policy': 'sandbox; default-src \'none\'',
    'Cache-Control': 'no-store',
  });
}

function apiNotifyTest(req, res, user) {
  const s = requireSession(req, res, user);
  if (!s) return;
  if (!notifyByUser.take(String(user.id)).ok) return json(req, res, 429, { error: 'rate_limited', message: 'Не чаще трёх раз за 10 минут.' });
  // Пример того, как выглядит настоящее уведомление — с теми же кнопками
  notifier.send(user.id, null,
    '📡 <b>Проверка связи</b>\nУведомления будут приходить сюда, в чат с ботом. Под ними — кнопки, которые открывают нужный экран приложения.\n\n<i>Неофициальный сервис: данные кабинета мы не храним.</i>',
    notifier.rows([notifier.open('Открыть приложение', 'home')]));
  return json(req, res, 200, { ok: true, buttons: Boolean(config.appUrl) });
}

function apiConfig(req, res) {
  return json(req, res, 200, {
    demo: config.demo,
    outsideTelegram: config.allowOutsideTelegram,
    sourceUrl: config.sourceUrl,
    sessionIdleMin: config.sessionIdleMin,
    sessionMaxMin: config.sessionMaxMin,
    remember: Boolean(vault),
    vaultMaxDays: config.vaultMaxDays,
    watchMaxDays: config.watchMaxDays,
    bot: config.botUsername,
    buttons: Boolean(config.appUrl),
  });
}

async function handleApi(req, res, pathname) {
  if (pathname === '/api/config' && req.method === 'GET') return apiConfig(req, res);
  const fm = pathname.match(/^\/api\/file\/([\w-]{20,64})$/);
  if (fm && (req.method === 'GET' || req.method === 'HEAD')) return serveFile(req, res, fm[1]);
  if (req.method !== 'POST') return json(req, res, 405, { error: 'method' });
  if (!apiByIp.take(clientIp(req)).ok) return json(req, res, 429, { error: 'rate_limited', message: 'Слишком много запросов. Подождите минуту.' });

  const user = telegramUser(req);
  if (!user) return json(req, res, 401, { error: 'no_telegram', message: 'Откройте приложение через бота в Telegram.' });
  if (!apiByUser.take(String(user.id)).ok) return json(req, res, 429, { error: 'rate_limited', message: 'Слишком много запросов. Подождите минуту.' });
  countCabinet(user, 'open'); // приложение при открытии сразу спрашивает /api/session

  if (pathname === '/api/login') return apiLogin(req, res, user);
  if (pathname === '/api/login/auto') return apiLoginAuto(req, res, user);
  if (pathname === '/api/logout') return apiLogout(req, res, user);
  if (pathname === '/api/session') return apiSession(req, res, user);
  if (pathname === '/api/notify/test') return apiNotifyTest(req, res, user);
  if (pathname === '/api/portfolio') return apiPortfolio(req, res, user);
  if (pathname === '/api/notify/watch' || pathname === '/api/portfolio/watch') return apiWatch(req, res, user);
  if (pathname === '/api/notify/settings') return apiNotifySettings(req, res, user);
  if (pathname === '/api/notify/relogin') return apiRelogin(req, res, user);
  if (pathname === '/api/documents/order') return apiOrderCertificate(req, res, user);
  if (pathname === '/api/messages/send') return apiSendMessage(req, res, user);
  if (pathname === '/api/portfolio/add') return apiPortfolioUpload(req, res, user, 'add');
  if (pathname === '/api/portfolio/resubmit') return apiPortfolioUpload(req, res, user, 'resubmit');
  if (pathname === '/api/portfolio/file') return apiFileLink(req, res, user);
  if (pathname === '/api/portfolio/disciplines') return apiDisciplines(req, res, user);
  const m = pathname.match(/^\/api\/data\/([a-z]+)$/);
  if (m && Object.prototype.hasOwnProperty.call(SECTIONS, m[1])) return apiSection(req, res, user, m[1]);
  return json(req, res, 404, { error: 'not_found' });
}

// --- Статика ---
const MIME = {
  '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg',
  '.webp': 'image/webp', '.ico': 'image/x-icon', '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8',
};

function serveStatic(req, res, pathname) {
  if (req.method !== 'GET' && req.method !== 'HEAD') return send(req, res, 405, 'Method Not Allowed', { Allow: 'GET, HEAD' });
  let p = pathname.endsWith('/') ? pathname + 'index.html' : pathname;
  const filePath = path.normalize(path.join(PUBLIC_DIR, p));
  if (!filePath.startsWith(PUBLIC_DIR + path.sep)) return send(req, res, 403, 'Forbidden');
  fs.stat(filePath, (err, st) => {
    const target = !err && st.isFile() ? filePath : path.join(PUBLIC_DIR, 'index.html');
    const ext = path.extname(target).toLowerCase();
    fs.readFile(target, (e, data) => {
      if (e) return send(req, res, 500, 'Internal Server Error');
      send(req, res, 200, req.method === 'HEAD' ? undefined : data, {
        'Content-Type': MIME[ext] || 'application/octet-stream',
        'Cache-Control': ext === '.woff2' ? 'public, max-age=31536000, immutable' : 'no-cache',
      });
    });
  });
}

// --- Виджет iPhone ---
// Расписание для виджета хранит бот (Python), он слушает только 127.0.0.1:WIDGET_PORT.
// Снаружи виден лишь этот сервер, поэтому /w/… пересылаем боту как есть.
const WIDGET_PORT = Number(process.env.WIDGET_PORT) || 8091;

// Статистика бота: «открыл кабинет» и «вошёл в кабинет вуза» — только Telegram ID и событие.
const cabinetStats = createCabinetStats({ port: WIDGET_PORT, botToken: config.botToken, enabled: !config.demo });
function countCabinet(user, event) {
  if (user && user.id !== DEV_USER.id) cabinetStats.seen(user.id, event);
}
const WIDGET_MAX = 1024 * 1024; // фото на фоне виджета — до 450 КБ, расписание — десятки КБ

// Виджеты присылают личный ключ в X-Widget-Key (не в адресе — адреса оседают в журналах).
// Пересылаем только заголовок правильного вида: всё остальное до бота не доходит.
const WIDGET_KEY = /^[A-Za-z0-9_-]{16,64}$/;
function widgetHeaders(req) {
  const headers = { 'X-Forwarded-For': clientIp(req), Accept: req.headers.accept || '*/*' };
  const key = req.headers['x-widget-key'];
  if (typeof key === 'string' && WIDGET_KEY.test(key)) headers['X-Widget-Key'] = key;
  // «Виджет стоит на экране» — только ровно «1»: по нему бот показывает кнопку «Фон виджета».
  if (req.headers['x-widget-placed'] === '1') headers['X-Widget-Placed'] = '1';
  // Приложение Android: по нему бот знает, для какого телефона открывать «Фон виджета».
  const client = req.headers['x-widget-client'];
  if (typeof client === 'string' && /^android\/\d{1,6}$/.test(client)) headers['X-Widget-Client'] = client;
  return headers;
}

function proxyWidget(req, res, pathname) {
  if (req.method !== 'GET' && req.method !== 'HEAD') return send(req, res, 405, 'Method Not Allowed', { Allow: 'GET, HEAD' });
  if (!/^\/w\/[A-Za-z0-9_.-]{1,64}$/.test(pathname)) return json(req, res, 404, { error: 'not_found' });
  const upstream = http.request({
    host: '127.0.0.1', port: WIDGET_PORT, path: pathname, method: req.method, timeout: 15000,
    headers: widgetHeaders(req),
  }, (up) => {
    const chunks = [];
    let size = 0;
    up.on('data', (c) => {
      size += c.length;
      if (size > WIDGET_MAX) { up.destroy(); return; }
      chunks.push(c);
    });
    up.on('end', () => {
      if (res.headersSent || size > WIDGET_MAX) return;
      send(req, res, up.statusCode || 502, req.method === 'HEAD' ? undefined : Buffer.concat(chunks), {
        'Content-Type': up.headers['content-type'] || 'application/octet-stream',
        'Cache-Control': up.headers['cache-control'] || 'no-store',
      });
    });
    const fail = () => { if (!res.headersSent) json(req, res, 502, { error: 'unavailable' }); };
    up.on('error', fail);
    up.on('close', fail);
  });
  // Без поля message: виджет покажет сохранённое расписание, а не сотрёт его.
  upstream.on('timeout', () => upstream.destroy(new Error('timeout')));
  upstream.on('error', () => { if (!res.headersSent) json(req, res, 502, { error: 'unavailable' }); });
  upstream.end();
}

// --- Сервер ---
const ERROR_STATUS = { invalid: 400, wrong_credentials: 401, not_mapped: 501, unavailable: 502, bad_response: 502, no_session: 502, too_large: 502, bad_url: 502, redirect_loop: 502 };

const server = http.createServer(async (req, res) => {
  let pathname;
  try { pathname = decodeURIComponent(new URL(req.url, 'http://x').pathname); } catch { return send(req, res, 400, 'Bad Request'); }

  if (pathname === '/health') return send(req, res, 200, 'ok', { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' });

  if (pathname.startsWith('/w/')) return proxyWidget(req, res, pathname);

  if (pathname.startsWith('/api/')) {
    try {
      await handleApi(req, res, pathname);
    } catch (e) {
      if (res.headersSent) return;
      if (e instanceof sgugit.UpstreamError) {
        if (e.code !== 'wrong_credentials' && e.code !== 'invalid') log.warn(`Сайт вуза: ${e.code}${e.detail ? ` (${e.detail})` : ''}`);
        return json(req, res, ERROR_STATUS[e.code] || 502, { error: e.code, message: e.message });
      }
      if (e.status) return json(req, res, e.status, { error: 'bad_request', message: e.message });
      log.error(`Ошибка API: ${e.message}`);
      return json(req, res, 500, { error: 'internal', message: 'Внутренняя ошибка. Попробуйте позже.' });
    }
    return;
  }
  return serveStatic(req, res, pathname);
});

server.headersTimeout = 15000;
server.maxConnections = 1000;
server.requestTimeout = 5 * 60e3; // загрузка файлов с телефона может идти долго

function start() {
  checkConfig(log);
  // одна непойманная ошибка не должна ронять сервер для всех
  process.on('unhandledRejection', (e) => log.error(`Необработанная ошибка: ${e && e.message}`));
  // HOST=127.0.0.1 — для локальной проверки, чтобы сервер не был виден в сети
  server.listen(config.port, process.env.HOST || '0.0.0.0', () => {
    log.info(`Сервер запущен на порту ${config.port}${config.demo ? ' (демо-режим)' : ''}`);
  });
  const stop = () => { sessions.close(); server.close(() => process.exit(0)); setTimeout(() => process.exit(0), 3000).unref(); };
  process.on('SIGTERM', stop);
  process.on('SIGINT', stop);
}

module.exports = { start, server, _internal: { watcher, widgetHeaders } };
