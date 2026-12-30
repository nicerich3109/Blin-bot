# -*- coding: utf-8 -*-
"""
Общие вспомогательные функции: работа с ролями/каналами по серверу,
парсинг даты/времени отпуска, безопасное получение участника гильдии,
персистентные сообщения.
"""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

import discord

import config
from logger_setup import logger

SERVER_NAMES = {"CM": "Crime", "ST": "State"}

RECRUIT_ROLES = {
    "CM": (config.RECRUIT_CM, config.CHIEF_RECRUIT_CM),
    "ST": (config.RECRUIT_ST, config.CHIEF_RECRUIT_ST),
}
TICKET_CATEGORIES = {"CM": config.TICKET_CATEGORY_CM, "ST": config.TICKET_CATEGORY_ST}
TICKET_ARCHIVE_CATEGORIES = {
    "CM": config.TICKET_ARCHIVE_CATEGORY_CM,
    "ST": config.TICKET_ARCHIVE_CATEGORY_ST,
}
LOGS_CHANNELS = {"CM": config.LOGS_CHANNEL_CM, "ST": config.LOGS_CHANNEL_ST}
NEW_MEMBER_ROLES = {"CM": config.NEW_MEMBER_CM, "ST": config.NEW_MEMBER_ST}
JOIN_SERVER_ROLES = {"CM": config.JOIN_SERVER_ROLE_CM, "ST": config.JOIN_SERVER_ROLE_ST}
VACATION_CHANNELS = {"CM": config.VACATION_CHANNEL_CM, "ST": config.VACATION_CHANNEL_ST}
VACATION_ROLES = {"CM": config.VACATION_ROLE_CM, "ST": config.VACATION_ROLE_ST}
OBZVON_ROLES = {"CM": config.OBZVON_ROLE_CM, "ST": config.OBZVON_ROLE_ST}
OBZVON_CHANNELS = {"CM": config.OBZVON_CHANNELS_CM, "ST": config.OBZVON_CHANNELS_ST}


def parse_discord_id(raw: str):
    """Достаёт числовой ID из упоминания <@id>, <@!id> или просто из текста."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def parse_vacation_date(raw: str):
    """Парсит дату вида 31.10.26 или 31.10.2026."""
    raw = raw.strip()
    for fmt in ("%d.%m.%y", "%d.%m.%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):(00|10|20|30|40|50)$")


def vacation_timezone() -> ZoneInfo:
    """Часовой пояс для дат/времени отпуска (см. config.VACATION_TIMEZONE)."""
    return ZoneInfo(config.VACATION_TIMEZONE)


def now() -> datetime:
    """Текущее время в часовом поясе отпусков."""
    return datetime.now(vacation_timezone())


def combine_vacation_datetime(until_date, until_time) -> datetime:
    """Собирает aware datetime окончания отпуска в локальной зоне."""
    return datetime.combine(until_date, until_time, tzinfo=vacation_timezone())


def parse_stored_datetime(iso_value: str) -> datetime:
    """
    Разбирает until_datetime из хранилища. Старые записи без tzinfo
    считаются указанными в VACATION_TIMEZONE.
    """
    dt = datetime.fromisoformat(iso_value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=vacation_timezone())
    return dt



def parse_ten_minute_time(raw: str):
    """
    Парсит время вида "0:00", "0:10", "10:00", "10:30" — часы:минуты,
    минуты обязательно кратны 10. Возвращает datetime.time или None,
    если формат неверный / минуты не кратны 10.
    """
    raw = raw.strip()
    match = _TIME_RE.match(raw)
    if not match:
        return None
    return datetime.strptime(raw, "%H:%M").time()


# --------------------------------- ПРАВА ---------------------------------

def is_recruiter(member: discord.Member, server: str) -> bool:
    """Проверяет право рассматривать заявки на вступление/друга."""
    if member.guild_permissions.administrator:
        return True

    recruit_id, chief_id = RECRUIT_ROLES[server]
    member_role_ids = {role.id for role in member.roles}
    if recruit_id in member_role_ids or chief_id in member_role_ids:
        return True

    # Старшие ранги могут рассматривать заявки обоих направлений.
    # Проверяем названия ролей, чтобы поддержать отдельные роли State/Crime
    # и не зависеть от различий в их ID и декоративных эмодзи.
    elevated_role_markers = (
        "high",
        "dep chief recrut",
        "chief recrut",
        "dep.owner",
        "dep owner",
    )
    for role in member.roles:
        role_name = role.name.casefold().replace("ё", "е")
        normalized_name = " ".join(role_name.split())
        if any(marker in normalized_name for marker in elevated_role_markers):
            return True

    return False


def is_vacation_staff(member: discord.Member) -> bool:
    if member.guild_permissions.administrator:
        return True
    member_role_ids = {r.id for r in member.roles}
    return any(rid in member_role_ids for rid in config.VACATION_STAFF_ROLES)


# ------------------------------- УЧАСТНИКИ --------------------------------

async def get_member_safe(guild: discord.Guild, user_id):
    """
    Возвращает discord.Member по ID, сначала из кэша, а если там его нет —
    запрашивает через API.
    """
    if not user_id:
        return None
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except discord.NotFound:
        logger.warning("Участник с ID %s не найден на сервере %s", user_id, guild.id)
        return None
    except discord.HTTPException:
        logger.exception("Ошибка при запросе участника %s на сервере %s", user_id, guild.id)
        return None


# --------------------------- ПЕРСИСТЕНТНЫЕ СООБЩЕНИЯ -----------------------

async def ensure_persistent_message(channel: discord.TextChannel, data: dict,
                                     store_key: str, embeds: list,
                                     view: discord.ui.View = None):
    """
    Отправляет сообщение один раз и хранит его ID в data. При повторном
    вызове (например, при рестарте бота) редактирует уже существующее
    сообщение вместо создания дубликата.
    """
    stored_id = data["persistent_messages"].get(store_key)
    message = None

    if stored_id:
        try:
            message = await channel.fetch_message(stored_id)
        except (discord.NotFound, discord.Forbidden):
            message = None

    if message is None:
        bot_user_id = channel.guild.me.id
        async for msg in channel.history(limit=50):
            if msg.author.id == bot_user_id:
                message = msg
                break

    if message is not None:
        try:
            await message.edit(embeds=embeds, view=view)
            data["persistent_messages"][store_key] = message.id
            return message
        except (discord.NotFound, discord.Forbidden):
            message = None

    message = await channel.send(embeds=embeds, view=view)
    data["persistent_messages"][store_key] = message.id
    return message
