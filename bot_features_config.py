# -*- coding: utf-8 -*-
"""Настройки дополнительных функций Blin."""

CONTRACT_PAYOUT_CHANNELS = {
    "ST": 1525206310474485901,
    "CM": 1372517581415514173,
}

CONTRACT_PANEL_CHANNELS = {
    "ST": 1525152798843469884,
    "CM": 1372267301159567579,
}

CONTRACT_PANEL_TITLES = {
    "ST": "Заявки на выплату с контрактов — State",
    "CM": "Заявки на выплату с контрактов — Crime",
}

CONTRACT_PANEL_TEXTS = {
    "ST": "Выберите выполненный контракт и заполните заявку на выплату.",
    "CM": "Выберите выполненный контракт и заполните заявку на выплату.",
}

CONTRACT_PANEL_IMAGES = {
    "ST": "",
    "CM": "",
}

def _fields(with_quantity, quantity_placeholder="Укажите количество"):
    fields = [
        {"label": "Статик #", "placeholder": "Укажите ваш статический ID", "required": True},
        {"label": "Скрин выполненной работы", "placeholder": "ссылка на скриншот из imgur/yapx/ibb", "required": True},
    ]
    if with_quantity:
        fields.append({"label": "Количество", "placeholder": quantity_placeholder, "required": True})
    return fields

def _options(prefix, prices, with_quantity, quantity_placeholder="Укажите количество"):
    roman = ("I", "II", "III", "IV", "V")
    return [
        {
            "value": f"{prefix.lower().replace(' ', '_')}_{roman[i].lower()}",
            "label": f"{prefix} {roman[i]} - {price}",
            "price": price,
            "with_quantity": with_quantity,
            "description": "Заявка на выплату",
            "modal_title": "Заявка на выплату",
            "fields": _fields(with_quantity, quantity_placeholder),
        }
        for i, price in enumerate(prices)
    ]

CONTRACT_BUTTONS = {
    "ST": [
        {"key": "seafood", "label": "Дары моря", "style": "primary",
         "options": _options("Дары моря", ("1,2234", "1,2512", "0,8893", "0,7619"), True)},
        {"key": "metallurgy", "label": "Металлургия", "style": "primary",
         "options": _options("Металлургия", ("5,000", "5,000", "5,000", "5,000"), False)},
        {"key": "goods", "label": "Товары", "style": "primary",
         "options": _options("Товары", ("15,000", "17,500", "20,000", "25,000"), False)},
        {"key": "atelier", "label": "Ателье", "style": "primary",
         "options": _options("Ателье", ("700", "800", "850", "900", "950"), True, "Укажите сколько одежды вы сдали")},
    ],
    "CM": [
        {"key": "seafood", "label": "Дары моря", "style": "primary",
         "options": _options("Дары моря", ("1,2234", "1,2512", "0,8893", "0,7619"), True)},
        {"key": "metallurgy", "label": "Металлургия", "style": "primary",
         "options": _options("Металлургия", ("15,000", "20,000", "22,000", "25,000"), False)},
        {"key": "goods", "label": "Товары", "style": "primary",
         "options": _options("Товары", ("15,000", "17,500", "20,000", "25,000"), False)},
        {"key": "atelier", "label": "Ателье", "style": "primary",
         "options": _options("Ателье", ("700", "800", "850", "900", "950"), True)},
    ],
}


REACTION_ROLE_MESSAGES = {}


# Сохраняем пользовательские настройки отдельно от кода: /app/data
# переживает обновление репозитория на Bothost при сохранённом томе.
import json as _json
import os as _os
_FEATURES_FILE = _os.getenv("BLIN_FEATURES_FILE", "/app/data/bot_features_overrides.json")
try:
    _os.makedirs(_os.path.dirname(_FEATURES_FILE), exist_ok=True)
    if _os.path.exists(_FEATURES_FILE):
        with open(_FEATURES_FILE, "r", encoding="utf-8") as _f:
            _saved_features = _json.load(_f)
        for _key in ("CONTRACT_BUTTONS", "CONTRACT_PANEL_CHANNELS", "CONTRACT_PAYOUT_CHANNELS",
                     "CONTRACT_PANEL_TITLES", "CONTRACT_PANEL_TEXTS", "CONTRACT_PANEL_IMAGES"):
            if _key in _saved_features:
                globals()[_key] = _saved_features[_key]
    else:
        with open(_FEATURES_FILE, "w", encoding="utf-8") as _f:
            _json.dump({
                "CONTRACT_BUTTONS": CONTRACT_BUTTONS,
                "CONTRACT_PANEL_CHANNELS": CONTRACT_PANEL_CHANNELS,
                "CONTRACT_PAYOUT_CHANNELS": CONTRACT_PAYOUT_CHANNELS,
                "CONTRACT_PANEL_TITLES": CONTRACT_PANEL_TITLES,
                "CONTRACT_PANEL_TEXTS": CONTRACT_PANEL_TEXTS,
                "CONTRACT_PANEL_IMAGES": CONTRACT_PANEL_IMAGES,
            }, _f, ensure_ascii=False, indent=2)
except Exception as _exc:
    print(f"[FEATURE CONFIG] Не удалось загрузить постоянные настройки: {_exc}")
