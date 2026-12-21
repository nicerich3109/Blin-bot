# -*- coding: utf-8 -*-
"""
Слэш-команды /принять, /отклонить и /вынесение_из_отпуска.

По ТЗ v1.1 (п. 5.1) команды /принять и /отклонить должны работать
одинаково и для заявок на вступление, и для заявок на отпуск — тип
заявки определяется автоматически по номеру (find_kind), а вся логика
решения общая (decisions.decide_request), как и у кнопок в
ui_decision.py.

П. 2.2 ТЗ v1.1.2: /вынесение_из_отпуска принудительно выносит участника
из отпуска раньше срока (сама логика — в vacations.force_remove_vacation).
Параметр "участник" имеет тип discord.Member, поэтому Discord сам не даёт
выбрать несуществующего человека или того, кого нет на сервере (п. 2.1).
"""

import discord
from discord import app_commands
from discord.ext import commands

import decisions
import storage
import consent_storage
from consent_view import CONSENT_TEXT, StandaloneConsentView
import vacations
import config
import utils
import restore_applications


async def _autocomplete_number(interaction: discord.Interaction, current: str):
    current = (current or "").upper()
    choices = []

    for number, app in storage.DATA["applications"].items():
        if app["status"] == "pending" and current in number:
            choices.append(app_commands.Choice(name=f"{number} ({'Друг' if app.get('type') == 'friend' else 'вступление'})", value=number))

    for vac_id, vac in storage.DATA["vacations"].items():
        if vac["status"] == "pending" and current in vac_id:
            choices.append(app_commands.Choice(name=f"{vac_id} (отпуск)", value=vac_id))
    for contract_id, item in storage.DATA["contracts"].items():
        if item["status"] == "pending" and current in contract_id:
            choices.append(app_commands.Choice(name=f"{contract_id} (выплата)", value=contract_id))

    return choices[:25]


def register_commands(bot: commands.Bot):
    @bot.tree.command(name="опубликовать_согласие", description="Опубликовать сообщение с согласием на уведомления")
    @app_commands.default_permissions(administrator=True)
    async def cmd_publish_consent(interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("Команда доступна только на сервере.", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("У вас нет прав администратора.", ephemeral=True)
            return

        embed = discord.Embed(
            title="Согласие на системные уведомления Blin",
            description=CONSENT_TEXT,
            color=discord.Color.blurple(),
        )
        await interaction.channel.send(embed=embed, view=StandaloneConsentView())
        await interaction.response.send_message(
            "✅ Сообщение с согласием опубликовано в этом канале.",
            ephemeral=True,
        )

    @bot.tree.command(name="информация_о_человеке", description="Показать сохранённую информацию по заявкам пользователя")
    @app_commands.describe(участник="Пользователь, информацию о котором нужно показать")
    async def cmd_person_info(interaction: discord.Interaction, участник: discord.Member):
        if interaction.guild is None:
            await interaction.response.send_message("Команда доступна только на сервере.", ephemeral=True)
            return
        if not consent_storage.has_consent(interaction.user.id):
            await interaction.response.send_message(
                "❌ Сначала дайте согласие на системные уведомления бота. После этого функции бота станут доступны.",
                ephemeral=True,
            )
            return

        applications = [
            (number, app) for number, app in storage.DATA["applications"].items()
            if int(app.get("applicant_id", 0)) == участник.id
        ]
        if not applications:
            await interaction.response.send_message(
                f"❌ Сохранённых заявок пользователя {участник.mention} не найдено.",
                ephemeral=True,
            )
            return

        allowed = []
        for number, app in applications:
            server = app.get("server")
            if interaction.user.guild_permissions.administrator or (
                server in utils.SERVER_NAMES and utils.is_recruiter(interaction.user, server)
            ):
                allowed.append((number, app))

        if not allowed:
            await interaction.response.send_message(
                "❌ У вас нет прав просматривать заявки этого пользователя.",
                ephemeral=True,
            )
            return

        embeds = []
        for number, app in allowed[-10:]:
            server = app.get("server", "—")
            embed = discord.Embed(title=f"Заявка {number}", color=discord.Color.gold())
            embed.add_field(name="Никнейм", value=str(app.get("nickname", "—")), inline=False)
            embed.add_field(name="Статик #", value=str(app.get("static", "—")), inline=True)
            embed.add_field(name="OOC возраст", value=str(app.get("ooc_age", "—")), inline=True)
            embed.add_field(name="OOC имя", value=str(app.get("ooc_name", "—")), inline=True)
            embed.add_field(name="Сервер", value=utils.SERVER_NAMES.get(server, server), inline=True)
            embed.add_field(name="В каких семьях были", value=str(app.get("previous_families", "—")), inline=False)
            embed.set_footer(text=f"Discord: {участник} ({участник.id})")
            embeds.append(embed)

        await interaction.response.send_message(embeds=embeds, ephemeral=True)

    @bot.tree.command(name="принять", description="Принять заявку (на вступление или отпуск)")
    @app_commands.describe(номер="Номер заявки, например CM-001 или CM-VAC-001")
    @app_commands.autocomplete(номер=_autocomplete_number)
    async def cmd_accept(interaction: discord.Interaction, номер: str):
        if interaction.guild is None:
            await interaction.response.send_message("Команда доступна только на сервере.", ephemeral=True)
            return
        if not consent_storage.has_consent(interaction.user.id):
            await interaction.response.send_message("❌ Сначала дайте согласие на системные уведомления бота. После этого функции бота станут доступны.", ephemeral=True)
            return
        kind, key = decisions.find_kind(номер)
        if kind is None:
            await interaction.response.send_message(f"Заявка `{номер}` не найдена.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, message = await decisions.decide_request(interaction.guild, interaction.user, kind, key, True)
        await interaction.followup.send(message, ephemeral=True)

    @bot.tree.command(name="отклонить", description="Отклонить заявку (на вступление или отпуск)")
    @app_commands.describe(номер="Номер заявки, например CM-001 или CM-VAC-001", причина="Причина отказа")
    @app_commands.autocomplete(номер=_autocomplete_number)
    async def cmd_decline(interaction: discord.Interaction, номер: str, причина: str):
        if interaction.guild is None:
            await interaction.response.send_message("Команда доступна только на сервере.", ephemeral=True)
            return
        if not consent_storage.has_consent(interaction.user.id):
            await interaction.response.send_message("❌ Сначала дайте согласие на системные уведомления бота. После этого функции бота станут доступны.", ephemeral=True)
            return
        kind, key = decisions.find_kind(номер)
        if kind is None:
            await interaction.response.send_message(f"Заявка `{номер}` не найдена.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, message = await decisions.decide_request(
            interaction.guild, interaction.user, kind, key, False, reason=причина
        )
        await interaction.followup.send(message, ephemeral=True)

    @bot.tree.command(
        name="вынесение_из_отпуска",
        description="Принудительно вынести участника из отпуска раньше срока",
    )
    @app_commands.describe(
        участник="Кого вынести из отпуска (тег/выбор участника сервера)",
        причина="Причина принудительного выноса",
    )
    async def cmd_force_remove_vacation(
        interaction: discord.Interaction, участник: discord.Member, причина: str
    ):
        if interaction.guild is None:
            await interaction.response.send_message("Команда доступна только на сервере.", ephemeral=True)
            return
        if not consent_storage.has_consent(interaction.user.id):
            await interaction.response.send_message("❌ Сначала дайте согласие на системные уведомления бота. После этого функции бота станут доступны.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, message = await vacations.force_remove_vacation(
            interaction.guild, interaction.user, участник, причина
        )
        await interaction.followup.send(message, ephemeral=True)


    from role_nickname_sync import (
        set_auto_check_enabled, get_auto_check_enabled, add_exemption,
        remove_exemption, scan_members, scan_role_members, scan_all_members,
        is_exempt,
    )

    def _nickname_admin(interaction: discord.Interaction) -> bool:
        return interaction.user.id == 769583564030738464 or interaction.user.guild_permissions.administrator

    @bot.tree.command(name="ник_автопроверка", description="Включить или выключить проверку никнеймов после запуска")
    @app_commands.describe(состояние="Включить или выключить автопроверку")
    @app_commands.choices(состояние=[
        app_commands.Choice(name="Включить", value="on"),
        app_commands.Choice(name="Выключить", value="off"),
    ])
    async def cmd_nickname_autocheck(interaction: discord.Interaction, состояние: str):
        if interaction.guild is None or interaction.user.id != 769583564030738464:
            await interaction.response.send_message("❌ Эта команда доступна только владельцу настройки автоматизации никнеймов.", ephemeral=True)
            return
        enabled = состояние == "on"
        set_auto_check_enabled(enabled)
        await interaction.response.send_message(
            f"✅ Проверка никнеймов после запуска {'включена' if enabled else 'выключена'}.",
            ephemeral=True,
        )

    @bot.tree.command(name="ник_проверить", description="Проверить и исправить никнеймы участников")
    @app_commands.describe(
        режим="Кого проверять",
        цели="ID/упоминания через запятую для списка участников или ID ролей через запятую для списка ролей",
    )
    @app_commands.choices(режим=[
        app_commands.Choice(name="Всех участников", value="all"),
        app_commands.Choice(name="Одного участника", value="member"),
        app_commands.Choice(name="Список участников", value="members"),
        app_commands.Choice(name="Одну роль", value="role"),
        app_commands.Choice(name="Список ролей", value="roles"),
    ])
    async def cmd_nickname_check(interaction: discord.Interaction, режим: str, цели: str = ""):
        if interaction.guild is None or not _nickname_admin(interaction):
            await interaction.response.send_message("❌ Команда доступна только указанному пользователю или администраторам.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        try:
            if режим == "all":
                checked, changed, skipped = await scan_all_members(guild)
            else:
                tokens = [x.strip().strip("<@!&>") for x in цели.split(",") if x.strip()]
                ids = []
                for token in tokens:
                    if not token.isdigit():
                        continue
                    ids.append(int(token))
                if режим in ("member", "members"):
                    members = []
                    for uid in ids:
                        member = guild.get_member(uid)
                        if member is None:
                            try:
                                member = await guild.fetch_member(uid)
                            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                                member = None
                        if member is not None:
                            members.append(member)
                    if режим == "member" and len(members) != 1:
                        await interaction.followup.send("Укажите ID или упоминание одного участника.", ephemeral=True)
                        return
                    checked, changed, skipped = await scan_members(guild, members)
                else:
                    roles = [guild.get_role(uid) for uid in ids]
                    roles = [role for role in roles if role is not None]
                    if режим == "role" and len(roles) != 1:
                        await interaction.followup.send("Укажите ID одной роли.", ephemeral=True)
                        return
                    if not roles:
                        await interaction.followup.send("Не удалось найти указанные роли. Передавайте ID ролей через запятую.", ephemeral=True)
                        return
                    checked, changed, skipped = await scan_role_members(guild, roles)
            await interaction.followup.send(
                f"✅ Проверка завершена. Проверено: **{checked}**, исправлено: **{changed}**, пропущено/исключено: **{skipped}**.",
                ephemeral=True,
            )
        except Exception as exc:
            await interaction.followup.send(f"❌ Ошибка проверки: {exc}", ephemeral=True)

    @bot.tree.command(name="ник_исключение", description="Добавить участника в исключения проверки никнейма или убрать из них")
    @app_commands.describe(участник="Участник", действие="Добавить или убрать исключение")
    @app_commands.choices(действие=[
        app_commands.Choice(name="Добавить", value="add"),
        app_commands.Choice(name="Убрать", value="remove"),
    ])
    async def cmd_nickname_exemption(interaction: discord.Interaction, участник: discord.Member, действие: str):
        if interaction.guild is None or not _nickname_admin(interaction):
            await interaction.response.send_message("❌ Команда доступна только указанному пользователю или администраторам.", ephemeral=True)
            return
        if действие == "add":
            add_exemption(участник.id)
            result = "добавлен в исключения"
        else:
            remove_exemption(участник.id)
            result = "удалён из исключений"
        await interaction.response.send_message(f"✅ {участник.mention} {result}.", ephemeral=True)



    @bot.tree.command(name="восстановить_заявки", description="Восстановить отсутствующие заявки из логов")
    @app_commands.default_permissions(administrator=True)
    async def cmd_restore_applications(interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("Команда доступна только на сервере.", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("❌ Команда доступна только администраторам.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            added, existing, _ = await restore_applications.restore_from_logs(bot)
        except Exception as exc:
            await interaction.followup.send(f"❌ Не удалось восстановить заявки: {exc}", ephemeral=True)
            return
        await interaction.followup.send(
            f"✅ Проверка завершена. Добавлено: State — {added['ST']}, Crime — {added['CM']}. "
            f"Уже были в data.json: State — {existing['ST']}, Crime — {existing['CM']}.",
            ephemeral=True,
        )
