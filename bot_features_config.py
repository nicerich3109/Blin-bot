# -*- coding: utf-8 -*-
"""Единый конфиг функций и контрактов Blin-bot.

Пользовательские настройки хранятся в /app/data/bot_features_config.json,
поэтому обновление кода из GitHub не перезаписывает их. Новые параметры
автоматически добавляются со значениями по умолчанию.
"""
import copy as _copy
import json as _json
import os as _os

# Заявки и отпуск
FAMILY_APPLICATIONS = {"CM": True, "ST": True}
VACATIONS = {"CM": True, "ST": True}

# Каналы и оформление контрактов
CONTRACT_PAYOUT_CHANNELS = {"ST": 1525206310474485901, "CM": 1372517581415514173}
CONTRACT_PANEL_CHANNELS = {"ST": 1525152798843469884, "CM": 1372267301159567579}
CONTRACT_PANEL_TITLES = {
    "ST": "Заявки на выплату с контрактов — State",
    "CM": "Заявки на выплату с контрактов — Crime",
}
CONTRACT_PANEL_TEXTS = {
    "ST": "Выберите выполненный контракт и заполните заявку на выплату.",
    "CM": "Выберите выполненный контракт и заполните заявку на выплату.",
}
CONTRACT_PANEL_IMAGES = {"ST": "", "CM": ""}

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
        {"key": "seafood", "label": "Дары моря", "style": "primary", "options": _options("Дары моря", ("1,2234", "1,2512", "0,8893", "0,7619"), True)},
        {"key": "metallurgy", "label": "Металлургия", "style": "primary", "options": _options("Металлургия", ("5,000", "5,000", "5,000", "5,000"), False)},
        {"key": "goods", "label": "Товары", "style": "primary", "options": _options("Товары", ("15,000", "17,500", "20,000", "25,000"), False)},
        {"key": "atelier", "label": "Ателье", "style": "primary", "options": _options("Ателье", ("700", "800", "850", "900", "950"), True, "Укажите сколько одежды вы сдали")},
    ],
    "CM": [
        {"key": "seafood", "label": "Дары моря", "style": "primary", "options": _options("Дары моря", ("1,2234", "1,2512", "0,8893", "0,7619"), True)},
        {"key": "metallurgy", "label": "Металлургия", "style": "primary", "options": _options("Металлургия", ("5,000", "5,000", "5,000", "5,000"), False)},
        {"key": "goods", "label": "Товары", "style": "primary", "options": _options("Товары", ("15,000", "17,500", "20,000", "25,000"), False)},
        {"key": "atelier", "label": "Ателье", "style": "primary", "options": _options("Ателье", ("700", "800", "850", "900", "950"), True)},
    ],
}

# True — уровень доступен в меню, False — скрыт.
CONTRACT_LEVELS = {
    "ST": {
        "seafood": {"дары_моря_i": True, "дары_моря_ii": True, "дары_моря_iii": False, "дары_моря_iv": False},
        "metallurgy": {"металлургия_i": True, "металлургия_ii": True, "металлургия_iii": False, "металлургия_iv": False},
        "goods": {"товары_i": True, "товары_ii": False, "товары_iii": False, "товары_iv": False},
        "atelier": {"ателье_i": True, "ателье_ii": True, "ателье_iii": False, "ателье_iv": False, "ателье_v": False},
    },
    "CM": {
        "seafood": {"дары_моря_i": False, "дары_моря_ii": False, "дары_моря_iii": False, "дары_моря_iv": False},
        "metallurgy": {"металлургия_i": False, "металлургия_ii": False, "металлургия_iii": False, "металлургия_iv": False},
        "goods": {"товары_i": False, "товары_ii": False, "товары_iii": False, "товары_iv": False},
        "atelier": {"ателье_i": False, "ателье_ii": False, "ателье_iii": False, "ателье_iv": False, "ателье_v": False},
    },
}
REACTION_ROLE_MESSAGES = {}

SETTINGS_FILE = _os.getenv("BLIN_FEATURES_FILE", "/app/data/bot_features_config.json")

def _merge_defaults(defaults, saved):
    if not isinstance(saved, dict):
        return _copy.deepcopy(defaults), True
    result = _copy.deepcopy(saved)
    changed = False
    for key, value in defaults.items():
        if key not in result:
            result[key] = _copy.deepcopy(value)
            changed = True
        elif isinstance(value, dict) and isinstance(result[key], dict):
            result[key], nested = _merge_defaults(value, result[key])
            changed = changed or nested
    return result, changed

def _load_settings():
    names = (
        "FAMILY_APPLICATIONS", "VACATIONS", "CONTRACT_PAYOUT_CHANNELS",
        "CONTRACT_PANEL_CHANNELS", "CONTRACT_PANEL_TITLES", "CONTRACT_PANEL_TEXTS",
        "CONTRACT_PANEL_IMAGES", "CONTRACT_BUTTONS", "CONTRACT_LEVELS",
        "REACTION_ROLE_MESSAGES",
    )
    defaults = {name: globals()[name] for name in names}
    try:
        _os.makedirs(_os.path.dirname(SETTINGS_FILE), exist_ok=True)
        if _os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as file:
                saved = _json.load(file)
            merged, changed = _merge_defaults(defaults, saved)
        else:
            # Однократно переносим старые настройки контрактов, если они
            # были сохранены предыдущей версией в отдельном JSON-файле.
            legacy_file = _os.getenv("BLIN_LEGACY_FEATURES_FILE", "/app/data/bot_features_overrides.json")
            legacy = {}
            if _os.path.exists(legacy_file):
                try:
                    with open(legacy_file, "r", encoding="utf-8") as file:
                        legacy = _json.load(file)
                except Exception as exc:
                    print(f"[FEATURE CONFIG] Не удалось прочитать старый конфиг: {exc}")
            merged, changed = _merge_defaults(defaults, legacy)
        for name in names:
            globals()[name] = merged[name]
        if changed:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as file:
                _json.dump(merged, file, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"[FEATURE CONFIG] Не удалось загрузить постоянные настройки {SETTINGS_FILE}: {exc}")

_load_settings()

def is_family_enabled(server: str) -> bool:
    return bool(FAMILY_APPLICATIONS.get(server, False))

def is_vacation_enabled(server: str) -> bool:
    return bool(VACATIONS.get(server, False))

def is_contract_level_enabled(server: str, contract_key: str, option_value: str) -> bool:
    return bool(CONTRACT_LEVELS.get(server, {}).get(contract_key, {}).get(option_value, True))
