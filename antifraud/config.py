"""Все пороги в одном месте. Каждый выведен из данных этапа 1, а не из списка ID."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    # --- сеть дропов ---
    mule_min_lag_min: float = 7          # быстрее 7 минут пересылают деньги и обычные люди
    mule_window_min: float = 150         # дроп избавляется от денег за 2,5 часа
    mule_ratio: tuple = (0.78, 1.0)      # уходит 78–100% полученного (остаток — «комиссия»)
    mule_min_hits: int = 2
    mule_min_share: float = 0.4          # доля входящих, ушедших транзитом
    mule_expand_share: float = 0.25      # мягче, если деньги ушли на уже известный счёт обнала
    mule_max_payments: int = 5           # у дропа почти нет собственной жизни
    mule_min_amount: float = 25_000
    cash_min_mules: int = 2
    cash_window_h: float = 6
    cash_big_amount: float = 1_000_000
    cash_merchant_share: float = 0.5     # у кассового мерчанта большинство плательщиков — обнал
    cash_merchant_min_clients: int = 2
    cash_merchant_min_ops: int = 5
    collector_min_sources: int = 2

    # --- магазины-однодневки ---
    shop_min_orders: int = 6
    shop_max_days: float = 8
    shop_max_age_days: float = 10
    shop_min_median: float = 90_000
    shop_max_orders_per_client: float = 1.1

    # --- захват карты / телефона ---
    night_hours: tuple = (0, 1, 2, 3, 4, 5)
    resale_categories: tuple = (6, 20)   # категории, где тратят украденное (ликвидный товар)
    big_ratio: float = 8                 # во сколько раз больше обычной суммы клиента
    follow_up_h: float = 3
    test_max_amount: float = 8_000
    test_window_min: float = 20
    test_min_ops: int = 3
    probe_gap_min: float = 12
    probe_min_top: float = 600_000
    probe_known_ratio: float = 20
    spree_window_min: float = 90
    spree_ratio: float = 4
    spree_min_amount: float = 150_000
    alien_ratio: float = 5
    alien_min_history: int = 25

    # --- невозможное перемещение ---
    travel_min_km: float = 50
    travel_max_h: float = 5
    travel_kmh: float = 120
    travel_around_h: float = 6
    remote_window_h: float = 3
    place_min_senders: int = 5

    # --- скрытая кража и чужие сервисы ---
    stealth_max_ratio: float = 6         # перевод дропу почти обычного размера
    stealth_window_h: float = 36
    stealth_episode_h: float = 72
    alien_run_h: float = 3
    alien_min_cat_median: float = 250_000

    # --- решение ---
    fraud_threshold: float = 0.35        # при F2 ложная тревога дешевле пропуска
    review_threshold: float = 0.12
    ml_flag_threshold: float = 0.7
    seed: int = 42


DEFAULT = Config()
