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
REPORT_CHANNEL_ID = 1410955560400060467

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
                    data.setdefault("pending_reviews", {})
                    data.setdefault("verified_statics", [])
                    data.setdefault("rejected_statics", [])
                    data.setdefault("rejected_review_users", [])
                    return data
    except Exception:
        logger.exception("Не удалось загрузить состояние Majestic Sync")
    return {"enabled": False, "manual_links": {}, "pending_reviews": {}, "verified_statics": [], "rejected_statics": [], "rejected_review_users": []}

_state = _load()
_lock = asyncio.Lock()

def enabled():
    return bool(_state.get("enabled", False))


def has_manual_link(user_id):
    """Проверяет, есть ли у Discord-пользователя ручная привязка к статику Majestic."""
    return str(user_id) in _state.get("manual_links", {})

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
    reverse = {}
    try:
        from storage import DATA
        for app in DATA.get("applications", {}).values():
            if app.get("type") == "friend" or app.get("server") != "ST" or app.get("status") != "accepted":
                continue
            existing_static = _digits(app.get("static"))
            if existing_static and app.get("applicant_id"):
                reverse[existing_static] = str(app["applicant_id"])
    except ImportError:
        pass
    for existing_uid, values in links.items():
        values = values if isinstance(values, list) else [values]
        for value in values:
            if value:
                reverse[str(value)] = str(existing_uid)
    for uid, static in pairs:
        uid, static = str(int(uid)), str(int(static))
        if static in reverse and reverse[static] != uid:
            raise ValueError(f"статик #{static} уже привязан к другому Discord-аккаунту")
        values = links.get(uid, [])
        values = values if isinstance(values, list) else ([values] if values else [])
        if static not in [str(value) for value in values]:
            values.append(static)
        links[uid] = values
        reverse[static] = uid

async def persist_manual_links():
    await save()

def _digits(value):
    match = re.search(r"\d+", str(value or ""))
    return match.group(0) if match else None

def _links():
    from storage import DATA
    result = {}
    rejected = {str(value) for value in _state.get("rejected_statics", [])}
    for app in DATA.get("applications", {}).values():
        if app.get("type") == "friend" or app.get("server") != "ST" or app.get("status") != "accepted":
            continue
        uid, static = app.get("applicant_id"), _digits(app.get("static"))
        if uid and static and static not in rejected:
            result.setdefault(static, str(uid))
    for uid, values in _state.get("manual_links", {}).items():
        values = values if isinstance(values, list) else [values]
        for value in values:
            static = _digits(value)
            if static and static not in rejected:
                result.setdefault(static, str(uid))
    return result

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
    # Majestic иногда отвечает медленно. Делаем до 3 попыток и
    # отдельно ограничиваем подключение и ожидание тела ответа.
    timeout = aiohttp.ClientTimeout(total=90, connect=20, sock_read=70)
    last_timeout = None
    payload = None
    for attempt in range(1, 4):
        try:
            async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
                async with session.get(API_URL) as response:
                    if response.status == 401:
                        raise RuntimeError("Majestic API вернул 401: Cookie истекла или недействительна")
                    response.raise_for_status()
                    payload = await response.json(content_type=None)
            break
        except (asyncio.TimeoutError, aiohttp.ServerTimeoutError) as exc:
            last_timeout = exc
            logger.warning(
                "Majestic API: таймаут попытки %s/3; повтор через %s сек.",
                attempt, attempt * 5,
            )
            if attempt < 3:
                await asyncio.sleep(attempt * 5)
    if payload is None:
        raise RuntimeError(
            "Majestic API не ответил за 3 попытки (таймаут подключения/ответа). "
            "Проверь доступность сайта и Cookie; сохранённый кэш не изменён."
        ) from last_timeout
    result = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(result, dict) or not isinstance(result.get("items"), list):
        raise RuntimeError("Majestic API вернул неожиданный формат; прошлые результаты сохранены")
    return result["items"], result.get("total", len(result["items"]))


async def _send_report(channel, title, sections):
    """Отправляет отчёт блоками, не разрывая записи об одном участнике."""
    blocks = []
    for heading, entries in sections:
        # Пустые разделы не отправляем: повторные проверки не должны засорять отчёт.
        if not entries:
            continue
        blocks.append(f"**{heading}**")
        blocks.extend(str(entry) for entry in entries)
    chunks, current = [], ""
    for block in blocks:
        candidate = block if not current else current + "\n\n" + block
        if len(candidate) <= 1850:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(block) <= 1850:
            current = block
        else:
            part = ""
            for line in block.splitlines():
                next_part = line if not part else part + "\n" + line
                if len(next_part) > 1850 and part:
                    chunks.append(part)
                    part = line
                else:
                    part = next_part
            if part:
                chunks.append(part)
    if current:
        chunks.append(current)
    total = max(1, len(chunks))
    for index, chunk in enumerate(chunks, 1):
        header = f"**{title}**" + (f" · часть {index}/{total}" if total > 1 else "")
        await channel.send(header + "\n\n" + chunk)


async def _report_channel(bot):
    channel = bot.get_channel(REPORT_CHANNEL_ID)
    if channel is None:
        channel = await bot.fetch_channel(REPORT_CHANNEL_ID)
    return channel

CACHE_FILE = os.getenv("BLIN_MAJESTIC_CACHE_FILE", "/app/data/majestic_members_cache.json")


def _load_cache():
    try:
        if not os.path.isfile(CACHE_FILE):
            return None
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data
    except Exception:
        logger.exception("Не удалось загрузить офлайн-кэш Majestic")
    return None


def _save_cache(items, total):
    directory = os.path.dirname(CACHE_FILE)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = CACHE_FILE + ".tmp"
    payload = {"items": items, "total": total, "fetched_at": datetime.now(timezone.utc).isoformat(), "source": API_URL}
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE_FILE)



class MajesticReviewView(discord.ui.View):
    """Персистентная проверка принадлежности старшего статического ID."""
    def __init__(self, review_id):
        super().__init__(timeout=None)
        self.review_id = str(review_id)
        yes = discord.ui.Button(label="Одобрить", style=discord.ButtonStyle.success,
                                custom_id=f"majestic_review_yes:{self.review_id}")
        no = discord.ui.Button(label="Отклонить", style=discord.ButtonStyle.danger,
                               custom_id=f"majestic_review_no:{self.review_id}")
        yes.callback = self.on_approve
        no.callback = self.on_reject
        self.add_item(yes)
        self.add_item(no)

    async def _finish(self, interaction, approved):
        if interaction.user.id != OWNER_ID:
            await interaction.response.send_message("Только владелец бота может проверять эти статические ID.", ephemeral=True)
            return
        review = _state.get("pending_reviews", {}).get(self.review_id)
        if not review:
            await interaction.response.send_message("Эта проверка уже завершена или не найдена.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        from storage import DATA, persist
        static = str(review["static"])
        uid = str(review["user_id"])
        if approved:
            try:
                add_manual_links([(int(uid), int(static))])
            except ValueError as exc:
                await interaction.followup.send(f"Не удалось подтвердить привязку: {exc}", ephemeral=True)
                return
            verified = set(str(x) for x in _state.get("verified_statics", []))
            verified.add(static)
            _state["verified_statics"] = sorted(verified)
            result = "Статический ID подтверждён. Старший ранг будет применён при следующей синхронизации."
        else:
            rejected = set(str(x) for x in _state.get("rejected_statics", []))
            rejected.add(static)
            _state["rejected_statics"] = sorted(rejected)
            rejected_users = {str(x) for x in _state.get("rejected_review_users", [])}
            rejected_users.add(uid)
            _state["rejected_review_users"] = sorted(rejected_users)
            for app in DATA.get("applications", {}).values():
                if (app.get("server") == "ST" and str(app.get("applicant_id")) == uid
                        and _digits(app.get("static")) == static):
                    app["status"] = "declined"
                    app["decline_reason"] = "Данный статический ID вам не принадлежит"
                    app["declined_by_sync_review"] = True
                    app["decided_by"] = interaction.user.id
                    app["sync_review_decided_by"] = interaction.user.id
                    app["sync_review_decided_at"] = datetime.now(timezone.utc).isoformat()
            manual = _state.get("manual_links", {}).get(uid)
            if manual is not None:
                values = manual if isinstance(manual, list) else [manual]
                values = [str(x) for x in values if str(x) != static]
                if values:
                    _state["manual_links"][uid] = values
                else:
                    _state["manual_links"].pop(uid, None)
            await persist()
            # Уведомляем заявителя, если он разрешил системные ЛС.
            try:
                import consent_storage
                applicant = interaction.guild.get_member(int(uid)) if interaction.guild else None
                if applicant is not None and consent_storage.has_consent(applicant.id):
                    await applicant.send(
                        "❌ Ваша заявка в State отклонена. "
                        "Причина: Данный статический ID вам не принадлежит."
                    )
            except (discord.Forbidden, discord.HTTPException):
                logger.info("Не удалось отправить заявителю уведомление об отклонении статика %s", static)
            result = "Заявка признана недействительной и отклонена. Причина: «Данный статический ID вам не принадлежит». Существующие Discord-роли не изменены."
        _state.get("pending_reviews", {}).pop(self.review_id, None)
        await save()
        try:
            await interaction.message.edit(
                content=("✅ Проверка одобрена" if approved else "❌ Проверка отклонена") +
                        ("" if approved else "\\nПричина: Данный статический ID вам не принадлежит") +
                        f" · {interaction.user.mention}",
                view=None,
            )
        except discord.HTTPException:
            logger.exception("Не удалось обновить сообщение проверки статика %s", static)
        await interaction.followup.send(result, ephemeral=True)

    async def on_approve(self, interaction):
        await self._finish(interaction, True)

    async def on_reject(self, interaction):
        await self._finish(interaction, False)


async def _request_senior_review(bot, member, static, rank, login):
    review_id = f"{member.id}_{static}"
    pending = _state.setdefault("pending_reviews", {})
    if static in {str(x) for x in _state.get("verified_statics", [])}:
        return True
    if static in {str(x) for x in _state.get("rejected_statics", [])}:
        return False
    if review_id not in pending:
        pending[review_id] = {
            "user_id": member.id, "static": str(static), "rank": rank,
            "login": login, "created_at": datetime.now(timezone.utc).isoformat(),
            "message_id": None,
        }
        await save()
        try:
            channel = await _report_channel(bot)
            embed = discord.Embed(
                title="Проверка старшего состава Majestic",
                description=(
                    f"Участник: {member.mention} ({member.id})\n"
                    f"Статический ID: **#{static}**\n"
                    f"Игровой аккаунт: **{login or 'не указан'}**\n"
                    f"Ранг Majestic: **{rank}**\n\n"
                    "Подтвердите, что этот статический ID действительно принадлежит участнику."
                ),
                color=discord.Color.orange(),
            )
            msg = await channel.send(embed=embed, view=MajesticReviewView(review_id))
            pending[review_id]["message_id"] = msg.id
            await save()
        except (discord.HTTPException, discord.Forbidden, discord.NotFound):
            logger.exception("Не удалось создать запрос проверки статика %s", static)
    return False


async def run_sync(bot, use_cache=False):
    if not enabled():
        return "Majestic Sync выключена."
    guild = bot.get_guild(GUILD_ID)
    if guild is None:
        return "Не найден рабочий Discord-сервер."
    _state["last_attempt"] = datetime.now(timezone.utc).isoformat()
    await save()
    try:
        if use_cache:
            cached = _load_cache()
            if cached is None:
                return "Офлайн-кэш Majestic не найден или повреждён. Сначала дождись успешной автоматической проверки с сайта."
            items = cached["items"]
            total = cached.get("total", len(items))
            cache_time = cached.get("fetched_at", "неизвестно")
        else:
            try:
                items, total = await fetch_api()
            except Exception as exc:
                raise RuntimeError(f"ошибка получения списка Majestic: {type(exc).__name__}: {exc}") from exc
            api_complete = bool(items) and (total is None or int(total) <= len(items))
            if api_complete:
                _save_cache(items, total)
            else:
                logger.warning("Majestic Sync: API вернул неполный список; старый офлайн-кэш сохранён")
            cache_time = None
        try:
            members = {m.id: m async for m in guild.fetch_members(limit=None)}
        except Exception as exc:
            raise RuntimeError(f"ошибка загрузки участников Discord: {type(exc).__name__}: {exc}") from exc
    except Exception as exc:
        logger.exception("Majestic Sync: ошибка получения данных")
        try:
            channel = await _report_channel(bot)
            await channel.send(
                f"❌ **Majestic Sync — ошибка проверки State**\n"
                f"Причина: {type(exc).__name__}: {exc}\n"
                "Предыдущие результаты сохранены. Ошибка не трактуется как пустой состав."
            )
        except (discord.HTTPException, discord.Forbidden, discord.NotFound):
            logger.exception("Не удалось отправить уведомление об ошибке Majestic Sync в канал отчётов")
        return f"Проверка не выполнена: {exc}. Предыдущие данные сохранены."

    links = _links()
    role_issues, nick_issues, unmatched, skipped = [], [], [], []
    role_changes, nick_changes, cleaned_members = [], [], []
    suggestions = []
    bot_top = guild.me.top_role if guild.me else None
    managed_role_ids = {role_id for role_id, _ in RANK_ROLES.values()}
    matched_member_ids = set()
    protected_member_ids = {int(x) for x in _state.get("rejected_review_users", []) if str(x).isdigit()}
    # Эти служебные/владельческие ники синхронизация не меняет ни при каких условиях.
    protected_nicknames = {"server admin", "owner", "owner mommy"}
    for member in members.values():
        if (member.nick or member.name or "").strip().casefold() in protected_nicknames:
            protected_member_ids.add(member.id)

    # Owner/Owner Mommy/Carkeeper обрабатываются раньше обычных рангов,
    # чтобы второй статик того же пользователя не выдал ему роль High или ниже.
    rank_order = {"Owner": 100, "Owner Mommy": 100, "Carkeeper": 90,
                  "Dep.Owner": 9, "Chief Recrut": 8, "Dep Chief Recrut": 7,
                  "High": 6, "Recrut": 5, "Authority": 4, "Legit": 3, "Main": 2, "New": 1}
    ordered_items = sorted(items, key=lambda x: rank_order.get(str(x.get("rankName") or "").strip(), 0), reverse=True)
    review_blocked_member_ids = set()
    processed_member_ids = set()
    for item in ordered_items:
        static = _digits(item.get("id"))
        if not static:
            continue
        uid = links.get(static)
        if not uid:
            login = str(item.get("login") or "").strip()
            game_name = re.split(r"[\s_]+", login, maxsplit=1)[0].strip()
            rank = str(item.get("rankName") or "").strip()
            expected_mapping = RANK_ROLES.get(rank)
            expected_prefix = expected_mapping[1] if expected_mapping else None
            candidates = []

            # Ищем только по игровому имени в третьей части ника
            # "Ранг | ST | ИгровоеИмя". Предположение не создаёт привязку.
            for candidate in members.values():
                if candidate.bot or candidate.id in matched_member_ids:
                    continue
                candidate_parts = [part.strip() for part in (candidate.nick or "").split("|")]
                if len(candidate_parts) < 3 or candidate_parts[1].upper() != "ST":
                    continue
                if candidate_parts[2].casefold() != game_name.casefold():
                    continue

                candidate_rank = _prefix(candidate)
                rank_matches = bool(expected_prefix and candidate_rank == expected_prefix)
                confidence = "90%" if rank_matches else "60%"
                candidates.append((candidate, candidate_rank or "не определён", confidence, rank_matches))

            if candidates:
                candidates.sort(key=lambda entry: (not entry[3], entry[0].display_name.casefold()))
                for candidate, candidate_rank, confidence, rank_matches in candidates:
                    protected_member_ids.add(candidate.id)
                    senior_ids = {
                        1525147233228685353, 1525147163313573928, 1525147059672580187,
                        1565437783798055074, 1525248468405453031,
                    }
                    if any(role.id in senior_ids for role in candidate.roles) or rank in {
                        "Recrut", "High", "Chief Recrut", "Dep Chief Recrut", "Dep.Owner"
                    }:
                        await _request_senior_review(bot, candidate, static, rank, login)
                    suggestions.append(
                        f"• Статик #{static} — {login or 'без ника'}; "
                        f"ранг Majestic: {rank or 'неизвестен'}\n"
                        f"  ↳ Кандидат: {candidate.mention}\n"
                        f"  Discord ID: {candidate.id}\n"
                        f"  Ранг Discord: {candidate_rank}\n"
                        f"  Уверенность совпадения: {confidence}"
                    )
            else:
                unmatched.append(f"• Статик #{static} — {login or 'без ника'}: нет связи с Discord")
            continue
        member = members.get(int(uid))
        if member is None:
            unmatched.append(f"• Статик #{static} — Discord ID {uid}: участник не найден")
            continue

        if (member.nick or member.name or "").strip().casefold() in protected_nicknames:
            matched_member_ids.add(member.id)
            protected_member_ids.add(member.id)
            processed_member_ids.add(member.id)
            continue

        if member.id in processed_member_ids:
            protected_member_ids.add(member.id)
            continue
        processed_member_ids.add(member.id)
        rank = str(item.get("rankName") or "").strip()
        login = str(item.get("login") or "").strip()
        # В Discord используем только имя из игрового логина, без фамилии.
        # Majestic может отдавать имя и фамилию через пробел или подчёркивание.
        game_name = re.split(r"[\s_]+", login, maxsplit=1)[0].strip()
        matched_member_ids.add(member.id)

        senior_role_ids = {
            1525147233228685353, 1525147163313573928, 1525147059672580187,
            1565437783798055074, 1525248468405453031,
        }
        has_senior_role = any(role.id in senior_role_ids for role in member.roles)
        if member.id in review_blocked_member_ids:
            protected_member_ids.add(member.id)
            continue
        if has_senior_role:
            approved = await _request_senior_review(bot, member, static, rank, login)
            protected_member_ids.add(member.id)
            # Старшие участники уже защищены от изменений; не дублируем это в каждом отчёте.
            continue
        if rank in {"Recrut", "High", "Chief Recrut", "Dep Chief Recrut", "Dep.Owner"}:
            approved = await _request_senior_review(bot, member, static, rank, login)
            if not approved:
                review_blocked_member_ids.add(member.id)
                protected_member_ids.add(member.id)
                skipped.append(f"• {member.mention} — #{static}, ранг {rank}: ожидает проверки владельца; остаётся текущая роль New")
                continue

        if rank == "Carkeeper":
            protected_member_ids.add(member.id)
            skipped.append(f"• {member.mention} — Carkeeper: Discord-роли оставлены без изменений")
            prefix = _prefix(member)
        elif rank in UNMAPPED_RANKS:
            protected_member_ids.add(member.id)
            prefix = None
        else:
            mapping = RANK_ROLES.get(rank)
            if not mapping:
                skipped.append(f"• {member.mention} — неизвестный ранг {rank}: изменения не выполнены")
                protected_member_ids.add(member.id)
                continue
            target_role_id, prefix = mapping
            target_role = guild.get_role(target_role_id)
            if target_role is None:
                role_issues.append(f"• {member.mention} — роль {prefix} не найдена на сервере")
                protected_member_ids.add(member.id)
                continue
            if bot_top is None or target_role >= bot_top:
                role_issues.append(f"• {member.mention} — роль {prefix} выше/на уровне роли бота; роли не изменены")
                protected_member_ids.add(member.id)
                continue
            current_managed = [role for role in member.roles if role.id in managed_role_ids]
            roles_to_remove = [role for role in current_managed if role.id != target_role_id and role < bot_top]
            blocked_roles = [role for role in current_managed if role.id != target_role_id and role >= bot_top]
            if blocked_roles:
                role_issues.append(f"• {member.mention} — не удалось управлять ролями: " + ", ".join(role.name for role in blocked_roles))
            try:
                if roles_to_remove:
                    await member.remove_roles(*roles_to_remove, reason="Majestic Sync: ранг не совпадает с Majestic")
                    role_changes.append(f"• {member.mention} — сняты лишние роли: " + ", ".join(r.name for r in roles_to_remove))
                if target_role not in member.roles:
                    await member.add_roles(target_role, reason="Majestic Sync: назначение роли по рангу Majestic")
                    role_changes.append(f"• {member.mention} — выдана роль {target_role.name}")
            except (discord.Forbidden, discord.HTTPException) as exc:
                role_issues.append(f"• {member.mention} — ошибка изменения ролей: {type(exc).__name__}: {exc}")

        if prefix and game_name:
            current = member.nick or member.name
            parts = [part.strip() for part in current.split("|")]
            # Четвёртая часть — добровольно добавленное реальное имя.
            # Сохраняем её даже тогда, когда ранг/направление/игровое имя неверны.
            real_name = parts[3] if len(parts) >= 4 and parts[3] else ""
            expected = f"{prefix} | ST | {game_name}"
            if real_name:
                expected += f" | {real_name}"

            valid_format = (
                len(parts) == (4 if real_name else 3)
                and parts[0] == prefix
                and parts[1].upper() == "ST"
                and parts[2] == game_name
                and (not real_name or parts[3] == real_name)
            )
            if len(expected) > 32:
                nick_issues.append(f"• {member.mention} — ник длиннее лимита Discord (32): {expected}")
            elif not valid_format:
                try:
                    await member.edit(nick=expected, reason="Majestic Sync: синхронизация игрового имени, ранга и сохранение реального имени")
                    nick_changes.append(f"• {member.mention} — ник установлен: {expected}")
                except (discord.Forbidden, discord.HTTPException) as exc:
                    nick_issues.append(f"• {member.mention} — не удалось изменить ник: {type(exc).__name__}: {exc}")

    api_complete = bool(items) and (total is None or int(total) <= len(items))
    if api_complete:
        for member in members.values():
            if member.bot or member.id in matched_member_ids or member.id in protected_member_ids:
                continue
            held_roles = [role for role in member.roles if role.id in managed_role_ids]
            if not held_roles:
                continue
            removable = [role for role in held_roles if bot_top is not None and role < bot_top]
            blocked = [role for role in held_roles if role not in removable]
            try:
                if removable:
                    await member.remove_roles(*removable, reason="Majestic Sync: нет подтверждённой связи с актуальным составом State")
                    cleaned_members.append(f"• {member.mention} — сняты роли: " + ", ".join(r.name for r in removable))
                if blocked:
                    role_issues.append(f"• {member.mention} — не удалось снять роли выше/на уровне бота: " + ", ".join(r.name for r in blocked))
                if removable and not blocked:
                    try:
                        await member.edit(nick=member.name, reason="Majestic Sync: участник не найден в актуальном составе State")
                        nick_changes.append(f"• {member.mention} — ник сброшен до Discord username: {member.name}")
                    except (discord.Forbidden, discord.HTTPException) as exc:
                        nick_issues.append(f"• {member.mention} — не удалось сбросить ник: {type(exc).__name__}: {exc}")
            except (discord.Forbidden, discord.HTTPException) as exc:
                role_issues.append(f"• {member.mention} — не удалось снять роли: {type(exc).__name__}: {exc}")
    else:
        skipped.append("Очистка участников без связи пропущена: API вернул пустой или неполный список, чтобы случайно не снять роли со всех.")


    sections = [
        ("Сводка", [
            f"Участников API: {len(items)} из {total}",
            f"Время проверки: {datetime.now().astimezone().strftime('%d.%m.%Y %H:%M')}",
            (f"Источник: офлайн-кэш от {cache_time}" if use_cache else "Источник: актуальный список с сайта Majestic"),
        ]),
        (f"Несовпадения ролей · {len(role_issues)}", role_issues),
        (f"Несовпадения ников · {len(nick_issues)}", nick_issues),
        (f"Без связи с Discord · {len(unmatched)}", unmatched),
        (f"Возможные совпадения · {len(suggestions)} (требуют подтверждения)", suggestions),
        (f"Изменения ролей · {len(role_changes)}", role_changes),
        (f"Изменения ников · {len(nick_changes)}", nick_changes),
        (f"Очищены участники без связи · {len(cleaned_members)}", cleaned_members),
        (f"Пропущено · {len(skipped)}", skipped),
    ]
    try:
        channel = await _report_channel(bot)
        await _send_report(channel, "Majestic Sync — State" + (" · ОФЛАЙН" if use_cache else ""), sections)
    except (discord.HTTPException, discord.Forbidden, discord.NotFound):
        logger.exception("Не удалось отправить отчёт Majestic Sync в канал")
        return "Проверка завершена, но отчёт не удалось отправить в канал 1410955560400060467."
    _state["last_success"] = datetime.now(timezone.utc).isoformat()
    await save()
    return f"Офлайн-проверка завершена по кэшу от {cache_time}. Отчёт отправлен в канал {REPORT_CHANNEL_ID}." if use_cache else f"Проверка завершена. Отчёт отправлен в канал {REPORT_CHANNEL_ID}: роли {len(role_issues)}, ники {len(nick_issues)}, без связи {len(unmatched)}, предположения {len(suggestions)}."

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
