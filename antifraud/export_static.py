"""Статическая копия пульта для хостинга без Python (Vercel). Запуск: python -m antifraud.export_static --stage 2

Ответы API заранее сохраняются в JSON, а web/static.js подменяет fetch и EventSource.
В веб-демо работают все разделы; проверка перевода — для готовых примеров.
«Спросить ИИ» отвечает функция Vercel web/api/explain.js: она берёт факты из тех же карточек.
Файл ответа (submission.csv) в копию не попадает.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from .explain import LANG_NOTE, LEVELS, PROMPT
from .pipeline import HIGH, LIGHT, MEDIUM
from .server import STREAM, WEB, State, brief, create_app

SHARDS = 64


def shard(tx_id: str) -> int:
    """Тот же хеш считает static.js: сумма кодов символов по модулю SHARDS."""
    return sum(map(ord, tx_id)) % SHARDS


def slim(b: dict) -> dict:
    return {k: v for k, v in b.items() if k not in ("scheme_text", "amount_text")}


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def export_function(out: Path) -> None:
    """Функция «Спросить ИИ»: промпт и разбивка карточек общие с Python, чтобы не разошлись."""
    (out / "api").mkdir(parents=True, exist_ok=True)
    shutil.copy(WEB / "api/explain.js", out / "api/explain.js")
    dump(out / "api/_llm.json", {"shards": SHARDS, "levels": LEVELS, "prompt": PROMPT, "notes": LANG_NOTE})


def export(stage: int, root: str, out: Path, light: int = 1500, medium_cards: int = 600, feed_len: int = 400) -> None:
    state = State(stage, root)
    api = TestClient(create_app(state))
    t = state.t[state.current]
    if out.exists():  # привязку к проекту Vercel (.vercel) сохраняем, остальное собираем заново
        for p in out.iterdir():
            if p.name != ".vercel":
                shutil.rmtree(p) if p.is_dir() else p.unlink()
    (out / "data").mkdir(parents=True)
    (out / ".vercelignore").write_text(".env*\n", encoding="utf-8")

    for f in WEB.iterdir():
        if f.is_file() and f.suffix in (".js", ".css", ".svg", ".png", ".html"):
            shutil.copy(f, out / f.name)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    html = html.replace('<script src="/app.js"></script>', '<script src="/static.js"></script>\n<script src="/app.js"></script>')
    (out / "index.html").write_text(html.replace("<html lang=\"ru\">", "<html lang=\"ru\" data-static=\"1\">"), encoding="utf-8")

    summary = api.get("/api/summary").json()
    del summary["llm"]   # подключена ли LLM, страница узнаёт у самой функции
    dump(out / "data/summary.json", summary)
    export_function(out)

    # Операции: все подозрительные и «простые», плюс последние спокойные для примеров и таблицы
    keep = t[t["level"].isin([HIGH, MEDIUM])]
    calm = t[t["level"] == LIGHT].sort_values("timestamp", kind="stable").tail(light)
    ops = pd.concat([keep, calm]).sort_values("timestamp", kind="stable")
    dump(out / "data/ops.json", [slim(brief(r)) for _, r in ops.iterrows()])

    # Подробные карточки: все подозрительные, самые уверенные «простые», жалобы и спокойные p2p для примеров
    ids = set(keep.loc[keep["level"] == HIGH, "transaction_id"])
    ids |= set(keep[keep["level"] == MEDIUM].nlargest(medium_cards, "score")["transaction_id"])
    ids |= {x for c in summary["complaints"] for x in c["tx_ids"]}
    ids |= set(calm.loc[calm["type"] == "p2p", "transaction_id"].tail(300))
    cards: dict[int, dict] = {}
    for tx_id in sorted(ids):
        c = api.get(f"/api/operations/{tx_id}").json()
        c["history"] = [slim(h) for h in c["history"]]
        cards.setdefault(shard(tx_id), {})[tx_id] = slim(c)
    for k, v in cards.items():
        dump(out / f"data/cards/{k}.json", v)

    dump(out / "data/network.json", api.get("/api/network").json())

    # Проверка перевода: готовые ответы для примеров, которые предлагает страница
    pick = lambda q: api.get("/api/operations", params={"limit": 200, **q}).json()["items"]
    def body(o):
        return {"client_id": o["client_id"], "counterparty": o["counterparty"], "amount": float(np.floor(o["amount"] + .5)),
                "timestamp": o["timestamp"][:16]}

    # Та же логика выбора, что в examples() из app.js: пара, где ×50 даёт «Простой»
    pairs = [o for o in pick({"level": LIGHT}) if o["type"] == "p2p" and o["ratio"] < 1.5][:12]
    ok = pairs[0] if pairs else None
    for o in pairs:
        big = o | {"amount": o["amount"] / o["ratio"] * 50}
        if api.post("/api/check", json=body(big)).json().get("level") == MEDIUM:
            ok = o
            break
    examples = [pick({"level": HIGH, "scheme": s})[:1] for s in ("mule_in", "fake_shop", "night_spree")]
    cases = [x[0] for x in examples if x]
    if ok:
        cases += [ok, ok | {"amount": ok["amount"] / ok["ratio"] * 50}]
    checks = {}
    for o in cases:
        b = body(o)
        r = api.post("/api/check", json=b)
        if r.status_code == 200:
            checks["|".join([b["client_id"], b["counterparty"], str(int(b["amount"])), b["timestamp"]])] = r.json()
    dump(out / "data/checks.json", checks)

    # Поток: те же операции, что отдаёт /api/stream, с готовыми алертами
    bad = state.t[state.current & (state.t["is_fraud"] == 1)]
    start = bad["timestamp"].max().normalize() - pd.Timedelta(days=2)
    feed = state.t[state.current & (state.t["timestamp"] >= start)]
    feed = feed[(feed["level"] != LIGHT) | (np.arange(len(feed)) % 12 == 0)].head(feed_len)
    items = []
    for i, r in feed.iterrows():
        item = slim(brief(r))
        if r["level"] == HIGH:
            item["alert"] = slim(state.push(r, state.s.loc[i], STREAM))
        items.append(item)
    dump(out / "data/feed.json", items)

    (out / "vercel.json").write_text(json.dumps({
        "functions": {"api/explain.js": {"maxDuration": 30, "includeFiles": "data/cards/**"}},
        "headers": [{"source": "/(.*)", "headers": [{"key": "X-Content-Type-Options", "value": "nosniff"},
                                                   {"key": "Content-Security-Policy",
                                                    "value": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'"}]}],
    }, indent=1), encoding="utf-8")
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file()) / 1e6
    print(f"{out}: {len(ops)} операций, {len(ids)} карточек, {len(checks)} примеров проверки, поток {len(items)}, {size:.1f} МБ")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage", type=int, default=2)
    ap.add_argument("--root", default="data")
    ap.add_argument("--out", default="site")
    a = ap.parse_args()
    export(a.stage, a.root, Path(a.out))


if __name__ == "__main__":
    main()
