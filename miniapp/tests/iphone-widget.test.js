'use strict';
// Скрипт виджета iPhone (widgets/iphone/sgugit-widget.js) в имитации Scriptable.
// Главное здесь — Request.headers: в Scriptable он отдаёт копию, поэтому правка
// req.headers["…"] после присваивания до сервера не доходит. Имитация ведёт себя так же.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const SRC = fs.readFileSync(path.join(__dirname, '../../widgets/iphone/sgugit-widget.js'), 'utf8');

class Color {
  constructor(hex, alpha = 1) { this.hex = hex; this.alpha = alpha; }
  static dynamic(light) { return light; }
  static white() { return new Color('#FFFFFF'); }
}
const Font = new Proxy({}, { get: () => (size) => ({ size }) });
class Node {
  constructor() { this.children = []; }
  addStack() { const s = new Node(); this.children.push(s); return s; }
  addText(text) { const t = { text }; for (const k of ['leftAlignText', 'centerAlignText', 'rightAlignText']) t[k] = () => {}; this.children.push(t); return t; }
  addDate(date) { const d = { date, applyTimerStyle() {}, applyTimeStyle() {}, applyRelativeStyle() {} }; this.children.push(d); return d; }
  addSpacer() {}
  addImage(img) { const i = { img }; this.children.push(i); return i; }
  layoutHorizontally() {} layoutVertically() {} topAlignContent() {} centerAlignContent() {} bottomAlignContent() {} setPadding() {}
}
class ListWidget extends Node { presentSmall() {} presentMedium() {} presentLarge() {} }
class DrawContext {
  constructor() { this.size = { width: 100, height: 100 }; }
  getImage() { return {}; }
}
for (const m of ['setFillColor', 'setStrokeColor', 'setLineWidth', 'setFont', 'setTextColor', 'addPath', 'strokePath', 'fillPath', 'fillRect', 'fillEllipse', 'drawText', 'drawImageInRect']) DrawContext.prototype[m] = () => {};
class Path {}
for (const m of ['move', 'addLine', 'closeSubpath', 'addRect', 'addRoundedRect', 'addEllipse']) Path.prototype[m] = () => {};

function payload(now) {
  const day = now.toISOString().slice(0, 10);
  return { v: 1, group: 'ИС-11', parity: 'нечётная', updated_at: now.toISOString(), hw_pending: 0, bg: 0,
    days: [{ date: day, lessons: [] }] };
}

const pad = (n) => String(n).padStart(2, '0');
const localDay = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const DAY = 86400e3;

// Ответ сервера с одной парой: через минуту после «сейчас», полтора часа.
function lessonPayload(updated, extra = {}) {
  const s = new Date(Date.now() + 60e3), e = new Date(s.getTime() + 95 * 60e3);
  return Object.assign({ v: 1, group: 'ИС-11', parity: 'нечётная', updated_at: updated.toISOString(), hw_pending: 0, bg: 0,
    days: [{ date: localDay(s), lessons: [{ num: 1, subject: 'Геодезия', kind: 'лекция', room: '301', teacher: '',
      start: '08:30', end: '10:05', starts_at: s.toISOString(), ends_at: e.toISOString(), status: 'ok' }] }] }, extra);
}

function texts(node, out = []) {
  for (const c of node.children || []) {
    if (typeof c.text === 'string') out.push(c.text);
    texts(c, out);
  }
  return out;
}

// net: 'ok' — сервер отвечает, 'down' — сети нет, 500 — сервер с ошибкой.
async function run({ inWidget, family = 'medium', net = 'ok', cache, answer }) {
  const sent = [];
  class Request {
    constructor(url) { this.url = url; let h = {}; Object.defineProperty(this, 'headers', { get: () => ({ ...h }), set: (v) => { h = { ...v }; } }); }
    async loadJSON() {
      sent.push({ url: this.url, headers: this.headers });
      if (net === 'down') throw new Error('The Internet connection appears to be offline.');
      if (net === 500) { this.response = { statusCode: 500 }; return { error: 'internal' }; }
      this.response = { statusCode: 200 };
      return answer || payload(new Date());
    }
    async loadImage() { sent.push({ url: this.url, headers: this.headers }); this.response = { statusCode: 404 }; throw new Error('no_bg'); }
    async loadString() { return ''; }
  }
  const files = new Map();
  if (cache) files.set('/d/sgugit-widget-cache.json', typeof cache === 'string' ? cache : JSON.stringify(cache));
  let widget = null;
  const env = {
    ListWidget, Color, Font, DrawContext, Path,
    Size: class { constructor(w, h) { this.width = w; this.height = h; } },
    Point: class { constructor(x, y) { this.x = x; this.y = y; } },
    Rect: class { constructor(x, y, w, h) { Object.assign(this, { x, y, width: w, height: h }); } },
    Image: { fromData: () => ({}) }, Data: { fromBase64String: () => ({}) },
    Device: { isUsingDarkAppearance: () => false, locale: () => 'ru_RU' },
    Request, K: 'AbCdEfGhIjKlMnOp',
    FileManager: { local: () => ({
      documentsDirectory: () => '/d', joinPath: (a, b) => `${a}/${b}`, fileExists: (p) => files.has(p),
      readString: (p) => files.get(p), writeString: (p, s) => files.set(p, s), remove: (p) => files.delete(p),
      writeImage: () => {}, readImage: () => null,
    }) },
    config: { runsInWidget: inWidget, runsInApp: !inWidget, widgetFamily: family },
    args: { widgetParameter: null },
    Script: { setWidget(w) { widget = w; }, complete() {} },
    Alert: class { addAction() {} addCancelAction() {} addDestructiveAction() {} addTextField() {} async presentAlert() { return -1; } async presentSheet() { return 1; } },
    QuickLook: { present: async () => {} }, Safari: { open() {} },
  };
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  await new AsyncFunction(...Object.keys(env), SRC)(...Object.values(env));
  sent.widget = widget;
  sent.files = files;
  sent.texts = widget ? texts(widget) : [];
  return sent;
}

test('виджет на экране сообщает «стою на экране» — заголовок доходит до сервера', async () => {
  const sent = await run({ inWidget: true });
  const schedule = sent.find((r) => r.url.endsWith('/w/s'));
  assert.ok(schedule, 'расписание запрошено');
  assert.strictEqual(schedule.headers['X-Widget-Placed'], '1');
  assert.strictEqual(schedule.headers['X-Widget-Key'], 'AbCdEfGhIjKlMnOp');
  assert.ok(schedule.headers['X-Widget-Version']);
});

test('запуск в приложении Scriptable — не «на экране»', async () => {
  const sent = await run({ inWidget: false });
  const schedule = sent.find((r) => r.url.endsWith('/w/s'));
  assert.ok(schedule);
  assert.strictEqual(schedule.headers['X-Widget-Placed'], undefined);
  assert.strictEqual(schedule.headers['X-Widget-Key'], 'AbCdEfGhIjKlMnOp');
});

test('в скрипте нет правок req.headers[…] после присваивания', () => {
  assert.doesNotMatch(SRC, /\.headers\[[^\]]+\]\s*=/);
});

// ── Без интернета ───────────────────────────────────────────

test('сеть есть: расписание сохраняется на телефон с отметкой времени', async () => {
  const before = Date.now();
  const r = await run({ inWidget: true, answer: lessonPayload(new Date()) });
  const saved = JSON.parse(r.files.get('/d/sgugit-widget-cache.json'));
  assert.strictEqual(saved.group, 'ИС-11');
  assert.ok(Date.parse(saved.saved_at) >= before - 1000);
  assert.ok(!r.texts.includes('без сети'));
  assert.ok(r.texts.includes('Геодезия'));
});

test('сети нет: виджет показывает сохранённое расписание, серое «без сети», неделя сменилась сама', async () => {
  const lessonStart = new Date(Date.now() + 60e3);
  const cache = lessonPayload(new Date(lessonStart.getTime() - 7 * DAY));
  cache.saved_at = cache.updated_at;
  cache.horizon = localDay(new Date(Date.now() + 7 * DAY));
  for (const net of ['down', 500]) {
    const r = await run({ inWidget: true, family: 'large', net, cache });
    assert.ok(r.texts.includes('Геодезия'), `пара на месте (${net})`);
    assert.ok(r.texts.includes('без сети'), `пометка «без сети» (${net})`);
    assert.ok(r.texts.includes('ИС-11, чётная неделя'), `неделя сменилась: ${r.texts.join(' | ')}`);
    assert.ok(!r.texts.includes('нет сети'));
    // Без сети iOS просят заглянуть не позже чем через 15 минут — интернет появится, виджет обновится.
    assert.ok(r.widget.refreshAfterDate.getTime() <= Date.now() + 15 * 60e3 + 10e3);
  }
});

test('сеть вернулась — сразу свежее расписание, без пометки', async () => {
  const cache = lessonPayload(new Date(Date.now() - 3 * DAY));
  const fresh = lessonPayload(new Date());
  fresh.days[0].lessons[0].room = '418';
  const r = await run({ inWidget: true, net: 'ok', cache, answer: fresh });
  assert.ok(r.texts.includes('418'));
  assert.ok(!r.texts.includes('без сети'));
  assert.strictEqual(JSON.parse(r.files.get('/d/sgugit-widget-cache.json')).days[0].lessons[0].room, '418');
});

test('сохранённые дни кончились — «Расписание устарело» с датой, а не «пар нет»', async () => {
  const old = lessonPayload(new Date(Date.now() - 20 * DAY));
  old.days = [];
  old.saved_at = old.updated_at;
  old.horizon = localDay(new Date(Date.now() - 6 * DAY));
  const r = await run({ inWidget: true, net: 'down', cache: old });
  assert.ok(r.texts.includes('Расписание устарело'), r.texts.join(' | '));
  assert.ok(r.texts.some((t) => t.startsWith('Нет связи с сервером бота с ')));
});

test('без сети и без horizon: старый формат кеша работает, предел — 14 дней от ответа', async () => {
  const cache = lessonPayload(new Date(Date.now() - 2 * DAY));   // без saved_at и horizon, как в v8
  const r = await run({ inWidget: true, net: 'down', cache });
  assert.ok(r.texts.includes('Геодезия'));
  assert.ok(r.texts.includes('без сети'));
});

test('без сети: пусто впереди — пишет, до какого дня расписание сохранено', async () => {
  const cache = lessonPayload(new Date(Date.now() - 10 * DAY));
  cache.days = [];
  cache.horizon = localDay(new Date(Date.now() + 4 * DAY));
  const r = await run({ inWidget: true, net: 'down', cache });
  assert.ok(r.texts.includes('Пар нет'));
  assert.ok(r.texts.some((t) => /^до \d+ [а-я]+$/.test(t)), r.texts.join(' | '));
});

test('без сети: копия старше 30 дней, битая или «из будущего» — не показывается', async () => {
  const ancient = lessonPayload(new Date(Date.now() - 40 * DAY));
  let r = await run({ inWidget: true, net: 'down', cache: ancient });
  assert.ok(r.texts.includes('Расписание устарело'));
  r = await run({ inWidget: true, net: 'down', cache: '{битый' });
  assert.ok(r.texts.includes('Расписание не загрузилось'));
  r = await run({ inWidget: true, net: 'down', cache: lessonPayload(new Date(Date.now() + 5 * DAY)) });
  assert.ok(!r.texts.includes('Геодезия'));
  r = await run({ inWidget: true, net: 'down' });
  assert.ok(r.texts.includes('Расписание не загрузилось'));
  assert.ok(r.widget.refreshAfterDate.getTime() <= Date.now() + 15 * 60e3 + 10e3);
});
