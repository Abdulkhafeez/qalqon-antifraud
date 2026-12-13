import pandas as pd
import pytest
from conftest import T0

from antifraud import detectors
from antifraud.config import DEFAULT as CFG
from antifraud.features import enrich
from antifraud.network import find_network


def scores(world):
    tx, clients, merchants = world.frames()
    t = enrich(tx, clients, merchants)
    s = detectors.run(t, merchants, find_network(t), CFG)
    s.index = t["transaction_id"]
    return s


def at(day, hour, minute=0):
    return T0 + pd.Timedelta(days=day, hours=hour, minutes=minute)


def test_honest_world_has_no_alerts(world):
    assert scores(world).max(axis=1).max() < CFG.fraud_threshold


def test_mule_chain(world):
    ids = world.add_mules()
    s = scores(world)
    assert (s.loc[ids["in"], "mule_in"] > .9).all() and (s.loc[ids["out"], "mule_out"] > .9).all()


def test_instant_forwarding_is_not_a_mule(world):
    """Люди часто пересылают деньги сразу (1–5 минут) — это обычная жизнь."""
    ids = []
    for j in range(5):
        world.send(f"C{j}", at(5 + j, 12), 500_000, "FRIEND")
        ids.append(world.send("FRIEND", at(5 + j, 12, 3), 480_000, "OTHER"))
    assert scores(world).loc[ids, "mule_out"].max() == 0


def test_card_test_and_follow_up(world):
    small = [world.pay("C5", at(10, 14, i * 2), a, "M4") for i, a in enumerate((1500, 4200, 2900, 3300))]
    big = world.pay("C5", at(10, 14, 50), 900_000, "M5")
    s = scores(world)
    assert (s.loc[small, "card_test"] > .9).all() and s.loc[big, "after_test"] > .8


def test_bus_tickets_are_not_a_card_test(world):
    ids = [world.pay("C5", at(10, 14, i), 1700, "M4") for i in range(4)]
    assert scores(world).loc[ids].max(axis=1).max() < CFG.fraud_threshold


def test_limit_probe(world):
    ids = [world.pay("C6", at(11, 15, i * 3), a, "M4", st) for i, (a, st) in
           enumerate(((9e6, "failed"), (5e6, "success"), (3e6, "success")))]
    assert (scores(world).loc[ids, "limit_probe"] > .9).all()


def test_fitting_the_amount_to_own_balance_is_not_fraud(world):
    """Отказ, отказ, прошло — и человек остановился."""
    ids = [world.pay("C6", at(11, 15, i * 3), a, "M4", st) for i, (a, st) in
           enumerate(((9e6, "failed"), (5e6, "failed"), (3e6, "success")))]
    assert scores(world).loc[ids].max(axis=1).max() < CFG.fraud_threshold


def test_retry_with_same_amount_is_normal(world):
    ids = [world.pay("C6", at(11, 15), 400_000, "M0", "failed"), world.pay("C6", at(11, 15, 6), 400_000, "M0")]
    assert scores(world).loc[ids].max(axis=1).max() < CFG.fraud_threshold


@pytest.mark.parametrize("hour,caught", [(3, True), (15, False)])
def test_big_purchase_matters_at_night(world, hour, caught):
    i = world.pay("C7", at(12, hour), 900_000, "M4")
    assert (scores(world).loc[i].max() >= CFG.fraud_threshold) == caught


def test_fake_shop_against_real_new_shop(world):
    world.merchants.loc[len(world.merchants)] = ["SCAM", at(9, 0), 6, None, None]
    world.merchants.loc[len(world.merchants)] = ["CAFE", at(9, 0), 6, None, None]
    scam = [world.pay(f"C{i}", at(10 + i % 4, 13, i), 300_000, "SCAM") for i in range(12)]
    cafe = [world.pay(f"C{i}", at(10 + i, 13, i), 30_000, "CAFE") for i in range(12)]
    s = scores(world)["fake_shop"]
    assert (s[scam] > .9).all() and (s[cafe] == 0).all()


def test_impossible_travel_blames_the_foreign_city(world):
    home = world.pay("C8", at(13, 12), 40_000, "M5")
    far = world.pay("C8", at(13, 13), 150_000, "MFAR")
    s = scores(world)["impossible_travel"]
    assert s[far] > .8 and s[home] == 0


def test_flight_next_day_is_fine(world):
    far = world.pay("C8", at(31, 13), 150_000, "MFAR")
    assert scores(world).loc[far, "impossible_travel"] == 0


def test_stealth_purchases_around_a_small_transfer_to_mule(world):
    world.add_mules()
    near = [world.pay("C20", at(6, 9 + i), 40_000, m) for i, m in enumerate(("M5", "M6", "M7"))]
    world.send("C20", at(6, 13), 50_000, "MULE1")
    later = world.pay("C20", at(16, 13), 40_000, "M9")
    s = scores(world)["stealth"]
    assert (s[near] >= .8).all() and s[later] == 0


def test_transfers_to_strangers_in_a_far_city(world):
    for k in range(6):          # шестеро жителей другого города платят двум местным продавцам
        for d in range(5):
            world.pay(f"FAR{k}", at(d, 10, k), 30_000, "MFAR")
        for seller in ("SELLER1", "SELLER2"):
            world.send(f"FAR{k}", at(7, 12, k), 40_000, seller)
    world.pay("C21", at(15, 12), 30_000, "M0")
    theft = [world.send("C21", at(15, 12, 20 + i), 60_000, r) for i, r in enumerate(("SELLER1", "SELLER2"))]
    world.pay("C22", at(15, 12), 30_000, "M0")
    single = world.send("C22", at(15, 12, 20), 60_000, "SELLER1")
    s = scores(world)["impossible_travel"]
    assert (s[theft] > .8).all() and s[single] == 0


def test_client_without_purchases_does_not_break_the_geo_rule(world):
    world.rows = [r for r in world.rows if r["type"] == "p2p"]
    world.send("C1", at(3, 12), 50_000, "C2")
    assert scores(world).max(axis=1).max() < CFG.fraud_threshold
