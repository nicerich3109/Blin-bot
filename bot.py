# -*- coding: utf-8 -*-
"""
Точка входа. Собирает все модули воедино: регистрирует персистентные
кнопки, слэш-команды, публикует/обновляет информационные сообщения и
восстанавливает таймеры окончания отпусков.
"""

import asyncio
import discord
from discord.ext import commands

import config
import storage
import utils
from logger_setup import logger
from ui_decision import RequestDecisionView
from applications import JoinInfoView
from vacations import (
    VacationInfoView,
    refresh_vacation_message,
    check_and_expire_vacations,
    restore_vacation_schedules,
)
from commands import register_commands
from roles_data import save_roles
from consent_view import StandaloneConsentView
from reaction_roles import publish_reaction_role_messages, handle_reaction_add, handle_reaction_remove
from decisions import restore_join_ticket_cleanup
from role_nickname_sync import handle_audit_entry, startup_check
from recruit_guard import handle_role_audit_entry, set_owner_protection_enabled

OWNER_ID = 769583564030738464
_owner_protection_prompt_lock = asyncio.Lock()

intents = discord.Intents.default()
intents.members = True
intents.guilds = True
intents.moderation = True
intents.message_content = True
intents.reactions = True


class BlinBot(commands.Bot):
    async def setup_hook(self):
        self.add_view(JoinInfoView())
        self.add_view(StandaloneConsentView())
        self.add_view(VacationInfoView("CM"))
        self.add_view(VacationInfoView("ST"))

        for number, app in storage.DATA["applications"].items():
            if app.get("status") == "pending":
                self.add_view(RequestDecisionView("friend" if app.get("type") == "friend" else "join", number))

        for vac_id, vac in storage.DATA["vacations"].items():
            if vac.get("status") == "pending":
                self.add_view(RequestDecisionView("vacation", vac_id))

        register_commands(self)

        if config.GUILD_ID:
            guild_obj = discord.Object(id=config.GUILD_ID)

            # Регистрируем команды только на рабочем сервере.
            # Ранее команды одновременно оставались глобальными, из-за чего
            # Discord мог показывать два одинаковых экземпляра команды.
            self.tree.copy_global_to(guild=guild_obj)
            self.tree.clear_commands(guild=None)
            await self.tree.sync()
            await self.tree.sync(guild=guild_obj)
        else:
            await self.tree.sync()


bot = BlinBot(command_prefix="!", intents=intents)


# Сообщения, связанные с личной командой, удаляются через минуту.
COMMAND_CLEANUP_DELAY = 60


def _schedule_command_cleanup(*messages):
    async def cleanup():
        await asyncio.sleep(COMMAND_CLEANUP_DELAY)
        for item in messages:
            if item is None:
                continue
            try:
                await item.delete()
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass

    asyncio.create_task(cleanup())


async def _clear_owner_bot_dms(channel):
    """Удаляет историю сообщений бота в ЛС владельца, кроме журнала нарушений."""
    from recruit_guard import is_owner_incident_message

    deleted = 0
    async for item in channel.history(limit=None):
        if item.author.id != (bot.user.id if bot.user else 0):
            continue
        if is_owner_incident_message(item.id):
            continue
        try:
            await item.delete()
            deleted += 1
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            continue
    return deleted


@bot.listen("on_message")
async def owner_text_commands(message: discord.Message):
    """Личные текстовые команды доступны только владельцу."""
    if message.author.bot or message.author.id != OWNER_ID:
        return
    if not isinstance(message.channel, discord.DMChannel):
        return

    content = message.content.strip().lower()
    if not content.startswith("!"):
        return

    related = [message]

    async def reply(text):
        response = await message.reply(text, mention_author=False)
        related.append(response)
        return response

    if content == "!help":
        await reply(
            "**Личные команды Blin**\n"
            "!protection — включить или выключить защиту от обхода заявок. "
            "После команды бот попросит ответить true или false.\n"
            "!clear — очистить личные сообщения от бота, кроме журнала нарушений.\n"
            "!help — показать этот список команд."
        )
    elif content == "!clear":
        deleted = await _clear_owner_bot_dms(message.channel)
        await reply(
            f"История личных сообщений от бота очищена. Журнал нарушений сохранён. "
            f"Удалено сообщений: {deleted}.\n"
            "Это подтверждение и команда будут удалены через 60 секунд."
        )
    elif content == "!protection":
        async with _owner_protection_prompt_lock:
            prompt = await reply(
                "Включить защиту от выдачи ролей в обход одобренной заявки для твоего аккаунта? "
                "Ответь true или false в течение 60 секунд."
            )

            def check(reply_message: discord.Message):
                return (
                    reply_message.author.id == OWNER_ID
                    and reply_message.channel.id == message.channel.id
                    and not reply_message.author.bot
                )

            try:
                answer = await bot.wait_for("message", check=check, timeout=60)
                related.append(answer)
            except asyncio.TimeoutError:
                await reply("Время ожидания истекло. Запусти !protection ещё раз.")
            else:
                value = answer.content.strip().lower()
                if value not in ("true", "false"):
                    await reply("Нужно написать только true или false. Запусти !protection ещё раз.")
                else:
                    enabled = value == "true"
                    set_owner_protection_enabled(enabled)
                    if enabled:
                        result = (
                            "Защита включена для твоего аккаунта. "
                            "При выдаче контролируемых ролей без одобренной заявки они будут сниматься."
                        )
                    else:
                        result = "Защита выключена для твоего аккаунта. Для тебя снова действует исключение."
                    await reply(result)
    else:
        await reply("Неизвестная команда. Напиши !help, чтобы посмотреть список команд.")

    _schedule_command_cleanup(*related)


@bot.event
async def on_ready():
    logger.info("Бот запущен как %s (ID: %s)", bot.user, bot.user.id)
    if not getattr(bot, "_nickname_startup_checked", False):
        bot._nickname_startup_checked = True
        await startup_check(bot)
    for guild in bot.guilds:
        try:
            await restore_join_ticket_cleanup(guild)
        except Exception:
            logger.exception("Не удалось восстановить таймеры удаления заявок в гильдии %s", guild.id)

    try:
        save_roles(bot.guilds)
    except Exception:
        logger.exception("Не удалось сохранить сведения о ролях")

    # Каналы из config.py принадлежат конкретному серверу. Не пытаемся
    # искать их через fetch_channel() в других гильдиях: это приводит к
    # InvalidData: Guild ID resolved to a different guild.
    configured_channel_ids = {
        config.RECRUIT_INFO_CHANNEL,
        config.VACATION_CHANNEL_CM,
        config.VACATION_CHANNEL_ST,
    }

    for guild in bot.guilds:
        if not any(guild.get_channel(channel_id) is not None for channel_id in configured_channel_ids):
            continue

        logger.info("Инициализация сообщений Blin в гильдии %s (%s)", guild.name, guild.id)
        try:
            await publish_reaction_role_messages(guild)
        except Exception:
            logger.exception("Ошибка публикации дополнительных панелей в гильдии %s", guild.id)

        # Каждый тип сообщения обрабатываем независимо. Ошибка одного
        # сообщения не должна останавливать публикацию/обновление остальных.
        recruit_channel = guild.get_channel(config.RECRUIT_INFO_CHANNEL)
        if recruit_channel is not None:
            try:
                embed = discord.Embed(
                    title="Вступление в семью",
                    description=config.RECRUIT_INFO_TEXT,
                    color=discord.Color.blurple(),
                )
                await utils.ensure_persistent_message(
                    recruit_channel, storage.DATA, "recruit_info", [embed], JoinInfoView()
                )
                await storage.persist()
                logger.info("Сообщение заявок на вступление опубликовано/обновлено: %s", recruit_channel.id)
            except (discord.HTTPException, discord.Forbidden, discord.NotFound) as exc:
                logger.exception("Не удалось опубликовать/обновить сообщение заявок: %s", exc)
        else:
            logger.error("Канал заявок на вступление (ID %s) не найден в гильдии %s", config.RECRUIT_INFO_CHANNEL, guild.id)

        for server in ("CM", "ST"):
            vacation_channel_id = utils.VACATION_CHANNELS[server]
            vacation_channel = guild.get_channel(vacation_channel_id)
            if vacation_channel is None:
                logger.info(
                    "Канал отпуска %s (ID %s) не найден в гильдии %s — пропускаю",
                    server, vacation_channel_id, guild.id
                )
                continue

            try:
                await refresh_vacation_message(guild, server)
                logger.info(
                    "Сообщение отпуска %s опубликовано/обновлено: %s",
                    server, vacation_channel_id
                )
            except (discord.HTTPException, discord.Forbidden, discord.NotFound, discord.InvalidData):
                logger.exception("Не удалось опубликовать/обновить сообщение отпуска для %s", server)

        try:
            changed = await check_and_expire_vacations(guild)
            for server in changed:
                try:
                    await refresh_vacation_message(guild, server)
                except (discord.HTTPException, discord.Forbidden, discord.NotFound, discord.InvalidData):
                    logger.exception("Не удалось обновить список отпускников для %s", server)
            await restore_vacation_schedules(guild)
        except Exception:
            logger.exception("Ошибка при инициализации таймеров отпусков на сервере %s", guild.id)


@bot.event
async def on_raw_reaction_add(payload):
    try:
        await handle_reaction_add(payload)
    except Exception:
        logger.exception("Ошибка обработки добавления реакции")

@bot.event
async def on_raw_reaction_remove(payload):
    try:
        await handle_reaction_remove(payload)
    except Exception:
        logger.exception("Ошибка обработки удаления реакции")


@bot.event
async def on_audit_log_entry_create(entry):
    try:
        await handle_role_audit_entry(bot, entry)
        await handle_audit_entry(entry)
    except Exception:
        logger.exception("Ошибка синхронизации ника/ролей по журналу аудита")


def main():
    if not config.TOKEN or config.TOKEN == "ВСТАВЬТЕ_ТОКЕН_СЮДА":
        raise SystemExit(
            "Не задан токен бота. Установите переменную окружения DISCORD_TOKEN "
            "или впишите токен в config.py."
        )
    bot.run(config.TOKEN)


if __name__ == "__main__":
    main()
