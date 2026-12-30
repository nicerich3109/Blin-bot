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
import majestic_sync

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
        # Восстанавливаем незавершённые проверки старших статических ID.
        for review_id, review in majestic_sync._state.get("pending_reviews", {}).items():
            message_id = review.get("message_id")
            if message_id:
                self.add_view(majestic_sync.MajesticReviewView(review_id), message_id=int(message_id))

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


bot = BlinBot(command_prefix="!", intents=intents, help_command=None)


# Сообщения команд удаляются без отдельного уведомления.
DM_COMMAND_CLEANUP_DELAY = 60
GUILD_COMMAND_CLEANUP_DELAY = 5


def _schedule_command_cleanup(messages, delay):
    async def cleanup():
        await asyncio.sleep(delay)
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
    """Текстовые команды доступны только владельцу — в ЛС и на сервере."""
    if message.author.bot or message.author.id != OWNER_ID:
        return
    if not isinstance(message.channel, (discord.DMChannel, discord.TextChannel, discord.Thread)):
        return

    content = message.content.strip().lower()
    if not content.startswith("!"):
        return

    is_guild_command = message.guild is not None
    cleanup_delay = GUILD_COMMAND_CLEANUP_DELAY if is_guild_command else DM_COMMAND_CLEANUP_DELAY
    related = [message]

    async def reply(text):
        response = await message.reply(text, mention_author=False)
        related.append(response)
        return response

    def owner_reply_check(candidate: discord.Message):
        return (
            candidate.author.id == OWNER_ID
            and candidate.channel.id == message.channel.id
            and not candidate.author.bot
        )

    async def ask(prompt_text):
        await reply(prompt_text)
        try:
            answer = await bot.wait_for("message", check=owner_reply_check, timeout=60)
        except asyncio.TimeoutError:
            await reply("Время ожидания истекло. Запусти команду ещё раз.")
            return None
        related.append(answer)
        return answer

    if content == "!help":
        await reply(
            "**Личные команды Blin**\n"
            "!protection — включить или выключить защиту от обхода заявок; ответить true/false.\n"
            "!message — отправить сообщение в указанный канал; далее бот запросит ID канала и текст.\n"
            "!clear — очистить личные сообщения от бота, кроме журнала нарушений (только в ЛС).\n"
            "!members — показать участников с рангами New/Main/Legit/Authority без одобренной заявки.\n"
            "!sync — включить/выключить сверку Majestic State; ответить true/false.\n"
            "!sync_add — вручную связать Discord-аккаунты со статиком.\n"
            "!sync_cache — проверка по сохранённому списку Majestic без запроса к сайту.\\n"
            "!sync_online — принудительная онлайн-проверка Majestic с сайта; таймер следующей автоматической проверки сбрасывается.\\n"
            "!help — показать этот список команд."
        )
    elif content == "!sync":
        answer = await ask("Majestic Sync сейчас " + ("включена" if majestic_sync.enabled() else "выключена") + ". Напиши true или false.")
        if answer is not None:
            value = answer.content.strip().lower()
            if value not in ("true", "false"):
                await reply("Нужно написать только true или false. Запусти !sync ещё раз.")
            else:
                await majestic_sync.set_enabled(value == "true")
                if value == "true":
                    await reply("Majestic Sync включена. Запускаю первую проверку сейчас; далее — раз в 6 часов. Отчёт придёт в ЛС.")
                    result = await majestic_sync.run_sync(bot)
                    await reply(result)
                else:
                    await reply("Majestic Sync выключена. Автоматические проверки остановлены.")
    elif content == "!sync_cache":
        await reply("Запускаю офлайн-проверку по последнему сохранённому списку Majestic. Запросов к сайту не будет; роли и ники в Discord будут сверены как обычно.")
        result = await majestic_sync.run_sync(bot, use_cache=True)
        await reply(result)
    elif content == "!sync_online":
        await reply("Запускаю принудительную онлайн-проверку: получу свежий список с Majestic. Таймер автоматической проверки будет сброшен, чтобы следующая плановая проверка не запускалась сразу после этой.")
        result = await majestic_sync.run_sync(bot, use_cache=False)
        await reply(result)
    elif content == "!sync_add":
        answer = await ask("Отправь список, по одной записи на строку, в формате @user #static. Одному Discord-аккаунту можно указать несколько статиков, повторив его упоминание в следующих строках. Например: @user #12345\\n@user #67890\\n@user2 #11111.")
        if answer is not None:
            pairs = []
            errors = []
            for line_number, line in enumerate(answer.content.splitlines(), 1):
                match = __import__("re").search(r"<@!?(\d+)>\s+#?(\d+)", line.strip())
                if not match:
                    errors.append(f"строка {line_number}: неверный формат")
                    continue
                pairs.append((int(match.group(1)), int(match.group(2))))
            if not pairs or errors:
                await reply("Ничего не сохранено. " + ("; ".join(errors) if errors else "Не найдено записей в формате @user #static."))
            else:
                try:
                    majestic_sync.add_manual_links(pairs)
                    await majestic_sync.persist_manual_links()
                    await reply(f"Сохранено связей: {len(pairs)}. Они будут использоваться при следующей проверке State.")
                except ValueError as exc:
                    await reply(f"Не удалось сохранить список: {exc}")
    elif content == "!clear":
        if is_guild_command:
            await reply("Команда !clear доступна только в личных сообщениях с ботом.")
        else:
            deleted = await _clear_owner_bot_dms(message.channel)
            await reply(
                f"История личных сообщений от бота очищена. Журнал нарушений сохранён. "
                f"Удалено сообщений: {deleted}."
            )
    elif content == "!protection":
        async with _owner_protection_prompt_lock:
            answer = await ask(
                "Включить защиту от выдачи ролей в обход одобренной заявки для твоего аккаунта? "
                "Ответь true или false в течение 60 секунд."
            )
            if answer is not None:
                value = answer.content.strip().lower()
                if value not in ("true", "false"):
                    await reply("Нужно написать только true или false. Запусти !protection ещё раз.")
                else:
                    enabled = value == "true"
                    set_owner_protection_enabled(enabled)
                    result = (
                        "Защита включена для твоего аккаунта."
                        if enabled else
                        "Защита выключена для твоего аккаунта. Для тебя снова действует исключение."
                    )
                    await reply(result)
    elif content == "!members":
        guild = message.guild
        if guild is None:
            guild = bot.get_guild(config.GUILD_ID) if config.GUILD_ID else None
        if guild is None:
            await reply("Не удалось найти рабочий сервер.")
        else:
            role_groups = {
                "ST": [
                    ("New", 1525147604227198976),
                    ("Main", 1525147528700494055),
                    ("Legit", 1544281442266259506),
                    ("Authority", 1579565206315475157),
                ],
                "CM": [
                    ("New", 1372267300366979228),
                    ("Main", 1372267300366979225),
                    ("Legit", 1544285439869976669),
                    ("Authority", 1579565541495017542),
                ],
            }
            missing = {"ST": [], "CM": []}
            try:
                async for member in guild.fetch_members(limit=None):
                    if member.bot:
                        continue
                    member_role_ids = {role.id for role in member.roles}
                    for server, groups in role_groups.items():
                        for rank_name, role_id in groups:
                            if role_id not in member_role_ids:
                                continue
                            has_accepted = any(
                                int(app.get("applicant_id", 0) or 0) == member.id
                                and app.get("type") != "friend"
                                and app.get("server") == server
                                and app.get("status") == "accepted"
                                for app in storage.DATA.get("applications", {}).values()
                            )
                            # Ручные привязки Majestic учитываются как подтверждённая связь State.
                            if server == "ST" and majestic_sync.has_manual_link(member.id):
                                has_accepted = True
                            if not has_accepted:
                                missing[server].append(
                                    f"• {member.mention} — {rank_name} (ID: {member.id})"
                                )
            except (discord.Forbidden, discord.HTTPException):
                await reply(
                    "Не удалось получить полный список участников. "
                    "Проверь, что у бота включён Server Members Intent и есть доступ к участникам."
                )
            else:
                sections = []
                for server, title in (("ST", "State"), ("CM", "Crime")):
                    lines = [f"**{title} — без одобренной заявки: {len(missing[server])}**"]
                    lines.extend(missing[server] or ["Нарушителей не найдено."])
                    sections.append("\\n".join(lines))
                output = "\\n\\n".join(sections)
                chunks = []
                current = ""
                for line in output.split("\\n"):
                    candidate = f"{current}\\n{line}" if current else line
                    if len(candidate) > 1800:
                        chunks.append(current)
                        current = line
                    else:
                        current = candidate
                if current:
                    chunks.append(current)
                for index, chunk in enumerate(chunks):
                    if index == 0:
                        await reply(chunk)
                    else:
                        response = await message.channel.send(chunk)
                        related.append(response)
    elif content == "!message":
        channel_answer = await ask("**Этап 2/3.** Отправь ID канала, в который нужно отправить сообщение.")
        if channel_answer is not None:
            raw_channel_id = channel_answer.content.strip()
            if not raw_channel_id.isdigit():
                await reply("ID канала должен состоять только из цифр. Сообщение не отправлено.")
            else:
                target_channel = bot.get_channel(int(raw_channel_id))
                if target_channel is None:
                    try:
                        target_channel = await bot.fetch_channel(int(raw_channel_id))
                    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                        target_channel = None

                if target_channel is None or not hasattr(target_channel, "send"):
                    await reply("Не удалось найти доступный для отправки канал. Сообщение не отправлено.")
                else:
                    text_answer = await ask(
                        "**Этап 3/3.** Напиши текст сообщения в течение 60 секунд. "
                        "Если отправишь `stop`, сообщение не будет отправлено."
                    )
                    if text_answer is not None:
                        outgoing_text = text_answer.content.strip()
                        if outgoing_text.lower() == "stop":
                            await reply("Отправка отменена.")
                        elif not outgoing_text:
                            await reply("Пустое сообщение не отправлено.")
                        else:
                            try:
                                await target_channel.send(outgoing_text)
                                await reply("Сообщение успешно отправлено.")
                            except (discord.Forbidden, discord.HTTPException):
                                await reply("Не удалось отправить сообщение: проверь права бота в целевом канале.")
    else:
        await reply("Неизвестная команда. Напиши !help, чтобы посмотреть список команд.")

    _schedule_command_cleanup(related, cleanup_delay)


@bot.event
async def on_ready():
    logger.info("Бот запущен как %s (ID: %s)", bot.user, bot.user.id)
    if not getattr(bot, "_majestic_sync_task_started", False):
        bot._majestic_sync_task_started = True
        asyncio.create_task(majestic_sync.background_loop(bot))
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
