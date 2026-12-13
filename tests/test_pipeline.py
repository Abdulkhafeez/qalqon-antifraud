import json

import httpx
import numpy as np
import pandas as pd
import pytest
from conftest import T0
from fastapi.testclient import TestClient

from antifraud import data, pipeline
from antifraud.explain import LLM, template


@pytest.fixture
def project(world, tmp_path, monkeypatch):
    """Папка с данными двух этапов, как на хакатоне."""
    world.add_mules()
    world.pay("C7", T0 + pd.Timedelta(days=26, hours=3), 900_000, "M4")
    tx, clients, merchants = world.frames()
    cut = T0 + pd.Timedelta(days=20)
    for s, part in ((1, tx[tx["timestamp"] < cut]), (2, tx[tx["timestamp"] >= cut])):
        d = tmp_path / "data" / f"stage{s}"
        d.mkdir(parents=True)
        part.drop(columns="stage").to_csv(d / "transactions.csv", index=False)
        clients.to_csv(d / "clients.csv", index=False)
        merchants.to_csv(d / "merchants.csv", index=False)
    monkeypatch.chdir(tmp_path)
    for k in ("LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "CLICK_WEBHOOK_URL"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path


def test_stage2_submission_has_only_stage2(project):
    res = pipeline.run(2, log=lambda *_: None)
    sub = pipeline.submission(res, 2)
    ids = pd.read_csv("data/stage2/transactions.csv")["transaction_id"]
    assert sub["transaction_id"].tolist() == ids.tolist()
    assert sub["is_fraud"].sum() >= 1
    assert set(res.tx["level"]) <= {"Лёгкий", "Простой", "Подозрительный"}
    assert ((res.tx["level"] == "Подозрительный") == (res.tx["is_fraud"] == 1)).all()


def test_result_is_reproducible(project):
    a, b = (pipeline.run(2, log=lambda *_: None).tx for _ in range(2))
    assert (a["is_fraud"] == b["is_fraud"]).all() and np.allclose(a["ml_score"], b["ml_score"])


def test_missing_stage_and_columns_give_clear_errors(project):
    with pytest.raises(data.DataError, match="stage3"):
        data.load(3)
    (project / "data/stage1/clients.csv").write_text("id\n1\n")
    with pytest.raises(data.DataError, match="client_id"):
        data.load(1)


def test_deepseek_thinking_is_off(project, monkeypatch):
    res, sent = pipeline.run(1, log=lambda *_: None), []
    for base in ("https://api.deepseek.com", "https://llm.example/v1"):
        monkeypatch.setenv("LLM_BASE_URL", base)
        llm(monkeypatch, lambda r: sent.append(json.loads(r.content)) or httpx.Response(500)).review(res.tx.iloc[0], res.scores.iloc[0])
    assert sent[0]["thinking"] == {"type": "disabled"} and "thinking" not in sent[1]


def llm(monkeypatch, handler):
    monkeypatch.setenv("LLM_API_KEY", "test")
    monkeypatch.setenv("LLM_MODEL", "m")
    return LLM(httpx.Client(transport=httpx.MockTransport(handler)), cache=None)


def answer(text):
    return lambda req: httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def test_llm_answer_cache_and_privacy(project, monkeypatch):
    res = pipeline.run(1, log=lambda *_: None)
    i = res.tx.index[res.tx["is_fraud"] == 1][0]
    calls = []

    def handler(req):
        calls.append(req.content.decode())
        return answer('```json\n{"level": "Подозрительный", "explanation": "Деньги ушли дропу."}\n```')(req)
    m = llm(monkeypatch, handler)
    out = [m.review(res.tx.loc[i], res.scores.loc[i]) for _ in range(2)]
    assert out[0] == out[1] and out[0]["source"] == "m" and len(calls) == 1
    body = json.loads(calls[0])["messages"][1]["content"]
    assert res.tx.loc[i, "client_id"] not in body.split() and res.tx.loc[i, "transaction_id"] not in body


@pytest.mark.parametrize("handler", [lambda r: httpx.Response(500), answer("не json"), answer('{"level": "Ужас", "explanation": "x"}')])
def test_llm_failure_falls_back_to_rules(project, monkeypatch, handler):
    res = pipeline.run(1, log=lambda *_: None)
    r, s = res.tx.iloc[0], res.scores.iloc[0]
    out = llm(monkeypatch, handler).review(r, s)
    assert out["source"] == "правила" and out["error"] and out["explanation"] == template(r, s)


@pytest.fixture
def api(project):
    from antifraud.server import State, create_app
    return TestClient(create_app(State(2, "data", use_cache=False)))


def test_api_flow(api):
    s = api.get("/api/summary").json()
    assert s["stage"] == 2 and s["fraud"] >= 1 and sum(s["levels"].values()) == s["operations"]
    bad = api.get("/api/operations", params={"level": "Подозрительный"}).json()["items"][0]["transaction_id"]
    card = api.get(f"/api/operations/{bad}").json()
    assert card["facts"] and card["explanation"]
    a = api.post("/api/click/alerts", json={"transaction_id": bad}).json()
    assert a["status"] == "new"
    api.post("/api/click/alerts", json={"transaction_id": bad})
    assert len(api.get("/api/click/alerts").json()) == 1
    assert api.post(f"/api/click/alerts/{a['id']}/answer", json={"answer": "not_me"}).json()["status"] == "blocked"
    assert api.get("/api/submission.csv").text.startswith("transaction_id,is_fraud")


def test_api_check_and_errors(api):
    night = {"client_id": "C9", "counterparty": "MULE1", "amount": 3_000_000, "timestamp": "2026-08-25T14:00"}
    r = api.post("/api/check", json=night).json()
    assert r["level"] == "Подозрительный" and r["scheme"] == "mule_in" and r["alert"]
    calm = api.post("/api/check", json=night | {"counterparty": "M0", "amount": 40_000}).json()
    assert calm["level"] == "Лёгкий" and calm["alert"] is None
    assert api.post("/api/check", json=night | {"client_id": "NOPE"}).status_code == 422
    assert api.post("/api/check", json=night | {"amount": -5}).status_code == 422
    assert api.get("/api/operations/NOPE").status_code == 404
    assert api.post("/api/check", json=night, headers={"Origin": "http://evil.example"}).status_code == 403


def test_huge_amount_to_known_recipient_asks_for_confirmation(api):
    r = api.post("/api/check", json={"client_id": "C9", "counterparty": "M0", "amount": 900_000, "timestamp": "2026-08-25T14:00"}).json()
    assert r["level"] == "Простой" and r["alert"] is None


@pytest.mark.parametrize("fmt", ["%Y-%m-%dT%H:%M:%S", "%d.%m.%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"])
def test_stage2_may_use_another_date_format(project, fmt):
    p = project / "data/stage2/transactions.csv"
    tx = pd.read_csv(p, parse_dates=["timestamp"])
    tx.assign(timestamp=tx["timestamp"].dt.strftime(fmt)).to_csv(p, index=False)
    loaded = data.load(2)[0]
    assert loaded.loc[loaded["stage"] == 2, "timestamp"].min() == tx["timestamp"].min()


def test_repeated_rows_do_not_block_the_answer(project):
    p = project / "data/stage2/transactions.csv"
    tx = pd.read_csv(p)
    pd.concat([tx, tx.tail(2)]).to_csv(p, index=False)
    assert len(pipeline.submission(pipeline.run(2, log=lambda *_: None), 2)) == len(tx)


@pytest.mark.parametrize("text", ['{"level": "«подозрительный»", "explanation": "x"}',
                                  '<think>{?}</think>{"level": "Подозрительный", "explanation": "x"}'])
def test_llm_answer_formats(project, monkeypatch, text):
    res = pipeline.run(1, log=lambda *_: None)
    out = llm(monkeypatch, answer(text)).review(res.tx.iloc[0], res.scores.iloc[0])
    assert out["level"] == "Подозрительный" and out["error"] is None


def test_new_client_and_deceived_client(api):
    """У MULE2 нет ни одной покупки. Обманутый человек не может сам разрешить перевод дропу."""
    body = {"client_id": "MULE2", "counterparty": "MULE1", "amount": 500_000, "timestamp": "2026-08-25T14:00"}
    a = api.post("/api/check", json=body | {"client_id": "C9"}).json()["alert"]
    assert a["kind"] == "scam"
    assert api.post(f"/api/click/alerts/{a['id']}/answer", json={"answer": "me"}).json()["status"] == "review"
    assert api.post("/api/check", json=body).json()["level"] == "Подозрительный"


def test_blocked_card_stays_blocked(api):
    night = {"client_id": "C11", "counterparty": "M4", "amount": 900_000, "timestamp": "2026-08-30T03:00"}
    a = api.post("/api/check", json=night).json()["alert"]
    api.post(f"/api/click/alerts/{a['id']}/answer", json={"answer": "not_me"})
    assert api.post("/api/check", json=night | {"counterparty": "M0"}).status_code == 422


def test_ui_languages(api):
    """Пульт на трёх языках: схемы, факты, объяснения и причины алертов переведены, уровни остаются исходными."""
    from antifraud.i18n import LANGS
    s = api.get("/api/summary").json()
    for lang in LANGS:
        assert set(s["i18n"]["schemes"][lang]) == set(s["i18n"]["schemes"]["ru"])
        assert set(s["i18n"]["actions"][lang]) == set(s["i18n"]["actions"]["ru"])
        assert all(n in s["i18n"]["features"][lang] for n, _ in s["ml"].get("importance", []))
    bad = api.get("/api/operations", params={"level": "Подозрительный"}).json()["items"][0]["transaction_id"]
    card = api.get(f"/api/operations/{bad}").json()
    assert card["i18n"]["ru"] == {"facts": card["facts"], "explanation": card["explanation"]}
    texts = {lang: card["i18n"][lang]["explanation"] for lang in LANGS}
    assert len(set(texts.values())) == 3 and "so‘m" in " ".join(card["i18n"]["uz"]["facts"])
    assert all(len(card["i18n"][lang]["facts"]) == len(card["facts"]) for lang in LANGS)
    assert api.post(f"/api/operations/{bad}/explain", params={"lang": "en"}).json()["explanation"] == texts["en"]
    a = api.post("/api/click/alerts", json={"transaction_id": bad}).json()
    assert set(a["reasons"]) == set(LANGS) and a["reasons"]["ru"] == a["reason"]


def test_static_pages_are_served(api):
    for path in ("/", "/app.js", "/i18n.js", "/style.css", "/logo.svg"):
        assert api.get(path).status_code == 200
    assert "Qalqon" in api.get("/").text


def test_damage_counts_only_victims_money(project):
    """Ущерб — деньги жертв: переводы дропов, счетов обнала и сборщиков не складываются второй раз."""
    from antifraud.server import State, create_app
    st = State(2, "data", use_cache=False)
    s = TestClient(create_app(st)).get("/api/summary").json()
    cur, n = st.t[st.current], st.res.network
    bad = cur[(cur["is_fraud"] == 1) & (cur["status"] == "success") & ~cur["scheme"].isin(["mule_out", "cash_out", "cash_merchant"])]
    victims = bad[~bad["client_id"].isin(n.mules | n.cash | n.collectors)]
    assert s["victim_amount"] == pytest.approx(float(victims["amount"].sum())) and s["victims"] == victims["client_id"].nunique()
    assert s["network"]["mules_total"] == len(n.mules) >= s["network"]["mules"]
