# -*- coding: utf-8 -*-
"""Синхронизация ников по событиям журнала аудита Discord.

Обрабатывает только записи об изменении ролей и никнейма, не опрашивает
всех участников и не перебирает список участников сервера.
"""
import asyncio
import json
import os

import discord

import config
from logger_setup import logger

GUILD_ID = 1372267300366979223
_STATE_FILE = os.getenv("BLIN_NICK_SYNC_STATE", "/app/data/nickname_sync_state.json")
_locks = {}
_warned = set()

# role_id: (prefix, server_code)
ROLE_FORMATS = {
    1525147604227198976: ("New", "ST"),
    1372267300366979228: ("New", "CM"),
    1525147528700494055: ("Main", "ST"),
    1372267300366979225: ("Main", "CM"),
    1544281442266259506: ("Legit", "ST"),
    1544285439869976669: ("Legit", "CM"),
    1579565206315475157: ("Authority", "ST"),
    1579565541495017542: ("Authority", "CM"),
    1525147163313573928: ("High", "ST"),
    1372267300366979231: ("High", "CM"),
    1565437783798055074: ("Dep Chief Rec", "ST"),
    1525147059672580187: ("Chief Rec", "ST"),
    1410714327773745222: ("Chief Rec", "CM"),
    1525248468405453031: ("Dep.Own", "ST"),
    1372267300408791091: ("Dep.Own", "CM"),
}
EXEMPT_ROLES = set(config.ROLE_NICKNAME_EXEMPT_ROLE_IDS)
MAIN_ST_ROLE_ID = config.ROLE_NICKNAME_CONFLICT_MAIN_ST_ID
CRIME_MARKER_ID = config.ROLE_NICKNAME_CRIME_MARKER_ID
STATE_MARKER_ID = config.ROLE_NICKNAME_STATE_MARKER_ID


def _load_state():
    try:
        os.makedirs(os.path.dirname(_STATE_FILE), exist_ok=True)
        if os.path.exists(_STATE_FILE):
            with open(_STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return set(data.get("warned", [])), set(data.get("conflicts", []))
    except Exception:
        logger.exception("Не удалось прочитать состояние синхронизации ников")
    return set(), set()


_warned, _conflicts = _load_state()


def _save_state():
    try:
        os.makedirs(os.path.dirname(_STATE_FILE), exist_ok=True)
        tmp = _STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"warned": sorted(_warned), "conflicts": sorted(_conflicts)}, f)
        os.replace(tmp, _STATE_FILE)
    except Exception:
        logger.exception("Не удалось сохранить состояние синхронизации ников")


async def _notify(guild, member, message, key, conflict=False):
    cache = _conflicts if conflict else _warned
    if key in cache:
        return
    channel = guild.get_channel(config.NICKNAME_AUDIT_CHANNEL_ID)
    if channel is None:
        logger.error("Канал уведомлений о никах %s не найден", config.NICKNAME_AUDIT_CHANNEL_ID)
        return
    try:
        await channel.send(f"{member.mention} {message}")
        cache.add(key)
        _save_state()
    except discord.HTTPException:
        logger.exception("Не удалось отправить уведомление о никнейме участника %s", member.id)


def _name_part(current_name):
    parts = [part.strip() for part in (current_name or "").split("|")]
    if len(parts) >= 3 and parts[-1]:
        return parts[-1]
    return (current_name or "").strip()


def _make_nickname(prefix, server, name):
    full = f"{prefix} | {server} | {name}"
    if len(full) <= 32:
        return full
    if prefix == "Authority":
        short = f"Auth | {server} | {name}"
        return short if len(short) <= 32 else None
    if prefix == "Dep Chief Rec":
        for short_prefix in ("D.Chief Rec", "D.C. Rec"):
            short = f"{short_prefix} | {server} | {name}"
            if len(short) <= 32:
                return short
        return None
    return None


async def sync_member(member):
    if member.guild.id != GUILD_ID or member.bot:
        return
    role_ids = {role.id for role in member.roles}

    # Владельцев и администраторов из исключений бот вообще не меняет.
    if role_ids & EXEMPT_ROLES:
        return

    # Main STATE + Крайм — конфликт: сообщаем, но не меняем ник и роли.
    if MAIN_ST_ROLE_ID in role_ids and CRIME_MARKER_ID in role_ids:
        await _notify(
            member.guild, member,
            "обнаружен конфликт ролей **Main STATE** и **Крайм**. "
            "Бот не менял никнейм и роли — требуется проверка сотрудником.",
            f"main-st-crime:{member.id}", conflict=True,
        )
        return
    else:
        _conflicts.discard(f"main-st-crime:{member.id}")

    # У Main STATE обязательно должна быть роль «Госник».
    if MAIN_ST_ROLE_ID in role_ids and STATE_MARKER_ID not in role_ids:
        state_role = member.guild.get_role(STATE_MARKER_ID)
        if state_role is not None:
            try:
                await member.add_roles(state_role, reason="Автосинхронизация: Main STATE требует роль Госник")
                role_ids.add(STATE_MARKER_ID)
            except discord.Forbidden:
                logger.warning("Не удалось добавить Госник участнику %s", member.id)

    # Учитываем только роли из заданного пользователем списка.
    matches = [(role_id, ROLE_FORMATS[role_id]) for role_id in role_ids if role_id in ROLE_FORMATS]
    if not matches:
        return

    # При нескольких ранговых ролях выбираем наиболее старшую по списку,
    # не затрагивая остальные роли участника.
    priority = [
        1579565206315475157, 1579565541495017542,
        1565437783798055074, 1525248468405453031, 1372267300408791091,
        1525147059672580187, 1410714327773745222,
        1525147163313573928, 1372267300366979231,
        1544281442266259506, 1544285439869976669,
        1525147528700494055, 1372267300366979225,
        1525147604227198976, 1372267300366979228,
    ]
    chosen_id = next((rid for rid in priority if rid in role_ids and rid in ROLE_FORMATS), matches[0][0])
    prefix, server = ROLE_FORMATS[chosen_id]
    name = _name_part(member.nick or member.name)
    desired = _make_nickname(prefix, server, name)

    if desired is None:
        await _notify(
            member.guild, member,
            "никнейм превышает лимит Discord в **32 символа** даже после сокращения. "
            "Нужно вмешательство человека.",
            f"too-long:{member.id}:{chosen_id}:{name}",
        )
        return

    warning_key_prefix = f"too-long:{member.id}:"
    for old_key in list(_warned):
        if old_key.startswith(warning_key_prefix):
            _warned.discard(old_key)
    if member.nick == desired:
        _save_state()
        return
    try:
        await member.edit(nick=desired, reason="Автоматическая синхронизация формата никнейма по журналу аудита")
        logger.info("Ник участника %s обновлён: %s", member.id, desired)
    except discord.Forbidden:
        await _notify(
            member.guild, member,
            "бот не смог изменить никнейм (проверьте право Manage Nicknames и иерархию ролей).",
            f"forbidden:{member.id}:{desired}",
        )
    except discord.HTTPException:
        logger.exception("Ошибка изменения никнейма участника %s", member.id)


async def handle_audit_entry(entry):
    if entry.guild.id != GUILD_ID:
        return
    if entry.action == discord.AuditLogAction.member_role_update:
        pass
    elif entry.action == discord.AuditLogAction.member_update:
        # Для member_update Discord отдаёт diff до/после; событие может
        # относиться к mute/deaf, поэтому реагируем только на изменение nick.
        before_nick = getattr(entry.changes.before, "nick", discord.utils.MISSING)
        after_nick = getattr(entry.changes.after, "nick", discord.utils.MISSING)
        if before_nick is discord.utils.MISSING and after_nick is discord.utils.MISSING:
            return
    else:
        return

    target = entry.target
    target_id = getattr(target, "id", None)
    if not target_id:
        return
    guild = entry.guild
    member = guild.get_member(target_id)
    if member is None:
        try:
            member = await guild.fetch_member(target_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return

    lock = _locks.setdefault(member.id, asyncio.Lock())
    async with lock:
        # Дать Discord завершить пачку role/nick изменений и обновить кэш.
        await asyncio.sleep(1.0)
        fresh = guild.get_member(member.id)
        if fresh is None:
            try:
                fresh = await guild.fetch_member(member.id)
            except discord.HTTPException:
                return
        await sync_member(fresh)
