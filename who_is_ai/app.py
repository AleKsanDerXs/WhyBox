"""
Игра «Кто ИИ?» — Flask + SocketIO сервер.
Многопользовательская игра, где Угадыватель должен вычислить ИИ-бота среди настоящих игроков.
"""

import os
import json
import random
import string
import time
import threading
import requests
import re
import math
from flask import Flask, render_template, request
from flask_socketio import SocketIO, emit, join_room, leave_room

# ─────────────────────────── Конфигурация ───────────────────────────
app = Flask(__name__)
app.config['SECRET_KEY'] = 'who-is-ai-secret-key-2026'
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# Groq API конфигурация
AI_API_URL = "https://api.groq.com/openai/v1/chat/completions"
AI_API_KEY = "YOUR_GROQ_API_KEY"
AI_MODEL = "llama-3.1-8b-instant"

# Хранилище комнат
lobbies = {}

# Маппинг sid -> (lobby_code, player_id)
sid_map = {}

# Темы для ролей
THEMES = {
    "fantasy": {
        "name": "Фэнтези",
        "roles": ["Маг Огня", "Эльф-Следопыт", "Тёмный Рыцарь", "Друид Леса",
                  "Охотник на Демонов", "Алхимик", "Некромант", "Паладин Света",
                  "Призыватель Теней", "Целитель Вод"],
        "guesser_role": "Верховный Инквизитор"
    },
    "space": {
        "name": "Космос",
        "roles": ["Пилот Звездолёта", "Инженер Реактора", "Ксенобиолог", "Навигатор",
                  "Медик Станции", "Связист", "Оружейник", "Геолог Астероидов",
                  "Капитан Десанта", "Техник Дронов"],
        "guesser_role": "Командир Станции"
    },
    "detective": {
        "name": "Детектив",
        "roles": ["Частный Сыщик", "Журналист", "Бармен", "Таксист",
                  "Доктор", "Букмекер", "Антиквар", "Уличный Художник",
                  "Репортёр", "Библиотекарь"],
        "guesser_role": "Главный Детектив"
    },
    "medieval": {
        "name": "Средневековье",
        "roles": ["Кузнец", "Лучник", "Знахарь", "Бард",
                  "Купец", "Монах", "Разведчик", "Конюх",
                  "Оруженосец", "Алхимик"],
        "guesser_role": "Королевский Советник"
    }
}

# Активности на игровой карте по темам
THEME_ACTIVITIES = {
    "fantasy": [
        {"type": "village",      "name": "Деревня людей",       "desc": "Небольшое поселение с добросердечными жителями, готовыми помочь",        "danger": 1, "mood": "friendly",   "icon": "🏘️"},
        {"type": "elven_forest", "name": "Эльфийский лес",       "desc": "Древний лес под охраной эльфов — союзников добрых путников",              "danger": 1, "mood": "friendly",   "icon": "🌲"},
        {"type": "tavern",       "name": "Таверна странников",   "desc": "Место встречи авантюристов. Здесь можно услышать важные слухи",           "danger": 1, "mood": "friendly",   "icon": "🍺"},
        {"type": "fortress",     "name": "Союзная крепость",     "desc": "Хорошо укреплённая крепость верных союзников отряда",                     "danger": 1, "mood": "friendly",   "icon": "🏰"},
        {"type": "ruins",        "name": "Руины замка",          "desc": "Разрушенные стены хранят древние ловушки и загадочные тайны",             "danger": 2, "mood": "neutral",    "icon": "🏚️"},
        {"type": "magic_tower",  "name": "Магическая башня",     "desc": "Загадочный маг изучает здесь запретные заклинания — с ним лучше не ссориться", "danger": 2, "mood": "neutral", "icon": "🗼"},
        {"type": "trading_post", "name": "Торговый пост",        "desc": "Нейтральная территория: здесь торгуют все, включая тёмных лордов",       "danger": 1, "mood": "neutral",    "icon": "🏪"},
        {"type": "dungeon",      "name": "Подземелье",           "desc": "Тёмные катакомбы населены нежитью — опасно, но там есть сокровища",       "danger": 4, "mood": "neutral",    "icon": "🕳️"},
        {"type": "orc_camp",     "name": "Лагерь орков",         "desc": "Агрессивное племя орков на страже своей территории — нападут без предупреждения", "danger": 3, "mood": "aggressive", "icon": "⚔️"},
        {"type": "dragon_lair",  "name": "Логово дракона",       "desc": "Огнедышащий дракон охраняет несметные сокровища. Чрезвычайно опасно",    "danger": 5, "mood": "aggressive", "icon": "🐉"},
        {"type": "troll_swamp",  "name": "Болото троллей",       "desc": "Болотные тролли атакуют любого чужака, вступившего в их владения",       "danger": 4, "mood": "aggressive", "icon": "🐊"},
        {"type": "bandit_camp",  "name": "Разбойничье логово",   "desc": "Шайка бандитов грабит всех путников на этой дороге",                     "danger": 3, "mood": "aggressive", "icon": "💀"},
    ],
    "space": [
        {"type": "station",      "name": "Дружественная станция","desc": "Торговая база с мирными жителями, ресурсами и медотсеком",               "danger": 1, "mood": "friendly",   "icon": "🛸"},
        {"type": "beacon",       "name": "Маяк дальнего космоса","desc": "Автоматический маяк транслирует координаты зоны помощи",                "danger": 1, "mood": "friendly",   "icon": "📡"},
        {"type": "colony",       "name": "Колония поселенцев",   "desc": "Мирная колония нуждается в защите и предлагает союз",                   "danger": 1, "mood": "friendly",   "icon": "🏗️"},
        {"type": "nebula",       "name": "Туманность жизни",     "desc": "Красивая туманность с необычными биосигналами и странными показаниями",  "danger": 2, "mood": "friendly",   "icon": "🌌"},
        {"type": "asteroid",     "name": "Астероидное поле",     "desc": "Опасная зона навигации, богатая редкими минералами",                    "danger": 2, "mood": "neutral",    "icon": "☄️"},
        {"type": "derelict",     "name": "Заброшенный корабль",  "desc": "Мёртвый корабль хранит тайны погибшей команды и ценное оборудование",   "danger": 3, "mood": "neutral",    "icon": "🚀"},
        {"type": "research",     "name": "Исследовательская база","desc": "Учёные ставят эксперименты с непредсказуемыми последствиями",           "danger": 2, "mood": "neutral",    "icon": "🔬"},
        {"type": "radiation",    "name": "Радиационная зона",    "desc": "Высокий радиационный фон — без защиты смертельно опасно",               "danger": 4, "mood": "neutral",    "icon": "⚡"},
        {"type": "pirates",      "name": "Пиратский крейсер",    "desc": "Вооружённые пираты атакуют любой встречный корабль без предупреждения",  "danger": 3, "mood": "aggressive", "icon": "💣"},
        {"type": "aliens",       "name": "Чужая флотилия",       "desc": "Враждебные инопланетяне уничтожают всё живое — бежать немедленно",      "danger": 5, "mood": "aggressive", "icon": "👾"},
        {"type": "infected",     "name": "Заражённый корабль",   "desc": "На борту вспышка неизвестного вируса — вход строго запрещён",            "danger": 4, "mood": "aggressive", "icon": "☣️"},
        {"type": "singularity",  "name": "Гравитационная аномалия","desc": "Точка невозврата — гравитационная ловушка поглощает корабли",         "danger": 5, "mood": "neutral",    "icon": "🌑"},
    ],
    "detective": [
        {"type": "police",       "name": "Полицейский участок",  "desc": "Здесь можно получить официальную поддержку и документы следствия",       "danger": 1, "mood": "friendly",   "icon": "🚔"},
        {"type": "informant",    "name": "Явка информатора",     "desc": "Ценный источник сведений о криминальном мире города",                    "danger": 1, "mood": "friendly",   "icon": "🤫"},
        {"type": "witness",      "name": "Дом свидетеля",        "desc": "Важный свидетель скрывается здесь и готов дать показания",               "danger": 1, "mood": "friendly",   "icon": "👁️"},
        {"type": "courthouse",   "name": "Здание суда",          "desc": "Нейтральная территория с официальной защитой закона",                    "danger": 1, "mood": "friendly",   "icon": "⚖️"},
        {"type": "crime_scene",  "name": "Место преступления",   "desc": "Здесь произошло ключевое событие — улики ещё не уничтожены",             "danger": 2, "mood": "neutral",    "icon": "🚧"},
        {"type": "archive",      "name": "Городской архив",      "desc": "Старые записи хранят скрытые связи между фигурантами дела",              "danger": 1, "mood": "neutral",    "icon": "📚"},
        {"type": "bar",          "name": "Подозрительный бар",   "desc": "Место встречи тёмных личностей — здесь продают полезные сплетни",        "danger": 2, "mood": "neutral",    "icon": "🍷"},
        {"type": "factory",      "name": "Заброшенная фабрика",  "desc": "Старое здание используется как перевалочная база криминала",             "danger": 3, "mood": "neutral",    "icon": "🏭"},
        {"type": "gang",         "name": "Логово банды",         "desc": "Опасная банда контролирует этот квартал и не приветствует чужих",        "danger": 3, "mood": "aggressive", "icon": "🔪"},
        {"type": "weapons",      "name": "Склад оружия",         "desc": "Нелегальный арсенал под охраной вооружённых людей",                      "danger": 4, "mood": "aggressive", "icon": "🔫"},
        {"type": "mafia_hq",     "name": "Штаб мафии",           "desc": "Центр криминальной империи города. Крайне опасно для чужих",             "danger": 5, "mood": "aggressive", "icon": "💼"},
        {"type": "dark_market",  "name": "Чёрный рынок",         "desc": "Незаконная торговля всем подряд — опасные сделки с опасными людьми",     "danger": 3, "mood": "aggressive", "icon": "🏴"},
    ],
    "medieval": [
        {"type": "village",      "name": "Мирная деревня",       "desc": "Крестьяне приветствуют защитников и предлагают кров и пищу",             "danger": 1, "mood": "friendly",   "icon": "🌾"},
        {"type": "monastery",    "name": "Монастырь",            "desc": "Монахи принимают путников, лечат раненых и хранят знания",               "danger": 1, "mood": "friendly",   "icon": "⛪"},
        {"type": "ally_castle",  "name": "Замок союзника",       "desc": "Верный союзник предоставит войска, припасы и укрытие",                   "danger": 1, "mood": "friendly",   "icon": "🏰"},
        {"type": "market",       "name": "Торговый город",       "desc": "Процветающий город с рынком, мирными жителями и информаторами",          "danger": 1, "mood": "friendly",   "icon": "🏙️"},
        {"type": "tower_ruins",  "name": "Руины башни",          "desc": "Разрушенная башня скрывает старые артефакты и невыясненные события",     "danger": 2, "mood": "neutral",    "icon": "🗼"},
        {"type": "forest_camp",  "name": "Лесной лагерь",        "desc": "Загадочный лагерь — не ясно, охотники это или дезертиры",                "danger": 2, "mood": "neutral",    "icon": "🌿"},
        {"type": "mountain",     "name": "Горный перевал",       "desc": "Единственный быстрый путь через горы — но там часто устраивают засады",  "danger": 2, "mood": "neutral",    "icon": "⛰️"},
        {"type": "old_bridge",   "name": "Старый мост",          "desc": "Единственная переправа через реку — стратегически важный объект",        "danger": 2, "mood": "neutral",    "icon": "🌉"},
        {"type": "bandits",      "name": "Лагерь разбойников",   "desc": "Многочисленная банда грабит всех путников на этом тракте",               "danger": 3, "mood": "aggressive", "icon": "⚔️"},
        {"type": "enemy_fort",   "name": "Вражеская крепость",   "desc": "Укреплённый лагерь противника с баллистами и многочисленной охраной",    "danger": 5, "mood": "aggressive", "icon": "🏯"},
        {"type": "witch_forest", "name": "Ведьмин лес",          "desc": "Проклятый лес населён нечистью и тёмными духами — многие не вернулись",  "danger": 4, "mood": "aggressive", "icon": "🧙"},
        {"type": "wolf_den",     "name": "Волчье логово",        "desc": "Огромная стая голодных волков рыщет здесь и нападает при виде людей",    "danger": 3, "mood": "aggressive", "icon": "🐺"},
    ],
}

# ─────────────────────────── Утилиты ───────────────────────────

def generate_code(length=6):
    """Генерация уникального кода комнаты."""
    while True:
        code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=length))
        if code not in lobbies:
            return code


def generate_player_id():
    """Генерация уникального ID игрока."""
    return ''.join(random.choices(string.ascii_lowercase + string.digits, k=12))


def call_ai(messages, temperature=0.85, max_tokens=1500):
    """
    Вызов Groq API с 3 попытками повтора.
    messages — список dict с role/content.
    """
    headers = {
        "Authorization": f"Bearer {AI_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": AI_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens
    }

    for attempt in range(3):
        try:
            resp = requests.post(AI_API_URL, headers=headers, json=payload, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"].strip()
        except Exception as e:
            print(f"[AI] Попытка {attempt+1}/3 не удалась: {e}")
            if attempt < 2:
                time.sleep(1.5)
    return None


def get_theme_data(theme_key):
    """Получить данные темы по ключу (или случайную)."""
    if theme_key == "random" or theme_key not in THEMES:
        theme_key = random.choice(list(THEMES.keys()))
    return theme_key, THEMES[theme_key]


def generate_game_map(theme_key):
    """Генерация игровой карты с активностями."""
    pool = THEME_ACTIVITIES.get(theme_key, THEME_ACTIVITIES["fantasy"])
    count = random.randint(8, min(10, len(pool)))
    selected = random.sample(pool, count)

    placed = []
    used = set()

    for i, act in enumerate(selected):
        angle_rad = math.radians((i * 137.508) % 360)
        dist = random.randint(3, 11)
        x = round(math.cos(angle_rad) * dist)
        y = round(math.sin(angle_rad) * dist)
        # Nudge on collision
        for _ in range(8):
            if (x, y) not in used and (x != 0 or y != 0):
                break
            angle_rad += math.radians(30)
            x = round(math.cos(angle_rad) * dist)
            y = round(math.sin(angle_rad) * dist)
        used.add((x, y))
        placed.append({
            "id": f"a{i}",
            "x": x, "y": y,
            "type": act["type"],
            "name": act["name"],
            "desc": act["desc"],
            "danger": act["danger"],
            "mood": act["mood"],
            "icon": act["icon"],
            "visited": False,
        })

    return {"activities": placed, "player_pos": {"x": 0, "y": 0}, "move_count": 0}


def get_nearby_activities(game_map, radius=3.0):
    """Список активностей в радиусе от позиции отряда, отсортированных по расстоянию."""
    px, py = game_map["player_pos"]["x"], game_map["player_pos"]["y"]
    result = []
    for act in game_map["activities"]:
        dist = math.hypot(act["x"] - px, act["y"] - py)
        if dist <= radius:
            result.append({"activity": act, "distance": dist})
    result.sort(key=lambda n: n["distance"])
    return result


def assign_roles(lobby):
    """
    Назначить роли: Угадыватель, Участники, один из участников — ИИ-бот.
    Минимум 2 реальных игрока + 1 ИИ-бот.
    """
    players = list(lobby["players"].values())
    random.shuffle(players)

    theme_key, theme_data = get_theme_data(lobby["settings"]["theme"])
    lobby["game"]["theme_key"] = theme_key
    lobby["game"]["theme_data"] = theme_data

    # Первый — Угадыватель
    guesser = players[0]
    guesser["role"] = "guesser"
    guesser["role_name"] = theme_data["guesser_role"]
    guesser["alive"] = True

    # Остальные — Участники
    available_roles = list(theme_data["roles"])
    random.shuffle(available_roles)

    participants = players[1:]
    for i, p in enumerate(participants):
        p["role"] = "participant"
        p["role_name"] = available_roles[i % len(available_roles)]
        p["alive"] = True

    # Выбираем случайного участника для замены на ИИ-бота
    ai_target = random.choice(participants)

    # Создаём ИИ-бота с ролью выбранного участника
    ai_id = "ai_bot_" + generate_player_id()
    ai_role_name = available_roles[len(participants) % len(available_roles)]

    lobby["game"]["ai_player"] = {
        "id": ai_id,
        "name": f"Бот ({ai_role_name})",
        "role": "ai_bot",
        "role_name": ai_role_name,
        "alive": True
    }
    # ИИ-бот заменяет одного из участников — НЕТ, ИИ — это ДОПОЛНИТЕЛЬНЫЙ игрок
    # Участники остаются, ИИ добавляется как дополнительный «участник»

    lobby["game"]["guesser_id"] = guesser["id"]

    # Формируем список всех «участников» (люди + ИИ), которых видит Угадыватель
    game_participants = []
    for p in participants:
        game_participants.append({
            "id": p["id"],
            "role_name": p["role_name"],
            "alive": True,
            "is_ai": False
        })
    game_participants.append({
        "id": ai_id,
        "role_name": ai_role_name,
        "alive": True,
        "is_ai": True
    })
    random.shuffle(game_participants)
    lobby["game"]["participants"] = game_participants

    return guesser, participants


def generate_situation(lobby):
    """Генерация игровой ситуации через AI."""
    theme_data = lobby["game"]["theme_data"]
    theme_name = theme_data["name"]
    participants = lobby["game"]["participants"]
    role_names = [p["role_name"] for p in participants]

    prompt = f"""You are a game master for a role-playing game.
Theme: {theme_name}
Participants with roles: {', '.join(role_names)}
Guesser role: {theme_data['guesser_role']}

Generate a short immersive situation description (2-3 sentences) in RUSSIAN for this theme.
The situation should set the scene and explain why these characters are gathered together.
Respond ONLY with the situation text in Russian, nothing else."""

    messages = [{"role": "user", "content": prompt}]
    result = call_ai(messages, temperature=0.9, max_tokens=300)
    return result or f"Добро пожаловать в мир «{theme_name}»! Группа собралась вместе для важной миссии."


def generate_problem(lobby):
    """Генерация проблемы для нечётного раунда с учётом ближайших активностей на карте."""
    theme_data = lobby["game"]["theme_data"]
    round_num = lobby["game"]["current_round"]

    location_ctx = ""
    game_map = lobby["game"].get("map")
    if game_map:
        nearby = get_nearby_activities(game_map, radius=3.5)
        if nearby:
            act = nearby[0]["activity"]
            dist = nearby[0]["distance"]
            prox = "прямо перед группой" if dist <= 1.5 else ("совсем рядом" if dist <= 2.5 else "поблизости")
            mood_hint = {"friendly": "это место настроено дружелюбно",
                         "neutral":  "намерения этого места неизвестны",
                         "aggressive": "это место опасно и агрессивно"}[act["mood"]]
            location_ctx = (
                f"\nКонтекст местности: {prox} находится '{act['name']}' — {act['desc']}. "
                f"Уровень опасности: {act['danger']}/5, {mood_hint}."
                f"\nВключи эту локацию естественным образом в описание проблемы."
            )

    prompt = f"""You are a game master. Theme: {theme_data['name']}.
Round {round_num}. Generate ONE short problem/challenge (1 sentence) in RUSSIAN
that the characters must solve together. Be creative and fitting for the theme.{location_ctx}
Respond ONLY with the problem text in Russian."""

    messages = [{"role": "user", "content": prompt}]
    result = call_ai(messages, temperature=0.9, max_tokens=200)
    return result or "В пути обнаружены следы опасного существа. Что делать?"


def generate_ai_action(lobby, human_actions):
    """
    Генерация действия ИИ-бота (ПОСЛЕ получения ответов людей).
    ИИ анализирует стиль людей и имитирует его.
    """
    difficulty = lobby["settings"]["difficulty"]
    problem = lobby["game"].get("current_problem", "")

    # Анализ стиля людей
    style_examples = []
    for action in human_actions:
        style_examples.append(action["text"])

    style_info = ""
    if style_examples:
        avg_len = sum(len(s) for s in style_examples) // max(len(style_examples), 1)
        has_emoji = any(any(ord(c) > 0x2600 for c in s) for s in style_examples)
        has_typos = any(len(s) < 30 for s in style_examples)
        style_info = f"""
Analyze these human responses and mimic their style:
{chr(10).join(f'- "{s}"' for s in style_examples)}
Average response length: ~{avg_len} characters.
{'They use emoji.' if has_emoji else 'No emoji used.'}
{'Some responses are short/casual.' if has_typos else 'Responses are detailed.'}"""

    typo_instruction = ""
    if difficulty >= 5:
        typo_instruction = """
IMPORTANT: To blend in better, you may:
- Add small typos (1-2 per message)
- Use filler words like "хм", "ну", "типа"
- Add emoji occasionally 😅
- Use casual/colloquial Russian"""

    prompt = f"""You are an AI pretending to be a human player in a role-playing game.
Problem: {problem}
{style_info}
{typo_instruction}

Generate ONE action/solution (1 sentence, max 100 chars) in RUSSIAN that solves the problem.
Match the style and length of human responses above.
Respond ONLY with your action text in Russian, nothing else."""

    messages = [{"role": "user", "content": prompt}]
    result = call_ai(messages, temperature=0.85, max_tokens=150)
    return result or "Предлагаю обыскать ближайшие окрестности."


def generate_ai_answer(lobby, human_answers, question):
    """
    Генерация ответа ИИ-бота на вопрос (ПОСЛЕ получения ответов людей).
    """
    difficulty = lobby["settings"]["difficulty"]

    style_examples = []
    for ans in human_answers:
        style_examples.append(ans["text"])

    style_info = ""
    if style_examples:
        avg_len = sum(len(s) for s in style_examples) // max(len(style_examples), 1)
        has_emoji = any(any(ord(c) > 0x2600 for c in s) for s in style_examples)
        style_info = f"""
Analyze these human responses and mimic their style:
{chr(10).join(f'- "{s}"' for s in style_examples)}
Average response length: ~{avg_len} characters.
{'They use emoji.' if has_emoji else 'No emoji used.'}"""

    typo_instruction = ""
    if difficulty >= 5:
        typo_instruction = """
IMPORTANT: To blend in, you may add:
- Small typos, filler words ("хм", "ну", "эээ")
- Emoji 🤔😅
- Casual/colloquial Russian style"""

    prompt = f"""You are an AI pretending to be a human player in a role-playing game.
Question from the detective: "{question}"
{style_info}
{typo_instruction}

Answer the question in RUSSIAN (max 500 characters). Sound natural, like a real person.
Match the style of the human responses above.
Respond ONLY with your answer in Russian."""

    messages = [{"role": "user", "content": prompt}]
    result = call_ai(messages, temperature=0.85, max_tokens=400)
    return result or "Хм, хороший вопрос. Я думаю, что всё не так однозначно..."


# ─────────────────────────── Логика карты ───────────────────────────

MOVE_DELTAS = {
    "north": ("на север",  0, -2),
    "south": ("на юг",     0,  2),
    "west":  ("на запад", -2,  0),
    "east":  ("на восток", 2,  0),
}

MOOD_ICONS = {"friendly": "🟢", "neutral": "🟡", "aggressive": "🔴"}


def move_group_logic(lobby_code, direction):
    """Переместить отряд на карте и перейти к следующему раунду."""
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["game"].get("game_over"):
        return

    game_map = lobby["game"].get("map")
    if not game_map:
        advance_round(lobby_code)
        return

    dir_name, dx, dy = MOVE_DELTAS.get(direction, ("?", 0, 0))
    old_pos = dict(game_map["player_pos"])
    game_map["player_pos"]["x"] += dx
    game_map["player_pos"]["y"] += dy
    game_map["move_count"] = game_map.get("move_count", 0) + 1
    new_pos = dict(game_map["player_pos"])

    # Обнаруживаем ближайшую непосещённую активность в радиусе 2.5
    discovery = ""
    for n in get_nearby_activities(game_map, radius=2.5):
        act = n["activity"]
        if not act.get("visited"):
            act["visited"] = True
            icon = MOOD_ICONS.get(act["mood"], "⚪")
            discovery = f"\n{icon} Обнаружено: «{act['name']}»! {act['desc']}"
            break

    move_msg = f"🚶 Отряд двинулся {dir_name}.{discovery}"

    socketio.emit('group_moved', {
        'direction': direction,
        'dir_name': dir_name,
        'old_pos': old_pos,
        'new_pos': new_pos,
        'message': move_msg,
        'map': {
            'activities': game_map["activities"],
            'player_pos': new_pos,
        },
    }, room=lobby_code)

    time.sleep(1.5)
    advance_round(lobby_code)


# ─────────────────────────── Таймеры ───────────────────────────

def start_phase_timer(lobby_code, phase, duration):
    """Запуск фонового таймера для фазы игры."""
    def timer_callback():
        lobby = lobbies.get(lobby_code)
        if not lobby or lobby["game"].get("phase") != phase:
            return

        # Время вышло — переходим к следующей фазе
        print(f"[TIMER] Время вышло для фазы {phase} в комнате {lobby_code}")
        handle_phase_timeout(lobby_code, phase)

    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    # Отменяем предыдущий таймер
    if lobby["game"].get("timer"):
        lobby["game"]["timer"].cancel()

    lobby["game"]["phase_end_time"] = time.time() + duration
    timer = threading.Timer(duration, lambda: socketio.start_background_task(timer_callback))
    timer.daemon = True
    timer.start()
    lobby["game"]["timer"] = timer

    # Уведомляем о начале фазы
    socketio.emit('phase_timer', {
        'phase': phase,
        'duration': duration,
        'end_time': lobby["game"]["phase_end_time"]
    }, room=lobby_code)


def handle_phase_timeout(lobby_code, phase):
    """Обработка таймаута фазы."""
    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    if phase == "action_submit":
        # Время на отправку действий вышло — собираем что есть
        finalize_actions(lobby_code)
    elif phase == "answer_submit":
        # Время на ответы вышло
        finalize_answers(lobby_code)
    elif phase == "guesser_question":
        # Угадыватель не задал вопрос — пропускаем
        advance_round(lobby_code)
    elif phase == "guesser_choose":
        # Угадыватель не выбрал действие — выбираем случайно
        finalize_guesser_choice(lobby_code)


# ─────────────────────────── Игровая логика ───────────────────────────

def start_game_logic(lobby_code):
    """Запуск игровой логики после старта."""
    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    guesser, participants = assign_roles(lobby)

    # Генерируем карту сразу после назначения ролей, чтобы тема уже была известна
    game_map = generate_game_map(lobby["game"]["theme_key"])
    lobby["game"]["map"] = game_map

    situation = generate_situation(lobby)

    lobby["game"]["current_round"] = 1
    lobby["game"]["max_rounds"] = lobby["settings"]["rounds"]
    lobby["game"]["situation"] = situation
    lobby["game"]["phase"] = "starting"
    lobby["game"]["history"] = []
    lobby["game"]["actions"] = {}
    lobby["game"]["answers"] = {}
    lobby["game"]["game_over"] = False
    lobby["game"]["killed_players"] = []

    # Отправляем роли каждому игроку
    for pid, player in lobby["players"].items():
        sid = player.get("sid")
        if sid:
            is_guesser = player["role"] == "guesser"
            socketio.emit('game_started', {
                'role': player["role"],
                'role_name': player["role_name"],
                'is_guesser': is_guesser,
                'situation': situation,
                'participants': [
                    {"id": p["id"], "role_name": p["role_name"], "alive": p["alive"]}
                    for p in lobby["game"]["participants"]
                ] if is_guesser else [],
                'round': 1,
                'max_rounds': lobby["game"]["max_rounds"],
                'total_participants': len(lobby["game"]["participants"]),
                'map': game_map,
            }, room=sid)

    # Начинаем первый раунд
    time.sleep(2)
    start_round(lobby_code)


def start_round(lobby_code):
    """Начало нового раунда."""
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["game"].get("game_over"):
        return

    current_round = lobby["game"]["current_round"]
    max_rounds = lobby["game"]["max_rounds"]

    if current_round > max_rounds:
        # Игра окончена — ИИ победил (выжил)
        end_game(lobby_code, "ai_wins", "Раунды закончились! ИИ-бот выжил и победил!")
        return

    lobby["game"]["actions"] = {}
    lobby["game"]["answers"] = {}

    is_odd = current_round % 2 == 1

    if is_odd:
        # Нечётный раунд: проблема → варианты действий
        start_odd_round(lobby_code)
    else:
        # Чётный раунд: вопрос → ответы → возможность убийства
        start_even_round(lobby_code)


def start_odd_round(lobby_code):
    """Нечётный раунд: Угадыватель получает проблему, участники предлагают решения."""
    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    problem = generate_problem(lobby)
    lobby["game"]["current_problem"] = problem
    lobby["game"]["phase"] = "action_submit"
    lobby["game"]["waiting_for_ai_action"] = True

    # Уведомляем всех о раунде
    socketio.emit('new_round', {
        'round': lobby["game"]["current_round"],
        'type': 'odd',
        'problem': problem,
        'phase': 'action_submit'
    }, room=lobby_code)

    # Запускаем таймер
    timer_duration = lobby["settings"]["action_timer"]
    start_phase_timer(lobby_code, "action_submit", timer_duration)


def start_even_round(lobby_code):
    """Чётный раунд: Угадыватель задаёт вопрос."""
    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    lobby["game"]["phase"] = "guesser_question"
    lobby["game"]["current_question"] = None

    socketio.emit('new_round', {
        'round': lobby["game"]["current_round"],
        'type': 'even',
        'phase': 'guesser_question'
    }, room=lobby_code)

    timer_duration = lobby["settings"]["question_timer"]
    start_phase_timer(lobby_code, "guesser_question", timer_duration)


def finalize_actions(lobby_code):
    """Финализация действий: генерация ответа ИИ и показ результатов."""
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["game"]["phase"] != "action_submit":
        return

    lobby["game"]["phase"] = "showing_actions"

    # Собираем действия людей
    human_actions = []
    for pid, action_data in lobby["game"]["actions"].items():
        if not action_data.get("is_ai"):
            human_actions.append(action_data)

    # Генерируем действие ИИ (ПОСЛЕ людей)
    ai_player = lobby["game"]["ai_player"]
    if ai_player["alive"]:
        ai_action_text = generate_ai_action(lobby, human_actions)
        if ai_action_text:
            lobby["game"]["actions"][ai_player["id"]] = {
                "player_id": ai_player["id"],
                "role_name": ai_player["role_name"],
                "text": ai_action_text,
                "is_ai": True
            }

    # Формируем список всех действий (перемешанный)
    all_actions = []
    for p in lobby["game"]["participants"]:
        if p["alive"] and p["id"] in lobby["game"]["actions"]:
            action = lobby["game"]["actions"][p["id"]]
            all_actions.append({
                "player_id": p["id"],
                "role_name": p["role_name"],
                "text": action["text"]
            })

    # Добавляем в историю
    lobby["game"]["history"].append({
        "round": lobby["game"]["current_round"],
        "type": "actions",
        "problem": lobby["game"]["current_problem"],
        "actions": all_actions
    })

    # Отправляем ТОЛЬКО Угадывателю для выбора
    guesser_id = lobby["game"]["guesser_id"]
    guesser = lobby["players"].get(guesser_id)
    if guesser and guesser.get("sid"):
        socketio.emit('show_actions', {
            'actions': all_actions,
            'round': lobby["game"]["current_round"],
            'can_choose': True
        }, room=guesser["sid"])

    # Остальным показываем что ждём Угадывателя
    for pid, player in lobby["players"].items():
        if pid != guesser_id and player.get("sid"):
            socketio.emit('waiting_for_guesser', {
                'message': 'Угадыватель изучает ваши действия...'
            }, room=player["sid"])

    lobby["game"]["phase"] = "guesser_choose"
    timer_duration = lobby["settings"]["question_timer"]
    start_phase_timer(lobby_code, "guesser_choose", timer_duration)


def finalize_guesser_choice(lobby_code):
    """Угадыватель не выбрал — переход к следующему раунду."""
    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    # Показываем все действия всем
    all_actions = []
    for p in lobby["game"]["participants"]:
        if p["alive"] and p["id"] in lobby["game"]["actions"]:
            action = lobby["game"]["actions"][p["id"]]
            all_actions.append({
                "player_id": p["id"],
                "role_name": p["role_name"],
                "text": action["text"]
            })

    socketio.emit('round_results', {
        'actions': all_actions,
        'round': lobby["game"]["current_round"],
        'type': 'actions'
    }, room=lobby_code)

    advance_round(lobby_code)


def finalize_answers(lobby_code):
    """Финализация ответов на вопрос."""
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["game"]["phase"] != "answer_submit":
        return

    lobby["game"]["phase"] = "showing_answers"

    # Собираем ответы людей
    human_answers = []
    for pid, answer_data in lobby["game"]["answers"].items():
        if not answer_data.get("is_ai"):
            human_answers.append(answer_data)

    # Генерируем ответ ИИ
    ai_player = lobby["game"]["ai_player"]
    question = lobby["game"].get("current_question", "")
    if ai_player["alive"]:
        ai_answer_text = generate_ai_answer(lobby, human_answers, question)
        if ai_answer_text:
            lobby["game"]["answers"][ai_player["id"]] = {
                "player_id": ai_player["id"],
                "role_name": ai_player["role_name"],
                "text": ai_answer_text,
                "is_ai": True
            }

    # Формируем список всех ответов
    all_answers = []
    for p in lobby["game"]["participants"]:
        if p["alive"] and p["id"] in lobby["game"]["answers"]:
            answer = lobby["game"]["answers"][p["id"]]
            all_answers.append({
                "player_id": p["id"],
                "role_name": p["role_name"],
                "text": answer["text"]
            })

    lobby["game"]["history"].append({
        "round": lobby["game"]["current_round"],
        "type": "answers",
        "question": question,
        "answers": all_answers
    })

    # Отправляем Угадывателю с возможностью убить или переместить отряд
    guesser_id = lobby["game"]["guesser_id"]
    guesser = lobby["players"].get(guesser_id)
    if guesser and guesser.get("sid"):
        socketio.emit('show_answers', {
            'answers': all_answers,
            'question': question,
            'round': lobby["game"]["current_round"],
            'can_kill': True,
            'can_move': True,
        }, room=guesser["sid"])

    # Остальным — ожидание
    for pid, player in lobby["players"].items():
        if pid != guesser_id and player.get("sid"):
            socketio.emit('waiting_for_guesser', {
                'message': 'Угадыватель изучает ответы и решает, кого убить...'
            }, room=player["sid"])

    lobby["game"]["phase"] = "guesser_kill"
    timer_duration = lobby["settings"]["question_timer"] + 10
    start_phase_timer(lobby_code, "guesser_kill", timer_duration)


def kill_player(lobby_code, target_id):
    """Угадыватель убивает игрока."""
    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    ai_player = lobby["game"]["ai_player"]
    killed_name = None

    # Находим убитого
    for p in lobby["game"]["participants"]:
        if p["id"] == target_id and p["alive"]:
            p["alive"] = False
            killed_name = p["role_name"]
            lobby["game"]["killed_players"].append(target_id)
            break

    if not killed_name:
        return

    is_ai = target_id == ai_player["id"]

    if is_ai:
        # Убит ИИ — люди победили!
        end_game(lobby_code, "humans_win",
                 f"🎉 {killed_name} был ИИ-ботом! Люди победили!")
    else:
        # Убит человек
        # Проверяем, остались ли живые люди (кроме ИИ)
        alive_humans = sum(1 for p in lobby["game"]["participants"]
                         if p["alive"] and not p["is_ai"])
        if alive_humans == 0:
            end_game(lobby_code, "ai_wins",
                     f"💀 Все люди убиты! ИИ-бот ({ai_player['role_name']}) победил!")
        else:
            socketio.emit('player_killed', {
                'target_id': target_id,
                'role_name': killed_name,
                'was_ai': False,
                'message': f"💀 {killed_name} был убит! Это был человек...",
                'alive_participants': [
                    {"id": p["id"], "role_name": p["role_name"], "alive": p["alive"]}
                    for p in lobby["game"]["participants"]
                ]
            }, room=lobby_code)

            # Продолжаем игру
            time.sleep(2)
            advance_round(lobby_code)


def advance_round(lobby_code):
    """Переход к следующему раунду."""
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["game"].get("game_over"):
        return

    lobby["game"]["current_round"] += 1
    time.sleep(1)
    start_round(lobby_code)


def end_game(lobby_code, result, message):
    """Завершение игры."""
    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    lobby["game"]["game_over"] = True
    lobby["game"]["phase"] = "game_over"

    # Отменяем таймер
    if lobby["game"].get("timer"):
        lobby["game"]["timer"].cancel()

    ai_player = lobby["game"]["ai_player"]

    # Раскрываем кто был ИИ
    reveal = []
    for p in lobby["game"]["participants"]:
        reveal.append({
            "id": p["id"],
            "role_name": p["role_name"],
            "is_ai": p["is_ai"],
            "alive": p["alive"]
        })

    socketio.emit('game_over', {
        'result': result,
        'message': message,
        'ai_role_name': ai_player["role_name"],
        'reveal': reveal,
        'history': lobby["game"]["history"]
    }, room=lobby_code)

    # Сбрасываем состояние для рестарта
    lobby["state"] = "finished"


# ─────────────────────────── Маршруты Flask ───────────────────────────

@app.route('/')
def index():
    """Главная страница."""
    return render_template('game.html')


@app.route('/debug/rooms')
def debug_rooms():
    """Debug endpoint для отладки состояния комнат."""
    debug_info = {}
    for code, lobby in lobbies.items():
        players_info = {}
        for pid, p in lobby["players"].items():
            players_info[pid] = {
                "name": p.get("name"),
                "role": p.get("role"),
                "role_name": p.get("role_name"),
                "alive": p.get("alive"),
                "connected": p.get("connected", False)
            }
        debug_info[code] = {
            "state": lobby.get("state"),
            "host": lobby.get("host"),
            "settings": lobby.get("settings"),
            "players": players_info,
            "game_phase": lobby.get("game", {}).get("phase"),
            "current_round": lobby.get("game", {}).get("current_round"),
            "ai_player": lobby.get("game", {}).get("ai_player", {}).get("role_name"),
            "game_over": lobby.get("game", {}).get("game_over")
        }
    return json.dumps(debug_info, ensure_ascii=False, indent=2), 200, {'Content-Type': 'application/json'}


# ─────────────────────────── Socket.IO события ───────────────────────────

@socketio.on('connect')
def handle_connect():
    """Обработка подключения."""
    print(f"[CONNECT] {request.sid}")


@socketio.on('disconnect')
def handle_disconnect():
    """Обработка отключения игрока."""
    sid = request.sid
    print(f"[DISCONNECT] {sid}")

    if sid in sid_map:
        lobby_code, player_id = sid_map[sid]
        lobby = lobbies.get(lobby_code)
        if lobby and player_id in lobby["players"]:
            lobby["players"][player_id]["connected"] = False
            lobby["players"][player_id]["sid"] = None

            # Уведомляем остальных
            socketio.emit('player_disconnected', {
                'player_id': player_id,
                'name': lobby["players"][player_id]["name"]
            }, room=lobby_code)

            # Если все отключились — удаляем комнату через 60 сек
            all_disconnected = all(not p.get("connected") for p in lobby["players"].values())
            if all_disconnected:
                def cleanup():
                    l = lobbies.get(lobby_code)
                    if l and all(not p.get("connected") for p in l["players"].values()):
                        del lobbies[lobby_code]
                        print(f"[CLEANUP] Комната {lobby_code} удалена")
                threading.Timer(60, cleanup).start()

        del sid_map[sid]


@socketio.on('create_lobby')
def handle_create_lobby(data):
    """Создание новой комнаты."""
    name = data.get('name', '').strip()
    if not name:
        emit('error', {'message': 'Введите имя!'})
        return

    player_id = generate_player_id()
    code = generate_code()

    lobbies[code] = {
        "code": code,
        "host": player_id,
        "state": "lobby",
        "players": {
            player_id: {
                "id": player_id,
                "name": name,
                "sid": request.sid,
                "connected": True,
                "role": None,
                "role_name": None,
                "alive": True
            }
        },
        "settings": {
            "theme": "random",
            "difficulty": 5,
            "rounds": 5,
            "action_timer": 60,
            "question_timer": 45,
            "answer_timer": 60
        },
        "game": {}
    }

    sid_map[request.sid] = (code, player_id)
    join_room(code)

    emit('lobby_created', {
        'code': code,
        'player_id': player_id,
        'is_host': True,
        'players': [{'id': player_id, 'name': name, 'is_host': True}],
        'settings': lobbies[code]["settings"]
    })

    print(f"[LOBBY] {name} создал комнату {code}")


@socketio.on('join_lobby')
def handle_join_lobby(data):
    """Присоединение к комнате."""
    name = data.get('name', '').strip()
    code = data.get('code', '').strip().upper()

    if not name:
        emit('error', {'message': 'Введите имя!'})
        return
    if not code or code not in lobbies:
        emit('error', {'message': 'Комната не найдена!'})
        return

    lobby = lobbies[code]

    if lobby["state"] != "lobby":
        emit('error', {'message': 'Игра уже началась!'})
        return

    if len(lobby["players"]) >= 8:
        emit('error', {'message': 'Комната заполнена!'})
        return

    # Проверка на дубликат имени
    for p in lobby["players"].values():
        if p["name"].lower() == name.lower():
            emit('error', {'message': 'Это имя уже занято!'})
            return

    player_id = generate_player_id()
    lobby["players"][player_id] = {
        "id": player_id,
        "name": name,
        "sid": request.sid,
        "connected": True,
        "role": None,
        "role_name": None,
        "alive": True
    }

    sid_map[request.sid] = (code, player_id)
    join_room(code)

    players_list = [
        {'id': pid, 'name': p['name'], 'is_host': pid == lobby['host']}
        for pid, p in lobby['players'].items()
    ]

    emit('lobby_joined', {
        'code': code,
        'player_id': player_id,
        'is_host': False,
        'players': players_list,
        'settings': lobby["settings"]
    })

    # Уведомляем всех в комнате
    socketio.emit('player_joined', {
        'player_id': player_id,
        'name': name,
        'players': players_list
    }, room=code)

    print(f"[JOIN] {name} присоединился к {code}")


@socketio.on('reconnect_lobby')
def handle_reconnect(data):
    """Переподключение к комнате."""
    code = data.get('code', '').strip().upper()
    player_id = data.get('player_id', '')

    if code not in lobbies:
        emit('error', {'message': 'Комната не найдена!'})
        return

    lobby = lobbies[code]
    if player_id not in lobby["players"]:
        emit('error', {'message': 'Игрок не найден в комнате!'})
        return

    player = lobby["players"][player_id]
    old_sid = player.get("sid")

    # Обновляем SID
    player["sid"] = request.sid
    player["connected"] = True

    if old_sid and old_sid in sid_map:
        del sid_map[old_sid]
    sid_map[request.sid] = (code, player_id)
    join_room(code)

    # Отправляем текущее состояние
    if lobby["state"] == "lobby":
        players_list = [
            {'id': pid, 'name': p['name'], 'is_host': pid == lobby['host']}
            for pid, p in lobby['players'].items()
        ]
        emit('lobby_joined', {
            'code': code,
            'player_id': player_id,
            'is_host': player_id == lobby['host'],
            'players': players_list,
            'settings': lobby["settings"]
        })
    elif lobby["state"] in ("playing", "finished"):
        # Отправляем текущее состояние игры
        game = lobby["game"]
        is_guesser = player.get("role") == "guesser"
        emit('game_state_sync', {
            'role': player.get("role"),
            'role_name': player.get("role_name"),
            'is_guesser': is_guesser,
            'situation': game.get("situation"),
            'phase': game.get("phase"),
            'round': game.get("current_round"),
            'max_rounds': game.get("max_rounds"),
            'participants': [
                {"id": p["id"], "role_name": p["role_name"], "alive": p["alive"]}
                for p in game.get("participants", [])
            ] if is_guesser else [],
            'history': game.get("history", []),
            'game_over': game.get("game_over", False),
            'map': game.get("map"),
        })

    socketio.emit('player_reconnected', {
        'player_id': player_id,
        'name': player["name"]
    }, room=code)

    print(f"[RECONNECT] {player['name']} переподключился к {code}")


@socketio.on('update_settings')
def handle_update_settings(data):
    """Обновление настроек хостом."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["host"] != player_id:
        return

    settings = data.get('settings', {})
    for key in ['theme', 'difficulty', 'rounds', 'action_timer', 'question_timer', 'answer_timer']:
        if key in settings:
            lobby["settings"][key] = settings[key]

    # Валидация
    lobby["settings"]["difficulty"] = max(1, min(10, int(lobby["settings"]["difficulty"])))
    lobby["settings"]["rounds"] = max(3, min(7, int(lobby["settings"]["rounds"])))
    lobby["settings"]["action_timer"] = max(30, min(120, int(lobby["settings"]["action_timer"])))
    lobby["settings"]["question_timer"] = max(20, min(90, int(lobby["settings"]["question_timer"])))
    lobby["settings"]["answer_timer"] = max(30, min(120, int(lobby["settings"]["answer_timer"])))

    socketio.emit('settings_updated', {
        'settings': lobby["settings"]
    }, room=lobby_code)


@socketio.on('start_game')
def handle_start_game(data):
    """Запуск игры хостом."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["host"] != player_id:
        emit('error', {'message': 'Только хост может начать игру!'})
        return

    if len(lobby["players"]) < 2:
        emit('error', {'message': 'Нужно минимум 2 игрока для начала!'})
        return

    if lobby["state"] != "lobby":
        emit('error', {'message': 'Игра уже запущена!'})
        return

    lobby["state"] = "playing"
    socketio.emit('game_starting', {'message': 'Игра начинается...'}, room=lobby_code)

    # Запускаем игровую логику в фоне
    socketio.start_background_task(start_game_logic, lobby_code)


@socketio.on('submit_action')
def handle_submit_action(data):
    """Участник отправляет действие (нечётный раунд)."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["game"].get("phase") != "action_submit":
        return

    text = data.get('text', '').strip()
    if not text:
        return

    player = lobby["players"].get(player_id)
    if not player or player.get("role") != "participant":
        return

    # Находим role_name этого игрока в participants
    role_name = player.get("role_name", "Участник")

    lobby["game"]["actions"][player_id] = {
        "player_id": player_id,
        "role_name": role_name,
        "text": text,
        "is_ai": False
    }

    emit('action_submitted', {'success': True})

    # Проверяем, все ли люди ответили
    alive_human_participants = []
    for p in lobby["game"]["participants"]:
        if p["alive"] and not p["is_ai"]:
            alive_human_participants.append(p["id"])

    all_submitted = all(pid in lobby["game"]["actions"] for pid in alive_human_participants)
    if all_submitted:
        # Все люди ответили — финализируем (генерируем AI ответ и показываем)
        if lobby["game"].get("timer"):
            lobby["game"]["timer"].cancel()
        socketio.start_background_task(finalize_actions, lobby_code)


@socketio.on('submit_answer')
def handle_submit_answer(data):
    """Участник отправляет ответ на вопрос (чётный раунд)."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["game"].get("phase") != "answer_submit":
        return

    text = data.get('text', '').strip()
    if not text:
        return

    player = lobby["players"].get(player_id)
    if not player or player.get("role") != "participant":
        return

    role_name = player.get("role_name", "Участник")

    lobby["game"]["answers"][player_id] = {
        "player_id": player_id,
        "role_name": role_name,
        "text": text,
        "is_ai": False
    }

    emit('answer_submitted', {'success': True})

    # Проверяем, все ли люди ответили
    alive_human_participants = []
    for p in lobby["game"]["participants"]:
        if p["alive"] and not p["is_ai"]:
            alive_human_participants.append(p["id"])

    all_submitted = all(pid in lobby["game"]["answers"] for pid in alive_human_participants)
    if all_submitted:
        if lobby["game"].get("timer"):
            lobby["game"]["timer"].cancel()
        socketio.start_background_task(finalize_answers, lobby_code)


@socketio.on('guesser_choose_action')
def handle_guesser_choose(data):
    """Угадыватель выбрал действие — переходим дальше."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby or player_id != lobby["game"].get("guesser_id"):
        return
    if lobby["game"].get("phase") != "guesser_choose":
        return

    if lobby["game"].get("timer"):
        lobby["game"]["timer"].cancel()

    # Показываем все действия всем
    all_actions = []
    for p in lobby["game"]["participants"]:
        if p["alive"] and p["id"] in lobby["game"]["actions"]:
            action = lobby["game"]["actions"][p["id"]]
            all_actions.append({
                "player_id": p["id"],
                "role_name": p["role_name"],
                "text": action["text"]
            })

    socketio.emit('round_results', {
        'actions': all_actions,
        'round': lobby["game"]["current_round"],
        'type': 'actions'
    }, room=lobby_code)

    socketio.start_background_task(advance_round, lobby_code)


@socketio.on('guesser_ask_question')
def handle_guesser_question(data):
    """Угадыватель задаёт вопрос (чётный раунд)."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby or player_id != lobby["game"].get("guesser_id"):
        return
    if lobby["game"].get("phase") != "guesser_question":
        return

    question = data.get('question', '').strip()
    if not question:
        return

    if lobby["game"].get("timer"):
        lobby["game"]["timer"].cancel()

    lobby["game"]["current_question"] = question
    lobby["game"]["phase"] = "answer_submit"

    # Уведомляем всех
    socketio.emit('question_asked', {
        'question': question,
        'round': lobby["game"]["current_round"]
    }, room=lobby_code)

    # Таймер на ответы
    timer_duration = lobby["settings"]["answer_timer"]
    start_phase_timer(lobby_code, "answer_submit", timer_duration)


@socketio.on('guesser_kill')
def handle_guesser_kill(data):
    """Угадыватель убивает игрока."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby or player_id != lobby["game"].get("guesser_id"):
        return

    target_id = data.get('target_id')
    if not target_id:
        return

    if lobby["game"].get("timer"):
        lobby["game"]["timer"].cancel()

    # Можно убить или пропустить
    if target_id == "skip":
        socketio.emit('kill_skipped', {
            'message': 'Угадыватель решил никого не убивать в этом раунде.'
        }, room=lobby_code)
        socketio.start_background_task(advance_round, lobby_code)
    else:
        socketio.start_background_task(kill_player, lobby_code, target_id)


@socketio.on('guesser_move')
def handle_guesser_move(data):
    """Угадыватель перемещает отряд на карте вместо убийства."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby or player_id != lobby["game"].get("guesser_id"):
        return
    if lobby["game"].get("phase") != "guesser_kill":
        return

    direction = data.get('direction', '').lower()
    if direction not in MOVE_DELTAS:
        return

    if lobby["game"].get("timer"):
        lobby["game"]["timer"].cancel()

    socketio.start_background_task(move_group_logic, lobby_code, direction)


@socketio.on('restart_game')
def handle_restart(data):
    """Рестарт игры."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby or lobby["host"] != player_id:
        return

    lobby["state"] = "lobby"
    lobby["game"] = {}
    for pid, p in lobby["players"].items():
        p["role"] = None
        p["role_name"] = None
        p["alive"] = True

    players_list = [
        {'id': pid, 'name': p['name'], 'is_host': pid == lobby['host']}
        for pid, p in lobby['players'].items()
        if p.get("connected")
    ]

    socketio.emit('back_to_lobby', {
        'players': players_list,
        'settings': lobby["settings"]
    }, room=lobby_code)


@socketio.on('exit_lobby')
def handle_exit(data):
    """Выход из комнаты."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    leave_room(lobby_code)
    player_name = lobby["players"].get(player_id, {}).get("name", "Unknown")
    del lobby["players"][player_id]
    del sid_map[sid]

    # Если комната пуста — удаляем
    if not lobby["players"]:
        if lobby.get("game", {}).get("timer"):
            lobby["game"]["timer"].cancel()
        del lobbies[lobby_code]
        print(f"[CLEANUP] Комната {lobby_code} удалена (пусто)")
        emit('left_lobby', {})
        return

    # Если хост ушёл — передаём хост
    if lobby["host"] == player_id:
        new_host = next(iter(lobby["players"]))
        lobby["host"] = new_host

    players_list = [
        {'id': pid, 'name': p['name'], 'is_host': pid == lobby['host']}
        for pid, p in lobby['players'].items()
    ]

    socketio.emit('player_left', {
        'player_id': player_id,
        'name': player_name,
        'players': players_list
    }, room=lobby_code)

    emit('left_lobby', {})


@socketio.on('chat_message')
def handle_chat(data):
    """Сообщение в чат комнаты."""
    sid = request.sid
    if sid not in sid_map:
        return

    lobby_code, player_id = sid_map[sid]
    lobby = lobbies.get(lobby_code)
    if not lobby:
        return

    player = lobby["players"].get(player_id)
    if not player:
        return

    text = data.get('text', '').strip()[:500]
    if not text:
        return

    # В игре показываем роль, в лобби — имя
    display_name = player.get("role_name") or player.get("name", "Аноним")
    if lobby["state"] == "lobby":
        display_name = player.get("name", "Аноним")

    socketio.emit('chat_message', {
        'player_id': player_id,
        'name': display_name,
        'text': text,
        'timestamp': time.time()
    }, room=lobby_code)


# ─────────────────────────── Запуск ───────────────────────────

if __name__ == '__main__':
    print("=" * 50)
    print("  🎮 Игра «Кто ИИ?» запущена!")
    print("  🌐 http://localhost:5001")
    print("  🔧 Debug: http://localhost:5001/debug/rooms")
    print("=" * 50)
    socketio.run(app, host='0.0.0.0', port=5001, debug=True, allow_unsafe_werkzeug=True)
