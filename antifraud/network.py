"""Сеть отмывания: жертва → дроп → счёт обнала → кассовый мерчант.

Идея: деньги не исчезают. Дроп получает чужой перевод и через 10–120 минут
отправляет дальше почти всю сумму, а сам почти ничего не покупает.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import Config, DEFAULT
from .features import epoch


@dataclass
class Network:
    mules: set = field(default_factory=set)
    cash: set = field(default_factory=set)
    cash_merchants: set = field(default_factory=set)
    collectors: set = field(default_factory=set)   # верхушка: собирает деньги со счетов обнала
    transits: pd.DataFrame = field(default_factory=pd.DataFrame)


def find_transits(p2p: pd.DataFrame, cfg: Config = DEFAULT) -> pd.DataFrame:
    """Найти пары «пришло → ушло дальше» (одним или двумя переводами)."""
    ok = p2p[p2p["status"] == "success"]
    sec = pd.Series(epoch(ok["timestamp"]), index=ok.index)
    outgoing = {c: (sec[g.index].to_numpy(), g["amount"].to_numpy(), g["recipient_id"].to_numpy(), g.index.to_numpy())
                for c, g in ok.groupby("client_id")}
    lo, hi = cfg.mule_ratio
    rows = []
    for acc, g in ok.groupby("recipient_id"):
        if acc not in outgoing:
            continue
        t, a, dst, ix = outgoing[acc]
        used = np.zeros(len(t), bool)
        for i_in, ts, amt, src in zip(g.index, sec[g.index], g["amount"], g["client_id"]):
            w = np.flatnonzero((t > ts) & (t <= ts + cfg.mule_window_min * 60) & ~used & (a <= hi * amt))
            pick = next(([k] for k in w if a[k] >= lo * amt), None)
            if pick is None:
                pick = next(([w[x], w[y]] for x in range(len(w)) for y in range(x + 1, min(len(w), x + 4))
                             if lo * amt <= a[w[x]] + a[w[y]] <= hi * amt), None)
            if pick is None:
                continue
            used[pick] = True
            rows += [(acc, src, dst[k], i_in, ix[k], amt, (t[k] - ts) / 60) for k in pick]
    return pd.DataFrame(rows, columns=["mule", "src", "dst", "i_in", "i_out", "amount", "lag"])


def find_network(tx: pd.DataFrame, cfg: Config = DEFAULT) -> Network:
    p2p = tx[tx["type"] == "p2p"]
    transits = find_transits(p2p, cfg)
    slow = transits[transits["lag"] > cfg.mule_min_lag_min]
    if slow.empty:
        return Network(transits=slow)

    ok = p2p[p2p["status"] == "success"]
    stat = slow.groupby("mule").agg(hits=("i_in", "nunique"), amount=("amount", "median"))
    stat["n_in"] = ok.groupby("recipient_id").size()
    stat["payments"] = tx[tx["type"] == "payment"].groupby("client_id").size().reindex(stat.index).fillna(0)
    stat["share"] = stat["hits"] / stat["n_in"]
    quiet = (stat["payments"] <= cfg.mule_max_payments) & (stat["amount"] >= cfg.mule_min_amount)
    mules = set(stat[quiet & (stat["hits"] >= cfg.mule_min_hits) & (stat["share"] >= cfg.mule_min_share)].index)

    # Счёт обнала собирает деньги с нескольких дропов; новый дроп выдаёт себя переводом на такой счёт.
    cash: set = set()
    while True:
        sinks = slow[slow["mule"].isin(mules)].groupby("dst")["mule"].nunique()
        cash = set(sinks[sinks >= cfg.cash_min_mules].index) - mules
        hits = slow[slow["dst"].isin(cash)].groupby("mule")["i_in"].nunique()
        share = hits / stat["n_in"].reindex(hits.index)
        found = set(share[share >= cfg.mule_expand_share].index) & set(stat[quiet].index)
        found -= mules | cash
        if not found:
            break
        mules |= found

    # Кассовый мерчант — туда платят в основном счета обнала.
    pay = tx[tx["type"] == "payment"]
    g = pay.assign(is_cash=pay["client_id"].isin(cash)).groupby("merchant_id")
    payers = g["client_id"].nunique()
    cash_payers = pay[pay["client_id"].isin(cash)].groupby("merchant_id")["client_id"].nunique().reindex(payers.index).fillna(0)
    merch = set(payers[(cash_payers >= cfg.cash_merchant_min_clients)
                       & (g.size() >= cfg.cash_merchant_min_ops)
                       & (cash_payers / payers >= cfg.cash_merchant_share)].index)
    up = ok[ok["client_id"].isin(cash)].groupby("recipient_id")["client_id"].nunique()
    collectors = set(up[up >= cfg.collector_min_sources].index) - cash - mules
    mules, cash = _refine(ok, slow, stat[quiet], mules, cash, collectors, cfg)
    return Network(mules, cash, merch, collectors, slow[slow["mule"].isin(mules)])


def _refine(ok, slow, quiet_stat, mules, cash, collectors, cfg: Config) -> tuple[set, set]:
    """Убрать случайные совпадения и добрать края сети."""
    # Настоящий дроп связан со следующим слоем; остальные просто быстро пересылают деньги знакомым
    mules = mules & set(slow.loc[slow["dst"].isin(cash | collectors), "mule"])
    # Счёт, которому платят только дропы, — тоже обнал; дроп с одной пересылкой виден по такому счёту
    quiet = set(quiet_stat[quiet_stat["share"] >= cfg.mule_expand_share].index) - cash - collectors
    pays_collector = set(ok.loc[ok["recipient_id"].isin(collectors), "client_id"])
    while True:
        g = ok.assign(quiet=ok["client_id"].isin(quiet | mules), mule=ok["client_id"].isin(mules)).groupby("recipient_id")
        f = g.agg(only=("quiet", "all"), mule=("mule", "any"), senders=("client_id", "nunique"))
        sink = set(f[f["only"] & (f["mule"] | (f["senders"] >= 2) | f.index.isin(pays_collector))].index) - mules - collectors
        more = (set(slow.loc[slow["dst"].isin(sink | cash), "mule"]) & quiet) - mules
        if sink <= cash and not more:
            return mules, cash - mules
        cash, mules = cash | sink, mules | more
