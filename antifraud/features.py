"""Признаки операции относительно обычной жизни того же клиента."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config, DEFAULT


def enrich(tx: pd.DataFrame, clients: pd.DataFrame, merchants: pd.DataFrame, cfg: Config = DEFAULT) -> pd.DataFrame:
    """Добавить к операциям сравнение с самим клиентом. Порядок строк сохраняется."""
    t = tx.copy()
    m = merchants.set_index("merchant_id")
    by = t.groupby("client_id")
    t["counterparty"] = t["recipient_id"].fillna(t["merchant_id"])
    t["category"] = t["merchant_id"].map(m["merchant_category"])
    t["hour"] = t["timestamp"].dt.hour
    t["night"] = t["hour"].isin(cfg.night_hours)
    t["usual"] = by["amount"].transform("median")
    t["n_ops"] = by["amount"].transform("size")
    t["ratio"] = t["amount"] / t["usual"]
    t["new_cp"] = ~t.duplicated(["client_id", "counterparty"])
    first = t.groupby(["client_id", "counterparty"])["timestamp"].transform("min")
    t["cp_age_h"] = (t["timestamp"] - first).dt.total_seconds() / 3600
    t["client_night_share"] = by["night"].transform("mean")
    t["cat_median"] = t.groupby("category")["amount"].transform("median")
    t["cat_ratio"] = t["amount"] / t["cat_median"]
    t["n_cat"] = t.groupby(["client_id", "category"])["amount"].transform("size")
    t["p95"] = by["amount"].transform(lambda a: a.quantile(0.95))
    t["merchant_clients"] = t.groupby("merchant_id")["client_id"].transform("nunique")
    t["offline"] = t["merchant_id"].map(m["latitude"]).notna() if "latitude" in m else False
    t["merchant_age_d"] = (t["timestamp"] - t["merchant_id"].map(m["registration_date"])).dt.total_seconds() / 86400
    reg = clients.set_index("client_id")["registration_date"]
    t["client_age_d"] = (t["timestamp"] - t["client_id"].map(reg)).dt.total_seconds() / 86400
    t["recipient_age_d"] = (t["timestamp"] - t["recipient_id"].map(reg)).dt.total_seconds() / 86400
    t["recipient_payments"] = t["recipient_id"].map(t[t["type"] == "payment"].groupby("client_id").size())
    t.loc[t["recipient_id"].notna(), "recipient_payments"] = t["recipient_payments"].fillna(0)
    t["recipient_senders"] = t.groupby("recipient_id")["client_id"].transform("nunique")
    t["gap_prev_min"] = by["timestamp"].diff().dt.total_seconds() / 60
    t["gap_next_min"] = -by["timestamp"].diff(-1).dt.total_seconds() / 60
    t["prev_failed"] = by["status"].shift().eq("failed")
    t["ops_1h"] = _count_window(t, 3600)
    return t


def _count_window(t: pd.DataFrame, seconds: int) -> np.ndarray:
    """Сколько операций сделал клиент за последние `seconds` (включая текущую)."""
    out = np.ones(len(t))
    ts = epoch(t["timestamp"])
    for idx in t.groupby("client_id").indices.values():
        x = ts[idx]
        out[idx] = np.arange(len(x)) - np.searchsorted(x, x - seconds, side="left") + 1
    return out


def epoch(s: pd.Series) -> np.ndarray:
    """Секунды с 1970 года независимо от внутренней точности pandas."""
    return s.to_numpy().astype("datetime64[s]").astype("int64")
