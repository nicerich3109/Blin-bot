# -*- coding: utf-8 -*-
"""Пассивная сверка состава Majestic State с Discord."""
import asyncio
import json
import os
import re
from datetime import datetime, timezone

import aiohttp
import discord
from logger_setup import logger

GUILD_ID = 1372267300366979223
OWNER_ID = 769583564030738464
API_URL = "https://api.majestic-files.net/id/RU15/33038/family/members"
STATE_FILE = os.getenv("BLIN_MAJESTIC_SYNC_FILE", "/app/data/majestic_sync.json")
INTERVAL_SECONDS = 21600

# Роли State, которые соответствуют рангам API. Carkeeper не сопоставляется.
RANK_ROLES = {
    "New": (1525147604227198976, "New"),
    "Main": (1525147528700494055, "Main"),
    "Legit": (1544281442266259506, "Legit"),
    "Authority": (1579565206315475157, "Authority"),
    "Recrut": (1525147233228685353, "Recrut"),
    "High": (1525147163313573928, "High"),
    "Chief Recrut": (1525147059672580187, "Chief Rec"),
    "Dep Chief Recrut": (1565437783798055074, "Dep Chief Rec"),
    "Dep.Owner": (1525248468405453031, "Dep.Own"),
}
UNMAPPED_RANKS = {"Carkeeper", "Owner", "Owner Mommy"}

def _load():
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        if os.path.isfile(STATE_FILE):
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("enabled", False)
                    data.setdefault("manual_links", {})
                    return data
    except Exception:
        logger.exception("Не удалось загрузить состояние Majestic Sync")
    return {"enabled": False, "manual_links": {}}

_state = _load()
_lock = asyncio.Lock()

def enabled():
    return bool(_state.get("enabled", False))

async def save():
    async with _lock:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)

async def set_enabled(value):
    _state["enabled"] = bool(value)
    await save()

def add_manual_links(pairs):
    links = _state.setdefault("manual_links", {})
    reverse = {str(static): str(uid) for uid, static in links.items()}
    for uid, static in pairs:
        uid, static = str(int(uid)), str(int(static))
        if static in reverse and reverse[static] != uid:
            raise ValueError(f"статик #{static} уже привязан к другому Discord-аккаунту")
        links[uid] = static
        reverse[static] = uid

async def persist_manual_links():
    await save()

def _digits(value):
    match = re.search(r"\d+", str(value or ""))
    return match.group(0) if match else None

def _links():
    from storage import DATA
    result = {}
    for app in DATA.get("applications", {}).values():
        if app.get("type") == "friend" or app.get("server") != "ST" or app.get("status") != "accepted":
            continue
        uid, static = app.get("applicant_id"), _digits(app.get("static"))
        if uid and static:
            result[str(uid)] = static
    result.update({str(uid): str(static) for uid, static in _state.get("manual_links", {}).items()})
    return {static: uid for uid, static in result.items()}

def _game_name(nickname):
    parts = [x.strip() for x in str(nickname or "").split("|") if x.strip()]
    if len(parts) >= 3 and parts[1].upper() == "ST":
        return parts[2]
    return parts[1] if len(parts) >= 2 else str(nickname or "").strip()

def _prefix(member):
    ids = {r.id for r in member.roles}
    priority = [
        (1525248468405453031, "Dep.Own"), (1525147059672580187, "Chief Rec"),
        (1565437783798055074, "Dep Chief Rec"), (1525147163313573928, "High"),
        (1525147233228685353, "Recrut"), (1579565206315475157, "Authority"),
        (1544281442266259506, "Legit"), (1525147528700494055, "Main"),
        (1525147604227198976, "New"),
    ]
    return next((name for rid, name in priority if rid in ids), None)

async def fetch_api():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cookie_paths = [
        os.path.join(base_dir, "cookie.txt"),
        os.path.join(base_dir, "data", "cookie.txt"),
        "/app/cookie.txt",
        "/app/data/cookie.txt",
    ]
    cookie = ""
    for cookie_path in dict.fromkeys(cookie_paths):
        if os.path.isfile(cookie_path):
            with open(cookie_path, "r", encoding="utf-8-sig") as cookie_file:
                cookie = cookie_file.read().strip()
            if cookie:
                break
    if not cookie:
        checked = ", ".join(dict.fromkeys(cookie_paths))
        raise RuntimeError(f"cookie.txt не найден или пустой. Проверены пути: {checked}")
    if not cookie:
        raise RuntimeError("файл cookie.txt пустой — вставьте в него Cookie из браузера")
    headers = {"Cookie": cookie, "User-Agent": "Mozilla/5.0", "Accept": "*/*",
               "Referer": "https://id.majestic-rp.ru/"}
    async with aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as session:
        async with session.get(API_URL) as response:
            if response.status == 401:
                raise RuntimeError("Majestic API вернул 401: Cookie истекла или недействительна")
            response.raise_for_status()
            payload = await response.json(content_type=None)
    result = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(result, dict) or not isinstance(result.get("items"), list):
        raise RuntimeError("Majestic API вернул неожиданный формат; прошлые результаты сохранены")
    return result["items"], result.get("total", len(result["items"]))

async def run_sync(bot):
    if not enabled():
        return "Majestic Sync выключена."
    guild = bot.get_guild(GUILD_ID)
    if guild is None:
        return "Не найден рабочий Discord-сервер."
    _state["last_attempt"] = datetime.now(timezone.utc).isoformat()
    await save()
    try:
        items, total = await fetch_api()
        members = {m.id: m async for m in guild.fetch_members(limit=None)}
    except Exception as exc:
        logger.exception("Majestic Sync: ошибка получения данных")
        try:
            owner = bot.get_user(OWNER_ID) or await bot.fetch_user(OWNER_ID)
            await owner.send(f"❌ Majestic Sync — ошибка проверки State: {exc}. Предыдущие результаты сохранены; ошибка не трактуется как пустой состав.")
        except discord.HTTPException:
            logger.exception("Не удалось уведомить владельца об ошибке Majestic Sync")
        return f"Проверка не выполнена: {exc}. Предыдущие данные сохранены."

    links = _links()
    role_issues, nick_issues, unmatched, skipped = [], [], [], []
    bot_top = guild.me.top_role if guild.me else None

    for item in items:
        static = _digits(item.get("id"))
        if not static:
            continue
        uid = links.get(static)
        if not uid:
            unmatched.append(f"• Статик #{static} — {item.get('login', 'без ника')}: нет связи с Discord")
            continue
        member = members.get(int(uid))
        if member is None:
            unmatched.append(f"• Статик #{static} — Discord ID {uid}: участник не найден")
            continue
        rank = str(item.get("rankName") or "").strip()
        login = str(item.get("login") or "").strip()

        if rank == "Carkeeper":
            skipped.append(f"• {member.mention} — Carkeeper: Discord-роль не проверяется и не меняется")
            prefix = _prefix(member)
        elif rank in UNMAPPED_RANKS:
            skipped.append(f"• {member.mention} — ранг {rank}: нет прямого соответствия роли")
            prefix = _prefix(member)
        else:
            mapping = RANK_ROLES.get(rank)
            prefix = mapping[1] if mapping else _prefix(member)
            if mapping:
                role = guild.get_role(mapping[0])
                if role is None:
                    role_issues.append(f"• {member.mention} — роль {mapping[1]} не найдена")
                elif bot_top is not None and role >= bot_top:
                    skipped.append(f"• {member.mention} — роль {mapping[1]} выше/на уровне роли бота")
                elif role not in member.roles:
                    role_issues.append(f"• {member.mention} — Majestic: {rank}; отсутствует Discord-роль {mapping[1]}")

        if prefix and login:
            current = member.nick or member.name
            parts = [part.strip() for part in current.split("|")]
            valid = (
                len(parts) >= 3
                and parts[0] == prefix
                and parts[1].upper() == "ST"
                and parts[2] == login
            )
            expected = f"{prefix} | ST | {login}"
            if len(expected) > 32:
                nick_issues.append(f"• {member.mention} — ожидаемый ник длиннее 32 символов: {expected}")
            elif not valid:
                nick_issues.append(f"• {member.mention} — сейчас: {current}; ожидаемое начало: {expected}")

    lines = [
        "**Majestic Sync — State**",
        f"Участников API: {len(items)} (всего: {total})",
        f"Проверка: {datetime.now().astimezone().strftime('%d.%m.%Y %H:%M')}",
        f"**Несовпадения ролей: {len(role_issues)}**", *(role_issues or ["Нет."]),
        f"**Несовпадения ников: {len(nick_issues)}**", *(nick_issues or ["Нет."]),
        f"**Без связи с Discord: {len(unmatched)}**", *(unmatched or ["Нет."]),
        f"**Пропущено: {len(skipped)}**", *(skipped or ["Нет."]),
    ]
    try:
        owner = bot.get_user(OWNER_ID) or await bot.fetch_user(OWNER_ID)
        report = "\n".join(lines)
        for start in range(0, len(report), 1850):
            await owner.send(report[start:start + 1850])
    except discord.HTTPException:
        logger.exception("Не удалось отправить отчёт Majestic Sync")
        return "Проверка завершена, но отчёт не удалось отправить в ЛС."
    _state["last_success"] = datetime.now(timezone.utc).isoformat()
    await save()
    return f"Проверка завершена. Отчёт в ЛС: роли {len(role_issues)}, ники {len(nick_issues)}, без связи {len(unmatched)}."

async def background_loop(bot):
    await bot.wait_until_ready()
    while not bot.is_closed():
        if enabled():
            last = _state.get("last_attempt")
            due = True
            if last:
                try:
                    elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds()
                    due = elapsed >= INTERVAL_SECONDS
                except (TypeError, ValueError):
                    due = True
            if due:
                try:
                    logger.info("Majestic Sync: %s", await run_sync(bot))
                except Exception:
                    logger.exception("Ошибка фоновой проверки Majestic Sync")
        await asyncio.sleep(60)
