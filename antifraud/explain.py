"""Объяснения простым языком: факты из данных + (если есть ключ) формулировка и второе мнение LLM.

LLM получает только рассчитанные факты, без номеров клиентов. Её ответ не меняет CSV:
файл ответа должен одинаково воспроизводиться у жюри.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

import httpx
import pandas as pd

from .i18n import CURRENCY, LANGS, PHRASES, scheme_name
from .pipeline import ACTIONS, HIGH, LIGHT, MEDIUM

LEVELS = (LIGHT, MEDIUM, HIGH)
LANG_NOTE = {"uz": "\nПоле explanation напиши на узбекском языке (латиница), level оставь по-русски.",
             "en": "\nПоле explanation напиши на английском языке, level оставь по-русски."}
CACHE = Path("outputs/llm_cache.json")
PROMPT = """Ты — антифрод-аналитик платёжного сервиса в Узбекистане. Суммы в сумах.
Тебе дают факты об одной операции, которые посчитала программа. Оцени риск и объясни его.
Уровни: «Лёгкий» — пропустить; «Простой» — запросить подтверждение; «Подозрительный» — заблокировать.
Объяснение: 1–2 коротких предложения для сотрудника банка, без жаргона. Опирайся только на факты, ничего не придумывай.
Ответь строго в JSON: {"level": "...", "explanation": "..."}"""


def load_env(path: str | Path = ".env") -> None:
    """Прочитать KEY=VALUE из .env, не перетирая уже заданные переменные."""
    p = Path(path)
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def money(x: float, lang: str = "ru") -> str:
    sep = "," if lang == "en" else " "
    return f"{x:,.0f}".replace(",", sep) + " " + CURRENCY[lang]


def facts(row: pd.Series, scores: pd.Series, lang: str = "ru") -> list[str]:
    """Проверяемые факты об операции — основа любого объяснения."""
    P = PHRASES[lang]
    out = [P["head"].format(op=P["p2p" if row["type"] == "p2p" else "payment"], money=money(row["amount"], lang),
                            time=f"{row['timestamp']:%H:%M}") + (P["failed"] if row["status"] == "failed" else "")]
    if row["ratio"] >= 2:
        out.append(P["ratio"].format(r=row["ratio"], usual=money(row["usual"], lang)))
    if row["night"]:
        out.append(P["night"].format(share=row["client_night_share"]))
    if row["new_cp"]:
        out.append(P["new_p2p"] if row["type"] == "p2p" else P["new_shop"])
    if row["type"] == "payment" and 0 <= row["merchant_age_d"] <= 14:
        out.append(P["shop_age"].format(d=row["merchant_age_d"]))
    if row["type"] == "p2p" and 0 <= row["recipient_age_d"] <= 14:
        out.append(P["rcpt_age"].format(d=row["recipient_age_d"]))
    if row["type"] == "p2p" and row["recipient_payments"] <= 2 and row["recipient_senders"] >= 3 and scores.max() >= 0.12:
        out.append(P["rcpt_senders"].format(n=row["recipient_senders"]))
    if row["ops_1h"] >= 4:
        out.append(P["ops_1h"].format(n=row["ops_1h"]))
    # Слабый сигнал модели сам по себе ничего не объясняет
    said = scores[(scores >= 0.12) & ((scores.index != "ml") | (scores >= 0.3))]
    for k in said.sort_values(ascending=False).index[:3]:
        out.append(P["scheme"].format(name=scheme_name(k, lang), p=scores[k]))
    return out


def template(row: pd.Series, scores: pd.Series, lang: str = "ru") -> str:
    """Объяснение без LLM: всегда доступно, даже без интернета."""
    f = facts(row, scores, lang)
    if row["scheme"] and row["score"] >= 0.12 and not (row["scheme"] == "ml" and row["score"] < 0.3):
        name = scheme_name(row["scheme"], lang)
        detail = next((x for x in f[1:] if not x.startswith(name)), f[0])
        return f"{name}. {detail}."
    return ". ".join(f[:3]) + "." if row["level"] != LIGHT else PHRASES[lang]["calm"]


def localized(row: pd.Series, scores: pd.Series) -> dict:
    """Факты и объяснение сразу на всех языках пульта: переключение языка не требует запроса."""
    return {lg: {"facts": facts(row, scores, lg), "explanation": template(row, scores, lg)} for lg in LANGS}


def no_thinking(base: str, model: str) -> dict:
    """DeepSeek и Qwen по умолчанию долго размышляют и не уложились бы в timeout."""
    if "api.deepseek.com" in base:
        return {"thinking": {"type": "disabled"}}
    if "openrouter.ai" in base and model.startswith(("deepseek/", "qwen/")):
        return {"reasoning": {"effort": "none"}}
    return {}


class LLM:
    """Любой API, совместимый с OpenAI Chat Completions: задайте LLM_BASE_URL, LLM_API_KEY, LLM_MODEL."""

    def __init__(self, client: httpx.Client | None = None, cache: Path | None = CACHE):
        load_env()
        self.base = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.key, self.model = os.getenv("LLM_API_KEY", ""), os.getenv("LLM_MODEL", "")
        self.http = client or httpx.Client(timeout=20)
        self.cache_path = cache
        self.lock = threading.Lock()
        try:
            self.cache = json.loads(cache.read_text(encoding="utf-8")) if cache and cache.exists() else {}
        except ValueError:   # файл повреждён — просто спросим заново
            self.cache = {}

    @property
    def ready(self) -> bool:
        return bool(self.key and self.model)

    def review(self, row: pd.Series, scores: pd.Series, timeout: float = 20, lang: str = "ru") -> dict:
        """Уровень и объяснение от LLM; при любой ошибке — шаблон и честная пометка об источнике.

        Факты LLM всегда получает по-русски, а объяснение пишет на языке пульта `lang`.
        """
        fallback = {"level": row["level"], "explanation": template(row, scores, lang), "source": "правила", "error": None}
        if not self.ready:
            return fallback | {"error": "Ключ LLM не задан"}
        f = facts(row, scores)
        key = hashlib.sha256(json.dumps([self.model, f] + ([lang] if lang != "ru" else []), ensure_ascii=False).encode()).hexdigest()
        if key in self.cache:
            return self.cache[key]
        try:
            r = self.http.post(f"{self.base}/chat/completions", timeout=timeout, headers={"Authorization": f"Bearer {self.key}"}, json=no_thinking(self.base, self.model) | {
                "model": self.model, "messages": [{"role": "system", "content": PROMPT + LANG_NOTE.get(lang, "")},
                                                  {"role": "user", "content": "Факты:\n- " + "\n- ".join(f)}]})
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"] or ""
            if isinstance(text, list):
                text = "".join(p.get("text", "") for p in text)
            text = text.split("</think>")[-1]
            ans = json.loads(text[text.index("{"): text.rindex("}") + 1])
            level = {x.lower(): x for x in LEVELS}.get(str(ans.get("level")).strip(" «»\"'.").lower())
            if level is None or not str(ans.get("explanation", "")).strip():
                raise ValueError("ответ не по формату")
        except httpx.HTTPStatusError as e:
            return fallback | {"error": f"LLM вернула код {e.response.status_code}"}
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            return fallback | {"error": f"LLM недоступна: {type(e).__name__}"}
        out = {"level": level, "explanation": str(ans["explanation"]).strip(), "source": self.model, "error": None}
        with self.lock:
            self.cache[key] = out
            if self.cache_path:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.cache_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1), encoding="utf-8")
                os.replace(tmp, self.cache_path)
        return out


__all__ = ["ACTIONS", "LLM", "facts", "localized", "money", "template"]
