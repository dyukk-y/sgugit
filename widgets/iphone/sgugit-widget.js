// Variables used by Scriptable.
// These must be at the very top of the file. Do not edit.
// icon-color: deep-green; icon-glyph: map-marker-alt;

// ─────────────────────────────────────────────────────────────
//  @SgugitScheduleBot — расписание СГУГиТ на экране iPhone
//  Приложение: Scriptable (бесплатно, App Store)
//
//  Главное на виджете — номер аудитории: его ищут глазами на бегу по
//  коридору. Время, предмет и вид занятия — под ним. Акцентом помечено
//  только то, что идёт сейчас, красным — изменения и отмены.
//
//  Устанавливать этот файл вручную не нужно: бот выдаёт короткий код
//  (⚙️ Настройки → 📱 Виджет на телефон → iPhone), код скачивает этот файл
//  с сервера бота и запускает. Так виджет обновляется у всех сам.
//
//  Parameter виджета (через пробел, можно пусто):
//    завтра  — показывать следующий учебный день
//    светлая / тёмная — тема (по умолчанию как в системе)
// ─────────────────────────────────────────────────────────────

// Личный ключ приходит из кода, который человек скопировал в боте (переменная K).
// Без ключа виджет показывает пример расписания.
const TOKEN = typeof K === "string" ? K : "";
const API = "https://example.com/w/";
const BOT = "SgugitScheduleBot";
const BOT_URL = `https://t.me/${BOT}`;

// ── Куда ведёт нажатие ──────────────────────────────────────
// Ссылки t.me/бот?start=… бот разбирает сам (app/bot/logic_user.open_from_widget):
//   d20261219 — расписание на этот день; если день уже прошёл или пары в нём
//               закончились, бот откроет ближайший день с парами;
//   dn        — бот сам выберет день: сегодня, если пары ещё будут, иначе следующий учебный;
//   hw        — список заданий;
//   menu      — главное меню.
const link = (payload) => `${BOT_URL}?start=${payload}`;
const dayLink = (key) => link(`d${key.replace(/-/g, "")}`);
const VERSION = 9;

const PARAM = String(args.widgetParameter || "").toLowerCase();

// ── Цвета ───────────────────────────────────────────────────
// Три ступени текста и один акцент — как на Android. Под текстом — геодезический
// рельеф: отмывка склонов и горизонтали цвета акцента. Своё фото человека — под
// затемнением, текст на нём белый (тема PHOTO).
const THEMES = {
  light: {
    bg: "#FFFFFF", ink: "#15171A", ink2: "#4A4F57", ink3: "#858B94", accent: "#0A7350", red: "#C8341A", rule: ["#15171A", 0.12],
    light: "#FFFFFF", shadow: "#15171A", hiA: 0.6, loA: 0.11, contourA: 0.22, indexA: 0.4, tintA: 0.06,
  },
  dark: {
    bg: "#1B1D20", ink: "#EEEFF1", ink2: "#B4B8BF", ink3: "#7F858E", accent: "#5CC79B", red: "#FF7A5E", rule: ["#EEEFF1", 0.16],
    light: "#FFFFFF", shadow: "#000000", hiA: 0.07, loA: 0.45, contourA: 0.24, indexA: 0.42, tintA: 0.07,
  },
};
const PHOTO = { bg: "#000000", ink: "#FFFFFF", ink2: ["#FFFFFF", 0.84], ink3: ["#FFFFFF", 0.66], accent: "#8BE8BE", red: "#FFA08A", rule: ["#FFFFFF", 0.28] };
const dark = /тёмн|темн|dark|ноч/.test(PARAM) ? true : /светл|light/.test(PARAM) ? false : Device.isUsingDarkAppearance();
const TH = dark ? THEMES.dark : THEMES.light;
const col = (h, a = 1) => (Array.isArray(h) ? new Color(h[0], h[1]) : new Color(h, a));
const colors = (t) => ({
  bg: col(t.bg), ink: col(t.ink), ink2: col(t.ink2), ink3: col(t.ink3),
  accent: col(t.accent), red: col(t.red), rule: col(t.rule),
});
let C = colors(TH);

function kindName(k) {
  k = (k || "").toLowerCase().trim();
  if (k.includes("лекц")) return "лекция";
  if (k.includes("лаб")) return "лабораторная";
  if (k.includes("практ")) return "практика";
  if (k.includes("семин")) return "семинар";
  return k || "занятие";
}

// ── Время и слова ───────────────────────────────────────────
const WD = ["воскресенье", "понедельник", "вторник", "среда", "четверг", "пятница", "суббота"];
const WD_ACC = ["в воскресенье", "в понедельник", "во вторник", "в среду", "в четверг", "в пятницу", "в субботу"];
const MON = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
const pad = (n) => String(n).padStart(2, "0");
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const hm = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const keyDate = (k) => { const [y, m, d] = k.split("-").map(Number); return new Date(y, m - 1, d); };
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

function dayName(key, now) {
  if (key === ymd(now)) return "сегодня";
  if (key === ymd(addDays(now, 1))) return "завтра";
  return WD_ACC[keyDate(key).getDay()];
}
const dayTitle = (key) => { const d = keyDate(key); return `${cap(WD[d.getDay()])}, ${d.getDate()} ${MON[d.getMonth()]}`; };
function plural(n, one, few, many) {
  const a = n % 10, b = n % 100;
  if (a === 1 && b !== 11) return `${n} ${one}`;
  if (a >= 2 && a <= 4 && (b < 12 || b > 14)) return `${n} ${few}`;
  return `${n} ${many}`;
}
const pairsN = (n) => plural(n, "пара", "пары", "пар");

const subj = (l) => l.short || l.subject || "Занятие";
const roomOf = (l) => (l.room || "").trim();

// ── Данные ──────────────────────────────────────────────────
const fm = FileManager.local();
const CACHE = fm.joinPath(fm.documentsDirectory(), "sgugit-widget-cache.json");

// Ключ уходит в заголовке X-Widget-Key, а не в адресе: адреса оседают в журналах прокси.
// Если какой-то прокси заголовок срежет (сервер ответит no_key), повторяем прежним способом.
async function fetchSchedule() {
  const ask = async (url, headers) => {
    const req = new Request(url);
    req.timeoutInterval = 10;
    // Заголовки — одним объектом: req.headers в Scriptable отдаёт копию, и правка
    // req.headers["…"] после присваивания до сервера не доходит.
    // X-Widget-Placed — виджет стоит на экране (а не запущен в приложении): бот предложит свой фон.
    const placed = config.runsInWidget ? { "X-Widget-Placed": "1" } : {};
    req.headers = Object.assign({ Accept: "application/json", "X-Widget-Version": String(VERSION) }, placed, headers);
    const json = await req.loadJSON();
    return { json, code: req.response ? req.response.statusCode : 0 };
  };
  let r = await ask(API + "s", { "X-Widget-Key": TOKEN });
  if (r.code === 400 && r.json && r.json.error === "no_key") r = await ask(API + encodeURIComponent(TOKEN), {});
  return r;
}

// Без сети виджет живёт на сохранённом ответе: сервер отдаёт пары на две недели вперёд
// (horizon), копия хранится 30 дней. При каждом обновлении виджет снова пробует сеть —
// как только она появится, расписание обновится само.
const KEEP_MS = 30 * 86400e3;
const AHEAD_DAYS = 14;

function readCache() {
  if (!fm.fileExists(CACHE)) return null;
  try {
    const data = JSON.parse(fm.readString(CACHE));
    if (!data || !Array.isArray(data.days)) return null;
    const saved = new Date(data.saved_at || data.updated_at).getTime();
    const age = Date.now() - saved;
    // Копия из «будущего» — часы телефона переводили; такой не верим.
    if (isNaN(saved) || age > KEEP_MS || age < -86400e3) return { stale: true, saved };
    return { data, saved };
  } catch (_) {
    return null;                              // битый файл — как будто копии нет
  }
}

async function loadData() {
  if (!TOKEN) return { data: demoData(new Date()), source: "demo" };
  try {
    const { json, code } = await fetchSchedule();
    if (code === 200 && json && json.message && typeof json.message.title === "string") {
      // Ключ отозван, бот остановлен или нет группы — старое расписание не показываем.
      if (fm.fileExists(CACHE)) fm.remove(CACHE);
      return { data: json, source: "live" };
    }
    if (code === 200 && json && Array.isArray(json.days)) {
      const saved = Date.now();
      try { fm.writeString(CACHE, JSON.stringify(Object.assign({}, json, { saved_at: new Date(saved).toISOString() }))); } catch (_) { /* нет места — покажем и так */ }
      return { data: json, source: "live", saved };
    }
    throw new Error(`HTTP ${code}`);
  } catch (e) {
    const c = readCache();
    if (c && c.data) return { data: c.data, source: "cache", saved: c.saved };
    const text = "Нет связи с сервером бота. Как только интернет появится, виджет обновится сам.";
    if (c && c.stale && !isNaN(c.saved)) {
      return { data: { message: { title: "Расписание устарело", text: `Нет связи с сервером бота с ${dayMonth(new Date(c.saved))}. Подключитесь к интернету — виджет обновится сам.` } }, source: "error" };
    }
    return { data: { message: { title: "Расписание не загрузилось", text } }, source: "error" };
  }
}

const dayMonth = (d) => `${d.getDate()} ${MON[d.getMonth()]}`;

// Последний день, который точно есть в сохранённом расписании: дальше без сети виджет не видит.
function coveredUntil(data, saved) {
  if (typeof data.horizon === "string" && /^\d{4}-\d{2}-\d{2}$/.test(data.horizon)) return data.horizon;
  const from = new Date(saved || data.updated_at);
  let until = isNaN(from) ? "" : ymd(addDays(from, AHEAD_DAYS));
  for (const d of data.days || []) if (typeof d.date === "string" && d.date > until) until = d.date;
  return until;
}

// «в ближайшие две недели»; без сети — до какого дня расписание сохранено.
function horizonText(data, source, saved, now) {
  if (source !== "cache") return "в ближайшие две недели";
  const until = coveredUntil(data, saved);
  if (!until || until >= ymd(addDays(now, AHEAD_DAYS - 1))) return "в ближайшие две недели";
  return `до ${dayMonth(keyDate(until))}`;
}

// Чётность недели сервер называет на день ответа. Каждый понедельник она меняется —
// считаем сами, чтобы без сети и на следующей неделе подпись оставалась верной.
function parityOn(data, key) {
  const p = data.parity || "";
  const odd = p === "нечётная", even = p === "чётная";
  const from = new Date(data.updated_at);
  if ((!odd && !even) || !key || isNaN(from)) return p;
  const monday = (d) => { const x = new Date(d.getFullYear(), d.getMonth(), d.getDate()); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; };
  const weeks = Math.round((monday(keyDate(key)) - monday(from)) / (7 * 86400e3));
  return (Math.abs(weeks) % 2 === 1) !== odd ? "нечётная" : "чётная";
}

function buildModel(data, now) {
  const all = [];
  for (const d of data.days || []) {
    for (const l of d.lessons || []) {
      const s = new Date(l.starts_at), e = new Date(l.ends_at);
      if (isNaN(s) || isNaN(e)) continue;
      all.push(Object.assign({}, l, { date: d.date, s, e, off: l.status === "cancelled" }));
    }
  }
  all.sort((a, b) => a.s - b.s);
  const live = all.filter((l) => !l.off);
  const today = ymd(now);
  const current = live.find((l) => l.s <= now && now < l.e) || null;
  const next = live.find((l) => l.s > now) || null;
  const todayLeft = live.some((l) => l.date === today && l.e > now);
  const forceNext = /завтр|next/.test(PARAM);

  let day = todayLeft ? today : next ? next.date : today;
  if (forceNext) { const n = live.find((l) => l.date > today); day = n ? n.date : ymd(addDays(now, 1)); }
  const list = all.filter((l) => l.date === day);
  const hero = forceNext ? live.find((l) => l.date === day) || null : current || next;
  let state = "empty";
  if (hero) state = hero === current ? "now" : hero.date === today ? "next" : "later";
  const after = hero ? live.filter((l) => l.date === hero.date && l.s >= hero.e) : [];
  const nextDay = live.find((l) => l.date > day) || null;
  return { now, all, live, current, hero, after, list, day, today, state, nextDay };
}

function refreshDate(m) {
  const now = m.now.getTime();
  const marks = [now + 30 * 60e3];
  if (m.current) marks.push(m.current.e.getTime());
  const n = m.live.find((l) => l.s > m.now);
  if (n) marks.push(n.s.getTime());
  const midnight = new Date(m.now); midnight.setHours(24, 0, 30, 0);
  marks.push(midnight.getTime());
  return new Date(Math.max(Math.min(...marks) + 5e3, now + 60e3));
}

// Знак пункта геодезической сети (треугольник с точкой) — для экрана блокировки.
function drawPoint(ctx, cx, cy, size, color, lw) {
  const h = size * 0.866;
  const p = new Path();
  p.move(new Point(cx, cy - h * 0.62));
  p.addLine(new Point(cx + size / 2, cy + h * 0.38));
  p.addLine(new Point(cx - size / 2, cy + h * 0.38));
  p.closeSubpath();
  ctx.addPath(p);
  ctx.setStrokeColor(color);
  ctx.setLineWidth(lw);
  ctx.strokePath();
  const r = Math.max(1, size * 0.12);
  ctx.setFillColor(color);
  ctx.fillEllipse(new Rect(cx - r, cy - r, r * 2, r * 2));
}

let POINT_ICON = null;
function pointIcon() {
  if (POINT_ICON) return POINT_ICON;
  const ctx = new DrawContext();
  ctx.size = new Size(40, 40);
  ctx.opaque = false;
  ctx.respectScreenScale = true;
  drawPoint(ctx, 20, 21, 30, Color.white(), 3.6);
  POINT_ICON = ctx.getImage();
  return POINT_ICON;
}

// ── Геодезический рельеф ────────────────────────────────────
// Поле высот из нескольких холмов, медленно дышит со временем. Склоны освещены
// настоящим солнцем Новосибирска (ночью — условный свет с северо-запада), высоты
// чуть подкрашены акцентом, горизонтали — через 0,075, каждая пятая утолщённая.
// Та же модель, что Relief.java на Android.
const RAD = Math.PI / 180;
function rng(seed) { let s = seed >>> 0; return () => ((s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296); }
function seedOf(str) { let h = 2166136261; for (const ch of str) h = Math.imul(h ^ ch.charCodeAt(0), 16777619); return h >>> 0; }
const hexRgb = (h) => { const n = parseInt(h.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; };
const mixRgb = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);
const rgbHex = (c) => "#" + c.map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0")).join("");
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// Высота и азимут Солнца (упрощённые формулы NOAA), градусы; азимут от севера по часовой.
function sunPosition(date, lat = 55.03, lon = 82.92) {
  const d = date.getTime() / 86400000 - 10957.5;
  const g = (357.529 + 0.98560028 * d) * RAD;
  const q = 280.459 + 0.98564736 * d;
  const L = (q + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * RAD;
  const e = (23.439 - 0.00000036 * d) * RAD;
  const ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L));
  const dec = Math.asin(Math.sin(e) * Math.sin(L));
  const gmst = (((18.697374558 + 24.06570982441908 * d) % 24) + 24) % 24;
  const H = (gmst * 15 + lon) * RAD - ra;
  const phi = lat * RAD;
  const alt = Math.asin(Math.sin(phi) * Math.sin(dec) + Math.cos(phi) * Math.cos(dec) * Math.cos(H));
  const az = Math.atan2(-Math.sin(H), Math.tan(dec) * Math.cos(phi) - Math.sin(phi) * Math.cos(H));
  return { alt: alt / RAD, az: ((az / RAD) + 360) % 360 };
}

function terrain(W, H, seed, peak, t) {
  const r = rng(seed);
  const D = Math.max(W, H);
  const P = (a, b) => a + r() * (b - a);
  const hills = [{ x: peak.x * W, y: peak.y * H, a: 1, s: 0.3 * D, rx: 0.05 * D, ry: 0.04 * D, px: P(5, 9), py: P(6, 11), pa: P(7, 13), ph: r() * 6.28 }];
  for (let i = 0; i < 6; i++) {
    hills.push({ x: r() * W, y: r() * H, a: r() * 0.9 - 0.35, s: P(0.12, 0.4) * D, rx: P(0.08, 0.2) * D, ry: P(0.08, 0.2) * D, px: P(4, 14), py: P(4, 14), pa: P(5, 16), ph: r() * 6.28 });
  }
  const now = hills.map((h) => ({
    x: h.x + h.rx * Math.sin(t / h.px + h.ph),
    y: h.y + h.ry * Math.cos(t / h.py + h.ph * 1.3),
    a: h.a * (1 + 0.22 * Math.sin(t / h.pa + h.ph * 0.7)),
    s2: 2 * h.s * h.s,
  }));
  const k1 = r() * 6.28 + t / P(9, 17), k2 = r() * 6.28 + t / P(9, 17), f1 = P(2, 4), f2 = P(2, 4);
  return (x, y) => {
    let v = 0.07 * Math.sin((x / D) * f1 * 3.14 + k1) * Math.cos((y / D) * f2 * 3.14 + k2);
    for (const h of now) { const dx = x - h.x, dy = y - h.y; v += h.a * Math.exp(-(dx * dx + dy * dy) / h.s2); }
    return v;
  };
}

function contours(f, W, H, step, levels) {
  const nx = Math.ceil(W / step) + 1, ny = Math.ceil(H / step) + 1;
  const v = [];
  for (let j = 0; j < ny; j++) { const row = []; for (let i = 0; i < nx; i++) row.push(f(i * step, j * step)); v.push(row); }
  const out = levels.map(() => []);
  const lerp = (a, b, va, vb, L) => a + ((L - va) / (vb - va || 1e-9)) * (b - a);
  for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    const x = i * step, y = j * step;
    const a = v[j][i], b = v[j][i + 1], c = v[j + 1][i + 1], d = v[j + 1][i];
    levels.forEach((L, k) => {
      const idx = (a > L ? 8 : 0) | (b > L ? 4 : 0) | (c > L ? 2 : 0) | (d > L ? 1 : 0);
      if (idx === 0 || idx === 15) return;
      const top = [lerp(x, x + step, a, b, L), y], right = [x + step, lerp(y, y + step, b, c, L)];
      const bottom = [lerp(x, x + step, d, c, L), y + step], left = [x, lerp(y, y + step, a, d, L)];
      const S = {
        1: [[left, bottom]], 2: [[bottom, right]], 3: [[left, right]], 4: [[top, right]], 5: [[left, top], [bottom, right]],
        6: [[top, bottom]], 7: [[left, top]], 8: [[left, top]], 9: [[top, bottom]], 10: [[left, bottom], [top, right]],
        11: [[top, right]], 12: [[left, right]], 13: [[bottom, right]], 14: [[left, bottom]],
      }[idx];
      for (const s of S) out[k].push(s);
    });
  }
  return out;
}

function lighting(now) {
  const sun = sunPosition(now);
  let az = sun.az, alt = sun.alt, power = 1;
  if (sun.alt < -6) { az = 315; alt = 40; power = 0.4; }
  else if (sun.alt < 4) { const k = (sun.alt + 6) / 10; alt = Math.max(sun.alt, 8); power = 0.4 + 0.6 * k; }
  const el = Math.max(alt, 9) * RAD;
  return { Lx: Math.cos(el) * Math.sin(az * RAD), Ly: -Math.cos(el) * Math.cos(az * RAD), Lz: Math.sin(el), power };
}

// Размеры виджетов в pt (у разных iPhone чуть различаются — картинка растянется без искажений).
const LAYOUT = {
  small: { size: [158, 158], peak: [0.84, 0.14], label: false },
  medium: { size: [338, 158], peak: [0.9, 0.18], label: false },
  large: { size: [338, 354], peak: [0.84, 0.1], label: true },
};
const layoutOf = (family) => LAYOUT[family === "extraLarge" ? "large" : family] || LAYOUT.small;

function reliefBackground(family, now) {
  const L = layoutOf(family);
  const [W, H] = L.size;
  const f = terrain(W, H, seedOf(`sgugit-${family === "extraLarge" ? "large" : family}`), { x: L.peak[0], y: L.peak[1] }, now.getTime() / 3600e3);
  const light = lighting(now);
  const ctx = new DrawContext();
  ctx.size = new Size(W, H);
  ctx.opaque = true;
  ctx.respectScreenScale = true;
  const bg = hexRgb(TH.bg), accent = hexRgb(TH.accent), hi = hexRgb(TH.light), lo = hexRgb(TH.shadow);
  ctx.setFillColor(col(TH.bg));
  ctx.fillRect(new Rect(0, 0, W, H));

  // Отмывка: ячейки 2×2 pt, 8 ступеней высоты × 21 ступень света — по одному пути на цвет.
  // Слева, под текстом, спокойнее; к правому краю — в полную силу.
  try {
    const cs = 2, EX = 90, SH = 10, HB = 8;
    const paths = new Map();
    for (let y = 0; y < H; y += cs) for (let x = 0; x < W; x += cs) {
      const cx = x + cs / 2, cy = y + cs / 2;
      const v = f(cx, cy);
      const gx = (f(cx + 1, cy) - f(cx - 1, cy)) * EX / 2, gy = (f(cx, cy + 1) - f(cx, cy - 1)) * EX / 2;
      const dot = (-gx * light.Lx - gy * light.Ly + light.Lz) / Math.sqrt(gx * gx + gy * gy + 1);
      const calm = 0.35 + 0.65 * clamp((cx / W - 0.25) / 0.6, 0, 1);
      const sh = clamp(Math.round((dot - light.Lz) * light.power * calm * 16), -SH, SH);
      const tint = clamp(Math.round(clamp((v + 0.25) / 1.4, 0, 1) * calm * (HB - 1)), 0, HB - 1);
      const key = tint * (2 * SH + 1) + sh + SH;
      let p = paths.get(key);
      if (!p) { p = new Path(); paths.set(key, p); }
      p.addRect(new Rect(x, y, cs + 0.5, cs + 0.5));
    }
    for (const [key, p] of paths) {
      const tint = Math.floor(key / (2 * SH + 1)), sh = (key % (2 * SH + 1)) - SH;
      let c = mixRgb(bg, accent, (tint / (HB - 1)) * TH.tintA);
      const k = Math.abs(sh) / SH;
      c = sh > 0 ? mixRgb(c, hi, k * TH.hiA) : mixRgb(c, lo, k * TH.loA);
      ctx.addPath(p);
      ctx.setFillColor(new Color(rgbHex(c)));
      ctx.fillPath();
    }
  } catch (_) { /* не хватило ресурсов — рельеф без отмывки */ }

  const levels = [];
  for (let z = -0.6; z <= 1.3 + 1e-9; z += 0.075) levels.push(z);
  contours(f, W, H, 4, levels).forEach((segs, k) => {
    if (!segs.length) return;
    const index = k % 5 === 0;
    const p = new Path();
    for (const [a, b] of segs) { p.move(new Point(a[0], a[1])); p.addLine(new Point(b[0], b[1])); }
    ctx.addPath(p);
    ctx.setStrokeColor(col(TH.accent, index ? TH.indexA : TH.contourA));
    ctx.setLineWidth(index ? 1.1 : 0.65);
    ctx.strokePath();
  });

  if (L.label) {
    // Пункт ГГС с отметкой высоты — справа, между строкой состояния и номером аудитории.
    let best = { v: -9, x: L.peak[0] * W, y: L.peak[1] * H };
    for (let y = 94; y <= 118; y += 3) for (let x = W * 0.62; x <= W - 26; x += 3) {
      const v = f(x, y);
      if (v > best.v) best = { v, x, y };
    }
    drawPoint(ctx, best.x, best.y, 9, col(TH.ink, 0.7), 1.1);
    ctx.setFont(Font.semiboldSystemFont(8));
    ctx.setTextColor(col(TH.ink, 0.6));
    ctx.drawText((120 + best.v * 110).toFixed(1).replace(".", ","), new Point(best.x - 32, best.y - 4));
  }
  return ctx.getImage();
}

// ── Своё фото на фоне ───────────────────────────────────────
// Человек присылает фото боту; версию сервер пишет в расписании (поле bg), само фото
// отдаёт по ключу (GET /w/bg). Храним копию рядом с кешем расписания.
const BG_FILE = fm.joinPath(fm.documentsDirectory(), "sgugit-widget-bg.jpg");
const BG_VER = fm.joinPath(fm.documentsDirectory(), "sgugit-widget-bg.txt");

function dropPhoto() {
  for (const f of [BG_FILE, BG_VER]) if (fm.fileExists(f)) fm.remove(f);
}

function savedPhoto() {
  try { return fm.fileExists(BG_FILE) ? fm.readImage(BG_FILE) : null; } catch (_) { return null; }
}

async function loadPhoto(data, source) {
  if (!TOKEN || source === "demo" || data.message) return null;
  const ver = Math.max(0, Math.floor(Number(data.bg) || 0));
  if (ver === 0) {
    if (source === "live") dropPhoto();       // человек вернул рельеф
    return null;
  }
  const have = fm.fileExists(BG_VER) ? fm.readString(BG_VER).trim() : "";
  if (have === String(ver) || source !== "live") return savedPhoto();
  const req = new Request(API + "bg");
  req.timeoutInterval = 15;
  req.headers = { Accept: "image/jpeg", "X-Widget-Key": TOKEN, "X-Widget-Version": String(VERSION) };
  try {
    const img = await req.loadImage();
    const code = req.response ? req.response.statusCode : 0;
    if (code === 404) { dropPhoto(); return null; }
    if (code !== 200 || !img || !img.size || img.size.width < 1) throw new Error(`HTTP ${code}`);
    fm.writeImage(BG_FILE, img);
    fm.writeString(BG_VER, String(ver));
    return img;
  } catch (_) {
    if (req.response && req.response.statusCode === 404) { dropPhoto(); return null; }
    return savedPhoto();                      // нет сети — пока прежнее фото
  }
}

// Фото по центру с обрезкой краёв и затемнение сверху вниз 34 → 60 %, как на Android.
function photoBackground(family, photo) {
  const [W, H] = layoutOf(family).size;
  const ctx = new DrawContext();
  ctx.size = new Size(W, H);
  ctx.opaque = true;
  ctx.respectScreenScale = true;
  const k = Math.max(W / photo.size.width, H / photo.size.height);
  const pw = photo.size.width * k, ph = photo.size.height * k;
  ctx.drawImageInRect(photo, new Rect((W - pw) / 2, (H - ph) / 2, pw, ph));
  for (let y = 0; y < H; y += 1) {
    ctx.setFillColor(new Color("#000000", 0.34 + 0.26 * (y / H)));
    ctx.fillRect(new Rect(0, y, W, 1));
  }
  return ctx.getImage();
}

// ── Примитивы раскладки ─────────────────────────────────────
const F = {
  r: (s) => Font.systemFont(s), m: (s) => Font.mediumSystemFont(s), s: (s) => Font.semiboldSystemFont(s),
  b: (s) => Font.boldSystemFont(s), h: (s) => Font.heavySystemFont(s),
};
function T(parent, s, font, color, lines) {
  const t = parent.addText(String(s));
  t.font = font;
  t.textColor = color;
  if (lines) t.lineLimit = lines;
  return t;
}
function H(parent, spacing, align) {
  const s = parent.addStack();
  s.layoutHorizontally();
  if (align === "top") s.topAlignContent(); else if (align === "bottom") s.bottomAlignContent(); else s.centerAlignContent();
  if (spacing) s.spacing = spacing;
  return s;
}
function V(parent, spacing) {
  const s = parent.addStack();
  s.layoutVertically();
  if (spacing) s.spacing = spacing;
  return s;
}
function box(parent, w, h, color, r = 0) {
  const s = parent.addStack();
  s.size = new Size(w, h);
  if (color) s.backgroundColor = color;
  if (r) s.cornerRadius = r;
  return s;
}
const line = (parent, s, font, color, lines) => { const r = H(parent); const t = T(r, s, font, color, lines); r.addSpacer(); return t; };
function icon(parent, img, size, color) {
  const i = parent.addImage(img);
  i.imageSize = new Size(size, size);
  i.tintColor = color;
  return i;
}
function timer(parent, date, font, color) {
  const d = parent.addDate(date);
  d.applyTimerStyle();
  d.font = font;
  d.textColor = color;
  return d;
}

// ── Смысловые блоки ─────────────────────────────────────────
function stateText(m) {
  if (m.state === "now") return "Сейчас";
  if (m.state === "next") return "Далее";
  return cap(dayName(m.hero.date, m.now));
}
const stateColor = (m) => (m.state === "now" ? C.accent : m.state === "later" ? C.ink2 : C.ink);
const whenText = (m) => (m.state === "now" ? `до ${m.hero.end}` : `в ${m.hero.start}`);
const changedL = (l) => l.status === "changed" || l.status === "added";

// Пометка вместо подписи бота: «без сети» — показано сохранённое расписание. Оно верное
// (пары, время, чётность виджет считает сам), поэтому пометка спокойная, серая.
function status(data, source) {
  return source === "cache" ? ["без сети", C.ink3] : [null];
}

// ── Подпись бота: аватарка и @имя, серым и мелко ────────────
let AVATAR_IMG;
function avatarImage() {
  if (AVATAR_IMG === undefined) {
    try { AVATAR_IMG = Image.fromData(Data.fromBase64String(AVATAR_B64)); } catch (_) { AVATAR_IMG = null; }
  }
  return AVATAR_IMG;
}
function avatar(parent, size = 14) {
  const img = avatarImage();
  if (!img) return null;
  const i = parent.addImage(img);
  i.imageSize = new Size(size, size);
  i.cornerRadius = size / 2;
  return i;
}
function brand(parent, avatarOnly) {
  const r = H(parent, 4);
  r.centerAlignContent();
  avatar(r, 14);
  if (!avatarOnly) T(r, `@${BOT}`, F.m(10.5), C.ink3, 1).minimumScaleFactor = 0.85;
  return r;
}
// Угол виджета: «без сети», если показано сохранённое расписание, иначе подпись бота.
function corner(parent, data, source, avatarOnly) {
  const [st, sc] = status(data, source);
  if (st) return T(parent, st, F.m(10.5), sc, 1);
  return brand(parent, avatarOnly);
}

// Состояние слева, время справа; в узкой колонке — короче («до 10:05»).
function stateRow(parent, m, size, narrow) {
  const r = H(parent, 6);
  T(r, stateText(m), F.s(size), stateColor(m), 1);
  r.addSpacer();
  T(r, narrow ? whenText(m) : `${m.hero.start}–${m.hero.end}`, F.m(size), C.ink2, 1).minimumScaleFactor = 0.8;
  return r;
}

// Аудитория крупно: «ауд.» мелко и номер; название вместо номера — мельче.
function roomRow(parent, L, size) {
  const r = H(parent, Math.max(4, size * 0.12), "bottom");
  const room = roomOf(L) || "—";
  const isNum = /^\d/.test(room);
  const color = changedL(L) ? C.red : roomOf(L) ? C.ink : C.ink3;
  if (isNum) {
    const lab = V(r);
    T(lab, "ауд.", F.s(Math.max(11, size * 0.34)), C.ink2, 1);
    lab.addSpacer(size * 0.1);
    T(r, room, F.h(size), color, 1).minimumScaleFactor = 0.6;
  } else {
    T(r, room, F.b(size * 0.66), color, 1).minimumScaleFactor = 0.6;
  }
  r.addSpacer();
  return r;
}

const metaText = (L, teacher) => (teacher && L.teacher ? `${kindName(L.kind)}, ${L.teacher}` : kindName(L.kind));

// Главная пара: сверху «где» (состояние, время, аудитория), снизу «что» (предмет, вид занятия).
function heroBlock(parent, m, o) {
  const L = m.hero;
  stateRow(parent, m, o.label, o.narrow);
  parent.addSpacer(4);
  roomRow(parent, L, o.room);
  parent.addSpacer();
  line(parent, subj(L), F.b(o.subject), C.ink, o.lines).minimumScaleFactor = 0.78;
  parent.addSpacer(3);
  const b = H(parent, 6);
  T(b, metaText(L, false), F.m(o.meta), C.ink2, 1).minimumScaleFactor = 0.85;
  b.addSpacer();
  if (o.data) corner(b, o.data, o.source, true);
}

// ── Размеры ─────────────────────────────────────────────────
function small(w, m, data, source) {
  w.setPadding(14, 14, 14, 14);
  if (!m.hero) return emptyView(w, m, data, source, true);
  // Маленький виджет тесный: в углу только аватарка бота (или «без сети»).
  heroBlock(w, m, { label: 12.5, room: 36, subject: 14.5, lines: 3, meta: 11.5, narrow: true, data, source });
}

function medium(w, m, data, source) {
  w.setPadding(15, 16, 14, 16);
  if (!m.hero) return emptyView(w, m, data, source, false);
  const body = H(w, 14, "top");
  const a = V(body);
  a.url = dayLink(m.hero.date);
  a.size = new Size(152, 129);
  heroBlock(a, m, { label: 12.5, room: 38, subject: 15, lines: 2, meta: 11.5 });

  box(body, 1, 129, C.rule);

  const b = V(body, 0);
  b.size = new Size(0, 129);
  const rest = m.after.slice(0, 2);
  b.url = dayLink(!rest.length && m.nextDay ? m.nextDay.date : m.hero.date);
  line(b, rest.length ? (m.hero.date === m.today ? "Потом сегодня" : `Потом ${dayName(m.hero.date, m.now)}`) : "Больше пар нет", F.s(12.5), C.ink3, 1);
  b.addSpacer(7);
  for (const l of rest) {
    const r = H(b, 6);
    T(r, l.start, F.s(13), C.ink, 1);
    r.addSpacer();
    T(r, roomOf(l) || "—", F.b(13), changedL(l) ? C.red : C.ink, 1).minimumScaleFactor = 0.7;
    b.addSpacer(1);
    line(b, subj(l), F.r(12), C.ink2, 1);
    b.addSpacer(8);
  }
  if (!rest.length && m.nextDay) {
    line(b, `${cap(dayName(m.nextDay.date, m.now))} с ${m.nextDay.start}`, F.s(13), C.ink, 1);
    b.addSpacer(2);
    line(b, subj(m.nextDay), F.r(12), C.ink2, 2);
  }
  b.addSpacer();
  const foot = H(b);
  corner(foot, data, source, false);
  foot.addSpacer();
}

// Строка дня: время, предмет, аудитория; идущая пара отмечена полосой акцента.
function stationRow(parent, l, m) {
  const isNow = m.current === l;
  const dim = (!isNow && l.e <= m.now) || l.off;
  const r = H(parent, 8);
  r.url = dayLink(l.date);
  box(r, 3, 15, isNow ? C.accent : null, 1.5);
  const t = box(r, 40, 0);
  T(t, l.start, F.s(13), isNow ? C.ink : dim ? C.ink3 : C.ink2, 1);
  T(r, subj(l), isNow ? F.b(13.5) : F.m(13.5), dim ? C.ink3 : C.ink, 1).minimumScaleFactor = 0.85;
  r.addSpacer();
  if (l.off) { T(r, "отменена", F.m(12.5), C.ink3, 1); return; }
  const changed = changedL(l);
  T(r, roomOf(l) || "—", isNow || changed ? F.b(13) : F.s(13), changed ? C.red : dim ? C.ink3 : isNow ? C.ink : C.ink2, 1).minimumScaleFactor = 0.7;
}

function large(w, m, data, source) {
  w.setPadding(16, 16, 14, 16);
  const [st, sc] = status(data, source);
  const top = H(w, 8);
  T(top, dayTitle(m.hero ? m.day : m.today), F.b(16), C.ink, 1).minimumScaleFactor = 0.8;
  top.addSpacer();
  if (st) T(top, st, F.m(10.5), sc, 1);
  // Подпись бота — справа во второй строке: дата в первой остаётся во всю ширину.
  const parity = parityOn(data, m.hero ? m.day : m.today);
  const meta = [data.group, parity ? `${parity} неделя` : ""].filter(Boolean).join(", ");
  const second = H(w, 8);
  second.centerAlignContent();
  if (meta) T(second, meta, F.m(12), C.ink2, 1).minimumScaleFactor = 0.85;
  second.addSpacer();
  brand(second, false);

  if (!m.hero) {
    w.addSpacer();
    line(w, "Пар нет", F.b(24), C.ink);
    line(w, `${cap(m.horizon)} занятий не найдено`, F.m(13), C.ink2, 2);
    w.addSpacer();
    return;
  }

  const L = m.hero;
  w.addSpacer(14);
  stateRow(w, m, 13);
  w.addSpacer(4);
  roomRow(w, L, 46);
  w.addSpacer(4);
  line(w, subj(L), F.b(19), C.ink, 2).minimumScaleFactor = 0.78;
  w.addSpacer(3);
  line(w, metaText(L, true), F.m(12.5), C.ink2, 1);
  if (m.state === "now" || (m.state === "next" && L.s - m.now < 3 * 3600e3)) {
    w.addSpacer(3);
    const tr = H(w, 5);
    T(tr, m.state === "now" ? "До конца пары" : "До начала", F.m(12.5), C.ink2);
    timer(tr, m.state === "now" ? L.e : L.s, F.b(12.5), m.state === "now" ? C.accent : C.ink);
    tr.addSpacer();
  }
  if (changedL(L) && L.note) line(w, `Изменение: ${L.note}`, F.s(12), C.red, 1);

  w.addSpacer(10);
  box(w, 306, 1, C.rule);
  w.addSpacer(10);
  const j = V(w, 8);
  m.list.slice(0, 5).forEach((l) => stationRow(j, l, m));

  w.addSpacer();
  const bottom = H(w, 6);
  if (m.nextDay) {
    const cnt = m.live.filter((l) => l.date === m.nextDay.date).length;
    const nd = H(bottom);
    nd.url = dayLink(m.nextDay.date);
    T(nd, `${cap(dayName(m.nextDay.date, m.now))} ${pairsN(cnt)} с ${m.nextDay.start}`, F.m(12), C.ink2, 1).minimumScaleFactor = 0.85;
  }
  bottom.addSpacer();
  if (data.hw_pending) {
    const hw = H(bottom);
    hw.url = link("hw");
    T(hw, `Задания: ${data.hw_pending}`, F.m(12), C.ink2, 1);
  }
}

function emptyView(w, m, data, source, isSmall) {
  w.setPadding(14, 14, 14, 14);
  w.addSpacer();
  line(w, "Пар нет", F.b(isSmall ? 22 : 24), C.ink);
  line(w, m.horizon, F.m(12.5), C.ink2);
  w.addSpacer();
  const foot = H(w);
  if (isSmall) foot.addSpacer();
  corner(foot, data, source, isSmall);
  if (!isSmall) foot.addSpacer();
}

function messageView(w, msg, isSmall) {
  w.setPadding(14, 14, 14, 14);
  w.addSpacer();
  line(w, msg.title || "Откройте бота", F.b(isSmall ? 15 : 17), C.ink, 3);
  w.addSpacer(5);
  line(w, msg.text || "", F.r(isSmall ? 11.5 : 12.5), C.ink2, 5);
  w.addSpacer();
}

// ── Экран блокировки: цвет задаёт система ───────────────────
const WH = () => Color.white();
function accessoryRect(w, m) {
  const L = m.hero;
  if (!L) { line(w, "Пар нет", F.b(15), WH()); return; }
  const r1 = H(w, 4);
  icon(r1, pointIcon(), 11, WH());
  T(r1, roomOf(L) || "—", F.h(15), WH(), 1).minimumScaleFactor = 0.6;
  r1.addSpacer();
  T(r1, m.state === "later" ? `${dayName(L.date, m.now)} ${L.start}` : whenText(m), F.s(12.5), WH(), 1);
  line(w, subj(L), F.b(14), WH(), 1).minimumScaleFactor = 0.75;
  if (m.state === "now" || (m.state === "next" && L.s - m.now < 3 * 3600e3)) {
    const r = H(w, 4);
    T(r, m.state === "now" ? "До конца" : "До начала", F.m(12), WH()).textOpacity = 0.75;
    timer(r, m.state === "now" ? L.e : L.s, F.s(12), WH());
    r.addSpacer();
  } else {
    line(w, kindName(L.kind), F.m(12), WH(), 1).textOpacity = 0.75;
  }
}
function accessoryInline(w, m) {
  const L = m.hero;
  let s = "Пар нет";
  if (L) {
    if (m.state === "now") s = `${roomOf(L)} ${subj(L)} до ${L.end}`;
    else if (m.state === "next") s = `${L.start} ${roomOf(L)} ${subj(L)}`;
    else s = `${cap(dayName(L.date, m.now))} ${L.start} ${subj(L)}`;
  }
  const r = H(w, 4);
  icon(r, pointIcon(), 11, WH());
  T(r, s, F.m(12), WH(), 1);
}
function accessoryCircular(w, m) {
  w.addAccessoryWidgetBackground = true;
  const L = m.hero;
  const c = H(w);
  c.addSpacer();
  const v = V(c, 0);
  v.size = new Size(54, 0);
  c.addSpacer();
  const center = (fn) => { const r = H(v); r.addSpacer(); fn(r); r.addSpacer(); };
  if (!L) { center((r) => T(r, "—", F.b(18), WH())); return; }
  center((r) => icon(r, pointIcon(), 10, WH()));
  center((r) => { T(r, roomOf(L) || `${L.num}`, F.h(16), WH(), 1).minimumScaleFactor = 0.5; });
  center((r) => { const t = T(r, m.state === "now" ? L.end : L.start, F.s(10), WH(), 1); t.textOpacity = 0.8; t.minimumScaleFactor = 0.7; });
}

// ── Сборка ──────────────────────────────────────────────────
async function makeWidget(family) {
  family = family || "small";
  let { data, source, saved } = await loadData();
  const now = new Date();
  // Сохранённые дни кончились: дальше без сети виджет не видит — честно говорим об этом,
  // а не рисуем «пар нет».
  if (source === "cache" && !data.message) {
    const until = coveredUntil(data, saved);
    if (until && ymd(now) > until) {
      data = { message: { title: "Расписание устарело", text: `Нет связи с сервером бота с ${dayMonth(new Date(saved))}. Подключитесь к интернету — виджет обновится сам.` } };
    }
  }
  // Без сети просим iOS заглянуть пораньше: как только интернет появится, виджет обновится.
  const offline = source === "cache" || source === "error";
  const soon = (d) => (offline ? new Date(Math.min(d.getTime(), now.getTime() + 15 * 60e3)) : d);
  const w = new ListWidget();
  w.url = link("dn");
  const lock = family.startsWith("accessory");
  if (!lock) {
    w.backgroundColor = C.bg;
    let photo = null;
    try { photo = await loadPhoto(data, source); } catch (_) { photo = null; }
    try {
      if (photo) {
        w.backgroundImage = photoBackground(family, photo);
        C = colors(PHOTO);
      } else {
        w.backgroundImage = reliefBackground(family, now);
      }
    } catch (_) { /* фон не нарисовался — остаётся ровный цвет темы */ }
  }

  if (data.message) {
    if (lock) T(w, data.message.title || "Откройте бота", F.s(12), WH(), 2);
    else messageView(w, data.message, family === "small");
    w.url = link("menu");
    w.refreshAfterDate = soon(new Date(now.getTime() + 30 * 60e3));
    return w;
  }
  const m = buildModel(data, now);
  m.horizon = horizonText(data, source, saved, now);
  // Весь виджет (и маленький, и экран блокировки) открывает показанный день.
  if (m.hero) w.url = dayLink(m.day);
  switch (family) {
    case "accessoryRectangular": accessoryRect(w, m); break;
    case "accessoryInline": accessoryInline(w, m); break;
    case "accessoryCircular": accessoryCircular(w, m); break;
    case "large": case "extraLarge": large(w, m, data, source); break;
    case "medium": medium(w, m, data, source); break;
    default: small(w, m, data, source);
  }
  w.refreshAfterDate = soon(refreshDate(m));
  return w;
}

// ── Пример расписания (пока бот не выдал ключ) ──────────────
function demoData(now) {
  const SLOTS = { 1: ["08:30", "10:05"], 2: ["10:15", "11:50"], 3: ["12:30", "14:05"], 4: ["14:15", "15:50"], 5: ["16:00", "17:35"] };
  const L = (num, subject, kind, room, teacher, extra) => Object.assign({ num, subject, kind, room, teacher }, extra || {});
  const WEEK = {
    1: [L(1, "Высшая математика", "лекция", "301", "Соколова Е. В."), L(2, "Высшая математика", "практика", "418", "Соколова Е. В."), L(3, "Физика", "лабораторная", "205", "Орлов Д. А.")],
    2: [L(2, "Геодезия", "лекция", "Акт. зал", "Ковалёв П. С."), L(3, "Иностранный язык", "практика", "512", "Белова Н. И."), L(4, "Физическая культура", "практика", "Спортзал", "")],
    3: [L(1, "Картография", "лекция", "301", "Миронова Т. Г."), L(2, "Геоинформационные системы", "лабораторная", "214", "Зайцев А. О.")],
    4: [L(1, "Физика", "лекция", "Акт. зал", "Орлов Д. А."), L(2, "Геодезия", "практика", "Полигон", "Ковалёв П. С."), L(3, "Геодезия", "практика", "Полигон", "Ковалёв П. С."), L(4, "История России", "лекция", "301", "Фёдоров И. К.")],
    5: [
      L(1, "Геодезия", "лекция", "301", "Ковалёв П. С."),
      L(2, "Фотограмметрия и дистанционное зондирование", "лабораторная", "214", "Зайцев А. О.", { short: "Фотограмметрия и ДЗЗ" }),
      L(3, "Высшая математика", "практика", "405", "Соколова Е. В.", { status: "changed", note: "перенесли из 418" }),
      L(4, "Иностранный язык", "практика", "512", "Белова Н. И.", { status: "cancelled" }),
    ],
    6: [L(2, "Картография", "практика", "214", "Миронова Т. Г."), L(3, "Геоинформационные системы", "лекция", "301", "Зайцев А. О.")],
  };
  const days = [];
  for (let i = 0; i < 8; i++) {
    const d = addDays(now, i);
    const list = WEEK[d.getDay()];
    if (!list) continue;
    days.push({
      date: ymd(d),
      lessons: list.map((l) => {
        const [st, en] = SLOTS[l.num];
        const at = (t) => { const [h, mi] = t.split(":").map(Number); const x = new Date(d); x.setHours(h, mi, 0, 0); return x.toISOString(); };
        return Object.assign({ start: st, end: en, starts_at: at(st), ends_at: at(en), status: "ok" }, l);
      }),
    });
  }
  return { v: 1, group: "ПГ-21", subgroup: null, parity: "нечётная", updated_at: now.toISOString(), hw_pending: 2, days };
}

// Аватарка бота для подписи на виджете (72×72, JPEG).
const AVATAR_B64 = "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";

// ── Запуск ──────────────────────────────────────────────────
if (config.runsInWidget) {
  Script.setWidget(await makeWidget(config.widgetFamily));
} else {
  const a = new Alert();
  a.title = TOKEN ? "✅ Виджет готов" : `@${BOT}`;
  a.message = TOKEN
    ? "Осталось добавить его на экран «Домой»: удерживайте палец на свободном месте → «Изменить» → «Добавить виджет» → Scriptable.\n\nПосмотреть, как он будет выглядеть:"
    : "Это пример. Личный код для виджета — в боте: Настройки → Виджет на телефон.";
  ["Маленький", "Средний", "Большой"].forEach((t) => a.addAction(t));
  a.addCancelAction("Готово");
  const i = await a.presentSheet();
  if (i >= 0) {
    const w = await makeWidget(["small", "medium", "large"][i]);
    await [w.presentSmall, w.presentMedium, w.presentLarge][i].call(w);
  }
}
Script.complete();
