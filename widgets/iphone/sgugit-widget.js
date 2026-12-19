// Variables used by Scriptable.
// These must be at the very top of the file. Do not edit.
// icon-color: brown; icon-glyph: map-marked-alt;

// ─────────────────────────────────────────────────────────────
//  @SgugitScheduleBot — расписание СГУГиТ на экране iPhone
//  Приложение: Scriptable (бесплатно, App Store)
//
//  Фон — живой рельеф: горизонтали (каждая пятая утолщена), послойная
//  окраска высот, отмывка склонов по настоящему солнцу Новосибирска,
//  пункт ГГС на вершине. С каждым обновлением рельеф понемногу меняется.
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
const VERSION = 4;

const PARAM = String(args.widgetParameter || "").toLowerCase();

// ── Палитра топографической карты ───────────────────────────
// Тушь, коричневый горизонталей, синий гидрографии, зелёный растительности, красный отметок.
const THEMES = {
  paper: {
    bg: "#FBFAF5", ink: "#1D1B17", ink2: "#57524A", ink3: "#8C857A",
    contour: "#A65A22", contourA: 0.22, indexA: 0.42,
    // Послойная окраска высот (низины → вершины), свет, тень, тёплый тон заката.
    bands: ["#CFE0C3", "#DCE7C9", "#ECE9CF", "#F0E0C2", "#E9D0AE", "#DFC19E"], bandA: 0.42,
    light: "#FFFFFF", shadow: "#5A3E28", hiA: 0.55, loA: 0.26, warm: "#F7D7A8",
    blue: "#1F6FB2", green: "#3D7A35", purple: "#6A3D9A", brown: "#8A4B1C", red: "#C2361B",
    rule: ["#1D1B17", 0.12],
  },
  night: {
    bg: "#16181A", ink: "#EDE9E0", ink2: "#B3ACA0", ink3: "#7C766C",
    contour: "#C4834D", contourA: 0.17, indexA: 0.32,
    bands: ["#15201A", "#18221B", "#1D221B", "#22201A", "#28201A", "#2D221B"], bandA: 0.85,
    light: "#FFE7C4", shadow: "#000000", hiA: 0.12, loA: 0.55, warm: "#3B2413",
    blue: "#5FA3E0", green: "#7DBB6A", purple: "#A884DA", brown: "#C98F5E", red: "#FF6A4D",
    rule: ["#EDE9E0", 0.14],
  },
};
const dark = /тёмн|темн|dark|ноч/.test(PARAM) ? true : /светл|light|бума/.test(PARAM) ? false : Device.isUsingDarkAppearance();
const TH = dark ? THEMES.night : THEMES.paper;
const col = (h, a = 1) => new Color(h, a);
const C = {
  bg: col(TH.bg), ink: col(TH.ink), ink2: col(TH.ink2), ink3: col(TH.ink3),
  red: col(TH.red), blue: col(TH.blue), green: col(TH.green), rule: col(TH.rule[0], TH.rule[1]),
};

function kindColor(k) {
  k = (k || "").toLowerCase();
  if (k.includes("лекц")) return col(TH.blue);
  if (k.includes("практ") || k.includes("семин")) return col(TH.green);
  if (k.includes("лаб")) return col(TH.purple);
  return col(TH.brown);
}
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
    req.timeoutInterval = 12;
    req.headers = Object.assign({ Accept: "application/json", "X-Widget-Version": String(VERSION) }, headers);
    const json = await req.loadJSON();
    return { json, code: req.response ? req.response.statusCode : 0 };
  };
  let r = await ask(API + "s", { "X-Widget-Key": TOKEN });
  if (r.code === 400 && r.json && r.json.error === "no_key") r = await ask(API + encodeURIComponent(TOKEN), {});
  return r;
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
      fm.writeString(CACHE, JSON.stringify(json));
      return { data: json, source: "live" };
    }
    throw new Error(`HTTP ${code}`);
  } catch (e) {
    if (fm.fileExists(CACHE)) {
      try {
        const data = JSON.parse(fm.readString(CACHE));
        if (Date.now() - new Date(data.updated_at).getTime() < 7 * 86400e3) return { data, source: "cache" };
      } catch (_) { /* битый кеш */ }
    }
    return { data: { message: { title: "Расписание не загрузилось", text: "Нет связи с ботом. Виджет попробует снова сам, ничего делать не нужно." } }, source: "error" };
  }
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

// ── Живой рельеф ────────────────────────────────────────────
// Поле высот медленно меняется во времени: каждое обновление виджета — следующий кадр.
// Склоны освещены настоящим солнцем Новосибирска, высоты окрашены послойно.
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

// Знак пункта ГГС: треугольник с точкой в центре.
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

const MAP_LAYOUT = {
  small: { size: [158, 158], peak: [0.84, 0.14], label: false },
  medium: { size: [338, 158], peak: [0.9, 0.18], label: false },
  large: { size: [338, 354], peak: [0.84, 0.1], label: true },
};

// Свет: днём — от Солнца; ночью — условный свет с северо-запада, как на картах, но приглушённый.
function lighting(now) {
  const sun = sunPosition(now);
  let az = sun.az, alt = sun.alt, power = 1;
  if (sun.alt < -6) { az = 315; alt = 40; power = 0.4; }
  else if (sun.alt < 4) { const k = (sun.alt + 6) / 10; az = sun.az; alt = Math.max(sun.alt, 8); power = 0.4 + 0.6 * k; }
  const el = Math.max(alt, 9) * RAD;
  const warm = clamp(1 - Math.abs(sun.alt - 3) / 9, 0, 1);
  return { Lx: Math.cos(el) * Math.sin(az * RAD), Ly: -Math.cos(el) * Math.cos(az * RAD), Lz: Math.sin(el), power, warm, sun };
}

function mapBackground(family, now) {
  const L = MAP_LAYOUT[family] || MAP_LAYOUT.small;
  const [W, H] = L.size;
  const t = now.getTime() / 3600e3;
  const f = terrain(W, H, seedOf(`sgugit-${family}`), { x: L.peak[0], y: L.peak[1] }, t);
  const light = lighting(now);
  const ctx = new DrawContext();
  ctx.size = new Size(W, H);
  ctx.opaque = true;
  ctx.respectScreenScale = true;

  const bg = mixRgb(hexRgb(TH.bg), hexRgb(TH.warm), light.warm * 0.22);
  ctx.setFillColor(new Color(rgbHex(bg)));
  ctx.fillRect(new Rect(0, 0, W, H));

  // Отмывка рельефа: ячейки 2×2 pt, 6 слоёв высот × 21 ступень света — по одному пути на цвет.
  // Слева, под текстом, отмывка спокойнее; к правому краю — в полную силу.
  try {
    const cs = 2, EX = 90, SH = 10;
    const paths = new Map();
    for (let y = 0; y < H; y += cs) for (let x = 0; x < W; x += cs) {
      const cx = x + cs / 2, cy = y + cs / 2;
      const v = f(cx, cy);
      const gx = (f(cx + 1, cy) - f(cx - 1, cy)) * EX / 2, gy = (f(cx, cy + 1) - f(cx, cy - 1)) * EX / 2;
      const dot = (-gx * light.Lx - gy * light.Ly + light.Lz) / Math.sqrt(gx * gx + gy * gy + 1);
      const calm = 0.35 + 0.65 * clamp((cx / W - 0.25) / 0.6, 0, 1);
      const sh = clamp(Math.round((dot - light.Lz) * light.power * calm * 16), -SH, SH);
      const band = clamp(Math.floor((v + 0.25) / 0.24), 0, 5);
      const key = band * (2 * SH + 1) + sh + SH;
      let p = paths.get(key);
      if (!p) { p = new Path(); paths.set(key, p); }
      p.addRect(new Rect(x, y, cs + 0.5, cs + 0.5));
    }
    for (const [key, p] of paths) {
      const band = Math.floor(key / (2 * SH + 1)), sh = (key % (2 * SH + 1)) - SH;
      let c = mixRgb(bg, hexRgb(TH.bands[band]), TH.bandA);
      const k = Math.abs(sh) / SH;
      c = sh > 0 ? mixRgb(c, hexRgb(TH.light), k * TH.hiA) : mixRgb(c, hexRgb(TH.shadow), k * TH.loA);
      ctx.addPath(p);
      ctx.setFillColor(new Color(rgbHex(c)));
      ctx.fillPath();
    }
  } catch (_) { /* не хватило ресурсов — карта без отмывки */ }

  const levels = [];
  for (let z = -0.6; z <= 1.3; z += 0.075) levels.push(z);
  const contourRgb = rgbHex(mixRgb(hexRgb(TH.contour), hexRgb(TH.warm), light.warm * 0.25));
  contours(f, W, H, 4, levels).forEach((segs, k) => {
    if (!segs.length) return;
    const index = Math.round((levels[k] + 0.6) / 0.075) % 5 === 0;
    const p = new Path();
    for (const [a, b] of segs) { p.move(new Point(a[0], a[1])); p.addLine(new Point(b[0], b[1])); }
    ctx.addPath(p);
    ctx.setStrokeColor(new Color(contourRgb, index ? TH.indexA : TH.contourA));
    ctx.setLineWidth(index ? 1.1 : 0.6);
    ctx.strokePath();
  });

  if (L.label) {
    // Пункт ГГС на текущей вершине; отметка высоты меняется вместе с рельефом.
    let best = { v: -9, x: L.peak[0] * W, y: L.peak[1] * H };
    const R = 0.16 * Math.max(W, H);
    for (let y = Math.max(8, best.y - R); y <= Math.min(H * 0.3, best.y + R); y += 3)
      for (let x = Math.max(W * 0.62, best.x - R); x <= Math.min(W - 12, best.x + R); x += 3) {
        const v = f(x, y);
        if (v > best.v) best = { v, x, y };
      }
    drawPoint(ctx, best.x, best.y, 9, col(TH.ink, 0.8), 1.1);
    ctx.setFont(Font.semiboldSystemFont(8));
    ctx.setTextColor(col(TH.ink, 0.75));
    const h = (120 + best.v * 110).toFixed(1).replace(".", ",");
    ctx.drawText(h, new Point(best.x - 32, best.y + 2));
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
const stateColor = (m) => (m.state === "now" ? C.red : m.state === "next" ? C.blue : C.ink2);
const whenText = (m) => (m.state === "now" ? `до ${m.hero.end}` : `в ${m.hero.start}`);

// «Где и когда»: знак пункта, аудитория, время.
function whereRow(parent, L, m, o) {
  const r = H(parent, 5);
  const changed = L.status === "changed";
  icon(r, pointIcon(), o.icon, changed ? C.red : C.ink);
  const room = roomOf(L) || "—";
  const isNum = /^\d/.test(room);
  if (isNum) T(r, "ауд.", F.s(o.size * 0.62), C.ink2, 1);
  T(r, room, isNum ? F.h(o.size) : F.b(o.size * 0.8), changed ? C.red : C.ink, 1).minimumScaleFactor = 0.6;
  r.addSpacer();
  if (!o.noTime) T(r, whenText(m), F.s(o.size * 0.72), C.ink2, 1);
  return r;
}

function signature(parent, right, rightColor) {
  const r = H(parent, 5);
  r.url = link("menu");
  const a = avatar();
  if (a) { const i = r.addImage(a); i.imageSize = new Size(16, 16); i.cornerRadius = 8; }
  T(r, `@${BOT}`, F.s(10), C.ink2, 1).minimumScaleFactor = 0.8;
  r.addSpacer();
  if (right) T(r, right, F.m(10), rightColor || C.ink3, 1);
  return r;
}
function status(data, source) {
  if (source === "demo") return ["пример", C.ink3];
  if (source === "cache") return ["нет сети", C.red];
  if (data.updated_at) return [`обновлено ${hm(new Date(data.updated_at))}`, C.ink3];
  return [null];
}

// ── Размеры ─────────────────────────────────────────────────
function heroBlock(parent, m, o) {
  const L = m.hero;
  const top = H(parent, 6);
  T(top, stateText(m), F.b(o.label), stateColor(m), 1);
  top.addSpacer();
  if (o.whenTop) T(top, whenText(m), F.b(o.label), C.ink, 1);
  else T(top, `${L.num} пара`, F.s(o.label - 1), C.ink3, 1);
  parent.addSpacer(o.gap);
  line(parent, subj(L), F.b(o.subject), C.ink, o.lines).minimumScaleFactor = 0.72;
  parent.addSpacer(2);
  line(parent, o.teacher && L.teacher ? `${kindName(L.kind)}, ${L.teacher}` : kindName(L.kind), F.s(o.meta), kindColor(L.kind), 1);
}

function small(w, m, data, source) {
  w.setPadding(14, 14, 12, 14);
  if (!m.hero) return emptyView(w, m, data, source, true);
  heroBlock(w, m, { label: 12, subject: 18, lines: 3, meta: 11.5, gap: 4, whenTop: true });
  w.addSpacer();
  whereRow(w, m.hero, m, { icon: 13, size: 20, noTime: true });
  w.addSpacer(8);
  signature(w);
}

function medium(w, m, data, source) {
  w.setPadding(14, 15, 12, 15);
  if (!m.hero) return emptyView(w, m, data, source, false);
  const body = H(w, 14, "top");
  const a = V(body);
  a.url = dayLink(m.hero.date);
  a.size = new Size(156, 104);
  heroBlock(a, m, { label: 12, subject: 18, lines: 2, meta: 11.5, gap: 4 });
  a.addSpacer();
  whereRow(a, m.hero, m, { icon: 13, size: 19 });

  box(body, 1, 104, C.rule);

  const b = V(body, 7);
  b.size = new Size(0, 104);
  const rest = m.after.slice(0, 3);
  b.url = dayLink(!rest.length && m.nextDay ? m.nextDay.date : m.hero.date);
  T(b, rest.length ? (m.hero.date === m.today ? "Потом сегодня" : `Потом ${dayName(m.hero.date, m.now)}`) : "Больше пар нет", F.b(11.5), C.ink2, 1);
  for (const l of rest) {
    const it = V(b, 1);
    line(it, subj(l), F.s(13), C.ink, 1).minimumScaleFactor = 0.8;
    const meta = H(it, 4);
    box(meta, 6, 6, kindColor(l.kind), 3);
    T(meta, `${l.start}, ауд. ${roomOf(l) || "—"}`, F.m(11), l.status === "changed" ? C.red : C.ink2, 1);
    meta.addSpacer();
  }
  if (!rest.length && m.nextDay) {
    line(b, `${cap(dayName(m.nextDay.date, m.now))} с ${m.nextDay.start}`, F.s(12), C.ink, 1);
    line(b, subj(m.nextDay), F.s(12), C.ink2, 2);
  }
  b.addSpacer();

  w.addSpacer();
  const [st, sc] = status(data, source);
  signature(w, st, sc);
}

function stationRow(parent, l, m) {
  const isNow = m.current === l;
  const done = !isNow && l.e <= m.now;
  const dim = done || l.off;
  const r = H(parent, 8);
  r.url = dayLink(l.date);
  icon(r, pointIcon(), 11, isNow ? C.red : dim ? C.ink3 : kindColor(l.kind));
  const t = box(r, 38, 0);
  T(t, l.start, F.s(12.5), isNow ? C.ink : dim ? C.ink3 : C.ink2, 1);
  T(r, subj(l), isNow ? F.b(13.5) : F.s(13.5), dim ? C.ink3 : C.ink, 1).minimumScaleFactor = 0.85;
  r.addSpacer();
  const rc = H(r);
  rc.size = new Size(l.off ? 66 : 50, 0);
  rc.addSpacer();
  if (l.off) { T(rc, "отменена", F.s(12), C.ink3, 1); return; }
  const changed = l.status === "changed" || l.status === "added";
  T(rc, roomOf(l) || "—", isNow || changed ? F.b(12.5) : F.s(12.5), changed ? C.red : dim ? C.ink3 : C.ink2, 1).minimumScaleFactor = 0.7;
}

function large(w, m, data, source) {
  w.setPadding(16, 16, 12, 16);
  line(w, dayTitle(m.hero ? m.day : m.today), F.b(18), C.ink, 1);
  const meta = [data.group, data.parity ? `${data.parity} неделя` : ""].filter(Boolean).join(", ");
  if (meta) line(w, meta, F.m(11.5), C.ink2, 1);

  if (!m.hero) {
    w.addSpacer();
    line(w, "Пар нет", F.b(24), C.ink);
    line(w, "В ближайшую неделю занятий не найдено", F.m(13), C.ink2, 2);
    w.addSpacer();
    const [st, sc] = status(data, source);
    signature(w, st, sc);
    return;
  }

  const L = m.hero;
  w.addSpacer(14);
  heroBlock(w, m, { label: 13, subject: 22, lines: 2, meta: 12, gap: 3, teacher: true });
  w.addSpacer(7);
  whereRow(w, L, m, { icon: 15, size: 22 });
  if (m.state === "now" || (m.state === "next" && L.s - m.now < 3 * 3600e3)) {
    const tr = H(w, 4);
    T(tr, m.state === "now" ? "До конца пары" : "До начала", F.m(11.5), C.ink2);
    timer(tr, m.state === "now" ? L.e : L.s, F.b(11.5), C.ink);
    tr.addSpacer();
  }
  if ((L.status === "changed" || L.status === "added") && L.note) line(w, `Изменение: ${L.note}`, F.s(11.5), C.red, 1);

  w.addSpacer(12);
  box(w, 306, 1, C.rule);
  w.addSpacer(10);
  const j = V(w, 8);
  m.list.slice(0, 6).forEach((l) => stationRow(j, l, m));

  w.addSpacer();
  const bottom = H(w, 6);
  if (m.nextDay) {
    const cnt = m.live.filter((l) => l.date === m.nextDay.date).length;
    const nd = H(bottom);
    nd.url = dayLink(m.nextDay.date);
    T(nd, `${cap(dayName(m.nextDay.date, m.now))} ${pairsN(cnt)} с ${m.nextDay.start}`, F.m(11.5), C.ink2, 1).minimumScaleFactor = 0.85;
  }
  bottom.addSpacer();
  if (data.hw_pending) {
    const hw = H(bottom);
    hw.url = link("hw");
    T(hw, `Задания: ${data.hw_pending}`, F.m(11.5), C.ink2, 1);
  }
  w.addSpacer(7);
  const [st, sc] = status(data, source);
  signature(w, st, sc);
}

function emptyView(w, m, data, source, isSmall) {
  w.setPadding(14, 14, 12, 14);
  w.addSpacer();
  line(w, "Пар нет", F.b(isSmall ? 22 : 24), C.ink);
  line(w, "в ближайшую неделю", F.m(12.5), C.ink2);
  w.addSpacer();
  const [st, sc] = status(data, source);
  signature(w, isSmall ? null : st, sc);
}

function messageView(w, msg, isSmall) {
  w.setPadding(14, 14, 12, 14);
  w.addSpacer();
  line(w, msg.title || "Откройте бота", F.b(isSmall ? 15 : 17), C.ink, 3);
  w.addSpacer(4);
  line(w, msg.text || "", F.r(isSmall ? 11.5 : 12.5), C.ink2, 4);
  w.addSpacer();
  signature(w);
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
let AVATAR = null;
function avatar() {
  if (!AVATAR) { try { AVATAR = Image.fromData(Data.fromBase64String(AVATAR_B64)); } catch (_) { AVATAR = null; } }
  return AVATAR;
}

async function makeWidget(family) {
  family = family || "small";
  const { data, source } = await loadData();
  const now = new Date();
  const w = new ListWidget();
  w.url = link("dn");
  const lock = family.startsWith("accessory");
  if (!lock) {
    w.backgroundColor = C.bg;
    try { w.backgroundImage = mapBackground(family === "extraLarge" ? "large" : family, now); } catch (_) { /* без карты, но с расписанием */ }
  }

  if (data.message) {
    if (lock) T(w, data.message.title || "Откройте бота", F.s(12), WH(), 2);
    else messageView(w, data.message, family === "small");
    w.url = link("menu");
    w.refreshAfterDate = new Date(now.getTime() + 30 * 60e3);
    return w;
  }
  const m = buildModel(data, now);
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
  w.refreshAfterDate = refreshDate(m);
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

// Аватар бота (84×84 JPEG), вшит в скрипт: виджет не ходит за ним в сеть.
const AVATAR_B64 = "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";

// ── Запуск ──────────────────────────────────────────────────
if (config.runsInWidget) {
  Script.setWidget(await makeWidget(config.widgetFamily));
} else {
  const a = new Alert();
  a.title = TOKEN ? "✅ Виджет готов" : `@${BOT}`;
  a.message = TOKEN
    ? "Осталось добавить его на экран «Домой»: удерживайте палец на свободном месте → «Изменить» → «Добавить виджет» → Scriptable.\n\nПосмотреть, как он будет выглядеть:"
    : "Это пример. Личный код для виджета — в боте: ⚙️ Настройки → 📱 Виджет на телефон.";
  ["Маленький", "Средний", "Большой"].forEach((t) => a.addAction(t));
  a.addCancelAction("Готово");
  const i = await a.presentSheet();
  if (i >= 0) {
    const w = await makeWidget(["small", "medium", "large"][i]);
    await [w.presentSmall, w.presentMedium, w.presentLarge][i].call(w);
  }
}
Script.complete();
