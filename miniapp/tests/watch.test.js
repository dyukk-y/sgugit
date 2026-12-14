'use strict';
// Фоновое слежение: короткие запросы, полная проверка и вход заново без студента.
const test = require('node:test');
const assert = require('node:assert');
const { Watcher } = require('../server/watch');

const expired = () => Object.assign(new Error('x'), { code: 'upstream_expired' });

test('между полными проверками — короткий запрос, полная раз в loadMs', async () => {
  let t = 0; let loads = 0; let pings = 0;
  const w = new Watcher({ maxMs: 0, now: () => t, tickMs: 5, loadMs: 15, load: async () => { loads++; return {}; }, ping: async () => { pings++; }, onItems: () => {}, onStop: () => {} });
  w.enable(1, { jar: [] });
  for (t = 5; t <= 30; t += 5) await w.tick();
  assert.strictEqual(loads, 2); // на 15 и на 30
  assert.strictEqual(pings, 4);
  w.stop();
});

test('сессия вуза закончилась: с разрешением входим заново без паузы', async () => {
  let t = 0; let dead = true; const stopped = []; const resumed = []; const seen = [];
  const w = new Watcher({
    maxMs: 0, now: () => t, tickMs: 5, loadMs: 15,
    load: async (up) => { if (dead && up.jar[0].value === 'старый') throw expired(); return { v: up.jar[0].value }; },
    ping: async (up) => { if (dead && up.jar[0].value === 'старый') throw expired(); },
    relogin: async () => ({ jar: [{ value: 'новый' }] }),
    onItems: (u, d) => seen.push(d.v), onStop: (u, why) => stopped.push(why), onResume: (u) => resumed.push(u),
  });
  w.enable(2, { jar: [{ value: 'старый' }] });
  t = 5; await w.tick();
  assert.deepStrictEqual(stopped, []);
  assert.ok(!w.paused(2));
  assert.deepStrictEqual(seen, ['новый']); // сразу после входа — полная проверка
  w.stop();
});

test('без разрешения — пауза и одно сообщение; разрешили позже — продолжает само', async () => {
  let t = 0; let allowed = false; const stopped = []; const resumed = [];
  const w = new Watcher({
    maxMs: 0, now: () => t, tickMs: 5, loadMs: 15,
    load: async (up) => { if (up.jar[0].value === 'старый') throw expired(); return {}; },
    ping: async (up) => { if (up.jar[0].value === 'старый') throw expired(); },
    relogin: async () => (allowed ? { jar: [{ value: 'новый' }] } : null),
    onItems: () => {}, onStop: (u, why) => stopped.push(why), onResume: (u) => resumed.push(u),
  });
  w.enable(3, { jar: [{ value: 'старый' }] });
  t = 5; await w.tick();
  t = 10; await w.tick();
  assert.deepStrictEqual(stopped, ['upstream_expired']); // не повторяем сообщение каждые 5 минут
  assert.ok(w.paused(3));
  allowed = true;
  t = 15; await w.tick();
  assert.ok(!w.paused(3));
  assert.deepStrictEqual(resumed, [3]);
  w.stop();
});

test('выключили слежение во время входа — не включается обратно', async () => {
  let t = 0; let w;
  w = new Watcher({
    maxMs: 0, now: () => t, tickMs: 5, loadMs: 15,
    load: async () => { throw expired(); }, ping: async () => { throw expired(); },
    relogin: async () => { w.disable(4); return { jar: [] }; },
    onItems: () => {}, onStop: () => {},
  });
  w.enable(4, { jar: [] });
  t = 5; await w.tick();
  assert.ok(!w.has(4));
  w.stop();
});
