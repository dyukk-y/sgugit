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

async function run({ inWidget }) {
  const sent = [];
  class Request {
    constructor(url) { this.url = url; let h = {}; Object.defineProperty(this, 'headers', { get: () => ({ ...h }), set: (v) => { h = { ...v }; } }); }
    async loadJSON() { sent.push({ url: this.url, headers: this.headers }); this.response = { statusCode: 200 }; return payload(new Date()); }
    async loadImage() { sent.push({ url: this.url, headers: this.headers }); this.response = { statusCode: 404 }; throw new Error('no_bg'); }
    async loadString() { return ''; }
  }
  const files = new Map();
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
    config: { runsInWidget: inWidget, runsInApp: !inWidget, widgetFamily: 'medium' },
    args: { widgetParameter: null },
    Script: { setWidget() {}, complete() {} },
    Alert: class { addAction() {} addCancelAction() {} addDestructiveAction() {} addTextField() {} async presentAlert() { return -1; } async presentSheet() { return 1; } },
    QuickLook: { present: async () => {} }, Safari: { open() {} },
  };
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  await new AsyncFunction(...Object.keys(env), SRC)(...Object.values(env));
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
