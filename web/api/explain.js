"use strict";
/* «Спросить ИИ» на сайте: функция Vercel, единственный серверный код веб-демо (собирает antifraud/export_static.py).
   GET /api/explain                  — отвечает ли LLM (проверка коротким запросом) и какая модель
   GET /api/explain?id=T…&lang=ru    — уровень и объяснение для одной операции

   Доступ к LLM: свой ключ из LLM_API_KEY, LLM_BASE_URL, LLM_MODEL (переменные проекта Vercel),
   а без него — Vercel AI Gateway по токену самого проекта, хранить ключ не нужно.
   Посетитель передаёт только номер операции: факты берутся из готовой карточки, поэтому чужой запрос
   к LLM через сайт не отправить. Удачные ответы хранят CDN и память функции, повторный вопрос не тратит лимит. */
const fs = require("node:fs"), path = require("node:path");
const {shards, levels, prompt, notes} = require("./_llm.json");   // из explain.py: один промпт на сервер и сайт

const answers = new Map();   // вопрос → ответ или ожидание ответа; выручает, когда запрос прошёл мимо CDN
const GATEWAY = "https://ai-gateway.vercel.sh/v1", GATEWAY_MODEL = "anthropic/claude-haiku-5.5";

function access(req) {
  const {LLM_API_KEY: key, LLM_BASE_URL: base, LLM_MODEL: model} = process.env;
  if (key) return {key, base: (base || "https://api.openai.com/v1").replace(/\/+$/, ""), model: model || ""};
  return {key: req.headers["x-vercel-oidc-token"] || "", base: GATEWAY, model: model || GATEWAY_MODEL};
}

function findFacts(id) {
  const k = [...id].reduce((s, c) => s + c.charCodeAt(0), 0) % shards;
  const file = path.join(__dirname, "..", "data", "cards", `${k}.json`);
  return fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8"))[id]?.i18n?.ru?.facts : undefined;
}

/* Тот же разбор, что в LLM.review из explain.py */
function parse(text) {
  if (Array.isArray(text)) text = text.map(p => p.text || "").join("");
  text = String(text || "").split("</think>").pop();
  const ans = JSON.parse(text.slice(text.indexOf("{"), text.lastIndexOf("}") + 1));
  const said = String(ans.level).replace(/^[\s«»"'.]+|[\s«»"'.]+$/g, "").toLowerCase();
  const level = levels.find(x => x.toLowerCase() === said);
  if (!level || typeof ans.explanation !== "string" || !ans.explanation.trim()) throw new SyntaxError("ответ не по формату");
  return {level, explanation: ans.explanation.trim()};
}

/* DeepSeek и Qwen по умолчанию долго размышляют и не уложились бы в 20 секунд (то же в no_thinking из explain.py) */
function noThinking(base, model) {
  if (base.includes("api.deepseek.com")) return {thinking: {type: "disabled"}};
  if (base.includes("openrouter.ai") && /^(deepseek|qwen)\//.test(model)) return {reasoning: {effort: "none"}};
  return {};
}

async function call({key, base, model}, messages) {
  const r = await fetch(`${base}/chat/completions`, {
    method: "POST", signal: AbortSignal.timeout(20000),
    headers: {"Content-Type": "application/json", Authorization: `Bearer ${key}`},
    body: JSON.stringify({model, messages, ...noThinking(base, model)}),
  });
  if (!r.ok) throw Object.assign(new Error((await r.text()).slice(0, 500)), {status: r.status});
  return (await r.json()).choices[0].message.content;
}

async function review(llm, facts, lang) {
  const text = await call(llm, [{role: "system", content: prompt + (notes[lang] || "")},
                                {role: "user", content: "Факты:\n- " + facts.join("\n- ")}]);
  return {...parse(text), source: llm.model, error: null};
}

/* Ключ или токен ещё не значит, что LLM ответит: шлюз отказывает, например, без привязанной карты */
let probe = null;
function alive(llm) {
  if (!probe || probe.until < Date.now()) probe = {until: Date.now() + 60000,
    ok: call(llm, [{role: "user", content: "Ответь одним словом: да"}]).then(() => true, e => { console.error("LLM", e.status || "", e); return false; })};
  return probe.ok;
}

module.exports = async (req, res) => {
  const send = (status, body, cache = "no-store") => {
    res.statusCode = status;
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    res.setHeader("Cache-Control", cache);
    res.end(JSON.stringify(body));
  };
  if (req.method !== "GET") return send(405, {error: "Только GET"});
  if (req.headers.authorization) return send(400, {error: "Заголовок Authorization не нужен"});   // с ним CDN не кэширует
  const llm = access(req), ready = Boolean(llm.key && llm.model);
  if (req.url === "/api/explain") {
    const ok = ready && await alive(llm);
    return send(200, {ready: ok, model: ok ? llm.model : null}, `public, max-age=0, s-maxage=${ok ? 3600 : 60}`);
  }

  // Строгий вид адреса: лишний параметр обошёл бы кэш и потратил лимит
  const q = /^\/api\/explain\?id=(T\d{1,20})&lang=(ru|uz|en)$/.exec(req.url);
  if (!q) return send(400, {error: "Нужны id операции и язык"});
  const facts = findFacts(q[1]);
  if (!facts) return send(404, {error: "Операция не найдена"});
  if (!ready) return send(503, {error: "Ключ LLM не задан"});
  const question = `${q[1]}|${q[2]}`;
  try {
    if (!answers.has(question)) answers.set(question, review(llm, facts, q[2]));
    send(200, await answers.get(question), "public, max-age=0, s-maxage=2592000");
  } catch (e) {
    answers.delete(question);
    console.error("LLM", e.status || "", e);   // причина видна в журнале Vercel
    send(502, {error: e.status ? `LLM вернула код ${e.status}` : `LLM недоступна: ${e.name}`});
  }
};
