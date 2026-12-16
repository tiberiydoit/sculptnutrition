"""
Nutrition plan bot — admin panel for fitness coach.
"""
import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import re
import time as _time
import requests as _requests
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlparse

from dotenv import load_dotenv
load_dotenv()

from telegram import (
    BotCommand, BotCommandScopeChat, BotCommandScopeDefault,
    InlineKeyboardButton, InlineKeyboardMarkup,
    MenuButtonWebApp, ReplyKeyboardMarkup, Update, WebAppInfo,
)
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler,
    ChatMemberHandler, ContextTypes, MessageHandler, filters,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)
# httpx логує кожен запит з повною адресою, де є токен бота — не пишемо це в логи
logging.getLogger("httpx").setLevel(logging.WARNING)

# ── Конфіг ───────────────────────────────────────────────────────────────────

OWNER_ID      = int(os.getenv("OWNER_ID", "716092714"))
BOT_TOKEN     = os.getenv("NUTRITION_BOT_TOKEN", "")
MINI_APP_URL  = os.getenv("MINI_APP_URL", "https://tiberiydoit.github.io/sculptnutrition")
BOT_USERNAME  = os.getenv("BOT_USERNAME", "sculptnutrition_bot")
GITHUB_TOKEN  = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPO   = os.getenv("GITHUB_REPO", "tiberiydoit/sculptnutrition")
# Приватний репозиторій для даних клієнтів (clients_db.json, variants_db.json).
# Публічний GITHUB_REPO лишається тільки для сайту міні-застосунку і фото страв.
DATA_REPO     = os.getenv("DATA_REPO", GITHUB_REPO)
# Публічна адреса цього сервера (Render підставляє RENDER_EXTERNAL_URL сам).
PUBLIC_URL    = (os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").rstrip("/")
_mini = urlparse(MINI_APP_URL)
ALLOWED_ORIGIN = f"{_mini.scheme}://{_mini.netloc}"
INIT_DATA_MAX_AGE = 24 * 3600  # скільки дійсний підпис Telegram (секунди)

DB_PATH       = Path(os.getenv("DB_PATH", "clients_db.json"))
VARIANTS_PATH = Path(os.getenv("VARIANTS_PATH", "variants_db.json"))

# Типи прийомів для глобальної бази
MEAL_TYPES = ["сніданок", "обід", "вечеря", "перекус"]
MEAL_EMOJI = {"сніданок": "🌅", "обід": "⚡", "вечеря": "🌙", "перекус": "🥗"}

# ── FSM стани ────────────────────────────────────────────────────────────────

(
    VAR_CLIENT_TEXT,       # варіанти для клієнта — текст
    VAR_GLOBAL_TEXT,       # варіант до бази — текст блоку
    VAR_GLOBAL_STEPS,      # кроки рецепту
    VAR_GLOBAL_NOTE,       # нотатка
    VAR_GLOBAL_PHOTO,      # фото варіанту
) = range(20, 25)

LANG_SELECT = 30

# ── Тексти для клієнтів (двома мовами) ───────────────────────────────────────

CLIENT_TEXTS = {
    "uk": {
        "home_ready":   "Привіт, <b>{name}</b>! 👋\n\nТвій план харчування — за кнопкою <b>«Мій план»</b>: щодня там уже зібраний твій день, меню на тиждень зі списком покупок, рецепти й правила.\n\n📸 Надішли сюди фото своєї тарілки — тренер побачить.\n\n<i>Кнопка «Мій план» також завжди є зліва від поля вводу.</i>",
        "home_wait":    "Привіт, <b>{name}</b>! 👋\n\nТренер ще готує твій план. Щойно він буде готовий — я надішлю повідомлення.",
        "home_noact":   "Привіт, <b>{name}</b>!\n\nДоступ до плану харчування завершився. Напиши тренеру, щоб продовжити.",
        "plan_updated": "<b>{name}</b>, твій план харчування оновлено! 🔥",
        "lang_saved":   "Мову змінено на українську ✅",
        "btn_plan":     "🍽 Мій план",
        "btn_plan_menu": "Мій план",
        "btn_lang":     "🌐 Мова: Українська",
        "btn_coach":    "💬 Написати тренеру",
        "cmd_start":    "Головне меню",
        "cmd_plan":     "Мій план харчування",
        "cmd_lang":     "Змінити мову",
    },
    "ru": {
        "home_ready":   "Привет, <b>{name}</b>! 👋\n\nТвой план питания — по кнопке <b>«Мой план»</b>: каждый день там уже собран твой день, меню на неделю со списком покупок, рецепты и правила.\n\n📸 Пришли сюда фото своей тарелки — тренер увидит.\n\n<i>Кнопка «Мой план» также всегда есть слева от поля ввода.</i>",
        "home_wait":    "Привет, <b>{name}</b>! 👋\n\nТренер ещё готовит твой план. Как только он будет готов — я пришлю сообщение.",
        "home_noact":   "Привет, <b>{name}</b>!\n\nДоступ к плану питания закончился. Напиши тренеру, чтобы продлить.",
        "plan_updated": "<b>{name}</b>, твой план питания обновлён! 🔥",
        "lang_saved":   "Язык изменён на русский ✅",
        "btn_plan":     "🍽 Мой план",
        "btn_plan_menu": "Мой план",
        "btn_lang":     "🌐 Язык: Русский",
        "btn_coach":    "💬 Написать тренеру",
        "cmd_start":    "Главное меню",
        "cmd_plan":     "Мой план питания",
        "cmd_lang":     "Сменить язык",
    },
}
LANG_PICKER_TEXT = "🌐 Оберіть мову / Выберите язык:"
LANG_PICKER_KB = InlineKeyboardMarkup([[
    InlineKeyboardButton("🇺🇦 Українська", callback_data="setlang:uk"),
    InlineKeyboardButton("🇷🇺 Русский",    callback_data="setlang:ru"),
]])

def _t(client: dict, key: str, **kwargs) -> str:
    lang = client.get("lang", "uk")
    if lang not in CLIENT_TEXTS:
        lang = "uk"
    text = CLIENT_TEXTS[lang].get(key, CLIENT_TEXTS["uk"][key])
    return text.format(**kwargs) if kwargs else text

# ── Прийоми за замовчуванням ──────────────────────────────────────────────────

MEAL_DEFAULTS = {
    3: [
        ("Сніданок", "09:00-10:00"),
        ("Обід",     "13:00-15:00"),
        ("Вечеря",   "19:00-21:00"),
    ],
    4: [
        ("Сніданок", "09:00-10:00"),
        ("Обід №1",  "13:00-14:00"),
        ("Обід №2",  "15:00-16:00"),
        ("Вечеря",   "19:00-21:00"),
    ],
    5: [
        ("Сніданок",  "08:00-09:00"),
        ("Перекус 1", "11:00-11:30"),
        ("Обід",      "13:00-14:00"),
        ("Перекус 2", "16:30-17:00"),
        ("Вечеря",    "19:00-21:00"),
    ],
}

# Переклад назв прийомів їжі для російської мови
MEAL_NAME_RU = {
    "Сніданок":  "Завтрак",
    "Обід":      "Обед",
    "Обід №1":   "Обед №1",
    "Обід №2":   "Обед №2",
    "Обід №3":   "Обед №3",
    "Вечеря":    "Ужин",
    "Перекус 1": "Перекус 1",
    "Перекус 2": "Перекус 2",
    "Перекус":   "Перекус",
}

def _translate_meal_name(name: str, lang: str) -> str:
    if lang == "ru":
        return MEAL_NAME_RU.get(name, name)
    return name

# ── Клавіатура тренера ────────────────────────────────────────────────────────

ADMIN_KB = ReplyKeyboardMarkup(
    [["👥 Клієнти", "➕ Новий раціон"], ["🔔 Увага", "📚 Рецепти"]],
    resize_keyboard=True,
    is_persistent=True,
)

# ── GitHub файловий storage ───────────────────────────────────────────────────

def _gh_read(path: str, repo: str | None = None) -> dict | list | None:
    """Read a JSON file from GitHub repo (default: private DATA_REPO)."""
    if not GITHUB_TOKEN:
        return None
    url = f"https://api.github.com/repos/{repo or DATA_REPO}/contents/{path}"
    # «raw» віддає вміст навіть для файлів > 1 МБ (у звичайному форматі GitHub тоді шле порожній content)
    headers = {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github.raw"}
    try:
        r = _requests.get(url, headers=headers, timeout=20)
        if r.status_code == 200:
            return json.loads(r.content.decode("utf-8"))
        if r.status_code != 404:
            logger.warning("gh_read %s: HTTP %s", path, r.status_code)
    except Exception as e:
        logger.warning("gh_read %s: %s", path, e)
    return None

def _gh_write(path: str, data: dict | list, message: str = "update", repo: str | None = None) -> bool:
    """Write a JSON file to GitHub repo (default: private DATA_REPO)."""
    if not GITHUB_TOKEN:
        return False
    url = f"https://api.github.com/repos/{repo or DATA_REPO}/contents/{path}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}
    content = base64.b64encode(json.dumps(data, ensure_ascii=False, indent=2).encode()).decode()
    sha = None
    try:
        r = _requests.get(url, headers=headers, timeout=10)
        if r.status_code == 200:
            sha = r.json()["sha"]
    except Exception:
        pass
    body = {"message": message, "content": content}
    if sha:
        body["sha"] = sha
    try:
        r = _requests.put(url, json=body, headers=headers, timeout=15)
        r.raise_for_status()
        return True
    except Exception as e:
        logger.warning("gh_write %s: %s", path, e)
        return False

# ── БД клієнтів ───────────────────────────────────────────────────────────────

def _gh_status(path: str, repo: str) -> int | None:
    """HTTP-статус файлу в репо (200/404/...), None якщо мережа недоступна."""
    try:
        r = _requests.get(
            f"https://api.github.com/repos/{repo}/contents/{path}",
            headers={"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"},
            timeout=10,
        )
        return r.status_code
    except Exception:
        return None

def _check_data_repo():
    """Якщо токен не має доступу на запис до приватного репо — лишаємося на
    старому, щоб жодна зміна плану клієнта не загубилась."""
    global DATA_REPO
    if DATA_REPO == GITHUB_REPO:
        logger.warning("DATA_REPO не задано — дані клієнтів пишуться в публічний %s", GITHUB_REPO)
        return
    try:
        r = _requests.get(f"https://api.github.com/repos/{DATA_REPO}",
                          headers={"Authorization": f"token {GITHUB_TOKEN}"}, timeout=10)
        ok = r.status_code == 200 and r.json().get("permissions", {}).get("push")
    except Exception:
        ok = False
    if not ok:
        logger.error("Немає доступу на запис до %s — тимчасово пишемо в %s", DATA_REPO, GITHUB_REPO)
        DATA_REPO = GITHUB_REPO
    else:
        logger.info("Дані клієнтів зберігаються в приватному %s", DATA_REPO)

def _migrate_from_public(path: str):
    """Одноразово переносить файл з публічного репо в приватний DATA_REPO.
    Спрацьовує тільки якщо в приватному репо файлу точно немає (404),
    щоб збій мережі ніколи не перезаписав свіжі дані старими."""
    if DATA_REPO == GITHUB_REPO or not GITHUB_TOKEN:
        return None
    if _gh_status(path, DATA_REPO) != 404:
        return None
    legacy = _gh_read(path, repo=GITHUB_REPO)
    if legacy and _gh_write(path, legacy, f"migrate {path} from public repo"):
        logger.info("Перенесено %s у приватний репозиторій %s", path, DATA_REPO)
    return legacy

_DB_CACHE: dict = {"db": None, "at": 0.0}
DB_CACHE_TTL = 15  # секунд: щоб кожен запит не тягнув 1+ МБ з GitHub

def _load_db() -> dict:
    import copy as _copy
    if _DB_CACHE["db"] is not None and _time.time() - _DB_CACHE["at"] < DB_CACHE_TTL:
        return _copy.deepcopy(_DB_CACHE["db"])
    data = _gh_read("bot/clients_db.json") or _migrate_from_public("bot/clients_db.json")
    if not data and not GITHUB_TOKEN and DB_PATH.exists():
        data = json.loads(DB_PATH.read_text(encoding="utf-8"))   # локальний режим (тести)
    if not data:
        if _DB_CACHE["db"] is not None:
            logger.error("Не вдалося прочитати базу клієнтів — працюю з останньою копією")
            return _copy.deepcopy(_DB_CACHE["db"])
        if GITHUB_TOKEN:
            # Ніколи не вважаємо «не прочитали» = «база порожня»: інакше наступний запис стер би всіх клієнтів
            raise RuntimeError("clients_db недоступна")
        data = {"clients": []}
    _DB_CACHE.update(db=_copy.deepcopy(data), at=_time.time())
    return data

def _save_db(db: dict):
    import copy as _copy
    if GITHUB_TOKEN and not _gh_write("bot/clients_db.json", db, "update clients_db"):
        raise RuntimeError("не вдалося зберегти clients_db")
    _DB_CACHE.update(db=_copy.deepcopy(db), at=_time.time())
    try:
        DB_PATH.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass

def _get_client_by_slug(slug: str) -> dict | None:
    db = _load_db()
    return next((c for c in db["clients"] if c["slug"] == slug), None)

def _get_client_by_tg_id(tg_id: int) -> dict | None:
    db = _load_db()
    return next((c for c in db["clients"] if c.get("telegram_id") == tg_id), None)

def _save_client(client: dict, push: bool = False):
    db = _load_db()
    idx = next((i for i, c in enumerate(db["clients"]) if c["slug"] == client["slug"]), None)
    if idx is not None:
        db["clients"][idx] = client
    else:
        db["clients"].append(client)
    _save_db(db)
    if push:
        _push_client_data(client)

def _all_clients() -> list[dict]:
    return _load_db()["clients"]

# ── БД варіантів ──────────────────────────────────────────────────────────────

def _load_variants() -> dict:
    data = _gh_read("bot/variants_db.json") or _migrate_from_public("bot/variants_db.json")
    if data:
        return data
    if VARIANTS_PATH.exists():
        return json.loads(VARIANTS_PATH.read_text(encoding="utf-8"))
    return {t: [] for t in MEAL_TYPES}

def _save_variants(db: dict):
    _gh_write("bot/variants_db.json", db, "update variants_db")

def _add_global_variant(meal_type: str, variant: dict):
    db = _load_variants()
    if meal_type not in db:
        db[meal_type] = []
    db[meal_type].append(variant)
    _save_variants(db)

def _delete_global_variant(meal_type: str, idx: int) -> bool:
    db = _load_variants()
    lst = db.get(meal_type, [])
    if 0 <= idx < len(lst):
        lst.pop(idx)
        db[meal_type] = lst
        _save_variants(db)
        return True
    return False

def _get_global_variants(meal_type: str) -> list[dict]:
    return _load_variants().get(meal_type, [])

# ── URL / invite ──────────────────────────────────────────────────────────────

def _push_client_data(client: dict) -> bool:
    """Раніше публікувало план у публічний data/{slug}.json. Тепер план
    віддається тільки через /api/plan після перевірки підпису Telegram."""
    return True

def _public_plan(client: dict) -> dict:
    """Що бачить клієнт: без Telegram ID, slug і службових полів."""
    lang = client.get("lang", "uk")
    out = {k: client.get(k) for k in ("display_name", "daily", "meals", "variants", "steps", "lang", "goal")}
    note = client.get("coach_note") or {}
    if note.get("text") and note.get("at", "") >= (_today_local() - timedelta(days=21)).isoformat():
        out["coach_note"] = {"text": note["text"], "at": note["at"]}
    if lang == "ru" and out.get("meals"):
        out["meals"] = [{**m, "name": _translate_meal_name(m["name"], lang)} for m in out["meals"]]
    return out

def _build_url(client: dict) -> str:
    # В адресі більше немає даних плану: міні-застосунок сам запитує план
    # у бота, а бот перевіряє, що це саме той клієнт і що доступ активний.
    # lang — щоб екран завантаження одразу був мовою, яку клієнт обрав у боті
    lang = client.get("lang") if client.get("lang") in ("uk", "ru") else "uk"
    return f"{MINI_APP_URL}?api={quote(PUBLIC_URL, safe='')}&lang={lang}&v={int(_time.time())}"

def _build_invite_link(slug: str) -> str:
    return f"https://t.me/{BOT_USERNAME}?start={slug}"

# ── Хелпери ───────────────────────────────────────────────────────────────────

def _is_owner(update: Update) -> bool:
    return (update.effective_user.id if update.effective_user else 0) == OWNER_ID

def _display(c: dict) -> str:
    return c.get("display_name") or c["name"]

def _access_status(c: dict) -> tuple[bool, str]:
    """Returns (has_access, status_text)."""
    if not c.get("active", True):
        return False, "🔴 Відключено"
    exp = c.get("expires_at")
    if exp:
        days_left = (date.fromisoformat(exp) - date.today()).days
        if days_left < 0:
            return False, f"🔴 Термін вийшов ({exp})"
        elif days_left == 0:
            return True, "🟡 Останній день"
        elif days_left <= 7:
            return True, f"🟡 {days_left} д. залишилось"
        else:
            return True, f"🟢 До {exp}"
    return True, "🟢 Без терміну"

def _client_summary(c: dict) -> str:
    d = c["daily"]
    _, status = _access_status(c)
    return (
        f"👤 <b>{_display(c)}</b>\n"
        f"Доступ: {status}\n"
        f"КБЖВ: {d['kcal']} ккал | Б {d['protein']}г | Ж {d['fat']}г | В {d['carbs']}г\n"
        f"Кроки: {c.get('steps', 7000)} | Прийомів: {len(c.get('meals', []))}\n"
        f"Telegram ID: <code>{c.get('telegram_id') or 'не вказано'}</code>"
    )

async def _set_menu_button(bot, tg_id: int, url: str, label: str = "Мій план"):
    try:
        await bot.set_chat_menu_button(
            chat_id=tg_id,
            menu_button=MenuButtonWebApp(text=label, web_app=WebAppInfo(url=url)),
        )
    except Exception as e:
        logger.warning("menu button error %s: %s", tg_id, e)

async def _send_plan(bot, client: dict):
    tg_id = client.get("telegram_id")
    if not tg_id:
        return False
    url = _build_url(client)
    btn_label = _t(client, "btn_plan")
    await bot.send_message(
        chat_id=tg_id,
        text=_t(client, "plan_updated", name=_display(client)),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(btn_label, web_app=WebAppInfo(url=url))
        ]]),
    )
    await _set_menu_button(bot, tg_id, url)
    return True

# ── Парсер тексту раціону (КБЖВ+кроки) ───────────────────────────────────────

def _parse_ration_text(text: str) -> dict | None:
    meals = []
    header_match = re.search(r"(\d)\s*(?:прийом|приём|прием)", text, re.IGNORECASE)
    meals_count = int(header_match.group(1)) if header_match else None

    meal_pattern = re.compile(
        r"(\d)-[а-яА-ЯіІїЇєЄёЁ]+:\s*(\d+)\s*ккал\s*\|\s*([\d.]+)\s*Б\s*/\s*([\d.]+)\s*Ж\s*/\s*([\d.]+)\s*[ВУ]",
        re.IGNORECASE,
    )
    for m in meal_pattern.finditer(text):
        meals.append({
            "idx":  int(m.group(1)) - 1,
            "kcal": int(m.group(2)),
            "p":    round(float(m.group(3))),
            "f":    round(float(m.group(4))),
            "c":    round(float(m.group(5))),
        })
    if not meals:
        return None

    n = meals_count or len(meals)
    if n not in MEAL_DEFAULTS:
        n = len(meals)
    if n not in MEAL_DEFAULTS:
        return None

    meal_defs = MEAL_DEFAULTS[n]
    result_meals = []
    for i, md in enumerate(meals):
        name, time = meal_defs[i] if i < len(meal_defs) else (f"Прийом {i+1}", "")
        result_meals.append({"name": name, "time": time,
                              "kcal": md["kcal"], "p": md["p"], "f": md["f"], "c": md["c"]})

    summary = re.search(
        r"(?:Калорії|Калории):\s*(\d+)\s*ккал\s*\|\s*Б:\s*([\d.]+)\s*г\s*\|\s*Ж:\s*([\d.]+)\s*г\s*\|\s*[ВУ]:\s*([\d.]+)\s*г",
        text, re.IGNORECASE,
    )
    if summary:
        daily = {"kcal": int(summary.group(1)), "protein": round(float(summary.group(2))),
                 "fat": round(float(summary.group(3))), "carbs": round(float(summary.group(4)))}
    else:
        daily = {"kcal": sum(m["kcal"] for m in result_meals),
                 "protein": sum(m["p"] for m in result_meals),
                 "fat": sum(m["f"] for m in result_meals),
                 "carbs": sum(m["c"] for m in result_meals)}

    return {"meals": result_meals, "daily": daily}

# ── Парсер варіантів страв ────────────────────────────────────────────────────
#
# Формат тексту:
#
# СНІДАНОК
# ---
# Варіант 1: Назва варіанту
# інгредієнт 1
# інгредієнт 2
# Разом: 550 ккал | 45Б / 18Ж / 53В
# ---
# Варіант 2: Інша назва
# ...
#
# ОБІД №1
# ---
# ...

def _parse_variants_text(text: str) -> dict | None:
    """Розбирає текст раціону. Терпимий до дрібних відмінностей у форматі:
    заголовки з емодзі/двокрапкою, «Варіант 1:» / «Варіант 1.» / «Варіант 1 —»,
    БЖВ у вигляді «45Б / 18Ж / 53В», «Б 45г Ж 18г В 53г», «Б: 45», «Разом/Итого/Всього».
    Повертає {"variants", "meals_order", "daily", "warnings"} або None."""
    text = text.replace("\r\n", "\n").replace(" ", " ")
    lines = text.split("\n")

    # 1) Межі прийомів і підсумку дня
    headers = []   # (line_idx, key_base, label)
    summary_idx = None
    for i, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        if summary_idx is None and _SUMMARY_RE.match(line):
            summary_idx = i
            continue
        h = _meal_header(line)
        if h:
            headers.append((i, *h, None))
            continue
        hi = _meal_header_inline(line)
        if hi:
            headers.append((i, *hi))
    if not headers:
        return None

    variants: dict[str, list] = {}
    meals_order = []
    warnings: list[str] = []
    seen: dict[str, int] = {}
    for n, (start, base, label, norm) in enumerate(headers):
        end = headers[n + 1][0] if n + 1 < len(headers) else len(lines)
        if summary_idx is not None and start < summary_idx < end:
            end = summary_idx
        parsed, bad = _parse_meal_block(lines[start + 1:end])
        # Рядок лише з ккал/БЖВ без назви й інгредієнтів — це норма прийому, а не страва
        for v in list(parsed):
            if not v["ingredients"] and not v["steps"] and _is_totals_line(v["name"]):
                parsed.remove(v)
                norm = norm or (v["kcal"], v["p"], v["f"], v["c"])
        for b in bad:
            warnings.append(f"{label}: не розпізнав «{b[:40]}» — немає рядка з ккал і БЖВ")
        if not parsed and not norm:
            warnings.append(f"{label}: немає ні норми (ккал і БЖВ), ні страв")
            continue
        seen[base] = seen.get(base, 0) + 1
        key = base if seen[base] == 1 else f"{base}_{seen[base]}"
        variants[key] = parsed
        k, pp, f, c = norm or (parsed[0]["kcal"], parsed[0]["p"], parsed[0]["f"], parsed[0]["c"])
        meals_order.append({"key": key, "label": label, "kcal": k, "p": pp, "f": f, "c": c})
    if not meals_order:
        return None

    # 2) Підсумок дня (необов'язковий): «Калорії: 2400 ккал | Б: 188 г | Ж: 80 г | В: 227 г»
    daily = None
    tail = lines[summary_idx:] if summary_idx is not None else lines
    for i, raw in enumerate(tail):
        if re.search(r"калорі|калори|ккал|kcal", raw, re.I) and (summary_idx is not None or re.search(r"калорі|калори", raw, re.I)):
            chunk = " ".join(tail[i:i + 3])
            t = _totals_from(chunk)
            if t:
                daily = {"kcal": t[0], "protein": t[1], "fat": t[2], "carbs": t[3]}
                break
    return {"variants": variants, "meals_order": meals_order, "daily": daily, "warnings": warnings}


_SUMMARY_RE = re.compile(r"^[^\wА-Яа-яІіЇїЄєҐґЁё]*\s*(підсумок|подсумок|итого\s+за|итого\s*$|итого\s*\(|всього\s+за|всего\s+за|разом\s+за|за\s+день)", re.I)
_MEAL_WORDS = (("сніданок", ("сніданок", "снiданок", "завтрак")), ("обід", ("обід", "обiд", "обед")),
               ("вечеря", ("вечеря", "ужин")), ("перекус", ("перекус",)))
_VARIANT_RE = re.compile(r"^\s*(?:[-•*]\s*)?(?:варіант|вариант|варiант)\s*(\d+)\s*[:.)\-–—]?\s*(.*)$", re.I)
_SEP_RE = re.compile(r"^\s*[-–—_=*·.]{3,}\s*$")
_NUM = r"(\d+(?:[.,]\d+)?)"
_L = r"А-Яа-яІіЇїЄєҐґЁёA-Za-z"

def _meal_header(line: str):
    """«СНІДАНОК», «🍳 Сніданок:», «ОБІД №2», «Обед 1 (13:00)» → (base_key, label)."""
    m = re.match(rf"^[^{_L}\d]*([{_L}]+)\s*(.*)$", line)
    if not m:
        return None
    word, rest = m.group(1).lower(), m.group(2)
    base = next((b for b, forms in _MEAL_WORDS if word in forms), None)
    if not base or re.search(r"ккал|kcal|\d+\s*[бжвуБЖВУ]\b", rest, re.I):
        return None
    if len(re.sub(r"[\s:№#.\-–—()\d]", "", re.sub(r"\(\s*\d{1,2}[:.]\d{2}.*?\)", "", rest))) > 0:
        return None   # після назви прийому є інші слова — це не заголовок
    num = re.search(r"\d+", re.sub(r"\(.*?\)", "", rest))
    label = m.group(1).capitalize() + (f" №{num.group()}" if num else "")
    return base, label

def _meal_header_inline(line: str):
    """«Сніданок: 550 ккал | 40Б / 15Ж / 60В», «Обід №2 — 600 ккал, Б 45 Ж 15 В 70» → (base, label, totals)."""
    m = re.match(rf"^[^{_L}\d]*([{_L}]+)\s*(?:№\s*)?(\d+)?\s*(?:\([^)]*\))?\s*[:\-–—]?\s*(.*)$", line)
    if not m:
        return None
    word = m.group(1).lower()
    base = next((b for b, forms in _MEAL_WORDS if word in forms), None)
    if not base or not re.search(r"ккал|kcal", m.group(3) or "", re.I):
        return None
    t = _totals_from(m.group(3))
    if not t:
        return None
    label = m.group(1).capitalize() + (f" №{m.group(2)}" if m.group(2) else "")
    return base, label, t

def _macro(chunk: str, letters: str, words: str):
    m = re.search(rf"(?<![{_L}])(?:{letters}|{words})\s*[:\-=]?\s*{_NUM}", chunk, re.I)
    if not m:
        m = re.search(rf"{_NUM}\s*(?:г|g)?\s*(?:{letters})(?![{_L}])", chunk, re.I)
    return float(m.group(1).replace(",", ".")) if m else None

def _totals_from(chunk: str):
    """Шукає ккал і Б/Ж/В у рядку. Повертає (kcal, p, f, c) або None."""
    k = re.search(rf"{_NUM}\s*(?:ккал|kcal|кал)\b", chunk, re.I)
    if not k:
        return None
    rest = chunk[:k.start()] + " " + chunk[k.end():]
    p = _macro(rest, "Б", r"білк\w*|белк\w*|білок|белок|protein")
    f = _macro(rest, "Ж", r"жир\w*|fat")
    c = _macro(rest, "В|У", r"вуглевод\w*|углевод\w*|carbs?")
    if None in (p, f, c):
        return None
    return int(round(float(k.group(1).replace(",", ".")))), round(p), round(f), round(c)

def _is_totals_line(line: str) -> bool:
    return bool(re.search(r"ккал|kcal", line, re.I)) and _totals_from(line) is not None

def _parse_variant_chunk(chunk_lines: list[str]) -> dict | None:
    lines = [l.strip() for l in chunk_lines if l.strip() and not _SEP_RE.match(l)]
    if not lines:
        return None
    m = _VARIANT_RE.match(lines[0])
    name = (m.group(2).strip() if m else lines[0]).strip(" :–—-")
    body = lines[1:] if m or len(lines) > 1 else lines
    if m and not name and body:
        name, body = body[0], body[1:]
    t_idx = next((i for i, l in enumerate(body) if _is_totals_line(l)), None)
    if t_idx is None:
        return None
    kcal, p, f, c = _totals_from(body[t_idx])
    steps = []
    for l in body[t_idx + 1:]:
        if re.match(r"^(рецепт|приготування|приготовление|як приготувати|как приготовить)\s*:?\s*$", l, re.I):
            continue
        steps.append(re.sub(r"^\s*(\d+[.)]|[-•*])\s*", "", l))
    return {"name": name or "Страва", "ingredients": body[:t_idx],
            "kcal": kcal, "p": p, "f": f, "c": c, "steps": steps, "note": None}

def _parse_meal_block(block: list[str]) -> tuple[list[dict], list[str]]:
    """Ділить блок прийому на страви: за «Варіант N» або за роздільниками «---»."""
    starts = [i for i, l in enumerate(block) if _VARIANT_RE.match(l.strip())]
    chunks = []
    if starts:
        for n, s in enumerate(starts):
            chunks.append(block[s:starts[n + 1] if n + 1 < len(starts) else len(block)])
    else:
        cur = []
        for l in block:
            if _SEP_RE.match(l):
                if any(x.strip() for x in cur):
                    chunks.append(cur)
                cur = []
            else:
                cur.append(l)
        if any(x.strip() for x in cur):
            chunks.append(cur)
    parsed, bad = [], []
    for ch in chunks:
        v = _parse_variant_chunk(ch)
        if v:
            parsed.append(v)
        else:
            first = next((l.strip() for l in ch if l.strip() and not _SEP_RE.match(l)), "")
            if first:
                bad.append(first)
    return parsed, bad

# ── /start ────────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    args    = ctx.args

    if user_id == OWNER_ID:
        await _show_home(update, ctx)
        return

    # Deep link — прив'язуємо TG ID
    if args:
        slug = args[0]
        db = _load_db()
        for c in db["clients"]:
            if c["slug"].lstrip("@") == slug.lstrip("@") and not c.get("telegram_id"):
                c["telegram_id"] = user_id
                # Якщо клієнт раніше вже відкривав бота без запрошення — прибираємо
                # той порожній запис, щоб не було двох клієнтів з одним Telegram ID
                dups = [x for x in db["clients"]
                        if x is not c and x.get("telegram_id") == user_id and not x.get("meals")]
                for x in dups:
                    if x.get("lang") and not c.get("lang"):
                        c["lang"] = x["lang"]
                db["clients"] = [x for x in db["clients"] if not any(x is d for d in dups)]
                _save_db(db)
                logger.info("Прив'язано %s -> %s", user_id, c["slug"])
                break

    client = _get_client_by_tg_id(user_id)

    # Новий клієнт — створюємо запис і повідомляємо тренера
    if not client:
        user = update.effective_user
        username = f"@{user.username}" if user.username else str(user_id)
        slug = user.username or str(user_id)
        new_client = {
            "slug": slug,
            "name": username,
            "display_name": user.first_name or username,
            "telegram_id": user_id,
            "daily": {"kcal": 0, "protein": 0, "fat": 0, "carbs": 0},
            "steps": 10000,
            "meals": [],
            "variants": {},
        }
        _save_client(new_client)
        client = new_client

        # Повідомлення тренеру
        await ctx.bot.send_message(
            OWNER_ID,
            f"🆕 <b>Новий клієнт у боті</b>\n\n"
            f"Ім'я: <b>{html.escape(user.first_name or '—')}</b>\n"
            f"Username: <b>{html.escape(username)}</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("📋 Завантажити раціон", callback_data=f"c:ration:{slug}"),
                InlineKeyboardButton("👤 Картка", callback_data=f"c:card:{slug}"),
            ]]),
        )

    # Якщо мова ще не вибрана — питаємо (змінити можна будь-коли: /lang або кнопка «🌐»)
    if not client.get("lang"):
        await update.message.reply_text(LANG_PICKER_TEXT, reply_markup=LANG_PICKER_KB)
        return

    await _set_client_commands(ctx.bot, client)
    await _client_home(ctx.bot, client)


_COACH_URL: list = []   # кеш посилання на тренера

async def _coach_url(bot) -> str | None:
    """Посилання «Написати тренеру» — з username тренера в Telegram (якщо він є)."""
    if not _COACH_URL:
        try:
            chat = await bot.get_chat(OWNER_ID)
            _COACH_URL.append(f"https://t.me/{chat.username}" if chat.username else None)
        except Exception:
            return None
    return _COACH_URL[0]

async def _set_client_commands(bot, client: dict):
    """Меню команд клієнта мовою клієнта."""
    try:
        await bot.set_my_commands(
            [BotCommand("start", _t(client, "cmd_start")), BotCommand("plan", _t(client, "cmd_plan")),
             BotCommand("lang", _t(client, "cmd_lang"))],
            scope=BotCommandScopeChat(client["telegram_id"]),
        )
    except Exception as e:
        logger.warning("client commands %s: %s", client.get("telegram_id"), e)

async def _client_home(bot, client: dict, edit_message=None):
    """Головний екран клієнта: стан плану + кнопки (план, мова, тренер)."""
    tg_id = client["telegram_id"]
    name = html.escape(client.get("display_name") or _display(client))
    has_access, _ = _access_status(client)
    rows = []
    if not has_access:
        text = _t(client, "home_noact", name=name)
    elif client.get("meals"):
        text = _t(client, "home_ready", name=name)
        url = _build_url(client)
        rows.append([InlineKeyboardButton(_t(client, "btn_plan"), web_app=WebAppInfo(url=url))])
        await _set_menu_button(bot, tg_id, url, label=_t(client, "btn_plan_menu"))
    else:
        text = _t(client, "home_wait", name=name)
    rows.append([InlineKeyboardButton(_t(client, "btn_lang"), callback_data="clang")])
    coach = await _coach_url(bot)
    if coach:
        rows.append([InlineKeyboardButton(_t(client, "btn_coach"), url=coach)])
    kb = InlineKeyboardMarkup(rows)
    if edit_message is not None:
        try:
            await edit_message.edit_text(text, parse_mode="HTML", reply_markup=kb)
            return
        except Exception:
            pass
    await bot.send_message(tg_id, text, parse_mode="HTML", reply_markup=kb)

def _client_or_none(update: Update) -> dict | None:
    uid = update.effective_user.id if update.effective_user else 0
    return None if uid == OWNER_ID else _get_client_by_tg_id(uid)

async def cmd_plan(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    client = _client_or_none(update)
    if client:
        await _client_home(ctx.bot, client)
    elif update.effective_user.id != OWNER_ID:
        await cmd_start(update, ctx)

async def cmd_lang(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id == OWNER_ID:
        return
    await update.message.reply_text(LANG_PICKER_TEXT, reply_markup=LANG_PICKER_KB)

async def client_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Будь-яке повідомлення клієнта → головний екран з кнопками (щоб не губився)."""
    client = _client_or_none(update)
    if client:
        if not client.get("lang"):
            await update.message.reply_text(LANG_PICKER_TEXT, reply_markup=LANG_PICKER_KB)
        else:
            await _client_home(ctx.bot, client)
    elif update.effective_user.id != OWNER_ID:
        await cmd_start(update, ctx)

# ── /myid ─────────────────────────────────────────────────────────────────────

async def cmd_myid(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твій Telegram ID: <code>{update.effective_user.id}</code>",
        parse_mode="HTML",
    )

# ══════════════════════════════════════════════════════════════════════════════
# ── МЕНЮ ТРЕНЕРА ─────────────────────────────────────────────────────────────
# ══════════════════════════════════════════════════════════════════════════════
#
# Головне меню (кнопки під полем вводу):
#   👥 Клієнти       — список з фільтрами і сторінками → картка клієнта
#   ➕ Новий раціон  — кому завантажити раціон (нові з бота / ще не в боті)
#   🔔 Увага         — що треба зробити: без плану, терміни, помилки в плані
#   🍽 База страв    — глобальна база варіантів (рецепти, фото)
# Пошук: просто напиши в чат ім'я або @username клієнта.
# Будь-яке введення скасовується /cancel або натисканням іншої кнопки меню.

PAGE_SIZE = 8
EXPIRY_WARN_DAYS = 7

BTN_CLIENTS = "👥 Клієнти"
BTN_NEW     = "➕ Новий раціон"
BTN_ATTN    = "🔔 Увага"
BTN_BASE    = "📚 Рецепти"
ADMIN_BUTTONS = (BTN_CLIENTS, BTN_NEW, BTN_ATTN, BTN_BASE)

FILTERS = {
    "all":    "Активні",
    "noplan": "Без плану",
    "exp":    "Терміни",
    "arch":   "🗄 Архів",
}

def _live() -> list[dict]:
    """Клієнти без архівних — з ними тренер працює зараз."""
    return [c for c in _all_clients() if not c.get("archived")]

def _days_left(c: dict) -> int | None:
    exp = c.get("expires_at")
    if not exp:
        return None
    try:
        return (date.fromisoformat(exp) - date.today()).days
    except ValueError:
        return None

def _norm_meal_key(name: str) -> str:
    n = name.lower().strip()
    for base, prefixes in (("сніданок", ("сніданок", "завтрак")), ("обід", ("обід", "обед")),
                           ("вечеря", ("вечеря", "ужин")), ("перекус", ("перекус",))):
        if n.startswith(prefixes):
            return base
    return n

def _plan_issues(c: dict) -> list[str]:
    """Перевірка плану: те, що клієнт побачить з помилкою."""
    meals = c.get("meals") or []
    if not meals:
        return []
    issues = []
    d = c.get("daily") or {}
    total = sum(m.get("kcal", 0) for m in meals)
    if d.get("kcal") and abs(total - d["kcal"]) > 100:
        issues.append(f"сума прийомів {total} ккал ≠ норма {d['kcal']} ккал")
    empty = [m["name"] for m in meals if not m.get("kcal")]
    if empty:
        issues.append("порожні прийоми: " + ", ".join(empty))
    for m in meals:
        calc = m.get("p", 0) * 4 + m.get("f", 0) * 9 + m.get("c", 0) * 4
        if m.get("kcal") and abs(calc - m["kcal"]) > 60:
            issues.append(f"{m['name']}: {m['kcal']} ккал, а з БЖВ виходить {calc}")
    variants = c.get("variants") or {}
    seen: dict[str, int] = {}
    no_vars = []
    for m in meals:
        base = _norm_meal_key(m["name"])
        seen[base] = seen.get(base, 0) + 1
        key = base if seen[base] == 1 else f"{base}_{seen[base]}"
        if not variants.get(key):
            no_vars.append(m["name"])
    if no_vars and any((c.get("variants") or {}).values()):
        issues.append("без варіантів страв: " + ", ".join(no_vars))
    bad_vars = sum(
        1 for vs in variants.values() for v in vs
        if v.get("kcal") and abs(v.get("p", 0) * 4 + v.get("f", 0) * 9 + v.get("c", 0) * 4 - v["kcal"]) > 60
    )
    if bad_vars:
        issues.append(f"{bad_vars} страв(и): ккал не сходяться з БЖВ (>60)")
    return issues

def _status_icon(c: dict) -> str:
    has_access, _ = _access_status(c)
    dl = _days_left(c)
    if not has_access:
        return "⛔"
    if not c.get("meals"):
        return "⚪"
    if not c.get("telegram_id"):
        return "🔗"
    if dl is not None and dl <= EXPIRY_WARN_DAYS:
        return "🟡"
    if _plan_issues(c):
        return "⚠️"
    return "🟢"

def _needs_attention(c: dict) -> bool:
    return _status_icon(c) != "🟢"

def _sort_key(c: dict):
    return _display(c).lstrip("@").casefold()

def _filtered(flt: str) -> list[dict]:
    if flt == "arch":
        return sorted([c for c in _all_clients() if c.get("archived")], key=_sort_key)
    cs = _live()
    if flt == "noplan":
        cs = [c for c in cs if not c.get("meals")]
    elif flt == "exp":
        cs = [c for c in cs if c.get("expires_at") or not _access_status(c)[0]]
        return sorted(cs, key=lambda c: (_days_left(c) if _days_left(c) is not None else 10**6))
    return sorted(cs, key=_sort_key)

def _btn_label(c: dict) -> str:
    label = f"{'🗄' if c.get('archived') else _status_icon(c)} {_display(c)}"
    dl = _days_left(c)
    if dl is not None and dl >= 0:
        label += f" · {dl} д."
    return label[:60]

def _home_text() -> str:
    cs = _live()
    arch = len(_all_clients()) - len(cs)
    active = sum(1 for c in cs if _access_status(c)[0] and c.get("meals"))
    noplan = sum(1 for c in cs if not c.get("meals"))
    attn = sum(1 for c in cs if _needs_attention(c))
    return (
        "<b>Sculpt Nutrition — тренер</b>\n\n"
        f"Клієнтів: <b>{len(cs)}</b> · з планом: <b>{active}</b> · без плану: <b>{noplan}</b>\n"
        f"Потребують уваги: <b>{attn}</b>" + (f" · в архіві: <b>{arch}</b>" if arch else "") + "\n\n"
        "<i>📱 Кабінет тренера — кнопка «Кабінет» зліва від поля вводу: клієнти, статистика, фото, архів.</i>\n"
        "<i>Щоб знайти клієнта — просто напиши його ім'я або @username.</i>\n"
        "<i>📚 Рецепти — спільна бібліотека: клієнти бачать її з грамами під свій прийом.</i>\n"
        "<i>Позначки: 🟢 все ок · ⚪ без плану · 🔗 не відкрив бота · 🟡 термін закінчується · ⛔ доступ закрито · ⚠️ помилка в плані</i>"
    )

def _list_view(flt: str, page: int) -> tuple[str, InlineKeyboardMarkup]:
    cs = _filtered(flt)
    pages = max(1, (len(cs) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, pages - 1))
    chunk = cs[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    rows = [[InlineKeyboardButton(_btn_label(c), callback_data=f"c:card:{c['slug']}")] for c in chunk]
    if pages > 1:
        rows.append([
            InlineKeyboardButton("◀️", callback_data=f"cl:{flt}:{page - 1}") if page > 0
            else InlineKeyboardButton(" ", callback_data="noop"),
            InlineKeyboardButton(f"{page + 1} / {pages}", callback_data="noop"),
            InlineKeyboardButton("▶️", callback_data=f"cl:{flt}:{page + 1}") if page < pages - 1
            else InlineKeyboardButton(" ", callback_data="noop"),
        ])
    rows.append([
        InlineKeyboardButton(("• " if k == flt else "") + v, callback_data=f"cl:{k}:0")
        for k, v in FILTERS.items()
    ])
    title = {"all": "Активні клієнти", "noplan": "Без плану", "exp": "Терміни доступу", "arch": "🗄 Архів"}[flt]
    text = f"👥 <b>{title}</b> ({len(cs)})"
    if not cs:
        text += "\n\nТут поки нікого."
    if flt == "arch":
        text += "\n\n<i>Архівні клієнти не показуються в списках і не отримують нагадувань. Дані й план зберігаються.</i>"
    return text, InlineKeyboardMarkup(rows)

def _card_text(c: dict) -> str:
    _, status = _access_status(c)
    lines = [f"👤 <b>{html.escape(_display(c))}</b>"]
    if c.get("name") and c["name"] != _display(c):
        lines[0] += f"  <i>{html.escape(c['name'])}</i>"
    if c.get("archived"):
        lines.append("🗄 <b>В архіві</b> — не в списках, без нагадувань")
    lines.append("Telegram: " + ("✅ підключений" if c.get("telegram_id") else "❌ ще не відкрив бота"))
    lines.append(f"Доступ: {status}")
    if c.get("goal") in SYSTEMS:
        lines.append(f"Система: {SYSTEMS[c['goal']]['title']}")
    d = c.get("daily") or {}
    if c.get("meals"):
        lines.append(f"КБЖВ: <b>{d.get('kcal', 0)}</b> ккал · Б{d.get('protein', 0)} Ж{d.get('fat', 0)} В{d.get('carbs', 0)}")
        lines.append("Прийоми: " + " · ".join(f"{html.escape(m['name'])} {m['kcal']}" for m in c["meals"]))
        nvar = sum(len(v) for v in (c.get("variants") or {}).values())
        lines.append(f"Страв у плані: {nvar} · Кроки: {c.get('steps', 10000)}")
    else:
        lines.append("План: ⚪ ще не завантажено")
    if c.get("meals") and c.get("telegram_id"):
        prog = _progress_lines(c)
        if prog:
            lines.append(prog)
    issues = _plan_issues(c)
    if issues:
        lines.append("\n⚠️ <b>Перевір план:</b>\n" + "\n".join(f"• {html.escape(i)}" for i in issues))
    return "\n".join(lines)

def _preview_url(slug: str) -> str:
    return f"{MINI_APP_URL}?api={quote(PUBLIC_URL, safe='')}&preview={quote(slug, safe='')}&lang=uk&v={int(_time.time())}"

def _card_kb(c: dict) -> InlineKeyboardMarkup:
    s = c["slug"]
    has_access, _ = _access_status(c)
    rows = [[InlineKeyboardButton("📋 Завантажити раціон" if not c.get("meals") else "📋 Оновити раціон",
                                  callback_data=f"c:ration:{s}"),
             InlineKeyboardButton("🧩 За системою", callback_data=f"c:sys:{s}")]]
    if c.get("meals"):
        rows.append([
            InlineKeyboardButton("📊 КБЖВ",   callback_data=f"c:kbzhv:{s}"),
            InlineKeyboardButton("🍽 Прийоми", callback_data=f"c:meals:{s}"),
            InlineKeyboardButton("🥗 Страви", callback_data=f"c:dishes:{s}"),
            InlineKeyboardButton("👟 Кроки",  callback_data=f"c:steps:{s}"),
        ])
        if PUBLIC_URL:
            rows.append([InlineKeyboardButton("👁 Як бачить клієнт", web_app=WebAppInfo(url=_preview_url(s))),
                         InlineKeyboardButton("📈 Прогрес і фото", web_app=WebAppInfo(url=_preview_url(s) + "&open=progress"))])
        if c.get("telegram_id"):
            rows.append([InlineKeyboardButton("💬 Коментар", callback_data=f"nt:{s}"),
                         InlineKeyboardButton("🔔 План оновлено", callback_data=f"c:notify:{s}")])
    rows.append([
        InlineKeyboardButton("📅 +1 міс", callback_data=f"c:exp1:{s}"),
        InlineKeyboardButton("📅 +3 міс", callback_data=f"c:exp3:{s}"),
        InlineKeyboardButton("📅 Дата",   callback_data=f"c:expdate:{s}"),
        InlineKeyboardButton("♾",        callback_data=f"c:expnone:{s}"),
    ])
    more = [InlineKeyboardButton("⏸ Закрити доступ" if has_access else "▶️ Відкрити доступ",
                                 callback_data=f"c:toggle:{s}")]
    if not c.get("telegram_id"):
        more.append(InlineKeyboardButton("🔗 Запрошення", callback_data=f"c:invite:{s}"))
    rows.append(more)
    rows.append([
        InlineKeyboardButton("✏️ Ім'я",       callback_data=f"c:rename:{s}"),
        InlineKeyboardButton("🆔 Telegram ID", callback_data=f"c:setid:{s}"),
        InlineKeyboardButton("🗑",             callback_data=f"c:del:{s}"),
    ])
    rows.append([InlineKeyboardButton("↩️ Повернути з архіву" if c.get("archived") else "🗄 В архів", callback_data=f"c:arch:{s}")])
    rows.append([InlineKeyboardButton("← До списку", callback_data="cl:arch:0" if c.get("archived") else "cl:all:0")])
    return InlineKeyboardMarkup(rows)

def _attention_view() -> tuple[str, InlineKeyboardMarkup]:
    cs = sorted(_live(), key=_sort_key)
    groups = [
        ("⚪ Без плану",                 [c for c in cs if not c.get("meals")]),
        ("🔗 Не відкрили бота",          [c for c in cs if c.get("meals") and not c.get("telegram_id")]),
        ("🟡 Термін ≤ 7 днів",           [c for c in cs if (_days_left(c) is not None and 0 <= _days_left(c) <= EXPIRY_WARN_DAYS)]),
        ("⛔ Доступ закрито",            [c for c in cs if not _access_status(c)[0]]),
        ("⚠️ Помилки в плані",           [c for c in cs if _plan_issues(c)]),
    ]
    lines, rows, shown = ["🔔 <b>Потребують уваги</b>"], [], set()
    for title, group in groups:
        if not group:
            continue
        lines.append(f"\n{title}: <b>{len(group)}</b>")
        for c in group:
            if c["slug"] in shown or len(rows) >= 40:
                continue
            shown.add(c["slug"])
            rows.append([InlineKeyboardButton(_btn_label(c), callback_data=f"c:card:{c['slug']}")])
    if len(lines) == 1:
        lines.append("\nУсе добре — нічого не треба робити ✅")
    return "\n".join(lines), InlineKeyboardMarkup(rows) if rows else None

def _new_ration_view() -> tuple[str, InlineKeyboardMarkup]:
    waiting = [c for c in sorted(_live(), key=_sort_key) if not c.get("meals")]
    rows = [[InlineKeyboardButton(f"⚪ {_display(c)}", callback_data=f"c:ration:{c['slug']}")] for c in waiting[:30]]
    rows.append([InlineKeyboardButton("🆕 Клієнт ще не в боті", callback_data="new:name")])
    text = (
        "➕ <b>Новий раціон</b>\n\n"
        + (f"Чекають на план ({len(waiting)}) — вони вже відкрили бота:\n" if waiting else "Усі клієнти в боті вже мають план.\n")
        + "\n<i>Щоб оновити раціон комусь іншому — напиши ім'я клієнта і натисни «📋 Оновити раціон».</i>"
    )
    return text, InlineKeyboardMarkup(rows)

def _set_await(ctx, kind: str, slug: str | None = None, **extra):
    ctx.user_data.pop("vg_state", None)
    ctx.user_data["await"] = {"kind": kind, "slug": slug, **extra}

def _clear_await(ctx):
    ctx.user_data.pop("await", None)
    ctx.user_data.pop("vg_state", None)

def _new_slug() -> str:
    """Унікальний ID для клієнта, створеного вручну (ім'я може бути кирилицею)."""
    existing = {c["slug"] for c in _all_clients()}
    while True:
        slug = "c" + base64.b32encode(os.urandom(5)).decode().lower().rstrip("=")
        if slug not in existing:
            return slug

RATION_HELP = (
    "Надішли <b>норму на кожен прийом</b> — по рядку на прийом:\n"
    "<code>Сніданок: 550 ккал | 40Б / 15Ж / 60В\n"
    "Обід №1: 600 ккал | 45Б / 15Ж / 70В\n"
    "Обід №2: 600 ккал | 45Б / 15Ж / 70В\n"
    "Вечеря: 450 ккал | 40Б / 15Ж / 35В</code>\n\n"
    "Цього досить: страви з бази рецептів застосунок сам підбере й перерахує під ці цифри. "
    "Потім натисни <b>👀 Перевірити</b> → <b>✅ Зберегти</b>.\n\n"
    "<i>Хочеш дати клієнту ще й свої страви — додай під прийомом «Варіант 1: Назва», інгредієнти і рядок з ккал та БЖВ "
    "(приклад — «📄 Шаблон»). Можна частинами або файлом .txt.</i>"
)
RATION_TEMPLATE = (
    "Сніданок: 550 ккал | 40Б / 15Ж / 60В\n"
    "Обід №1: 600 ккал | 45Б / 15Ж / 70В\n"
    "Обід №2: 600 ккал | 45Б / 15Ж / 70В\n"
    "Вечеря: 450 ккал | 40Б / 15Ж / 35В"
)
RATION_TEMPLATE_DISHES = (
    "СНІДАНОК\n---\nВаріант 1: Вівсянка + Протеїн + Арахісова паста\n110г вівсяної крупи\n30г протеїну\n25г арахісової пасти\n"
    "Разом: 715 ккал | 40Б / 20Ж / 94В\nПриготування:\n1. Залий вівсянку окропом на 3–5 хв\n2. Додай протеїн і пасту\n\n"
    "ОБІД №1\n---\nВаріант 1: Крупа + Куряча грудка + Овочі\n100г крупи (рис/гречка)\n160г курячого філе\n"
    "Разом: 585 ккал | 38Б / 9Ж / 88В"
)
DISH_HELP = (
    "Надішли страву одним повідомленням:\n"
    "<code>Варіант 1: Назва\nінгредієнт 1\nінгредієнт 2\nРазом: 550 ккал | 45Б / 18Ж / 53В\nПриготування:\n1. Крок\n2. Крок</code>\n\n"
    "<i>«Приготування» — необов'язково. Якщо не вкажеш, рецепт і фото лишаться старі.</i>"
)

def _ration_kb(slug: str | None, with_check: bool = False) -> InlineKeyboardMarkup:
    rows = []
    if with_check:
        rows.append([InlineKeyboardButton("👀 Перевірити", callback_data="r:save")])
    rows.append([InlineKeyboardButton("📄 Шаблон", callback_data="r:tpl")]
                + ([InlineKeyboardButton("📑 Скопіювати з клієнта", callback_data=f"c:copyfrom:{slug}")] if slug else []))
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="r:cancel")])
    return InlineKeyboardMarkup(rows)

def _variant_key(client: dict, i: int) -> str | None:
    seen: dict[str, int] = {}
    for j, m in enumerate(client.get("meals") or []):
        b = _norm_meal_key(m["name"])
        seen[b] = seen.get(b, 0) + 1
        if j == i:
            return b if seen[b] == 1 else f"{b}_{seen[b]}"
    return None

def _ration_preview_text(result: dict, who: str) -> str:
    tmp = {"meals": [], "variants": result["variants"], "daily": result["daily"]}
    lines = [f"👀 <b>Перевір раціон для {who}</b>\n"]
    for mo in result["meals_order"]:
        vs = result["variants"].get(mo["key"], [])
        tmp["meals"].append({"name": mo["label"], "kcal": mo["kcal"], "p": mo["p"], "f": mo["f"], "c": mo["c"]})
        lines.append(f"<b>{html.escape(mo['label'])}</b> — {mo['kcal']} ккал · Б{mo['p']} Ж{mo['f']} В{mo['c']}")
        if not vs:
            lines.append("   <i>страви підбере застосунок з бази рецептів</i>")
        for k, v in enumerate(vs, 1):
            extra = " · 👨‍🍳" if v.get("steps") else ""
            lines.append(f"   {k}. {html.escape(v['name'])} — {v['kcal']} ккал{extra}")
    d = result["daily"]
    total = sum(m["kcal"] for m in tmp["meals"])
    if d:
        lines.append(f"\n📊 Норма дня: <b>{d['kcal']}</b> ккал · Б{d['protein']} Ж{d['fat']} В{d['carbs']}")
    else:
        lines.append(f"\n📊 Підсумку дня в тексті немає — норму порахую з прийомів: <b>{total}</b> ккал")
    probs = list(result.get("warnings") or [])
    if d:
        probs += _plan_issues(tmp)
    else:
        probs += [p for p in _plan_issues({**tmp, "daily": {"kcal": total}}) if not p.startswith("сума прийомів")]
    if probs:
        lines.append("\n⚠️ <b>Зверни увагу:</b>\n" + "\n".join(f"• {html.escape(p)}" for p in probs))
    else:
        lines.append("\n✅ Помилок не знайшов.")
    return "\n".join(lines)

async def _save_ration(update: Update, ctx):
    """Крок 1: розібрати текст і показати попередній перегляд (ще не зберігає)."""
    aw = ctx.user_data.get("await") or {}
    buf = aw.get("buf", "")
    if not buf.strip():
        await _reply(update, "⚠️ Спершу надішли текст раціону (або файл .txt).", _ration_kb(aw.get("slug")))
        return
    result = _parse_variants_text(buf)
    if not result:
        aw["buf"] = ""; aw["parts"] = 0
        await _reply(update, "❌ Не знайшов жодного прийому. Найпростіше — по рядку на прийом, напр. "
                             "«Сніданок: 550 ккал | 40Б / 15Ж / 60В». Надішли текст ще раз — попередній я очистив.",
                     _ration_kb(aw.get("slug")))
        return
    aw["result"] = result
    client = _get_client_by_slug(aw["slug"]) if aw.get("slug") else None
    who = html.escape(_display(client) if client else aw.get("name", "нового клієнта"))
    await _reply(update, _ration_preview_text(result, who), InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Зберегти", callback_data="r:confirm")],
        [InlineKeyboardButton("📝 Надіслати заново", callback_data="r:redo"),
         InlineKeyboardButton("❌ Скасувати", callback_data="r:cancel")],
    ]))

async def _confirm_ration(update: Update, ctx):
    """Крок 2: зберегти розпізнаний раціон."""
    aw = ctx.user_data.get("await") or {}
    result = aw.get("result")
    if aw.get("kind") != "ration" or not result:
        await _reply(update, "Сесія закінчилась — відкрий клієнта і завантаж раціон ще раз.")
        return
    slug = aw.get("slug")
    if slug:
        client = _get_client_by_slug(slug)
        if not client:
            _clear_await(ctx)
            await _reply(update, "Клієнта не знайдено.")
            return
    else:
        client = {"slug": _new_slug(), "name": aw.get("name", "клієнт"), "display_name": aw.get("name", "клієнт"),
                  "telegram_id": None, "steps": 10000, "lang": "uk", "created_at": date.today().isoformat()}
    _apply_ration(client, result)
    _save_client(client)
    _clear_await(ctx)
    total = sum(len(v) for v in result["variants"].values())
    note = (f"✅ Раціон збережено: {len(client['meals'])} прийоми, {total} страв." if total else
            f"✅ Норми збережено: {len(client['meals'])} прийоми. Страви клієнт обиратиме з бази рецептів.")
    if not client.get("telegram_id"):
        note += f"\n\n🔗 Перешли клієнту посилання — план підключиться, щойно він відкриє бота:\n<code>{_build_invite_link(client['slug'])}</code>"
    else:
        note += "\nКлієнт уже бачить новий план. Натисни «🔔 Повідомити», щоб він отримав сповіщення."
    await _show_card(update, client, note)

def _copy_sources(target_slug: str, query: str = "") -> InlineKeyboardMarkup:
    q = query.lstrip("@").casefold()
    cs = [c for c in sorted(_all_clients(), key=_sort_key)
          if c.get("meals") and c["slug"] != target_slug
          and (not q or q in _display(c).lstrip("@").casefold() or q in str(c.get("name", "")).casefold())]
    rows = [[InlineKeyboardButton(f"{_display(c)} · {(c.get('daily') or {}).get('kcal', 0)} ккал · {len(c['meals'])} прий.",
                                  callback_data=f"cpf:{c['slug']}")] for c in cs[:25]]
    rows.append([InlineKeyboardButton("← Назад", callback_data=f"c:ration:{target_slug}")])
    return InlineKeyboardMarkup(rows)

async def _dish_list(update: Update, client: dict, i: int):
    key = _variant_key(client, i)
    m = client["meals"][i]
    vs = (client.get("variants") or {}).get(key, [])
    s = client["slug"]
    rows = [[InlineKeyboardButton(f"{k + 1}. {v['name'][:38]} · {v.get('kcal', 0)}", callback_data=f"c:dv{i}x{k}:{s}")]
            for k, v in enumerate(vs)]
    rows.append([InlineKeyboardButton("➕ Додати страву", callback_data=f"c:de{i}xn:{s}")])
    rows.append([InlineKeyboardButton("← Прийоми", callback_data=f"c:dishes:{s}")])
    await _reply(update, f"🥗 <b>{html.escape(_display(client))}</b> · {html.escape(m['name'])} — {m['kcal']} ккал "
                         f"(Б{m['p']} Ж{m['f']} В{m['c']})\n\nСтрав: {len(vs)}. Обери страву, щоб переглянути, замінити чи видалити.",
                 InlineKeyboardMarkup(rows))

def _apply_ration(client: dict, result: dict):
    """Записує розпізнаний раціон у клієнта: варіанти, прийоми, КБЖВ, фото/рецепти з бази."""
    global_db = _load_variants()
    by_name = {gv["name"].strip().lower(): gv for lst in global_db.values() for gv in lst}
    photos_by_mt = {k: [gv.get("photo") for gv in lst] for k, lst in global_db.items()}
    for mt_key, var_list in result["variants"].items():
        position_photos = photos_by_mt.get(mt_key.split("_")[0], [])
        for i, v in enumerate(var_list):
            gv = by_name.get(v["name"].strip().lower())
            if gv:
                for f in ("steps", "note", "photo"):
                    if gv.get(f):
                        v[f] = gv[f]
            if not v.get("photo") and i < len(position_photos) and position_photos[i]:
                v["photo"] = position_photos[i]
    old_times = {m["name"].lower(): m.get("time", "") for m in client.get("meals", [])}
    n = len(result["meals_order"])
    meals = []
    for i, mo in enumerate(result["meals_order"]):
        time = old_times.get(mo["label"].lower()) or (
            MEAL_DEFAULTS[n][i][1] if n in MEAL_DEFAULTS and i < len(MEAL_DEFAULTS[n]) else "")
        meals.append({"name": mo["label"], "time": time,
                      "kcal": mo["kcal"], "p": mo["p"], "f": mo["f"], "c": mo["c"]})
    client["variants"] = result["variants"]
    client["meals"] = meals
    client["daily"] = result["daily"] or {
        "kcal": sum(m["kcal"] for m in meals), "protein": sum(m["p"] for m in meals),
        "fat": sum(m["f"] for m in meals), "carbs": sum(m["c"] for m in meals),
    }

async def _reply(update: Update, text: str, kb=None):
    """Відповідь: редагує повідомлення для кнопок, нове повідомлення для тексту."""
    q = update.callback_query
    if q:
        try:
            await q.edit_message_text(text, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)
            return
        except Exception as e:
            if "not modified" in str(e).lower():
                return
    msg = update.effective_message
    await msg.reply_text(text, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)

async def _show_card(update: Update, client: dict, note: str = ""):
    text = (note + "\n\n" if note else "") + _card_text(client)
    await _reply(update, text, _card_kb(client))

async def _show_home(update: Update, ctx):
    _clear_await(ctx)
    await update.effective_message.reply_text(_home_text(), parse_mode="HTML", reply_markup=ADMIN_KB)

async def admin_menu_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Кнопки головного меню (під полем вводу)."""
    if not _is_owner(update):
        return
    _clear_await(ctx)
    t = update.message.text
    if t == BTN_CLIENTS:
        text, kb = _list_view("all", 0)
    elif t == BTN_NEW:
        text, kb = _new_ration_view()
    elif t == BTN_ATTN:
        text, kb = _attention_view()
    else:
        text, kb = _lib_menu()
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=kb)

async def cmd_clients(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _is_owner(update):
        return
    _clear_await(ctx)
    text, kb = _list_view("all", 0)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=kb)

async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _is_owner(update):
        return
    _clear_await(ctx)
    await update.message.reply_text("Скасовано.", reply_markup=ADMIN_KB)

QUICK_NOTES = [
    ("👍 Бачу, молодець!", "👍 Вижу, молодец!"),
    ("🔥 Супер тиждень — так тримати!", "🔥 Супер неделя — так держать!"),
    ("💪 Не здавайся, повертаємось у план з наступного прийому.", "💪 Не сдавайся, возвращаемся в план со следующего приёма."),
    ("⚖️ Не забувай записувати вагу — так я бачу твою динаміку.", "⚖️ Не забывай записывать вес — так я вижу твою динамику."),
]
NOTE_TITLE = {"uk": "💬 <b>Тренер:</b>", "ru": "💬 <b>Тренер:</b>"}

async def _send_coach_note(bot, client: dict, text: str) -> bool:
    """Коментар тренера: зберігаємо (видно в застосунку) і надсилаємо клієнту в бот."""
    client["coach_note"] = {"text": text[:600], "at": _now_local().isoformat(timespec="minutes")}
    _save_client(client)
    if not client.get("telegram_id"):
        return False
    lang = "ru" if client.get("lang") == "ru" else "uk"
    try:
        await bot.send_message(client["telegram_id"], f"{NOTE_TITLE[lang]}\n{html.escape(text[:600])}", parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(REMIND_TEXTS[lang]["btn"], web_app=WebAppInfo(url=_build_url(client)))]]))
        return True
    except Exception as e:
        logger.warning("coach note %s: %s", client["slug"], e)
        return False

def _note_menu(client: dict) -> tuple[str, InlineKeyboardMarkup]:
    lang = 1 if client.get("lang") == "ru" else 0
    rows = [[InlineKeyboardButton(q[lang][:60], callback_data=f"ntq:{i}:{client['slug']}")] for i, q in enumerate(QUICK_NOTES)]
    rows.append([InlineKeyboardButton("← Картка", callback_data=f"c:card:{client['slug']}")])
    text = (f"💬 <b>Коментар для {html.escape(_display(client))}</b>\n\n"
            "Напиши свій текст повідомленням — або обери готовий нижче.\n"
            "Клієнт отримає його в боті й побачить у застосунку.")
    return text, InlineKeyboardMarkup(rows)

async def admin_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE, data: str) -> bool:
    """Нові кнопки меню тренера. Повертає True, якщо кнопку оброблено."""
    if data == "noop":
        return True
    if data.startswith("nt:") or data.startswith("ntq:"):
        parts = data.split(":")
        client = _get_client_by_slug(parts[-1])
        if not client:
            await _reply(update, "Клієнта не знайдено."); return True
        if parts[0] == "nt":
            _set_await(ctx, "note", client["slug"])
            text, kb = _note_menu(client)
            # під фото тарілки — нове повідомлення, щоб фото лишилось у чаті
            if update.callback_query and update.callback_query.message and update.callback_query.message.photo:
                await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=kb)
            else:
                await _reply(update, text, kb)
            return True
        n = int(parts[1]) if parts[1].isdigit() else 0
        if not 0 <= n < len(QUICK_NOTES):
            return True
        _clear_await(ctx)
        q = QUICK_NOTES[n][1 if client.get("lang") == "ru" else 0]
        ok = await _send_coach_note(ctx.bot, client, q)
        msg = f"✅ Надіслано {html.escape(_display(client))}: {html.escape(q)}" if ok else "⚠️ Не вдалося надіслати (клієнт не підключив бота?)"
        await update.effective_message.reply_text(msg, parse_mode="HTML")
        return True
    if data.startswith("lb:"):
        return await lib_callback(update, ctx, data)
    if data == "attn":
        text, kb = _attention_view()
        await _reply(update, text, kb)
        return True
    if data.startswith("cl:"):
        _clear_await(ctx)
        _, flt, page = data.split(":", 2)
        text, kb = _list_view(flt if flt in FILTERS else "all", int(page))
        await _reply(update, text, kb)
        return True
    if data == "new:name":
        _set_await(ctx, "newname")
        await _reply(update, "🆕 <b>Новий клієнт</b>\n\nЯк звати клієнта? (як ти його бачитимеш у списку)")
        return True
    if data.startswith("r:"):
        aw = ctx.user_data.get("await") or {}
        if data == "r:tpl":
            await update.effective_message.reply_text(
                "📄 <b>Тільки норми</b> (страви підбере застосунок) — скопіюй, заміни цифри й надішли:\n\n<code>" + html.escape(RATION_TEMPLATE) + "</code>"
                "\n\n📄 <b>З власними стравами</b> (необов'язково):\n\n<code>" + html.escape(RATION_TEMPLATE_DISHES) + "</code>",
                parse_mode="HTML")
            return True
        if data == "r:cancel" or aw.get("kind") != "ration":
            slug_back = aw.get("slug")
            _clear_await(ctx)
            c = _get_client_by_slug(slug_back) if slug_back else None
            if c:
                await _show_card(update, c, "Скасовано.")
            else:
                await _reply(update, "Скасовано.")
            return True
        if data == "r:redo":
            aw.update(buf="", parts=0, result=None)
            await _reply(update, "📝 Надішли текст раціону заново (або файл .txt).", _ration_kb(aw.get("slug")))
            return True
        if data == "r:confirm":
            await _confirm_ration(update, ctx)
            return True
        await _save_ration(update, ctx)
        return True
    if data.startswith("cpf:") or data.startswith("cpok:"):
        aw = ctx.user_data.get("await") or {}
        target = _get_client_by_slug(aw.get("slug") or "") if aw.get("kind") == "copy" else None
        src = _get_client_by_slug(data.split(":", 1)[1])
        if not target or not src:
            await _reply(update, "Сесія закінчилась — відкрий клієнта ще раз.")
            return True
        if data.startswith("cpf:"):
            d = src.get("daily") or {}
            nvar = sum(len(v) for v in (src.get("variants") or {}).values())
            await _reply(update, f"📑 Скопіювати раціон <b>{html.escape(_display(src))}</b> → <b>{html.escape(_display(target))}</b>?\n\n"
                                 f"{d.get('kcal', 0)} ккал · Б{d.get('protein', 0)} Ж{d.get('fat', 0)} В{d.get('carbs', 0)}\n"
                                 + "\n".join(f"• {html.escape(m['name'])} — {m['kcal']} ккал" for m in src["meals"])
                                 + f"\nСтрав: {nvar}\n\n<i>Поточний раціон {html.escape(_display(target))} буде замінено. Потім можна підправити КБЖВ і страви в картці.</i>",
                         InlineKeyboardMarkup([[InlineKeyboardButton("✅ Скопіювати", callback_data=f"cpok:{src['slug']}")],
                                               [InlineKeyboardButton("← Інший клієнт", callback_data=f"c:copyfrom:{target['slug']}")]]))
        else:
            import copy as _copy
            for f in ("meals", "variants", "daily"):
                target[f] = _copy.deepcopy(src.get(f))
            _save_client(target)
            _clear_await(ctx)
            await _show_card(update, target, f"✅ Раціон скопійовано з {html.escape(_display(src))}.")
        return True
    if not data.startswith("c:"):
        return False

    _, action, slug = data.split(":", 2)
    client = _get_client_by_slug(slug)
    if not client:
        await _reply(update, "Клієнта не знайдено (можливо, видалений).")
        return True
    name = html.escape(_display(client))

    if action == "card":
        _clear_await(ctx)
        await _show_card(update, client)
    elif action == "ration":
        _set_await(ctx, "ration", slug, buf="")
        await _reply(update, f"📋 <b>Раціон для {name}</b>\n\n" + RATION_HELP, _ration_kb(slug))
    elif action == "sys":
        _clear_await(ctx)
        await _reply(update, f"🧩 <b>План за системою для {name}</b>\n\nОбери ціль — я розподілю КБЖВ по прийомах за твоїми правилами, "
                             "а клієнт обиратиме рецепти з бібліотеки з грамами під кожен прийом.\n\n"
                             "• <b>Сушка</b> — 3 прийоми, вечеря майже без вуглеводів\n• <b>Набір</b> — 4 прийоми, останній — білковий\n"
                             "• <b>Підтримка</b> — 3 прийоми, рівномірніше",
                     InlineKeyboardMarkup([[InlineKeyboardButton("🔥 Сушка", callback_data=f"c:sysgcut:{slug}"),
                                            InlineKeyboardButton("💪 Набір", callback_data=f"c:sysgmass:{slug}"),
                                            InlineKeyboardButton("⚖️ Підтримка", callback_data=f"c:sysgkeep:{slug}")],
                                           [InlineKeyboardButton("← Картка", callback_data=f"c:card:{slug}")]]))
    elif action.startswith("sysg") and action[4:] in SYSTEMS:
        goal = action[4:]
        _set_await(ctx, "sysk", slug, goal=goal)
        d = client.get("daily") or {}
        rows = []
        if d.get("kcal"):
            rows.append([InlineKeyboardButton(f"Поточна норма: {d['kcal']} · Б{d['protein']} Ж{d['fat']} В{d['carbs']}", callback_data=f"c:sysu{goal}:{slug}")])
        rows.append([InlineKeyboardButton("← Назад", callback_data=f"c:sys:{slug}")])
        await _reply(update, f"🧩 {SYSTEMS[goal]['title']}\n\nНадішли денну норму: <code>ккал білок жир вуглеводи</code>, наприклад <code>2100 160 60 230</code>",
                     InlineKeyboardMarkup(rows))
    elif action.startswith("sysu") and action[4:] in SYSTEMS:
        goal = action[4:]
        d = client.get("daily") or {}
        _set_await(ctx, "sysok", slug, goal=goal, daily=d)
        await _reply(update, _system_preview(client, goal, d),
                     InlineKeyboardMarkup([[InlineKeyboardButton("✅ Застосувати", callback_data=f"c:sysok:{slug}")],
                                           [InlineKeyboardButton("← Назад", callback_data=f"c:sys:{slug}")]]))
    elif action == "sysok":
        aw = ctx.user_data.get("await") or {}
        if aw.get("kind") != "sysok" or aw.get("slug") != slug:
            await _reply(update, "Сесія закінчилась — почни ще раз."); return True
        goal, d = aw["goal"], aw["daily"]
        client["goal"] = goal
        client["daily"] = {"kcal": d["kcal"], "protein": d["protein"], "fat": d["fat"], "carbs": d["carbs"]}
        client["meals"] = _system_meals(goal, d)
        client["variants"] = {}
        _save_client(client)
        _clear_await(ctx)
        await _show_card(update, client, f"✅ План зібрано: {SYSTEMS[goal]['title']}. Клієнт бачить рецепти бібліотеки з грамами під кожен прийом.")
    elif action == "copyfrom":
        _set_await(ctx, "copy", slug)
        await _reply(update, f"📑 <b>Звідки скопіювати раціон для {name}?</b>\n\nОбери клієнта або напиши частину імені.",
                     _copy_sources(slug))
    elif action == "dishes":
        _clear_await(ctx)
        rows = [[InlineKeyboardButton(f"{m['name']} · {len((client.get('variants') or {}).get(_variant_key(client, i), []))} страв",
                                      callback_data=f"c:dm{i}:{slug}")] for i, m in enumerate(client.get("meals") or [])]
        rows.append([InlineKeyboardButton("← Картка", callback_data=f"c:card:{slug}")])
        await _reply(update, f"🥗 <b>{name}</b> — страви в плані. Обери прийом:", InlineKeyboardMarkup(rows))
    elif action[:2] in ("dm", "dv", "de", "dd", "dk") and action[2:3].isdigit():
        kind2, rest = action[:2], action[2:]
        i, k = (rest.split("x") + [None])[:2]
        i = int(i)
        meals = client.get("meals") or []
        if i >= len(meals):
            await _show_card(update, client)
            return True
        key = _variant_key(client, i)
        vs = (client.get("variants") or {}).get(key, [])
        if kind2 == "dm":
            _clear_await(ctx)
            await _dish_list(update, client, i)
            return True
        if k == "n" and kind2 == "de":
            _set_await(ctx, "dish", slug, idx=i, k=None)
            await _reply(update, f"➕ Нова страва для «{html.escape(meals[i]['name'])}».\n\n" + DISH_HELP,
                         InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:dm{i}:{slug}")]]))
            return True
        k = int(k)
        if k >= len(vs):
            await _dish_list(update, client, i)
            return True
        v = vs[k]
        if kind2 == "dv":
            steps = "\n".join(f"{n}. {html.escape(st)}" for n, st in enumerate(v.get("steps") or [], 1))
            await _reply(update, f"🥗 <b>{html.escape(v['name'])}</b>\n"
                                 + "\n".join(f"• {html.escape(str(x if not isinstance(x, dict) else x.get('name', '')))}" for x in v.get("ingredients") or [])
                                 + f"\n\n{v.get('kcal', 0)} ккал · Б{v.get('p', 0)} Ж{v.get('f', 0)} В{v.get('c', 0)}"
                                 + (f"\n\n👨‍🍳 Рецепт:\n{steps}" if steps else "") + ("\n📷 є фото" if v.get("photo") else ""),
                         InlineKeyboardMarkup([[InlineKeyboardButton("✏️ Замінити", callback_data=f"c:de{i}x{k}:{slug}"),
                                                InlineKeyboardButton("🗑 Видалити", callback_data=f"c:dd{i}x{k}:{slug}")],
                                               [InlineKeyboardButton("← Страви", callback_data=f"c:dm{i}:{slug}")]]))
        elif kind2 == "de":
            _set_await(ctx, "dish", slug, idx=i, k=k)
            await _reply(update, f"✏️ Заміна «{html.escape(v['name'])}».\n\n" + DISH_HELP,
                         InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:dv{i}x{k}:{slug}")]]))
        elif kind2 == "dd":
            await _reply(update, f"🗑 Видалити страву «{html.escape(v['name'])}» з плану {name}?",
                         InlineKeyboardMarkup([[InlineKeyboardButton("✅ Так, видалити", callback_data=f"c:dk{i}x{k}:{slug}"),
                                                InlineKeyboardButton("← Ні", callback_data=f"c:dv{i}x{k}:{slug}")]]))
        elif kind2 == "dk":
            vs.pop(k)
            _save_client(client)
            await _dish_list(update, client, i)
    elif action == "kbzhv":
        d = client.get("daily") or {}
        _set_await(ctx, "kbzhv", slug)
        await _reply(update, f"📊 <b>{name}</b> — зараз: <code>{d.get('kcal', 0)} {d.get('protein', 0)} {d.get('fat', 0)} {d.get('carbs', 0)}</code>\n\n"
                             "Надішли нові: <code>ккал білок жир вуглеводи</code>",
                     InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:card:{slug}")]]))
    elif action == "steps":
        _set_await(ctx, "steps", slug)
        await _reply(update, f"👟 <b>{name}</b> — зараз: <b>{client.get('steps', 10000)}</b> кроків.\n\nНадішли нову кількість:",
                     InlineKeyboardMarkup([
                         [InlineKeyboardButton(str(n), callback_data=f"c:steps{n}:{slug}") for n in (7000, 8000, 10000, 12000)],
                         [InlineKeyboardButton("← Назад", callback_data=f"c:card:{slug}")]]))
    elif action.startswith("steps") and action[5:].isdigit():
        client["steps"] = int(action[5:])
        _save_client(client)
        await _show_card(update, client, f"✅ Кроки: {client['steps']}")
    elif action == "meals":
        _clear_await(ctx)
        rows = [[InlineKeyboardButton(f"{m['name']} · {m['kcal']} ккал", callback_data=f"c:meal{i}:{slug}")]
                for i, m in enumerate(client.get("meals", []))]
        rows.append([InlineKeyboardButton("← Назад", callback_data=f"c:card:{slug}")])
        await _reply(update, f"🍽 <b>{name}</b> — який прийом змінити?", InlineKeyboardMarkup(rows))
    elif action.startswith("meal") and action[4:].isdigit():
        i = int(action[4:])
        meals = client.get("meals", [])
        if i >= len(meals):
            await _show_card(update, client)
            return True
        m = meals[i]
        _set_await(ctx, "meal", slug, idx=i)
        await _reply(update, f"🍽 <b>{html.escape(m['name'])}</b> — зараз: <code>{m['kcal']} {m['p']} {m['f']} {m['c']}</code> · час: {m.get('time') or '—'}\n\n"
                             "Надішли: <code>ккал білок жир вуглеводи</code>\n"
                             "або з назвою: <code>Сніданок | 715 40 20 94</code>\n"
                             "або час: <code>час 08:00-09:00</code>",
                     InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:meals:{slug}")]]))
    elif action in ("exp1", "exp3"):
        months = 1 if action == "exp1" else 3
        base = date.today()
        dl = _days_left(client)
        if dl is not None and dl > 0:
            base = date.fromisoformat(client["expires_at"])  # продовжуємо від поточної дати закінчення
        client["expires_at"] = (base + timedelta(days=30 * months)).isoformat()
        client["active"] = True
        _save_client(client)
        await _show_card(update, client, f"✅ Доступ до {client['expires_at']}")
    elif action == "expnone":
        client["expires_at"] = None
        client["active"] = True
        _save_client(client)
        await _show_card(update, client, "✅ Доступ без терміну")
    elif action == "expdate":
        _set_await(ctx, "expdate", slug)
        sample = (date.today() + timedelta(days=60)).strftime("%d.%m.%Y")
        await _reply(update, f"📅 <b>{name}</b> — до якої дати відкрити доступ?\n\nНапиши дату, наприклад <code>{sample}</code>",
                     InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:card:{slug}")]]))
    elif action == "arch":
        client["archived"] = not client.get("archived")
        _save_client(client)
        await _show_card(update, client, "🗄 Перенесено в архів" if client["archived"] else "↩️ Повернуто до активних")
    elif action == "toggle":
        has_access, _ = _access_status(client)
        if has_access:
            client["active"] = False
        else:
            client["active"] = True
            dl = _days_left(client)
            if dl is not None and dl < 0:
                client["expires_at"] = None  # термін минув — відкриваємо без терміну, далі можна поставити +1 міс
        _save_client(client)
        await _show_card(update, client, "⏸ Доступ закрито" if has_access else "▶️ Доступ відкрито")
    elif action == "notify":
        try:
            ok = await _send_plan(ctx.bot, client)
            note = "✅ Клієнту надіслано повідомлення з кнопкою плану" if ok else "⚠️ У клієнта немає Telegram ID"
        except Exception as e:
            note = f"⚠️ Не вдалося надіслати: {html.escape(str(e))}"
        await _show_card(update, client, note)
    elif action == "invite":
        invite = _build_invite_link(slug.lstrip("@"))
        await _reply(update, f"🔗 <b>{name}</b> — перешли клієнту це посилання. Коли він відкриє бота, план підключиться сам:\n\n<code>{invite}</code>",
                     InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:card:{slug}")]]))
    elif action == "rename":
        _set_await(ctx, "rename", slug)
        await _reply(update, f"✏️ Нове ім'я для <b>{name}</b>:",
                     InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:card:{slug}")]]))
    elif action == "setid":
        _set_await(ctx, "setid", slug)
        await _reply(update, f"🆔 <b>{name}</b> — надішли Telegram ID клієнта (число).\n"
                             "<i>Зазвичай не потрібно: ID підключається сам, коли клієнт відкриває бота за запрошенням.</i>",
                     InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:card:{slug}")]]))
    elif action == "del":
        await _reply(update, f"🗑 Видалити <b>{name}</b> разом з планом?\n\nЦе не можна скасувати.",
                     InlineKeyboardMarkup([[
                         InlineKeyboardButton("✅ Так, видалити", callback_data=f"c:delok:{slug}"),
                         InlineKeyboardButton("← Ні", callback_data=f"c:card:{slug}")]]))
    elif action == "delok":
        db = _load_db()
        db["clients"] = [c for c in db["clients"] if c["slug"] != slug]
        _save_db(db)
        text, kb = _list_view("all", 0)
        await _reply(update, f"🗑 {name} видалено.\n\n" + text, kb)
    else:
        return False
    return True

# ── 📚 Бібліотека рецептів (меню тренера) ────────────────────────────────────

LIB_MEALS = [("сніданок", "Сніданок"), ("обід", "Обід"), ("вечеря", "Вечеря"), ("перекус", "Перекус")]
LIB_PAGE = 10
LIB_ADD_HELP = (
    "➕ <b>Новий рецепт</b>\n\nНадішли одним повідомленням: назва, інгредієнти з грамами, за бажанням — приготування.\n"
    "Грами — для будь-якої порції: клієнтам я сам підгоню під їхній прийом.\n\n"
    "<code>Курка з булгуром і овочами\n150г курячого філе\n80г булгуру\n1 ч.л. оливкової олії\n"
    "огірок, помідори — без кбжу\nПриготування:\n1. Відвари булгур\n2. Обсмаж курку</code>"
)

def _lib_index() -> tuple[dict, list]:
    prods, recs = _load_library()
    return {p["id"]: p for p in prods}, recs

def _lib_menu() -> tuple[str, InlineKeyboardMarkup]:
    _, recs = _lib_index()
    vis = sum(1 for r in recs if r.get("visible", True))
    rev = sum(1 for r in recs if r.get("review"))
    text = (f"📚 <b>Бібліотека рецептів</b>\n\nРецептів: <b>{len(recs)}</b> · бачать клієнти: <b>{vis}</b>"
            + (f" · ⚠️ перевір: <b>{rev}</b>" if rev else "")
            + "\n\n<i>Клієнт бачить рецепти у своєму прийомі («Ще рецепти») — грами вже підігнані під його КБЖВ.</i>")
    nph = sum(1 for r in recs if not r.get("photo"))
    rows = [[InlineKeyboardButton("📋 Усі рецепти", callback_data="lb:list:0")]]
    if nph:
        rows.append([InlineKeyboardButton(f"📷 Без фото ({nph})", callback_data="lb:nophoto:0")])
    if rev:
        rows.append([InlineKeyboardButton(f"⚠️ Перевірити ({rev})", callback_data="lb:rev:0")])
    rows += [[InlineKeyboardButton("➕ Додати рецепт", callback_data="lb:add"),
              InlineKeyboardButton("🥫 Продукти", callback_data="lb:prods")],
             [InlineKeyboardButton("🍽 Стара база страв (фото/рецепти)", callback_data="vg:menu")]]
    return text, InlineKeyboardMarkup(rows)

def _lib_list(mode: str, page: int) -> tuple[str, InlineKeyboardMarkup]:
    _, recs = _lib_index()
    lst = [r for r in recs if (mode != "rev" or r.get("review")) and (mode != "nophoto" or not r.get("photo"))]
    lst.sort(key=lambda r: r["name"].lower())
    pages = max(1, (len(lst) + LIB_PAGE - 1) // LIB_PAGE)
    page = max(0, min(page, pages - 1))
    rows = [[InlineKeyboardButton(f"{'⚠️ ' if r.get('review') else ''}{'' if r.get('visible', True) else '🙈 '}{r['name'][:48]}",
                                  callback_data=f"lb:r:{r['id']}")] for r in lst[page * LIB_PAGE:(page + 1) * LIB_PAGE]]
    if pages > 1:
        rows.append([InlineKeyboardButton("◀️", callback_data=f"lb:{mode}:{page - 1}") if page else InlineKeyboardButton(" ", callback_data="noop"),
                     InlineKeyboardButton(f"{page + 1} / {pages}", callback_data="noop"),
                     InlineKeyboardButton("▶️", callback_data=f"lb:{mode}:{page + 1}") if page < pages - 1 else InlineKeyboardButton(" ", callback_data="noop")])
    rows.append([InlineKeyboardButton("← Бібліотека", callback_data="lb:menu")])
    title = {"rev": "⚠️ Рецепти на перевірку", "nophoto": "📷 Рецепти без фото"}.get(mode, "📋 Усі рецепти")
    hint = ("\n\n<i>Тут КБЖВ, пораховане з таблиці продуктів, помітно відрізняється від того, що було в страві. "
            "Перевір грами або значення продукту — або просто прибери позначку.</i>") if mode == "rev" else (
        "\n\n<i>Відкрий рецепт → «📷 Додати фото» → надішли фото страви. Клієнти побачать його одразу.</i>" if mode == "nophoto" else "")
    return f"{title} ({len(lst)}){hint}", InlineKeyboardMarkup(rows)

def _lib_card(rid: str) -> tuple[str, InlineKeyboardMarkup] | None:
    pb, recs = _lib_index()
    r = next((x for x in recs if x["id"] == rid), None)
    if not r:
        return None
    lines = [f"📚 <b>{html.escape(r['name'])}</b>",
             "Прийоми: " + (", ".join(dict(LIB_MEALS).get(m, m) for m in r.get("meals") or []) or "будь-які"),
             "Бачать клієнти: " + ("✅ так" if r.get("visible", True) else "🙈 ні"),
             "Фото: " + ("✅ є" if r.get("photo") else "немає"), "", "<b>Базова порція</b> (клієнтам масштабується):"]
    for it in r.get("ingredients") or []:
        pr = pb.get(it.get("p"))
        if pr and it.get("g"):
            qty = f"{int(it['pcs']) if it.get('pcs') else ''} шт" if it.get("pcs") else f"{round(it['g'])} г"
            lines.append(f"• {qty} — {html.escape(it['n'])} <i>({html.escape(pr['uk'])}, {pr['role']})</i>")
        else:
            lines.append(f"• {html.escape(it['n'])} <i>(без КБЖВ)</i>")
    m = recipe_macros(r.get("ingredients") or [], pb)
    lines.append(f"\nЗа таблицею продуктів: <b>{m['kcal']}</b> ккал · Б{m['p']} Ж{m['f']} В{m['c']}")
    st = r.get("stated")
    if st:
        lines.append(f"Було в страві: {st.get('kcal')} ккал · Б{st.get('p')} Ж{st.get('f')} В{st.get('c')}")
    if r.get("steps"):
        lines.append("\n👨‍🍳 " + " → ".join(html.escape(s) for s in r["steps"][:6])[:600])
    rows = [[InlineKeyboardButton("🙈 Сховати від клієнтів" if r.get("visible", True) else "👁 Показати клієнтам", callback_data=f"lb:vis:{rid}")],
            [InlineKeyboardButton("🍽 Прийоми", callback_data=f"lb:meals:{rid}"),
             InlineKeyboardButton("📷 Замінити фото" if r.get("photo") else "📷 Додати фото", callback_data=f"lb:photo:{rid}")]
            + ([InlineKeyboardButton("✅ Перевірено", callback_data=f"lb:ok:{rid}")] if r.get("review") else []),
            [InlineKeyboardButton("🗑 Видалити", callback_data=f"lb:del:{rid}"), InlineKeyboardButton("← Список", callback_data="lb:list:0")]]
    return "\n".join(lines)[:4000], InlineKeyboardMarkup(rows)

def _lib_meals_kb(selected: list, prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(("✅ " if code in selected else "") + label, callback_data=f"{prefix}{code}")
                                  for code, label in LIB_MEALS]])

def _parse_library_recipe(text: str, products: list) -> dict | None:
    lines = [l.strip() for l in text.replace("\r\n", "\n").split("\n") if l.strip()]
    if len(lines) < 2:
        return None
    name = re.sub(r"^(?:варіант|вариант)\s*\d*\s*[:.)\-–—]?\s*", "", lines[0], flags=re.I).strip() or "Рецепт"
    steps, ings, in_steps = [], [], False
    for l in lines[1:]:
        if re.match(r"^(приготування|приготовление|рецепт|як приготувати|как приготовить)\s*:?\s*$", l, re.I):
            in_steps = True; continue
        if in_steps:
            steps.append(re.sub(r"^\s*(\d+[.)]|[-•*])\s*", "", l)); continue
        if re.search(r"(разом|итого|всього|всего)\s*:", l, re.I):
            continue
        ings += parse_ingredient_line(l, products)
    if not any(i.get("p") for i in ings):
        return None
    return {"name": name, "ingredients": ings, "steps": steps}

async def lib_callback(update: Update, ctx, data: str) -> bool:
    if data == "lb:menu":
        _clear_await(ctx)
        text, kb = _lib_menu(); await _reply(update, text, kb); return True
    if data.startswith("lb:list:") or data.startswith("lb:rev:") or data.startswith("lb:nophoto:"):
        _, mode, page = data.split(":")
        text, kb = _lib_list(mode, int(page)); await _reply(update, text, kb); return True
    if data == "lb:prods":
        prods, _ = _load_library()
        names = {"protein": "Білок", "carb": "Вуглеводи", "fat": "Жири", "fixed": "Соуси"}
        out = ["🥫 <b>Продукти</b> (на 100 г: ккал · Б/Ж/В)\n<i>Значення стандартні довідкові. Щоб змінити — напиши мені в чат Claude Code, я оновлю таблицю.</i>"]
        for role, title in names.items():
            out.append(f"\n<b>{title}</b>")
            out += [f"• {html.escape(p['uk'])} — {p['kcal']} · {p['p']}/{p['f']}/{p['c']}" for p in prods if p["role"] == role]
        await _reply(update, "\n".join(out)[:4000], InlineKeyboardMarkup([[InlineKeyboardButton("← Бібліотека", callback_data="lb:menu")]]))
        return True
    if data == "lb:add":
        _set_await(ctx, "libadd")
        await _reply(update, LIB_ADD_HELP, InlineKeyboardMarkup([[InlineKeyboardButton("← Бібліотека", callback_data="lb:menu")]]))
        return True
    if data.startswith("lb:newmeal:") or data == "lb:save":
        aw = ctx.user_data.get("await") or {}
        draft = aw.get("draft")
        if aw.get("kind") != "libadd" or not draft:
            await _reply(update, "Сесія закінчилась — додай рецепт ще раз."); return True
        if data == "lb:save":
            prods, recs = _load_library()
            taken = {r["id"] for r in recs}
            rec = {"id": _slug_id(draft["name"] + str(_time.time()), taken), "name": draft["name"], "meals": draft.get("meals") or [],
                   "ingredients": draft["ingredients"], "steps": draft["steps"], "note": None, "photo": None,
                   "visible": True, "review": False}
            if not _save_library_recipes(recs + [rec]):
                await _reply(update, "❌ Не вдалося зберегти — спробуй ще раз."); return True
            _clear_await(ctx)
            card = _lib_card(rec["id"])
            await _reply(update, "✅ Рецепт додано — клієнти вже бачать його зі своїми грамами.\n\n" + card[0], card[1]); return True
        code = data.split(":", 2)[2]
        ms = draft.setdefault("meals", [])
        ms.remove(code) if code in ms else ms.append(code)
        await _reply(update, _lib_draft_text(draft), _lib_draft_kb(draft)); return True
    if not data.startswith("lb:"):
        return False
    _, action, rid = data.split(":", 2)
    prods, recs = _load_library()
    r = next((x for x in recs if x["id"] == rid.split("|", 1)[0]), None)
    if not r:
        await _reply(update, "Рецепт не знайдено."); return True
    if action == "r":
        card = _lib_card(rid); await _reply(update, *card); return True
    if action == "photo":
        _set_await(ctx, "libphoto", rid=rid)
        await _reply(update, f"📷 Надішли фото страви «{html.escape(r['name'])}» (звичайним фото, не файлом).",
                     InlineKeyboardMarkup([[InlineKeyboardButton("← Рецепт", callback_data=f"lb:r:{rid}")]]))
        return True
    if action in ("vis", "ok"):
        if action == "vis":
            r["visible"] = not r.get("visible", True)
        else:
            r["review"] = False
        _save_library_recipes(recs)
        card = _lib_card(rid); await _reply(update, *card); return True
    if action == "meals":
        await _reply(update, f"🍽 У яких прийомах показувати «{html.escape(r['name'])}»?",
                     InlineKeyboardMarkup(list(_lib_meals_kb(r.get("meals") or [], f"lb:tm:{rid}|").inline_keyboard)
                                          + [[InlineKeyboardButton("← Рецепт", callback_data=f"lb:r:{rid}")]]))
        return True
    if action == "tm":
        rid2, code = rid.split("|", 1)
        r = next((x for x in recs if x["id"] == rid2), None)
        if r:
            ms = r.setdefault("meals", [])
            ms.remove(code) if code in ms else ms.append(code)
            _save_library_recipes(recs)
            await _reply(update, f"🍽 У яких прийомах показувати «{html.escape(r['name'])}»?",
                         InlineKeyboardMarkup(list(_lib_meals_kb(ms, f"lb:tm:{rid2}|").inline_keyboard)
                                              + [[InlineKeyboardButton("← Рецепт", callback_data=f"lb:r:{rid2}")]]))
        return True
    if action == "del":
        await _reply(update, f"🗑 Видалити «{html.escape(r['name'])}» з бібліотеки?",
                     InlineKeyboardMarkup([[InlineKeyboardButton("✅ Так", callback_data=f"lb:delok:{rid}"),
                                            InlineKeyboardButton("← Ні", callback_data=f"lb:r:{rid}")]]))
        return True
    if action == "delok":
        _save_library_recipes([x for x in recs if x["id"] != rid])
        text, kb = _lib_list("list", 0); await _reply(update, "🗑 Видалено.\n\n" + text, kb); return True
    return False

def _lib_draft_text(draft: dict) -> str:
    pb = {p["id"]: p for p in _load_library()[0]}
    lines = [f"📚 <b>{html.escape(draft['name'])}</b>\n"]
    for it in draft["ingredients"]:
        pr = pb.get(it.get("p"))
        lines.append(f"✅ {round(it['g'])} г — {html.escape(it['n'])} <i>({html.escape(pr['uk'])})</i>" if pr and it.get("g")
                     else f"➖ {html.escape(it['n'])} <i>(без КБЖВ — не впізнав продукт або без грамів)</i>")
    m = recipe_macros(draft["ingredients"], pb)
    lines.append(f"\nБазова порція: <b>{m['kcal']}</b> ккал · Б{m['p']} Ж{m['f']} В{m['c']}")
    if draft["steps"]:
        lines.append(f"Кроків приготування: {len(draft['steps'])}")
    lines.append("\nОбери, у яких прийомах показувати, і натисни «Зберегти»:")
    return "\n".join(lines)

def _lib_draft_kb(draft: dict) -> InlineKeyboardMarkup:
    rows = _lib_meals_kb(draft.get("meals") or [], "lb:newmeal:").inline_keyboard
    return InlineKeyboardMarkup(list(rows) + [[InlineKeyboardButton("💾 Зберегти", callback_data="lb:save"),
                                               InlineKeyboardButton("← Скасувати", callback_data="lb:menu")]])

# ── 🧩 План за системою (сушка 3 прийоми / набір 4 / підтримка 3) ─────────────
# Частки дня по прийомах: (назва, час, частка ккал не задається — рахується з Б/Ж/В)
#   p/f/c — яка частина денних білка/жирів/вуглеводів іде в цей прийом.
# Сушка: одна вечеря майже без вуглеводів. Набір: останній прийом — білок (+ трохи простих вуглеводів).
SYSTEMS = {
    "cut": {"title": "Сушка · 3 прийоми", "meals": [
        ("Сніданок", "09:00-10:00", 0.30, 0.35, 0.45),
        ("Обід",     "13:00-15:00", 0.35, 0.25, 0.50),
        ("Вечеря",   "19:00-21:00", 0.35, 0.40, 0.05)]},
    "keep": {"title": "Підтримка · 3 прийоми", "meals": [
        ("Сніданок", "09:00-10:00", 0.30, 0.35, 0.40),
        ("Обід",     "13:00-15:00", 0.35, 0.30, 0.45),
        ("Вечеря",   "19:00-21:00", 0.35, 0.35, 0.15)]},
    "mass": {"title": "Набір · 4 прийоми", "meals": [
        ("Сніданок", "09:00-10:00", 0.25, 0.30, 0.33),
        ("Обід №1",  "13:00-14:00", 0.25, 0.20, 0.32),
        ("Обід №2",  "16:00-17:00", 0.25, 0.20, 0.30),
        ("Вечеря",   "19:00-21:00", 0.25, 0.30, 0.05)]},
}

def _system_meals(goal: str, daily: dict) -> list[dict]:
    sysd = SYSTEMS[goal]
    meals = []
    for name, time, sp, sf, sc in sysd["meals"]:
        p, f, c = round(daily["protein"] * sp), round(daily["fat"] * sf), round(daily["carbs"] * sc)
        meals.append({"name": name, "time": time, "kcal": p * 4 + f * 9 + c * 4, "p": p, "f": f, "c": c})
    return meals

def _system_preview(client: dict, goal: str, daily: dict) -> str:
    meals = _system_meals(goal, daily)
    lines = [f"🧩 <b>{html.escape(_display(client))} — {SYSTEMS[goal]['title']}</b>",
             f"Норма дня: <b>{daily['kcal']}</b> ккал · Б{daily['protein']} Ж{daily['fat']} В{daily['carbs']}\n"]
    lines += [f"• <b>{m['name']}</b> {m['time']} — {m['kcal']} ккал · Б{m['p']} Ж{m['f']} В{m['c']}" for m in meals]
    _, recs = _load_library()
    counts = []
    for m in meals:
        base = _norm_meal_key(m["name"])
        counts.append(sum(1 for r in recs if r.get("visible", True) and (not r.get("meals") or base in r["meals"])))
    lines.append("\nРецептів у бібліотеці для цих прийомів: " + " / ".join(str(n) for n in counts))
    if client.get("variants"):
        lines.append("\n⚠️ Поточні страви клієнта буде прибрано — він обиратиме з бібліотеки рецептів (грами підганяються автоматично).")
    return "\n".join(lines)

def _parse_date(text: str) -> date | None:
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m.%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None

async def admin_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> bool:
    """Обробка тексту тренера для нових сценаріїв. True — оброблено."""
    aw = ctx.user_data.get("await")
    text = update.message.text.strip()
    if not aw:
        if ctx.user_data.get("vg_state"):
            return False  # старі сценарії бази страв
        return await _search(update, text)
    kind = aw["kind"]

    if kind == "note":
        client = _get_client_by_slug(aw.get("slug") or "")
        _clear_await(ctx)
        if not client:
            return True
        ok = await _send_coach_note(ctx.bot, client, text)
        await update.message.reply_text(
            (f"✅ Коментар надіслано: {html.escape(_display(client))}" if ok else "⚠️ Не вдалося надіслати (клієнт не підключив бота?)"),
            parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("← Картка", callback_data=f"c:card:{client['slug']}")]]))
        return True
    if kind == "newname":
        _set_await(ctx, "ration", None, buf="", name=text[:60])
        await update.message.reply_text(f"📋 <b>Раціон для {html.escape(text[:60])}</b>\n\n" + RATION_HELP, parse_mode="HTML",
                                        reply_markup=_ration_kb(None))
        return True
    if kind == "sysk":
        try:
            kcal, p_, f_, c_ = map(int, text.replace(",", " ").split())
        except ValueError:
            await update.message.reply_text("Формат: <code>2100 160 60 230</code>", parse_mode="HTML"); return True
        client = _get_client_by_slug(aw.get("slug") or "")
        if not client:
            _clear_await(ctx); return True
        d = {"kcal": kcal, "protein": p_, "fat": f_, "carbs": c_}
        _set_await(ctx, "sysok", client["slug"], goal=aw["goal"], daily=d)
        await update.message.reply_text(_system_preview(client, aw["goal"], d), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Застосувати", callback_data=f"c:sysok:{client['slug']}")],
                                               [InlineKeyboardButton("← Назад", callback_data=f"c:sys:{client['slug']}")]]))
        return True
    if kind == "libadd":
        draft = _parse_library_recipe(text, _load_library()[0])
        if not draft:
            await update.message.reply_text("❌ Не впізнав жодного продукту з грамами. Приклад:\n<code>150г курячого філе</code>", parse_mode="HTML")
            return True
        aw["draft"] = draft
        await update.message.reply_text(_lib_draft_text(draft), parse_mode="HTML", reply_markup=_lib_draft_kb(draft))
        return True
    if kind == "copy":
        await update.message.reply_text("📑 Звідки скопіювати?", reply_markup=_copy_sources(aw["slug"], text))
        return True
    if kind == "dish":
        client = _get_client_by_slug(aw.get("slug") or "")
        v = _parse_single_variant(text)
        if not client or not v:
            await update.message.reply_text("❌ Не розпізнав страву — потрібен рядок з ккал і БЖВ, наприклад:\n"
                                            "<code>Разом: 550 ккал | 45Б / 18Ж / 53В</code>", parse_mode="HTML")
            return True
        i, k = aw["idx"], aw.get("k")
        key = _variant_key(client, i)
        client.setdefault("variants", {}).setdefault(key, [])
        vs = client["variants"][key]
        if k is None:
            vs.append(v)
            note = f"✅ Додано «{html.escape(v['name'])}»"
        else:
            old = vs[k]
            for f in ("photo", "note"):
                if old.get(f) and not v.get(f):
                    v[f] = old[f]
            if not v.get("steps") and old.get("steps"):
                v["steps"] = old["steps"]
            vs[k] = v
            note = f"✅ Замінено на «{html.escape(v['name'])}»"
        _save_client(client)
        _clear_await(ctx)
        await update.message.reply_text(note)
        await _dish_list(update, client, i)
        return True
    if kind == "ration":
        if text.upper() in ("ГОТОВО", "ПЕРЕВІРИТИ"):
            await _save_ration(update, ctx)
            return True
        aw["buf"] = (aw.get("buf", "") + "\n" + text).strip()
        parts = aw.get("parts", 0) + 1
        aw["parts"] = parts
        await update.message.reply_text(
            f"📥 Частину {parts} отримано ({len(aw['buf'])} символів). Надішли наступну або перевір.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👀 Перевірити", callback_data="r:save"),
                                                InlineKeyboardButton("❌ Скасувати", callback_data="r:cancel")]]))
        return True

    client = _get_client_by_slug(aw.get("slug") or "")
    if not client:
        _clear_await(ctx)
        await update.message.reply_text("Клієнта не знайдено.")
        return True
    back = InlineKeyboardMarkup([[InlineKeyboardButton("← Картка", callback_data=f"c:card:{client['slug']}")]])

    if kind == "kbzhv":
        try:
            kcal, p, f, c = map(int, text.replace(",", " ").split())
        except ValueError:
            await update.message.reply_text("Формат: <code>2160 181 75 191</code>", parse_mode="HTML", reply_markup=back)
            return True
        client["daily"] = {"kcal": kcal, "protein": p, "fat": f, "carbs": c}
        note = f"✅ КБЖВ: {kcal} ккал · Б{p} Ж{f} В{c}"
        if abs(p * 4 + f * 9 + c * 4 - kcal) > 60:
            note += f"\n⚠️ З цих БЖВ виходить {p * 4 + f * 9 + c * 4} ккал"
    elif kind == "steps":
        if not text.replace(" ", "").isdigit():
            await update.message.reply_text("Надішли число, наприклад <code>10000</code>", parse_mode="HTML", reply_markup=back)
            return True
        client["steps"] = int(text.replace(" ", ""))
        note = f"✅ Кроки: {client['steps']}"
    elif kind == "meal":
        m = client["meals"][aw["idx"]]
        if text.lower().startswith("час"):
            m["time"] = text[3:].strip()
            note = f"✅ {m['name']}: час {m['time']}"
        else:
            name_part, nums = (text.split("|", 1) + [""])[:2] if "|" in text else (None, text)
            try:
                kcal, p, f, c = map(int, nums.replace(",", " ").split())
            except ValueError:
                await update.message.reply_text("Формат: <code>715 40 20 94</code> або <code>Сніданок | 715 40 20 94</code>",
                                                parse_mode="HTML", reply_markup=back)
                return True
            m.update({"kcal": kcal, "p": p, "f": f, "c": c})
            if name_part and name_part.strip():
                m["name"] = name_part.strip()
            note = f"✅ {m['name']}: {kcal} ккал · Б{p} Ж{f} В{c}"
    elif kind == "expdate":
        d = _parse_date(text)
        if not d:
            await update.message.reply_text("Формат дати: <code>31.12.2026</code>", parse_mode="HTML", reply_markup=back)
            return True
        client["expires_at"] = d.isoformat()
        client["active"] = True
        note = f"✅ Доступ до {d.strftime('%d.%m.%Y')}"
    elif kind == "rename":
        client["display_name"] = text[:60]
        note = "✅ Ім'я змінено"
    elif kind == "setid":
        if not text.isdigit():
            await update.message.reply_text("Telegram ID — це число.", reply_markup=back)
            return True
        other = _get_client_by_tg_id(int(text))
        if other and other["slug"] != client["slug"]:
            await update.message.reply_text(f"⚠️ Цей ID уже в клієнта {html.escape(_display(other))}.", parse_mode="HTML", reply_markup=back)
            return True
        client["telegram_id"] = int(text)
        note = "✅ Telegram ID прив'язано"
    else:
        _clear_await(ctx)
        return False

    _save_client(client)
    _clear_await(ctx)
    await update.message.reply_text(note + "\n\n" + _card_text(client), parse_mode="HTML", reply_markup=_card_kb(client))
    return True

async def _search(update: Update, text: str) -> bool:
    q = text.lstrip("@").casefold()
    if len(q) < 2:
        return False
    found = [c for c in _all_clients()
             if q in _display(c).lstrip("@").casefold() or q in str(c.get("name", "")).lstrip("@").casefold()
             or q in c["slug"].casefold()]
    if len(found) == 1:
        await update.message.reply_text(_card_text(found[0]), parse_mode="HTML", reply_markup=_card_kb(found[0]))
    elif found:
        rows = [[InlineKeyboardButton(_btn_label(c), callback_data=f"c:card:{c['slug']}")]
                for c in sorted(found, key=_sort_key)[:20]]
        await update.message.reply_text(f"🔍 Знайдено: {len(found)}", reply_markup=InlineKeyboardMarkup(rows))
    else:
        await update.message.reply_text("🔍 Нікого не знайшов. Напиши частину імені або @username.")
    return True

# ── 🍽 Варіанти страв ─────────────────────────────────────────────────────────

async def cmd_variants_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _is_owner(update):
        return
    msg = update.message or (update.callback_query and update.callback_query.message)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📚 Глобальна база", callback_data="vg:menu")],
        [InlineKeyboardButton("👤 Для клієнта",    callback_data="vc:menu")],
    ])
    text = "🍽 <b>Варіанти страв</b>\n\nОбери розділ:"
    if update.message:
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=kb)
    else:
        await update.callback_query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)

# ── Inline кнопки — головний роутер ──────────────────────────────────────────

async def cb_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return
    data = query.data

    # ── Мова клієнта ──────────────────────────────────────────────────────────
    if data == "clang":
        await query.answer()
        try:
            await query.edit_message_text(LANG_PICKER_TEXT, reply_markup=LANG_PICKER_KB)
        except Exception:
            await query.message.reply_text(LANG_PICKER_TEXT, reply_markup=LANG_PICKER_KB)
        return
    if data.startswith("setlang:"):
        lang = data[8:]
        client = _get_client_by_tg_id(query.from_user.id) if query.from_user.id != OWNER_ID else None
        if lang not in CLIENT_TEXTS or not client:
            await query.answer()
            return
        client["lang"] = lang
        _save_client(client)
        await query.answer(_t(client, "lang_saved"))
        await _set_client_commands(ctx.bot, client)
        await _client_home(ctx.bot, client, edit_message=query.message)
        return

    if query.from_user.id != OWNER_ID:
        return
    await query.answer()

    if await admin_callback(update, ctx, data):
        return

    if data == "vg:menu":
        rows = []
        for mt in MEAL_TYPES:
            count = len(_get_global_variants(mt))
            rows.append([InlineKeyboardButton(
                f"{MEAL_EMOJI[mt]} {mt.capitalize()} ({count})",
                callback_data=f"vg:type:{mt}",
            )])
        rows.append([InlineKeyboardButton("← Назад", callback_data="variants:main")])
        await query.edit_message_text(
            "📚 <b>Глобальна база варіантів</b>\n\nОбери тип прийому:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )

    elif data.startswith("vg:type:"):
        mt       = data[8:]
        variants = _get_global_variants(mt)
        rows     = []
        for i, v in enumerate(variants):
            rows.append([
                InlineKeyboardButton(f"📄 {v['name']}", callback_data=f"vg:view:{mt}:{i}"),
                InlineKeyboardButton("🗑", callback_data=f"vg:del:{mt}:{i}"),
            ])
        rows.append([InlineKeyboardButton(f"➕ Додати варіант", callback_data=f"vg:add:{mt}")])
        rows.append([InlineKeyboardButton("← Назад", callback_data="vg:menu")])
        text = (
            f"{MEAL_EMOJI[mt]} <b>{mt.capitalize()}</b> — {len(variants)} варіантів\n\n"
            + ("\n".join(f"{i+1}. {v['name']}" for i, v in enumerate(variants)) or "Поки порожньо.")
        )
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))

    elif data.startswith("vg:view:"):
        _, _, mt, idx_str = data.split(":", 3)
        idx      = int(idx_str)
        variants = _get_global_variants(mt)
        if idx >= len(variants):
            await query.edit_message_text("Варіант не знайдено.")
            return
        v    = variants[idx]
        ings = "\n".join(f"  • {i}" for i in v.get("ingredients", []))
        steps_text = ""
        if v.get("steps"):
            steps_text = "\n\n<b>Рецепт:</b>\n" + "\n".join(f"{i+1}. {s}" for i, s in enumerate(v["steps"]))
        note_text = f"\n\n<i>{v['note']}</i>" if v.get("note") else ""
        text = (
            f"<b>{v['name']}</b>\n"
            f"{kcal_line(v)}\n\n"
            f"<b>Інгредієнти:</b>\n{ings}"
            f"{steps_text}{note_text}"
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🏷 Назва",   callback_data=f"vg:editname:{mt}:{idx}"),
             InlineKeyboardButton("✏️ Рецепт", callback_data=f"vg:editsteps:{mt}:{idx}"),
             InlineKeyboardButton("📝 Нотатка", callback_data=f"vg:editnote:{mt}:{idx}")],
            [InlineKeyboardButton("🗑 Видалити", callback_data=f"vg:del:{mt}:{idx}")],
            [InlineKeyboardButton("← Назад", callback_data=f"vg:type:{mt}")],
        ])
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)

    elif data.startswith("vg:del:"):
        _, _, mt, idx_str = data.split(":", 3)
        idx = int(idx_str)
        variants = _get_global_variants(mt)
        name = variants[idx]["name"] if idx < len(variants) else "?"
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Так, видалити", callback_data=f"vg:delconfirm:{mt}:{idx}"),
            InlineKeyboardButton("← Назад",          callback_data=f"vg:type:{mt}"),
        ]])
        await query.edit_message_text(
            f"Видалити варіант <b>{name}</b>?", parse_mode="HTML", reply_markup=kb
        )

    elif data.startswith("vg:delconfirm:"):
        _, _, mt, idx_str = data.split(":", 3)
        _delete_global_variant(mt, int(idx_str))
        await query.answer("Видалено", show_alert=False)
        # Повертаємось до списку
        variants = _get_global_variants(mt)
        rows = []
        for i, v in enumerate(variants):
            rows.append([
                InlineKeyboardButton(f"📄 {v['name']}", callback_data=f"vg:view:{mt}:{i}"),
                InlineKeyboardButton("🗑", callback_data=f"vg:del:{mt}:{i}"),
            ])
        rows.append([InlineKeyboardButton(f"➕ Додати варіант", callback_data=f"vg:add:{mt}")])
        rows.append([InlineKeyboardButton("← Назад", callback_data="vg:menu")])
        await query.edit_message_text(
            f"{MEAL_EMOJI[mt]} <b>{mt.capitalize()}</b> — {len(variants)} варіантів",
            parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows),
        )

    elif data.startswith("vg:add:"):
        mt = data[7:]
        ctx.user_data["vg_meal_type"] = mt
        ctx.user_data["vg_state"]     = "text"
        await query.edit_message_text(
            f"➕ <b>Новий варіант для {mt}</b>\n\n"
            f"Вставте блок варіанту у форматі:\n\n"
            f"<code>Варіант 1: Назва страви\n"
            f"інгредієнт 1\n"
            f"інгредієнт 2\n"
            f"Разом: 550 ккал | 45Б / 18Ж / 53В</code>",
            parse_mode="HTML",
        )

    elif data.startswith("vg:editsteps:"):
        _, _, mt, idx_str = data.split(":", 3)
        ctx.user_data["vg_edit_mt"]  = mt
        ctx.user_data["vg_edit_idx"] = int(idx_str)
        ctx.user_data["vg_state"]    = "editsteps"
        await query.edit_message_text(
            "Введи кроки рецепту — кожен з нового рядка:\n\n"
            "<i>Якщо хочеш очистити рецепт — напиши: прочистити</i>",
            parse_mode="HTML",
        )

    elif data.startswith("vg:editname:"):
        _, _, mt, idx_str = data.split(":", 3)
        ctx.user_data["vg_edit_mt"]  = mt
        ctx.user_data["vg_edit_idx"] = int(idx_str)
        ctx.user_data["vg_state"]    = "editname"
        variants = _get_global_variants(mt)
        cur_name = variants[int(idx_str)]["name"] if int(idx_str) < len(variants) else ""
        await query.edit_message_text(
            f"Поточна назва:\n<b>{cur_name}</b>\n\nВведи нову назву:",
            parse_mode="HTML",
        )

    elif data.startswith("vg:editnote:"):
        _, _, mt, idx_str = data.split(":", 3)
        ctx.user_data["vg_edit_mt"]  = mt
        ctx.user_data["vg_edit_idx"] = int(idx_str)
        ctx.user_data["vg_state"]    = "editnote"
        await query.edit_message_text(
            "Введи нотатку до варіанту:\n\n"
            "<i>Щоб прибрати нотатку — напиши: прочистити</i>",
            parse_mode="HTML",
        )

    elif data.startswith("vg:skipsteps:"):
        _, _, mt, idx_str = data.split(":", 3)
        ctx.user_data.pop("vg_state", None)
        ctx.user_data["vg_edit_mt"]  = mt
        ctx.user_data["vg_edit_idx"] = int(idx_str)
        # Питаємо нотатку
        ctx.user_data["vg_state"] = "editnote"
        await query.edit_message_text(
            "Нотатка до варіанту (необов'язково):\n\n"
            "<i>Натисни Пропустити або введи текст</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("⏭ Пропустити", callback_data=f"vg:skipnote:{mt}:{idx_str}")
            ]]),
        )

    elif data.startswith("vg:skipnote:"):
        _, _, mt, idx_str = data.split(":", 3)
        ctx.user_data.pop("vg_state", None)
        await query.edit_message_text(
            "✅ Варіант збережено!",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(f"← До списку {mt}", callback_data=f"vg:type:{mt}")
            ]]),
        )

    # ══════════════════════════════════════════════════════════════════════════
    # ВАРІАНТИ ДЛЯ КЛІЄНТА
    # ══════════════════════════════════════════════════════════════════════════

    elif data == "variants:main":
        await cmd_variants_menu(update, ctx)

    # ── Підтвердження рецепту після додавання варіанту ────────────────────────
    elif data.startswith("vg:asksteps:"):
        _, _, mt, idx_str = data.split(":", 3)
        ctx.user_data["vg_edit_mt"]  = mt
        ctx.user_data["vg_edit_idx"] = int(idx_str)
        ctx.user_data["vg_state"]    = "editsteps"
        await query.edit_message_text(
            "Введи кроки рецепту приготування — кожен з нового рядка:\n\n"
            "<i>Або натисни Пропустити</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("⏭ Пропустити", callback_data=f"vg:skipsteps:{mt}:{idx_str}")
            ]]),
        )

# ── Текстові відповіді (редагування + варіанти) ───────────────────────────────

async def handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _is_owner(update):
        return

    if await admin_text(update, ctx):
        return

    text  = update.message.text.strip()
    state = ctx.user_data.get("vg_state")

    # ── Додавання варіанту до глобальної бази ────────────────────────────────
    if state == "text":
        mt = ctx.user_data.get("vg_meal_type")
        result = _parse_variants_text(f"{mt.upper()}\n---\n{text}")
        variants_list = result["variants"].get(mt, []) if result else []
        if not variants_list:
            # Спробуємо простіший парсинг — один варіант без заголовку
            single = _parse_single_variant(text)
            if single:
                variants_list = [single]
        if not variants_list:
            await update.message.reply_text(
                "❌ Не вдалося розпізнати варіант.\n\n"
                "Перевір формат:\n"
                "<code>Варіант 1: Назва\nінгредієнт\nРазом: 550 ккал | 45Б / 18Ж / 53В</code>",
                parse_mode="HTML",
            )
            return

        db = _load_variants()
        if mt not in db:
            db[mt] = []
        start_idx = len(db[mt])
        for v in variants_list:
            db[mt].append(v)
        _save_variants(db)
        ctx.user_data.pop("vg_state", None)

        last_idx = start_idx + len(variants_list) - 1
        ctx.user_data["vg_edit_mt"]  = mt
        ctx.user_data["vg_edit_idx"] = last_idx
        ctx.user_data["vg_state"]    = "askphoto"
        await update.message.reply_text(
            f"✅ Збережено {len(variants_list)} варіант(ів) для <b>{mt}</b>.\n\n"
            f"Надішли фото для останнього варіанту або пропусти:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("⏭ Без фото", callback_data=f"vg:asksteps:{mt}:{last_idx}"),
            ]]),
        )

    # ── Редагування назви варіанту ────────────────────────────────────────────
    elif state == "editname":
        mt  = ctx.user_data.get("vg_edit_mt")
        idx = ctx.user_data.get("vg_edit_idx")
        db  = _load_variants()
        old_name = db[mt][idx]["name"]
        db[mt][idx]["name"] = text.strip()
        _save_variants(db)
        ctx.user_data.pop("vg_state", None)
        await update.message.reply_text(
            f"✅ Назву змінено:\n<s>{old_name}</s> → <b>{text.strip()}</b>",
            parse_mode="HTML",
        )

    # ── Редагування кроків рецепту ────────────────────────────────────────────
    elif state == "editsteps":
        mt  = ctx.user_data.get("vg_edit_mt")
        idx = ctx.user_data.get("vg_edit_idx")
        db  = _load_variants()
        if text.lower() == "прочистити":
            db[mt][idx]["steps"] = []
        else:
            steps = [s.strip() for s in text.splitlines() if s.strip()]
            db[mt][idx]["steps"] = steps
        _save_variants(db)
        ctx.user_data.pop("vg_state", None)
        await update.message.reply_text(
            "✅ Рецепт збережено! Додати нотатку?",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Додати нотатку", callback_data=f"vg:editnote:{mt}:{idx}"),
                InlineKeyboardButton("⏭ Пропустити",     callback_data=f"vg:skipnote:{mt}:{idx}"),
            ]]),
        )

    # ── Редагування нотатки ───────────────────────────────────────────────────
    elif state == "editnote":
        mt  = ctx.user_data.get("vg_edit_mt")
        idx = ctx.user_data.get("vg_edit_idx")
        db  = _load_variants()
        db[mt][idx]["note"] = None if text.lower() == "прочистити" else text
        _save_variants(db)
        ctx.user_data.pop("vg_state", None)
        await update.message.reply_text(
            "✅ Нотатку збережено!",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(f"← До списку {mt}", callback_data=f"vg:type:{mt}")
            ]]),
        )

    # ── Очікування фото (текст замість фото — ігноруємо) ─────────────────────
    elif state == "askphoto":
        await update.message.reply_text(
            "Очікую фото. Надішли фото або натисни '⏭ Без фото'.",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("⏭ Без фото", callback_data=f"vg:asksteps:{ctx.user_data.get('vg_edit_mt')}:{ctx.user_data.get('vg_edit_idx')}")
            ]]),
        )

def _parse_single_variant(text: str) -> dict | None:
    return _parse_variant_chunk(text.replace("\r\n", "\n").split("\n"))


def kcal_line(v: dict) -> str:
    return f"{v['kcal']} ккал | Б {v['p']}г Ж {v['f']}г В {v['c']}г"


# ── Фото варіанту ────────────────────────────────────────────────────────────

async def handle_document(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Тренер надсилає раціон файлом .txt (зручно для довгих раціонів)."""
    if not _is_owner(update):
        return
    aw = ctx.user_data.get("await") or {}
    doc = update.message.document
    if aw.get("kind") != "ration":
        await update.message.reply_text("Щоб завантажити раціон файлом: відкрий клієнта → «📋 Оновити раціон», потім надішли файл.")
        return
    if not (doc.file_name or "").lower().endswith(".txt") or (doc.file_size or 0) > 1_000_000:
        await update.message.reply_text("Потрібен текстовий файл .txt (до 1 МБ).")
        return
    raw = bytes(await (await ctx.bot.get_file(doc.file_id)).download_as_bytearray())
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        await update.message.reply_text("Не вдалося прочитати файл — збережи його в кодуванні UTF-8.")
        return
    aw["buf"] = (aw.get("buf", "") + "\n" + text).strip()
    await _save_ration(update, ctx)

PHOTO_THANKS = {"uk": "📸 Збережено в щоденник: {meal} ✅\nТренер побачить його у твоєму календарі.",
                "ru": "📸 Сохранено в дневник: {meal} ✅\nТренер увидит его в твоём календаре."}
PHOTO_SAVED = {"uk": "📸 Збережено в щоденник", "ru": "📸 Сохранено в дневник"}

def _chat_photo_slot(client: dict, photos: dict) -> tuple[str, str]:
    """Фото з чату: до прийому, чий час уже настав (найпізніший без фото), інакше — додаткове."""
    now = _now_local().strftime("%H:%M")
    meals = client.get("meals") or []
    cands = []
    for i, m in enumerate(meals):
        mt = re.match(r"(\d{1,2})[:.](\d{2})", str(m.get("time") or ""))
        start = f"{int(mt.group(1)):02d}:{mt.group(2)}" if mt else "00:00"
        if start <= now and str(i) not in photos:
            cands.append(i)
    if cands:
        i = cands[-1]
        return str(i), meals[i].get("name", "")
    n = 1
    while f"x{n}" in photos:
        n += 1
    return f"x{n}", ""

async def handle_my_chat_member(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Тренер додав бота адміністратором у свій канал → фото клієнтів зберігаються там."""
    cm = update.my_chat_member
    if not cm or cm.chat.type != "channel" or not cm.from_user or cm.from_user.id != OWNER_ID:
        return
    st = cm.new_chat_member.status
    try:
        if st == "administrator":
            _set_setting("photo_chat", cm.chat.id)
            await ctx.bot.send_message(OWNER_ID, f"✅ Канал «{html.escape(cm.chat.title or '')}» підключено.\n"
                                       "Фото тарілок клієнтів тепер зберігатимуться там (без сповіщень), а ти бачиш їх у календарі кожного клієнта.",
                                       parse_mode="HTML")
        elif st in ("left", "kicked") and _settings().get("photo_chat") == cm.chat.id:
            _set_setting("photo_chat", None)
            await ctx.bot.send_message(OWNER_ID, "Канал для фото відключено — нові фото зберігатимуться в чаті клієнта з ботом.")
    except Exception as e:
        logger.warning("photo channel setup: %s", e)

async def _lib_photo_upload(update: Update, ctx, rid: str):
    """Фото рецепта бібліотеки → photos/lib_<id>_<uid>.jpg у репозиторії сайту, посилання — в рецепт."""
    prods, recs = _load_library(force=True)
    r = next((x for x in recs if x["id"] == rid), None)
    if not r:
        _clear_await(ctx); await update.message.reply_text("Рецепт не знайдено."); return
    photo = update.message.photo[-1]
    data = bytes(await (await ctx.bot.get_file(photo.file_id)).download_as_bytearray())
    path = f"photos/lib_{rid}_{photo.file_unique_id}.jpg"
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{path}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}
    try:
        res = await asyncio.to_thread(_requests.put, url, json={"message": f"recipe photo {rid}", "content": base64.b64encode(data).decode()},
                                      headers=headers, timeout=30)
        ok = res.status_code in (200, 201, 422)   # 422 — такий файл уже є
    except Exception as e:
        logger.warning("lib photo push: %s", e); ok = False
    if not ok:
        await update.message.reply_text("❌ Не вдалося зберегти фото. Спробуй ще раз."); return
    r["photo"] = path
    if not _save_library_recipes(recs):
        await update.message.reply_text("❌ Фото завантажив, але не зміг оновити рецепт. Спробуй ще раз."); return
    _clear_await(ctx)
    left = [x for x in recs if not x.get("photo")]
    left.sort(key=lambda x: x["name"].lower())
    rows = []
    if left:
        rows.append([InlineKeyboardButton(f"📷 Наступний без фото: {left[0]['name'][:30]}", callback_data=f"lb:photo:{left[0]['id']}")])
    rows.append([InlineKeyboardButton("← Рецепт", callback_data=f"lb:r:{rid}"), InlineKeyboardButton("📚 Бібліотека", callback_data="lb:menu")])
    await update.message.reply_text(f"✅ Фото додано до «{html.escape(r['name'])}». Клієнти побачать його за 1–2 хв."
                                    + (f"\nБез фото лишилось: {len(left)}." if left else "\nУсі рецепти з фото 🎉"),
                                    parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))

async def handle_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _is_owner(update):
        client = _client_or_none(update)
        if not client or not _access_status(client)[0]:
            return
        key = (client["slug"], _today_local().isoformat())
        if _PHOTO_COUNT.get(key, 0) >= PHOTO_DAILY_LIMIT:
            return
        _PHOTO_COUNT[key] = _PHOTO_COUNT.get(key, 0) + 1
        lang = "ru" if client.get("lang") == "ru" else "uk"
        try:
            day = _today_local().isoformat()
            k, meal = _chat_photo_slot(client, STORE.day_log(client["slug"], day).get("photos") or {})
            fid = update.message.photo[-1].file_id
            if _settings().get("photo_chat"):   # копія в архівний канал тренера — щоб фото не загубилось, якщо клієнт почистить чат
                try:
                    m = await ctx.bot.send_photo(_settings()["photo_chat"], fid, caption=_photo_caption(client, day, meal, update.message.caption or ""),
                                                 parse_mode="HTML", disable_notification=True)
                    fid = m.photo[-1].file_id
                except Exception as e:
                    logger.warning("photo channel: %s", e)
            STORE.set_photo(client["slug"], day, k, fid)
            await update.message.reply_text(PHOTO_THANKS[lang].format(meal=meal or "📸"))
        except Exception as e:
            logger.warning("client photo %s: %s", client["slug"], e)
        return
    aw = ctx.user_data.get("await") or {}
    if aw.get("kind") == "libphoto":
        await _lib_photo_upload(update, ctx, aw.get("rid"))
        return
    if ctx.user_data.get("vg_state") != "askphoto":
        return
    mt  = ctx.user_data.get("vg_edit_mt")
    idx = ctx.user_data.get("vg_edit_idx")
    if not mt or idx is None:
        return

    photo = update.message.photo[-1]  # найбільший розмір
    file = await ctx.bot.get_file(photo.file_id)
    photo_bytes = await file.download_as_bytearray()

    # Use only ASCII chars in filename to avoid URL encoding issues
    mt_ascii = {"сніданок": "breakfast", "обід": "lunch", "вечеря": "dinner", "перекус": "snack"}.get(mt, mt)
    filename = f"photos/{mt_ascii}_{idx}_{photo.file_unique_id}.jpg"

    # Push photo directly to GitHub
    gh_path = filename
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{gh_path}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}
    content = base64.b64encode(bytes(photo_bytes)).decode()
    # Check if file already exists (get sha)
    existing = _requests.get(url, headers=headers, timeout=10)
    body = {"message": f"upload photo {filename}", "content": content}
    if existing.status_code == 200:
        body["sha"] = existing.json()["sha"]
    push_ok = False
    try:
        r = _requests.put(url, json=body, headers=headers, timeout=30)
        push_ok = r.status_code in (200, 201)
    except Exception as e:
        logger.warning("photo push error: %s", e)

    if not push_ok:
        await update.message.reply_text("❌ Не вдалося завантажити фото на GitHub.")
        return

    db = _load_variants()
    db[mt][idx]["photo"] = filename
    _save_variants(db)
    ctx.user_data.pop("vg_state", None)

    await update.message.reply_text(
        f"✅ Фото збережено! Додати рецепт?",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Додати рецепт", callback_data=f"vg:asksteps:{mt}:{idx}"),
            InlineKeyboardButton("⏭ Пропустити",    callback_data=f"vg:type:{mt}"),
        ]]),
    )

# ── Error handler ─────────────────────────────────────────────────────────────

async def _error_handler(update: object, ctx: ContextTypes.DEFAULT_TYPE):
    logger.error("Помилка: %s", ctx.error, exc_info=ctx.error)

# ── Bootstrap ─────────────────────────────────────────────────────────────────

async def _daily_expiry_check(ctx: ContextTypes.DEFAULT_TYPE):
    today = date.today()
    lines = []
    for c in _all_clients():
        exp = c.get("expires_at")
        if not exp:
            continue
        days_left = (date.fromisoformat(exp) - today).days
        name = _display(c)
        if days_left == 0:
            lines.append(f"🔴 <b>{name}</b> — термін закінчується сьогодні!")
            c["active"] = False
            _save_client(c)
        elif days_left < 0:
            lines.append(f"⛔ <b>{name}</b> — термін вийшов {exp}, доступ відключено")
            c["active"] = False
            _save_client(c)
        elif days_left <= 3:
            lines.append(f"🟡 <b>{name}</b> — залишилось {days_left} дн. (до {exp})")
    if lines:
        await ctx.bot.send_message(
            OWNER_ID,
            "⏰ <b>Нагадування про терміни доступу:</b>\n\n" + "\n".join(lines),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔔 Відкрити «Увага»", callback_data="attn")]]),
        )


async def _refresh_menu_buttons(ctx: ContextTypes.DEFAULT_TYPE):
    """При старті оновлює кнопку «Мій план» усім клієнтам на нову адресу
    (без даних у посиланні), щоб нічого не розсилати вручну."""
    for c in _all_clients():
        if not c.get("telegram_id"):
            continue
        await _set_client_commands(ctx.bot, c)
        has_access, _ = _access_status(c)
        if has_access and c.get("meals"):
            await _set_menu_button(ctx.bot, c["telegram_id"], _build_url(c), label=_t(c, "btn_plan_menu"))

async def _set_commands(app):
    """Меню команд: тренеру — свої, клієнтам — порожнє (у них кнопка «Мій план»)."""
    try:
        await app.bot.set_my_commands(
            [BotCommand("start", "Головне меню"), BotCommand("plan", "Мій план харчування"),
             BotCommand("lang", "Мова / Язык")],
            scope=BotCommandScopeDefault(),
        )
        await app.bot.set_my_commands(
            [BotCommand("start", "Головне меню"), BotCommand("clients", "Список клієнтів"),
             BotCommand("cancel", "Скасувати введення")],
            scope=BotCommandScopeChat(OWNER_ID),
        )
    except Exception as e:
        logger.warning("set_my_commands: %s", e)
    if PUBLIC_URL and MINI_APP_URL:
        await _set_menu_button(app.bot, OWNER_ID, f"{MINI_APP_URL}?api={quote(PUBLIC_URL, safe='')}&lang=uk&v={int(_time.time())}", "Кабінет")

def _verify_init_data(init_data: str) -> int | None:
    """Перевіряє підпис Telegram WebApp initData. Повертає Telegram ID або None.
    https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app"""
    if not init_data or not BOT_TOKEN:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    received_hash = pairs.pop("hash", "")
    check_string = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        return None
    try:
        if _time.time() - int(pairs.get("auth_date", "0")) > INIT_DATA_MAX_AGE:
            return None
        return int(json.loads(pairs["user"])["id"])
    except (KeyError, ValueError, TypeError):
        return None

# ══════════════════════════════════════════════════════════════════════════════
# ── БІБЛІОТЕКА РЕЦЕПТІВ (одна на всіх, грами підганяються під кожного клієнта) ──
# ══════════════════════════════════════════════════════════════════════════════
# Продукти: КБЖВ на 100 г (сирі м'ясо/риба, сухі крупи/макарони — як у раціонах).
# role: protein / carb / fat — частини рецепта, які масштабуються під клієнта;
#       veg — овочі/зелень/спеції: «без КБЖВ», не масштабуються.
# keys: фрагменти слів для розпізнавання (рос./укр., різні відмінки).
# Значення — стандартні довідкові (USDA / таблиці калорійності), тренер може їх змінити.

PRODUCTS_SEED = [
    # ── білок ──
    {"id": "tuna_steak",   "uk": "стейк тунця",            "ru": "стейк тунца",            "kcal": 109, "p": 24.4, "f": 0.5, "c": 0,    "role": "protein", "keys": ["стейк тун", "стейка тун", "стейк-тун"]},
    {"id": "tuna_can",     "uk": "тунець у власному соку", "ru": "тунец в собственном соку","kcal": 116, "p": 25.5, "f": 0.8, "c": 0,    "role": "protein", "keys": ["тунц", "тунец", "тунець", "тунця", "тунц"]},
    {"id": "turkey_mince", "uk": "індичий фарш 7%",        "ru": "фарш из индейки 7%",     "kcal": 150, "p": 19,   "f": 8,   "c": 0,    "role": "protein", "keys": ["фарш из индей", "фарша из индей", "индюшин фарш", "індичого фаршу", "індичий фарш", "фарш з індич", "фарш из филе индей"]},
    {"id": "turkey",       "uk": "філе індички",           "ru": "филе индейки",           "kcal": 115, "p": 24,   "f": 1.5, "c": 0,    "role": "protein", "keys": ["индейк", "індичк", "індич", "индюш"]},
    {"id": "chicken",      "uk": "куряче філе",            "ru": "куриное филе",           "kcal": 110, "p": 23.1, "f": 1.2, "c": 0,    "role": "protein", "keys": ["курин", "куряч", "курк", "курица", "курицы", "курятин", "chicken"]},
    {"id": "beef_lean",    "uk": "пісна яловичина",        "ru": "постная говядина",       "kcal": 150, "p": 21,   "f": 7,   "c": 0,    "role": "protein", "keys": ["говядин", "яловичин", "телятин"]},
    {"id": "cod",          "uk": "тріска",                 "ru": "треска",                 "kcal": 78,  "p": 17.8, "f": 0.7, "c": 0,    "role": "protein", "keys": ["треск", "тріск", "минта", "хек", "белая рыба", "белой рыбы", "біла риба", "білої риби"]},
    {"id": "salmon_salted","uk": "слабосолоний лосось",    "ru": "лосось слабосоленый",    "kcal": 195, "p": 22,   "f": 12,  "c": 0,    "role": "protein", "keys": ["лосос"]},
    {"id": "bacon",        "uk": "бекон",                  "ru": "бекон",                  "kcal": 400, "p": 14,   "f": 38,  "c": 1,    "role": "protein", "keys": ["бекон"]},
    {"id": "egg_white",    "uk": "яєчний білок",           "ru": "яичный белок",           "kcal": 52,  "p": 10.9, "f": 0.2, "c": 0.7,  "role": "protein", "keys": ["белок", "белка", "белков", "білок", "білки", "білка", "білків"], "piece_g": 33},
    {"id": "egg",          "uk": "яйце",                   "ru": "яйцо",                   "kcal": 143, "p": 12.6, "f": 9.5, "c": 0.7,  "role": "protein", "keys": ["яйц", "яєц", "яйце", "яйця", "яйца", "яиц"], "piece_g": 55},
    {"id": "cottage5",     "uk": "кисломолочний сир 5%",   "ru": "творог 5%",              "kcal": 121, "p": 17,   "f": 5,   "c": 1.8,  "role": "protein", "keys": ["творог", "творог", "творож", "кисломолочн", "творок"]},
    {"id": "greek_yog10",  "uk": "грецький йогурт 10%",    "ru": "греческий йогурт 10%",   "kcal": 133, "p": 5,    "f": 10,  "c": 4,    "role": "fat",     "keys": ["йогурт 10", "йогурта 10"]},
    {"id": "greek_yog",    "uk": "грецький йогурт 2%",     "ru": "греческий йогурт 2%",    "kcal": 73,  "p": 10,   "f": 2,   "c": 3.6,  "role": "protein", "keys": ["йогурт", "йогурта", "йогурту"]},
    {"id": "whey",         "uk": "протеїн",                "ru": "протеин",                "kcal": 380, "p": 75,   "f": 6,   "c": 8,    "role": "protein", "keys": ["протеин", "протеїн", "protein"]},
    {"id": "beans_white",  "uk": "біла квасоля консервована","ru": "фасоль белая консервированная","kcal": 114,"p": 7.3,"f": 0.3,"c": 20, "role": "carb",    "keys": ["фасол", "квасол"], "neg": ["стручк"]},
    # ── вуглеводи ──
    {"id": "rice_basmati", "uk": "рис басматі (сухий)",    "ru": "рис басмати (сухой)",    "kcal": 350, "p": 7.5,  "f": 0.6, "c": 78,   "role": "carb",    "keys": ["басмат"]},
    {"id": "rice",         "uk": "рис (сухий)",            "ru": "рис (сухой)",            "kcal": 345, "p": 7,    "f": 0.7, "c": 77,   "role": "carb",    "keys": ["рис", "рису", "риса"]},
    {"id": "buckwheat",    "uk": "гречка (суха)",          "ru": "гречка (сухая)",         "kcal": 343, "p": 13,   "f": 3.4, "c": 68,   "role": "carb",    "keys": ["гречк", "гречн"]},
    {"id": "quinoa",       "uk": "кіноа (суха)",           "ru": "киноа (сухая)",          "kcal": 368, "p": 14,   "f": 6,   "c": 64,   "role": "carb",    "keys": ["киноа", "кіноа"]},
    {"id": "oat_flour",    "uk": "вівсяне борошно",        "ru": "овсяная мука",           "kcal": 370, "p": 13,   "f": 7,   "c": 59,   "role": "carb",    "keys": ["овсян муки", "овсяной муки", "овсяная мука", "вівсяного борошна", "вівсяне борошно"]},
    {"id": "oats",         "uk": "вівсяні пластівці",      "ru": "овсяные хлопья",         "kcal": 370, "p": 13,   "f": 7,   "c": 60,   "role": "carb",    "keys": ["овсян", "вівсян", "овес"]},
    {"id": "semolina",     "uk": "манна крупа",            "ru": "манная крупа",           "kcal": 333, "p": 10.3, "f": 1,   "c": 70.6, "role": "carb",    "keys": ["манн"]},
    {"id": "pasta_wg",     "uk": "цільнозернова паста (суха)","ru": "цельнозерновая паста (сухая)","kcal": 348,"p": 13,"f": 2.5,"c": 68, "role": "carb",    "keys": ["цельнозернов паст", "цельнозерновой пасты", "паста цельнозерн", "цільнозернов паст"]},
    {"id": "pasta",        "uk": "макарони (сухі)",        "ru": "макароны (сухие)",       "kcal": 350, "p": 12,   "f": 1.5, "c": 71,   "role": "carb",    "keys": ["макарон", "паст"]},
    {"id": "grain",        "uk": "крупа (рис/гречка, суха)","ru": "крупа (рис/гречка, сухая)","kcal": 345,"p": 9,  "f": 1.5, "c": 74,   "role": "carb",    "keys": ["круп"]},
    {"id": "sweet_potato", "uk": "батат",                  "ru": "батат",                  "kcal": 86,  "p": 1.6,  "f": 0.1, "c": 20,   "role": "carb",    "keys": ["батат"]},
    {"id": "potato",       "uk": "картопля",               "ru": "картофель",              "kcal": 77,  "p": 2,    "f": 0.1, "c": 17,   "role": "carb",    "keys": ["картоф", "картопл"]},
    {"id": "pita_wg",      "uk": "цільнозернова піта",     "ru": "пита цельнозерновая",    "kcal": 262, "p": 9.8,  "f": 2.6, "c": 55,   "role": "carb",    "keys": ["пит"]},
    {"id": "bread_wg",     "uk": "цільнозерновий хліб",    "ru": "цельнозерновой хлеб",    "kcal": 247, "p": 13,   "f": 3.4, "c": 41,   "role": "carb",    "keys": ["хлеб", "хліб", "тост"]},
    {"id": "banana",       "uk": "банан",                  "ru": "банан",                  "kcal": 89,  "p": 1.1,  "f": 0.3, "c": 22.8, "role": "carb",    "keys": ["банан"], "piece_g": 120},
    {"id": "apple",        "uk": "яблуко",                 "ru": "яблоко",                 "kcal": 52,  "p": 0.3,  "f": 0.2, "c": 13.8, "role": "carb",    "keys": ["яблок", "яблук"], "piece_g": 150},
    {"id": "berries",      "uk": "ягоди",                  "ru": "ягоды",                  "kcal": 45,  "p": 0.9,  "f": 0.4, "c": 10,   "role": "carb",    "keys": ["ягод", "ягід", "клубник", "малин", "черник"]},
    {"id": "honey",        "uk": "мед",                    "ru": "мед",                    "kcal": 304, "p": 0.3,  "f": 0,   "c": 82,   "role": "carb",    "keys": ["мед", "мёд"]},
    {"id": "sugar",        "uk": "цукор",                  "ru": "сахар",                  "kcal": 400, "p": 0,    "f": 0,   "c": 100,  "role": "carb",    "keys": ["сахар", "цукор"]},
    {"id": "milk25",       "uk": "молоко 2,5%",            "ru": "молоко 2,5%",            "kcal": 52,  "p": 2.9,  "f": 2.5, "c": 4.7,  "role": "carb",    "keys": ["молока 2.5", "молоко 2.5", "молока 2,5", "молоко 2,5"]},
    {"id": "milk15",       "uk": "молоко 1,5%",            "ru": "молоко 1,5%",            "kcal": 44,  "p": 3,    "f": 1.5, "c": 4.7,  "role": "carb",    "keys": ["молок"]},
    # ── жири ──
    {"id": "coconut_milk", "uk": "кокосове молоко light",  "ru": "кокосовое молоко light", "kcal": 75,  "p": 0.7,  "f": 7,   "c": 1.6,  "role": "fat",     "keys": ["кокосов молок", "кокосового молока", "кокосовое молоко"]},
    {"id": "coconut_flakes","uk": "кокосова стружка",      "ru": "кокосовая стружка",      "kcal": 660, "p": 6.9,  "f": 64.5,"c": 24,   "role": "fat",     "keys": ["кокосов струж", "кокосовой стружки", "кокосовая стружка"]},
    {"id": "peanut_butter","uk": "арахісова паста",        "ru": "арахисовая паста",       "kcal": 588, "p": 25,   "f": 50,  "c": 20,   "role": "fat",     "keys": ["арахис", "арахіс"]},
    {"id": "butter",       "uk": "вершкове масло",         "ru": "сливочное масло",        "kcal": 748, "p": 0.5,  "f": 82.5,"c": 0.8,  "role": "fat",     "keys": ["сливочн", "вершков"]},
    {"id": "oil",          "uk": "олія",                   "ru": "масло (растительное)",   "kcal": 884, "p": 0,    "f": 100, "c": 0,    "role": "fat",     "keys": ["масла", "масло", "олії", "олія", "олію"]},
    {"id": "avocado",      "uk": "авокадо",                "ru": "авокадо",                "kcal": 160, "p": 2,    "f": 14.7,"c": 8.5,  "role": "fat",     "keys": ["авокадо"]},
    {"id": "cream_cheese", "uk": "крем-сир 25%",           "ru": "крем-сыр 25%",           "kcal": 250, "p": 6,    "f": 24,  "c": 3,    "role": "fat",     "keys": ["крем-сыр", "крем-сир", "крем сыр", "творожного сыра", "творожный сыр", "творожного сиру", "творожн сыр"]},
    {"id": "feta",         "uk": "фета",                   "ru": "фета",                   "kcal": 264, "p": 14,   "f": 21,  "c": 4,    "role": "fat",     "keys": ["фет"]},
    {"id": "hummus",       "uk": "хумус",                  "ru": "хумус",                  "kcal": 166, "p": 8,    "f": 9.6, "c": 14,   "role": "fat",     "keys": ["хумус"]},
    # ── соуси (рахуються, але не масштабуються) ──
    {"id": "tomato_sauce", "uk": "томатний соус",          "ru": "томатный соус",          "kcal": 30,  "p": 1.3,  "f": 0.2, "c": 6,    "role": "fixed",   "keys": ["томатн"]},
    {"id": "soy_sauce",    "uk": "соєвий соус",            "ru": "соевый соус",            "kcal": 53,  "p": 8,    "f": 0.6, "c": 4.9,  "role": "fixed",   "keys": ["соев", "соєв"]},
]
# Скільки грамів у ложці/штуці (для «1.5 ч.л. оливкового масла», «2 яйця»)
SPOON_G = {"ч.л.": 5, "ст.л.": 14}
# Овочі/спеції — «без КБЖВ», не масштабуються, але показуються клієнту
VEG_WORDS = ("огур", "огір", "помидор", "помідор", "томат", "черри", "черрі", "шпинат", "капуст", "морков", "морк", "лук",
             "цибул", "брокколи", "броколі", "кабач", "гриб", "шампин", "шампін", "салат", "руккол", "рукол", "сельдер", "селер",
             "перец", "перець", "баклажан", "зелень", "укроп", "кріп", "петрушк", "кинз", "базилик", "чеснок", "часник",
             "имбир", "імбир", "лимон", "лайм", "специ", "спеці", "соль", "сіль", "паприк", "корица", "кориц", "ванил", "ваніл",
             "куркум", "горчиц", "гірчиц", "орегано", "тимьян", "чебрец", "мускат", "кунжут ", "кунжут,", "вода", "овощ", "овоч",
             "стручков", "лавров", "лист", "без кбжу")

_PROD_INDEX: list = []

def _norm_txt(s: str) -> str:
    return " " + re.sub(r"\s+", " ", str(s).lower().replace("ё", "е").replace("’", "'")) + " "

def _match_product(text: str, products: list) -> dict | None:
    t = _norm_txt(text)
    best = None
    for p in products:
        if any(n in t for n in p.get("neg", [])):
            continue
        for k in p.get("keys", []):
            if k.lower() in t:
                if best is None or len(k) > best[0]:
                    best = (len(k), p)
    return best[1] if best else None

def parse_ingredient_line(line: str, products: list) -> list[dict]:
    """«110г овсяной крупы», «1.5 ч.л. оливкового масла», «3 целых яйца», «огурец 120г, помидоры 150г — без кбжу»
    → [{"p": product_id|None, "g": grams|None, "n": текст, "pcs": штуки|None}]"""
    out = []
    raw = str(line).strip()
    if not raw:
        return out
    no_kbzhv = "без кбжу" in raw.lower()
    # ділимо по «+» і комах, але не всередині дужок
    parts, buf, depth = [], "", 0
    i = 0
    while i < len(raw):
        ch = raw[i]
        depth += ch == "("; depth -= ch == ")" and depth > 0
        if depth == 0 and raw.startswith(" + ", i):
            parts.append(buf); buf = ""; i += 3; continue
        if depth == 0 and ch == "," and re.match(r",\s*[\dА-Яа-яІіЇїЄєЁё]", raw[i:]):
            parts.append(buf); buf = ""; i += 1; continue
        buf += ch; i += 1
    parts.append(buf)
    parts = [x.strip() for x in parts if x.strip()]
    for part in parts:
        clean = re.sub(r"—\s*без кбжу", "", part, flags=re.I).strip(" ,;")
        if not clean:
            continue
        # альтернативи («(или 425г картофеля)», «… или постной говядины») — тільки текст, не рахуються
        macro_txt = re.sub(r"\(\s*(?:или|або|or)\b[^)]*\)?", "", clean, flags=re.I)
        macro_txt = re.split(r"\s(?:или|або|or)\s", macro_txt, maxsplit=1, flags=re.I)[0].strip()
        has_num = bool(re.search(r"\d", macro_txt))
        if out and not has_num and out[-1].get("p"):
            alt = re.search(r"\b(или|або|or)\b", clean, re.I)
            mp = _match_product(macro_txt, products)
            if alt or (mp and mp["role"] == products_by_role(out[-1]["p"], products)):
                out[-1]["n"] += ", " + clean     # «куриного филе, индейки или говядины» — одна позиція
                continue
        low = _norm_txt(macro_txt)
        prod = None if no_kbzhv else _match_product(macro_txt, products)
        veg_like = any(w in low for w in VEG_WORDS)
        if prod and veg_like and prod["role"] in ("fat",) and prod["id"] == "oil" and re.search(r"масл|олі", low) is None:
            prod = None
        grams = None; pcs = None
        m_sp = re.search(r"(\d+(?:[.,]\d+)?)\s*(ч\.?\s*л\.?|ст\.?\s*л\.?)", macro_txt, re.I)
        m_g = re.search(r"(\d+(?:[.,]\d+)?)\s*(г|гр|g|мл|ml)\b", macro_txt, re.I)
        m_paren = re.search(r"\(\s*~?\s*(\d+(?:[.,]\d+)?)\s*(г|мл)\s*\)", macro_txt, re.I)
        m_lead = re.match(r"^\s*(\d+(?:[.,]\d+)?|½|1/2)\s+(?![гмч]|ст)", macro_txt)
        num = lambda s: 0.5 if s in ("½", "1/2") else float(s.replace(",", "."))
        if m_sp:
            spoon = "ч.л." if m_sp.group(2).lower().startswith("ч") else "ст.л."
            grams = num(m_sp.group(1)) * SPOON_G[spoon]
            if not prod and re.search(r"масл|олі", low):
                prod = next((p for p in products if p["id"] == "oil"), None)
        elif m_paren:
            grams = num(m_paren.group(1))
        elif m_g:
            grams = num(m_g.group(1))
        elif m_lead and prod and prod.get("piece_g"):
            pcs = num(m_lead.group(1)); grams = pcs * prod["piece_g"]
        if prod and (veg_like and prod["role"] == "fixed" and grams is None):
            prod = None
        if prod and grams is None and prod["role"] != "fixed":
            prod = None   # продукт без кількості («по вкусу») — показуємо як текст
        name = re.sub(r"^\s*[\d.,½/]+\s*(г|гр|мл|ч\.?\s*л\.?|ст\.?\s*л\.?)?\.?\s*", "", clean, flags=re.I).strip()
        out.append({"p": prod["id"] if prod else None, "g": round(grams, 1) if grams is not None and prod else None,
                    "pcs": pcs if prod and prod.get("piece_g") else None, "n": name or clean,
                    "raw_g": grams if not prod else None})
    return out

def products_by_role(pid, products):
    return next((p["role"] for p in products if p["id"] == pid), None)

def recipe_macros(ings: list, products_by_id: dict) -> dict:
    tot = {"kcal": 0.0, "p": 0.0, "f": 0.0, "c": 0.0}
    for it in ings:
        pr = products_by_id.get(it.get("p"))
        if pr and it.get("g"):
            k = it["g"] / 100
            for f in tot:
                tot[f] += pr[f] * k
    return {k: round(v) for k, v in tot.items()}

def _slug_id(name: str, taken: set) -> str:
    base = "r" + hashlib.sha1(name.strip().lower().encode()).hexdigest()[:8]
    rid, n = base, 2
    while rid in taken:
        rid, n = f"{base}{n}", n + 1
    return rid


_LIB_CACHE: dict = {"at": 0.0, "products": None, "recipes": None}

def _load_library(force: bool = False) -> tuple[list, list]:
    """Продукти і рецепти бібліотеки (приватний репозиторій, кеш 2 хв)."""
    if not force and _LIB_CACHE["recipes"] is not None and _time.time() - _LIB_CACHE["at"] < 120:
        return _LIB_CACHE["products"], _LIB_CACHE["recipes"]
    prods = _gh_read("library/products.json") or (_LIB_CACHE["products"] or PRODUCTS_SEED)
    recs = _gh_read("library/recipes.json")
    if recs is None:
        recs = _LIB_CACHE["recipes"] if _LIB_CACHE["recipes"] is not None else []
    if isinstance(recs, dict):
        recs = recs.get("recipes", [])
    _LIB_CACHE.update(at=_time.time(), products=prods, recipes=recs)
    return prods, recs

def _save_library_recipes(recs: list) -> bool:
    ok = _gh_write("library/recipes.json", recs, "update recipe library") if GITHUB_TOKEN else True
    if ok:
        _LIB_CACHE.update(at=_time.time(), recipes=recs)
    return ok

def _lib_recipe(rid: str) -> dict | None:
    """Рецепт за id (або за старим id злитого дубліката)."""
    recs = _load_library()[1]
    return next((r for r in recs if r["id"] == rid), None) or next((r for r in recs if rid in (r.get("aliases") or [])), None)

def _recipe_name(r: dict, lang: str) -> str:
    return (r.get("name_ru") or r["name"]) if lang == "ru" else r["name"]

def _public_library() -> dict:
    prods, recs = _load_library()
    return {
        "products": {p["id"]: {k: p.get(k) for k in ("uk", "ru", "kcal", "p", "f", "c", "role", "piece_g", "keys", "neg")} for p in prods},
        "recipes": [{k: r.get(k) for k in ("id", "name", "name_ru", "aliases", "meals", "ingredients", "steps", "steps_ru", "note", "note_ru", "photo")}
                    for r in recs if r.get("visible", True)],
    }

# ══════════════════════════════════════════════════════════════════════════════
# ── ЩОДЕННІ ДАНІ КЛІЄНТІВ (вага, «мій день», нагадування) ────────────────────
# ══════════════════════════════════════════════════════════════════════════════
# Зберігаються в Supabase (SUPABASE_URL + SUPABASE_KEY). Без них — локальні
# JSON-файли (для тестів). Таблиці: weights, day_log, reminders.

SUPABASE_URL = re.sub(r"/(rest|auth)/v1/?.*$", "", os.getenv("SUPABASE_URL", "").strip().rstrip("/")).rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
TRACK_DIR    = Path(os.getenv("TRACK_DIR", "tracking_local"))
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo(os.getenv("TZ_NAME", "Europe/Kyiv"))
except Exception:                       # без tzdata — UTC+2
    from datetime import timezone as _tz
    TZ = _tz(timedelta(hours=2))

def _now_local() -> datetime:
    return datetime.now(TZ)

def _today_local() -> date:
    return _now_local().date()

import threading as _threading
_STORE_LOCK = _threading.Lock()

class _Store:
    """Тонкий шар над Supabase REST (або локальними файлами)."""

    def __init__(self):
        self.remote = bool(SUPABASE_URL and SUPABASE_KEY)

    # ── низький рівень ──────────────────────────────────────────────────────
    def _req(self, method: str, table: str, params: dict | None = None, body=None, prefer: str | None = None):
        headers = {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}", "Content-Type": "application/json"}
        if prefer:
            headers["Prefer"] = prefer
        r = _requests.request(method, f"{SUPABASE_URL}/rest/v1/{table}", params=params, json=body, headers=headers, timeout=12)
        if r.status_code >= 300:
            raise RuntimeError(f"supabase {method} {table}: {r.status_code} {r.text[:200]}")
        return r.json() if r.text.strip() else None

    def _local(self, table: str) -> list:
        f = TRACK_DIR / f"{table}.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []

    def _local_save(self, table: str, rows: list):
        TRACK_DIR.mkdir(parents=True, exist_ok=True)
        (TRACK_DIR / f"{table}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    def _select(self, table: str, filters: dict, cols: str, order: str | None = None) -> list:
        if self.remote:
            params = {"select": cols, **filters}
            if order:
                params["order"] = order
            return self._req("GET", table, params) or []
        rows = self._local(table)
        def ok(r):
            for k, v in filters.items():
                op, val = v.split(".", 1)
                if op == "eq" and str(r.get(k)) != val: return False
                if op == "gte" and str(r.get(k)) < val: return False
            return True
        out = [{c: r.get(c) for c in cols.split(",")} for r in rows if ok(r)]
        if order:
            out.sort(key=lambda r: r.get(order.split(".")[0]) or "")
        return out

    def _upsert(self, table: str, row: dict, keys: tuple):
        if self.remote:
            self._req("POST", table, {"on_conflict": ",".join(keys)}, [row], "resolution=merge-duplicates,return=minimal")
            return
        with _STORE_LOCK:
            rows = [r for r in self._local(table) if any(r.get(k) != row.get(k) for k in keys)]
            rows.append(row)
            self._local_save(table, rows)

    def _delete(self, table: str, match: dict):
        if self.remote:
            self._req("DELETE", table, {k: f"eq.{v}" for k, v in match.items()})
            return
        with _STORE_LOCK:
            self._local_save(table, [r for r in self._local(table) if any(str(r.get(k)) != str(v) for k, v in match.items())])

    # ── вага ────────────────────────────────────────────────────────────────
    def weights(self, slug: str, since: date) -> list[dict]:
        rows = self._select("weights", {"client_slug": f"eq.{slug}", "day": f"gte.{since.isoformat()}"}, "day,kg", "day.asc")
        return [{"day": str(r["day"]), "kg": float(r["kg"])} for r in rows]

    def set_weight(self, slug: str, day: str, kg: float | None):
        if kg is None:
            self._delete("weights", {"client_slug": slug, "day": day})
        else:
            self._upsert("weights", {"client_slug": slug, "day": day, "kg": round(kg, 1)}, ("client_slug", "day"))

    # ── «мій день» ──────────────────────────────────────────────────────────
    def day_logs(self, slug: str, since: date) -> dict:
        rows = self._select("day_log", {"client_slug": f"eq.{slug}", "day": f"gte.{since.isoformat()}"}, "day,picks,done", "day.asc")
        out = {}
        for r in rows:
            picks = dict(r.get("picks") or {})
            ph, bp, mz = picks.pop("ph", None), picks.pop("bp", None), picks.pop("mz", None)
            out[str(r["day"])] = {"picks": picks, "done": r.get("done") or [], "photos": ph if isinstance(ph, dict) else {},
                                  "body": bp if isinstance(bp, dict) else {}, "mz": mz if isinstance(mz, dict) else None}
        return out

    def day_log(self, slug: str, day: str) -> dict:
        return self.day_logs(slug, date.fromisoformat(day)).get(day) or {"picks": {}, "done": [], "photos": {}, "body": {}, "mz": None}

    def set_day(self, slug: str, day: str, picks: dict, done: list, photos: dict | None = None,
                body: dict | None = None, mz: dict | None = None):
        picks = {k: v for k, v in picks.items() if k not in ("ph", "bp", "mz")}
        if photos:
            picks["ph"] = photos          # фото прийомів: {"0": file_id, ...} — окремої таблиці не треба
        if body:
            picks["bp"] = body            # фото прогресу: {"pf"|"ps"|"pb": file_id} (спереду / збоку / ззаду)
        if mz:
            picks["mz"] = mz              # заміри тіла: {"v": {"waist": 78.5, ...}, "eve": 0, "cyc": 12, "note": "..."}
        self._upsert("day_log", {"client_slug": slug, "day": day, "picks": picks, "done": done}, ("client_slug", "day"))

    def _resave(self, slug: str, day: str, **kw):
        cur = self.day_log(slug, day)
        args = {"photos": cur.get("photos"), "body": cur.get("body"), "mz": cur.get("mz"), **kw}
        self.set_day(slug, day, cur.get("picks") or {}, cur.get("done") or [], **args)

    def set_photo(self, slug: str, day: str, key: str, file_id: str | None):
        ph = dict(self.day_log(slug, day).get("photos") or {})
        if file_id:
            ph[key] = file_id
        else:
            ph.pop(key, None)
        self._resave(slug, day, photos=ph)

    def set_body_photo(self, slug: str, day: str, key: str, file_id: str | None):
        bp = dict(self.day_log(slug, day).get("body") or {})
        if file_id:
            bp[key] = file_id
        else:
            bp.pop(key, None)
        self._resave(slug, day, body=bp)

    def set_measures(self, slug: str, day: str, mz: dict | None):
        self._resave(slug, day, mz=mz)

    def body_logs(self, slug: str, since: date) -> list[dict]:
        """Дні із замірами або фото прогресу (довга історія для профілю)."""
        out = []
        for d, v in self.day_logs(slug, since).items():
            if v.get("mz") or v.get("body"):
                out.append({"day": d, "mz": v.get("mz"), "photos": sorted((v.get("body") or {}).keys())})
        return out

    # ── нагадування ─────────────────────────────────────────────────────────
    # Колонка weigh_at (час зважування) з'явилась пізніше: поки її немає в базі,
    # працюємо без неї (час — за замовчуванням).
    has_weigh_at: bool | None = None
    _weigh_at_checked: float = 0.0

    def _rem_cols(self) -> str:
        # якщо колонки не було — раз на 10 хв перевіряємо знову (тренер міг додати її в Supabase)
        if self.has_weigh_at is False and _time.time() - self._weigh_at_checked > 600:
            self.has_weigh_at = None
        if self.has_weigh_at is None:
            self._weigh_at_checked = _time.time()
            if not self.remote:
                self.has_weigh_at = True
            else:
                try:
                    self._req("GET", "reminders", {"select": "weigh_at", "limit": "1"})
                    self.has_weigh_at = True
                except Exception:
                    self.has_weigh_at = False
        return "meals,weigh,shop" + (",weigh_at" if self.has_weigh_at else "")

    @staticmethod
    def _rem_norm(r: dict | None) -> dict:
        if not r:   # клієнт ще нічого не налаштовував — щоденне нагадування про вагу увімкнене
            return {"meals": False, "weigh": True, "shop": False, "weigh_at": WEIGH_TIME, "default": True}
        at = r.get("weigh_at")
        return {"meals": bool(r.get("meals")), "weigh": bool(r.get("weigh")), "shop": bool(r.get("shop")),
                "weigh_at": at if isinstance(at, str) and re.fullmatch(r"\d{2}:\d{2}", at) else WEIGH_TIME}

    def reminders(self, slug: str) -> dict:
        rows = self._select("reminders", {"client_slug": f"eq.{slug}"}, self._rem_cols())
        out = self._rem_norm(rows[0] if rows else None)
        out["time_ok"] = bool(self.has_weigh_at)
        return out

    def set_reminders(self, slug: str, rem: dict):
        row = {"client_slug": slug, **{k: bool(rem.get(k)) for k in ("meals", "weigh", "shop")}}
        at = str(rem.get("weigh_at") or "")
        if self.has_weigh_at is None:
            self._rem_cols()
        if self.has_weigh_at and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
            row["weigh_at"] = at
        self._upsert("reminders", row, ("client_slug",))

    def all_reminders(self) -> dict:
        return {r["client_slug"]: r for r in self._select("reminders", {}, "client_slug," + self._rem_cols())}

    # ── для тренера (усі клієнти) ───────────────────────────────────────────
    def all_weights(self, since: date) -> list[dict]:
        return self._select("weights", {"day": f"gte.{since.isoformat()}"}, "client_slug,day,kg", "day.asc")

    def all_day_logs(self, since: date) -> list[dict]:
        return self._select("day_log", {"day": f"gte.{since.isoformat()}"}, "client_slug,day,done", "day.asc")

STORE = _Store()

def _track_writable() -> bool:
    # Без Supabase дані писалися б у тимчасові файли Render і зникали б при перезапуску —
    # тому записи вмикаються тільки з базою (або явно для локальних тестів).
    return STORE.remote or os.getenv("TRACK_ALLOW_LOCAL") == "1"

def _track_for(client: dict, readonly: bool = False) -> dict:
    readonly = readonly or not _track_writable()
    today = _today_local()
    slug = client["slug"]
    try:
        days = STORE.day_logs(slug, today - timedelta(days=120))
        for v in days.values():
            v.pop("body", None); v.pop("mz", None)
        return {
            "weights": STORE.weights(slug, today - timedelta(days=400)),
            "days": days,
            "body": STORE.body_logs(slug, today - timedelta(days=730)),
            "reminders": {**STORE.reminders(slug), **_prog_rem(client)},
            "today": today.isoformat(),
            "readonly": readonly,
            "ok": True,
        }
    except Exception as e:
        logger.error("track read %s: %s", slug, e)
        return {"weights": [], "days": {}, "body": [], "reminders": {}, "today": today.isoformat(), "readonly": True, "ok": False}

def _valid_day(s: str) -> str | None:
    try:
        d = date.fromisoformat(str(s))
    except ValueError:
        return None
    return d.isoformat() if abs((d - _today_local()).days) <= 2 else None

# ── Профіль: заміри тіла і фото прогресу ─────────────────────────────────────
MEASURE_KEYS = ("neck", "shoulders", "chest", "bicep_r", "bicep_l", "forearm_r", "forearm_l", "waist", "belly", "hips",
                "thigh_r", "thigh_l", "calf_r", "calf_l")
MEASURE_NAMES = {"neck": "Шия", "shoulders": "Плечі", "chest": "Груди", "bicep_r": "Біцепс П", "bicep_l": "Біцепс Л",
                 "forearm_r": "Передпліччя П", "forearm_l": "Передпліччя Л", "waist": "Талія", "belly": "Живіт", "hips": "Сідниці",
                 "thigh_r": "Стегно П", "thigh_l": "Стегно Л", "calf_r": "Литка П", "calf_l": "Литка Л"}
BODY_KEYS = ("pf", "ps", "pb")
BODY_NAMES = {"uk": {"pf": "спереду", "ps": "збоку", "pb": "ззаду"}, "ru": {"pf": "спереди", "ps": "сбоку", "pb": "сзади"}}
EVE_NAMES = ["", "багато солі / фастфуд", "алкоголь", "читміл", "пізня вечеря"]

def _prog_rem(client: dict) -> dict:
    """Нагадування про заміри (раз на 2 тижні) і фото прогресу (щотижня). За замовчуванням увімкнені, у неділю."""
    r = client.get("prog_rem") or {}
    dow = r.get("dow")
    return {"measure": r.get("measure", True) is not False, "photos": r.get("photos", True) is not False,
            "prog_dow": dow if isinstance(dow, int) and 0 <= dow <= 6 else 6}

def _set_prog_rem(client: dict, rem: dict):
    if not any(k in rem for k in ("measure", "photos", "prog_dow")):
        return
    dow = rem.get("prog_dow")
    new = {"measure": bool(rem.get("measure", True)), "photos": bool(rem.get("photos", True)),
           "dow": dow if isinstance(dow, int) and 0 <= dow <= 6 else 6}
    if client.get("prog_rem") != new:
        client["prog_rem"] = new
        _save_client(client)

def _last_measures(slug: str, before: str | None = None, days: int = 730) -> dict | None:
    rows = [b for b in STORE.body_logs(slug, _today_local() - timedelta(days=days)) if b.get("mz") and (not before or b["day"] < before)]
    return {"day": rows[-1]["day"], **rows[-1]["mz"]} if rows else None

def _notify_measures(client: dict, day: str, mz: dict, prev: dict | None):
    """Тренеру — коротке повідомлення з новими замірами і різницею з минулими."""
    if not OWNER_ID:
        return
    try:
        lines = [f"📏 <b>{html.escape(_display(client))}</b> · заміри {date.fromisoformat(day).strftime('%d.%m')}"]
        pv = (prev or {}).get("v") or {}
        for k in MEASURE_KEYS:
            if k in mz["v"]:
                line = f"{MEASURE_NAMES[k]}: {mz['v'][k]:g} см"
                if k in pv:
                    d = round(mz["v"][k] - pv[k], 1)
                    line += f" ({'+' if d > 0 else ''}{d:g})" if d else " (=)"
                lines.append(line)
        if prev:
            lines.append(f"<i>у дужках — різниця з {date.fromisoformat(prev['day']).strftime('%d.%m')}</i>")
        if mz.get("eve"):
            lines.append(f"Вечір напередодні: {EVE_NAMES[mz['eve']]}")
        if mz.get("cyc"):
            lines.append(f"День циклу: {mz['cyc']}")
        if mz.get("note"):
            lines.append(f"💬 {html.escape(mz['note'])}")
        _requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                       json={"chat_id": OWNER_ID, "text": "\n".join(lines), "parse_mode": "HTML",
                             "reply_markup": _note_kb(client["slug"])}, timeout=20)
    except Exception as e:
        logger.warning("measure notify %s: %s", client.get("slug"), e)

def _track_write(init_data: str, body: dict) -> tuple[int, dict]:
    tg_id = _verify_init_data(init_data)
    if tg_id is None:
        return 401, {"error": "unauthorized"}
    client = _client_by_tg(tg_id)
    if not client or not _access_status(client)[0]:
        return 403, {"error": "forbidden"}
    slug, op = client["slug"], body.get("op")
    if not _track_writable():
        return 503, {"error": "storage_off"}
    try:
        if op == "weight":
            day = _valid_day(body.get("day"))
            kg = body.get("kg")
            if not day or (kg is not None and not (25 <= float(kg) <= 350)):
                return 400, {"error": "bad_weight"}
            STORE.set_weight(slug, day, None if kg is None else float(kg))
        elif op == "day":
            day = _valid_day(body.get("day"))
            picks = {}
            for k, v in (body.get("picks") or {}).items():
                if isinstance(v, str) and (re.fullmatch(r"r:[a-z0-9]{1,24}", v) or v == "out"):
                    picks[str(int(k))] = v            # рецепт з бібліотеки або «поза домом»
                else:
                    picks[str(int(k))] = int(v)       # рекомендований варіант тренера
            done = sorted({int(x) for x in (body.get("done") or []) if 0 <= int(x) < 10})
            if not day:
                return 400, {"error": "bad_day"}
            cur = STORE.day_log(slug, day)
            STORE.set_day(slug, day, picks, done, cur.get("photos"), cur.get("body"), cur.get("mz"))
        elif op == "unphoto":
            day = _valid_day(body.get("day"))
            key = str(body.get("k") or "")
            if not day or not re.fullmatch(r"x?\d{1,2}", key):
                return 400, {"error": "bad_value"}
            STORE.set_photo(slug, day, key, None)
        elif op == "reminders":
            rem = body.get("reminders") or {}
            STORE.set_reminders(slug, rem)
            _set_prog_rem(client, rem)
        elif op == "measure":
            day = _valid_day(body.get("day"))
            if not day:
                return 400, {"error": "bad_day"}
            vals = {}
            for k, v in (body.get("v") or {}).items():
                if k in MEASURE_KEYS and v not in (None, ""):
                    x = float(str(v).replace(",", "."))
                    if not (10 <= x <= 250):
                        return 400, {"error": "bad_value"}
                    vals[k] = round(x, 1)
            if not vals:
                STORE.set_measures(slug, day, None)
            else:
                prev = _last_measures(slug, before=day)
                mz = {"v": vals}
                eve = body.get("eve")
                if isinstance(eve, int) and 0 < eve <= 4:
                    mz["eve"] = eve
                cyc = body.get("cyc")
                if isinstance(cyc, int) and 1 <= cyc <= 60:
                    mz["cyc"] = cyc
                note = str(body.get("note") or "").strip()[:300]
                if note:
                    mz["note"] = note
                STORE.set_measures(slug, day, mz)
                if not body.get("part"):      # частковий запис (по одній зоні) — тренеру повідомимо одним разом
                    _notify_measures(client, day, mz, prev)
        elif op == "unbody":
            day = _valid_day(body.get("day"))
            key = str(body.get("k") or "")
            if not day or key not in BODY_KEYS:
                return 400, {"error": "bad_value"}
            STORE.set_body_photo(slug, day, key, None)
        else:
            return 400, {"error": "bad_op"}
    except (TypeError, ValueError):
        return 400, {"error": "bad_value"}
    except Exception as e:
        logger.error("track write %s %s: %s", slug, op, e)
        return 500, {"error": "server"}
    return 200, {"ok": True, "track": _track_for(client)}

# ── Статистика тижня (для тренера) ───────────────────────────────────────────

def _avg(xs):
    return round(sum(xs) / len(xs), 1) if xs else None

def _client_stats(client: dict, weights: list[dict], logs: list[dict], today: date | None = None) -> dict:
    """weights/logs — рядки цього клієнта. Повертає середні по тижнях і виконання плану."""
    today = today or _today_local()
    def week(n):  # n=0 — останні 7 днів
        lo, hi = today - timedelta(days=7 * n + 6), today - timedelta(days=7 * n)
        return [w["kg"] for w in weights if lo <= date.fromisoformat(str(w["day"])[:10]) <= hi]
    w0, w1, w2 = _avg(week(0)), _avg(week(1)), _avg(week(2))
    n_meals = len(client.get("meals") or []) or 1
    recent = [l for l in logs if date.fromisoformat(str(l["day"])[:10]) > today - timedelta(days=7)]
    full_days = sum(1 for l in recent if len(l.get("done") or []) >= n_meals)
    last_w = weights[-1] if weights else None
    stall = (w0 is not None and w1 is not None and w2 is not None and abs(w0 - w1) < 0.2 and abs(w1 - w2) < 0.2)
    return {"avg": w0, "prev": w1, "delta": round(w0 - w1, 1) if w0 is not None and w1 is not None else None,
            "checkins": len(week(0)), "full_days": full_days, "logged_days": len(recent),
            "last": last_w, "stall": stall}

def _progress_lines(client: dict) -> str:
    """Рядки «Прогрес» для картки клієнта."""
    today = _today_local()
    try:
        ws = STORE.weights(client["slug"], today - timedelta(days=28))
        logs = [{"day": d, **v} for d, v in STORE.day_logs(client["slug"], today - timedelta(days=7)).items()]
    except Exception as e:
        logger.warning("progress %s: %s", client["slug"], e)
        return ""
    if not ws and not logs:
        return "\n📈 Прогрес: клієнт ще нічого не відмічав"
    st = _client_stats(client, ws, logs, today)
    out = []
    if st["last"]:
        line = f"📈 Вага: {st['last']['kg']} кг ({date.fromisoformat(st['last']['day']).strftime('%d.%m')})"
        if st["avg"] is not None:
            line += f" · тиждень {st['avg']}"
            if st["delta"] is not None:
                line += f" ({'+' if st['delta'] > 0 else ''}{st['delta']})"
        if st["stall"]:
            line += " · ⚠️ стоїть 2 тижні"
        out.append(line)
    out.append(f"✅ План виконано: {st['full_days']} з 7 днів · відмічався {st['logged_days']} дн.")
    nph = sum(len(v.get("photos") or {}) for v in STORE.day_logs(client["slug"], today - timedelta(days=6)).values())
    out.append(f"📸 Фото тарілок за 7 днів: {nph}" + (" — дивись «📈 Прогрес і фото»" if nph else ""))
    return "\n" + "\n".join(out)

async def _weekly_summary(ctx: ContextTypes.DEFAULT_TYPE):
    """Щопонеділка тренеру: хто як іде за тиждень."""
    today = _today_local()
    try:
        ws_all = STORE.all_weights(today - timedelta(days=21))
        logs_all = STORE.all_day_logs(today - timedelta(days=7))
    except Exception as e:
        logger.error("weekly summary: %s", e)
        return
    down, up, stall, quiet, react = [], [], [], [], []
    for c in sorted(_live(), key=_sort_key):
        if not c.get("telegram_id") or not c.get("meals") or not _access_status(c)[0]:
            continue
        ws = [w for w in ws_all if w["client_slug"] == c["slug"]]
        logs = [l for l in logs_all if l["client_slug"] == c["slug"]]
        st = _client_stats(c, ws, logs, today)
        name = html.escape(_display(c))
        tail = f" · план {st['full_days']}/7"
        react.append(c)
        if not st["checkins"] and not st["logged_days"]:
            quiet.append(name)
        elif st["stall"]:
            stall.append(f"{name}: {st['avg']} кг{tail}")
        elif st["delta"] is not None and st["delta"] < 0:
            down.append(f"{name}: {st['delta']} кг → {st['avg']}{tail}")
        elif st["delta"] is not None:
            up.append(f"{name}: +{st['delta']} кг → {st['avg']}{tail}")
        else:
            up.append(f"{name}: {st['avg'] or '—'} кг (мало даних){tail}")
    parts = ["📊 <b>Підсумок тижня</b>"]
    for title, lst in (("📉 Вага знижується", down), ("📈 Вага росте / мало даних", up),
                       ("⏸ Стоїть 2 тижні", stall), ("😶 Не відмічались цього тижня", quiet)):
        if lst:
            parts.append(f"\n<b>{title}</b> ({len(lst)})\n" + "\n".join(f"• {x}" for x in lst[:40]))
    if len(parts) == 1:
        parts.append("\nПоки немає даних — клієнти ще не відмічали вагу.")
    else:
        parts.append("\n💬 Натисни ім'я нижче, щоб написати клієнту коментар.")
    btns = [InlineKeyboardButton(f"💬 {_display(c)[:20]}", callback_data=f"nt:{c['slug']}") for c in react[:30]]
    kb = InlineKeyboardMarkup([btns[i:i + 2] for i in range(0, len(btns), 2)]) if btns else None
    await ctx.bot.send_message(OWNER_ID, "\n".join(parts), parse_mode="HTML", reply_markup=kb)

# ── Нагадування клієнтам ─────────────────────────────────────────────────────

REMIND_TEXTS = {
    "uk": {"meal": "🍽 Час: <b>{meal}</b>{dish}", "dish": "\nСьогодні в плані: {name}",
           "weigh": "⚖️ Час зважитися! Натщесерце, після туалету — і запиши вагу в плані. Це 10 секунд 🙂",
           "shop": "🛒 Неділя — час закупитися на тиждень. Список покупок уже готовий у плані.",
           "btn": "🍽 Відкрити план", "btn_w": "⚖️ Записати вагу",
           "measure": "📏 Сьогодні день замірів. Зранку, натщесерце, до тренування. Торкнись зони на тілі — підкажу, де тримати стрічку.",
           "photos": "📸 Час фото прогресу: спереду, збоку і ззаду. Те саме місце, світло й одяг, що минулого разу.",
           "both": "📏 Сьогодні день замірів і фото прогресу. Зранку, натщесерце, до тренування: заміри тіла і 3 фото. Займе 5 хвилин.",
           "btn_p": "📏 Відкрити профіль"},
    "ru": {"meal": "🍽 Время: <b>{meal}</b>{dish}", "dish": "\nСегодня в плане: {name}",
           "weigh": "⚖️ Время взвеситься! Натощак, после туалета — и запиши вес в плане. Это 10 секунд 🙂",
           "shop": "🛒 Воскресенье — время закупиться на неделю. Список покупок уже готов в плане.",
           "btn": "🍽 Открыть план", "btn_w": "⚖️ Записать вес",
           "measure": "📏 Сегодня день замеров. Утром, натощак, до тренировки. Коснись зоны на теле — подскажу, где держать ленту.",
           "photos": "📸 Время фото прогресса: спереди, сбоку и сзади. То же место, свет и одежда, что в прошлый раз.",
           "both": "📏 Сегодня день замеров и фото прогресса. Утром, натощак, до тренировки: замеры тела и 3 фото. Займёт 5 минут.",
           "btn_p": "📏 Открыть профиль"},
}
_REMIND_SENT: set = set()
_REMIND_CACHE: dict = {"at": 0.0, "rem": {}}
WEIGH_TIME, SHOP_TIME = os.getenv("WEIGH_TIME", "08:00"), os.getenv("SHOP_TIME", "10:00")

async def _send_reminders(ctx: ContextTypes.DEFAULT_TYPE):
    now = _now_local()
    hm, today = now.strftime("%H:%M"), now.date().isoformat()
    if _time.time() - _REMIND_CACHE["at"] > 300:
        try:
            _REMIND_CACHE.update(at=_time.time(), rem=STORE.all_reminders())
        except Exception as e:
            logger.warning("reminders load: %s", e)
    rem_all = _REMIND_CACHE["rem"]
    if not _REMIND_CACHE["at"]:
        return   # базу ще не прочитали — не шлемо «за замовчуванням» наосліп
    for c in _live():
        rem = STORE._rem_norm(rem_all.get(c["slug"]))
        if not c.get("telegram_id") or not c.get("meals") or not _access_status(c)[0]:
            continue
        lang = "ru" if c.get("lang") == "ru" else "uk"
        T_ = REMIND_TEXTS[lang]
        msgs = []
        if rem.get("meals"):
            for i, m in enumerate(c["meals"]):
                start = re.match(r"\s*(\d{1,2})[:.](\d{2})", m.get("time") or "")
                if start and f"{int(start.group(1)):02d}:{start.group(2)}" == hm:
                    try:
                        day = STORE.day_logs(c["slug"], now.date()).get(today, {})
                    except Exception:
                        day = {}
                    if i in (day.get("done") or []):
                        continue
                    vs = (c.get("variants") or {}).get(_variant_key(c, i), [])
                    pv = (day.get("picks") or {}).get(str(i))
                    dish_name = None
                    if isinstance(pv, str) and pv.startswith("r:"):
                        r = _lib_recipe(pv[2:])
                        dish_name = _recipe_name(r, lang) if r else None
                    elif isinstance(pv, int) and 0 <= pv < len(vs):
                        dish_name = vs[pv]["name"]
                    dish = T_["dish"].format(name=html.escape(dish_name)) if dish_name else ""
                    meal = _translate_meal_name(m["name"], lang)
                    msgs.append((f"meal{i}", T_["meal"].format(meal=html.escape(meal), dish=dish)))
        if rem.get("weigh") and hm == rem.get("weigh_at", WEIGH_TIME):
            try:
                has = any(w["day"] == today for w in STORE.weights(c["slug"], now.date()))
            except Exception:
                has = True   # не змогли перевірити — краще не турбувати
            if not has:
                msgs.append(("weigh", T_["weigh"]))
        if rem.get("shop") and hm == SHOP_TIME and now.weekday() == 6:
            msgs.append(("shop", T_["shop"]))
        pr = _prog_rem(c)
        if (pr["measure"] or pr["photos"]) and now.weekday() == pr["prog_dow"] and hm == rem.get("weigh_at", WEIGH_TIME):
            try:
                body = STORE.body_logs(c["slug"], now.date() - timedelta(days=13))
                need_m = pr["measure"] and not any(b.get("mz") for b in body)                          # раз на 2 тижні
                need_p = pr["photos"] and not any(b.get("photos") and b["day"] > (now.date() - timedelta(days=6)).isoformat() for b in body)   # щотижня
            except Exception:
                need_m = need_p = False
            if need_m or need_p:
                msgs.append(("prog" if need_m else "progp", T_["both"] if need_m and need_p else T_["measure"] if need_m else T_["photos"]))
        for kind, text in msgs:
            key = (c["slug"], kind, today, hm)
            if key in _REMIND_SENT:
                continue
            _REMIND_SENT.add(key)
            try:
                url = _build_url(c) + {"weigh": "&open=weight", "prog": "&open=profile", "progp": "&open=photos"}.get(kind, "")
                btn = T_["btn_w"] if kind == "weigh" else T_["btn_p"] if kind.startswith("prog") else T_["btn"]
                await ctx.bot.send_message(c["telegram_id"], text, parse_mode="HTML",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(btn, web_app=WebAppInfo(url=url))]]))
            except Exception as e:
                logger.warning("remind %s: %s", c["slug"], e)
    if len(_REMIND_SENT) > 5000:
        _REMIND_SENT.clear()

async def _import_history(ctx: ContextTypes.DEFAULT_TYPE):
    """Імпорт історії клієнта з файлу bot/import_history.json у DATA_REPO (напр. з основного бота в бету).
    Формат: {"slug", "profile": {...}, "weights": [{day, kg}], "day_log": [{day, picks, done}], "reminders": {...}}.
    Після імпорту файл позначається "done" — повторно не застосовується."""
    data = _gh_read("bot/import_history.json")
    if not isinstance(data, dict) or data.get("done") or not data.get("slug"):
        return
    slug = data["slug"]
    try:
        client = _get_client_by_slug(slug)
        if not client:
            logger.warning("import: немає клієнта %s", slug)
            return
        prof = {k: v for k, v in (data.get("profile") or {}).items() if k not in ("slug", "telegram_id", "name", "lang")}
        if prof:
            client.update(prof)
            _save_client(client)
        for w in data.get("weights") or []:
            STORE.set_weight(slug, str(w["day"]), float(w["kg"]))
        for l in data.get("day_log") or []:
            picks = dict(l.get("picks") or {})
            STORE.set_day(slug, str(l["day"]), {k: v for k, v in picks.items() if k not in ("ph", "bp", "mz")}, l.get("done") or [],
                          body=picks.get("bp") if isinstance(picks.get("bp"), dict) else None,
                          mz=picks.get("mz") if isinstance(picks.get("mz"), dict) else None)
        if data.get("reminders"):
            STORE.set_reminders(slug, data["reminders"])
        n = (len(data.get("weights") or []), len(data.get("day_log") or []))
        _gh_write("bot/import_history.json", {"done": True, "slug": slug, "weights": n[0], "days": n[1],
                                             "at": _today_local().isoformat()}, "history imported")
        logger.info("import: %s — вага %s, дні %s", slug, *n)
    except Exception as e:
        logger.error("import %s: %s", slug, e)

async def _backup_tracking(ctx: ContextTypes.DEFAULT_TYPE):
    """Раз на тиждень — копія щоденних даних у приватний GitHub (у Supabase Free немає бекапів)."""
    if not STORE.remote:
        return
    since = date(2000, 1, 1)
    try:
        dump = {"weights": STORE.all_weights(since),
                "day_log": STORE._select("day_log", {"day": f"gte.{since}"}, "client_slug,day,picks,done"),
                "reminders": list(STORE.all_reminders().values())}
        _gh_write(f"backups/tracking-{_today_local().isoformat()}.json", dump, "weekly tracking backup")
    except Exception as e:
        logger.error("tracking backup: %s", e)

def _safe_library() -> dict:
    try:
        return _public_library()
    except Exception as e:
        logger.error("library: %s", e)
        return {"products": {}, "recipes": []}

def _self_client() -> dict | None:
    """Особистий план тренера: клієнт, якого тренер обрав «своїм» у кабінеті (або привʼязаний до його Telegram)."""
    slug = _settings().get("self_slug")
    c = _get_client_by_slug(slug) if slug else None
    return c or _get_client_by_tg_id(OWNER_ID)

def _client_by_tg(tg_id: int) -> dict | None:
    """Клієнт за Telegram id; для тренера — його особистий план."""
    return _self_client() if tg_id == OWNER_ID else _get_client_by_tg_id(tg_id)

def _plan_response(init_data: str, preview: str = "", self_mode: bool = False) -> tuple[int, dict]:
    tg_id = _verify_init_data(init_data)
    if tg_id is None:
        return 401, {"error": "unauthorized"}
    if self_mode and tg_id == OWNER_ID and not preview:
        client = _self_client()
        if not client:
            return 404, {"error": "no_self", "lang": "uk"}
        if not client.get("meals"):
            return 404, {"error": "not_ready", "lang": client.get("lang", "uk")}
        return 200, {**_public_plan(client), "track": _track_for(client), "library": _safe_library(), "can_coach": True}
    if preview and tg_id == OWNER_ID:
        # Тренер дивиться план клієнта «очима клієнта» (навіть якщо доступ закритий)
        client = _get_client_by_slug(preview)
        if not client:
            return 404, {"error": "no_client"}
        if not client.get("meals"):
            return 404, {"error": "not_ready", "lang": client.get("lang", "uk")}
        return 200, {**_public_plan(client), "track": _track_for(client, readonly=True), "library": _safe_library()}
    if tg_id == OWNER_ID:
        return 200, {"coach": True, "lang": "uk", "self": bool(_self_client())}
    client = _get_client_by_tg_id(tg_id)
    if not client:
        return 404, {"error": "no_client"}
    has_access, _ = _access_status(client)
    if not has_access:
        return 403, {"error": "expired", "lang": client.get("lang", "uk")}
    if not client.get("meals"):
        return 404, {"error": "not_ready", "lang": client.get("lang", "uk")}
    return 200, {**_public_plan(client), "track": _track_for(client), "library": _safe_library()}

# ── Фото тарілки (із застосунку) і коментарі тренера ─────────────────────────
_PHOTO_COUNT: dict = {}
PHOTO_DAILY_LIMIT = 12

def _note_kb(slug: str) -> dict:
    return {"inline_keyboard": [[{"text": "💬 Відповісти", "callback_data": f"nt:{slug}"},
                                 {"text": "👍", "callback_data": f"ntq:0:{slug}"},
                                 {"text": "🔥", "callback_data": f"ntq:1:{slug}"}]]}

def _settings() -> dict:
    return _load_db().get("settings") or {}

def _set_setting(key: str, value):
    db = _load_db()
    st = db.setdefault("settings", {})
    if value is None:
        st.pop(key, None)
    else:
        st[key] = value
    _save_db(db)

def _photo_home(client: dict) -> int:
    """Куди кладемо фото: приватний канал тренера (якщо підключено), інакше — чат клієнта з ботом."""
    return _settings().get("photo_chat") or client["telegram_id"]

def _photo_caption(client: dict, day: str, meal: str, dish: str) -> str:
    cap = f"📸 <b>{html.escape(_display(client))}</b> · {date.fromisoformat(day).strftime('%d.%m')}"
    if meal:
        cap += f" · {html.escape(meal)}"
    if dish:
        cap += f"\n🍽 {html.escape(dish)}"
    return cap

def _photo_write(init_data: str, body: dict) -> tuple[int, dict]:
    tg_id = _verify_init_data(init_data)
    if tg_id is None:
        return 401, {"error": "unauthorized"}
    client = _client_by_tg(tg_id)
    if not client or not _access_status(client)[0]:
        return 403, {"error": "forbidden"}
    day = _valid_day(body.get("day") or _today_local().isoformat())
    bkey = str(body.get("k") or "")
    if bkey and bkey not in BODY_KEYS:
        return 400, {"error": "bad_value"}
    try:
        i = int(body.get("i")) if not bkey else 0
    except (TypeError, ValueError):
        i = -1
    if not day or not (bkey or 0 <= i < len(client.get("meals") or [])):
        return 400, {"error": "bad_value"}
    key = (client["slug"], _today_local().isoformat())
    if _PHOTO_COUNT.get(key, 0) >= PHOTO_DAILY_LIMIT:
        return 429, {"error": "limit"}
    try:
        raw = base64.b64decode(str(body.get("img") or ""), validate=True)
    except Exception:
        return 400, {"error": "bad_image"}
    if not (1000 < len(raw) <= 2_500_000) or raw[:3] != b"\xff\xd8\xff":
        return 400, {"error": "bad_image"}
    meal = str(body.get("meal") or "")[:40]
    dish = str(body.get("dish") or "")[:120]
    home = _photo_home(client)
    lang = "ru" if client.get("lang") == "ru" else "uk"
    if bkey:
        meal, dish = "Фото прогресу · " + BODY_NAMES["uk"][bkey], ""
    data = {"chat_id": home, "caption": _photo_caption(client, day, meal, dish), "parse_mode": "HTML", "disable_notification": "true"}
    if home == client["telegram_id"]:
        data["caption"] = PHOTO_SAVED[lang] + (f" · {html.escape(BODY_NAMES[lang][bkey] if bkey else meal)}" if (bkey or meal) else "")
    r = _requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto", data=data,
                       files={"photo": ("plate.jpg", raw, "image/jpeg")}, timeout=30)
    if r.status_code != 200 and home != client["telegram_id"]:
        # Канал тренера недоступний (бот не адмін / інший бот) — кладемо фото в чат клієнта з ботом
        logger.warning("photo store (channel %s): %s %s", home, r.status_code, r.text[:200])
        data["chat_id"] = client["telegram_id"]
        data["caption"] = PHOTO_SAVED[lang] + (f" · {html.escape(BODY_NAMES[lang][bkey] if bkey else meal)}" if (bkey or meal) else "")
        r = _requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto", data=data,
                           files={"photo": ("plate.jpg", raw, "image/jpeg")}, timeout=30)
    if r.status_code != 200:
        logger.warning("photo store: %s %s", r.status_code, r.text[:200])
        return 502, {"error": "telegram"}
    try:
        file_id = r.json()["result"]["photo"][-1]["file_id"]
        if bkey:
            STORE.set_body_photo(client["slug"], day, bkey, file_id)
        else:
            STORE.set_photo(client["slug"], day, str(i), file_id)
    except Exception as e:
        logger.error("photo save %s: %s", client["slug"], e)
        return 500, {"error": "server"}
    _PHOTO_COUNT[key] = _PHOTO_COUNT.get(key, 0) + 1
    if len(_PHOTO_COUNT) > 5000:
        _PHOTO_COUNT.clear()
    return 200, {"ok": True, "track": _track_for(client)}

# ── Кабінет тренера в застосунку ─────────────────────────────────────────────
def _coach_data() -> dict:
    today = _today_local()
    since30 = today - timedelta(days=30)
    try:
        ws_all = STORE.all_weights(today - timedelta(days=21))
        logs_all = STORE._select("day_log", {"day": f"gte.{since30.isoformat()}"}, "client_slug,day,picks,done", "day.asc")
    except Exception as e:
        logger.error("coach data: %s", e)
        ws_all, logs_all = [], []
    by_w, by_l = {}, {}
    for w in ws_all:
        by_w.setdefault(w["client_slug"], []).append(w)
    for l in logs_all:
        by_l.setdefault(l["client_slug"], []).append(l)
    out, feed = [], []
    for c in sorted(_all_clients(), key=_sort_key):
        ws, logs = by_w.get(c["slug"], []), by_l.get(c["slug"], [])
        st = _client_stats(c, ws, logs, today)
        recent = [l for l in logs if str(l["day"])[:10] > (today - timedelta(days=7)).isoformat()]
        photos7 = sum(len(((l.get("picks") or {}).get("ph")) or {}) for l in recent)
        active_days = [str(l["day"])[:10] for l in logs if l.get("done")] + [str(w["day"])[:10] for w in ws]
        last = max(active_days) if active_days else None
        today_log = next((l for l in logs if str(l["day"])[:10] == today.isoformat()), None)
        has_access, status = _access_status(c)
        meals_n = [m.get("name") or "" for m in (c.get("meals") or [])]
        for l in logs:
            d, pk = str(l["day"])[:10], (l.get("picks") or {})
            if d < (today - timedelta(days=14)).isoformat() or c.get("archived"):
                continue
            for k in sorted((pk.get("ph") or {}), key=str):
                k = str(k)
                feed.append({"slug": c["slug"], "day": d, "k": k, "t": "m",
                             "meal": meals_n[int(k)] if k.isdigit() and int(k) < len(meals_n) else ""})
            for k in BODY_KEYS:
                if (pk.get("bp") or {}).get(k):
                    feed.append({"slug": c["slug"], "day": d, "k": k, "t": "b"})
            if (pk.get("mz") or {}).get("v"):
                feed.append({"slug": c["slug"], "day": d, "k": "", "t": "z", "n": len(pk["mz"]["v"])})
        out.append({
            "slug": c["slug"], "name": _display(c), "full_name": c.get("name") or "",
            "icon": _status_icon(c), "archived": bool(c.get("archived")), "access": has_access, "status": status,
            "plan": bool(c.get("meals")), "tg": bool(c.get("telegram_id")), "days_left": _days_left(c),
            "meals": len(c.get("meals") or []), "kcal": (c.get("daily") or {}).get("kcal"),
            "full7": st["full_days"], "logged7": st["logged_days"], "photos7": photos7,
            "w_last": st["last"], "w_avg": st["avg"], "w_delta": st["delta"], "stall": st["stall"],
            "last": last, "today_done": len((today_log or {}).get("done") or []),
            "issues": _plan_issues(c)[:3], "goal": c.get("goal") or "", "lang": c.get("lang") or "uk",
            "username": c.get("username") or "", "expires": c.get("expires_at") or "",
            "full30": sum(1 for l in logs if len(l.get("done") or []) >= max(len(c.get("meals") or []), 1)),
            "photos30": sum(len(((l.get("picks") or {}).get("ph")) or {}) for l in logs),
            "mz_last": max((str(l["day"])[:10] for l in logs if ((l.get("picks") or {}).get("mz") or {}).get("v")), default=None),
            "bp_last": max((str(l["day"])[:10] for l in logs if ((l.get("picks") or {}).get("bp"))), default=None),
            "days": {str(l["day"])[:10]: len(l.get("done") or []) for l in logs if l.get("done")},
            "ph_days": {str(l["day"])[:10]: len(((l.get("picks") or {}).get("ph")) or {}) for l in logs if ((l.get("picks") or {}).get("ph"))},
        })
    feed.sort(key=lambda f: (f["day"], f["t"] != "z"), reverse=True)
    me = _self_client()
    return {"clients": out, "today": today.isoformat(), "photo_channel": bool(_settings().get("photo_chat")), "quick": [q[0] for q in QUICK_NOTES],
            "feed": feed[:160], "self": me["slug"] if me else None}

def _coach_api(init_data: str, body: dict | None) -> tuple[int, dict]:
    if _verify_init_data(init_data) != OWNER_ID:
        return 403, {"error": "forbidden"}
    if body is None:
        return 200, _coach_data()
    op, slug = body.get("op"), str(body.get("slug") or "")
    if op == "archive_many":            # кілька клієнтів за раз — один запис у базу
        slugs = {str(x) for x in (body.get("slugs") or [])}
        if not slugs or len(slugs) > 200:
            return 400, {"error": "bad_value"}
        db = _load_db()
        n = 0
        for c in db["clients"]:
            if c["slug"] in slugs:
                c["archived"] = bool(body.get("on")); n += 1
        _save_db(db)
        return 200, {"ok": True, "n": n}
    if op == "set_self":                # «Мій кабінет»: який план — особистий план тренера
        if slug and not _get_client_by_slug(slug):
            return 404, {"error": "no_client"}
        _set_setting("self_slug", slug or None)
        return 200, {"ok": True}
    client = _get_client_by_slug(slug)
    if not client:
        return 404, {"error": "no_client"}
    if op == "archive":
        client["archived"] = bool(body.get("on"))
        _save_client(client)
    elif op == "note":
        text = str(body.get("text") or "").strip()[:600]
        if not text:
            return 400, {"error": "empty"}
        client["coach_note"] = {"text": text, "at": _now_local().isoformat(timespec="minutes")}
        _save_client(client)
        if client.get("telegram_id"):
            lang = "ru" if client.get("lang") == "ru" else "uk"
            kb = {"inline_keyboard": [[{"text": REMIND_TEXTS[lang]["btn"], "web_app": {"url": _build_url(client)}}]]}
            r = _requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                               json={"chat_id": client["telegram_id"], "text": f"{NOTE_TITLE[lang]}\n{html.escape(text)}",
                                     "parse_mode": "HTML", "reply_markup": kb}, timeout=20)
            if r.status_code != 200:
                logger.warning("coach note via app %s: %s", slug, r.text[:200])
                return 502, {"error": "telegram"}
    else:
        return 400, {"error": "bad_op"}
    return 200, {"ok": True}

# Показ фото: застосунок просить фото свого дня (або тренер — у режимі перегляду клієнта)
_TG_PATHS: dict = {}
_PHOTO_BYTES: dict = {}

def _photo_read(init_data: str, preview: str, day: str, key: str) -> tuple[int, bytes | dict]:
    tg_id = _verify_init_data(init_data)
    if tg_id is None:
        return 401, {"error": "unauthorized"}
    if preview and tg_id == OWNER_ID:
        client = _get_client_by_slug(preview)
    else:
        client = _client_by_tg(tg_id)
    if not client:
        return 404, {"error": "no_client"}
    try:
        date.fromisoformat(day)
    except ValueError:
        return 400, {"error": "bad_day"}
    if not re.fullmatch(r"x?\d{1,2}", key or "") and key not in BODY_KEYS:
        return 400, {"error": "bad_key"}
    log = STORE.day_log(client["slug"], day)
    fid = ((log.get("body") if key in BODY_KEYS else log.get("photos")) or {}).get(key)
    if not fid:
        return 404, {"error": "no_photo"}
    if fid in _PHOTO_BYTES:
        return 200, _PHOTO_BYTES[fid]
    path = _TG_PATHS.get(fid)
    if not path or path[1] < _time.time():
        r = _requests.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getFile", params={"file_id": fid}, timeout=20)
        if r.status_code != 200:
            return 404, {"error": "gone"}
        path = (r.json()["result"]["file_path"], _time.time() + 3000)
        _TG_PATHS[fid] = path
    f = _requests.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{path[0]}", timeout=30)
    if f.status_code != 200:
        return 404, {"error": "gone"}
    if len(_PHOTO_BYTES) > 60:
        _PHOTO_BYTES.pop(next(iter(_PHOTO_BYTES)))
    _PHOTO_BYTES[fid] = f.content
    return 200, f.content

# Аватарки клієнтів для кабінету тренера: фото профілю Telegram (якщо клієнт його не приховав)
_AVA: dict = {}
AVA_TTL = 6 * 3600

def _avatar_read(init_data: str, slug: str) -> tuple[int, bytes | dict]:
    if _verify_init_data(init_data) != OWNER_ID:
        return 403, {"error": "forbidden"}
    hit = _AVA.get(slug)
    if hit and hit[0] > _time.time():
        return (200, hit[1]) if hit[1] else (404, {"error": "no_photo"})
    c = _get_client_by_slug(slug)
    if not c or not c.get("telegram_id"):
        return 404, {"error": "no_client"}
    data = None
    try:
        r = _requests.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getUserProfilePhotos",
                          params={"user_id": c["telegram_id"], "limit": 1}, timeout=15)
        photos = (r.json().get("result") or {}).get("photos") or [] if r.status_code == 200 else []
        if photos:
            sizes = sorted(photos[0], key=lambda s: s.get("width", 0))
            pick = next((s for s in sizes if s.get("width", 0) >= 160), sizes[-1])
            g = _requests.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getFile", params={"file_id": pick["file_id"]}, timeout=15)
            if g.status_code == 200:
                f = _requests.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{g.json()['result']['file_path']}", timeout=20)
                if f.status_code == 200 and f.content:
                    data = f.content
    except Exception as e:
        logger.warning("avatar %s: %s", slug, e)
        return 502, {"error": "telegram"}
    if len(_AVA) > 400:
        _AVA.clear()
    _AVA[slug] = (_time.time() + AVA_TTL, data)
    return (200, data) if data else (404, {"error": "no_photo"})

def _start_dummy_server():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    class Handler(BaseHTTPRequestHandler):
        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", ALLOWED_ORIGIN)
            self.send_header("Access-Control-Allow-Headers", "X-Telegram-Init-Data, X-Preview-Client, X-Self, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Vary", "Origin")
        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()
        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/api/photo":
                from urllib.parse import parse_qs
                q = parse_qs(u.query)
                try:
                    status, payload = _photo_read(self.headers.get("X-Telegram-Init-Data", ""), self.headers.get("X-Preview-Client", ""),
                                                  (q.get("day") or [""])[0], (q.get("k") or [""])[0])
                except Exception as e:
                    logger.error("api/photo get: %s", e)
                    status, payload = 500, {"error": "server"}
                if isinstance(payload, dict):
                    return self._json(status, payload)
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "private, max-age=86400")
                self.end_headers()
                self.wfile.write(payload)
                return
            if u.path == "/api/avatar":
                from urllib.parse import parse_qs
                try:
                    status, payload = _avatar_read(self.headers.get("X-Telegram-Init-Data", ""), (parse_qs(u.query).get("slug") or [""])[0])
                except Exception as e:
                    logger.error("api/avatar: %s", e)
                    status, payload = 500, {"error": "server"}
                if isinstance(payload, dict):
                    return self._json(status, payload)
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "private, max-age=21600")
                self.end_headers()
                self.wfile.write(payload)
                return
            if u.path == "/api/coach":
                try:
                    status, payload = _coach_api(self.headers.get("X-Telegram-Init-Data", ""), None)
                except Exception as e:
                    logger.error("api/coach: %s", e)
                    status, payload = 500, {"error": "server"}
                return self._json(status, payload)
            if u.path == "/api/plan":
                try:
                    status, payload = _plan_response(self.headers.get("X-Telegram-Init-Data", ""),
                                                     self.headers.get("X-Preview-Client", ""),
                                                     self.headers.get("X-Self", "") == "1")
                except Exception as e:
                    logger.error("api/plan: %s", e)
                    status, payload = 500, {"error": "server"}
                body = json.dumps(payload, ensure_ascii=False).encode()
                self.send_response(status)
                self._cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")
        def _json(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        def do_POST(self):
            path = urlparse(self.path).path
            if path not in ("/api/track", "/api/photo", "/api/coach"):
                return self._json(404, {"error": "not_found"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > (3_500_000 if path == "/api/photo" else 20_000):
                    return self._json(413, {"error": "too_large"})
                body = json.loads(self.rfile.read(n) or b"{}")
                fn = _photo_write if path == "/api/photo" else _coach_api if path == "/api/coach" else _track_write
                status, payload = fn(self.headers.get("X-Telegram-Init-Data", ""), body if isinstance(body, dict) else {})
            except json.JSONDecodeError:
                status, payload = 400, {"error": "bad_json"}
            except Exception as e:
                logger.error("api/track: %s", e)
                status, payload = 500, {"error": "server"}
            self._json(status, payload)
        def do_HEAD(self):
            self.send_response(200)
            self.end_headers()
        def log_message(self, *args): pass
    port = int(os.getenv("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

def main():
    if not BOT_TOKEN:
        raise RuntimeError("NUTRITION_BOT_TOKEN не задано в .env")
    if not PUBLIC_URL:
        logger.warning("PUBLIC_URL не задано — міні-застосунок не зможе отримати план")
    _check_data_repo()
    logger.info("Щоденні дані: %s", "Supabase" if STORE.remote else f"локально ({TRACK_DIR})")

    _start_dummy_server()

    import time
    try:
        _requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/deleteWebhook",
            json={"drop_pending_updates": True}, timeout=10,
        )
    except Exception:
        pass
    time.sleep(10)

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .read_timeout(30)
        .write_timeout(30)
        .connect_timeout(30)
        .pool_timeout(30)
        .build()
    )
    app.add_error_handler(_error_handler)

    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("myid",    cmd_myid))
    app.add_handler(CommandHandler("clients", cmd_clients))
    app.add_handler(CommandHandler("cancel",  cmd_cancel))
    app.add_handler(CommandHandler("plan",    cmd_plan))
    app.add_handler(CommandHandler("lang",    cmd_lang))
    app.add_handler(CallbackQueryHandler(cb_handler))
    app.add_handler(MessageHandler(
        filters.TEXT & filters.Regex("^(" + "|".join(re.escape(b) for b in ADMIN_BUTTONS) + ")$"),
        admin_menu_button,
    ))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(ChatMemberHandler(handle_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(MessageHandler(filters.Document.ALL & filters.User(OWNER_ID), handle_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.User(OWNER_ID), handle_text))
    app.add_handler(MessageHandler(~filters.COMMAND & ~filters.User(OWNER_ID), client_text))
    app.post_init = _set_commands

    # Щоденна перевірка термінів о 09:00
    app.job_queue.run_daily(
        _daily_expiry_check,
        time=__import__("datetime").time(9, 0),
        name="expiry_check",
    )
    # Через хвилину після старту: кнопка «Мій план» і меню команд мовою кожного клієнта
    app.job_queue.run_once(_refresh_menu_buttons, when=60, name="refresh_menu_buttons")
    # Нагадування клієнтам (перевірка щохвилини), підсумок тижня тренеру (пн 09:00), бекап (нд 03:00)
    from datetime import time as _dtime
    app.job_queue.run_repeating(_send_reminders, interval=60, first=30, name="reminders")
    app.job_queue.run_daily(_weekly_summary, time=_dtime(9, 0, tzinfo=TZ), days=(1,), name="weekly_summary")
    app.job_queue.run_daily(_backup_tracking, time=_dtime(3, 0, tzinfo=TZ), days=(0,), name="tracking_backup")
    # Імпорт історії з файлу в репо даних (перевірка через 20 с після старту і далі раз на 10 хв)
    app.job_queue.run_repeating(_import_history, interval=600, first=20, name="import_history")

    logger.info("Бот запущено. Owner ID: %s", OWNER_ID)
    app.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
