# -*- coding: utf-8 -*-
"""Защита от ручной выдачи рекрутерских рангов в обход одобренной заявки."""
import asyncio
import json
import os
from datetime import datetime, timezone

import discord
import storage
from logger_setup import logger

GUILD_ID = 1372267300366979223
OWNER_ID = 769583564030738464
SERVER_ADMIN_ROLE_ID = 1372267300366971093
WARNING_COOLDOWN_SECONDS = 15
MAX_RECENT_INCIDENTS = 8

ROLE_SERVERS = {
    1525147604227198976: "ST", 1372267300366979228: "CM",
    1525147528700494055: "ST", 1372267300366979225: "CM",
    1544281442266259506: "ST", 1544285439869976669: "CM",
    1579565206315475157: "ST", 1579565541495017542: "CM",
}
CONTROLLED_ROLES = set(ROLE_SERVERS)
_warning_last_sent = {}
_guard_lock = asyncio.Lock()
_owner_message_lock = asyncio.Lock()
_STATE_FILE = os.getenv("BLIN_RECRUIT_GUARD_FILE", "/app/data/recruit_guard.json")


def _load_guard_state():
    try:
        folder = os.path.dirname(_STATE_FILE)
        if folder:
            os.makedirs(folder, exist_ok=True)
        if os.path.exists(_STATE_FILE):
            with open(_STATE_FILE, "r", encoding="utf-8") as file:
                data = json.load(file)
                if isinstance(data, dict):
                    return data
    except Exception:
        logger.exception("Не удалось загрузить журнал нарушений рекрутинга")
    return {}


_state = _load_guard_state()


def _save_guard_state():
    try:
        folder = os.path.dirname(_STATE_FILE)
        if folder:
            os.makedirs(folder, exist_ok=True)
        temp_path = _STATE_FILE + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as file:
            json.dump(_state, file, ensure_ascii=False, indent=2)
        os.replace(temp_path, _STATE_FILE)
    except Exception:
        logger.exception("Не удалось сохранить журнал нарушений рекрутинга")


def _role_ids_from_audit(diff_value):
    result = set()
    for item in diff_value or []:
        role_id = getattr(item, "id", item if isinstance(item, int) else None)
        if role_id is not None:
            result.add(int(role_id))
    return result


def _has_accepted_join_application(user_id, server):
    return any(
        int(app.get("applicant_id", 0) or 0) == int(user_id)
        and app.get("type") != "friend"
        and app.get("server") == server
        and app.get("status") == "accepted"
        for app in storage.DATA.get("applications", {}).values()
    )


def _static_for_user(user_id):
    matches = [
        app for app in storage.DATA.get("applications", {}).values()
        if int(app.get("applicant_id", 0) or 0) == int(user_id)
        and app.get("type") != "friend" and app.get("static")
    ]
    return str(matches[-1].get("static")) if matches else "не найден"


def _guard_state():
    _state.setdefault("total", 0)
    _state.setdefault("by_actor", {})
    _state.setdefault("recent", [])
    _state.setdefault("owner_dm_message_id", None)
    return _state
