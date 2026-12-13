"""Функция «Спросить ИИ» для сайта на Vercel: запускаем её в Node с подставным API."""
import json
import shutil
import subprocess

import pytest

from antifraud.explain import LANG_NOTE, PROMPT, no_thinking
from antifraud.export_static import dump, export_function, shard

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен Node.js")
TX = "T123456789012"
GOOD = {"choices": [{"message": {"content": '```json\n{"level": "«подозрительный»", "explanation": " Деньги ушли дропу. "}\n```'}}]}
RUN = """
const [url, method, env, headers, reply, times] = JSON.parse(process.argv[1]);
for (const k of ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"]) delete process.env[k];
Object.assign(process.env, env);
const calls = []; console.error = () => {};
globalThis.fetch = async (u, o) => { calls.push({url: u, auth: o.headers.Authorization, body: JSON.parse(o.body)});
  if (reply.down) throw new TypeError("fetch failed");
  return new Response(JSON.stringify(reply.body), {status: reply.status || 200}); };
const res = {headers: {}, setHeader(k, v) { this.headers[k] = v; }, end(b) { this.body = JSON.parse(b); }};
const ask = () => require("./api/explain.js")({url, method, headers}, res);
Promise.all(Array.from({length: times}, ask)).then(ask).then(() => console.log(JSON.stringify({status: res.statusCode, cache: res.headers["Cache-Control"], body: res.body, calls})));
"""


@pytest.fixture
def ask(tmp_path):
    export_function(tmp_path)
    facts = {"ru": {"facts": ["Перевод 5 000 сум в 03:10", "Счёт получателя открыт 1 дн. назад"]}}
    dump(tmp_path / f"data/cards/{shard(TX)}.json", {TX: {"client_id": "C777", "i18n": facts}})

    def run(url, env=None, headers=None, method="GET", extra=0, **reply):
        out = subprocess.run(["node", "-e", RUN, json.dumps([url, method, env or {}, headers or {}, reply or {"body": GOOD}, extra])],
                             cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=30)
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout)
    return run


OIDC = {"x-vercel-oidc-token": "project-token"}
URL = f"/api/explain?id={TX}&lang="


def test_gateway_without_key(ask):
    """Без своего ключа — AI Gateway по токену проекта; в запросе только факты."""
    r = ask(URL + "uz", headers=OIDC)
    assert r["status"] == 200 and "s-maxage" in r["cache"]
    assert r["body"] == {"level": "Подозрительный", "explanation": "Деньги ушли дропу.", "source": "anthropic/claude-haiku-5.5", "error": None}
    call, = r["calls"]
    assert call["url"] == "https://ai-gateway.vercel.sh/v1/chat/completions" and call["auth"] == "Bearer project-token"
    system, user = call["body"]["messages"]
    assert system["content"] == PROMPT + LANG_NOTE["uz"] and "Счёт получателя" in user["content"]
    assert "C777" not in json.dumps(call["body"]) and TX not in json.dumps(call["body"])


def test_own_key_wins_and_stays_on_server(ask):
    env = {"LLM_API_KEY": "secret", "LLM_BASE_URL": "https://llm.example/v1/", "LLM_MODEL": "m"}
    r = ask(URL + "ru", env, OIDC)
    assert r["calls"][0]["url"] == "https://llm.example/v1/chat/completions" and r["calls"][0]["auth"] == "Bearer secret"
    assert r["calls"][0]["body"]["model"] == r["body"]["source"] == "m" and "secret" not in json.dumps(r["body"])


@pytest.mark.parametrize("base, model, extra", [
    ("https://openrouter.ai/api/v1", "deepseek/deepseek-v4.1-flash-1017", {"reasoning": {"effort": "none"}}),
    ("https://openrouter.ai/api/v1", "google/gemini-3.8-flash", {}),   # у Gemini размышления не отключаются, запрос бы отклонили
    ("https://api.deepseek.com", "deepseek-flash", {"thinking": {"type": "disabled"}}),
    ("https://llm.example/v1", "m", {})])
def test_thinking_is_off_on_site_and_server(ask, base, model, extra):
    call, = ask(URL + "ru", {"LLM_API_KEY": "secret", "LLM_BASE_URL": base, "LLM_MODEL": model})["calls"]
    assert call["url"] == base + "/chat/completions"
    assert {k: v for k, v in call["body"].items() if k not in ("model", "messages")} == extra == no_thinking(base, model)


def test_repeat_question_is_asked_once(ask):
    assert len(ask(URL + "ru", headers=OIDC, extra=3)["calls"]) == 1
    assert len(ask(URL + "ru", headers=OIDC, extra=1, status=500, body={})["calls"]) == 2   # ошибку не запоминаем


def test_authorization_header_cannot_skip_cdn_cache(ask):
    r = ask(URL + "ru", headers=OIDC | {"authorization": "x"})
    assert r["status"] == 400 and not r["calls"]


def test_status(ask):
    r = ask("/api/explain", headers=OIDC, extra=3)
    assert r["body"] == {"ready": True, "model": "anthropic/claude-haiku-5.5"} and len(r["calls"]) == 1
    off = {"ready": False, "model": None}
    assert ask("/api/explain", headers=OIDC, status=403, body={})["body"] == off   # токен есть, но шлюз отказал
    for r in (ask("/api/explain"), ask("/api/explain", {"LLM_API_KEY": "secret"})):   # нет ключа; ключ без модели
        assert r["body"] == off and not r["calls"]


@pytest.mark.parametrize("url, method, status", [
    (URL + "ru&x=1", "GET", 400), (URL + "fr", "GET", 400), ("/api/explain?id=../../x&lang=ru", "GET", 400),
    ("/api/explain?id=T999&lang=ru", "GET", 404), (URL + "ru", "POST", 405)])
def test_bad_requests_never_reach_llm(ask, url, method, status):
    """Посетитель не может отправить в LLM свой текст или обойти кэш лишним параметром."""
    r = ask(url, headers=OIDC, method=method)
    assert r["status"] == status and r["body"]["error"] and not r["calls"] and r["cache"] == "no-store"


@pytest.mark.parametrize("reply, error", [
    ({"status": 429, "body": {}}, "LLM вернула код 429"), ({"down": True}, "LLM недоступна: TypeError"),
    ({"body": {"choices": [{"message": {"content": "не json"}}]}}, "LLM недоступна: SyntaxError"),
    ({"body": {"choices": [{"message": {"content": '{"level": "Ужас", "explanation": "x"}'}}]}}, "LLM недоступна: SyntaxError")])
def test_failure_is_reported_and_not_cached(ask, reply, error):
    r = ask(URL + "ru", headers=OIDC, **reply)
    assert r["status"] == 502 and r["body"] == {"error": error} and r["cache"] == "no-store"
