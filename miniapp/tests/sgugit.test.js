'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { _internal: u } = require('../server/sgugit');

test('запросы разрешены только на https://*.sgugit.ru', () => {
  assert.ok(u.isAllowedUrl('https://auth.sgugit.ru/auth/'));
  assert.ok(u.isAllowedUrl('https://sgugit.ru/'));
  assert.equal(u.isAllowedUrl('http://auth.sgugit.ru/'), false);
  assert.equal(u.isAllowedUrl('https://sgugit.ru.evil.com/'), false);
  assert.equal(u.isAllowedUrl('https://evilsgugit.ru/'), false);
  assert.equal(u.isAllowedUrl('https://127.0.0.1/'), false);
  assert.equal(u.isAllowedUrl('javascript:alert(1)'), false);
});

test('тело входа совпадает с официальной страницей и корректно кодирует спецсимволы', () => {
  const body = u.buildLoginBody('ivanov-ii', 'p&ss+w=rd%');
  const p = new URLSearchParams(body);
  assert.equal(p.get('d'), 'ivanov-ii');
  assert.equal(p.get('d2'), 'p&ss+w=rd%');
  assert.equal(p.get('h'), u.md5('ivanov-ii' + 'p&ss+w=rd%'));
  assert.equal(p.get('description'), 'Общая страница авторизации');
});

test('cookie принимаются только для доменов вуза', () => {
  const own = u.parseSetCookie('token=abc; Domain=.sgugit.ru; Path=/; HttpOnly', 'https://auth.sgugit.ru/auth/');
  assert.equal(own.domain, 'sgugit.ru');
  assert.equal(own.hostOnly, false);
  const foreign = u.parseSetCookie('x=1; Domain=evil.com', 'https://auth.sgugit.ru/auth/');
  assert.equal(foreign.domain, 'auth.sgugit.ru', 'чужой домен игнорируется');
  assert.equal(foreign.hostOnly, true);
});

test('cookie отправляются только подходящим адресам', () => {
  const jar = [
    { name: 'token', value: 'a', domain: 'sgugit.ru', hostOnly: false, path: '/' },
    { name: 'h', value: 'b', domain: 'auth.sgugit.ru', hostOnly: true, path: '/' },
  ];
  assert.equal(u.cookieHeader(jar, 'https://lk.sgugit.ru/x'), 'token=a');
  assert.equal(u.cookieHeader(jar, 'https://auth.sgugit.ru/x'), 'token=a; h=b');
});
