"use strict";
const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const NS = "http://www.w3.org/2000/svg";
const css = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
function el(tag: string, attrs: Record<string, string> = {}, ...kids: (Node | string)[]): HTMLElement {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k === "text" ? (n.textContent = v) : n.setAttribute(k, v);
  n.append(...kids);
  return n;
}
function s(parent: Element, tag: string, attrs: Record<string, string | number> = {}, text?: string): SVGElement {
  const n = document.createElementNS(NS, tag) as SVGElement;
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  if (text !== undefined) n.textContent = text;
  parent.append(n);
  return n;
}
const int = (v: number) => Math.round(v).toLocaleString("en-US");
const compact = (v: number) => (v >= 1e6 ? (v / 1e6).toFixed(2) + "M" : v >= 1e4 ? Math.round(v / 1e3) + "K" : int(v));
const monthName = (m: string, o: Intl.DateTimeFormatOptions = { month: "long", year: "numeric" }) => new Date(m + "-15T12:00").toLocaleDateString("en-US", o);
const dayName = (d: string) => new Date(d + "T12:00").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", year: "numeric" });
const fmt: Record<Format, (v: number) => string> = { integer: compact, percent: (v) => (v * 100).toFixed(1) + "%", decimal: (v) => v.toFixed(1) };

const tip = $("tip");
function showTip(e: PointerEvent, text: string) {
  tip.textContent = text;
  tip.hidden = false;
  const r = tip.getBoundingClientRect();
  tip.style.left = Math.min(e.clientX + 14, innerWidth - r.width - 8) + "px";
  tip.style.top = Math.max(8, e.clientY - r.height - 12) + "px";
}
const hideTip = () => { tip.hidden = true; };

const SLICES: Record<Slice, string> = { all: "All trips", member: "Members", casual: "Casual", electric: "Electric", classic: "Classic" };
const RANGES: Record<string, string> = { 90: "90 days", 365: "1 year", 731: "2 years" };
const state = { month: "", slice: "all" as Slice, range: 365, sort: "net" as SortKey, asc: false, focus: null as string | null };
let D: Dashboard, EX: Answer[] = [], EV: Evaluation | null = null;
let live: string | null = null; // model name when the API answers

function segment(id: string, options: Record<string, string>, key: "slice" | "range", onChange: () => void) {
  for (const [v, label] of Object.entries(options)) {
    const b = el("button", { type: "button", text: label, "aria-pressed": String(v === String(state[key])) });
    b.onclick = () => {
      if (key === "range") state.range = +v; else state.slice = v as Slice;
      [...$(id).children].forEach((c) => c.setAttribute("aria-pressed", String(c === b)));
      onChange();
    };
    $(id).append(b);
  }
}

function drawKpis() {
  const rows = D.monthly[state.slice], i = rows.findIndex((r) => r.month === state.month);
  const prev = rows[i - 12];
  // Good direction per metric: +1 up is good, -1 down is good, 0 neither.
  const tiles: [MetricKey, number][] = [["trips", 1], ["member_share", 0], ["ebike_share", 0], ["median_duration_min", 0], ["incident_rate", -1]];
  $("kpis").replaceChildren(...tiles.map(([k, good]) => {
    const m = D.metrics[k], v = rows[i][k], box = el("div", { class: "panel kpi", title: m.description });
    let d = "No data a year earlier";
    if (prev) {
      const diff = m.format === "percent" ? (v - prev[k]) * 100 : (v / prev[k] - 1) * 100;
      d = `${diff >= 0 ? "▲" : "▼"} ${Math.abs(diff).toFixed(1)}${m.format === "percent" ? " pts" : "%"} vs a year earlier`;
      if (good && Math.abs(diff) >= 1) d += diff * good > 0 ? " (better)" : " (worse)";
    }
    box.append(el("div", { class: "l", text: m.label }), el("div", { class: "v", text: fmt[m.format](v) }), el("div", { class: "d", text: d }));
    const win = rows.slice(Math.max(0, i - 12), i + 1), vals = win.map((r) => r[k]);
    const lo = Math.min(...vals), hi = Math.max(...vals), W = 200, H = 34;
    const svg = s(box, "svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", "aria-hidden": "true" });
    const pt = vals.map((x, j) => [vals.length > 1 ? (j / (vals.length - 1)) * W : W, H - 3 - ((x - lo) / (hi - lo || 1)) * (H - 6)]);
    s(svg, "polyline", { points: pt.map((p) => p.join()).join(" "), fill: "none", stroke: css("--blue"), "stroke-width": 2, "vector-effect": "non-scaling-stroke" });
    return box;
  }));
}

function drawDaily() {
  let days = D.days.slice(-state.range);
  if (state.focus && !days.some((d) => d.date === state.focus)) days = D.days;
  const box = $("daily"), W = Math.max(box.clientWidth, 300), H = 300, L = 46, R = 8, T = 10, B = 24;
  box.replaceChildren();
  const svg = s(box, "svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": "Daily trips and expected trips" });
  const top = Math.ceil(Math.max(...days.map((d) => Math.max(d.trips, d.expected || 0))) / 5e4) * 5e4;
  const x = (i: number) => L + (i / (days.length - 1)) * (W - L - R), y = (v: number) => H - B - (v / top) * (H - T - B);
  for (let v = 0; v <= top; v += 5e4) {
    s(svg, "line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "grid" });
    s(svg, "text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, v ? v / 1e3 + "K" : "0");
  }
  let lastX = -99;
  days.forEach((d, i) => {
    if (d.date.endsWith("-01") && x(i) - lastX > 62 && x(i) < W - 50) {
      s(svg, "text", { x: x(i), y: H - 6 }, monthName(d.date.slice(0, 7), { month: "short", year: "2-digit" }));
      lastX = x(i);
    }
  });
  const path = (f: (d: Day) => number | null) => days.map((d, i) => (f(d) == null ? "" : `${i && f(days[i - 1]) != null ? "L" : "M"}${x(i).toFixed(1)} ${y(f(d) as number).toFixed(1)}`)).join("");
  s(svg, "path", { d: path((d) => d.expected), fill: "none", stroke: css("--ink2"), "stroke-width": 1.5, "stroke-dasharray": "5 4" });
  s(svg, "path", { d: path((d) => d.trips), fill: "none", stroke: css("--blue"), "stroke-width": 2, "stroke-linejoin": "round" });
  days.forEach((d, i) => {
    if (d.alert) s(svg, "circle", { cx: x(i), cy: y(d.trips), r: d.date === state.focus ? 8 : 4.5, fill: css("--warn"), stroke: css("--surface"), "stroke-width": 2 });
  });
  const cross = s(svg, "line", { y1: T, y2: H - B, stroke: css("--ink2"), "stroke-width": 1, visibility: "hidden" });
  svg.onpointermove = (e) => {
    const r = svg.getBoundingClientRect();
    const i = Math.max(0, Math.min(days.length - 1, Math.round((((e.clientX - r.left) / r.width) * W - L) / (W - L - R) * (days.length - 1))));
    const d = days[i];
    for (const a of ["x1", "x2"]) cross.setAttribute(a, String(x(i))); cross.setAttribute("visibility", "visible");
    showTip(e, `${dayName(d.date)}\n${int(d.trips)} trips${d.expected ? `, ${int(d.expected)} expected` : ""}\n${weather(d)}`);
  };
  svg.onpointerleave = () => { hideTip(); cross.setAttribute("visibility", "hidden"); };
}

const weather = (d: Day) => [`High ${d.tmax} °C`, d.rain >= 1 && `${d.rain} mm rain`, d.snow > 0 && `${d.snow} mm snow`, d.holiday].filter(Boolean).join(", ");

function drawAlerts() {
  const list = D.days.filter((d) => d.alert).reverse();
  $("alertsub").textContent = `${list.length} in ${D.alert_backtest.days_scored} days scored, newest first`;
  $("alerts").replaceChildren(...list.map((d) => {
    const pct = Math.round((d.trips / (d.expected ?? d.trips) - 1) * 100);
    const b = el("button", { type: "button" }, el("b", { text: `${pct > 0 ? "▲ +" : "▼ "}${pct}% vs expected` }),
      el("small", { text: dayName(d.date) }), el("small", { text: weather(d) }));
    b.onclick = () => { state.focus = d.date; drawDaily(); };
    return el("li", {}, b);
  }));
}

function mix(a: string, b: string, t: number) {
  const p = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [A, B] = [p(a), p(b)];
  return `rgb(${A.map((v, i) => Math.round(v + (B[i] - v) * t)).join()})`;
}

function drawHeat() {
  const g = D.heat[state.slice][state.month], box = $("heat"), W = Math.max(box.clientWidth, 300), L = 36, T = 4, ch = 56;
  const [y, m] = state.month.split("-").map(Number), perDay = Array(7).fill(0);
  for (let d = new Date(y, m - 1, 1); d.getMonth() === m - 1; d.setDate(d.getDate() + 1)) perDay[(d.getDay() + 6) % 7]++;
  const v = g.map((r, i) => r.map((n) => n / perDay[i])), max = Math.max(...v.flat()), cw = (W - L) / 24;
  $("heatsub").textContent = `${SLICES[state.slice]}, ${monthName(state.month)}. Average trips started per hour; brightest cell ${int(max)}.`;
  box.replaceChildren();
  const svg = s(box, "svg", { viewBox: `0 0 ${W} ${T + 7 * ch + 22}`, height: T + 7 * ch + 22, role: "img", "aria-label": "Trips by weekday and hour" });
  ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].forEach((n, i) => {
    s(svg, "text", { x: 0, y: T + i * ch + ch / 2 + 4 }, n);
    for (let h = 0; h < 24; h++) {
      const t = v[i][h] / max, c = t < 0.5 ? mix("#1f2a36", "#1b64be", t * 2) : mix("#1b64be", "#b6d5f8", t * 2 - 1);
      const r = s(svg, "rect", { x: L + h * cw, y: T + i * ch, width: cw - 2, height: ch - 2, rx: 2, fill: c });
      r.onpointermove = (e) => showTip(e, `${n} ${h}:00 to ${h + 1}:00\n${int(v[i][h])} trips on average`);
      r.onpointerleave = hideTip;
    }
  });
  for (let h = 0; h < 24; h += 3) s(svg, "text", { x: L + h * cw, y: T + 7 * ch + 16 }, `${h}:00`);
}

function drawMap() {
  const box = $("map"), W = Math.max(box.clientWidth, 300), H = 420, st = D.stations;
  const kx = Math.cos((40.74 * Math.PI) / 180), lat = st.map((a) => a[1]), lng = st.map((a) => a[2] * kx);
  const [x0, x1, y0, y1] = [Math.min(...lng), Math.max(...lng), Math.min(...lat), Math.max(...lat)];
  const k = Math.min((W - 24) / (x1 - x0), (H - 24) / (y1 - y0));
  const px = (a: Station) => W / 2 + (a[2] * kx - (x0 + x1) / 2) * k, py = (a: Station) => H / 2 - (a[1] - (y0 + y1) / 2) * k;
  $("mapsub").textContent = `${monthName(D.stations_month)}, all trips. Departures minus arrivals; larger dots are further out of balance.`;
  box.replaceChildren();
  const svg = s(box, "svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": "Map of station imbalance; the same figures are in the station list" });
  const max = Math.max(...st.map((a) => Math.abs(a[3])));
  const dots = [...st].sort((a, b) => Math.abs(a[3]) - Math.abs(b[3])).map((a) => ({ a, x: px(a), y: py(a) }));
  for (const { a, x, y } of dots) {
    const t = Math.sqrt(Math.abs(a[3]) / max);
    s(svg, "circle", { cx: x, cy: y, r: 1.6 + t * 9, fill: mix("#4a4c4e", a[3] > 0 ? "#eb6263" : "#338ced", Math.min(1, t * 1.6)), stroke: css("--surface"), "stroke-width": t > 0.3 ? 1.5 : 0.4 });
  }
  svg.onpointermove = (e) => {
    const r = svg.getBoundingClientRect(), mx = ((e.clientX - r.left) / r.width) * W, my = ((e.clientY - r.top) / r.height) * H;
    let best: Station | null = null, bd = 260;
    for (const { a, x, y } of dots) { const d = (x - mx) ** 2 + (y - my) ** 2 - Math.abs(a[3]) / max * 40; if (d < bd) { bd = d; best = a; } }
    if (best) showTip(e, `${best[0]}\n${best[3] > 0 ? "+" : ""}${int(best[3])} net outflow\n${int(best[4])} trips started`);
    else hideTip();
  };
  svg.onpointerleave = hideTip;
}

type SortKey = "name" | "trips" | "yoy" | "net" | "inc";
const yoy = (a: Station) => (a[5] ? a[4] / a[5] - 1 : null);
const COLS: Record<SortKey, [string, (a: Station) => string | number | null]> = {
  name: ["Station", (a) => a[0]], trips: ["Trips", (a) => a[4]], yoy: ["Change vs a year earlier", yoy],
  net: ["Net outflow", (a) => a[3]], inc: ["Incident trips", (a) => a[6]],
};
function drawStations() {
  const q = $<HTMLInputElement>("find").value.trim().toLowerCase(), get = COLS[state.sort][1];
  const hit = D.stations.filter((a) => a[0].toLowerCase().includes(q));
  hit.sort((a, b) => {
    const [u, w] = [get(a), get(b)];
    if (u === null || w === null) return Number(u === null) - Number(w === null);
    return (u < w ? -1 : u > w ? 1 : 0) * (state.asc ? 1 : -1);
  });
  $("stsub").textContent = `${monthName(D.stations_month)}, all trips. ${int(hit.length)} stations${hit.length > 100 ? ", first 100 shown" : ""}.`;
  const head = el("tr");
  for (const [k, [label]] of Object.entries(COLS) as [SortKey, [string, unknown]][]) {
    const b = el("button", { type: "button", text: label + (state.sort === k ? (state.asc ? " ▲" : " ▼") : "") }), th = el("th", {}, b);
    if (state.sort === k) th.setAttribute("aria-sort", state.asc ? "ascending" : "descending");
    b.onclick = () => { state.asc = state.sort === k ? !state.asc : k === "name"; state.sort = k; drawStations(); };
    head.append(th);
  }
  $("stations").replaceChildren(el("thead", {}, head), el("tbody", {}, ...hit.slice(0, 100).map((a) => {
    const y = yoy(a);
    return el("tr", {}, ...[a[0], int(a[4]), y === null ? "no data" : `${y >= 0 ? "+" : ""}${(y * 100).toFixed(1)}%`, (a[3] > 0 ? "+" : "") + int(a[3]), int(a[6])].map((t) => el("td", { text: t })));
  })));
}

const nice = (c: string) => D.metrics[c]?.label || c.replaceAll("_", " ").replace(/^./, (x) => x.toUpperCase());
function cell(col: string, v: Cell) {
  if (v === null || v === undefined) return "n/a";
  if (typeof v !== "number") return String(v);
  if (D.metrics[col]?.format === "percent" || (/share/.test(col) && Math.abs(v) <= 1)) return (v * 100).toFixed(1) + "%";
  if (/pct|percent/.test(col)) return v.toFixed(1) + "%";
  return ["year", "month", "hour", "start_hour"].includes(col) ? String(v) : Number.isInteger(v) ? int(v) : Math.abs(v) >= 1000 ? int(v) : v.toFixed(2);
}

function drawAnswer(a: Answer) {
  const out = $("answer"), parts = [el("h3", { text: a.question })];
  if (a.status !== "answered") {
    parts.push(el("p", { text: a.status === "refused" ? "I can't answer that from this data." : "I could not build a valid query for that." }), el("p", { class: "note", text: a.message }));
  } else {
    const one = a.rows.length === 1;
    if (one && a.columns.length === 1) parts.push(el("div", { class: "big", text: cell(a.columns[0], a.rows[0][0]) }), el("p", { class: "note", text: nice(a.columns[0]) }));
    else if (!a.rows.length) parts.push(el("p", { text: "The query ran but no rows match." }));
    else {
      const t = el("table", {}, el("thead", {}, el("tr", {}, ...a.columns.map((c) => el("th", { text: nice(c) })))),
        el("tbody", {}, ...a.rows.slice(0, 50).map((r) => el("tr", {}, ...r.map((v, i) => el("td", { text: cell(a.columns[i], v) }))))));
      parts.push(el("div", { class: "tablewrap", tabindex: "0", style: "max-height:300px" }, t));
    }
    const route = el("p", { class: "route" }, el("b", { text: a.route === "semantic" ? "Governed metric. " : "Custom SQL. " }),
      a.route === "semantic" ? "The model picked the metric; the semantic layer wrote the query." : "No governed metric fits, so the model wrote this query. Check it before relying on it.");
    const n = a.seconds ? ` ${a.seconds.toFixed(0)} s of model time on 4 CPU cores.` : "";
    route.append(n);
    if (a.note) parts.push(el("p", { class: "note", text: a.note }));
    parts.push(route);
  }
  if (a.outcome && a.outcome !== "correct") parts.push(el("p", { class: "note", text: "The evaluation marked this answer as incorrect. It is shown on purpose." }));
  if (a.sql) parts.push(el("details", {}, el("summary", { text: "Show the SQL" }), el("pre", { text: a.sql })));
  out.replaceChildren(...parts);
}

function setupAgent() {
  $("mode").textContent = live ? `Live. Questions in English or Spanish. Model: ${live}.`
    : "Recorded answers from the evaluation run. Run the app locally to ask your own questions.";
  $("ask").hidden = !live;
  $("ask").style.display = live ? "" : "none";
  $<HTMLInputElement>("q").placeholder = "Which 5 stations need the most bikes in October 2026?";
  $("chips").replaceChildren(...EX.map((a) => {
    const b = el("button", { type: "button", text: a.question });
    b.onclick = () => (live ? ask(a.question) : drawAnswer(a));
    return b;
  }));
  if (EX.length) drawAnswer(EX[0]);
  $("ask").onsubmit = (e) => { e.preventDefault(); const q = $<HTMLInputElement>("q").value.trim(); if (q.length > 2) ask(q); };
}

async function ask(question: string) {
  const btn = $("ask").querySelector("button")!;
  $<HTMLInputElement>("q").value = question; btn.disabled = true;
  $("answer").replaceChildren(el("h3", { text: question }), el("p", { text: "Working on it. A local model takes 10 to 60 seconds." }));
  try {
    const r = await fetch("api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
    if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
    drawAnswer(await r.json());
  } catch (e) {
    $("answer").replaceChildren(el("h3", { text: question }), el("p", { text: `That did not work: ${(e as Error).message}` }));
  }
  btn.disabled = false;
}

const KINDS: Record<string, string> = {
  kpi: "Single figures", group: "Breakdowns", rank: "Rankings", governed: "Company-defined terms", weather: "Weather effects",
  flow: "Station balance", advanced: "Questions outside the metrics", compare: "Growth between periods",
};
function kindTable(by: Record<string, string>) {
  return el("table", { style: "margin-top:14px" }, el("thead", {}, el("tr", {}, el("th", { text: "Type of question (method used here)" }), el("th", { text: "Correct" }))),
    el("tbody", {}, ...Object.entries(KINDS).filter(([k]) => by[k]).map(([k, label]) =>
      el("tr", {}, el("td", { text: label }), el("td", { text: by[k].replace("/", " of ") })))));
}

function drawEvals() {
  if (!EV) { $("evalsub").textContent = "No evaluation results yet."; return; }
  const { summary, model } = EV, n = summary.hybrid.answerable, m = summary.hybrid.must_refuse;
  $("evalsub").textContent = `${n} test questions with a known answer and ${m} it must decline. Model: ${model}.`;
  const names = { schema: "Free SQL, schema only", document: "Free SQL, definitions in the prompt", semantic: "Semantic layer only", hybrid: "Semantic layer, then SQL (used here)" };
  const key = el("div", { class: "legend" });
  for (const [c, t] of [["#338ced", "Correct"], ["#6b6e71", "Declined"], ["#e76624", "Wrong"]]) key.append(el("span", {}, el("i", { class: "k", style: `width:10px;height:10px;border-radius:2px;background:${c}` }), t));
  $("evals").replaceChildren(key, ...Object.entries(names).flatMap(([k, label]) => {
    const r = summary[k], bar = el("div", { class: "stack" });
    const parts: [number, string, string][] = [[r.correct, "#338ced", "#0b0d0f"], [r.declined, "#6b6e71", "#fff"], [r.wrong, "#e76624", "#0b0d0f"]];
    for (const [v, bg, ink] of parts)
      if (v) bar.append(el("i", { style: `flex:${v} 0 0;background:${bg};color:${ink}`, text: String(v) }));
    return [el("div", { class: "row" }, el("span", { text: label }), el("span", { text: `declines ${r.refused_ok} of ${m}` })), bar];
  }), el("p", { class: "note", text: "Scored by running each query and comparing the result with a hand-written one." }), kindTable(summary.hybrid.by_kind));
}

async function main() {
  const get = <T>(u: string): Promise<T | null> => fetch(u).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const isStatic = location.hostname.endsWith("github.io");
  const [data, examples, evaluation, health] = await Promise.all([get<Dashboard>("data.json"), get<Answer[]>("examples.json"),
    get<Evaluation>("eval.json"), isStatic ? null : get<{ live: boolean; model: string }>("api/health")]);
  if (!data) { $("window").textContent = "The dashboard data did not load. Reload the page to try again."; return; }
  D = data; EX = examples ?? []; EV = evaluation;
  live = health?.live ? health.model : null;
  state.month = D.months.at(-1)!;
  $("window").textContent = `Citi Bike, New York. ${int(D.quality.trips)} trips, ${monthName(D.months[0])} to ${monthName(D.months.at(-1)!)}`;
  for (const m of [...D.months].reverse()) $("month").append(el("option", { value: m, text: monthName(m) }));
  const month = () => { drawKpis(); drawHeat(); };
  $("month").onchange = () => { state.month = $<HTMLSelectElement>("month").value; month(); };
  segment("slice", SLICES, "slice", month);
  segment("range", RANGES, "range", () => { state.focus = null; drawDaily(); });
  $("find").oninput = drawStations;
  $("foot").append("Trips: ", el("a", { href: "https://citibikenyc.com/system-data", text: "Citi Bike system data" }), ". Weather: ",
    el("a", { href: "https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily", text: "NOAA GHCN-Daily, Central Park" }),
    ". Independent project, not affiliated with Citi Bike or Lyft.");
  const all = () => { month(); drawDaily(); drawMap(); };
  drawAlerts(); drawStations(); setupAgent(); drawEvals(); all();
  let t: number; addEventListener("resize", () => { clearTimeout(t); t = setTimeout(all, 150); });
}
main();
