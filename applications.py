# -*- coding: utf-8 -*-
"""
Заявки на вступление.

Изменения по ТЗ v1.1:
- вместо текстового поля "Сервер" в модалке теперь два отдельных
  персистентных кнопки в информационном сообщении: "Crime" (синяя) и
  "State" (красная) — п. 2.1;
- из модалки убраны поля "Планы после вступления" и "Откуда узнали о
  нас" — п. 2.2. Осталось три поля: никнейм, статик, OOC возраст;
- в тикет-канале сразу висят кнопки "Принять"/"Отклонить" — п. 5.2.

Изменения по ТЗ v1.2:
- в модалку добавлены поля "Ваше OOC имя" и "В каких семьях были?"
  (теперь всего 5 полей — максимум, который допускает Discord для
  одной модалки);
- добавлена проверка OOC возраста: допустимый диапазон 14-50 лет.
  Если возраст вне диапазона, заявка автоматически отклоняется ещё
  до создания тикет-канала, а заявителю (и только ему — сообщение
  ephemeral) показывается предупреждение с просьбой переотправить
  заявку с корректным возрастом;
- при принятии заявки новый ник теперь оформляется через разделители
  "|": "{ранг} |{Сервер}| {никнейм}".
"""

import re

import discord

import config
import feature_flags
import storage
import utils
import consent_storage
from consent_view import ConsentView, CONSENT_TEXT, ensure_consent
from logger_setup import logger
from ui_decision import RequestDecisionView

# Additional State application reviewers.
STATE_EXTRA_REVIEWER_ROLE_IDS = (
    config.HIGH_ST,
    config.DEP_CHIEF_RECRUIT_ST,
    config.DEP_OWNER_ST,
)


class JoinModal(discord.ui.Modal):
    nickname = discord.ui.TextInput(label="Ваш никнейм", max_length=100)
    static = discord.ui.TextInput(label="Ваш статик #", max_length=20)
    ooc_age = discord.ui.TextInput(label="Ваш OOC возраст", max_length=10)
    ooc_name = discord.ui.TextInput(label="Ваше OOC имя", max_length=100)
    previous_families = discord.ui.TextInput(
        label="В каких семьях были?",
        style=discord.TextStyle.paragraph,
        max_length=300,
        required=False,
    )

    def __init__(self, server: str):
        super().__init__(title=f"Заявка на вступление — {utils.SERVER_NAMES[server]}")
        self.server = server

    async def on_submit(self, interaction: discord.Interaction):
        # П. проверки возраста ТЗ v1.2: допустимый диапазон OOC возраста —
        # 14-50 лет. Если значение не число или выходит за диапазон,
        # заявка отклоняется автоматически, тикет-канал даже не создаётся,
        # а заявителю показывается ephemeral-сообщение (видно только ему).
        age_raw = str(self.ooc_age.value).strip()
        age_digits = re.sub(r"\D", "", age_raw)
        age_value = int(age_digits) if age_digits else None

        if age_value is None or not (14 <= age_value <= 50):
            await interaction.response.send_message(
                "❌ Заявка автоматически отклонена: указан некорректный OOC "
                "возраст. Допустимый диапазон — от 14 до 50 лет. "
                "Переотправьте заявку, указав корректный возраст.",
                ephemeral=True,
            )
            logger.info(
                "Заявка на вступление от %s автоматически отклонена — "
                "некорректный OOC возраст: %r", interaction.user.id, age_raw,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        form = {
            "nickname": str(self.nickname.value),
            "static": str(self.static.value),
            "ooc_age": age_raw,
            "ooc_name": str(self.ooc_name.value),
            "previous_families": str(self.previous_families.value) or "—",
        }
        await create_join_ticket(interaction, self.server, form)


class JoinInfoView(discord.ui.View):
    """Персистентные кнопки "Crime" / "State" под информационным текстом."""

    def __init__(self):
        super().__init__(timeout=None)

        crime_btn = discord.ui.Button(
            label="Crime",
            style=discord.ButtonStyle.danger,  # красная
            custom_id="join_apply_cm",
        )
        state_btn = discord.ui.Button(
            label="State",
            style=discord.ButtonStyle.primary,  # синяя
            custom_id="join_apply_st",
        )
        crime_btn.disabled = not feature_flags.is_family_enabled("CM")
        state_btn.disabled = not feature_flags.is_family_enabled("ST")
        crime_btn.callback = self.on_crime
        state_btn.callback = self.on_state
        friend_btn = discord.ui.Button(label="Friend", style=discord.ButtonStyle.secondary, custom_id="join_apply_friend")
        friend_btn.callback = self.on_friend
        self.add_item(crime_btn)
        self.add_item(state_btn)
        self.add_item(friend_btn)

    async def on_crime(self, interaction: discord.Interaction):
        if not feature_flags.is_family_enabled("CM"):
            await interaction.response.send_message(
                "❌ Подача заявок в семью на сервер Crime сейчас отключена.",
                ephemeral=True,
            )
            return
        remaining = _cooldown_remaining(interaction.user.id)
        if remaining > 0:
            await interaction.response.send_message(
                f"⏳ Подавать заявку можно не чаще раза в "
                f"{config.JOIN_APPLICATION_COOLDOWN_SECONDS // 60} мин. "
                f"Попробуйте снова через {int(remaining)} сек.",
                ephemeral=True,
            )
            return
        if consent_storage.has_consent(interaction.user.id):
            await interaction.response.send_modal(JoinModal("CM"))
        else:
            await interaction.response.send_message(
                CONSENT_TEXT,
                view=ConsentView(lambda: JoinModal("CM")),
                ephemeral=True,
            )


    async def on_friend(self, interaction: discord.Interaction):
        # Для заявок «Друг» согласие на уведомления не запрашивается.
        await interaction.response.send_modal(FriendModal())


    async def on_state(self, interaction: discord.Interaction):
        if not feature_flags.is_family_enabled("ST"):
            await interaction.response.send_message(
                "❌ Подача заявок в семью на сервер State сейчас отключена.",
                ephemeral=True,
            )
            return
        remaining = _cooldown_remaining(interaction.user.id)
        if remaining > 0:
            await interaction.response.send_message(
                f"⏳ Подавать заявку можно не чаще раза в "
                f"{config.JOIN_APPLICATION_COOLDOWN_SECONDS // 60} мин. "
                f"Попробуйте снова через {int(remaining)} сек.",
                ephemeral=True,
            )
            return
        if consent_storage.has_consent(interaction.user.id):
            await interaction.response.send_modal(JoinModal("ST"))
        else:
            await interaction.response.send_message(
                CONSENT_TEXT,
                view=ConsentView(lambda: JoinModal("ST")),
                ephemeral=True,
            )

class FriendModal(discord.ui.Modal):
    nickname = discord.ui.TextInput(label="Ник", max_length=100)
    family = discord.ui.TextInput(
        label="От какой семьи", max_length=100,
        placeholder="Укажите семью, от которой подаёте заявку",
    )

    def __init__(self):
        super().__init__(title="Заявка «Друг» — State")

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        number = storage.next_friend_number()
        guild = interaction.guild
        category = guild.get_channel(config.FRIEND_TICKET_CATEGORY_ST)
        if category is None:
            await interaction.followup.send(
                "❌ Не найден раздел для заявок «Друг». Сообщите администрации.",
                ephemeral=True,
            )
            return

        recruit_id, chief_id = utils.RECRUIT_ROLES["ST"]
        recruit_role = guild.get_role(recruit_id)
        chief_role = guild.get_role(chief_id)
        extra_reviewer_roles = [guild.get_role(role_id) for role_id in STATE_EXTRA_REVIEWER_ROLE_IDS]
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, manage_channels=True
            ),
        }
        for role in (recruit_role, chief_role, *extra_reviewer_roles):
            if role:
                overwrites[role] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True
                )

        channel = await category.create_text_channel(
            name=number, overwrites=overwrites, reason=f"Заявка «Друг» {number}"
        )
        embed = discord.Embed(
            title=f"Заявка «Друг» {number}",
            color=discord.Color.from_rgb(150, 105, 65),
        )
        embed.add_field(name="Ник", value=str(self.nickname.value), inline=False)
        embed.add_field(name="От какой семьи", value=str(self.family.value), inline=False)
        embed.add_field(name="Тип заявки", value="Друг", inline=True)
        embed.add_field(name="Сервер", value="State", inline=True)
        embed.set_footer(text=f"Discord: {interaction.user} ({interaction.user.id})")

        pings = interaction.user.mention
        if recruit_role:
            pings += f" {recruit_role.mention}"
        if chief_role:
            pings += f" {chief_role.mention}"
        for role in extra_reviewer_roles:
            if role:
                pings += f" {role.mention}"
        ticket_message = await channel.send(
            content=pings, embed=embed, view=RequestDecisionView("friend", number)
        )
        # Заявители «Друг» не получают системные ЛС — сохраняем отказ
        # от уведомлений в consents.json независимо от прежнего согласия.
        await consent_storage.set_consent(interaction.user.id, False)
        storage.DATA["applications"][number] = {
            "type": "friend", "server": "ST",
            "applicant_id": interaction.user.id,
            "channel_id": channel.id, "ticket_message_id": ticket_message.id,
            "status": "pending", "nickname": str(self.nickname.value),
            "family": str(self.family.value),
        }
        await storage.persist()
        logger.info("Создана заявка «Друг» %s от %s", number, interaction.user.id)
        await interaction.followup.send(
            f"Заявка {number} отправлена. Ожидайте ответа в канале {channel.mention}.",
            ephemeral=True,
        )



def _cooldown_remaining(user_id) -> float:
    """
    Сколько секунд осталось до того, как участник сможет снова подать
    заявку на вступление (п. "КД на заявки" — 2 минуты между заявками).
    Возвращает 0, если кулдауна нет или он уже прошёл.
    """
    last_iso = storage.DATA["join_cooldowns"].get(str(user_id))
    if not last_iso:
        return 0
    try:
        last_dt = utils.parse_stored_datetime(last_iso)
    except ValueError:
        return 0
    elapsed = (utils.now() - last_dt).total_seconds()
    remaining = config.JOIN_APPLICATION_COOLDOWN_SECONDS - elapsed
    return max(0.0, remaining)


async def create_join_ticket(interaction: discord.Interaction, server: str, form: dict):
    if not feature_flags.is_family_enabled(server):
        await interaction.followup.send(
            f"❌ Подача заявок в семью на сервер {utils.SERVER_NAMES[server]} сейчас отключена.",
            ephemeral=True,
        )
        return

    guild = interaction.guild
    number = storage.next_ticket_number(server)

    category = guild.get_channel(utils.TICKET_CATEGORIES[server])
    recruit_id, chief_id = utils.RECRUIT_ROLES[server]
    recruit_role = guild.get_role(recruit_id)
    chief_role = guild.get_role(chief_id)
    extra_reviewer_roles = [guild.get_role(role_id) for role_id in STATE_EXTRA_REVIEWER_ROLE_IDS] if server == "ST" else []

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        interaction.user: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True
        ),
        guild.me: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, manage_channels=True
        ),
    }
    if recruit_role:
        overwrites[recruit_role] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True
        )
    if chief_role:
        overwrites[chief_role] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True
        )
    for role in extra_reviewer_roles:
        if role:
            overwrites[role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )

    channel = await category.create_text_channel(
        name=number, overwrites=overwrites, reason=f"Заявка на вступление {number}"
    )

    embed = discord.Embed(title=f"Заявка {number}", color=discord.Color.gold())
    embed.add_field(name="Никнейм", value=form["nickname"], inline=False)
    embed.add_field(name="Статик #", value=form["static"], inline=True)
    embed.add_field(name="OOC возраст", value=form["ooc_age"], inline=True)
    embed.add_field(name="OOC имя", value=form["ooc_name"], inline=True)
    embed.add_field(name="Сервер", value=utils.SERVER_NAMES[server], inline=True)
    embed.add_field(name="В каких семьях были", value=form["previous_families"], inline=False)
    embed.set_footer(text=f"Discord: {interaction.user} ({interaction.user.id})")

    pings = f"{interaction.user.mention}"
    if recruit_role:
        pings += f" {recruit_role.mention}"
    if chief_role:
        pings += f" {chief_role.mention}"
    for role in extra_reviewer_roles:
        if role:
            pings += f" {role.mention}"

    view = RequestDecisionView("join", number)
    ticket_message = await channel.send(content=pings, embed=embed, view=view)

    storage.DATA["applications"][number] = {
        "server": server,
        "applicant_id": interaction.user.id,
        "channel_id": channel.id,
        "ticket_message_id": ticket_message.id,
        "status": "pending",
        **form,
    }
    storage.DATA["join_cooldowns"][str(interaction.user.id)] = utils.now().isoformat()
    await storage.persist()

    logger.info("Создана заявка на вступление %s от %s", number, interaction.user.id)

    await interaction.followup.send(
        f"Ваша заявка была отправлена, ожидайте оповещения от high staff "
        f"в канале {channel.mention}",
        ephemeral=True,
    )


# ================================ ОБЗВОН ===================================

class ObzvonChannelSelectView(discord.ui.View):
    """
    Список каналов обзвона для сервера заявки (два варианта на выбор).
    Показывается сотруднику ephemeral-сообщением после нажатия кнопки
    "Обзвон" на заявке. После выбора заявителю выдаётся роль обзвона и
    приходит уведомление с каналом, в который нужно зайти.
    """

    def __init__(self, number: str, server: str):
        super().__init__(timeout=300)
        self.number = number
        self.server = server

        options = [
            discord.SelectOption(label=f"Обзвон {i + 1}", value=str(channel_id))
            for i, channel_id in enumerate(utils.OBZVON_CHANNELS[server])
        ]
        select = discord.ui.Select(placeholder="Канал обзвона", options=options)
        select.callback = self.on_select
        self.add_item(select)

    async def on_select(self, interaction: discord.Interaction):
        if not await ensure_consent(interaction):
            return
        channel_id = int(interaction.data["values"][0])
        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, message = await call_to_obzvon(interaction.guild, self.number, channel_id)
        await interaction.followup.send(message, ephemeral=True)


async def call_to_obzvon(guild: discord.Guild, number: str, channel_id: int):
    """
    Вызывает заявителя на обзвон: выдаёт роль обзвона его сервера
    (открывает видимость канала обзвона) и уведомляет его в тикет-канале.
    Возвращает (ok: bool, message: str) для показа сотруднику, который
    выполнил выбор канала.
    """
    app = storage.DATA["applications"].get(number)
    if app is None:
        return False, f"Заявка `{number}` не найдена."
    if app["status"] != "pending":
        return False, f"Заявка `{number}` уже обработана (статус: {app['status']})."

    server = app["server"]
    applicant = await utils.get_member_safe(guild, app["applicant_id"])
    if applicant is None:
        return False, "Заявитель не найден на сервере — не удалось вызвать на обзвон."

    call_channel = guild.get_channel(channel_id)
    if call_channel is None:
        logger.error("Канал обзвона %s не найден на сервере %s", channel_id, guild.id)
        return False, "Канал обзвона не найден (проверьте ID в config.py)."

    role = guild.get_role(utils.OBZVON_ROLES.get(server))
    if role is None:
        logger.error("Роль обзвона для %s не найдена (guild %s)", server, guild.id)
        return False, "Роль обзвона не найдена (проверьте ID в config.py)."

    try:
        await applicant.add_roles(role, reason=f"Вызван на обзвон по заявке {number}")
    except discord.Forbidden:
        logger.error("Нет прав выдать роль обзвона %s участнику %s (заявка %s)", role.id, applicant.id, number)
        return False, "Не удалось выдать роль обзвона (проверьте иерархию ролей бота)."

    app["obzvon_channel_id"] = channel_id
    await storage.persist()

    logger.info(
        "Заявитель %s (заявка %s) вызван на обзвон в канал %s", applicant.id, number, channel_id,
    )

    ticket_channel = guild.get_channel(app["channel_id"])
    if ticket_channel:
        await ticket_channel.send(
            f"📞 {applicant.mention}, вас вызвали на обзвон! "
            f"Пожалуйста, зайдите в канал {call_channel.mention}."
        )

    return True, f"Заявитель вызван на обзвон в {call_channel.mention}, роль обзвона выдана."
