'use strict';
// Разбор ответов кабинета. Данные вымышленные, структура — как у apprin.sgugit.ru.
const test = require('node:test');
const assert = require('node:assert');
const { _internal: S } = require('../server/sgugit');

const ref = (dependency, value) => ({ dependency, value });

const BOOK = {
  dependency: {
    discipline: [{ id: 10, name: 'Геодезия' }, { id: 11, name: 'Физика' }, { id: 12, name: 'Учебная практика' }, { id: 13, name: 'Философия' }],
    assessment: [{ id: 1, name: '5' }, { id: 2, name: '4' }, { id: 4, name: 'зачтено' }, { id: 0, name: '' }, { id: 9, name: '2' }],
    control_type: [{ id: 1, name: 'Экзамен' }, { id: 2, name: 'Зачет' }, { id: 3, name: 'Зачет с оценкой' }],
    type: [{ id: 1, name: 'Дисциплина' }, { id: 3, name: 'Практика' }],
  },
  book: {
    1: {
      1: [
        { discipline: ref('discipline', 10), control_type: ref('control_type', 1), assessment: ref('assessment', 1), type: ref('type', 1), date: '15.01.2026', zach_ed_count: 4 },
        { discipline: ref('discipline', 11), control_type: ref('control_type', 2), assessment: ref('assessment', 4), type: ref('type', 1), date: '10.01.2026' },
      ],
      2: [
        { discipline: ref('discipline', 12), control_type: ref('control_type', 3), assessment: ref('assessment', 2), type: ref('type', 3), date: '01.07.2026' },
        { discipline: ref('discipline', 13), control_type: ref('control_type', 1), assessment: ref('assessment', 9), type: ref('type', 1), date: '20.06.2026' },
      ],
    },
    2: {
      3: [
        { discipline: ref('discipline', 10), control_type: ref('control_type', 1), assessment: ref('assessment', 0), type: ref('type', 1), date: '' },
        { discipline: ref('discipline', 11), control_type: ref('control_type', 1), assessment: ref('assessment', 0), type: ref('type', 1), date: '05.12.2026' },
      ],
    },
  },
};

test('зачётка: справочники разворачиваются, семестры по убыванию', () => {
  const sems = S.mapBook(BOOK);
  assert.deepStrictEqual(sems.map((s) => s.n), [3, 2, 1]);
  const first = sems.find((s) => s.n === 1);
  assert.deepStrictEqual(first.items[0], { subject: 'Геодезия', kind: 'Экзамен', mark: 5, date: '2026-01-15', credits: 4 });
  assert.strictEqual(first.items[1].mark, 'зач');
  assert.strictEqual(first.items[1].kind, 'Зачёт');
  const second = sems.find((s) => s.n === 2);
  assert.strictEqual(second.items[0].kind, 'Дифзачёт');
  assert.strictEqual(second.items[0].subject, 'Учебная практика'); // «практика» уже в названии
  assert.strictEqual(sems[0].items[0].mark, null); // оценки ещё нет
});

test('задолженности: двойка, просроченная сдача и библиотека; будущая сдача — не долг', () => {
  const debts = S.findDebts(S.mapBook(BOOK), '2026-12-14', true);
  assert.deepStrictEqual(debts.map((d) => [d.subject, d.reason]), [
    ['Физика', 'нет оценки'],
    ['Философия', 'не сдано'],
    ['Библиотека', 'не возвращены книги'],
  ]);
  assert.strictEqual(S.findDebts(S.mapBook(BOOK), '2026-12-01', false).length, 1);
});

test('профиль: ФИО делится, HTML вычищается', () => {
  const p = S.mapProfile({ fio: 'Петров Иван Сергеевич', group_st: 'ПГ-21', course: 2, code: '21.05.04', specialty: 'Горное дело', institute: '<b>Институт</b>', st_book: '250001', library_dolg: false });
  assert.strictEqual(p.lastName, 'Петров');
  assert.strictEqual(p.firstName, 'Иван');
  assert.strictEqual(p.middleName, 'Сергеевич');
  assert.strictEqual(p.direction, '21.05.04 Горное дело');
  assert.strictEqual(p.institute, 'Институт');
  assert.strictEqual(p.libraryDebt, false);
});

test('оценки и даты нормализуются', () => {
  assert.strictEqual(S.normMark('4'), 4);
  assert.strictEqual(S.normMark('незачтено'), 'незач');
  assert.strictEqual(S.normMark('не явился'), 'незач');
  assert.strictEqual(S.normMark(''), null);
  assert.strictEqual(S.parseDate('05.12.2026'), '2026-12-05');
  assert.strictEqual(S.parseDate(''), null);
});

test('неизвестная ссылка в справочнике даёт пустую строку, а не падение', () => {
  const name = S.resolver({ discipline: [{ id: 1, name: 'А' }] });
  assert.strictEqual(name(ref('discipline', 99)), '');
  assert.strictEqual(name(ref('нет_такого', 1)), '');
  assert.strictEqual(name(null), '');
});
