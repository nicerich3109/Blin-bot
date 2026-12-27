# -*- coding: utf-8 -*-
"""Защита от ручной выдачи рекрутерских рангов в обход одобренной заявки."""
import asyncio
import json
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import discord
import storage
from logger_setup import logger

GUILD_ID = 1372267300366979223
OWNER_ID = 769583564030738464
SERVER_ADMIN_ROLE_ID = 1372267300366971093
EXEMPT_ROLE_IDS = {
    1525248468405453031,  # Dep. Owner ST
    1372267300408791091,  # Dep. Owner CM
}
WARNING_COOLDOWN_SECONDS = 15
MAX_RECENT_INCIDENTS = 5

# Контролируемые ранги New, Main, Legit и Authority с разделением ST/CM.
ROLE_SERVERS = {
    1525147604227198976: "ST", 1372267300366979228: "CM",
    1525147528700494055: "ST", 1372267300366979225: "CM",
    1544281442266259506: "ST", 1544285439869976669: "CM",
    1579565206315475157: "ST", 1579565541495017542: "CM",
}
CONTROLLED_ROLES = set(ROLE_SERVERS)

_STATE_FILE = os.getenv("BLIN_RECRUIT_GUARD_FILE", "/app/data/recruit_guard.json")
_warning_last_sent = {}
_guard_lock = asyncio.Lock()
_owner_message_lock = asyncio.Lock()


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


def get_owner_protection_enabled():
    """Возвращает, включена ли защита от обхода заявок для владельца."""
    return bool(_state.get("owner_protection_enabled", False))

def is_owner_incident_message(message_id):
    """Не позволяет команде !clear удалить закреплённый журнал нарушений владельца."""
    return str(_state.get("owner_dm_message_id") or "") == str(message_id)


def set_owner_protection_enabled(enabled):
    """Сохраняет персональное состояние защиты владельца."""
    _state["owner_protection_enabled"] = bool(enabled)
    _save_guard_state()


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
    _state.setdefault("owner_notification_message_id", None)
    _state.setdefault("owner_protection_enabled", False)
    return _state


def _format_owner_report(state):
    lines = [
        f"Всего зафиксировано нарушений: {state.get('total', 0)}",
        "",
        "Повторные нарушения:",
    ]
    leaders = sorted(
        state.get("by_actor", {}).items(),
        key=lambda pair: int(pair[1]),
        reverse=True,
    )[:5]
    lines.extend(
        [f"• <@{user_id}> — {count}" for user_id, count in leaders]
        or ["Пока нарушений нет."]
    )
    lines.extend(["", f"Последние нарушения (до {MAX_RECENT_INCIDENTS}):"])
    for item in reversed(state.get("recent", [])[-MAX_RECENT_INCIDENTS:]):
        lines.append(
            f"{item.get('time', 'время неизвестно')}\n"
            f"Нарушитель: {item.get('actor_name')} (ID {item.get('actor_id')})\n"
            f"Статик: {item.get('static')}\n"
            f"Получатель: {item.get('target_name')} (ID {item.get('target_id')})\n"
            f"Роль: {item.get('role_name')} (ID {item.get('role_id')})"
        )
    return "\n\n".join(lines)[:1990]


async def _update_owner_message(bot, state):
    """Обновляет единое личное сообщение со статистикой и последними нарушениями."""
    async with _owner_message_lock:
        try:
            owner = bot.get_user(OWNER_ID) or await bot.fetch_user(OWNER_ID)
            dm = await owner.create_dm()
            content = _format_owner_report(state)
            message = None
            if state.get("owner_dm_message_id"):
                try:
                    message = await dm.fetch_message(int(state["owner_dm_message_id"]))
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    message = None
            if message is not None:
                await message.edit(content=content)
            else:
                message = await dm.send(content)
                state["owner_dm_message_id"] = message.id
            _save_guard_state()
        except discord.HTTPException:
            logger.exception("Не удалось обновить личный журнал нарушений владельца")


async def _replace_owner_notification(bot, state, incident):
    """Удаляет предыдущее краткое уведомление и отправляет уведомление о новом инциденте."""
    async with _owner_message_lock:
        try:
            owner = bot.get_user(OWNER_ID) or await bot.fetch_user(OWNER_ID)
            dm = await owner.create_dm()

            old_message_id = state.get("owner_notification_message_id")
            if old_message_id:
                try:
                    old_message = await dm.fetch_message(int(old_message_id))
                    await old_message.delete()
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    pass

            content = (
                "🚨 **Зафиксировано новое нарушение правил рекрутинга.**\n"
                f"Время: {incident.get('time', 'неизвестно')}\n"
                f"Нарушитель: {incident.get('actor_name')} (ID {incident.get('actor_id')})\n"
                f"Получатель: {incident.get('target_name')} (ID {incident.get('target_id')})\n"
                f"Снятые роли: {incident.get('role_name')} (ID {incident.get('role_id')})"
            )
            message = await dm.send(content)
            state["owner_notification_message_id"] = message.id
            _save_guard_state()
        except discord.HTTPException:
            logger.exception("Не удалось отправить владельцу уведомление о новом нарушении")


async def _warn_initiator(actor):
    now = asyncio.get_running_loop().time()
    if now - _warning_last_sent.get(actor.id, 0) < WARNING_COOLDOWN_SECONDS:
        return

    # Записываем момент до отправки, чтобы параллельные события не создали дубли.
    _warning_last_sent[actor.id] = now
    try:
        await actor.send(
            "⚠️ **Попытка нарушения правил рекрутинга зафиксирована.**\n"
            "Выданная роль снята автоматически. Информация об инциденте отправлена руководству."
        )
    except discord.HTTPException:
        logger.info("Не удалось отправить предупреждение нарушителю %s в ЛС", actor.id)


async def handle_role_audit_entry(bot, entry):
    """Снимает вручную выданные ранги, если для соответствующей семьи нет одобрения."""
    if entry.guild is None or entry.guild.id != GUILD_ID:
        return
    if entry.action != discord.AuditLogAction.member_role_update:
        return

    actor_id = getattr(entry, "user_id", None) or getattr(
        getattr(entry, "user", None), "id", None
    )
    target_id = getattr(getattr(entry, "target", None), "id", None)
    if not actor_id or not target_id:
        return
    if bot.user and int(actor_id) == bot.user.id:
        return

    actor = entry.guild.get_member(int(actor_id))
    if actor is None:
        try:
            actor = await entry.guild.fetch_member(int(actor_id))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return

    # Dep. Owner ST и Dep. Owner CM полностью исключены из проверки.
    if any(role.id in EXEMPT_ROLE_IDS for role in actor.roles):
        return

    # Владелец может отдельно включить для себя защиту командой !protection.
    if actor.id == OWNER_ID:
        if not get_owner_protection_enabled():
            return
    elif actor.guild_permissions.administrator:
        return
    if actor.id != OWNER_ID and any(role.id == SERVER_ADMIN_ROLE_ID for role in actor.roles):
        return

    before_roles = _role_ids_from_audit(
        getattr(entry.changes.before, "roles", None)
    )
    after_roles = _role_ids_from_audit(
        getattr(entry.changes.after, "roles", None)
    )
    added_ids = (after_roles - before_roles) & CONTROLLED_ROLES
    if not added_ids:
        return

    target = entry.guild.get_member(int(target_id))
    if target is None:
        try:
            target = await entry.guild.fetch_member(int(target_id))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return
    if target.bot:
        return

    # Одобрение проверяется отдельно для ST и CM.
    unauthorized_ids = {
        role_id for role_id in added_ids
        if not _has_accepted_join_application(target.id, ROLE_SERVERS[role_id])
    }
    if not unauthorized_ids:
        return

    async with _guard_lock:
        # Повторная проверка нужна, если заявку одобрили во время обработки события.
        unauthorized_ids = {
            role_id for role_id in unauthorized_ids
            if not _has_accepted_join_application(target.id, ROLE_SERVERS[role_id])
        }
        if not unauthorized_ids:
            return

        roles = [
            entry.guild.get_role(role_id)
            for role_id in unauthorized_ids
        ]
        roles = [
            role for role in roles
            if role is not None and role in target.roles
        ]
        if not roles:
            return

        try:
            await target.remove_roles(
                *roles,
                reason=(
                    "Защита рекрутинга: выдача без одобренной заявки; "
                    f"инициатор {actor.id}"
                ),
            )
        except discord.HTTPException:
            logger.exception(
                "Не удалось снять роли с %s после действия %s",
                target.id,
                actor.id,
            )
            return

        created_at = getattr(entry, "created_at", None) or datetime.now(timezone.utc)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        moscow_time = created_at.astimezone(ZoneInfo("Europe/Moscow"))
        state = _guard_state()
        state["total"] = int(state.get("total", 0)) + 1
        counts = state.setdefault("by_actor", {})
        counts[str(actor.id)] = int(counts.get(str(actor.id), 0)) + 1

        # Одна выдача ролей в одном действии аудита считается одним нарушением.
        incident = {
            "time": moscow_time.strftime("%d.%m.%Y %H:%M:%S"),
            "actor_id": actor.id,
            "actor_name": f"{actor} / {actor.display_name}",
            "static": _static_for_user(actor.id),
            "target_id": target.id,
            "target_name": target.display_name,
            "role_id": ", ".join(str(role.id) for role in roles),
            "role_name": ", ".join(role.name for role in roles),
        }
        state.setdefault("recent", []).append(incident)
        state["recent"] = state.get("recent", [])[-100:]
        _save_guard_state()

    await _warn_initiator(actor)
    await _replace_owner_notification(bot, state, incident)
    await _update_owner_message(bot, state)
    logger.warning(
        "Обход рекрутинга: инициатор=%s, получатель=%s, роли=%s",
        actor.id,
        target.id,
        [role.id for role in roles],
    )
