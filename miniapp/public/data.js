// Тексты интерфейса и вымышленные данные для демо-режима.

window.APP = {
  meta: {
    title: '@SgugitScheduleBot',
    tag: 'неофициально · для @SgugitScheduleBot',
    disclaimer: [
      'Неофициальный сервис. Не связан с СГУГиТ и не заменяет официальный личный кабинет.',
      'Пароль не хранится на сервере; с автовходом он лежит только на вашем телефоне в зашифрованном виде. Данные кабинета не сохраняются и не передаются третьим лицам.',
      'Исключение — если вы сами включили «Входить заново самому»: тогда, пока функция включена, зашифрованный пароль держится ещё и в памяти сервера, чтобы уведомления не прерывались.',
      'Если что-то не совпадает, верным считается официальный кабинет и деканат.',
    ],
  },

  student: {
    firstName: 'Иван',
    lastName: 'Петров',
    middleName: 'Сергеевич',
    group: 'ПГ-21',
    institute: 'Институт геодезии и менеджмента',
    direction: '21.03.03 Геодезия и дистанционное зондирование',
    course: 3,
    form: 'Очная',
    basis: 'Бюджет',
    recordBook: '210417',
    email: 'student@example.ru',
  },

  // Портфолио: та же структура, что отдаёт сервер (/api/portfolio)
  portfolio: (() => {
    const T = { smirnov: 'Смирнов Алексей Викторович', kuz: 'Кузнецова Елена Николаевна', volkov: 'Волков Дмитрий Игоревич', morozov: 'Морозов Павел Романович' };
    const f = (id, name) => ({ id, name, href: '' });
    return {
      workTypes: [
        { id: 6, name: 'Лабораторная работа' }, { id: 5, name: 'Курсовая работа' }, { id: 7, name: 'Расчетно-графическая работа' },
        { id: 4, name: 'Реферат' }, { id: 3, name: 'Контрольная работа' }, { id: 8, name: 'Отчёты по практике' }, { id: 1, name: 'Другое' },
      ],
      achievementTypes: [
        { id: 10, name: 'Учебная' }, { id: 11, name: 'Научно-исследовательская' }, { id: 12, name: 'Общественная' },
        { id: 13, name: 'Спортивная' }, { id: 14, name: 'Культурно-творческая' }, { id: 15, name: 'Другое' },
      ],
      disciplines: [
        { id: 101, name: 'Геодезия', teacherId: 't1', teacher: T.smirnov, semester: 3, current: true },
        { id: 102, name: 'Высшая математика', teacherId: 't2', teacher: T.kuz, semester: 3, current: true },
        { id: 103, name: 'Картография', teacherId: 't3', teacher: T.volkov, semester: 3, current: true },
        { id: 104, name: 'ГИС-технологии', teacherId: 't4', teacher: T.morozov, semester: 2, current: false },
      ],
      teachers: [
        { id: 't3', name: T.volkov }, { id: 't2', name: T.kuz }, { id: 't4', name: T.morozov }, { id: 't1', name: T.smirnov },
      ],
      limits: { fileBytes: 20971520, totalBytes: 52428800, files: 10, title: 300, description: 3000 },
      watching: false,
      watchUntil: null,
      items: [
        {
          id: 9005, section: 'work', title: 'Уравнивание нивелирного хода IV класса', description: 'Расчёт невязок и уравнивание хода, оценка точности.',
          type: 'Лабораторная работа', typeId: 6, discipline: 'Геодезия', disciplineId: 101, teacher: T.smirnov, teacherId: 't1',
          createdAt: '2026-12-08T21:40', status: 'returned', mark: null,
          comment: 'В таблице превышений перепутаны знаки на станциях 4–6. Пересчитайте невязку и приложите исправленную ведомость.',
          files: [f(1, 'Нивелирный ход.xlsx'), f(2, 'Отчёт ЛР5.pdf')],
          history: [
            { at: '2026-12-08T21:40', kind: 'sent', comment: '', mark: null, files: [f(1, 'Нивелирный ход.xlsx'), f(2, 'Отчёт ЛР5.pdf')] },
            { at: '2026-12-11T10:15', kind: 'returned', comment: 'В таблице превышений перепутаны знаки на станциях 4–6. Пересчитайте невязку и приложите исправленную ведомость.', mark: null, files: [] },
          ],
        },
        {
          id: 9004, section: 'work', title: 'Векторизация топографического плана 1:2000', description: 'Векторизация в nanoCAD, слои по условным знакам.',
          type: 'Лабораторная работа', typeId: 6, discipline: 'ГИС-технологии', disciplineId: 104, teacher: T.morozov, teacherId: 't4',
          createdAt: '2026-12-12T18:05', status: 'review', mark: null, comment: '',
          files: [f(3, 'План_векторизация.dwg')],
          history: [{ at: '2026-12-12T18:05', kind: 'sent', comment: '', mark: null, files: [f(3, 'План_векторизация.dwg')] }],
        },
        {
          id: 9003, section: 'work', title: 'Прямая и обратная геодезические задачи', description: 'Решение задач по вариантам 1–10.',
          type: 'Расчетно-графическая работа', typeId: 7, discipline: 'Геодезия', disciplineId: 101, teacher: T.smirnov, teacherId: 't1',
          createdAt: '2026-11-02T19:30', status: 'accepted', mark: 5, comment: '',
          files: [f(4, 'РГР1.pdf')],
          history: [
            { at: '2026-11-02T19:30', kind: 'sent', comment: '', mark: null, files: [f(4, 'РГР1.pdf')] },
            { at: '2026-11-05T09:12', kind: 'accepted', comment: 'Аккуратно, без замечаний.', mark: 5, files: [] },
          ],
        },
        {
          id: 9002, section: 'work', title: 'Изображение рельефа на топографических картах', description: 'Горизонтали, бергштрихи, отметки высот.',
          type: 'Реферат', typeId: 4, discipline: 'Картография', disciplineId: 103, teacher: T.volkov, teacherId: 't3',
          createdAt: '2026-10-14T22:10', status: 'accepted', mark: 'зач', comment: '',
          files: [f(5, 'Реферат_рельеф.docx')],
          history: [
            { at: '2026-10-14T22:10', kind: 'sent', comment: '', mark: null, files: [f(5, 'Реферат_рельеф.docx')] },
            { at: '2026-10-20T13:00', kind: 'accepted', comment: '', mark: 'зач', files: [] },
          ],
        },
        {
          id: 9001, section: 'work', title: 'Поверки нивелира', description: 'Главное условие нивелира, угол i.',
          type: 'Лабораторная работа', typeId: 6, discipline: 'Геодезия', disciplineId: 101, teacher: T.smirnov, teacherId: 't1',
          createdAt: '2026-09-28T17:45', status: 'accepted', mark: 4, comment: '',
          files: [f(6, 'Поверки.pdf')],
          history: [
            { at: '2026-09-28T17:45', kind: 'sent', comment: '', mark: null, files: [f(6, 'Поверки.pdf')] },
            { at: '2026-10-02T11:30', kind: 'returned', comment: 'Не хватает журнала двойного нивелирования.', mark: null, files: [] },
            { at: '2026-10-03T20:00', kind: 'sent', comment: '', mark: null, files: [f(6, 'Поверки.pdf')] },
            { at: '2026-10-06T10:40', kind: 'accepted', comment: '', mark: 4, files: [] },
          ],
        },
        {
          id: 9006, section: 'achievement', title: 'Диплом II степени, олимпиада по геодезии', description: 'Межвузовская студенческая олимпиада.',
          type: 'Учебная', typeId: 10, discipline: '', disciplineId: null, teacher: '', teacherId: null,
          createdAt: '2026-05-20T12:00', status: 'accepted', mark: null, comment: '',
          files: [f(7, 'Диплом.jpg')],
          history: [
            { at: '2026-05-20T12:00', kind: 'sent', comment: '', mark: null, files: [f(7, 'Диплом.jpg')] },
            { at: '2026-05-25T15:20', kind: 'accepted', comment: '', mark: null, files: [] },
          ],
        },
      ],
    };
  })(),

  grades: {
    semesters: [
      {
        name: '4 семестр',
        items: [
          { subject: 'Геодезия', kind: 'Экзамен', mark: 5 },
          { subject: 'Высшая математика', kind: 'Экзамен', mark: 4 },
          { subject: 'Картография', kind: 'Экзамен', mark: 5 },
          { subject: 'Физика', kind: 'Экзамен', mark: 4 },
          { subject: 'Учебная геодезическая практика', kind: 'Дифзачёт', mark: 5 },
          { subject: 'Английский язык', kind: 'Зачёт', mark: 'зач' },
          { subject: 'Физическая культура', kind: 'Зачёт', mark: 'зач' },
        ],
      },
      {
        name: '3 семестр',
        items: [
          { subject: 'Геодезия', kind: 'Экзамен', mark: 4 },
          { subject: 'Высшая математика', kind: 'Экзамен', mark: 3 },
          { subject: 'Инженерная графика', kind: 'Дифзачёт', mark: 5 },
          { subject: 'Информатика', kind: 'Экзамен', mark: 5 },
          { subject: 'История России', kind: 'Зачёт', mark: 'зач' },
        ],
      },
    ],
  },

  // Академические задолженности. Пустой массив = долгов нет.
  debts: [],

  // Аттестации: та же структура, что отдаёт сервер (/api/data/attestation)
  attestation: (() => {
    const p = (number, date, mark, missLect, missPrac) => ({ number, date, mark, missLect, missPrac });
    const d = (discipline, teacher, teacherId, points) => ({
      discipline, teacher, teacherId, points,
      missLect: points.reduce((a, x) => a + x.missLect, 0), missPrac: points.reduce((a, x) => a + x.missPrac, 0),
    });
    const disciplines = [
      d('Высшая математика', 'Кузнецова Елена Николаевна', 't2', [p(1, '2026-10-12', 4, 2, 0), p(2, '2026-11-16', 3, 1, 2)]),
      d('Геодезия', 'Смирнов Алексей Викторович', 't1', [p(1, '2026-10-12', 5, 0, 0), p(2, '2026-11-16', 5, 0, 0)]),
      d('ГИС-технологии', 'Морозов Павел Романович', 't4', [p(1, '2026-10-12', 4, 0, 2), p(2, '2026-11-16', 4, 0, 0)]),
      d('Картография', 'Волков Дмитрий Игоревич', 't3', [p(1, '2026-10-12', 'н/а', 4, 2), p(2, '2026-11-16', 'н/а', 2, 4)]),
    ];
    return {
      semesters: [
        { course: 2, n: 3, name: '3 семестр', last: 2, missLect: 9, missPrac: 10, notAttested: 1, disciplines },
      ],
    };
  })(),

  // Справки: виды и история заявок (/api/data/documents)
  documents: {
    kinds: [
      { kind: 'teach', title: 'Справка об обучении', prepare: '3–4 рабочих дня', place: 'МИЦ, ауд. 319а, главный корпус', note: 'Для отсрочки в военкомате не подходит.', emailNote: 'Отправка на почту СГУГиТ — только для очно-заочной и заочной форм обучения.', emailDefault: false },
      { kind: 'step', title: 'Справка о выплате стипендии', prepare: '3–5 рабочих дней', place: 'МИЦ, ауд. 319а, главный корпус', note: '', emailNote: '', emailDefault: true },
    ],
    history: [
      { id: 2, type: 'Справка об обучении', status: 'Готово', ready: true, count: 2, email: false, createdAt: '2026-09-01T11:50' },
      { id: 1, type: 'Справка о выплате стипендии', status: 'Готово', ready: true, count: 1, email: true, createdAt: '2026-03-10T17:07' },
    ],
  },

  // Преподаватели для сообщений (/api/data/teachers)
  teachers: [
    { id: 't3', name: 'Волков Дмитрий Игоревич' }, { id: 't2', name: 'Кузнецова Елена Николаевна' },
    { id: 't4', name: 'Морозов Павел Романович' }, { id: 't1', name: 'Смирнов Алексей Викторович' },
  ],

  // Настройки уведомлений (/api/notify/settings)
  notify: {
    prefs: { login: true, portfolio: true, grades: true, attestation: true, documents: true, receipts: true, quiet: false },
    watching: false, paused: false, watchUntil: null, relogin: false, reloginAvailable: true,
  },
};
