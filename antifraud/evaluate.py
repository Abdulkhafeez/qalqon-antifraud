"""Самопроверка без разметки: подмешиваем синтетические схемы в честные данные и считаем, сколько нашли.

Это НЕ оценка F2 организаторов. Это проверка, что код ловит новые случаи, которых нет в обучении.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import pipeline
from .config import Config, DEFAULT


def inject(tx, clients, merchants, n: int = 25, seed: int = 7):
    """Добавить по `n` случаев каждой схемы со случайными людьми, временем и суммами."""
    rng = np.random.default_rng(seed)
    rows, new_clients, new_merch = [], [], []
    size = tx.groupby("client_id")["amount"].agg(["size", "median"])
    pool = size[(size["size"] >= 20) & (size["size"] <= 300)].index.to_numpy()
    shops = merchants[merchants["merchant_category"].isin([6, 20])]["merchant_id"].to_numpy()
    online = merchants[merchants["merchant_category"].isin([6, 20]) & merchants["latitude"].isna()]["merchant_id"].to_numpy() if "latitude" in merchants else shops
    far = merchants[merchants["latitude"].notna() & ~merchants["latitude"].between(39, 43)] if "latitude" in merchants else merchants.iloc[:0]
    home = merchants[merchants["latitude"].between(41.1, 41.5) & merchants["longitude"].between(69, 69.5)]["merchant_id"].to_numpy()
    start, span = tx["timestamp"].min(), (tx["timestamp"].max() - tx["timestamp"].min()).days - 6
    k = 0

    def add(kind, ts, client, amount, merchant=None, recipient=None, status="success"):
        nonlocal k
        k += 1
        rows.append({"timestamp": ts, "transaction_id": f"SYN{k}", "client_id": client, "amount": float(round(amount)), "status": status,
                     "type": "p2p" if recipient else "payment", "merchant_id": merchant, "recipient_id": recipient, "stage": 1, "kind": kind})

    def when(h=None):
        d = start.normalize() + pd.Timedelta(days=int(rng.integers(2, span)))
        return d + pd.Timedelta(minutes=int(rng.integers(0, 60)), hours=int(rng.integers(0, 24) if h is None else h))

    def mins(a, b):
        return pd.Timedelta(minutes=float(rng.uniform(a, b)))

    for i in range(n):
        victim = lambda: rng.choice(pool)   # noqa: E731
        usual = lambda c: size.loc[c, "median"]   # noqa: E731
        mule, sink = f"CSYNM{i}", f"CSYNS{i % 5}"
        new_clients += [mule, sink]
        ts = when()
        for _ in range(4):
            c, ts = victim(), ts + mins(120, 900)
            amt = usual(c) * rng.uniform(6, 40)
            add("дроп: вход", ts, c, amt, recipient=mule)
            add("дроп: выход", ts + mins(12, 90), mule, amt * rng.uniform(.82, .97), recipient=sink)
        c = victim()
        add("скрытая кража: перевод", ts + mins(60, 90), c, usual(c) * rng.uniform(1, 4), recipient=mule)
        for m in rng.choice(shops, 3, replace=False):
            add("скрытая кража: покупки", ts + mins(90, 1500), c, usual(c) * rng.uniform(.7, 2), m)
        c, ts, m = victim(), when(), rng.choice(shops)
        for _ in range(int(rng.integers(3, 6))):
            add("проверка карты", ts, c, rng.uniform(1000, 6000), m)
            ts += mins(.5, 4)
        add("трата после проверки", ts + mins(15, 80), c, usual(c) * rng.uniform(8, 30), rng.choice(shops))
        c, ts, m = victim(), when(), rng.choice(shops)
        amt = max(usual(c) * rng.uniform(30, 90), 2e6)
        for j in range(3):
            add("подбор лимита", ts, c, amt, m, status="failed" if j == 0 else "success")
            amt, ts = amt * rng.uniform(.5, .75), ts + mins(1, 6)
        c = victim()
        add("ночная покупка в интернете", when(int(rng.integers(1, 5))), c, max(usual(c) * rng.uniform(9, 40), 2e5), rng.choice(online))
        if len(far) and len(home):
            c, ts = victim(), when(14)
            add("(фон) покупка дома", ts, c, usual(c), rng.choice(home))
            add("невозможное перемещение", ts + mins(30, 100), c, usual(c) * rng.uniform(1.5, 6), far["merchant_id"].sample(1, random_state=i).iloc[0])
        if i < max(2, n // 5):
            m, ts = f"MSYN{i}", when()
            new_merch.append((m, ts - pd.Timedelta(days=1)))
            for _ in range(15):
                add("магазин-однодневка", ts + mins(0, 4 * 1440), victim(), rng.uniform(1e5, 9e5), m)

    extra = pd.DataFrame(rows)
    cl = pd.concat([clients, pd.DataFrame({"client_id": sorted(set(new_clients)), "registration_date": start})], ignore_index=True)
    me = pd.concat([merchants, pd.DataFrame(new_merch, columns=["merchant_id", "registration_date"]).assign(merchant_category=6)], ignore_index=True)
    return pd.concat([tx, extra.drop(columns="kind")], ignore_index=True), cl, me, extra[["transaction_id", "kind"]]


def self_check(tx, clients, merchants, cfg: Config = DEFAULT, n: int = 25, seed: int = 7, log=lambda *_: None) -> pd.DataFrame:
    """Полнота по каждой подмешанной схеме."""
    t2, c2, m2, truth = inject(tx, clients, merchants, n, seed)
    res = pipeline.analyze(t2, c2, m2, cfg, log=log)
    flags = res.tx.set_index("transaction_id")["is_fraud"]
    truth = truth.assign(found=truth["transaction_id"].map(flags))
    return truth.groupby("kind")["found"].agg(операций="size", найдено="sum", полнота="mean").round(3)


def complaint_coverage(res, complaints: pd.DataFrame, days_before: int = 4) -> pd.DataFrame:
    """Нашла ли программа операции, на которые жалуются клиенты (за несколько дней до жалобы)."""
    t, rows = res.tx, []
    for r in complaints.itertuples():
        day = pd.Timestamp(r.complaint_date)
        d = t[(t["client_id"] == r.client_id) & (t["is_fraud"] == 1) & (t["timestamp"] >= day - pd.Timedelta(days=days_before))
              & (t["timestamp"] < day + pd.Timedelta(days=1))]
        rows.append({"complaint_id": r.complaint_id, "client_id": r.client_id, "date": str(day.date()), "text": r.text,
                     "found": len(d), "schemes": d["scheme"].unique().tolist(), "tx_ids": d["transaction_id"].tolist()})
    return pd.DataFrame(rows)


def honesty_check(res) -> pd.DataFrame:
    """Похожи ли находки на честных людей? Разметка не нужна: вернулся ли клиент позже в тот же магазин.

    Честный покупатель возвращается примерно в каждом четвёртом случае, вор с чужой картой — почти никогда.
    """
    t = res.tx
    later = t.groupby(["client_id", "counterparty"])["timestamp"].transform("max") - t["timestamp"] > pd.Timedelta(days=1)
    pay = t["type"] == "payment"
    honest = pay & t["new_cp"] & t["category"].isin(DEFAULT.resale_categories) & (t["ratio"] >= 4) & (t["is_fraud"] == 0)
    rows = {"честные новые покупки": honest}
    rows |= {k: pay & (t["is_fraud"] == 1) & (t["scheme"] == k) for k in t.loc[t["is_fraud"] == 1, "scheme"].unique()}
    out = pd.DataFrame({k: {"покупок": int(m.sum()), "вернулись в магазин": later[m].mean(), "ночью": t.loc[m, "night"].mean()}
                        for k, m in rows.items() if m.sum() >= 20}).T
    return out.astype({"покупок": int}).sort_values("вернулись в магазин", ascending=False).round(3)
