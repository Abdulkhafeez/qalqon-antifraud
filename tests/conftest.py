"""M4 — интернет-магазин без адреса, MFAR — магазин в другом городе.

Маленький синтетический мир: честные клиенты, магазины и одна сеть дропов."""
import numpy as np
import pandas as pd
import pytest

T0 = pd.Timestamp("2026-08-01")


class World:
    def __init__(self):
        rng = np.random.default_rng(0)
        self.rows = []
        self.clients = [f"C{i}" for i in range(60)]
        self.merchants = pd.DataFrame([(f"M{i}", pd.Timestamp("2024-01-01"), [6, 20, 1, 26][i % 4], *((41.3, 69.2) if i != 4 else (None, None))) for i in range(12)]
                                      + [("MFAR", pd.Timestamp("2024-01-01"), 20, 55.7, 37.6)],
                                      columns=["merchant_id", "registration_date", "merchant_category", "latitude", "longitude"])
        for c in self.clients:
            for d in range(30):
                self.pay(c, T0 + pd.Timedelta(days=d, hours=int(rng.integers(9, 21)), minutes=int(rng.integers(60))),
                         rng.integers(20_000, 60_000), f"M{rng.integers(0, 3)}")

    def _add(self, **k):
        self.rows.append({"transaction_id": f"T{len(self.rows)}", "status": "success", "merchant_id": None, "recipient_id": None, "stage": 1} | k)
        return self.rows[-1]["transaction_id"]

    def pay(self, c, ts, amount, m, status="success"):
        return self._add(client_id=c, timestamp=ts, amount=float(amount), merchant_id=m, type="payment", status=status)

    def send(self, c, ts, amount, r, status="success"):
        return self._add(client_id=c, timestamp=ts, amount=float(amount), recipient_id=r, type="p2p", status=status)

    def frames(self):
        tx = pd.DataFrame(self.rows).sort_values("timestamp", kind="stable").reset_index(drop=True)
        ids = sorted(set(tx["client_id"]) | set(tx["recipient_id"].dropna()))
        return tx, pd.DataFrame({"client_id": ids, "registration_date": pd.Timestamp("2025-01-01")}), self.merchants

    def add_mules(self):
        """Два дропа пересылают деньги жертв на один счёт обнала."""
        ids = {"in": [], "out": []}
        for k, mule in enumerate(("MULE1", "MULE2")):
            for j in range(3):
                ts = T0 + pd.Timedelta(days=5 + j, hours=12 + k)
                ids["in"].append(self.send(f"C{k * 10 + j}", ts, 2_000_000, mule))
                ids["out"].append(self.send(mule, ts + pd.Timedelta(minutes=40), 1_850_000, "CASH"))
        return ids


@pytest.fixture
def world():
    return World()
