'use strict';
// Прокси виджетов: /w/… уходит боту на 127.0.0.1:WIDGET_PORT, личный ключ — только правильного вида.
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');

const seen = [];
// «Фото» для фона: все 256 значений байта, чтобы заметить любую перекодировку по дороге.
const PHOTO = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff]), Buffer.alloc(400 * 1024, 0).map((_, i) => i % 256)]);
const upstream = http.createServer((req, res) => {
  seen.push({ url: req.url, key: req.headers['x-widget-key'], xff: req.headers['x-forwarded-for'], placed: req.headers['x-widget-placed'], client: req.headers['x-widget-client'] });
  if (req.url === '/w/bg') {
    res.writeHead(200, { 'Content-Type': 'image/jpeg', 'Cache-Control': 'private, no-store' });
    return res.end(PHOTO);
  }
  if (req.url === '/w/huge') {
    res.writeHead(200, { 'Content-Type': 'image/jpeg' });
    return res.end(Buffer.alloc(1024 * 1024 + 1));
  }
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

test('фото для фона доходит байт в байт', async () => {
  const r = await fetch(`${base}/w/bg`, { headers: { 'X-Widget-Key': 'AbCdEfGh_123-xyz', 'Accept-Encoding': 'identity' } });
  assert.strictEqual(r.status, 200);
  assert.strictEqual(r.headers.get('content-type'), 'image/jpeg');
  assert.strictEqual(r.headers.get('cache-control'), 'private, no-store');
  assert.ok(Buffer.from(await r.arrayBuffer()).equals(PHOTO));
});

test('ответ больше 1 МБ не пересылается', async () => {
  const r = await fetch(`${base}/w/huge`);
  assert.strictEqual(r.status, 502);
});

test('«виджет на экране» пересылается только как «1»', async () => {
  const cases = [['1', '1'], ['true', undefined], ['11', undefined], [null, undefined]];
  for (const [sent, got] of cases) {
    seen.length = 0;
    const headers = { 'X-Widget-Key': 'AbCdEfGh_123-xyz' };
    if (sent !== null) headers['X-Widget-Placed'] = sent;
    await fetch(`${base}/w/s`, { headers });
    assert.strictEqual(seen[0].placed, got, String(sent));
  }
});

test('приложение Android представляется — пересылаем только правильный вид', async () => {
  const cases = [['android/4', 'android/4'], ['android/12', 'android/12'], ['ios/7', undefined],
    ['android/4; x', undefined], ['android/', undefined], [null, undefined]];
  for (const [sent, got] of cases) {
    seen.length = 0;
    const headers = { 'X-Widget-Key': 'AbCdEfGh_123-xyz' };
    if (sent !== null) headers['X-Widget-Client'] = sent;
    await fetch(`${base}/w/s`, { headers });
    assert.strictEqual(seen[0].client, got, String(sent));
  }
});
