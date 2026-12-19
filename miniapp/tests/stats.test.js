'use strict';
// Отметки «открыл кабинет» / «вошёл» для статистики бота: что уходит и как часто.
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const { createCabinetStats, statsKey } = require('../server/stats');

const got = [];
const bot = http.createServer((req, res) => {
  const chunks = [];
  req.on('data', (c) => chunks.push(c));
  req.on('end', () => {
    got.push({ url: req.url, method: req.method, key: req.headers['x-internal-key'], body: JSON.parse(Buffer.concat(chunks).toString()) });
    res.writeHead(204); res.end();
  });
});
let port;
test.before(() => new Promise((r) => bot.listen(0, '127.0.0.1', () => { port = bot.address().port; r(); })));
test.after(() => bot.close());

const settle = () => new Promise((r) => setTimeout(r, 150));

test('ключ тот же, что считает бот (app/widget_server.internal_key)', () => {
  assert.strictEqual(statsKey('123:abc'), '527071b1e61eeb8cf51764efde8d928c73fecd68bf16f2fb0f7ec2c76649ae30');
});

test('уходит только ID и событие, повтор — не чаще раза в 10 минут', async () => {
  got.length = 0;
  let t = 1_000_000;
  const stats = createCabinetStats({ port, botToken: '123:abc', now: () => t });
  assert.strictEqual(stats.seen(42, 'open'), true);
  assert.strictEqual(stats.seen(42, 'open'), false);
  assert.strictEqual(stats.seen(42, 'login'), true);
  t += 10 * 60 * 1000;
  assert.strictEqual(stats.seen(42, 'open'), true);
  await settle();
  assert.deepStrictEqual(got.map((g) => g.body), [{ uid: 42, event: 'open' }, { uid: 42, event: 'login' }, { uid: 42, event: 'open' }]);
  for (const g of got) {
    assert.strictEqual(g.url, '/internal/cabinet');
    assert.strictEqual(g.method, 'POST');
    assert.strictEqual(g.key, statsKey('123:abc'));
  }
});

test('лишнее не отправляем: демо, без токена, чужие события и ID', async () => {
  got.length = 0;
  const off = createCabinetStats({ port, botToken: '123:abc', enabled: false });
  const noToken = createCabinetStats({ port, botToken: '' });
  const on = createCabinetStats({ port, botToken: '123:abc' });
  assert.strictEqual(off.seen(1, 'open'), false);
  assert.strictEqual(noToken.seen(1, 'open'), false);
  for (const [id, ev] of [[5, 'drop'], [0, 'open'], [-3, 'open'], ['x', 'open'], [1.5, 'open'], [2 ** 60, 'open']]) {
    assert.strictEqual(on.seen(id, ev), false, `${id} ${ev}`);
  }
  await settle();
  assert.strictEqual(got.length, 0);
});

test('бот недоступен — кабинет не падает', async () => {
  const stats = createCabinetStats({ port: 1, botToken: '123:abc' });
  assert.strictEqual(stats.seen(7, 'open'), true);
  await settle();
});
