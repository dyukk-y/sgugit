'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { SessionStore } = require('../server/sessions');
const { RateLimiter } = require('../server/ratelimit');

function store(t0 = 0) {
  let t = t0;
  const s = new SessionStore({ idleMs: 1000, maxMs: 5000, now: () => t });
  return { s, tick: (ms) => { t += ms; } };
}

test('сессия доступна только своему пользователю', () => {
  const { s } = store();
  const { id } = s.create(1, { jar: [{ name: 'token', value: 'abc' }] });
  assert.equal(s.get(id, 2), null);
  assert.deepEqual(s.get(id, 1).upstream.jar[0].value, 'abc');
  s.close();
});

test('данные в памяти зашифрованы', () => {
  const { s } = store();
  const { id } = s.create(1, { jar: [{ name: 'token', value: 'SECRET-COOKIE' }] });
  const rec = s.map.get(SessionStore.hashId(id));
  assert.equal(rec.blob.toString('utf8').includes('SECRET-COOKIE'), false);
  assert.equal(s.map.has(id), false, 'id не хранится в открытом виде');
  s.close();
});

test('сессия истекает по простою и по максимальному сроку', () => {
  const { s, tick } = store();
  const a = s.create(1, {});
  tick(1500);
  assert.equal(s.get(a.id, 1), null, 'простой');
  const b = s.create(1, {});
  for (let i = 0; i < 6; i++) { tick(900); s.get(b.id, 1); }
  assert.equal(s.get(b.id, 1), null, 'максимальный срок');
  s.close();
});

test('новый вход удаляет предыдущую сессию пользователя', () => {
  const { s } = store();
  const a = s.create(1, {});
  const b = s.create(1, {});
  assert.equal(s.get(a.id, 1), null);
  assert.ok(s.get(b.id, 1));
  assert.equal(s.size, 1);
  s.close();
});

test('выход удаляет сессию', () => {
  const { s } = store();
  const a = s.create(7, {});
  assert.equal(s.destroyUser(7), true);
  assert.equal(s.get(a.id, 7), null);
  s.close();
});

test('ограничитель частоты', () => {
  let t = 0;
  const rl = new RateLimiter({ limit: 2, windowMs: 1000, now: () => t });
  assert.ok(rl.take('u').ok);
  assert.ok(rl.take('u').ok);
  const r = rl.take('u');
  assert.equal(r.ok, false);
  assert.ok(r.retryAfter > 0);
  t += 1001;
  assert.ok(rl.take('u').ok);
  clearInterval(rl.timer);
});
