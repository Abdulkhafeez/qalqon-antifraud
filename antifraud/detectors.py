"""Детекторы схем. Каждый возвращает Series уверенности 0..1, индекс совпадает с операциями."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config
from .geo import impossible_travel, remote_transfers
from .network import Network

# Название схемы и объяснение простыми словами (для аналитика и для ИИ)
SCHEMES = {
    "mule_in": "Перевод на счёт дропа: получатель почти сразу пересылает чужие деньги дальше",
    "mule_out": "Дроп пересылает полученные от жертвы деньги дальше",
    "cash_out": "Счёт обнала тратит или выводит деньги, полученные от дропов",
    "cash_merchant": "Оплата мерчанту, у которого платят в основном счета обнала",
    "after_mule": "Покупка сразу после перевода дропу: картой или телефоном управляет мошенник",
    "stealth": "Скрытая кража: покупки в новых местах рядом с небольшим переводом дропу",
    "fake_shop": "Магазин-однодневка: много разовых покупателей за несколько дней после регистрации",
    "card_test": "Проверка украденной карты серией мелких списаний",
    "after_test": "Крупная трата сразу после проверочных списаний",
    "limit_probe": "Подбор лимита: отказ на огромную сумму, затем попытки поменьше",
    "night_spree": "Крупная ночная покупка в новом месте, нетипичная для клиента",
    "new_shop_spree": "Несколько крупных покупок подряд в новых для клиента магазинах",
    "impossible_travel": "Операции в другом городе: за это время туда нельзя доехать",
    "fan_out": "Серия переводов нескольким новым получателям подряд",
    "alien_service": "Крупные списания в дорогих сервисах, которыми клиент никогда не пользовался",
    "new_recipient": "Крупный перевод незнакомому получателю без собственной истории",
    "ml": "Поведение похоже на найденные схемы по совокупности признаков",
}


def _zero(t):
    return pd.Series(0.0, index=t.index)


def mule_inflow(t: pd.DataFrame, net: Network) -> pd.DataFrame:
    """Когда и сколько дропы прислали на счета обнала."""
    hit = (t["type"] == "p2p") & t["client_id"].isin(net.mules) & t["recipient_id"].isin(net.cash) & (t["status"] == "success")
    return t.loc[hit, ["timestamp", "recipient_id", "amount"]]


def network_scores(t: pd.DataFrame, net: Network, cfg: Config, inflow: pd.DataFrame | None = None) -> dict:
    p2p, pay = t["type"] == "p2p", t["type"] == "payment"
    mules, cash = net.mules, net.cash
    out = {k: _zero(t) for k in ("mule_in", "mule_out", "cash_out", "cash_merchant")}
    out["mule_in"][p2p & t["recipient_id"].isin(mules)] = 0.97
    out["mule_out"][p2p & t["client_id"].isin(mules)] = 0.95
    # Траты счёта обнала считаем отмыванием, только если недавно пришли деньги от дропа
    inflow = mule_inflow(t, net) if inflow is None else inflow
    own = t[t["client_id"].isin(cash)]
    if len(own) and len(inflow):
        j = pd.merge_asof(own[["timestamp", "client_id", "amount"]].reset_index().sort_values("timestamp"),
                          inflow[["timestamp", "recipient_id", "amount"]].rename(
                              columns={"recipient_id": "client_id", "amount": "received"}).sort_values("timestamp"),
                          on="timestamp", by="client_id", tolerance=pd.Timedelta(hours=cfg.cash_window_h))
        hit = j[j["received"].notna() & (j["amount"] <= j["received"] * 3)]
        out["cash_out"][hit["index"]] = 0.9
    out["cash_out"][p2p & t["client_id"].isin(cash) & t["recipient_id"].isin(net.collectors)] = 0.9
    # Обычные мелкие траты владельца счёта не трогаем, миллионы — всегда вывод денег
    out["cash_out"][t["client_id"].isin(cash) & (t["amount"] >= cfg.cash_big_amount)] = 0.9
    at_cashier = pay & t["merchant_id"].isin(net.cash_merchants)
    out["cash_merchant"][at_cashier] = 0.2    # туда ходят и обычные покупатели
    out["cash_merchant"][at_cashier & t["client_id"].isin(cash | mules)] = 0.85
    return out


def fake_shops(t: pd.DataFrame, cfg: Config) -> set:
    pay = t[t["type"] == "payment"]
    g = pay.groupby("merchant_id").agg(n=("amount", "size"), clients=("client_id", "nunique"), median=("amount", "median"),
                                       first=("timestamp", "min"), last=("timestamp", "max"), age=("merchant_age_d", "min"))
    days = (g["last"] - g["first"]).dt.total_seconds() / 86400
    return set(g[(g["n"] >= cfg.shop_min_orders) & (g["n"] / g["clients"] <= cfg.shop_max_orders_per_client)
                 & (days <= cfg.shop_max_days) & (g["age"] <= cfg.shop_max_age_days)
                 & (g["median"] >= cfg.shop_min_median)].index)


def _unusual_purchase(t: pd.DataFrame, cfg: Config, ratio: float) -> pd.Series:
    return ((t["type"] == "payment") & t["category"].isin(cfg.resale_categories) & (t["cp_age_h"] < 1)
            & (t["ratio"] >= ratio))


def _follow_up(t: pd.DataFrame, trigger: pd.Series, hours: float) -> pd.Series:
    """Есть ли у того же клиента сработавший триггер за `hours` часов до операции."""
    trig = t.loc[trigger, ["timestamp", "client_id"]].assign(trigger_at=lambda d: d["timestamp"])
    res = pd.Series(False, index=t.index)
    if trig.empty:
        return res
    j = pd.merge_asof(t[["timestamp", "client_id"]].reset_index(), trig, on="timestamp", by="client_id",
                      tolerance=pd.Timedelta(hours=hours), allow_exact_matches=False)
    res[j.loc[j["trigger_at"].notna(), "index"]] = True
    return res


def card_tests(t: pd.DataFrame, cfg: Config) -> pd.Series:
    """Серия мелких списаний РАЗНЫМИ суммами в новом магазине. Одинаковые суммы — это билеты в транспорте."""
    s = t[(t["type"] == "payment") & (t["amount"] < cfg.test_max_amount) & (t["cp_age_h"] < 1)]
    s = s.sort_values(["client_id", "merchant_id", "timestamp"])
    g = s.groupby(["client_id", "merchant_id"])
    span = (g["timestamp"].transform("max") - g["timestamp"].transform("min")).dt.total_seconds() / 60
    n, uniq = g["amount"].transform("size"), g["amount"].transform("nunique")
    full = (n >= cfg.test_min_ops) & (uniq >= cfg.test_min_ops) & (span <= cfg.test_window_min)
    score = _zero(t)
    score[s.index[full & s["category"].isin(cfg.resale_categories)]] = 0.95
    score[s.index[full & ~s["category"].isin(cfg.resale_categories)]] = 0.3
    # Две проверки — слабый сигнал; он подтверждается крупной тратой следом
    pair = (n == 2) & (uniq == 2) & (span <= cfg.test_window_min) & s["category"].isin(cfg.resale_categories)
    if pair.any():
        big = t[_unusual_purchase(t, cfg, cfg.spree_ratio) & (t["amount"] >= cfg.spree_min_amount)]
        big = big[["timestamp", "client_id"]].assign(big_at=lambda d: d["timestamp"])
        j = pd.merge_asof(s.loc[pair, ["timestamp", "client_id"]].reset_index().sort_values("timestamp"), big, on="timestamp",
                          by="client_id", direction="forward", tolerance=pd.Timedelta(hours=cfg.follow_up_h))
        score[j.loc[j["big_at"].notna(), "index"]] = 0.85
    return score


def limit_probes(t: pd.DataFrame, cfg: Config) -> pd.Series:
    """Отказ → меньшая сумма тому же получателю → ещё меньше. Повтор той же суммы после отказа — норма."""
    s = t.sort_values(["client_id", "counterparty", "timestamp"])
    g = s.groupby(["client_id", "counterparty"])
    near = g["timestamp"].diff().dt.total_seconds() / 60 <= cfg.probe_gap_min
    lower = s["amount"] < g["amount"].shift() * 0.97
    chain = (~(near & lower)).cumsum()
    c = s.groupby(chain)
    size, top = c["amount"].transform("size"), c["amount"].transform("max")
    started_failed = c["status"].transform("first") == "failed"
    ratio_top = top / s["usual"]
    long = started_failed & (size >= 3) & (top >= cfg.probe_min_top / 2)
    # Мошенник после удачи продолжает списывать. «Отказ, отказ, прошло, стоп» — человек подбирал сумму под свой остаток
    fails = (s["status"] == "failed").groupby(chain).transform("sum")
    strong = long & ((size - fails >= 2) | (fails >= 3))
    # Пара «отказ → чуть меньше» бывает и у честных людей, особенно в знакомом магазине
    familiar = c["cp_age_h"].transform("first") > 24
    need = np.where(familiar, cfg.probe_known_ratio, cfg.big_ratio)
    two = started_failed & (size == 2) & (top >= cfg.probe_min_top) & (ratio_top >= need)
    score = _zero(t)
    score[s.index[two]] = 0.3    # ночью таких пар не больше обычного — значит, в основном это честные люди
    score[s.index[long]] = 0.3
    score[s.index[strong]] = 0.95
    return score


def sprees(t: pd.DataFrame, cfg: Config) -> tuple[pd.Series, pd.Series]:
    """Ночные крупные покупки и серии крупных покупок в новых магазинах."""
    base = _unusual_purchase(t, cfg, cfg.spree_ratio) & (t["amount"] >= cfg.spree_min_amount)
    s = t[base].sort_values(["client_id", "timestamp"])
    gap = s.groupby("client_id")["timestamp"].diff().dt.total_seconds() / 60
    run = (~(gap <= cfg.spree_window_min)).cumsum()
    shops = s.groupby(run)["merchant_id"].transform("nunique")
    peak = s.groupby(run)["ratio"].transform("max")
    series, night = _zero(t), _zero(t)
    series[s.index[(shops >= 2) & (peak >= cfg.big_ratio)]] = 0.3
    series[s.index[(shops >= 3)]] = 0.85
    day_person = t["client_night_share"] < 0.2
    # Одна ночная покупка подозрительна, если магазин без адреса и клиент туда больше не вернулся
    later = t.groupby(["client_id", "counterparty"])["timestamp"].transform("max") - t["timestamp"]
    single = base & t["night"] & day_person & (t["ratio"] >= cfg.big_ratio)
    night[single] = 0.3
    night[single & (later <= pd.Timedelta(days=1)) & ~t["offline"]] = 0.6
    night[s.index[(shops >= 2) & s["night"]]] = 0.9
    return night, series


def alien_service(t: pd.DataFrame, cfg: Config) -> pd.Series:
    """Единственная за всю историю трата в «дорогой» категории."""
    hit = ((t["type"] == "payment") & (t["n_cat"] == 1) & (t["n_ops"] >= cfg.alien_min_history)
           & (t["ratio"] >= cfg.alien_ratio) & ~t["category"].isin(cfg.resale_categories)
           & (t["cat_median"] >= 250_000) & (t["cat_median"] < 1_000_000))
    return hit.astype(float) * 0.36


def alien_episode(t: pd.DataFrame, cfg: Config) -> pd.Series:
    """Несколько дорогих сервисов подряд, и ни одним клиент не пользовался раньше или позже."""
    p = t[(t["type"] == "payment") & ~t["category"].isin(cfg.resale_categories) & (t["cat_median"] >= cfg.alien_min_cat_median)]
    when = p.groupby(["client_id", "category"])["timestamp"]
    q = p[when.transform("max") - when.transform("min") <= pd.Timedelta(hours=cfg.alien_run_h + 1)].sort_values(["client_id", "timestamp"])
    run = (~(q.groupby("client_id")["timestamp"].diff() <= pd.Timedelta(hours=cfg.alien_run_h))).cumsum()
    g = q.groupby(run)
    score = _zero(t)
    score[q.index[(g["merchant_id"].transform("nunique") >= 2) & (g["ratio"].transform("max") >= cfg.alien_ratio)]] = 0.9
    return score


def stealth(t: pd.DataFrame, net: Network, cfg: Config) -> pd.Series:
    """Вор тратит понемногу: небольшой перевод дропу, а вокруг него покупки в местах, где клиент не бывал."""
    inside = ~t["client_id"].isin(net.mules | net.cash)
    sent = t.loc[inside & t["recipient_id"].isin(net.mules), ["timestamp", "client_id", "ratio"]].sort_values(["client_id", "timestamp"])
    episode = (~(sent.groupby("client_id")["timestamp"].diff() <= pd.Timedelta(hours=cfg.stealth_episode_h))).cumsum()
    sent["top"] = sent.groupby(episode)["ratio"].transform("max")
    small = sent.loc[sent["top"] < cfg.stealth_max_ratio, ["timestamp", "client_id"]].sort_values("timestamp")
    score = _zero(t)
    new = t.loc[inside & (t["type"] == "payment") & (t["cp_age_h"] < 1), ["timestamp", "client_id"]].rename_axis("index").reset_index()
    if small.empty or new.empty:
        return score
    j = pd.merge_asof(new, small.assign(sent_at=small["timestamp"]), on="timestamp", by="client_id", direction="nearest",
                      tolerance=pd.Timedelta(hours=cfg.stealth_window_h))
    score[j.loc[j["sent_at"].notna(), "index"]] = 0.8
    return score


def new_recipient(t: pd.DataFrame, cfg: Config) -> pd.Series:
    """Крупный перевод «пустому» счёту, который ещё не успел показать себя дропом."""
    hit = ((t["type"] == "p2p") & (t["cp_age_h"] < 48) & (t["ratio"] >= cfg.big_ratio) & (t["amount"] >= 500_000)
           & (t["recipient_payments"] <= 1) & (t["recipient_senders"] <= 3))
    return hit.astype(float) * 0.2


def fan_out(t: pd.DataFrame, cfg: Config) -> pd.Series:
    """4+ новых получателя подряд. Если они из своего города, это расчёты с продавцами, поэтому только на проверку."""
    s = t[(t["type"] == "p2p") & t["new_cp"]].sort_values(["client_id", "timestamp"])
    gap = s.groupby("client_id")["timestamp"].diff().dt.total_seconds() / 60
    n = s.groupby((~(gap <= 20)).cumsum())["recipient_id"].transform("nunique")
    score = _zero(t)
    score[s.index[n >= 4]] = 0.2
    return score


def run(t: pd.DataFrame, merchants: pd.DataFrame, net: Network, cfg: Config,
        shops: set | None = None, inflow: pd.DataFrame | None = None) -> pd.DataFrame:
    """Запустить все детекторы: строки — операции, столбцы — схемы."""
    s = network_scores(t, net, cfg, inflow)
    shops = fake_shops(t, cfg) if shops is None else shops
    s["fake_shop"] = (t["merchant_id"].isin(shops)).astype(float) * 0.93
    s["card_test"] = card_tests(t, cfg)
    s["limit_probe"] = limit_probes(t, cfg)
    s["night_spree"], s["new_shop_spree"] = sprees(t, cfg)
    s["alien_service"] = np.maximum(alien_service(t, cfg), alien_episode(t, cfg))
    s["stealth"] = stealth(t, net, cfg)
    s["new_recipient"] = new_recipient(t, cfg)
    travel = impossible_travel(t, merchants, cfg)
    s["impossible_travel"] = np.maximum(travel, remote_transfers(t, merchants, travel, cfg))
    s["fan_out"] = fan_out(t, cfg)
    # «Заражение»: что мошенник сделал дальше с той же картой
    inside = ~t["client_id"].isin(net.mules | net.cash)
    risky = inside & (t["type"] == "payment") & t["category"].isin(cfg.resale_categories) & (t["cp_age_h"] < 1) & (t["ratio"] >= 1.2)
    s["after_mule"] = (risky & _follow_up(t, s["mule_in"] > 0, cfg.follow_up_h)).astype(float) * 0.85
    s["after_test"] = (inside & (t["amount"] > cfg.test_max_amount) & (t["ratio"] >= 2)
                       & (t["category"].isin(cfg.resale_categories) | (t["type"] == "p2p"))
                       & _follow_up(t, s["card_test"] >= 0.8, cfg.follow_up_h)).astype(float) * 0.9
    return pd.DataFrame(s).astype(float)
