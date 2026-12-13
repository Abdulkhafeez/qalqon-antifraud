"""Загрузка и проверка данных этапов."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

REQUIRED = {
    "transactions": ["timestamp", "transaction_id", "client_id", "amount", "status", "type",
                     "merchant_id", "recipient_id"],
    "clients": ["client_id", "registration_date"],
    "merchants": ["merchant_id", "registration_date", "merchant_category"],
}


class DataError(ValueError):
    """Файл отсутствует или не соответствует описанию из ТЗ."""


def _dates(s: pd.Series) -> pd.Series:
    """Формат дат у этапов может отличаться, поэтому каждый файл разбираем отдельно."""
    try:
        out = pd.to_datetime(s, format="ISO8601")
    except ValueError:
        out = pd.to_datetime(s, dayfirst=True)
    return out if out.dt.tz is None else out.dt.tz_localize(None)


def _read(folder: Path, name: str) -> pd.DataFrame:
    path = folder / f"{name}.csv"
    if not path.exists():
        raise DataError(f"Нет файла {path}. Положите данные этапа в {folder}/")
    df = pd.read_csv(path)
    missing = set(REQUIRED[name]) - set(df.columns)
    if missing:
        raise DataError(f"{path}: не хватает столбцов {sorted(missing)}")
    when = "timestamp" if name == "transactions" else "registration_date"
    df[when] = _dates(df[when])
    return df


def load(stage: int = 1, root: str | Path = "data"):
    """Вернуть (tx, clients, merchants). Ранние этапы подгружаются как история клиентов.

    Столбец `stage` показывает, к какому этапу относится операция: ответ сдаётся только по последнему.
    """
    root = Path(root)
    tx, clients, merchants = [], [], []
    for s in range(1, stage + 1):
        folder = root / f"stage{s}"
        tx.append(_read(folder, "transactions").assign(stage=s))
        clients.append(_read(folder, "clients"))
        merchants.append(_read(folder, "merchants"))
    tx = pd.concat(tx, ignore_index=True)
    tx = tx.drop_duplicates("transaction_id", keep="last").sort_values("timestamp", kind="stable")
    tx = tx.reset_index(drop=True)
    clients = pd.concat(clients).drop_duplicates("client_id", keep="last").reset_index(drop=True)
    merchants = pd.concat(merchants).drop_duplicates("merchant_id", keep="last").reset_index(drop=True)
    return tx, clients, merchants


def validate_submission(sub: pd.DataFrame, stage_ids: pd.Series) -> None:
    """Формат ответа: все операции этапа, ровно по одному разу, метка 0/1."""
    if list(sub.columns) != ["transaction_id", "is_fraud"]:
        raise DataError(f"Неверные столбцы ответа: {list(sub.columns)}")
    if sub["transaction_id"].duplicated().any():
        raise DataError("В ответе повторяются transaction_id")
    if set(sub["transaction_id"]) != set(stage_ids):
        raise DataError("Набор операций в ответе не совпадает с этапом")
    if not sub["is_fraud"].isin([0, 1]).all():
        raise DataError("is_fraud должен быть 0 или 1")
