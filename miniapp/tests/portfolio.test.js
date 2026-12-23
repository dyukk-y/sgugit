'use strict';
// Портфолио: данные вымышленные, структура — как у apprin.sgugit.ru/portfolio.
const test = require('node:test');
const assert = require('node:assert');
const P = require('../server/portfolio');
const { Watcher } = require('../server/watch');

const ref = (dependency, value) => ({ dependency, value });
const file = (id) => ({ id, name: `Работа ${id}.pdf`, href: `https://apprin.sgugit.ru/get_file/?razdel=portfolio&id=${id}&name=x` });

function resp(extra = {}) {
  return {
    status: 'ok',
    depends: {
      report_type: [{ id: 6, typeID: 1, name: 'Лабораторная работа' }, { id: 13, typeID: 2, name: 'Спортивная' }],
      discipline: [{ id: 101, name: 'Геодезия' }],
      teacher: [{ id: 'T1', name: 'Смирнов А. В.' }],
      assessment: [{ id: 0, name: '' }, { id: 1, name: '5' }, { id: 4, name: 'зачтено' }],
      hist_type: [{ id: 1, name: 'Студент отправил работу на проверку' }, { id: 2, name: 'Работа возвращена' }, { id: 3, name: 'Работа подтверждена' }],
      status: [{ id: 1, name: 'В процессе' }, { id: 2, name: 'Принято' }],
    },
    portfolio: {
      1: [
        {
          id: 11, name: 'Нивелирование', description: 'ЛР5', is_deactive: 0, date_create: '2026-12-01 10:00:00.000000',
          report_type: ref('report_type', 6), discipline: ref('discipline', 101), teacher: ref('teacher', 'T1'), status: ref('status', 1),
          history: [
            { date: '10:00 01.12.2026', hist_type: ref('hist_type', 1), assessment: ref('assessment', 0), comments: null, files: [file(1)] },
            { date: '09:30 03.12.2026', hist_type: ref('hist_type', 2), assessment: ref('assessment', 0), comments: 'Пересчитайте невязку', files: [] },
          ],
        },
        {
          id: 12, name: 'РГР', description: '', is_deactive: 0, date_create: '2026-11-01 10:00:00.000000',
          report_type: ref('report_type', 6), discipline: ref('discipline', 101), teacher: ref('teacher', 'T1'), status: ref('status', 2),
          history: [
            { date: '10:00 01.11.2026', hist_type: ref('hist_type', 1), assessment: ref('assessment', 0), comments: null, files: [file(2), { id: 9, name: 'evil', href: 'https://evil.example/x' }] },
            { date: '12:00 05.11.2026', hist_type: ref('hist_type', 3), assessment: ref('assessment', 1), comments: 'Хорошо', files: [] },
          ],
        },
        { id: 13, name: 'Скрытая', is_deactive: 1, history: [] },
      ],
      ...extra,
    },
  };
}

const DISC = {
  depends: { discipline: [{ id: 101, name: 'Геодезия' }, { id: 102, name: 'Физика' }], teacher: [{ id: 'T1', name: 'Смирнов А. В.' }, { id: 'T2', name: 'Иванова' }] },
  current: [{ discipline: ref('discipline', 101), teacher: ref('teacher', 'T1'), semester: 3 }],
  last: [{ current: [{ discipline: ref('discipline', 102), teacher: ref('teacher', 'T2'), semester: 1 }, { discipline: ref('discipline', 101), teacher: ref('teacher', 'T2'), semester: 2 }] }],
};

test('портфолио: статусы, замечание, оценка, файлы только из кабинета, скрытые убраны', () => {
  const d = P._internal.mapPortfolio(resp(), DISC);
  assert.deepStrictEqual(d.items.map((x) => x.id), [11, 12]);
  const [a, b] = d.items;
  assert.strictEqual(a.status, 'returned');
  assert.strictEqual(a.comment, 'Пересчитайте невязку');
  assert.strictEqual(a.discipline, 'Геодезия');
  assert.strictEqual(a.teacher, 'Смирнов А. В.');
  assert.deepStrictEqual(a.files.map((f) => f.id), [1]);
  assert.strictEqual(b.status, 'accepted');
  assert.strictEqual(b.mark, 5);
  assert.strictEqual(b.comment, ''); // у принятой — не «замечание»
  assert.deepStrictEqual(b.files.map((f) => f.id), [2]); // чужая ссылка отброшена
  assert.strictEqual(b.history[1].at, '2026-11-05T12:00');
  assert.deepStrictEqual(d.workTypes, [{ id: 6, name: 'Лабораторная работа' }]);
  assert.deepStrictEqual(d.achievementTypes, [{ id: 13, name: 'Спортивная' }]);
});

test('дисциплины студента: без повторов, свежий семестр и его преподаватель', () => {
  const list = P._internal.mapDisciplines(DISC);
  assert.deepStrictEqual(list.map((d) => [d.id, d.teacherId, d.current]), [[101, 'T1', true], [102, 'T2', false]]);
  assert.deepStrictEqual(P._internal.mapDisciplines(null), []);
});

test('уведомления: сообщаем только о принятии и возврате, один раз', () => {
  const items0 = P._internal.mapPortfolio(resp(), null).items;
  const snap = P.snapshot(items0);
  assert.deepStrictEqual(P.changes(null, items0), []); // первый снимок — без уведомлений
  assert.deepStrictEqual(P.changes(snap, items0), []);

  // Работу 11 приняли после исправления
  const r = resp();
  r.portfolio[1][0].history.push(
    { date: '20:00 04.12.2026', hist_type: ref('hist_type', 1), assessment: ref('assessment', 0), comments: null, files: [file(3)] },
    { date: '10:00 06.12.2026', hist_type: ref('hist_type', 3), assessment: ref('assessment', 4), comments: 'Принято', files: [] },
  );
  const items1 = P._internal.mapPortfolio(r, null).items;
  const ch = P.changes(snap, items1);
  assert.strictEqual(ch.length, 1);
  assert.strictEqual(ch[0].kind, 'accepted');
  assert.strictEqual(ch[0].mark, 'зач');
  assert.deepStrictEqual(P.changes(P.snapshot(items1), items1), []);
});

test('ссылки на файлы и имена файлов', () => {
  const ok = P._internal.isFileUrl;
  assert.ok(ok('https://apprin.sgugit.ru/get_file/?id=1'));
  assert.ok(!ok('http://apprin.sgugit.ru/get_file/?id=1'));
  assert.ok(!ok('https://apprin.sgugit.ru/portfolio'));
  assert.ok(!ok('https://apprin.sgugit.ru.evil.com/get_file/'));
  assert.strictEqual(P._internal.safeName('..\\..\\C:/x/отчёт?.pdf'), 'отчёт_.pdf');
  assert.strictEqual(P._internal.safeName(''), 'файл');
});

test('проверка файлов перед отправкой', () => {
  const MB = 1024 * 1024;
  const f = (size, name = 'a.pdf') => ({ name, size });
  assert.throws(() => P._internal.checkFiles([]), /хотя бы один/);
  assert.throws(() => P._internal.checkFiles([f(21 * MB)]), /20 МБ/);
  assert.throws(() => P._internal.checkFiles([f(0)]), /пустой/);
  assert.throws(() => P._internal.checkFiles([f(19 * MB), f(19 * MB), f(19 * MB)]), /50 МБ/);
  assert.throws(() => P._internal.checkFiles(Array.from({ length: 11 }, () => f(10))), /10 файлов/);
  assert.doesNotThrow(() => P._internal.checkFiles([f(5 * MB), f(5 * MB)]));
});

test('слежение: шифрует сессию, передаёт работы, останавливается при конце сессии и по сроку', async () => {
  let t = 0;
  const seen = [], stopped = [];
  let fail = null;
  const w = new Watcher({
    load: async (up) => { if (fail) throw fail; return [{ jar: up.jar }]; },
    onItems: (u, items) => seen.push([u, items[0].jar[0].value]),
    onStop: (u, why) => stopped.push([u, why]),
    maxMs: 1000, now: () => t,
  });
  w.enable(7, { jar: [{ name: 'ts', value: 'секрет' }] });
  assert.ok(!JSON.stringify([...w.map.values()].map((e) => e.blob.toString('latin1'))).includes('секрет'));
  await w.tick();
  assert.deepStrictEqual(seen, [[7, 'секрет']]);

  w.refresh(7, { jar: [{ name: 'ts', value: 'новый' }] });
  await w.tick();
  assert.deepStrictEqual(seen[1], [7, 'новый']);

  fail = Object.assign(new Error('x'), { code: 'upstream_expired' });
  await w.tick();
  assert.deepStrictEqual(stopped, [[7, 'upstream_expired']]);
  // На паузе: сессии вуза нет, но слежение продолжится после нового входа
  assert.ok(w.has(7) && w.paused(7));
  const before = seen.length;
  fail = null;
  await w.tick();
  assert.strictEqual(seen.length, before);
  w.refresh(7, { jar: [{ value: 'после входа' }] });
  assert.ok(!w.paused(7));
  await w.tick();
  assert.deepStrictEqual(seen[seen.length - 1], [7, 'после входа']);
  w.disable(7);

  fail = null;
  w.enable(8, { jar: [] });
  t = 2000;
  await w.tick();
  assert.deepStrictEqual(stopped[1], [8, 'expired']);
  w.stop();
});

// --- Отправка: ответ кабинета потерялся, а работа дошла ---
const sg = require('../server/sgugit');

function withCabinet(handler, fn) {
  const orig = sg.callApi;
  sg.callApi = handler;
  return Promise.resolve().then(fn).finally(() => { sg.callApi = orig; });
}
const lost = () => Object.assign(new sg.UpstreamError('unavailable', 'Сайт вуза не ответил вовремя'), { detail: 'timeout' });
const gateway = () => Object.assign(new sg.UpstreamError('bad_response', 'Сайт вуза ответил в неожиданном формате'), { unparsed: true });
const pdf = [{ name: 'лр.pdf', size: 3, blob: new Blob(['abc']) }];
const newWork = { section: 'work', typeId: 6, title: 'Теодолитный ход', description: 'ЛР6', disciplineId: 101, teacherId: 'T1' };

test('отправка: ответ потерялся, работа появилась в кабинете — это успех, а не ошибка', async () => {
  let reads = 0;
  let sends = 0;
  const r = await withCabinet(async (_up, _path, params) => {
    if (params.ru === 'student_get_portfolio') {
      reads++;
      if (reads === 1) return resp();
      const after = resp();
      after.portfolio[1].push({ id: 99, name: 'Теодолитный ход', is_deactive: 0, history: [] });
      return after;
    }
    sends++;
    throw lost();
  }, () => P.add({}, newWork, pdf));
  assert.strictEqual(r.ok, true);
  assert.strictEqual(sends, 1, 'повторно не отправляем — иначе в кабинете будет две одинаковые работы');
});

test('отправка: ответ потерялся и работы нет — честная ошибка с подсказкой проверить портфолио', async () => {
  await assert.rejects(
    P._internal.sendAndConfirm({}, async () => { throw gateway(); }, () => false, [0, 0]),
    (e) => e.code === 'unavailable' && /Откройте портфолио/.test(e.message),
  );
});

test('отправка: настоящая ошибка кабинета не прячется за проверкой', async () => {
  let checked = false;
  await assert.rejects(
    P._internal.sendAndConfirm({}, async () => { throw new sg.UpstreamError('bad_response', 'Сайт вуза: неверный формат файла'); },
      () => { checked = true; return true; }, [0]),
    /неверный формат файла/,
  );
  assert.strictEqual(checked, false);
});

test('отправка: кабинет молчит и при проверке — не падаем, а пробуем ещё раз', async () => {
  let reads = 0;
  const r = await withCabinet(async () => {
    reads++;
    if (reads === 1) throw lost();
    return resp();
  }, () => P._internal.sendAndConfirm({}, async () => { throw lost(); }, () => true, [0, 0]));
  assert.strictEqual(r.confirmed, true);
  assert.strictEqual(reads, 2);
});

test('исправление: ответ потерялся, в истории работы появился новый шаг — успех', async () => {
  let reads = 0;
  const r = await withCabinet(async (_up, _path, params) => {
    if (params.ru === 'student_get_portfolio') {
      reads++;
      const d = resp();
      if (reads > 1) d.portfolio[1][0].history.push({ date: '11:00 04.12.2026', hist_type: ref('hist_type', 1), assessment: ref('assessment', 0), comments: null, files: [file(5)] });
      return d;
    }
    throw gateway();
  }, () => P.resubmit({}, { id: 11, keepFileIds: [1] }, []));
  assert.strictEqual(r.ok, true);
  assert.strictEqual(r.title, 'Нивелирование');
});
