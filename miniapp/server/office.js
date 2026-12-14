'use strict';
// Аттестации и пропуски, заказ справок, сообщения преподавателям.
//
// Как устроено в кабинете (изучено 14.12.2026 по скриптам lko.sgugit.ru, только чтение):
//   аттестации   POST /attestation      ru=get_inf_attestation_student&t=get
//                → attestation.attestation[курс][семестр] = [{ number 1..3, date, assessment, missLect, missPrac,
//                  discipline, teacher, ... }], attestation.dependency — справочники.
//                В оценках «1» означает «н/а» (не аттестован) — так показывает официальный кабинет.
//   справки      POST /documents/get     ru=get_inf_documents_student&t=getStudentHistory → { depends, history }
//                POST /documents/request multipart: поля формы + dT=<id вида> + t=requestStudent + ru=<действие вида>
//                  «Справка об обучении»          dT=2, ru=order_certificate_training_student: count, checkboxEmail
//                  «Справка о выплате стипендии»  dT=1, ru=order_certificate_payment_student:
//                                                 organ, from (ММ.ГГГГ), to (ММ.ГГГГ), count, checkboxEmail
//                  Количество — от 1 до 10 (проверка официальной формы).
//   сообщения    POST /sendMessage       ru=get_send_message&t=get → { users: [{ id, name }] } — преподаватели
//                                        ru=send_message&t=send&tCh=<id>&tHm=<тема>&tXt=<текст> (текст от 10 символов)
// Истории отправленных сообщений в кабинете нет.

const { callApi, clean, resolver, UpstreamError } = require('./sgugit');

const invalid = (msg) => new UpstreamError('invalid', msg);

// --- Аттестации ---
function ruDate(s) {
  const m = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(clean(s));
  return m ? `${m[3]}-${m[2]}-${m[1]}` : null;
}

function attMark(name) {
  const s = clean(name);
  if (s === '1') return 'н/а';
  if (/^[2-5]$/.test(s)) return Number(s);
  return s || null;
}

function mapAttestation(raw) {
  const att = (raw && raw.attestation) || {};
  const name = resolver(att.dependency);
  const out = [];
  for (const [course, sems] of Object.entries(att.attestation || {})) {
    for (const [sem, rows] of Object.entries(sems || {})) {
      if (!Array.isArray(rows)) continue;
      const byDisc = new Map();
      for (const r of rows) {
        const key = String(r.discipline && r.discipline.value != null ? r.discipline.value : name(r.discipline));
        if (!byDisc.has(key)) {
          byDisc.set(key, {
            discipline: name(r.discipline) || 'Без названия',
            teacher: name(r.teacher),
            teacherId: r.teacher && r.teacher.value != null ? String(r.teacher.value) : null,
            points: [],
          });
        }
        byDisc.get(key).points.push({
          number: Number(r.number) || 0,
          date: ruDate(r.date),
          mark: attMark(name(r.assessment)),
          missLect: Number(r.missLect) || 0,
          missPrac: Number(r.missPrac) || 0,
        });
      }
      const disciplines = [...byDisc.values()].map((d) => {
        d.points.sort((a, b) => a.number - b.number);
        d.missLect = d.points.reduce((a, p) => a + p.missLect, 0);
        d.missPrac = d.points.reduce((a, p) => a + p.missPrac, 0);
        return d;
      }).sort((a, b) => a.discipline.localeCompare(b.discipline, 'ru'));
      const last = Math.max(0, ...disciplines.flatMap((d) => d.points.map((p) => p.number)));
      out.push({
        course: Number(course), n: Number(sem), name: `${sem} семестр`, last,
        missLect: disciplines.reduce((a, d) => a + d.missLect, 0),
        missPrac: disciplines.reduce((a, d) => a + d.missPrac, 0),
        notAttested: disciplines.filter((d) => d.points.some((p) => p.number === last && p.mark === 'н/а')).length,
        disciplines,
      });
    }
  }
  out.sort((a, b) => b.n - a.n);
  return { semesters: out };
}

async function attestation(upstream) {
  const r = await callApi(upstream, '/attestation', { ru: 'get_inf_attestation_student', t: 'get' });
  return mapAttestation(r);
}

// --- Справки ---
const CERTS = {
  teach: {
    id: 2, ru: 'order_certificate_training_student',
    title: 'Справка об обучении',
    prepare: '3–4 рабочих дня',
    place: 'МИЦ, ауд. 319а, главный корпус',
    note: 'Для отсрочки в военкомате не подходит.',
    emailNote: 'Отправка на почту СГУГиТ — только для очно-заочной и заочной форм обучения.',
    emailDefault: false,
  },
  step: {
    id: 1, ru: 'order_certificate_payment_student',
    title: 'Справка о выплате стипендии',
    prepare: '3–5 рабочих дней',
    place: 'МИЦ, ауд. 319а, главный корпус',
    note: '',
    emailNote: '',
    emailDefault: true,
  },
};

function mapDocuments(raw) {
  const name = resolver(raw.depends);
  const history = (Array.isArray(raw.history) ? raw.history : []).map((d) => {
    const status = name(d.documentStatus);
    return {
      id: Number(d.id) || 0,
      type: name(d.documentType) || 'Справка',
      typeId: d.documentType ? Number(d.documentType.value) || null : null,
      status: status || 'Принята',
      ready: /готов|выдан/i.test(status),
      count: Number(d.count) || 1,
      email: Boolean(d.data && (d.data.checkboxEmail === '1' || d.data.checkboxEmail === 1 || d.data.checkboxEmail === true)),
      createdAt: /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(String(d.date_create || '')) ? String(d.date_create).slice(0, 16).replace(' ', 'T') : null,
    };
  }).sort((a, b) => String(b.createdAt || '').localeCompare(String(a.createdAt || '')));
  return history;
}

function certKinds() {
  return Object.entries(CERTS).map(([kind, c]) => ({ kind, title: c.title, prepare: c.prepare, place: c.place, note: c.note, emailNote: c.emailNote, emailDefault: c.emailDefault }));
}

async function documents(upstream) {
  const r = await callApi(upstream, '/documents/get', { ru: 'get_inf_documents_student', t: 'getStudentHistory' });
  return { history: mapDocuments(r), kinds: certKinds() };
}

const MONTH = /^(0[1-9]|1[0-2])\.(\d{4})$/;

/** Проверяет заявку и собирает поля формы кабинета. Бросает invalid с понятным текстом. */
function certForm(body) {
  const c = CERTS[body && body.kind];
  if (!c) throw invalid('Неизвестный вид справки.');
  const count = Number(body.count);
  if (!Number.isInteger(count) || count < 1 || count > 10) throw invalid('Количество — от 1 до 10.');
  const fields = {};
  if (body.kind === 'step') {
    const organ = clean(body.organ).slice(0, 300);
    if (organ.length < 2) throw invalid('Укажите организацию, куда нужна справка.');
    const from = clean(body.from), to = clean(body.to);
    const mf = MONTH.exec(from), mt = MONTH.exec(to);
    if (!mf || !mt) throw invalid('Период — в формате ММ.ГГГГ, например 09.2026.');
    if (`${mf[2]}${mf[1]}` > `${mt[2]}${mt[1]}`) throw invalid('Начало периода позже конца.');
    if (Number(mf[2]) < 2000 || Number(mt[2]) > 2100) throw invalid('Проверьте год в периоде.');
    Object.assign(fields, { organ, from, to });
  }
  fields.count = String(count);
  fields.checkboxEmail = body.email === true ? '1' : '0';
  return { cert: c, fields, summary: { kind: body.kind, title: c.title, count, email: body.email === true, organ: fields.organ, from: fields.from, to: fields.to } };
}

async function orderCertificate(upstream, body) {
  const { cert, fields, summary } = certForm(body);
  await callApi(upstream, '/documents/request', { ...fields, dT: String(cert.id), t: 'requestStudent', ru: cert.ru }, { form: true });
  return { ok: true, ...summary, prepare: cert.prepare, place: cert.place };
}

// --- Сообщения преподавателям ---
const MSG = { theme: 150, textMin: 10, text: 3000 };

async function teachers(upstream) {
  const r = await callApi(upstream, '/sendMessage', { ru: 'get_send_message', t: 'get' });
  return (Array.isArray(r.users) ? r.users : [])
    .map((u) => ({ id: String(u.id), name: clean(u.name) }))
    .filter((u) => u.id && u.name)
    .sort((a, b) => a.name.localeCompare(b.name, 'ru'));
}

function messageForm(body) {
  const teacherId = typeof body.teacherId === 'string' ? body.teacherId : '';
  const theme = typeof body.theme === 'string' ? body.theme.replace(/\s+/g, ' ').trim() : '';
  const text = typeof body.text === 'string' ? body.text.replace(/\r\n/g, '\n').trim() : '';
  if (!teacherId || teacherId.length > 64) throw invalid('Выберите преподавателя.');
  if (!theme) throw invalid('Напишите тему.');
  if (theme.length > MSG.theme) throw invalid(`Тема — не длиннее ${MSG.theme} символов.`);
  if (text.length < MSG.textMin) throw invalid('Текст сообщения — от 10 символов.');
  if (text.length > MSG.text) throw invalid(`Текст — не длиннее ${MSG.text} символов.`);
  return { teacherId, theme, text };
}

async function sendMessage(upstream, body) {
  const m = messageForm(body);
  // Отправляем только тем, кого кабинет сам предлагает в списке
  const list = await teachers(upstream);
  const t = list.find((x) => x.id === m.teacherId);
  if (!t) throw invalid('Этого преподавателя нет в списке кабинета.');
  await callApi(upstream, '/sendMessage', { ru: 'send_message', t: 'send', tCh: m.teacherId, tHm: m.theme, tXt: m.text });
  return { ok: true, teacher: t.name, theme: m.theme };
}

module.exports = {
  attestation, documents, orderCertificate, teachers, sendMessage,
  CERTS, MSG, certKinds,
  _internal: { mapAttestation, mapDocuments, certForm, messageForm, attMark, ruDate },
};
