'use strict';
// Журнал без персональных данных: никаких логинов, паролей, cookie, initData и тел запросов.
// Пишем только служебные события и технические ошибки.

const SECRET_PATTERNS = [
  /(d2|password|пароль)=[^&\s]*/gi,
  /(token|cookie|authorization|initData|hash)["']?\s*[=:]\s*["']?(?:Bearer\s+)?[^\s&"',;]+/gi,
];

function scrub(msg) {
  let s = String(msg);
  for (const re of SECRET_PATTERNS) s = s.replace(re, '$1=[скрыто]');
  return s.slice(0, 500);
}

function line(level, msg) {
  const ts = new Date().toISOString();
  const out = `${ts} ${level} ${scrub(msg)}`;
  if (level === 'ERROR') console.error(out);
  else console.log(out);
}

module.exports = {
  info: (m) => line('INFO', m),
  warn: (m) => line('WARN', m),
  error: (m) => line('ERROR', m),
  scrub,
};
