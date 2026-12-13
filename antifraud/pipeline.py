"""Весь путь: данные → признаки → детекторы → ML → уровень риска и объяснение."""
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import data, detectors, model
from .config import Config, DEFAULT
from .features import enrich
from .network import Network, find_network

LIGHT, MEDIUM, HIGH = "Лёгкий", "Простой", "Подозрительный"
ACTIONS = {LIGHT: "Пропустить, записать в лог", MEDIUM: "Запросить подтверждение: SMS-код или Push",
           HIGH: "Заблокировать и отправить алерт в Click"}


@dataclass
class Result:
    tx: pd.DataFrame          # операции + признаки + score, level, scheme, is_fraud
    scores: pd.DataFrame      # уверенность каждого детектора
    network: Network
    report: dict


def unusual(t: pd.DataFrame) -> pd.Series:
    """Странно, но не доказательство: просим подтверждение, а не блокируем."""
    return ((t["ratio"] >= 15) & (t["amount"] >= 2 * t["p95"])) | ((t["ratio"] >= 10) & t["new_cp"]) | (t["night"] & (t["ratio"] >= 5) & t["new_cp"])


def analyze(tx: pd.DataFrame, clients: pd.DataFrame, merchants: pd.DataFrame, cfg: Config = DEFAULT, log=print) -> Result:
    started = time.time()
    tx = tx.sort_values("timestamp", kind="stable").reset_index(drop=True)
    t = enrich(tx, clients, merchants, cfg)
    net = find_network(t, cfg)
    log(f"[{time.time() - started:4.0f} с] сеть: дропов {len(net.mules)}, счетов обнала {len(net.cash)}, кассовых мерчантов {len(net.cash_merchants)}")
    s = detectors.run(t, merchants, net, cfg)
    log(f"[{time.time() - started:4.0f} с] детекторы отработали")
    strong = s.max(axis=1) >= 0.8
    proba, ml_report = model.learn(t, strong, cfg)
    t["ml_score"] = proba
    t["anomaly"] = model.anomaly(model.matrix(t), cfg)
    # Находки одной модели не отличаются от честных покупок, поэтому она просит код, а не блокирует
    s["ml"] = np.where(proba >= cfg.ml_flag_threshold, 0.3, np.where(proba >= 0.15, 0.2, 0.0))
    log(f"[{time.time() - started:4.0f} с] ML обучена на {ml_report['seeds']} уверенных находках")

    t["score"] = s.max(axis=1)
    t["scheme"] = s.idxmax(axis=1).where(t["score"] > 0, "")
    t["is_fraud"] = (t["score"] >= cfg.fraud_threshold).astype(int)
    odd = (t["anomaly"] >= 0.995) | unusual(t)
    t["level"] = np.select([t["is_fraud"] == 1, (t["score"] >= cfg.review_threshold) | odd], [HIGH, MEDIUM], LIGHT)
    report = {"seconds": round(time.time() - started, 1), "operations": len(t), "fraud": int(t["is_fraud"].sum()),
              "levels": t["level"].value_counts().to_dict(),
              "schemes": t.loc[t["is_fraud"] == 1, "scheme"].value_counts().to_dict(), "ml": ml_report}
    return Result(t, s, net, report)


def run(stage: int = 1, root="data", cfg: Config = DEFAULT, log=print) -> Result:
    return analyze(*data.load(stage, root), cfg=cfg, log=log)


def submission(res: Result, stage: int, root="data") -> pd.DataFrame:
    """Ответ по операциям последнего этапа в исходном порядке файла."""
    ids = pd.read_csv(f"{root}/stage{stage}/transactions.csv", usecols=["transaction_id"]).drop_duplicates()
    flags = res.tx.set_index("transaction_id")["is_fraud"]
    sub = ids.assign(is_fraud=ids["transaction_id"].map(flags).astype(int))
    data.validate_submission(sub, ids["transaction_id"])
    return sub
