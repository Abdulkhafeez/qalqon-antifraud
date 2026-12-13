"""Переводы серверных текстов: схемы, действия, признаки модели и фразы фактов.

Русский — основной язык: на нём работают детекторы, кэш LLM и файл ответа.
Узбекский (латиница) и английский нужны только для показа в пульте и не влияют на is_fraud.
"""
from __future__ import annotations

LANGS = ("ru", "uz", "en")

SCHEMES_I18N = {
    "uz": {
        "mule_in": "Drop hisobiga o‘tkazma: oluvchi begona pulni deyarli darhol boshqa joyga jo‘natadi",
        "mule_out": "Drop jabrlanuvchidan olgan pulni boshqa joyga jo‘natmoqda",
        "cash_out": "Naqdlashtirish hisobi droplardan kelgan pulni sarflaydi yoki yechib oladi",
        "cash_merchant": "Asosan naqdlashtirish hisoblari to‘lov qiladigan merchantga to‘lov",
        "after_mule": "Dropga o‘tkazmadan so‘ng darhol xarid: karta yoki telefon firibgar qo‘lida",
        "stealth": "Yashirin o‘g‘irlik: dropga kichik o‘tkazma atrofida yangi joylarda xaridlar",
        "fake_shop": "Bir kunlik do‘kon: ro‘yxatdan o‘tgach bir necha kunda ko‘plab bir martalik xaridorlar",
        "card_test": "O‘g‘irlangan kartani mayda yechimlar seriyasi bilan tekshirish",
        "after_test": "Tekshiruv yechimlaridan so‘ng darhol yirik xarajat",
        "limit_probe": "Limitni tanlash: ulkan summaga rad, so‘ng kichikroq urinishlar",
        "night_spree": "Yangi joyda yirik tungi xarid, mijoz uchun noodatiy",
        "new_shop_spree": "Mijoz uchun yangi do‘konlarda ketma-ket bir necha yirik xarid",
        "impossible_travel": "Boshqa shahardagi operatsiyalar: bu vaqt ichida u yerga yetib bo‘lmaydi",
        "fan_out": "Bir necha yangi oluvchiga ketma-ket o‘tkazmalar seriyasi",
        "alien_service": "Mijoz hech qachon foydalanmagan qimmat servislarda yirik yechimlar",
        "new_recipient": "O‘z tarixi yo‘q notanish oluvchiga yirik o‘tkazma",
        "ml": "Belgilar majmuasi bo‘yicha xulq-atvor topilgan sxemalarga o‘xshaydi",
    },
    "en": {
        "mule_in": "Transfer to a money mule: the recipient forwards someone else's money almost at once",
        "mule_out": "A mule forwards money received from a victim",
        "cash_out": "A cash-out account spends or withdraws money received from mules",
        "cash_merchant": "Payment to a merchant paid mostly by cash-out accounts",
        "after_mule": "Purchase right after a transfer to a mule: a fraudster controls the card or phone",
        "stealth": "Stealth theft: purchases at new places around a small transfer to a mule",
        "fake_shop": "Fly-by-night shop: many one-off buyers within days of registration",
        "card_test": "Testing a stolen card with a series of tiny charges",
        "after_test": "Large spend right after test charges",
        "limit_probe": "Limit probing: a huge amount declined, then smaller attempts",
        "night_spree": "Large night-time purchase at a new place, unusual for the client",
        "new_shop_spree": "Several large purchases in a row at shops new to the client",
        "impossible_travel": "Operations in another city that could not be reached in that time",
        "fan_out": "A burst of transfers to several new recipients",
        "alien_service": "Large charges at expensive services the client has never used",
        "new_recipient": "Large transfer to an unknown recipient with no history of their own",
        "ml": "Behaviour resembles the detected schemes across many features",
    },
}

ACTIONS_I18N = {
    "uz": {"Лёгкий": "O‘tkazib yuborish, logga yozish", "Простой": "Tasdiqlash so‘rash: SMS-kod yoki Push",
           "Подозрительный": "Bloklash va Click’ga ogohlantirish yuborish"},
    "en": {"Лёгкий": "Allow and log", "Простой": "Ask for confirmation: SMS code or push",
           "Подозрительный": "Block and send an alert to Click"},
}

FEATURES_I18N = {
    "uz": {
        "log_amount": "operatsiya summasi", "log_ratio": "mijoz uchun odatdagiga nisbatan summa",
        "log_p95": "mijozning eng yirik xarajatlariga nisbatan summa", "log_cat": "toifadagi odatdagiga nisbatan summa",
        "hour": "kun vaqti", "client_night_share": "mijozning tungi faolligi", "failed": "operatsiya rad etilgan",
        "prev_failed": "oldin rad bo‘lgan", "new_cp": "yangi oluvchi yoki do‘kon", "cp_age_h": "oluvchi bilan tanishuv muddati",
        "n_ops": "mijoz faolligi", "gap_prev_min": "operatsiyagacha tanaffus", "gap_next_min": "operatsiyadan keyingi tanaffus",
        "ops_1h": "bir soatdagi operatsiyalar soni", "category": "do‘kon toifasi", "n_cat": "mijozning ushbu toifadagi tajribasi",
        "merchant_clients": "do‘kon ommaviyligi", "merchant_age_d": "do‘kon yoshi", "client_age_d": "akkaunt yoshi",
        "recipient_age_d": "oluvchi hisobining yoshi", "recipient_payments": "oluvchining oddiy xarajatlari bormi",
        "recipient_senders": "oluvchiga necha kishi o‘tkazadi", "is_p2p": "operatsiya turi",
    },
    "en": {
        "log_amount": "amount", "log_ratio": "amount vs the client's usual",
        "log_p95": "amount vs the client's largest spends", "log_cat": "amount vs the category's usual",
        "hour": "time of day", "client_night_share": "client's night activity", "failed": "operation declined",
        "prev_failed": "previous attempt declined", "new_cp": "new recipient or shop", "cp_age_h": "how long the counterparty is known",
        "n_ops": "client activity", "gap_prev_min": "pause before the operation", "gap_next_min": "pause after the operation",
        "ops_1h": "operations in the last hour", "category": "shop category", "n_cat": "client's experience in this category",
        "merchant_clients": "shop popularity", "merchant_age_d": "shop age", "client_age_d": "account age",
        "recipient_age_d": "recipient account age", "recipient_payments": "does the recipient have normal spending",
        "recipient_senders": "how many people pay the recipient", "is_p2p": "operation type",
    },
}

CURRENCY = {"ru": "сум", "uz": "so‘m", "en": "UZS"}

PHRASES = {
    "ru": {
        "p2p": "Перевод", "payment": "Оплата", "head": "{op} {money} в {time}", "failed": ", операция отклонена",
        "ratio": "Сумма в {r:.0f} раз больше обычной для клиента ({usual})",
        "night": "Ночное время; у клиента ночью {share:.0%} операций",
        "new_p2p": "Первый перевод этому получателю", "new_shop": "Первая покупка в этом магазине",
        "shop_age": "Магазин зарегистрирован {d:.0f} дн. назад", "rcpt_age": "Счёт получателя открыт {d:.0f} дн. назад",
        "rcpt_senders": "Получатель почти ничего не покупает, но деньги ему шлют {n:.0f} разных людей",
        "ops_1h": "{n:.0f} операций за последний час", "scheme": "{name} (уверенность {p:.0%})",
        "calm": "Операция похожа на обычную жизнь клиента.",
    },
    "uz": {
        "p2p": "O‘tkazma", "payment": "To‘lov", "head": "{op} {money}, soat {time}", "failed": ", operatsiya rad etilgan",
        "ratio": "Summa mijoz uchun odatdagidan {r:.0f} baravar katta ({usual})",
        "night": "Tungi vaqt; mijoz operatsiyalarining {share:.0%} qismi tunda",
        "new_p2p": "Ushbu oluvchiga birinchi o‘tkazma", "new_shop": "Ushbu do‘konda birinchi xarid",
        "shop_age": "Do‘kon {d:.0f} kun oldin ro‘yxatdan o‘tgan", "rcpt_age": "Oluvchining hisobi {d:.0f} kun oldin ochilgan",
        "rcpt_senders": "Oluvchi deyarli hech narsa xarid qilmaydi, lekin unga {n:.0f} xil odam pul yuboradi",
        "ops_1h": "So‘nggi bir soatda {n:.0f} ta operatsiya", "scheme": "{name} (ishonch {p:.0%})",
        "calm": "Operatsiya mijozning odatiy xulq-atvoriga o‘xshaydi.",
    },
    "en": {
        "p2p": "Transfer", "payment": "Payment", "head": "{op} of {money} at {time}", "failed": ", declined",
        "ratio": "Amount is {r:.0f}× the client's usual ({usual})",
        "night": "Night time; {share:.0%} of the client's operations happen at night",
        "new_p2p": "First transfer to this recipient", "new_shop": "First purchase at this shop",
        "shop_age": "Shop registered {d:.0f} days ago", "rcpt_age": "Recipient's account opened {d:.0f} days ago",
        "rcpt_senders": "The recipient barely buys anything, yet {n:.0f} different people send them money",
        "ops_1h": "{n:.0f} operations in the last hour", "scheme": "{name} (confidence {p:.0%})",
        "calm": "The operation matches the client's normal behaviour.",
    },
}


def lang_of(lang: str | None) -> str:
    return lang if lang in LANGS else "ru"


def scheme_name(key: str, lang: str = "ru") -> str:
    from .detectors import SCHEMES
    return SCHEMES.get(key, "") if lang == "ru" else SCHEMES_I18N[lang].get(key, SCHEMES.get(key, ""))


def bundle() -> dict:
    """Всё, что нужно странице, чтобы перевести ответы API без лишних запросов."""
    from .detectors import SCHEMES
    from .model import FEATURES
    from .pipeline import ACTIONS
    return {"schemes": {"ru": SCHEMES, **SCHEMES_I18N}, "actions": {"ru": ACTIONS, **ACTIONS_I18N},
            "features": {"ru": {v: v for v in FEATURES.values()},
                         **{lg: {FEATURES[k]: v for k, v in d.items()} for lg, d in FEATURES_I18N.items()}}}
