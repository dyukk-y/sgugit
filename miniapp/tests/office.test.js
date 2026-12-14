'use strict';
// Аттестации, справки, сообщения преподавателям, уведомления — на вымышленных данных той же формы, что у кабинета.
const test = require('node:test');
const assert = require('node:assert');
const O = require('../server/office');
const { Notifier, cleanPrefs, ROUTE } = require('../server/notify');

const ref = (dependency, value) => ({ dependency, value });

const rawAtt = (mark2 = 3) => ({
  attestation: {
    dependency: {
      assessment: [{ id: 1, name: '5' }, { id: 2, name: '4' }, { id: 3, name: '3' }, { id: 7, name: '1' }],
      discipline: [{ id: 10, name: 'Геодезия' }, { id: 11, name: 'Картография' }],
      teacher: [{ id: '_t1', name: 'Смирнов А. В.' }, { id: '_t2', name: 'Волков Д. И.' }],
    },
    attestation: {
      2: {
        3: [
          { number: 1, date: '12.10.2026', assessment: ref('assessment', 2), missLect: 2, missPrac: 0, discipline: ref('discipline', 10), teacher: ref('teacher', '_t1') },
          { number: 2, date: '16.11.2026', assessment: ref('assessment', mark2), missLect: 1, missPrac: 2, discipline: ref('discipline', 10), teacher: ref('teacher', '_t1') },
          { number: 1, date: '12.10.2026', assessment: ref('assessment', 7), missLect: 0, missPrac: 4, discipline: ref('discipline', 11), teacher: ref('teacher', '_t2') },
        ],
      },
      1: { 2: [{ number: 1, date: '10.03.2026', assessment: ref('assessment', 1), missLect: 0, missPrac: 0, discipline: ref('discipline', 11), teacher: ref('teacher', '_t2') }] },
    },
  },
});

test('аттестации: группировка по дисциплинам, «1» → «н/а», суммы пропусков', () => {
  const { semesters } = O._internal.mapAttestation(rawAtt());
  assert.deepStrictEqual(semesters.map((s) => s.n), [3, 2]);
  const s = semesters[0];
  assert.strictEqual(s.last, 2);
  assert.strictEqual(s.missLect, 3);
  assert.strictEqual(s.missPrac, 6);
  const geo = s.disciplines.find((d) => d.discipline === 'Геодезия');
  assert.deepStrictEqual(geo.points.map((p) => p.mark), [4, 3]);
  assert.strictEqual(geo.teacherId, '_t1');
  assert.strictEqual(geo.points[0].date, '2026-10-12');
  const kart = s.disciplines.find((d) => d.discipline === 'Картография');
  assert.strictEqual(kart.points[0].mark, 'н/а');
  assert.strictEqual(s.notAttested, 0); // «н/а» только в 1-й, а последняя — 2-я
});

test('справки: история и проверка формы', () => {
  const h = O._internal.mapDocuments({
    depends: { documentStatus: [{ id: 2, name: 'Готово' }], documentType: [{ id: 2, name: 'Справка об обучении' }] },
    history: [
      { id: 5, count: 2, data: { checkboxEmail: '1' }, date_create: '2026-09-01 11:50:03.9', documentStatus: ref('documentStatus', 2), documentType: ref('documentType', 2) },
      { id: 6, count: 1, data: { checkboxEmail: '0' }, date_create: '2026-11-01 09:00:00', documentStatus: ref('documentStatus', 1), documentType: ref('documentType', 2) },
    ],
  });
  assert.deepStrictEqual(h.map((x) => [x.id, x.ready, x.email, x.status]), [[6, false, false, 'Принята'], [5, true, true, 'Готово']]);
  assert.strictEqual(h[1].createdAt, '2026-09-01T11:50');

  const f = O._internal.certForm({ kind: 'teach', count: 2, email: false });
  assert.deepStrictEqual(f.fields, { count: '2', checkboxEmail: '0' });
  const st = O._internal.certForm({ kind: 'step', count: 1, email: true, organ: 'Соцзащита', from: '09.2026', to: '12.2026' });
  assert.deepStrictEqual(st.fields, { organ: 'Соцзащита', from: '09.2026', to: '12.2026', count: '1', checkboxEmail: '1' });

  const bad = [
    { kind: 'xxx', count: 1 }, { kind: 'teach', count: 0 }, { kind: 'teach', count: 11 }, { kind: 'teach', count: 1.5 },
    { kind: 'step', count: 1, organ: '', from: '09.2026', to: '12.2026' },
    { kind: 'step', count: 1, organ: 'ОК', from: '13.2026', to: '12.2026' },
    { kind: 'step', count: 1, organ: 'ОК', from: '12.2026', to: '09.2026' },
  ];
  for (const b of bad) assert.throws(() => O._internal.certForm(b), (e) => e.code === 'invalid', JSON.stringify(b));
});

test('сообщения: проверка полей', () => {
  assert.deepStrictEqual(O._internal.messageForm({ teacherId: '_t1', theme: '  Пересдача  ', text: 'Здравствуйте, можно ли…' }),
    { teacherId: '_t1', theme: 'Пересдача', text: 'Здравствуйте, можно ли…' });
  for (const b of [{ theme: 'x', text: '1234567890' }, { teacherId: '_t', theme: '', text: '1234567890' }, { teacherId: '_t', theme: 'x', text: 'коротко' }, { teacherId: '_t', theme: 'x'.repeat(151), text: '1234567890' }]) {
    assert.throws(() => O._internal.messageForm(b), (e) => e.code === 'invalid');
  }
});

test('уведомления: первый снимок молчит, потом — только новое и по настройкам', () => {
  const sent = [];
  const n = new Notifier({ send: (u, html, o) => sent.push({ u, html, o }), appUrl: 'https://app.example/', now: () => Date.parse('2026-12-14T06:00:00Z') });
  // аттестации
  assert.strictEqual(n.observe(1, 'attestation', O._internal.mapAttestation(rawAtt(3))).length, 0);
  assert.strictEqual(n.observe(1, 'attestation', O._internal.mapAttestation(rawAtt(3))).length, 0);
  const ev = n.observe(1, 'attestation', O._internal.mapAttestation(rawAtt(2)));
  assert.strictEqual(ev.length, 1);
  assert.match(sent[0].html, /Аттестация №2, 3 семестр/);
  assert.match(sent[0].html, /Геодезия — <b>4<\/b>/);
  // кнопки: переход в приложение + настройки
  const flat = sent[0].o.buttons.flat();
  assert.ok(flat.every((b) => b.web_app && b.web_app.url.startsWith('https://app.example/?go=')));
  assert.ok(flat.some((b) => b.web_app.url.endsWith('go=notify')));

  // выключили вид — изменения запоминаются, но не присылаются
  n.setPrefs(1, { attestation: false });
  assert.strictEqual(n.observe(1, 'attestation', O._internal.mapAttestation(rawAtt(1))).length, 1);
  assert.strictEqual(sent.length, 1);

  // оценки: новая оценка
  const g = (mark) => ({ semesters: [{ n: 3, name: '3 семестр', items: [{ subject: 'Геодезия', kind: 'Экзамен', mark }] }] });
  n.observe(1, 'grades', g('—'));
  n.observe(1, 'grades', g(5));
  assert.match(sent[1].html, /Новая оценка в зачётке/);
  assert.match(sent[1].html, /Геодезия — <b>5<\/b>/);

  // справки: готово
  const d = (status, ready) => ({ history: [{ id: 9, type: 'Справка об обучении', status, ready, count: 1, email: false }] });
  n.observe(1, 'documents', d('Принята', false));
  n.observe(1, 'documents', d('Готово', true));
  assert.match(sent[2].html, /Справка об обучении — готова/);

  // ночью при «тихом режиме» — без звука
  const night = new Notifier({ send: (u, h, o) => sent.push({ o }), now: () => Date.parse('2026-12-14T18:30:00Z') }); // 01:30 НСК
  night.setPrefs(2, { quiet: true });
  night.send(2, null, 'x');
  assert.strictEqual(sent[sent.length - 1].o.silent, true);
  // без APP_URL — кнопок перехода нет
  assert.deepStrictEqual(night.rows([night.open('Открыть', 'home')]), []);
});

test('слежение без срока: не останавливается по времени', async () => {
  const { Watcher } = require('../server/watch');
  let t = 0; const stopped = []; let loads = 0;
  const w = new Watcher({ maxMs: 0, now: () => t, load: async () => { loads++; return {}; }, onItems: () => {}, onStop: (u, why) => stopped.push(why) });
  w.enable(5, { jar: [] });
  assert.strictEqual(w.until(5), null);
  t = 400 * 86400e3;
  await w.tick();
  assert.deepStrictEqual(stopped, []);
  assert.strictEqual(loads, 1);
  w.disable(5);
  assert.strictEqual(w.until(5), 0);
  w.stop();
});

test('уведомления: настройки и маршруты кнопок только из белого списка', () => {
  assert.deepStrictEqual(cleanPrefs({ grades: false, quiet: 'yes', evil: true }),
    { login: true, portfolio: true, grades: false, attestation: true, documents: true, receipts: true, quiet: false, watch: false, relogin: false });
  for (const ok of ['home', 'portfolio/12', 'portfolio/12/fix', 'study/book', 'notify']) assert.ok(ROUTE.test(ok), ok);
  for (const bad of ['javascript:x', 'portfolio/abc', '../', 'home?x=1', 'https://evil']) assert.ok(!ROUTE.test(bad), bad);
});
