"use strict";
/* Веб-демо без Python-сервера: ответы /api/* берутся из заранее сохранённых JSON (antifraud/export_static.py).
   Только «Спросить ИИ» обращается к настоящей функции /api/explain (web/api/explain.js); без неё остаются правила.
   Подключается только в статической копии сайта, перед app.js. */
(() => {
  const SHARDS = 64, cache = {};
  const load = p => cache[p] ??= window.__realFetch(p).then(r => { if (!r.ok) throw new Error(p); return r.json(); });
  window.__realFetch = window.fetch.bind(window);
  const json = (body, status = 200) => new Response(JSON.stringify(body), {status, headers: {"Content-Type": "application/json"}});
  const shard = id => [...id].reduce((s, c) => s + c.charCodeAt(0), 0) % SHARDS;
  const KIND = s => ["mule_out", "cash_out"].includes(s) ? "crime" : ["mule_in", "fake_shop"].includes(s) ? "scam" : "card";
  const alerts = [];
  let seq = 0;

  async function ops(q) {
    const all = await load("/data/ops.json"), s = (q.get("q") || "").trim().toUpperCase();
    let d = all.filter(o => (!q.get("level") || o.level === q.get("level")) && (!q.get("scheme") || o.scheme === q.get("scheme")) &&
      (!s || o.transaction_id === s || o.client_id === s || o.counterparty === s));
    const key = {time: "timestamp", amount: "amount", score: "score"}[q.get("sort") || "time"];
    d = d.slice().sort((a, b) => a[key] < b[key] ? 1 : a[key] > b[key] ? -1 : 0);
    const off = Math.max(0, +q.get("offset") || 0), lim = Math.min(Math.max(1, +q.get("limit") || 50), 200);
    return {total: d.length, items: d.slice(off, off + lim)};
  }
  async function card(id) {
    const c = (await load(`/data/cards/${shard(id)}.json`).catch(() => ({})))[id];
    if (c) return c;
    const o = (await load("/data/ops.json")).find(x => x.transaction_id === id);
    if (!o) return null;
    const why = {ru: "Подробная карточка этой операции есть в локальной версии пульта.", uz: "Ushbu operatsiyaning batafsil kartochkasi pultning lokal versiyasida bor.", en: "The full card for this operation is available in the local console."};
    return {...o, facts: [], explanation: why.ru, history: [o], i18n: Object.fromEntries(Object.entries(why).map(([k, v]) => [k, {facts: [], explanation: v}]))};
  }
  function alertFrom(c, source) {
    const reasons = Object.fromEntries(Object.entries(c.i18n || {}).map(([k, v]) => [k, v.explanation]));
    return {...c, id: `S${Date.now()}${seq++}`, sent_at: new Date().toISOString(), reason: c.explanation, reasons, source, status: "new", kind: KIND(c.scheme), webhook: "веб-демо"};
  }

  const llmStatus = () => window.__realFetch("/api/explain").then(r => r.json()).catch(() => ({ready: false, model: null}));
  async function askAI(id, lang) {
    const r = await window.__realFetch(`/api/explain?id=${id}&lang=${lang}`).catch(() => null);
    if (!r) return {error: "LLM недоступна: нет связи"};
    return r.json().catch(() => ({error: r.status === 404 ? "LLM отключена в веб-демо" : `LLM вернула код ${r.status}`}));   // не JSON: функции нет или она упала
  }

  window.fetch = async (url, opt = {}) => {
    const u = new URL(url, location.href);
    if (!u.pathname.startsWith("/api/")) return window.__realFetch(url, opt);
    const p = u.pathname, post = (opt.method || "GET") === "POST", body = opt.body ? JSON.parse(opt.body) : {};
    if (p === "/api/summary") return json(await load("/data/summary.json"));
    if (p === "/api/llm") return json(await llmStatus());
    if (p === "/api/network") return json(await load("/data/network.json"));
    if (p === "/api/operations") return json(await ops(u.searchParams));
    let m = /^\/api\/operations\/([^/]+)(\/explain)?$/.exec(p);
    if (m) {
      const c = await card(decodeURIComponent(m[1]));
      if (!c) return json({detail: "Операция не найдена"}, 404);
      if (!m[2]) return json(c);
      const lang = u.searchParams.get("lang") || "ru";
      const rules = {level: c.level, explanation: (c.i18n?.[lang] || c).explanation, source: "правила"};
      if (!c.facts.length) return json({...rules, error: "Для этой операции нет фактов в веб-демо"});
      const a = await askAI(c.transaction_id, lang);
      return json(a.explanation ? a : {...rules, error: a.error});
    }
    if (p === "/api/check") {
      const r = (await load("/data/checks.json"))[[body.client_id, body.counterparty, Math.round(body.amount), (body.timestamp || "").slice(0, 16)].join("|")];
      if (!r) return json({detail: "В веб-демо проверяются только готовые примеры"}, 422);
      if (r.alert) { r.alert = {...r.alert, id: `S${Date.now()}${seq++}`, status: "new"}; alerts.unshift(r.alert); }
      return json(r);
    }
    if (p === "/api/click/alerts" && !post) return json(alerts);
    if (p === "/api/click/alerts") {
      const c = await card(body.transaction_id);
      if (!c || c.level !== "Подозрительный") return json({detail: "Алерт отправляется только по уровню «Подозрительный»"}, 422);
      const a = alerts.find(x => x.transaction_id === c.transaction_id) || alertFrom(c, "аналитик");
      if (!alerts.includes(a)) alerts.unshift(a);
      return json(a);
    }
    m = /^\/api\/click\/alerts\/([^/]+)\/answer$/.exec(p);
    if (m) {
      const a = alerts.find(x => x.id === m[1]);
      if (!a) return json({detail: "Алерт не найден"}, 404);
      a.status = body.answer === "not_me" ? (a.kind === "scam" ? "cancelled" : "blocked") : a.kind === "card" ? "confirmed" : "review";
      return json(a);
    }
    return json({detail: "Нет в веб-демо"}, 404);
  };

  /* Поток операций: сохранённая лента проигрывается с той же скоростью, что и на сервере */
  window.EventSource = class {
    constructor(url) {
      const speed = Math.min(Math.max(+new URL(url, location.href).searchParams.get("speed") || 4, .5), 20);
      this.listeners = {}; this.closed = false;
      load("/data/feed.json").then(feed => {
        let i = 0;
        this.timer = setInterval(() => {
          if (this.closed) return;
          if (i >= feed.length) { clearInterval(this.timer); return this.listeners.end?.forEach(f => f({data: "{}"})); }
          const o = {...feed[i++]};
          if (o.alert) { o.alert = {...o.alert, id: `F${i}${Date.now()}`, status: "new"}; alerts.unshift(o.alert); alerts.splice(200); }
          this.onmessage?.({data: JSON.stringify(o)});
        }, 1000 / speed);
      }, () => this.onerror?.());
    }
    addEventListener(n, f) { (this.listeners[n] ??= []).push(f); }
    close() { this.closed = true; clearInterval(this.timer); }
  };
})();
