'use strict';
// Прокси виджетов: /w/… уходит боту на 127.0.0.1:WIDGET_PORT, личный ключ — только правильного вида.
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');

const seen = [];
const upstream = http.createServer((req, res) => {
  seen.push({ url: req.url, key: req.headers['x-widget-key'], xff: req.headers['x-forwarded-for'] });
  res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  res.end('{"ok":true}');
});

let app;
let base;

test.before(async () => {
  await new Promise((r) => upstream.listen(0, '127.0.0.1', r));
  process.env.WIDGET_PORT = String(upstream.address().port);
  ({ server: app } = require('../server/index'));
  await new Promise((r) => app.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${app.address().port}`;
});

test.after(() => { app.close(); upstream.close(); });

test('ключ в заголовке доходит до бота', async () => {
  seen.length = 0;
  const r = await fetch(`${base}/w/s`, { headers: { 'X-Widget-Key': 'AbCdEfGh_123-xyz' } });
  assert.strictEqual(r.status, 200);
  assert.deepStrictEqual(await r.json(), { ok: true });
  assert.strictEqual(r.headers.get('cache-control'), 'no-store');
  assert.strictEqual(seen[0].url, '/w/s');
  assert.strictEqual(seen[0].key, 'AbCdEfGh_123-xyz');
  assert.ok(seen[0].xff);
});

test('заголовок неправильного вида не пересылается', async () => {
  for (const bad of ['короткий', 'a'.repeat(65), 'AbCdEfGh_123-xyz\r\nX: y', '../../etc/passwd________']) {
    seen.length = 0;
    await fetch(`${base}/w/s`, { headers: { 'X-Widget-Key': encodeURIComponent(bad) } }).catch(() => null);
    if (seen.length) assert.strictEqual(seen[0].key, undefined, bad);
  }
});

test('чужие пути и методы до бота не доходят', async () => {
  seen.length = 0;
  assert.strictEqual((await fetch(`${base}/w/a/b`)).status, 404);
  assert.strictEqual((await fetch(`${base}/w/${'a'.repeat(65)}`)).status, 404);
  assert.strictEqual((await fetch(`${base}/w/s`, { method: 'POST' })).status, 405);
  assert.strictEqual(seen.length, 0);
});

test('старый способ — ключ в адресе — работает', async () => {
  seen.length = 0;
  const r = await fetch(`${base}/w/AbCdEfGh_123-xyz`);
  assert.strictEqual(r.status, 200);
  assert.strictEqual(seen[0].url, '/w/AbCdEfGh_123-xyz');
});
