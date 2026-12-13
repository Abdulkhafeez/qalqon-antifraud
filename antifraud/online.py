"""Проверка одного перевода до списания — тем же кодом детекторов, что и пакетный анализ."""
from __future__ import annotations

import pandas as pd

from . import detectors
from .config import Config, DEFAULT
from .features import enrich
from .pipeline import HIGH, LIGHT, MEDIUM, Result, unusual

RAW = ["timestamp", "transaction_id", "client_id", "amount", "status", "type", "merchant_id", "recipient_id"]


class OnlineScorer:
    def __init__(self, res: Result, clients: pd.DataFrame, merchants: pd.DataFrame, cfg: Config = DEFAULT):
        self.res, self.clients, self.merchants, self.cfg = res, clients, merchants, cfg
        t = res.tx
        self.inflow = detectors.mule_inflow(t, res.network)
        self.shops = detectors.fake_shops(t, cfg)
        self.cat_median = t.groupby("category")["amount"].median()
        self.payments = t[t["type"] == "payment"].groupby("client_id").size()
        self.senders = t.groupby("recipient_id")["client_id"].nunique()
        self.rows = t.groupby("client_id").indices
        self.known = set(clients["client_id"])
        self.known_merchants = set(merchants["merchant_id"])

    def check(self, client_id: str, amount: float, counterparty: str, timestamp: pd.Timestamp):
        """Вернуть (строка операции, уверенность детекторов). ValueError — если данные некорректны."""
        if client_id not in self.known:
            raise ValueError("Клиент не найден")
        p2p = counterparty in self.known
        if not p2p and counterparty not in self.known_merchants:
            raise ValueError("Получатель или мерчант не найден")
        if counterparty == client_id:
            raise ValueError("Нельзя перевести самому себе")
        past = self.res.tx.iloc[self.rows.get(client_id, [])][RAW]
        past = past[past["timestamp"] < timestamp]
        new = pd.DataFrame([{"timestamp": timestamp, "transaction_id": "CHECK", "client_id": client_id, "amount": amount,
                             "status": "success", "type": "p2p" if p2p else "payment",
                             "merchant_id": None if p2p else counterparty, "recipient_id": counterparty if p2p else None}])
        sub = pd.concat([past, new.astype(past.dtypes.to_dict())], ignore_index=True)
        t = enrich(sub, self.clients, self.merchants, self.cfg)
        # По одному клиенту общие величины не посчитать — берём из полной базы
        t["cat_median"] = t["category"].map(self.cat_median)
        t["cat_ratio"] = t["amount"] / t["cat_median"]
        t["recipient_payments"] = t["recipient_id"].map(self.payments).mask(t["recipient_id"].notna() & t["recipient_id"].map(self.payments).isna(), 0)
        t["recipient_senders"] = t["recipient_id"].map(self.senders)
        s = detectors.run(t, self.merchants, self.res.network, self.cfg, shops=self.shops, inflow=self.inflow)
        row, sc = t.iloc[-1].copy(), s.iloc[-1]
        score = float(sc.max())
        odd = bool(unusual(t.iloc[-1:]).iloc[0])
        row["score"], row["scheme"] = score, sc.idxmax() if score > 0 else ""
        row["level"] = HIGH if score >= self.cfg.fraud_threshold else MEDIUM if score >= self.cfg.review_threshold or odd else LIGHT
        row["is_fraud"] = int(row["level"] == HIGH)
        return row, sc
