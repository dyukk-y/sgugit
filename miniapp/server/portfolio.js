'use strict';
// Электронное портфолио обучающегося.
//
// Как устроено в кабинете (изучено по скрипту lko.sgugit.ru/resources/close/js/portfolio/js.js):
//   POST https://apprin.sgugit.ru/portfolio
//   чтение:      ru=student_get_portfolio & t=getStudent
//   добавить:    multipart: ru=add_portfolio_student, t=studentAdd (учебная) | studentAddAchiev (достижение),
//                учебная:    vidWork, nam, discip, descr, teach, type=1, f[] — файлы
//                достижение: vidDo,   nam, descr,                 type=2, f[] — файлы
//   исправить:   multipart: ru=student_change_portfolio, t=studentChange, i=<id>,
//                report_type, discip, descr, f[] — новые файлы, oldFiles=<id,id> — оставленные файлы
//   файл:        GET https://apprin.sgugit.ru/get_file/?razdel=…&id=…&name=…
//   Ограничения кабинета: файл до 20 МБ, все файлы записи вместе до 100 МБ.
//   История записи: hist_type 1 «отправил на проверку», 2 «возвращена с замечаниями», 3 «подтверждена».
//
// Удаление работ сознательно не поддерживаем: это необратимо, пусть остаётся в официальном кабинете.

const sg = require('./sgugit');
const { UpstreamError, clean, resolver, normMark } = sg;

const LIMITS = {
  fileBytes: 20 * 1024 * 1024, // как у кабинета
  totalBytes: 50 * 1024 * 1024, // у кабинета 100 МБ, у нас меньше: файлы проходят через память сервера
  files: 10,
  title: 300,
  description: 3000,
};

const SECTION = { 1: 'work', 2: 'achievement' };
const KIND = { 1: 'sent', 2: 'returned', 3: 'accepted' };

// «12:30 05.11.2025» → «2025-11-05T12:30»
function parseDateTime(s) {
  const t = clean(s);
  let m = /^(\d{2}):(\d{2})\s+(\d{2})\.(\d{2})\.(\d{4})$/.exec(t);
  if (m) return `${m[5]}-${m[4]}-${m[3]}T${m[1]}:${m[2]}`;
  m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(t);
  if (m) return `${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}`;
  m = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(t);
  if (m) return `${m[3]}-${m[2]}-${m[1]}T00:00`;
  return null;
}

const isFileUrl = (u) => {
  try {
    const url = new URL(u);
    return url.protocol === 'https:' && url.hostname === 'apprin.sgugit.ru' && url.pathname.startsWith('/get_file/');
  } catch { return false; }
};

function mapItem(it, section, name) {
  const history = (Array.isArray(it.history) ? it.history : []).map((h) => ({
    at: parseDateTime(h.date),
    kind: KIND[h.hist_type && h.hist_type.value] || 'other',
    comment: clean(h.comments),
    mark: normMark(name(h.assessment)),
    files: (Array.isArray(h.files) ? h.files : [])
      .filter((f) => f && isFileUrl(f.href))
      .map((f) => ({ id: f.id, name: clean(f.name) || 'файл', href: f.href })),
  })).sort((a, b) => String(a.at).localeCompare(String(b.at)));

  const last = history[history.length - 1];
  const statusVal = it.status && it.status.value;
  const status = last ? ({ sent: 'review', returned: 'returned', accepted: 'accepted' }[last.kind] || 'review') : (statusVal === 2 ? 'accepted' : 'review');
  const lastReturn = [...history].reverse().find((h) => h.kind === 'returned');
  const lastWithFiles = [...history].reverse().find((h) => h.files.length);
  const mark = [...history].reverse().map((h) => h.mark).find((m) => m != null) ?? null;

  return {
    id: it.id,
    section: SECTION[section] || 'work',
    title: clean(it.name) || 'Без названия',
    description: clean(it.description),
    type: name(it.report_type),
    typeId: it.report_type && it.report_type.value,
    discipline: name(it.discipline),
    disciplineId: it.discipline && it.discipline.value,
    teacher: name(it.teacher),
    teacherId: it.teacher && it.teacher.value,
    createdAt: parseDateTime(String(it.date_create || '').slice(0, 16)),
    status,
    mark,
    comment: status === 'returned' && lastReturn ? lastReturn.comment : '',
    files: lastWithFiles ? lastWithFiles.files : [],
    history,
  };
}

/** Дисциплины студента (текущий и прошлые семестры) с преподавателем — для выбора при загрузке. */
function mapDisciplines(disc) {
  if (!disc || typeof disc !== 'object') return [];
  const name = resolver(disc.depends);
  const rows = [
    ...(Array.isArray(disc.current) ? disc.current.map((r) => ({ ...r, isCurrent: true })) : []),
    ...(Array.isArray(disc.last) ? disc.last.flatMap((s) => (Array.isArray(s.current) ? s.current : [])) : []),
  ];
  const byId = new Map();
  for (const r of rows) {
    const id = r.discipline && r.discipline.value;
    if (id == null) continue;
    const item = {
      id,
      name: name(r.discipline) || 'Без названия',
      teacherId: r.teacher ? r.teacher.value : null,
      teacher: name(r.teacher),
      semester: Number(r.semester) || null,
      current: Boolean(r.isCurrent),
    };
    const prev = byId.get(id);
    if (!prev || (item.semester || 0) > (prev.semester || 0)) byId.set(id, item);
  }
  return [...byId.values()].sort((a, b) => (b.semester || 0) - (a.semester || 0) || a.name.localeCompare(b.name, 'ru'));
}

function mapPortfolio(resp, disc) {
  const deps = resp.depends || {};
  const name = resolver(deps);
  const items = [];
  for (const [section, list] of Object.entries(resp.portfolio || {})) {
    for (const it of Array.isArray(list) ? list : []) {
      if (!it || it.is_deactive === 1) continue; // скрытые/удалённые записи
      items.push(mapItem(it, section, name));
    }
  }
  items.sort((a, b) => String(b.history.at(-1)?.at || b.createdAt).localeCompare(String(a.history.at(-1)?.at || a.createdAt)));
  const types = Array.isArray(deps.report_type) ? deps.report_type : [];
  return {
    items,
    workTypes: types.filter((t) => t.typeID === 1).map((t) => ({ id: t.id, name: clean(t.name) })),
    achievementTypes: types.filter((t) => t.typeID === 2).map((t) => ({ id: t.id, name: clean(t.name) })),
    disciplines: mapDisciplines(disc),
    teachers: (Array.isArray(deps.teacher) ? deps.teacher : [])
      .map((t) => ({ id: t.id, name: clean(t.name) }))
      .filter((t) => t.name)
      .sort((a, b) => a.name.localeCompare(b.name, 'ru')),
    limits: LIMITS,
  };
}

async function fetchRaw(upstream, timeoutMs) {
  return sg.callApi(upstream, '/portfolio', { ru: 'student_get_portfolio', t: 'getStudent' }, { timeoutMs });
}

// Перед отправкой и при проверке после неё портфолио читаем с запасом: под нагрузкой
// (сессия, конец семестра) кабинет собирает его дольше обычных 12 секунд.
const SEND_READ_TIMEOUT = 30000;
const CONFIRM_WAITS = [3000, 8000];
const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));

// Ответ на отправку не дошёл: вышло время или шлюз вуза вернул свою страницу ошибки.
// Файлы при этом обычно уже в кабинете, поэтому сначала смотрим портфолио, а не пугаем человека.
function lostAnswer(e) {
  return e instanceof UpstreamError && (e.code === 'unavailable' || (e.code === 'bad_response' && e.unparsed));
}

async function sendAndConfirm(upstream, send, landed, waits = CONFIRM_WAITS) {
  try {
    return await send();
  } catch (e) {
    if (!lostAnswer(e)) throw e;
    for (const ms of waits) {
      await sleep(ms);
      try {
        if (landed(await fetchRaw(upstream, SEND_READ_TIMEOUT))) return { text: '', confirmed: true };
      } catch (_) { /* кабинет всё ещё молчит — попробуем ещё раз */ }
    }
    throw new UpstreamError('unavailable', 'Сайт вуза не ответил, и работы пока не видно в кабинете. '
      + 'Откройте портфолио через минуту: если работы там нет — отправьте ещё раз.');
  }
}

const rawItems = (resp) => Object.values((resp && resp.portfolio) || {}).flatMap((l) => (Array.isArray(l) ? l : [])).filter(Boolean);

async function get(upstream) {
  return mapPortfolio(await fetchRaw(upstream), null);
}

/** Дисциплины для формы. Кабинет собирает их долго (15–20 с), поэтому отдельный запрос со своим таймаутом. */
async function disciplines(upstream) {
  const disc = await sg.callApi(upstream, '/teaching/disciplines', { ru: 'student_all_disciplines_get_data', t: 'getDisciplines' }, { timeoutMs: 45000 });
  return mapDisciplines(disc);
}

/** Только работы, без справочников — для фонового слежения. */
async function items(upstream) {
  return mapPortfolio(await fetchRaw(upstream), null).items;
}

// --- Проверка формы ---
const intId = (v) => (/^\d{1,9}$/.test(String(v)) ? Number(v) : null);

function checkFiles(files) {
  if (!files.length) throw new UpstreamError('invalid', 'Прикрепите хотя бы один файл.');
  if (files.length > LIMITS.files) throw new UpstreamError('invalid', `Не больше ${LIMITS.files} файлов за раз.`);
  let total = 0;
  for (const f of files) {
    if (f.size > LIMITS.fileBytes) throw new UpstreamError('invalid', `Файл «${f.name}» больше 20 МБ — кабинет его не примет.`);
    if (f.size === 0) throw new UpstreamError('invalid', `Файл «${f.name}» пустой.`);
    total += f.size;
  }
  if (total > LIMITS.totalBytes) throw new UpstreamError('invalid', 'Вместе файлы больше 50 МБ. Отправьте частями или сожмите.');
}

// Имя файла без путей и управляющих символов
function safeName(n) {
  const base = String(n || 'файл').split(/[\\/]/).pop().replace(/[\u0000-\u001f\u007f"<>|?*:]/g, '_').trim();
  return (base || 'файл').slice(0, 150);
}

function uploadResult(resp) {
  return { ok: true, text: clean(resp.text || '') };
}

/**
 * Новая запись в портфолио.
 * fields: { section: 'work'|'achievement', typeId, title, description, disciplineId?, teacherId? }
 * files:  [{ name, size, blob }]
 */
async function add(upstream, fields, files) {
  const section = fields.section === 'achievement' ? 'achievement' : 'work';
  const title = clean(fields.title).slice(0, LIMITS.title);
  const description = String(fields.description || '').trim().slice(0, LIMITS.description);
  const typeId = intId(fields.typeId);
  if (!typeId) throw new UpstreamError('invalid', section === 'work' ? 'Выберите вид работы.' : 'Выберите вид деятельности.');
  if (!title) throw new UpstreamError('invalid', 'Напишите название.');
  if (!description) throw new UpstreamError('invalid', 'Напишите описание.');
  checkFiles(files);

  // Сверяем выбор со справочниками кабинета — не отправляем ничего, чего там нет
  const resp = await fetchRaw(upstream, SEND_READ_TIMEOUT);
  const types = (resp.depends && resp.depends.report_type) || [];
  const typeOk = types.some((t) => t.id === typeId && t.typeID === (section === 'work' ? 1 : 2));
  if (!typeOk) throw new UpstreamError('invalid', 'Такого вида работы нет в кабинете.');

  const params = { ru: 'add_portfolio_student' };
  if (section === 'work') {
    const disciplineId = intId(fields.disciplineId);
    const teacherId = String(fields.teacherId || '');
    if (!disciplineId) throw new UpstreamError('invalid', 'Выберите дисциплину.');
    if (!/^[\w-]{1,40}$/.test(teacherId)) throw new UpstreamError('invalid', 'Выберите преподавателя.');
    const teachers = (resp.depends && resp.depends.teacher) || [];
    if (!teachers.some((t) => String(t.id) === teacherId)) throw new UpstreamError('invalid', 'Такого преподавателя нет в кабинете.');
    Object.assign(params, { t: 'studentAdd', vidWork: typeId, nam: title, discip: disciplineId, descr: description, teach: teacherId, type: 1 });
  } else {
    Object.assign(params, { t: 'studentAddAchiev', vidDo: typeId, nam: title, descr: description, type: 2 });
  }

  const before = new Set(rawItems(resp).map((x) => x.id));
  const r = await sendAndConfirm(upstream, () => sg.callApi(upstream, '/portfolio', params, {
    form: true,
    files: files.map((f) => ({ field: 'f[]', blob: f.blob, name: safeName(f.name) })),
    timeoutMs: 180000,
  }), (now) => rawItems(now).some((x) => !before.has(x.id) && clean(x.name) === title));
  return uploadResult(r);
}

/**
 * Исправить работу после замечаний (или дополнить на проверке) и отправить снова.
 * fields: { id, typeId?, description?, disciplineId?, keepFileIds: [id] }
 */
async function resubmit(upstream, fields, files) {
  const id = intId(fields.id);
  if (!id) throw new UpstreamError('invalid', 'Не найдена работа.');
  const resp = await fetchRaw(upstream, SEND_READ_TIMEOUT);
  const name = resolver(resp.depends || {});
  const raw = ((resp.portfolio && resp.portfolio[1]) || []).find((x) => x && x.id === id);
  if (!raw) throw new UpstreamError('invalid', 'Эта работа не найдена в вашем портфолио.');
  const item = mapItem(raw, 1, name);
  if (item.status === 'accepted') throw new UpstreamError('invalid', 'Работа уже принята — менять её не нужно.');

  // Файлы, которые оставляем: только из текущей версии этой же работы
  const current = new Set(item.files.map((f) => f.id));
  const keep = (Array.isArray(fields.keepFileIds) ? fields.keepFileIds : []).map(intId).filter((x) => x && current.has(x));
  if (!keep.length && !files.length) throw new UpstreamError('invalid', 'Прикрепите хотя бы один файл.');
  if (files.length) checkFiles(files);

  const description = String(fields.description ?? item.description).trim().slice(0, LIMITS.description);
  if (!description) throw new UpstreamError('invalid', 'Напишите описание.');
  const typeId = intId(fields.typeId) || item.typeId;
  const disciplineId = intId(fields.disciplineId) || item.disciplineId;

  const steps = (x) => (Array.isArray(x && x.history) ? x.history.length : 0);
  const stepsBefore = steps(raw);
  const r = await sendAndConfirm(upstream, () => sg.callApi(upstream, '/portfolio', {
    ru: 'student_change_portfolio', t: 'studentChange', i: id,
    report_type: typeId, discip: disciplineId, descr: description, oldFiles: keep.join(','),
  }, {
    form: true,
    files: files.map((f) => ({ field: 'f[]', blob: f.blob, name: safeName(f.name) })),
    timeoutMs: 180000,
  }), (now) => steps(rawItems(now).find((x) => x.id === id)) > stepsBefore);
  return { ...uploadResult(r), title: item.title, kept: keep.length };
}

/** Скачать файл работы. href обязан быть ссылкой кабинета на файл. */
async function download(upstream, href) {
  if (!isFileUrl(href)) throw new UpstreamError('bad_url', 'Ссылка на файл не из кабинета.');
  const r = await sg.request(upstream.jar, href, {
    raw: true, timeoutMs: 60000, maxBody: 110 * 1024 * 1024,
    headers: { Referer: 'https://lko.sgugit.ru/' },
  });
  if (r.status === 401 || r.status === 403) throw new UpstreamError('upstream_expired', 'Сессия на сайте вуза закончилась');
  if (r.status !== 200) throw new UpstreamError('unavailable', 'Сайт вуза не отдал файл');
  return r;
}

// --- Отслеживание изменений (для уведомлений) ---
/** Снимок: id → «статус:длина истории». Без названий и содержимого. */
function snapshot(items) {
  return new Map(items.map((it) => [it.id, `${it.status}:${it.history.length}`]));
}

/** Что изменилось с прошлого снимка: принято / возвращено. Новые записи студента не считаются. */
function changes(prev, items) {
  if (!prev) return [];
  const out = [];
  for (const it of items) {
    const was = prev.get(it.id);
    if (!was || was === `${it.status}:${it.history.length}`) continue;
    const last = it.history[it.history.length - 1];
    if (!last) continue;
    if (last.kind === 'accepted') out.push({ kind: 'accepted', item: it, comment: last.comment, mark: last.mark });
    else if (last.kind === 'returned') out.push({ kind: 'returned', item: it, comment: last.comment });
  }
  return out;
}

module.exports = { disciplines, get, items, add, resubmit, download, snapshot, changes, LIMITS, _internal: { sendAndConfirm, mapPortfolio, mapItem, mapDisciplines, parseDateTime, isFileUrl, safeName, checkFiles } };
