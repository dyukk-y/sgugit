'use strict';
// Адаптер официального кабинета СГУГиТ.
//
// Как устроен вход на auth.sgugit.ru (изучено по публичному скрипту /resources/close/js/auth/js.js):
//   POST https://auth.sgugit.ru/auth/
//   Content-Type: application/x-www-form-urlencoded
//   d=<логин>&d2=<пароль>&h=md5(логин + пароль)&description=Общая страница авторизации
//   Ответ: JSON { status: "ok" | "error", text?: string, start?: string }
//   При успехе сайт ставит cookie (в т.ч. token) и отправляет на адрес из поля start.
//
// Безопасность адаптера:
// - запросы идут ТОЛЬКО на https://sgugit.ru и его поддомены (защита от подмены адреса);
// - пароль используется один раз внутри login() и больше нигде не хранится;
// - ответы сайта ограничены по размеру и времени.

const crypto = require('crypto');

const AUTH_URL = 'https://auth.sgugit.ru/auth/';
const AUTH_DESCRIPTION = 'Общая страница авторизации'; // так же, как на официальной странице входа
const USER_AGENT = 'Mozilla/5.0 (compatible; SgugitStudentCabinet/1.0; unofficial)';
const TIMEOUT_MS = 12000;
const MAX_BODY = 3 * 1024 * 1024;
const MAX_REDIRECTS = 5;

class UpstreamError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

function isAllowedUrl(u) {
  try {
    const url = new URL(u);
    return url.protocol === 'https:' && (url.hostname === 'sgugit.ru' || url.hostname.endsWith('.sgugit.ru'));
  } catch { return false; }
}

// --- Cookie jar (минимальный, только для *.sgugit.ru) ---
function parseSetCookie(header, requestUrl) {
  const parts = header.split(';').map((s) => s.trim());
  const [nv, ...attrs] = parts;
  const eq = nv.indexOf('=');
  if (eq <= 0) return null;
  const c = { name: nv.slice(0, eq), value: nv.slice(eq + 1), domain: new URL(requestUrl).hostname, hostOnly: true, path: '/', expired: false };
  for (const a of attrs) {
    const [k, ...rest] = a.split('=');
    const v = rest.join('=');
    const key = k.toLowerCase();
    if (key === 'domain' && v) {
      const d = v.replace(/^\./, '').toLowerCase();
      if (d === 'sgugit.ru' || d.endsWith('.sgugit.ru')) { c.domain = d; c.hostOnly = false; }
    } else if (key === 'path' && v.startsWith('/')) c.path = v;
    else if (key === 'max-age' && Number(v) <= 0) c.expired = true;
    else if (key === 'expires' && Date.parse(v) < Date.now()) c.expired = true;
  }
  return c;
}

function storeCookies(jar, res, requestUrl) {
  const list = typeof res.headers.getSetCookie === 'function'
    ? res.headers.getSetCookie()
    : (res.headers.get('set-cookie') ? [res.headers.get('set-cookie')] : []);
  for (const h of list) {
    const c = parseSetCookie(h, requestUrl);
    if (!c) continue;
    const i = jar.findIndex((x) => x.name === c.name && x.domain === c.domain && x.path === c.path);
    if (i >= 0) jar.splice(i, 1);
    if (!c.expired) jar.push(c);
  }
}

function cookieHeader(jar, url) {
  const u = new URL(url);
  return jar
    .filter((c) => (c.hostOnly ? u.hostname === c.domain : (u.hostname === c.domain || u.hostname.endsWith('.' + c.domain))))
    .filter((c) => u.pathname.startsWith(c.path))
    .map((c) => `${c.name}=${c.value}`)
    .join('; ');
}

// --- HTTP ---
async function readLimited(res, max = MAX_BODY) {
  const reader = res.body && res.body.getReader ? res.body.getReader() : null;
  if (!reader) return Buffer.alloc(0);
  const chunks = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.length;
    if (size > max) { reader.cancel(); throw new UpstreamError('too_large', 'Ответ сайта вуза слишком большой'); }
    chunks.push(value);
  }
  return Buffer.concat(chunks);
}

/**
 * Запрос к сайту вуза с cookie из jar и ручной обработкой редиректов (только внутри *.sgugit.ru).
 * raw: true — вернуть тело как Buffer (для файлов); timeoutMs/maxBody — для загрузки и скачивания файлов.
 */
async function request(jar, url, { method = 'GET', body, headers = {}, raw = false, timeoutMs = TIMEOUT_MS, maxBody = MAX_BODY } = {}) {
  let current = url;
  let m = method;
  let b = body;
  for (let hop = 0; hop <= MAX_REDIRECTS; hop++) {
    if (!isAllowedUrl(current)) throw new UpstreamError('bad_url', 'Переход за пределы сайта вуза заблокирован');
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    let res;
    try {
      const h = { 'User-Agent': USER_AGENT, 'Accept-Language': 'ru-RU,ru;q=0.9', ...headers };
      const ck = cookieHeader(jar, current);
      if (ck) h.Cookie = ck;
      res = await fetch(current, { method: m, body: b, headers: h, redirect: 'manual', signal: ctrl.signal });
    } catch (e) {
      clearTimeout(timer);
      const err = new UpstreamError('unavailable', e.name === 'AbortError' ? 'Сайт вуза не ответил вовремя' : 'Сайт вуза недоступен');
      err.detail = e.name === 'AbortError' ? 'timeout' : String((e.cause && e.cause.code) || e.name || ''); // для лога: обрыв, сброс, DNS…
      throw err;
    }
    storeCookies(jar, res, current);
    if (res.status >= 300 && res.status < 400 && res.headers.get('location')) {
      clearTimeout(timer);
      current = new URL(res.headers.get('location'), current).toString();
      if (res.status !== 307 && res.status !== 308) { m = 'GET'; b = undefined; }
      continue;
    }
    // таймаут действует и на чтение тела: медленный ответ не повесит запрос
    let buf;
    try { buf = await readLimited(res, maxBody); } catch (e) {
      if (e instanceof UpstreamError) throw e;
      throw new UpstreamError('unavailable', 'Сайт вуза не ответил вовремя');
    } finally { clearTimeout(timer); }
    return {
      status: res.status, url: current,
      text: raw ? '' : buf.toString('utf8'),
      body: raw ? buf : undefined,
      contentType: res.headers.get('content-type') || '',
      disposition: res.headers.get('content-disposition') || '',
    };
  }
  throw new UpstreamError('redirect_loop', 'Слишком много перенаправлений на сайте вуза');
}

// --- Вход ---
function md5(s) { return crypto.createHash('md5').update(s, 'utf8').digest('hex'); }

function buildLoginBody(login, password) {
  // Официальная страница склеивает строку без кодирования; мы кодируем значения корректно,
  // чтобы символы & + = % в пароле не ломали запрос. Хеш считается от исходных строк, как у них.
  return [
    `d=${encodeURIComponent(login)}`,
    `d2=${encodeURIComponent(password)}`,
    `h=${md5(login + password)}`,
    `description=${encodeURIComponent(AUTH_DESCRIPTION)}`,
  ].join('&');
}

/**
 * Вход в кабинет. Возвращает { jar, start } — cookie сессии вуза и стартовую страницу.
 * Пароль не сохраняется: после выхода из функции на него не остаётся ссылок.
 */
async function login(login, password) {
  const jar = [];
  const res = await request(jar, AUTH_URL, {
    method: 'POST',
    body: buildLoginBody(login, password),
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
      'X-Requested-With': 'XMLHttpRequest',
      Accept: 'text/html, */*; q=0.01',
      Origin: 'https://auth.sgugit.ru',
      Referer: 'https://auth.sgugit.ru/auth',
    },
  });

  let data;
  try { data = JSON.parse(res.text); } catch { throw new UpstreamError('bad_response', 'Сайт вуза ответил в неожиданном формате'); }
  if (!data || typeof data.status !== 'string') throw new UpstreamError('bad_response', 'Сайт вуза ответил в неожиданном формате');

  if (data.status === 'error') {
    throw new UpstreamError('wrong_credentials', typeof data.text === 'string' && data.text.length < 200 ? data.text : 'Логин или пароль введены неверно');
  }
  if (data.status !== 'ok') throw new UpstreamError('bad_response', 'Сайт вуза ответил в неожиданном формате');

  let start = 'https://auth.sgugit.ru/cabinet';
  if (typeof data.start === 'string' && data.start) {
    const abs = new URL(data.start, AUTH_URL).toString();
    if (isAllowedUrl(abs)) start = abs;
  }

  // Открываем стартовую страницу, чтобы получить cookie кабинета (если он на другом поддомене)
  await request(jar, start).catch(() => {});
  if (!jar.length) throw new UpstreamError('no_session', 'Вход прошёл, но сайт вуза не выдал сессию');
  return { jar, start };
}

// --- Разделы кабинета ---
// Как устроен кабинет (изучено 14.12.2026 только чтение):
//   Страницы — https://lko.sgugit.ru/*, данные грузятся отдельно с https://apprin.sgugit.ru:
//   POST <адрес>, тело ru=<действие>&ts=<токен>[&t=...], ответ JSON { status: "ok"|"error", ... }.
//   Токен ts — значение cookie "ts" (40 символов), которую ставит вход.
//     профиль       /cabinet_info           ru=student_get_main_page_info
//     зачётка       /studentBook            ru=get_inf_student_book&t=get
//     аттестации    /attestation            ru=get_inf_attestation_student&t=get
//     дисциплины    /teaching/disciplines   ru=student_all_disciplines_get_data&t=getDisciplines
//   Ссылочные поля приходят как { dependency: "<справочник>", value: <id> },
//   а справочники — в том же ответе: dependency[<справочник>] = [{ id, name }].
// Мы вызываем ТОЛЬКО эти чтения. Ничего не отправляем и не меняем в кабинете.
const API = 'https://apprin.sgugit.ru';

function getToken(upstream) {
  const c = upstream.jar.find((x) => x.name === 'ts' && x.value);
  if (!c) {
    // в текст ошибки — только имена cookie, без значений
    throw new UpstreamError('no_token', `Сайт вуза не выдал токен кабинета (cookie: ${upstream.jar.map((x) => x.name).join(', ') || 'нет'})`);
  }
  return decodeURIComponent(c.value);
}

/**
 * Вызов API кабинета. params — поля запроса; form: true — отправить как multipart (с файлами),
 * тогда значения params могут быть Blob/File, а files — массив { field, blob, name }.
 */
async function callApi(upstream, path, params, { form = false, files = [], timeoutMs } = {}) {
  const headers = {
    Accept: 'application/json, text/plain, */*',
    Origin: 'https://lko.sgugit.ru',
    Referer: 'https://lko.sgugit.ru/',
  };
  let body;
  if (form) {
    body = new FormData();
    for (const [k, v] of Object.entries(params)) body.append(k, String(v));
    body.append('ts', getToken(upstream));
    for (const f of files) body.append(f.field, f.blob, f.name);
    // Content-Type с границей multipart выставит fetch
  } else {
    body = new URLSearchParams({ ...params, ts: getToken(upstream) }).toString();
    headers['Content-Type'] = 'application/x-www-form-urlencoded; charset=UTF-8';
  }
  const res = await request(upstream.jar, API + path, { method: 'POST', body, headers, timeoutMs });
  if (res.status === 401 || res.status === 403) throw new UpstreamError('upstream_expired', 'Сессия на сайте вуза закончилась');
  let data;
  try { data = JSON.parse(res.text); } catch {
    // Обычно это страница ошибки шлюза вуза (502/504): сам запрос при этом мог дойти
    const err = new UpstreamError('bad_response', 'Сайт вуза ответил в неожиданном формате');
    err.unparsed = true;
    err.detail = `HTTP ${res.status}`;
    throw err;
  }
  if (!data || data.status !== 'ok') {
    const text = data && typeof data.text === 'string' ? data.text : '';
    // Кабинет отвечает ошибкой, когда токен устарел — тогда нужен новый вход
    if (/авториз|токен|token|сесси/i.test(text)) throw new UpstreamError('upstream_expired', 'Сессия на сайте вуза закончилась');
    throw new UpstreamError('bad_response', text && text.length < 200 ? `Сайт вуза: ${text}` : 'Сайт вуза вернул ошибку');
  }
  return data;
}

// Текст без HTML: кабинет иногда вставляет значения через .html()
const clean = (v) => (v == null ? '' : String(v).replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim());

/** Разворачивает { dependency, value } через справочники ответа. */
function resolver(dicts) {
  const maps = {};
  for (const [k, list] of Object.entries(dicts || {})) {
    if (Array.isArray(list)) maps[k] = new Map(list.map((x) => [String(x.id), x.name]));
  }
  return (ref) => {
    if (!ref || typeof ref !== 'object') return clean(ref);
    const m = maps[ref.dependency];
    return m && m.has(String(ref.value)) ? clean(m.get(String(ref.value))) : '';
  };
}

// --- Профиль ---
function mapProfile(d) {
  const [lastName = '', firstName = '', ...rest] = clean(d.fio).split(' ');
  return {
    lastName, firstName, middleName: rest.join(' '),
    group: clean(d.group_st),
    course: Number(d.course) || null,
    institute: clean(d.institute),
    direction: [clean(d.code), clean(d.specialty)].filter(Boolean).join(' '),
    profile: clean(d.profile),
    form: clean(d.form_tr),
    level: clean(d.level),
    recordBook: clean(d.st_book),
    email: clean(d.email),
    libraryDebt: d.library_dolg === true,
  };
}

async function profile(upstream) {
  const r = await callApi(upstream, '/cabinet_info', { ru: 'student_get_main_page_info' });
  return mapProfile(r.data || {});
}

// --- Зачётная книжка ---
const KIND = { 'экзамен': 'Экзамен', 'зачет': 'Зачёт', 'зачёт': 'Зачёт', 'зачет с оценкой': 'Дифзачёт', 'зачёт с оценкой': 'Дифзачёт' };

function normMark(name) {
  const s = clean(name).toLowerCase();
  if (/^[1-5]$/.test(s)) return Number(s);
  if (s === 'зачтено' || s === 'зачёт' || s === 'зачет') return 'зач';
  if (s.startsWith('не')) return 'незач'; // «незачтено», «не явился»
  return s ? s : null; // null — оценки ещё нет
}

function parseDate(s) {
  const m = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(clean(s)) || /^(\d{4})-(\d{2})-(\d{2})/.exec(clean(s));
  if (!m) return null;
  return m[1].length === 4 ? `${m[1]}-${m[2]}-${m[3]}` : `${m[3]}-${m[2]}-${m[1]}`;
}

function mapBook(book) {
  const name = resolver(book.dependency);
  const semesters = [];
  for (const [course, sems] of Object.entries(book.book || {})) {
    for (const [sem, rows] of Object.entries(sems || {})) {
      if (!Array.isArray(rows)) continue;
      const items = rows.map((r) => {
        const kindRaw = name(r.control_type);
        const practice = /практик/i.test(name(r.type));
        const subject = name(r.discipline) || clean(r.name) || 'Без названия';
        return {
          subject: practice && !/практик/i.test(subject) ? `Практика: ${subject}` : subject,
          kind: KIND[kindRaw.toLowerCase()] || kindRaw || '—',
          mark: normMark(name(r.assessment)),
          date: parseDate(r.date),
          credits: Number(r.zach_ed_count) || null,
        };
      });
      semesters.push({ n: Number(sem), course: Number(course), name: `${sem} семестр`, items });
    }
  }
  semesters.sort((a, b) => b.n - a.n);
  return semesters;
}

async function grades(upstream) {
  const r = await callApi(upstream, '/studentBook', { ru: 'get_inf_student_book', t: 'get' });
  const semesters = mapBook(r.book || {}).map((s) => ({
    ...s,
    // в интерфейс — без отметки «ещё нет»: показываем прочерк
    items: s.items.map((it) => ({ ...it, mark: it.mark == null ? '—' : it.mark })),
  }));
  return { semesters };
}

// --- Задолженности ---
// Долг = в прошедшем семестре стоит «2»/«незачтено»/«не явился»,
// либо дата сдачи прошла, а оценки нет. Плюс долг в библиотеке из профиля.
function findDebts(semesters, today, libraryDebt) {
  const out = [];
  for (const s of semesters) {
    for (const it of s.items) {
      const failed = it.mark === 2 || it.mark === 1 || it.mark === 'незач';
      const missed = it.mark == null && it.date && it.date < today;
      if (failed || missed) out.push({ subject: it.subject, kind: it.kind, semester: s.name, reason: failed ? 'не сдано' : 'нет оценки' });
    }
  }
  if (libraryDebt) out.push({ subject: 'Библиотека', kind: 'Литература', semester: '', reason: 'не возвращены книги' });
  return out;
}

async function debts(upstream) {
  const [book, prof] = await Promise.all([
    callApi(upstream, '/studentBook', { ru: 'get_inf_student_book', t: 'get' }),
    callApi(upstream, '/cabinet_info', { ru: 'student_get_main_page_info' }),
  ]);
  const today = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Novosibirsk' });
  return findDebts(mapBook(book.book || {}), today, prof.data && prof.data.library_dolg === true);
}

// Расписание сайт не показывает: оно есть в самом боте.

module.exports = {
  login,
  request,
  profile,
  grades,
  debts,
  UpstreamError,
  // для portfolio.js и office.js
  callApi, getToken, clean, resolver, normMark, API,
  _internal: { isAllowedUrl, parseSetCookie, cookieHeader, buildLoginBody, md5, mapProfile, mapBook, findDebts, normMark, parseDate, resolver },
};
