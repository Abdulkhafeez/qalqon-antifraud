"""ML без разметки: обучаемся на том, что уверенно нашли правила, и ищем похожее.

Правила дают «почти точно фрод», остальное считаем неразмеченным (PU-learning).
Оценка каждой операции идёт от модели, которая этого клиента не видела: фолды по клиентам.
Рядом работает Isolation Forest — он не знает схем и просто ищет необычное.
"""
from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score
from sklearn.model_selection import GroupKFold

from .config import Config

FEATURES = {
    "log_amount": "сумма операции", "log_ratio": "сумма относительно обычной для клиента",
    "log_p95": "сумма относительно самых крупных трат клиента", "log_cat": "сумма относительно обычной в категории",
    "hour": "время суток", "client_night_share": "ночная активность клиента", "failed": "операция отклонена",
    "prev_failed": "перед этим был отказ", "new_cp": "новый получатель или магазин", "cp_age_h": "давность знакомства с получателем",
    "n_ops": "активность клиента", "gap_prev_min": "пауза до операции", "gap_next_min": "пауза после операции",
    "ops_1h": "число операций за час", "category": "категория магазина", "n_cat": "опыт клиента в этой категории",
    "merchant_clients": "популярность магазина", "merchant_age_d": "возраст магазина", "client_age_d": "возраст аккаунта",
    "recipient_age_d": "возраст счёта получателя", "recipient_payments": "есть ли у получателя обычные траты",
    "recipient_senders": "сколько людей переводят получателю", "is_p2p": "тип операции",
}


def matrix(t: pd.DataFrame) -> pd.DataFrame:
    x = pd.DataFrame(index=t.index)
    x["log_amount"], x["log_ratio"] = np.log1p(t["amount"]), np.log(t["ratio"].clip(lower=1e-4))
    x["log_p95"] = np.log((t["amount"] / t["p95"]).clip(lower=1e-4))
    x["log_cat"] = np.log(t["cat_ratio"].clip(lower=1e-4))
    x["failed"], x["is_p2p"] = (t["status"] == "failed").astype(int), (t["type"] == "p2p").astype(int)
    for c in FEATURES:
        if c not in x:
            x[c] = t[c].astype(float)
    return x[list(FEATURES)]


def anomaly(x: pd.DataFrame, cfg: Config) -> pd.Series:
    """Насколько операция необычна: 0 — обычная, 1 — самая странная в данных."""
    z = x.fillna(x.median(numeric_only=True)).fillna(0)
    f = IsolationForest(n_estimators=150, max_samples=4096, random_state=cfg.seed, n_jobs=-1).fit(z)
    return pd.Series(-f.score_samples(z), index=x.index).rank(pct=True)


def learn(t: pd.DataFrame, strong: pd.Series, cfg: Config):
    """Вернуть (вероятности вне фолда, отчёт). `strong` — уверенные находки правил."""
    x, y = matrix(t), strong.astype(int).to_numpy()
    p, imp = np.zeros(len(t)), np.zeros(x.shape[1])
    if y.sum() < 50:
        return pd.Series(p, index=t.index), {"trained": False, "seeds": int(y.sum())}
    for tr, te in GroupKFold(5).split(x, y, t["client_id"]):
        m = lgb.LGBMClassifier(n_estimators=250, learning_rate=0.05, num_leaves=31, min_child_samples=40, subsample=0.8,
                               subsample_freq=1, colsample_bytree=0.7, scale_pos_weight=4, random_state=cfg.seed, verbose=-1)
        m.fit(x.iloc[tr], y[tr])
        p[te] = m.predict_proba(x.iloc[te])[:, 1]
        imp += m.booster_.feature_importance("gain")
    top = sorted(zip(FEATURES.values(), (imp / imp.sum()).round(4).tolist()), key=lambda v: -v[1])
    return pd.Series(p, index=t.index), {"trained": True, "seeds": int(y.sum()), "importance": top[:12],
                                         "average_precision_vs_rules": round(float(average_precision_score(y, p)), 4)}
