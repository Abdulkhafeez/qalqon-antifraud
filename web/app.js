"use strict";
/* Qalqon AI — пульт аналитика. Тексты берутся из i18n.js (t), уровни риска приходят с сервера по-русски
   и переводятся только при показе: фильтры и API работают с исходными значениями. */
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
// Для узбекского в браузерах обычно нет данных ICU: числа пишем как принято (1 234,5), месяцы — своими словами
const loc = () => LANG === "uz" ? "ru-RU" : LOCALE[LANG];
const UZ_MON = ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avg", "sen", "okt", "noy", "dek"];
const dayMon = d => LANG === "uz" ? `${d.getDate()}-${UZ_MON[d.getMonth()]}` : d.toLocaleDateString(loc(), {day: "numeric", month: "short"});
const num = n => Math.round(n).toLocaleString(loc());
const dec = (n, d = 1) => n.toLocaleString(loc(), {minimumFractionDigits: d, maximumFractionDigits: d});
const short = n => n >= 1e9 ? dec(n / 1e9) + " " + t("bln") : n >= 1e6 ? dec(n / 1e6) + " " + t("mln") : num(n);
const money = n => num(n) + " " + t("cur"), moneyShort = n => short(n) + " " + t("cur");
const when = s => new Date(s).toLocaleString(loc(), {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"});
const hm = s => new Date(s).toLocaleTimeString(loc(), {hour: "2-digit", minute: "2-digit"});
const icon = n => `<svg class="ic" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const LV = {"Подозрительный": ["h", "✕"], "Простой": ["m", "!"], "Лёгкий": ["l", "✓"]};
const lvlName = l => t("lvl." + l);
const level = l => `<span class="lvl ${LV[l][0]}"><span aria-hidden="true">${LV[l][1]}</span>${esc(lvlName(l))}</span>`;
const srcName = s => I18N[LANG]["src." + s] ?? s;
/* Слова, зависящие от числа: формы по правилам Intl.PluralRules */
const FORMS = {day: {ru: {one: "день", few: "дня", many: "дней"}, uz: {other: "kun"}, en: {one: "day", other: "days"}},
  victim: {ru: {one: "жертва", few: "жертвы", many: "жертв"}, uz: {other: "jabrlanuvchi"}, en: {one: "victim", other: "victims"}}};
const count = (n, w) => { const f = FORMS[w][LANG]; return `${num(n)} ${f[new Intl.PluralRules(loc()).select(n)] ?? f.many ?? f.other}`; };

let sum;   // ответ /api/summary
const schemeName = id => sum?.i18n.schemes[LANG]?.[id] ?? sum?.i18n.schemes.ru[id] ?? id;
const actionText = l => sum?.i18n.actions[LANG]?.[l] ?? sum?.i18n.actions.ru[l] ?? "";
const featName = n => sum?.i18n.features[LANG]?.[n] ?? n;
const localized = o => o.i18n?.[LANG] ?? {facts: o.facts, explanation: o.explanation};

async function api(url, body) {
  const r = await fetch(url, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? serverMsg(j.detail) : t("err.input"));
  return j;
}
const fail = e => { const s = $("#status"); s.hidden = false; s.className = "notice error"; s.removeAttribute("data-i18n"); s.textContent = t("err", {m: e.message}); };   // смена языка не затирает ошибку

/* --- навигация --- */
const loaded = new Set(); let tab = "overview";
const PAGES = {overview: "overview", ops: "ops", net: "net", check: "check", click: "click"};
function show(name) {
  tab = name;
  $$("nav button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === name));
  $$("main > section").forEach(s => s.hidden = s.id !== name);
  head();
  if (!loaded.has(name)) { loaded.add(name); ({ops: loadOps, net: loadNet}[name] || (() => {}))(); }
  if (name === "click") { $("#toasts").replaceChildren(); renderClick(); }
}
$$("nav button").forEach(b => b.onclick = () => show(b.dataset.tab));
function head() {
  $("#ptitle").textContent = t("page." + PAGES[tab]);
  $("#psub").textContent = t("page." + PAGES[tab] + ".sub", {stage: sum?.stage ?? 1});
  if (sum) { const c = $("#stage"); c.hidden = false;
    c.innerHTML = esc(t("stage", {n: sum.stage})) + (!sum.llm ? "" : sum.llm.ready ? ` · <b>●</b> ${esc(t("llm.on", {m: sum.llm.model}))}` : ` · ${esc(t("llm.off"))}`); }
}

/* --- язык и тема --- */
function applyStatic() {
  document.documentElement.lang = LANG === "uz" ? "uz-Latn" : LANG;
  document.title = "Qalqon AI — " + t("brand.sub");
  $$("[data-i18n]").forEach(e => { const v = t(e.dataset.i18n); if (typeof v === "string") e.textContent = v; });
  $$("[data-i18n-ph]").forEach(e => e.placeholder = t(e.dataset.i18nPh));
  $$("[data-i18n-aria]").forEach(e => e.setAttribute("aria-label", t(e.dataset.i18nAria)));
  $$("#langs button").forEach(b => b.setAttribute("aria-pressed", b.dataset.lang === LANG));
  themeBtn(); playBtn(); head();
}
function themeBtn() {
  const d = document.documentElement.dataset.theme === "dark", b = $("#theme");
  b.innerHTML = `${icon(d ? "sun" : "moon")}<span class="full">${esc(t(d ? "theme.light" : "theme.dark"))}</span>`;
  b.setAttribute("aria-label", `${t("theme")}: ${t(d ? "theme.dark" : "theme.light")}`);
}
dark.addEventListener?.("change", () => themeBtn());   // системная тема сменилась: кнопка показывает новое состояние
$("#theme").onclick = () => { const th = document.documentElement.dataset.theme === "dark" ? "light" : "dark"; applyTheme(th); store.set("qalqon.theme", th); themeBtn(); };
$$("#langs button").forEach(b => b.onclick = () => setLang(b.dataset.lang));
function setLang(l) {
  if (l === LANG || !I18N[l]) return;
  LANG = l; store.set("qalqon.lang", l); applyStatic();
  if (!sum) return;
  overview(); schemeOptions(); renderTable(); renderNet(); renderDrawer(); renderVerdict(); renderExamples(); renderFeed();
  $("#phone").dataset.key = ""; renderClick();
}

/* --- подсказка графиков --- */
const tip = $("#tip");
function tipOn(root) {
  root.addEventListener("pointermove", e => {
    const el = e.target.closest("[data-tip]"); tip.hidden = !el; if (!el) return;
    tip.textContent = el.dataset.tip;
    tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = e.clientY + 14 + "px";
  });
  root.addEventListener("pointerleave", () => tip.hidden = true);
}

/* --- обзор --- */
function overview() {
  const s = sum;
  $("#kpis").innerHTML = `<div class="balance"><span>${esc(t("kpi.stolen"))}</span><b>${moneyShort(s.victim_amount)}</b><p>${esc(t("kpi.victims", {n: num(s.victims), d: count(s.days.length, "day")}))}</p></div>
    <div class="stats"><div><b>${num(s.operations)}</b><span>${esc(t("kpi.ops"))}</span></div><div><b>${num(s.fraud)}</b><span>${esc(t("kpi.fraud", {p: dec(100 * s.fraud / s.operations)}))}</span></div><div><b>${num(s.network.mules)}</b><span>${esc(t("kpi.mules"))}</span></div></div>
    <div class="quick">${[["check", "check"], ["net", "net"], ["ops", "list"], ["click", "bell"]].map(([g, i]) => `<button data-go="${g}"><span class="tile">${icon(i)}</span>${esc(t("q." + g))}</button>`).join("")}</div>`;
  $$("#kpis [data-go]").forEach(b => b.onclick = () => show(b.dataset.go));

  const W = 820, H = 290, L = 34, B = 24, max = Math.max(...s.days.map(d => d.n), 1), step = max > 100 ? 50 : 20, top = Math.ceil(max / step) * step, bw = (W - L) / s.days.length;
  let g = ""; for (let v = 0; v <= top; v += step) { const y = H - B - (H - B - 8) * v / top; g += `<line class="grid" x1="${L}" x2="${W}" y1="${y}" y2="${y}"/><text x="${L - 6}" y="${y + 4}" text-anchor="end">${v}</text>`; }
  s.days.forEach((d, i) => { const h = (H - B - 8) * d.n / top, x = L + i * bw, dt = new Date(d.date + "T00:00");
    g += `<rect class="b" x="${x + 1}" y="${H - B - h}" width="${Math.max(1, Math.min(24, bw - 2))}" height="${h}" rx="3"/>`;
    if (dt.getDate() === 1 || (s.days.length < 40 && i % 5 === 0)) g += `<text x="${x}" y="${H - 6}">${dayMon(dt)}</text>`;
    g += `<rect class="hit" x="${x}" y="0" width="${bw}" height="${H - B}" data-tip="${esc(t("days.tip", {date: dt.toLocaleDateString(loc()), n: num(d.n), amt: moneyShort(d.amount)}))}"/>`; });
  $("#days").innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(t("days.aria", {max}))}">${g}</svg>`;

  const hmx = Math.max(...s.hours, .001), hw = 24, pct = v => dec(100 * v);
  $("#hours").innerHTML = `<svg viewBox="0 0 606 170" role="img" aria-label="${esc(t("hours.aria"))}"><line class="grid" x1="0" x2="606" y1="146" y2="146"/>${s.hours.map((v, h) => `<rect class="b" x="${15 + h * hw + 1}" y="${146 - 122 * v / hmx}" width="${hw - 3}" height="${122 * v / hmx}" rx="3"/>${v === hmx ? `<text x="${15 + h * hw + 11}" y="${138 - 122 * v / hmx}" text-anchor="middle">${pct(v)}%</text>` : ""}${h % 3 ? "" : `<text x="${15 + h * hw + 11}" y="164" text-anchor="middle">${h}:00</text>`}<rect class="hit" x="${15 + h * hw}" y="0" width="${hw}" height="146" data-tip="${esc(t("hours.tip", {h, p: dec(100 * v, 2)}))}"/>`).join("")}</svg>`;

  const tot = s.operations || 1, ls = ["Лёгкий", "Простой", "Подозрительный"];
  $("#levels").innerHTML = `<div class="meter" aria-hidden="true">${ls.map(l => `<i class="${LV[l][0]}" style="width:${Math.max(.6, 100 * s.levels[l] / tot)}%"></i>`).join("")}</div>` +
    ls.map(l => `<div class="levelrow"><b>${num(s.levels[l])}</b>${level(l)}<p>${esc(actionText(l))} · ${dec(100 * s.levels[l] / tot)}%</p></div>`).join("");

  const m = s.schemes[0]?.n || 1;
  $("#schemes").innerHTML = s.schemes.map(x => `<button class="row" data-scheme="${x.id}" data-tip="${esc(t("schemes.tip", {amt: moneyShort(x.amount)}))}"><span>${esc(schemeName(x.id))}</span><span class="track"><i style="width:${100 * x.n / m}%"></i></span><b>${num(x.n)}</b></button>`).join("");
  $$("#schemes .row").forEach(b => b.onclick = () => openOps({scheme: b.dataset.scheme}));

  const im = s.ml.importance || [], k = im[0]?.[1] || 1;
  $("#ml").innerHTML = im.length ? `<p class="sub">${esc(t("ml.sub", {n: num(s.ml.seeds)}))}</p>` +
    im.slice(0, 9).map(([n, v]) => `<div class="row"><span>${esc(featName(n))}</span><span class="track"><i style="width:${100 * v / k}%"></i></span><b>${Math.round(100 * v)}%</b></div>`).join("")
    : `<p class="empty">${esc(t("ml.none"))}</p>`;

  $("#complaints").innerHTML = s.complaints.length ? `<table><thead><tr><th>${esc(t("cmp.id"))}</th><th>${esc(t("cmp.text"))}</th><th>${esc(t("cmp.found"))}</th><th class="n">${esc(t("cmp.n"))}</th></tr></thead><tbody>` + s.complaints.map(c =>
    `<tr><td class="t">${esc(c.complaint_id)}<br><small>${new Date(c.date + "T00:00").toLocaleDateString(loc())}</small></td><td lang="ru">${esc(c.text)}</td><td>${c.schemes.map(x => esc(schemeName(x))).join("<br>") || esc(t("cmp.none"))}</td><td class="n">${c.found ? `<button class="link" data-tx="${esc(c.tx_ids[0])}">${c.found} →</button>` : 0}</td></tr>`).join("") + "</tbody></table>" +
    (LANG === "ru" ? "" : `<p class="note">${esc(t("cmp.note"))}</p>`) : `<p class="empty">${esc(t("cmp.nofile"))}</p>`;
  $$("#complaints [data-tx]").forEach(b => b.onclick = () => openTx(b.dataset.tx));
}
function schemeOptions() {
  const sel = form.scheme, v = sel.value;
  sel.innerHTML = `<option value="">${esc(t("f.allSchemes"))}</option>` + sum.schemes.map(s => `<option value="${s.id}">${esc(schemeName(s.id).split(":")[0])}</option>`).join("");
  sel.value = v;
}

/* --- операции --- */
let offset = 0, lastOps = null; const form = $("#filters");
async function loadOps() {
  const p = new URLSearchParams(new FormData(form)); p.set("offset", offset);
  $("#table").innerHTML = `<p class="empty">${esc(t("loading"))}</p>`;
  try { lastOps = await api("/api/operations?" + p); renderTable(); }
  catch (e) { lastOps = null; $("#table").innerHTML = `<p class="empty">${esc(t("ops.fail", {m: e.message}))}</p>`; }
}
function renderTable() {
  const d = lastOps; if (!d) return;
  $("#table").innerHTML = d.total ? table(d.items) : `<p class="empty">${esc(t("ops.none"))}</p>`;
  $$("#table tr.go").forEach(r => r.onclick = () => openTx(r.dataset.tx));
  $("#page").textContent = d.total ? t("pg.of", {a: num(offset + 1), b: num(offset + d.items.length), n: num(d.total)}) + (document.documentElement.dataset.static ? t("pg.sample") : "") : ""; $("#prev").disabled = !offset; $("#next").disabled = offset + 50 >= d.total;
}
const table = rows => `<table><thead><tr><th>${esc(t("th.time"))}</th><th>${esc(t("th.client"))}</th><th>${esc(t("th.to"))}</th><th class="n">${esc(t("th.amount"))}</th><th class="n">${esc(t("th.ratio"))}</th><th>${esc(t("th.level"))}</th><th>${esc(t("th.reason"))}</th></tr></thead><tbody>${rows.map(o =>
  `<tr class="go" data-tx="${esc(o.transaction_id)}"><td class="t">${when(o.timestamp)}</td><td><button class="link">${esc(o.client_id)}</button></td><td><span class="who"><span class="tile s">${icon(o.type === "p2p" ? "send" : "shop")}</span>${esc(o.counterparty)}</span></td><td class="n"><b>${num(o.amount)}</b>${o.status === "failed" ? `<br><small>${esc(t("declined"))}</small>` : ""}</td><td class="n">×${o.ratio.toLocaleString(loc())}</td><td>${level(o.level)}</td><td>${esc(o.scheme ? schemeName(o.scheme) : t("noscheme"))}</td></tr>`).join("")}</tbody></table>`;
function openOps(f) { form.reset(); for (const [k, v] of Object.entries({level: f.q ? "" : "Подозрительный", ...f})) form.elements[k].value = v; offset = 0; loaded.add("ops"); show("ops"); loadOps(); }
form.onsubmit = e => { e.preventDefault(); offset = 0; loadOps(); };
$$("select", form).forEach(s => s.onchange = () => { offset = 0; loadOps(); });
$("#prev").onclick = () => { offset = Math.max(0, offset - 50); loadOps(); }; $("#next").onclick = () => { offset += 50; loadOps(); };

/* --- карточка операции --- */
const drawer = $("#drawer"); let back, card = null, aiAnswer = null;
function closeDrawer() { drawer.hidden = true; card = null; back?.focus?.(); }
document.addEventListener("keydown", e => e.key === "Escape" && !drawer.hidden && closeDrawer());
async function openTx(id) {
  if (drawer.hidden) back = document.activeElement;
  try { card = await api("/api/operations/" + encodeURIComponent(id)); aiAnswer = null; renderDrawer(); drawer.hidden = false; drawer.scrollTop = 0; $("#close").focus(); }
  catch (e) { fail(e); }
}
function renderDrawer() {
  const o = card; if (!o) return; const id = o.transaction_id, L10 = localized(o);
  drawer.setAttribute("aria-label", `${t(o.type)} ${o.transaction_id}`);
  drawer.innerHTML = `<header><div>${level(o.level)}<div class="big">${money(o.amount)}</div>${esc(t(o.type))} ${esc(o.client_id)} → ${esc(o.counterparty)}, ${when(o.timestamp)}</div><button id="close" aria-label="${esc(t("close"))}">✕</button></header>
    <div class="why" id="why"></div>
    <ul>${L10.facts.map(f => `<li>${esc(f)}</li>`).join("")}</ul>
    <div class="acts"><button id="ai" class="primary">${icon("spark")}${esc(t("ask"))}</button>${o.level === "Подозрительный" ? `<button id="send" class="danger">${esc(t(o.sent ? "sent" : "send"))}</button>` : ""}<button id="all">${esc(t("allops"))}</button></div>
    <h2>${esc(t("near"))}</h2><table><thead><tr><th>${esc(t("th.time"))}</th><th>${esc(t("th.to"))}</th><th class="n">${esc(t("th.amount"))}</th><th>${esc(t("th.level"))}</th></tr></thead><tbody>${o.history.map(h => `<tr class="${h.transaction_id === id ? "me" : ""}"><td class="t">${when(h.timestamp)}</td><td>${esc(h.counterparty)}</td><td class="n">${num(h.amount)}${h.status === "failed" ? " " + esc(t("declined.s")) : ""}</td><td>${level(h.level)}</td></tr>`).join("")}</tbody></table>`;
  renderWhy();
  $("#close").onclick = closeDrawer;
  $("#all").onclick = () => { closeDrawer(); openOps({q: o.client_id}); };
  if (o.sent) $("#send").disabled = true;
  $("#ai").onclick = async e => {
    const b = e.currentTarget, lang = LANG; b.disabled = true; b.textContent = t("asking");
    let a;
    try { a = await api(`/api/operations/${encodeURIComponent(id)}/explain?lang=${lang}`, {}); }
    catch (err) { a = {error: err.message}; }
    if (card === o && lang === LANG) { aiAnswer = {...a, lang}; renderDrawer(); }   // пока ИИ думал, могли открыть другую карточку или сменить язык
  };
  $("#send")?.addEventListener("click", async e => { try { addAlert(await api("/api/click/alerts", {transaction_id: id})); o.sent = true; e.target.textContent = t("sent"); e.target.disabled = true; } catch (err) { fail(err); } });
}
function renderWhy() {
  const o = card, a = aiAnswer, w = $("#why"), L10 = localized(o);
  if (!a || a.lang !== LANG) { w.innerHTML = `<p>${esc(L10.explanation)}</p><small>${esc(actionText(o.level))}</small>`; return; }
  if (!a.explanation) { w.innerHTML = `<p>${esc(L10.explanation)}</p><small>${esc(a.error)}</small>`; return; }
  w.innerHTML = `<p>${esc(a.explanation)}</p><small>${a.error ? esc(t("ai.err", {m: serverMsg(a.error)})) : esc(t("ai.opinion", {src: srcName(a.source), lvl: lvlName(a.level)}) + (a.level === o.level ? t("ai.same") : t("ai.diff", {lvl: lvlName(o.level)})))}</small>`;
}

/* --- след денег --- */
let netData = null;
async function loadNet() {
  $("#graph").innerHTML = `<p class="empty">${esc(t("net.loading"))}</p>`;
  try { netData = await api("/api/network"); renderNet(); } catch (e) { $("#graph").innerHTML = `<p class="empty">${esc(e.message)}</p>`; }
}
function renderNet() {
  const d = netData, box = $("#graph"); if (!d) return;
  if (!d.edges.length) { box.innerHTML = `<p class="empty">${esc(t("net.none"))}</p>`; return; }
  const label = id => id === "Жертвы" ? t("net.victims") : id === "Прочие" ? t("net.other") : id;
  const col = [[], [], [], []], pos = {}, val = {}, put = (i, id) => { const k = i + id; if (!(k in val)) { val[k] = 0; col[i].push(id); } return k; };
  const E = d.edges.map(e => { const i = {in: 0, mid: 1, out: 2}[e.kind], a = put(i, e.from), b = put(i + 1, e.to); val[a] += e.amount; val[b] += e.amount; return {...e, a, b}; });
  const W = 1240, X = [10, 330, 660, 1010], bw = 200, bh = 30, rows = Math.max(...col.map(c => c.length)), H = 50 + rows * 40;
  col.forEach((c, i) => { c.sort((a, b) => val[i + b] - val[i + a]); c.forEach((id, j) => pos[i + id] = [X[i], 44 + (H - 50) * (j + .5) / c.length - bh / 2]); });
  const top = Math.max(...E.filter(e => e.kind !== "in").map(e => e.amount));
  const edges = E.map(e => { const [x1, y1] = pos[e.a], [x2, y2] = pos[e.b], a = x1 + bw, m = (a + x2) / 2; return `<path class="edge" data-a="${esc(e.a)}" data-b="${esc(e.b)}" d="M${a},${y1 + bh / 2} C${m},${y1 + bh / 2} ${m},${y2 + bh / 2} ${x2},${y2 + bh / 2}" stroke-width="${Math.max(1.2, Math.min(12, 12 * Math.sqrt(e.amount / top)))}"/>`; }).join("");
  const note = (i, id) => i === 1 ? count(d.victims[id] || 0, "victim") : i === 3 ? (d.merchants.includes(id) ? t("net.cash") : d.collectors.includes(id) ? t("net.collector") : "") : "";
  const nodes = col.map((c, i) => c.map(id => { const [x, y] = pos[i + id], amt = E.filter(e => i ? e.b === i + id : e.a === i + id).reduce((s, e) => s + e.amount, 0), nm = label(id);
    return `<g class="node ${i === 1 ? "mule" : ""}" data-k="${esc(i + id)}" data-id="${esc(id)}" tabindex="0" role="button" aria-label="${esc(nm)}, ${moneyShort(amt)}" data-tip="${esc(nm)}: ${moneyShort(amt)}"><rect x="${x}" y="${y}" width="${bw}" height="${bh}" rx="8"/><text x="${x + 10}" y="${y + 20}">${esc(nm)}</text><text x="${x + bw - 10}" y="${y + 20}" text-anchor="end">${esc(note(i, id) || short(amt))}</text></g>`; }).join("")).join("");
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${[0, 1, 2, 3].map(i => `<text class="colhead" x="${X[i]}" y="20">${esc(t("net.c" + i))}</text>`).join("")}${edges}${nodes}</svg>`;
  const svg = $("svg", box); tipOn(svg);
  const walk = k => { const on = new Set([k]); for (let s = [k]; s.length;) { const c = s.pop(); E.forEach(e => e.a === c && !on.has(e.b) && (on.add(e.b), s.push(e.b))); } for (let s = [k]; s.length;) { const c = s.pop(); E.forEach(e => e.b === c && !on.has(e.a) && (on.add(e.a), s.push(e.a))); } return on; };
  $$(".node", svg).forEach(n => {
    const on = () => { const s = walk(n.dataset.k); svg.classList.add("dim"); $$(".node", svg).forEach(x => x.classList.toggle("on", s.has(x.dataset.k))); $$(".edge", svg).forEach(x => x.classList.toggle("on", s.has(x.dataset.a) && s.has(x.dataset.b))); };
    n.onpointerenter = n.onfocus = on; n.onpointerleave = n.onblur = () => svg.classList.remove("dim");
    const go = () => /^[CM]\w+$/.test(n.dataset.id) && openOps({q: n.dataset.id}); n.onclick = go; n.onkeydown = e => e.key === "Enter" && go();
  });
}

/* --- проверка перевода --- */
const cf = $("#checkform"); let verdict = null;
cf.onsubmit = async e => {
  e.preventDefault(); const f = Object.fromEntries(new FormData(cf)); f.amount = +f.amount;
  $("#verdict").innerHTML = `<p class="empty">${esc(t("chk.wait"))}</p>`;
  try { verdict = await api("/api/check", f); if (verdict.alert) addAlert(verdict.alert); renderVerdict(); }
  catch (err) { verdict = null; $("#verdict").innerHTML = `<p class="notice error">${esc(err.message)}</p>`; }
};
function renderVerdict() {
  const o = verdict; if (!o) { const p = $("#verdict .empty[data-i18n]"); if (p) p.textContent = t("chk.empty"); return; }
  const L10 = localized(o);
  $("#verdict").innerHTML = `${level(o.level)}<div class="big">${esc(actionText(o.level))}</div><div class="why"><p>${esc(L10.explanation)}</p><small>${esc(t(o.alert ? "chk.alert" : "chk.noalert"))}</small></div><ul>${L10.facts.map(x => `<li>${esc(x)}</li>`).join("")}</ul>`;
}
let exList = [];
async function examples() {
  const pick = async q => (await api("/api/operations?limit=200&" + q)).items;
  const [mule, shop, night, calm] = await Promise.all([pick("level=Подозрительный&scheme=mule_in"), pick("level=Подозрительный&scheme=fake_shop"), pick("level=Подозрительный&scheme=night_spree"), pick("level=Лёгкий")]);
  // Для «×50» берём пару, на которой видно среднее решение: сумма необычная, но получатель знакомый
  const pairs = calm.filter(o => o.type === "p2p" && o.ratio < 1.5).slice(0, 12).map(o => [o, {...o, amount: o.amount / o.ratio * 50}]);
  let ok = pairs[0]?.[0], x50 = null;
  for (const [o, big] of pairs) {
    const r = await api("/api/check", body(big)).catch(() => null);
    if (r?.level === "Простой") { ok = o; x50 = big; break; }
  }
  exList = [["ex.ok", ok], ["ex.x50", x50], ["ex.mule", mule[0]], ["ex.shop", shop[0]], ["ex.night", night[0]]].filter(x => x[1]);
  if (ok) fill(ok);
  renderExamples();
}
const body = o => ({client_id: o.client_id, counterparty: o.counterparty, amount: Math.round(o.amount), timestamp: o.timestamp.slice(0, 16)});
const fill = o => { cf.client_id.value = o.client_id; cf.counterparty.value = o.counterparty; cf.amount.value = Math.round(o.amount); cf.timestamp.value = o.timestamp.slice(0, 16); };
function renderExamples() {
  $("#examples").innerHTML = exList.map((x, i) => `<button type="button" data-i="${i}">${esc(t(x[0]))}</button>`).join("");
  $$("#examples button").forEach(b => b.onclick = () => { fill(exList[b.dataset.i][1]); cf.requestSubmit(); });
}

/* --- Click --- */
let alerts = [], current = null, hold = 0;
async function loadInbox() { try { alerts = await api("/api/click/alerts"); current ??= alerts.find(a => a.status === "new" && a.kind !== "crime")?.id; renderClick(); } catch (e) { fail(e); } }
const reason = a => a.reasons?.[LANG] ?? a.reason;
function addAlert(a) {
  if (alerts.some(x => x.id === a.id)) return; alerts.unshift(a); alerts = alerts.slice(0, 200);
  const cur = alerts.find(x => x.id === current); if (a.kind !== "crime" && (!cur || (cur.status !== "new" && Date.now() > hold))) current = a.id;   // ответ клиента видно 6 секунд
  if (!$("#click").hidden) return renderClick();   // лента и так на экране
  const el = document.createElement("button"); el.className = "toast";
  el.innerHTML = `<b>${esc(t(a.type === "p2p" ? "toast.p2p" : "toast.payment"))}</b>${money(a.amount)}, ${esc(a.client_id)} → ${esc(a.counterparty)}<br><small>${esc(schemeName(a.scheme))}</small>`;
  el.onclick = () => { current = a.id; el.remove(); show("click"); }; const box = $("#toasts"); box.prepend(el); [...box.children].slice(3).forEach(x => x.remove()); setTimeout(() => el.remove(), 7000);
  renderClick();
}
function renderClick() {
  const n = alerts.filter(a => a.status === "new").length; $("#badge").hidden = !n; $("#badge").textContent = n;
  if ($("#click").hidden) return;
  const a = alerts.find(x => x.id === current);
  const done = a && a.status !== "new", text = a && t(done ? "done." + a.status : "ask." + a.kind);
  const key = a ? a.id + a.status + LANG : "none" + LANG;   // не перерисовываем открытое окно, пока клиент читает
  const phone = $("#phone");
  if (phone.dataset.key !== key) {
    phone.dataset.key = key;
    phone.innerHTML = `<div class="bar"><span>${a ? hm(a.timestamp) : "--:--"}</span><span>Click</span></div>
      <div class="card"><small>${esc(t("ph.card"))}</small><b>•••••• ${esc(t("cur"))}</b><small>${esc(t("ph.hidden"))}</small></div>
      <div class="quick">${[["send", "ph.send"], ["shop", "ph.pay"], ["qr", "ph.qr"], ["clock", "ph.hist"]].map(([i, k]) => `<span><span class="tile">${icon(i)}</span>${esc(t(k))}</span>`).join("")}</div>` +
      (a ? `<div class="sheet ${done ? a.status : ""}"><span class="tile big">${icon(done ? "check" : "bell")}</span>
        <h3>${esc(text[0])}</h3><p>${esc(t("ph.for", {op: t(a.type), cp: a.counterparty}))}</p><strong>${money(a.amount)}</strong><p>${esc(text[1])}</p>
        ${!done && text[2] ? `<button class="danger" data-a="not_me">${esc(text[2])}</button><button data-a="me">${esc(text[3])}</button>` : ""}</div>`
      : `<div class="sheet"><span class="tile big">${icon("check")}</span><h3>${esc(t("ph.calm"))}</h3><p>${esc(t("ph.calm.t"))}</p></div>`);
    $$("#phone [data-a]").forEach(b => b.onclick = async () => { try { Object.assign(a, await api(`/api/click/alerts/${a.id}/answer`, {answer: b.dataset.a})); hold = Date.now() + 6000; renderClick(); } catch (e) { fail(e); } });
  }
  $("#inbox").innerHTML = alerts.length ? alerts.slice(0, 40).map(x => `<div class="alert"><div><b>${money(x.amount)}</b> ${esc(x.client_id)} → ${esc(x.counterparty)}</div><button class="link" data-id="${esc(x.id)}">${esc(t("click.show"))}</button><p>${esc(reason(x))}</p><p>${esc(t("click.src", {st: t("st." + x.status), src: srcName(x.source)}))}</p></div>`).join("") : `<p class="empty">${esc(t("click.inboxEmpty"))}</p>`;
  $$("#inbox [data-id]").forEach(b => b.onclick = () => { current = b.dataset.id; renderClick(); });
}

/* --- поток операций --- */
let es, seen = 0, feed = []; const play = $("#play");
function playBtn() {
  play.innerHTML = es ? `<span class="live" aria-hidden="true"></span>${esc(t("stop"))} (${num(seen)})` : `${icon("play")}<span class="full">${esc(t("play"))}</span><span class="short">${esc(t("play.s"))}</span>`;
  play.setAttribute("aria-pressed", String(!!es));
}
function stop() { es?.close(); es = null; playBtn(); }
function renderFeed() {
  if (!feed.length) return;
  $("#feed").innerHTML = feed.map(o => `<li><time>${hm(o.timestamp)}</time>${level(o.level)}<span class="way">${esc(o.client_id)} → ${esc(o.counterparty)}</span><b>${money(o.amount)}</b></li>`).join("");
}
play.onclick = () => {
  if (es) return stop();
  seen = 0; feed = []; alerts = alerts.filter(a => a.source !== "поток операций"); current = alerts.find(a => a.status === "new" && a.kind !== "crime")?.id; $("#feed").replaceChildren(); show("click");
  es = new EventSource("/api/stream?speed=4"); playBtn();
  es.onmessage = m => { const o = JSON.parse(m.data); seen++; playBtn(); if (o.alert) addAlert(o.alert); feed = [o, ...feed].slice(0, 6); renderFeed(); };
  es.addEventListener("end", stop); es.onerror = stop;
};

(async () => {
  applyStatic();
  try {
    sum = await api("/api/summary");
    schemeOptions(); overview(); tipOn($("#overview")); $("#status").hidden = true; show("overview"); examples().catch(() => {}); loadInbox();
    if (!sum.llm) { sum.llm = await api("/api/llm"); head(); }   // на сайте статус LLM приходит отдельно, чтобы не задерживать экран
  } catch (e) { fail(e); }
})();
