"""Qalqon AI: веб-пульт аналитика и оповещения Click. Запуск: python -m antifraud.server --stage 1"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import pickle
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Literal

import httpx
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import data, pipeline
from .detectors import SCHEMES
from .evaluate import complaint_coverage
from .explain import LLM, facts, load_env, localized, money, template
from .i18n import LANGS, bundle, lang_of
from .online import OnlineScorer
from .pipeline import ACTIONS, HIGH, LIGHT, MEDIUM

WEB = Path(__file__).resolve().parent.parent / "web"
CODE = Path(__file__).resolve().parent


class CheckIn(BaseModel):
    client_id: str = Field(min_length=1, max_length=40)
    counterparty: str = Field(min_length=1, max_length=40)
    amount: float = Field(gt=0, le=1e12)
    timestamp: datetime | None = None


class AnswerIn(BaseModel):
    answer: Literal["me", "not_me"]


class AlertIn(BaseModel):
    transaction_id: str = Field(min_length=1, max_length=40)


STREAM = "поток операций"
# Только здесь ответу «это я» можно верить: в остальных схемах телефон может быть у мошенника
TRUSTABLE = {"night_spree", "new_shop_spree", "alien_service", "limit_probe"}


def kind(scheme: str) -> str:
    """Что спросить на телефоне: хозяина карты, обманутого клиента или никого (счёт мошенника)."""
    return "crime" if scheme in ("mule_out", "cash_out") else "scam" if scheme in ("mule_in", "fake_shop") else "card"


class State:
    """Результат анализа в памяти и очередь алертов Click."""

    def __init__(self, stage: int, root: str, use_cache: bool = True):
        self.stage, self.root = stage, root
        tx, self.clients, self.merchants = data.load(stage, root)
        self.res = self._analyze(tx, use_cache)
        self.t, self.s = self.res.tx, self.res.scores
        self.current = self.t["stage"] == stage
        self.pos = pd.Series(np.arange(len(self.t)), index=self.t["transaction_id"])
        self.scorer = OnlineScorer(self.res, self.clients, self.merchants)
        self.llm = LLM()
        self.alerts: deque = deque(maxlen=200)
        self.lock = threading.Lock()
        self.trusted: set = set()   # пары «клиент — получатель», которые клиент подтвердил
        self.blocked: set = set()   # клиенты, попросившие заблокировать карту
        path = Path("complaints.csv")
        self.complaints = complaint_coverage(self.res, pd.read_csv(path)) if path.exists() else pd.DataFrame()

    def _analyze(self, tx, use_cache):
        # Кэш зависит от данных и кода: поменяли что-то — считаем заново
        files = [Path(self.root) / f"stage{s}/{n}.csv" for s in range(1, self.stage + 1) for n in data.REQUIRED]
        stamp = [(str(p), p.stat().st_mtime_ns) for p in [*files, *sorted(CODE.glob("*.py"))]]
        cache = Path(f"outputs/cache_stage{self.stage}.pkl")
        if use_cache and cache.exists():
            with cache.open("rb") as f:
                old, res = pickle.load(f)   # файл создаёт только эта программа
            if old == stamp:
                return res
        res = pipeline.analyze(tx, self.clients, self.merchants)
        cache.parent.mkdir(exist_ok=True)
        with cache.open("wb") as f:
            pickle.dump((stamp, res), f)
        return res

    def row(self, tx_id: str):
        if tx_id not in self.pos.index:
            raise HTTPException(404, "Операция не найдена")
        i = int(self.pos[tx_id])
        return self.t.iloc[i], self.s.iloc[i]

    def push(self, row, scores, source: str) -> dict:
        """Отправить алерт в Click: в ленту и, если задан CLICK_WEBHOOK_URL, на внешний адрес."""
        # В потоке ждать ответ LLM нельзя, остальные алерты она объясняет (без ключа — правила)
        reason = template(row, scores) if source == STREAM else self.llm.review(row, scores, timeout=6)["explanation"]
        with self.lock:
            for a in self.alerts:
                if a["transaction_id"] == row["transaction_id"] and row["transaction_id"] != "CHECK":
                    return a
            alert = brief(row) | {"id": f"A{datetime.now():%H%M%S%f}", "sent_at": datetime.now().isoformat(timespec="seconds"),
                                  "reason": reason, "reasons": {lg: template(row, scores, lg) for lg in LANGS} | {"ru": reason}, "source": source, "status": "new", "kind": kind(row["scheme"]), "webhook": "не настроен"}
            self.alerts.appendleft(alert)
        url = os.getenv("CLICK_WEBHOOK_URL")
        if url:
            try:
                alert["webhook"] = f"код {httpx.post(url, json=alert, timeout=5).status_code}"
            except httpx.HTTPError as e:
                alert["webhook"] = f"ошибка {type(e).__name__}"
        return alert


def finite(x) -> float:
    """NaN и бесконечность нельзя передать в JSON."""
    return float(x) if np.isfinite(x) else 0.0


def brief(r: pd.Series) -> dict:
    return {"transaction_id": r["transaction_id"], "timestamp": r["timestamp"].isoformat(), "client_id": r["client_id"],
            "counterparty": r["counterparty"], "type": r["type"], "status": r["status"], "amount": finite(r["amount"]),
            "amount_text": money(finite(r["amount"])), "ratio": round(finite(r["ratio"]), 1), "score": round(float(r["score"]), 2),
            "level": r["level"], "scheme": r["scheme"], "scheme_text": SCHEMES.get(r["scheme"], "")}


def create_app(state: State) -> FastAPI:
    app = FastAPI(title="Qalqon AI — антифрод")
    t = state.t

    @app.middleware("http")
    async def headers(request: Request, call_next):
        # Писать в API может только сама страница пульта
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and origin.split("//")[-1] != request.headers.get("host"):
            return Response("Чужой источник запроса", 403)
        r = await call_next(request)
        r.headers["Cache-Control"] = "no-cache"   # после правок страница сразу новая
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"
        return r

    @app.get("/api/summary")
    def summary():
        cur = t[state.current]
        bad = cur[cur["is_fraud"] == 1]
        day = bad.groupby(bad["timestamp"].dt.date).agg(n=("amount", "size"), amount=("amount", "sum"))
        day = day.reindex(pd.date_range(cur["timestamp"].min().date(), cur["timestamp"].max().date()).date, fill_value=0)   # дни без находок тоже видны
        schemes = bad.groupby("scheme").agg(n=("amount", "size"), amount=("amount", "sum")).sort_values("n", ascending=False)
        n = state.res.network
        # Ущерб считаем по деньгам жертв: переводы самих дропов, счетов обнала и сборщиков — это те же деньги дальше по цепочке
        stopped = bad[(bad["status"] == "success") & ~bad["scheme"].isin(["mule_out", "cash_out", "cash_merchant"])
                      & ~bad["client_id"].isin(n.mules | n.cash | n.collectors)]
        return {"stage": state.stage, "operations": len(cur), "fraud": len(bad), "period": [str(cur["timestamp"].min()), str(cur["timestamp"].max())],
                "victim_amount": float(stopped["amount"].sum()), "victims": int(stopped["client_id"].nunique()),
                "levels": {k: int((cur["level"] == k).sum()) for k in (LIGHT, MEDIUM, HIGH)}, "actions": ACTIONS,
                "days": [{"date": str(d), "n": int(v.n), "amount": float(v.amount)} for d, v in day.iterrows()],
                "schemes": [{"id": k, "name": SCHEMES[k], "n": int(v.n), "amount": float(v.amount)} for k, v in schemes.iterrows()],
                "hours": cur.groupby("hour")["is_fraud"].mean().reindex(range(24), fill_value=0).round(5).tolist(),
                "network": {"mules": len(n.mules & set(cur["recipient_id"].dropna())), "mules_total": len(n.mules),   # активные на этапе и за всю историю
                            "cash": len(n.cash), "collectors": len(n.collectors), "merchants": len(n.cash_merchants)},
                "ml": state.res.report["ml"], "llm": {"ready": state.llm.ready, "model": state.llm.model if state.llm.ready else None},
                "complaints": state.complaints.to_dict("records"), "i18n": bundle()}

    @app.get("/api/operations")
    def operations(level: str = "", scheme: str = "", q: str = "", sort: Literal["time", "amount", "score"] = "time",
                   offset: int = 0, limit: int = 50):
        m = state.current.copy()
        if level:
            m &= t["level"] == level
        if scheme:
            m &= t["scheme"] == scheme
        if q := q.strip().upper():
            m &= (t["transaction_id"] == q) | (t["client_id"] == q) | (t["counterparty"] == q)
        d = t[m].sort_values({"time": "timestamp", "amount": "amount", "score": "score"}[sort], ascending=False, kind="stable")
        offset, limit = max(0, offset), min(max(1, limit), 200)
        return {"total": len(d), "items": [brief(r) for _, r in d.iloc[offset:offset + limit].iterrows()]}

    @app.get("/api/operations/{tx_id}")
    def operation(tx_id: str):
        r, s = state.row(tx_id)
        own = t[t["client_id"] == r["client_id"]]
        at = own.index.get_loc(r.name)
        return brief(r) | {"action": ACTIONS[r["level"]], "facts": facts(r, s), "explanation": template(r, s), "usual": money(r["usual"]),
                           "ml_score": round(float(r["ml_score"]), 2), "anomaly": round(float(r["anomaly"]), 3),
                           "i18n": localized(r, s), "history": [brief(x) for _, x in own.iloc[max(0, at - 12): at + 8].iterrows()]}

    @app.post("/api/operations/{tx_id}/explain")
    def explain(tx_id: str, lang: str = "ru"):
        return state.llm.review(*state.row(tx_id), lang=lang_of(lang))

    @app.post("/api/check")
    def check(body: CheckIn):
        ts = pd.Timestamp(body.timestamp).tz_localize(None) if body.timestamp else t["timestamp"].max() + pd.Timedelta(minutes=1)
        try:
            r, s = state.scorer.check(body.client_id.strip().upper(), body.amount, body.counterparty.strip().upper(), ts)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if r["client_id"] in state.blocked:
            raise HTTPException(422, "Карта этого клиента заблокирована по его просьбе")
        if r["level"] == HIGH and (r["client_id"], r["counterparty"]) in state.trusted:
            r["level"] = MEDIUM
        out = brief(r) | {"action": ACTIONS[r["level"]], "facts": facts(r, s), "explanation": template(r, s), "i18n": localized(r, s), "alert": None}
        if r["level"] == HIGH:
            out["alert"] = state.push(r, s, "проверка перевода")
        return out

    @app.get("/api/network")
    def network(limit: int = 5):
        """Самые крупные цепочки: жертвы → дропы → счета обнала → вывод."""
        n, ok = state.res.network, t[(t["status"] == "success") & state.current]
        p = ok[ok["type"] == "p2p"]
        top = p[p["recipient_id"].isin(n.mules)].groupby("recipient_id")["amount"].sum().nlargest(min(max(1, limit), 30)).index
        inn = p[p["recipient_id"].isin(top) & ~p["client_id"].isin(n.mules | n.cash)]
        mid = p[p["client_id"].isin(top) & p["recipient_id"].isin(n.cash)]
        best = mid.groupby(["client_id", "recipient_id"])["amount"].sum().groupby(level=0, group_keys=False).nlargest(3).index
        mid = mid[pd.MultiIndex.from_frame(mid[["client_id", "recipient_id"]]).isin(best)]
        spend = ok[ok["client_id"].isin(mid["recipient_id"]) & ok["scheme"].isin(["cash_out", "cash_merchant"])]
        edges = []
        for d, kind in ((inn.assign(client_id="Жертвы"), "in"), (mid, "mid"), (spend, "out")):
            g = d.groupby(["client_id", "counterparty"])["amount"].agg(["sum", "size"]).reset_index()
            if kind == "out":
                keep = set(g.groupby("counterparty")["sum"].sum().nlargest(6).index)
                g["counterparty"] = g["counterparty"].where(g["counterparty"].isin(keep), "Прочие")
                g = g.groupby(["client_id", "counterparty"])[["sum", "size"]].sum().reset_index()
            edges += [{"from": a, "to": b, "amount": float(v), "n": int(c), "kind": kind} for a, b, v, c in g.itertuples(index=False)]
        senders = inn.groupby("recipient_id")["client_id"].nunique()
        return {"edges": edges, "victims": {k: int(v) for k, v in senders.items()}, "collectors": sorted(n.collectors),
                "merchants": sorted(n.cash_merchants)}

    @app.get("/api/stream")
    async def stream(request: Request, speed: float = 4):
        """Воспроизведение реальных операций последних дней периода по порядку времени."""
        bad = t[state.current & (t["is_fraud"] == 1)]
        start = bad["timestamp"].max().normalize() - pd.Timedelta(days=2)
        feed = t[state.current & (t["timestamp"] >= start)]
        # Честные операции прореживаем, чтобы в коротком демо было видно все уровни
        light = feed["level"] == LIGHT
        feed = feed[~light | (np.arange(len(feed)) % 12 == 0)]
        with state.lock:   # повторный запуск демо начинается с чистой ленты
            state.alerts = deque((a for a in state.alerts if a["source"] != STREAM), maxlen=200)
        delay = 1 / min(max(speed, .5), 20)

        async def events():
            for i, r in feed.iterrows():
                if await request.is_disconnected():
                    return
                item = brief(r)
                if r["level"] == HIGH:
                    item["alert"] = await asyncio.to_thread(state.push, r, state.s.loc[i], STREAM)
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
                await asyncio.sleep(delay)
            yield "event: end\ndata: {}\n\n"
        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/api/click/alerts")
    def alerts():
        return list(state.alerts)

    @app.post("/api/click/alerts")
    def send(body: AlertIn):
        r, s = state.row(body.transaction_id)
        if r["level"] != HIGH:
            raise HTTPException(422, "Алерт отправляется только по уровню «Подозрительный»")
        return state.push(r, s, "аналитик")

    @app.post("/api/click/alerts/{alert_id}/answer")
    def answer(alert_id: str, body: AnswerIn):
        with state.lock:
            for a in state.alerts:
                if a["id"] == alert_id:
                    if body.answer == "not_me":
                        a["status"] = "cancelled" if a["kind"] == "scam" else "blocked"
                        if a["status"] == "blocked":
                            state.blocked.add(a["client_id"])
                    elif a["kind"] == "card":
                        a["status"] = "confirmed"
                        if a["scheme"] in TRUSTABLE:
                            state.trusted.add((a["client_id"], a["counterparty"]))
                    else:   # обманутый человек уверен, что всё в порядке: решает оператор
                        a["status"] = "review"
                    return a
        raise HTTPException(404, "Алерт не найден")

    @app.get("/api/submission.csv")
    def download():
        sub = pipeline.submission(state.res, state.stage, state.root)
        return Response(sub.to_csv(index=False), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="submission_stage{state.stage}.csv"'})

    for f in sorted(WEB.iterdir()):   # статика пульта: скрипты, стили, логотипы
        if f.is_file() and f.suffix in (".js", ".css", ".svg", ".png", ".webm", ".mp4") and f.name != "index.html":
            app.add_api_route(f"/{f.name}", (lambda f=f: FileResponse(f)), include_in_schema=False)
    app.add_api_route("/", lambda: FileResponse(WEB / "index.html"), include_in_schema=False)
    return app


def main():
    import uvicorn
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage", type=int, default=1)
    ap.add_argument("--root", default="data")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args()
    load_env()
    uvicorn.run(create_app(State(a.stage, a.root, not a.no_cache)), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
