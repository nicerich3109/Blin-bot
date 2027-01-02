
import os
import json

# ============================ ТОКЕН / ГИЛЬДИЯ ============================

TOKEN = os.getenv("DISCORD_TOKEN", "ВСТАВЬТЕ_ТОКЕН_СЮДА")

# Если указать ID сервера — слэш-команды синхронизируются мгновенно
# только на нём (удобно при разработке). Если None — команды
# синхронизируются глобально (до 1 часа).
GUILD_ID = 1372267300366979223  # Blin Dynasty

# ============================ КАНАЛЫ И РАЗДЕЛЫ ===========================

RECRUIT_INFO_CATEGORY = 1372267300408791095   # раздел с сообщением "Подать заявку" (вступление)
RECRUIT_INFO_CHANNEL = 1372267300849320037    # канал с сообщением "Подать заявку" (вступление)
TICKET_CATEGORY_CM = 1410973810550636544      # раздел для тикетов-заявок Crime
TICKET_CATEGORY_ST = 1525185739896393809     # раздел для тикетов-заявок State
FRIEND_TICKET_CATEGORY_ST = 1525185739896393809  # раздел заявок «Друг» State
FRIEND_ROLE_ST = 1410755168441466930  # роль «Друг» State
TICKET_ARCHIVE_CATEGORY_CM = 1543674967881941093   # архив заявок Crime
TICKET_ARCHIVE_CATEGORY_ST = 1543674852676735128  # архив заявок State
LOGS_CHANNEL_CM = 1372271047096926278         # канал логов заявок Crime (вступление + отпуск)
LOGS_CHANNEL_ST = 1525206273081999542        # канал логов заявок State (вступление + отпуск)
VACATION_CATEGORY_CM = 1372267301159567571    # раздел с заявками на отпуск Crime
VACATION_CHANNEL_CM = 1372267301159567578     # канал с заявками на отпуск Crime
VACATION_CATEGORY_ST = 1525151395026833488   # раздел с заявками на отпуск State
VACATION_CHANNEL_ST = 1525152733601202277    # канал с заявками на отпуск State

# ================================== РОЛИ =================================

RECRUIT_CM = 1372267300366979230        # Recrut Blin CM
CHIEF_RECRUIT_CM = 1410714327773745222  # Chief Recrut Blin CM
RECRUIT_ST = 1525147233228685353       # Recrut Blin ST
CHIEF_RECRUIT_ST = 1525147059672580187 # Chief Recrut Blin ST
HIGH_ST = 1525147163313573928             # High State
DEP_CHIEF_RECRUIT_ST = 1565437783798055074 # Dep Chief Recrut State
DEP_OWNER_ST = 1525248468405453031  # Dep Owner State
NEW_MEMBER_CM = 1372267300366979228     # роль нового участника Crime
NEW_MEMBER_ST = 1525147604227198976    # роль нового участника State
JOIN_SERVER_ROLE_CM = 1543544272559808573   # роль, выдаваемая при одобрении заявки Crime
JOIN_SERVER_ROLE_ST = 1543543788939509791  # роль, выдаваемая при одобрении заявки State
VACATION_ROLE_CM = 1525217493138935978  # роль "в отпуске" Crime
VACATION_ROLE_ST = 1525219966616600607 # роль "в отпуске" State

# Роль, которая выдаётся заявителю после того, как его вызвали на
# обзвон (кнопка "Обзвон" на заявке вступления). Даёт видимость канала
# обзвона на соответствующем сервере.
OBZVON_ROLE_CM = 1532735084405456968
OBZVON_ROLE_ST = 1532735239066095777

# Голосовые каналы обзвона — по два на сервер. При нажатии "Обзвон"
# сотрудник выбирает один из них, после чего заявителю выдаётся роль
# обзвона соответствующего сервера и приходит уведомление с каналом.
OBZVON_CHANNELS_CM = [1372935983288418364, 1425542308303994971]
OBZVON_CHANNELS_ST = [1525229147516047450, 1525229175865348137]

# Роли, которым разрешено принимать/отклонять заявки на отпуск.
# По умолчанию — те же рекрутёры/чиф-рекрутёры, что и по заявкам на
# вступление. При необходимости добавьте сюда ID роли "High Staff".
VACATION_STAFF_ROLES = [RECRUIT_CM, CHIEF_RECRUIT_CM, RECRUIT_ST, CHIEF_RECRUIT_ST]

# ================================ ТЕКСТЫ ==================================

RECRUIT_INFO_TEXT = (
    "Мы подарим тебе адекватную компанию, нацеленную как на улучшение "
    "самого себя, так и на улучшение и создание контента в игре.\n\n"
    "Выбери направление крайм или гос, чтобы подать заявку на вступление!"
)

VACATION_INFO_TEXT = (
    "Откинули в бан? Или уезжаете в РЛ по делам? Подай заявку, чтобы мы "
    "всегда знали, что ты не пропал.\n\nНажми на кнопку ниже, чтобы "
    "подать заявку на отпуск!"
)

# ================================ ПРОЧЕЕ ==================================

DATA_FILE = os.getenv("BLIN_DATA_FILE", "/app/data/data.json")
LOG_FILE = "bot.log"

# Задержка перед удалением обработанной заявки.
# После принятия/отклонения канал остаётся доступен 10 минут, затем удаляется.
TICKET_DELETE_DELAY_SECONDS = 600

# Часовой пояс, в котором участники указывают дату/время окончания отпуска.
# Без явной зоны naive datetime на сервере в UTC сравнивается с локальным
# временем пользователей неверно — отпуск мог не закрываться вовремя.
VACATION_TIMEZONE = "Europe/Moscow"

# Кулдаун на подачу заявки на вступление (в секундах) — чтобы нельзя
# было спамить заявками. Отсчитывается с момента успешной подачи заявки.
JOIN_APPLICATION_COOLDOWN_SECONDS = 120


# ======================== РОЛИ ПО РЕАКЦИИ/КНОПКАМ ==========================
# mode = "reaction" или "button". Для reaction задаётся emoji -> role_id.
# Для button можно задать максимум 2 кнопки в одном сообщении.
REACTION_ROLE_MESSAGES = {
    # "example": {
    #     "channel_id": 123,
    #     "text": "Выберите роль",
    #     "image": "",
    #     "mode": "button",
    #     "buttons": [{"label":"Получить роль","role_id":123,"style":"success"}],
    #     "role_id_by_emoji": {"✅": 123},
    # }
}


# ====================== ПОСТОЯННЫЕ НАСТРОЙКИ HOSTING ======================
# Файл находится в постоянной папке /app/data и не перезаписывается
# при обновлении кода из GitHub. Его можно редактировать на хостинге.
CONFIG_OVERRIDES_FILE = os.getenv("BLIN_CONFIG_FILE", "/app/data/config_overrides.json")

# Автоматически проверять все ники после запуска бота.
NICKNAME_AUTO_CHECK_ON_START = True

def _load_persistent_overrides():
    excluded = {"TOKEN", "CONFIG_OVERRIDES_FILE"}
    defaults = {
        key: value for key, value in globals().copy().items()
        if key.isupper() and key not in excluded
        and isinstance(value, (str, int, float, bool, list, dict, type(None)))
    }
    try:
        os.makedirs(os.path.dirname(CONFIG_OVERRIDES_FILE), exist_ok=True)
        if os.path.exists(CONFIG_OVERRIDES_FILE):
            with open(CONFIG_OVERRIDES_FILE, "r", encoding="utf-8") as file:
                saved = json.load(file)
            changed = False
            for key, value in defaults.items():
                if key not in saved:
                    saved[key] = value
                    changed = True
            for key, value in saved.items():
                if key in defaults:
                    globals()[key] = value
            if changed:
                with open(CONFIG_OVERRIDES_FILE, "w", encoding="utf-8") as file:
                    json.dump(saved, file, ensure_ascii=False, indent=2)
        else:
            with open(CONFIG_OVERRIDES_FILE, "w", encoding="utf-8") as file:
                json.dump(defaults, file, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"[CONFIG] Не удалось загрузить постоянные настройки {CONFIG_OVERRIDES_FILE}: {exc}")

_load_persistent_overrides()

# Синхронизация ников по событиям журнала аудита Discord.
NICKNAME_AUDIT_CHANNEL_ID = 1410955560400060467
ROLE_NICKNAME_EXEMPT_ROLE_IDS = [
    1372267300408791094,  # Owner
    1372267300408791093,  # Server adm
    1411027315508641923,  # Owner mommy
]
ROLE_NICKNAME_CONFLICT_MAIN_ST_ID = 1525147528700494055
ROLE_NICKNAME_CRIME_MARKER_ID = 1543544272559808573  # Крайм
ROLE_NICKNAME_STATE_MARKER_ID = 1543543788939509791  # Госник
