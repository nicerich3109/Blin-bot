# -*- coding: utf-8 -*-
"""Синхронизация ников по журналу аудита и по запросу администраторов."""
import asyncio
import json
import os
import re

import discord
import config
from logger_setup import logger

GUILD_ID = 1372267300366979223
_STATE_FILE = os.getenv("BLIN_NICK_SYNC_STATE", "/app/data/nickname_sync_state.json")
_locks = {}

ROLE_FORMATS = {
    config.RECRUIT_ST: ("Recrut", "ST"),
    config.RECRUIT_CM: ("Recrut", "CM"),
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

def _read_state():
    try:
        folder = os.path.dirname(_STATE_FILE)
        if folder:
            os.makedirs(folder, exist_ok=True)
        if os.path.exists(_STATE_FILE):
            with open(_STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
    except Exception:
        logger.exception("Не удалось прочитать состояние синхронизации ников")
    return {}

_state = _read_state()
_warned = set(_state.get("warned", []))
_conflicts = set(_state.get("conflicts", []))
_exempt_users = {int(x) for x in _state.get("exempt_users", []) if str(x).isdigit()}
_auto_enabled = bool(_state.get("auto_check_enabled", getattr(config, "NICKNAME_AUTO_CHECK_ON_START", True)))

def _save_state():
    try:
        folder = os.path.dirname(_STATE_FILE)
        if folder:
            os.makedirs(folder, exist_ok=True)
        payload = {
            "warned": sorted(_warned),
            "conflicts": sorted(_conflicts),
            "exempt_users": sorted(_exempt_users),
            "auto_check_enabled": _auto_enabled,
        }
        tmp = _STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, _STATE_FILE)
    except Exception:
        logger.exception("Не удалось сохранить состояние синхронизации ников")

def get_auto_check_enabled():
    return _auto_enabled

def set_auto_check_enabled(enabled):
    global _auto_enabled
    _auto_enabled = bool(enabled)
    _save_state()

def add_exemption(user_id):
    _exempt_users.add(int(user_id))
    _save_state()

def remove_exemption(user_id):
    _exempt_users.discard(int(user_id))
    _save_state()

def is_exempt(member):
    return member.id in _exempt_users or bool({r.id for r in member.roles} & EXEMPT_ROLES)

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

def _extract_name_parts(current_name):
    """Возвращает игровое имя и необязательное настоящее имя."""
    raw = (current_name or "").strip()
    parts = [p.strip() for p in raw.split("|")]
    parts = [p for p in parts if p]
    if len(parts) >= 4 and parts[1].upper() in ("ST", "CM"):
        game_name = parts[2]
        real_name = " | ".join(parts[3:]).strip()
        return game_name, real_name
    if len(parts) >= 3 and parts[1].upper() not in ("ST", "CM"):
        # Старый шаблон: New | Vlad | 1337. Числовой статик удаляем.
        game_name = parts[1]
        real_name = ""
        if len(parts) >= 4:
            real_name = " | ".join(parts[2:-1]).strip()
        elif len(parts) == 3 and not re.fullmatch(r"\d+", parts[2]):
            # Старый ник без сервера, но с дополнительным именем.
            real_name = parts[2]
        return game_name, real_name
    if len(parts) >= 3:
        return parts[2], " | ".join(parts[3:]).strip()
    if len(parts) == 2:
        return parts[1], ""
    return raw, ""

def _make_nickname(prefix, server, game_name, real_name=""):
    game_name = game_name.strip()
    real_name = real_name.strip()
    if not game_name:
        return None
    suffix = f" | {real_name}" if real_name else ""
    full = f"{prefix} | {server} | {game_name}{suffix}"
    if len(full) <= 32:
        return full
    if prefix == "Authority":
        prefix = "Auth"
    elif prefix == "Dep Chief Rec":
        prefix = "D.Chief Rec"
        full = f"{prefix} | {server} | {game_name}{suffix}"
        if len(full) > 32:
            prefix = "D.C. Rec"
    full = f"{prefix} | {server} | {game_name}{suffix}"
    return full if len(full) <= 32 else None

async def sync_member(member):
    if member.guild.id != GUILD_ID or member.bot or is_exempt(member):
        return False
    role_ids = {role.id for role in member.roles}
    if MAIN_ST_ROLE_ID in role_ids and CRIME_MARKER_ID in role_ids:
        await _notify(member.guild, member,
            "обнаружен конфликт ролей **Main STATE** и **Крайм**. Бот не менял никнейм и роли.",
            f"main-st-crime:{member.id}", conflict=True)
        return False
    _conflicts.discard(f"main-st-crime:{member.id}")

    if MAIN_ST_ROLE_ID in role_ids and STATE_MARKER_ID not in role_ids:
        state_role = member.guild.get_role(STATE_MARKER_ID)
        if state_role:
            try:
                await member.add_roles(state_role, reason="Автосинхронизация: Main STATE требует роль Госник")
                role_ids.add(STATE_MARKER_ID)
            except discord.Forbidden:
                logger.warning("Не удалось добавить Госник участнику %s", member.id)

    matches = [rid for rid in role_ids if rid in ROLE_FORMATS]
    if not matches:
        return False
    # Порядок от высшего ранга к низшему.
    # Owner и Owner Mommy остаются исключениями и сюда не попадают.
    priority = [
        1525248468405453031, 1372267300408791091,  # Dep Owner
        1525147059672580187, 1410714327773745222,  # Chief Recrut
        1565437783798055074,                       # Dep Chief Recrut (ST)
        1525147163313573928, 1372267300366979231,  # High
        config.RECRUIT_ST, config.RECRUIT_CM,      # Recrut
        1525147528700494055, 1372267300366979225,  # Main
        1525147604227198976, 1372267300366979228,  # New
        # Authority отсутствует в указанной иерархии, поэтому используется
        # только если у участника нет ни одной роли из перечисленных рангов.
        1579565206315475157, 1579565541495017542,
        1544281442266259506, 1544285439869976669,  # Legit — резервный формат
    ]
    chosen_id = next((rid for rid in priority if rid in role_ids), matches[0])
    prefix, server = ROLE_FORMATS[chosen_id]
    game_name, real_name = _extract_name_parts(member.nick or member.name)
    desired = _make_nickname(prefix, server, game_name, real_name)
    if desired is None:
        await _notify(member.guild, member,
            "никнейм превышает лимит Discord в **32 символа**. Укоротите игровое имя или настоящее имя.",
            f"too-long:{member.id}:{chosen_id}:{game_name}:{real_name}")
        return False
    if member.nick == desired:
        return False
    try:
        await member.edit(nick=desired, reason="Автоматическая синхронизация формата никнейма")
        logger.info("Ник участника %s обновлён: %s", member.id, desired)
        return True
    except discord.Forbidden:
        await _notify(member.guild, member,
            "бот не смог изменить никнейм (проверьте Manage Nicknames и иерархию ролей).",
            f"forbidden:{member.id}:{desired}")
    except discord.HTTPException:
        logger.exception("Ошибка изменения никнейма участника %s", member.id)
    return False

async def _sync_locked(member, delay=0.0):
    lock = _locks.setdefault(member.id, asyncio.Lock())
    async with lock:
        if delay:
            await asyncio.sleep(delay)
        fresh = member.guild.get_member(member.id) or member
        return await sync_member(fresh)

async def handle_audit_entry(entry):
    if entry.guild.id != GUILD_ID:
        return
    if entry.action == discord.AuditLogAction.member_role_update:
        pass
    elif entry.action == discord.AuditLogAction.member_update:
        before_nick = getattr(entry.changes.before, "nick", discord.utils.MISSING)
        after_nick = getattr(entry.changes.after, "nick", discord.utils.MISSING)
        if before_nick is discord.utils.MISSING and after_nick is discord.utils.MISSING:
            return
    else:
        return
    target_id = getattr(entry.target, "id", None)
    if not target_id:
        return
    member = entry.guild.get_member(target_id)
    if member is None:
        try:
            member = await entry.guild.fetch_member(target_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return
    await _sync_locked(member, delay=1.0)

async def scan_members(guild, members):
    checked = changed = skipped = 0
    for member in members:
        if member.bot or is_exempt(member):
            skipped += 1
            continue
        checked += 1
        if await _sync_locked(member):
            changed += 1
    return checked, changed, skipped

async def scan_role_members(guild, roles):
    role_ids = {r.id for r in roles}
    members = []
    try:
        async for member in guild.fetch_members(limit=None):
            if any(role.id in role_ids for role in member.roles):
                members.append(member)
    except discord.HTTPException:
        members = [m for m in guild.members if any(r.id in role_ids for r in m.roles)]
    return await scan_members(guild, members)

async def scan_all_members(guild):
    if guild.id != GUILD_ID:
        raise ValueError("Команда доступна только на рабочем сервере.")
    members = []
    try:
        async for member in guild.fetch_members(limit=None):
            members.append(member)
    except discord.HTTPException:
        members = list(guild.members)
    return await scan_members(guild, members)

async def startup_check(bot):
    if not _auto_enabled:
        logger.info("Автопроверка никнеймов после запуска выключена")
        return
    guild = bot.get_guild(GUILD_ID)
    if guild is None:
        logger.warning("Сервер для автопроверки никнеймов не найден")
        return
    try:
        checked, changed, skipped = await scan_all_members(guild)
        logger.info("Стартовая проверка ников: проверено %s, исправлено %s, пропущено %s", checked, changed, skipped)
    except Exception:
        logger.exception("Не удалось выполнить стартовую проверку никнеймов")
