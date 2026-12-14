'use strict';
// Уведомления в чат с ботом: настройки по видам, сравнение снимков и кнопки.
//
// Что держим в памяти сервера (и ничего на диске):
//   - настройки уведомлений (галочки, без личных данных). Копия лежит в облаке Telegram
//     у самого пользователя, после перезапуска сервера приложение присылает их снова;
//   - снимки «что уже видели»: ключ → короткое значение (статус/оценка), без названий работ.
// Одно и то же изменение сообщаем один раз, кто бы его ни заметил: открытое приложение
// или фоновое слежение.
//
// Кнопки под сообщениями открывают мини-приложение сразу на нужном экране:
// web_app-кнопка с адресом APP_URL?go=<экран>. Работают только в личном чате с ботом.

const { escapeHtml: esc } = require('./telegram');
const portfolio = require('./portfolio');

const KINDS = ['login', 'portfolio', 'grades', 'attestation', 'documents', 'receipts'];
// watch — студент включал фоновое слежение: после перезапуска сервера приложение включит его снова;
// relogin — разрешил серверу входить заново, когда вуз закрыл сессию
const DEFAULT_PREFS = Object.freeze({ login: true, portfolio: true, grades: true, attestation: true, documents: true, receipts: true, quiet: false, watch: false, relogin: false });

function cleanPrefs(p) {
  const out = { ...DEFAULT_PREFS };
  if (p && typeof p === 'object') {
    for (const k of [...KINDS, 'quiet', 'watch', 'relogin']) if (typeof p[k] === 'boolean') out[k] = p[k];
  }
  return out;
}

// Экран мини-приложения, на который ведёт кнопка. Только из белого списка.
const ROUTE = /^(home|portfolio|portfolio\/\d{1,9}|portfolio\/\d{1,9}\/fix|study|study\/book|requests|notify|profile|privacy)$/;

function nskHour(t) {
  return Number(new Date(t).toLocaleString('en-GB', { timeZone: 'Asia/Novosibirsk', hour: '2-digit', hour12: false })) % 24;
}

const markText = (m) => (m == null || m === '' || m === '—' ? '' : String(m));

class Notifier {
  /**
   * @param {object} o
   * @param {(userId, html, {buttons, silent}) => void} o.send
   * @param {string} o.appUrl — https-адрес мини-приложения (для кнопок); пусто — без кнопок-переходов
   */
  constructor({ send, appUrl = '', now = Date.now }) {
    this.sendRaw = send; this.appUrl = appUrl; this.now = now;
    this.prefsMap = new Map();
    this.snaps = new Map(); // userId → { portfolio, grades, attestation, documents }
  }

  prefs(userId) { return this.prefsMap.get(userId) || { ...DEFAULT_PREFS }; }
  setPrefs(userId, p) { const v = cleanPrefs(p); this.prefsMap.set(userId, v); return v; }
  wants(userId, kind) { return this.prefs(userId)[kind] !== false; }

  forget(userId) { this.snaps.delete(userId); }

  // --- Кнопки ---
  open(text, route) {
    if (!this.appUrl || !ROUTE.test(route)) return null;
    const u = new URL(this.appUrl);
    u.searchParams.set('go', route);
    return { text, web_app: { url: u.toString() } };
  }

  link(text, url) { return { text, url }; }

  rows(...rows) {
    const out = rows.map((r) => r.filter(Boolean)).filter((r) => r.length);
    const settings = this.open('⚙️ Настроить уведомления', 'notify');
    if (settings) out.push([settings]);
    return out;
  }

  send(userId, kind, html, buttons) {
    if (kind && !this.wants(userId, kind)) return false;
    const quiet = this.prefs(userId).quiet;
    const h = nskHour(this.now());
    // Ночью (23:00–8:00 по Новосибирску) — без звука, если включено
    const silent = quiet && (h >= 23 || h < 8);
    this.sendRaw(userId, html, { buttons, silent });
    return true;
  }

  // --- Снимки и сравнение ---
  snap(userId) {
    let s = this.snaps.get(userId);
    if (!s) { s = {}; this.snaps.set(userId, s); }
    return s;
  }

  /** Свежие данные раздела → уведомления о том, что изменилось с прошлого раза. */
  observe(userId, kind, data) {
    if (data == null) return [];
    const s = this.snap(userId);
    const prev = s[kind];
    const fn = { portfolio: this.portfolioChanges, grades: this.gradeChanges, attestation: this.attestationChanges, documents: this.documentChanges }[kind];
    if (!fn) return [];
    const { snap, events } = fn.call(this, prev, data);
    s[kind] = snap;
    if (!prev) return []; // первый взгляд — только запоминаем
    for (const ev of events) this.send(userId, kind, ev.html, ev.buttons);
    return events;
  }

  portfolioChanges(prev, items) {
    const snap = portfolio.snapshot(items);
    const events = portfolio.changes(prev, items).map((ch) => {
      const it = ch.item;
      const where = [it.type, it.discipline].filter(Boolean).map(esc).join(' · ');
      const comment = ch.comment ? `\n\n💬 <i>${esc(ch.comment.slice(0, 1500))}</i>` : '';
      if (ch.kind === 'accepted') {
        const mark = markText(ch.mark) ? `\nОценка: <b>${esc(markText(ch.mark))}</b>` : '';
        return {
          html: `✅ <b>Работа принята</b>\n«${esc(it.title)}»${where ? `\n${where}` : ''}${mark}${comment}`,
          buttons: this.rows([this.open('Открыть работу', `portfolio/${it.id}`)]),
        };
      }
      return {
        html: `↩️ <b>Работу вернули на доработку</b>\n«${esc(it.title)}»${where ? `\n${where}` : ''}${comment || '\n\nКомментария нет.'}`,
        buttons: this.rows(
          [this.open('✏️ Исправить и отправить', `portfolio/${it.id}/fix`)],
          [this.open('Открыть работу', `portfolio/${it.id}`)],
        ),
      };
    });
    return { snap, events };
  }

  gradeChanges(prev, grades) {
    const snap = new Map();
    const fresh = [];
    for (const s of grades.semesters || []) {
      for (const it of s.items) {
        const key = `${s.n}|${it.subject}|${it.kind}`;
        const m = markText(it.mark);
        snap.set(key, m);
        if (prev && m && prev.get(key) !== m) fresh.push({ sem: s.name, ...it, was: prev.get(key) || '' });
      }
    }
    if (!fresh.length) return { snap, events: [] };
    const lines = fresh.slice(0, 15).map((g) => `• ${esc(g.subject)} — <b>${esc(markText(g.mark))}</b> <i>(${esc(g.kind)}${g.was ? `, было ${esc(g.was)}` : ''})</i>`);
    return {
      snap,
      events: [{
        html: `🎓 <b>${fresh.length === 1 ? 'Новая оценка' : 'Новые оценки'} в зачётке</b>\n${lines.join('\n')}${fresh.length > 15 ? `\n…и ещё ${fresh.length - 15}` : ''}`,
        buttons: this.rows([this.open('Открыть зачётку', 'study/book')]),
      }],
    };
  }

  attestationChanges(prev, att) {
    const snap = new Map();
    const fresh = [];
    for (const s of att.semesters || []) {
      for (const d of s.disciplines) {
        for (const p of d.points) {
          const key = `${s.n}|${d.discipline}|${p.number}`;
          const v = `${markText(p.mark)}|${p.missLect}|${p.missPrac}`;
          snap.set(key, v);
          if (prev && markText(p.mark) && prev.get(key) !== v) fresh.push({ sem: s.n, number: p.number, discipline: d.discipline, ...p });
        }
      }
    }
    if (!fresh.length) return { snap, events: [] };
    // Одно сообщение на каждую аттестацию (номер), а не на каждую дисциплину
    const groups = new Map();
    for (const f of fresh) {
      const k = `${f.sem}|${f.number}`;
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(f);
    }
    const events = [...groups.values()].map((list) => {
      const na = list.filter((f) => f.mark === 'н/а').length;
      const lines = list.slice(0, 15).map((f) => {
        const miss = f.missLect || f.missPrac ? ` · пропуски ${f.missLect}/${f.missPrac}` : '';
        return `• ${esc(f.discipline)} — <b>${esc(markText(f.mark))}</b>${miss}`;
      });
      return {
        html: `📋 <b>Аттестация №${list[0].number}, ${list[0].sem} семестр</b>\n${lines.join('\n')}${list.length > 15 ? `\n…и ещё ${list.length - 15}` : ''}`
          + `${na ? `\n\n⚠️ Не аттестован по ${na} ${na === 1 ? 'дисциплине' : 'дисциплинам'}.` : ''}\n<i>Пропуски: лекции / практика.</i>`,
        buttons: this.rows([this.open('Открыть аттестации', 'study')]),
      };
    });
    return { snap, events };
  }

  documentChanges(prev, docs) {
    const snap = new Map();
    const events = [];
    for (const d of docs.history || []) {
      snap.set(d.id, d.status);
      const was = prev && prev.get(d.id);
      if (prev && was && was !== d.status && d.ready) {
        events.push({
          html: `📄 <b>${esc(d.type)} — готова</b>\n${d.count} шт.${d.email ? ', копия — на почту СГУГиТ' : ''}\nЗабрать: МИЦ, ауд. 319а, главный корпус.`,
          buttons: this.rows([this.open('Мои справки', 'requests')]),
        });
      }
    }
    return { snap, events };
  }
}

module.exports = { Notifier, DEFAULT_PREFS, KINDS, cleanPrefs, ROUTE, _internal: { nskHour } };
