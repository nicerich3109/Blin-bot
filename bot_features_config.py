# -*- coding: utf-8 -*-
"""Единый конфиг переключателей функций Blin-bot.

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

# Настройки сообщений с реакционными ролями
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
        "FAMILY_APPLICATIONS", "VACATIONS", "REACTION_ROLE_MESSAGES",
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
