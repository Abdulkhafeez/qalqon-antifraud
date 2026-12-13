"""«Невозможное перемещение»: картой платят в другом городе быстрее, чем туда можно доехать."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config


def distance_km(lat1, lon1, lat2, lon2):
    """Расстояние по большому кругу."""
    a1, a2 = np.radians(lat1), np.radians(lat2)
    h = np.sin((a2 - a1) / 2) ** 2 + np.cos(a1) * np.cos(a2) * np.sin(np.radians(np.subtract(lon2, lon1)) / 2) ** 2
    return 6371 * 2 * np.arcsin(np.sqrt(h))


def impossible_travel(t: pd.DataFrame, merchants: pd.DataFrame, cfg: Config) -> pd.Series:
    """Отметить покупки в «чужом» городе вокруг невозможного прыжка."""
    score = pd.Series(0.0, index=t.index)
    if not {"latitude", "longitude"} <= set(merchants.columns):
        return score
    m = merchants.set_index("merchant_id")
    g = t.loc[t["merchant_id"].notna(), ["timestamp", "client_id", "merchant_id"]]
    g = g.assign(lat=g["merchant_id"].map(m["latitude"]), lon=g["merchant_id"].map(m["longitude"])).dropna()
    if g.empty:   # у клиента ещё нет покупок с известным местом
        return score
    g = g.sort_values(["client_id", "timestamp"])
    prev = g.groupby("client_id")[["lat", "lon", "timestamp"]].shift()
    km = distance_km(prev["lat"], prev["lon"], g["lat"], g["lon"])
    hours = (g["timestamp"] - prev["timestamp"]).dt.total_seconds() / 3600
    jumps = g[(km >= cfg.travel_min_km) & (hours <= cfg.travel_max_h) & (km / (hours + 0.01) >= cfg.travel_kmh)]
    by_client = {c: x for c, x in g[g["client_id"].isin(jumps["client_id"])].groupby("client_id")}
    around = pd.Timedelta(hours=cfg.travel_around_h)
    for j in jumps.itertuples():
        own = by_client[j.client_id]
        before = own[own["timestamp"] < j.timestamp].iloc[-1]
        usual = own[(own["timestamp"] - j.timestamp).abs() > around]

        def days_at(p):
            near = usual[distance_km(usual["lat"], usual["lon"], p.lat, p.lon) < cfg.travel_min_km]
            return near["timestamp"].dt.date.nunique()

        # Дом там, где клиент бывает в другие дни. Если неясно, чужой считаем вторую точку.
        foreign = before if days_at(before) < days_at(j) else j
        near = distance_km(own["lat"], own["lon"], foreign.lat, foreign.lon) < cfg.travel_min_km
        score[own.index[near & ((own["timestamp"] - j.timestamp).abs() <= around)]] = 0.85
    return score


def remote_transfers(t: pd.DataFrame, merchants: pd.DataFrame, travel: pd.Series, cfg: Config) -> pd.Series:
    """Переводы незнакомцам из другого города сразу после покупки дома.

    Город получателя нигде не указан, но его выдают отправители: местным продавцам платят местные.
    Одиночный далёкий перевод — обычная жизнь, поэтому нужны двое получателей или покупка в чужом городе рядом.
    """
    score = pd.Series(0.0, index=t.index)
    if not {"latitude", "longitude"} <= set(merchants.columns):
        return score
    m = merchants.set_index("merchant_id")
    lat, lon = t["merchant_id"].map(m["latitude"]), t["merchant_id"].map(m["longitude"])
    cell = (lat * 2).round() * 10_000 + (lon * 2).round()   # клетка примерно 50 км
    known = pd.DataFrame({"client_id": t["client_id"], "timestamp": t["timestamp"], "cell": cell, "lat": lat, "lon": lon}).dropna()
    if known.empty:
        return score
    home = known.groupby(["client_id", "cell"]).size().reset_index(name="n").sort_values("n", kind="stable")
    home = home.drop_duplicates("client_id", keep="last").set_index("client_id")["cell"]
    p2p = t[t["type"] == "p2p"]
    votes = p2p.assign(cell=p2p["client_id"].map(home)).dropna(subset=["cell"])
    votes = votes.groupby(["recipient_id", "cell"])["client_id"].nunique().reset_index(name="n")
    total = votes.groupby("recipient_id")["n"].transform("sum")
    place = votes[(total >= cfg.place_min_senders) & (votes["n"] / total >= 0.5)].sort_values("n", kind="stable")
    place = place.drop_duplicates("recipient_id", keep="last").set_index("recipient_id")["cell"]
    centre = known.groupby("cell")[["lat", "lon"]].median()

    window = pd.Timedelta(hours=cfg.remote_window_h)
    c = p2p.loc[p2p["cp_age_h"] < 1, ["timestamp", "client_id", "recipient_id"]].rename_axis("index").reset_index()
    c["cell"] = c["recipient_id"].map(place)
    last = known[["timestamp", "client_id", "lat", "lon"]].assign(at=known["timestamp"])
    c = pd.merge_asof(c, last, on="timestamp", by="client_id", tolerance=window, allow_exact_matches=False).dropna(subset=["at", "cell"])
    if c.empty:
        return score
    far = c[distance_km(c["lat"], c["lon"], c["cell"].map(centre["lat"]), c["cell"].map(centre["lon"])) >= cfg.travel_min_km].copy()
    far["n"] = far.groupby(["client_id", "at", "cell"])["recipient_id"].transform("nunique")
    jumps = t.loc[travel > 0, ["timestamp", "client_id"]].assign(jump_at=lambda d: d["timestamp"])
    far = pd.merge_asof(far.sort_values("timestamp"), jumps, on="timestamp", by="client_id", direction="nearest", tolerance=window)
    score[far.loc[(far["n"] >= 2) | far["jump_at"].notna(), "index"]] = 0.85
    return score
