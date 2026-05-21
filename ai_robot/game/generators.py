"""
AI-генераторы способностей и врагов.
Используют Groq API с Llama 3.1 8b.
"""

import json
import re
import time
import requests
import random
from game.config import (
    AI_API_URL, AI_API_KEY, AI_MODEL,
    BUDGET_BASE, BUDGET_PER_LVL, BUDGET_SCORE_CAP,
    ELEMENT_COLORS
)
from game.base_data import ALL_BASE_ABILITIES

# ─────────────────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────────────────

ABUSE_PATTERNS = [
    "убить всех", "one shot", "oneshot", "бесконечн", "infinite",
    "instant kill", "весь уровень", "all enemies", "overpowered",
    "invincible", "бессмертн", "unlimited", "неограничен",
]

def sanitize_prompt(text: str) -> str:
    if not text:
        return "сбалансированная способность"
    text_lower = text.lower()
    for pattern in ABUSE_PATTERNS:
        if pattern in text_lower:
            return "сбалансированная способность по запросу игрока"
    return text[:300]


def call_ai(messages: list, max_tokens: int = 800) -> str:
    """Вызов AI с retry."""
    if not AI_API_KEY:
        return ""
    max_retries = 3
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(
                AI_API_URL,
                headers={"Authorization": f"Bearer {AI_API_KEY}"},
                json={
                    "model": AI_MODEL,
                    "messages": messages,
                    "temperature": 0.75,
                    "max_tokens": max_tokens,
                },
                timeout=90,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()
        except Exception as e:
            print(f"[AI ERROR] попытка {attempt}/{max_retries}: {e}")
            if attempt < max_retries:
                time.sleep(1)
    return ""


def parse_ai_json(text: str) -> dict | None:
    """Извлекаем JSON из ответа AI — устойчиво к markdown-обёрткам."""
    text = re.sub(r"```json|```", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except Exception:
            pass
    return None


def clamp(val, lo, hi):
    return max(lo, min(hi, val))


# ─────────────────────────────────────────────────────────
#  ABILITY GENERATION
# ─────────────────────────────────────────────────────────

def calc_ability_budget(level: int, player_score: int) -> int:
    penalty = min(player_score // 500, BUDGET_SCORE_CAP)
    return BUDGET_BASE + level * BUDGET_PER_LVL - penalty


ABILITY_COST_TABLE = """
ТАБЛИЦА СТОИМОСТЕЙ (очки бюджета):
  damage за 1 ед.  = 2 очка
  heal за 1 ед.    = 2.5 очка
  buff (эффект)    = 0 базовых очков (только стоимость status_effect)
  range +1         = 8 очков (range 1 = бесплатно)
  aoe (область)   = +30 очков
  ricochet         = +20 очков
  delay_turns 1   = −15 очков
  delay_turns 2   = −25 очков
  cooldown N turns  = −10 × N очков (скидка за перезарядку)
  summon (призыв):  30 base + (hp × 0.3 + damage × 2 + armor × 0.5) за каждую сущность; lifetime=None × 1.3
  teleport range 0 (весь экран) = 50 очков
  teleport range N  = 10 + N × 5 очков
  status_effect dot/hot:          value × duration × 1.5 очков
  status_effect speed_boost/slow: value × duration × 10 очков
  status_effect damage_boost/weakness: value × duration × 1.2 очков
  status_effect armor_boost/armor_reduce: value × duration × 0.8 очков
"""

ABILITY_SCHEMA = """{
  "name": "string (до 25 символов)",
  "emoji": "ровно один эмодзи",
  "effect": "damage | heal | buff | summon | teleport",
  "damage_type": "fire | ice | lightning | physical | poison | none",
  "aoe": false,
  "range": 1,
  "value": 0,
  "delay_turns": 0,
  "particles": {"type": "emoji | color", "value": "эмодзи или #RRGGBB"},
  "ricochet": false,
  "cooldown": 0,
  "summons": null,
  "status_effect": null,
  "flavor_text": "одна строка описания (до 60 символов)"
}

Для effect="summon": summons — список сущностей (до 3):
[{"name":"...", "emoji":"...", "hp":20, "armor":0, "damage":6, "damage_type":"physical", "lifetime":3}]
lifetime=null означает постоянный призыв (без срока жизни).

Для status_effect используй схему (или null, если эффекта нет):
{
  "id": "уникальный_строковый_id",
  "name": "название (до 20 символов)",
  "emoji": "один эмодзи",
  "type": "dot | hot | speed_boost | slow | damage_boost | weakness | armor_boost | armor_reduce",
  "value": 5,
  "duration": 3
}
Типы: dot=урон/ход, hot=лечение/ход, speed_boost=+клетки движения, slow=-клетки движения,
      damage_boost=+урон, weakness=-урон атакующего, armor_boost=+броня, armor_reduce=-броня цели."""


def _default_ability() -> dict:
    """Возвращает случайную базовую способность как fallback."""
    return random.choice(ALL_BASE_ABILITIES).copy()


def validate_ability(ab: dict, budget: int) -> dict:
    """Проверяет и ограничивает параметры способности по бюджету."""
    from game.effects import validate_status_effect, calc_effect_cost, VALID_EFFECT_TYPES

    valid_effects = ("damage", "heal", "buff", "summon", "teleport")
    ab["effect"] = ab.get("effect", "damage") if ab.get("effect") in valid_effects else "damage"
    ab["damage_type"] = ab.get("damage_type", "physical")
    ab["aoe"]         = bool(ab.get("aoe", False))
    ab["ricochet"]    = bool(ab.get("ricochet", False))
    ab["delay_turns"] = clamp(int(ab.get("delay_turns", 0)), 0, 2)
    ab["range"]       = clamp(int(ab.get("range", 1)), 1, 5)
    ab["cooldown"]    = clamp(int(ab.get("cooldown", 0)), 0, 8)

    if ab["effect"] in ("buff", "summon"):
        ab["value"] = 0  # buff/summon не наносит урон/лечение сам по себе
    elif ab["effect"] == "teleport":
        ab["value"] = clamp(int(ab.get("value", 0)), 0, 40)
    else:
        ab["value"] = clamp(int(ab.get("value", 10)), 1, 80)

    # Валидируем status_effect
    se = validate_status_effect(ab.get("status_effect"))
    ab["status_effect"] = se

    # Вычисляем cost
    if ab["effect"] == "teleport":
        rng = ab.get("range", 3)
        cost = 10 + rng * 5 + ab["value"] * 1.5
        cost -= ab["cooldown"] * 10
        if se:
            cost += calc_effect_cost(se)
        # Партиклы
        particles = ab.get("particles", {})
        if not isinstance(particles, dict):
            particles = {}
        p_type  = particles.get("type", "color")
        p_value = particles.get("color") or particles.get("value", ELEMENT_COLORS.get(ab.get("damage_type", "none"), "#ffffff"))
        ab["particles"] = {"type": p_type, "value": p_value}
        return ab

    mult = 2 if ab["effect"] == "damage" else (2.5 if ab["effect"] == "heal" else 0)
    cost = ab["value"] * mult
    cost += (ab["range"] - 1) * 8
    if ab["aoe"]:      cost += 30
    if ab["ricochet"]: cost += 20
    cost -= ab["delay_turns"] * 15
    cost -= ab["cooldown"] * 10
    if se:
        cost += calc_effect_cost(se)

    # Стоимость призывов
    if ab["effect"] == "summon":
        raw_summons = ab.get("summons") or []
        if not isinstance(raw_summons, list):
            raw_summons = []
        valid_summons = []
        summon_cost = 30  # base
        for tmpl in raw_summons[:3]:
            if not isinstance(tmpl, dict):
                continue
            s_hp     = clamp(int(tmpl.get("hp", 10)), 5, 80)
            s_armor  = clamp(int(tmpl.get("armor", 0)), 0, 20)
            s_damage = clamp(int(tmpl.get("damage", 5)), 1, 30)
            s_dtype  = tmpl.get("damage_type", "physical")
            s_life   = tmpl.get("lifetime", None)
            if s_life is not None:
                s_life = clamp(int(s_life), 1, 10)
            tmpl_clean = {
                "name":        str(tmpl.get("name", "Призыв"))[:20],
                "emoji":       str(tmpl.get("emoji", "👤")),
                "hp":          s_hp,
                "armor":       s_armor,
                "damage":      s_damage,
                "damage_type": s_dtype,
                "lifetime":    s_life,
            }
            entity_cost = s_hp * 0.3 + s_damage * 2 + s_armor * 0.5
            if s_life is None:
                entity_cost *= 1.3
            summon_cost += entity_cost
            valid_summons.append(tmpl_clean)
        ab["summons"] = valid_summons
        cost += summon_cost

    if cost > budget and ab["effect"] not in ("buff", "summon"):
        # Сначала урезаем status_effect
        if se:
            se["duration"] = max(1, se["duration"] - 1)
            cost = cost - calc_effect_cost(se)
        # Затем урезаем value
        if cost > budget and mult > 0:
            excess = cost - budget
            reduce_val = int(excess / mult) + 1
            ab["value"] = max(1, ab["value"] - reduce_val)

    # Партиклы
    particles = ab.get("particles", {})
    if not isinstance(particles, dict):
        particles = {}
    p_type  = particles.get("type", "color")
    p_value = particles.get("color") or particles.get("value", ELEMENT_COLORS.get(ab["damage_type"], "#ffffff"))
    ab["particles"] = {"type": p_type, "value": p_value}

    return ab


def generate_ability(player_prompt: str, level: int, player_score: int) -> dict:
    """
    Генерирует способность по запросу игрока.
    Если AI недоступен или вернул мусор — fallback на базовый пул.
    """
    budget = calc_ability_budget(level, player_score)
    prompt = sanitize_prompt(player_prompt)

    system = (
        "Ты балансировщик способностей для пошагового dungeon crawler. "
        "Отвечай ТОЛЬКО валидным JSON без пояснений, markdown и лишних символов."
    )

    examples = (
        "ПРИМЕРЫ ГОТОВЫХ JSON:\n"
        "1) Ходьба на 3 клетки (speed_boost value=2 → итого 1+2=3):\n"
        '{"name":"Рывок","emoji":"💨","effect":"buff","damage_type":"none","aoe":false,"range":1,"value":0,'
        '"delay_turns":0,"particles":{"type":"emoji","value":"💨"},"ricochet":false,'
        '"status_effect":{"id":"haste","name":"Ускорение","emoji":"💨","type":"speed_boost","value":2,"duration":2},'
        '"flavor_text":"Двигайся на 3 клетки 2 хода"}\n'
        "2) Яд на 3 хода:\n"
        '{"name":"Ядовитый укол","emoji":"🐍","effect":"damage","damage_type":"poison","aoe":false,"range":2,"value":15,'
        '"delay_turns":0,"particles":{"type":"color","value":"#76ff03"},"ricochet":false,'
        '"status_effect":{"id":"poison","name":"Яд","emoji":"☠️","type":"dot","value":6,"duration":3},'
        '"flavor_text":"Укол + яд 3 хода"}\n'
        "3) Усиление урона союзнику:\n"
        '{"name":"Клич","emoji":"😤","effect":"buff","damage_type":"none","aoe":false,"range":2,"value":0,'
        '"delay_turns":0,"particles":{"type":"emoji","value":"💢"},"ricochet":false,'
        '"status_effect":{"id":"strength","name":"Усиление","emoji":"💪","type":"damage_boost","value":10,"duration":3},'
        '"flavor_text":"+10 урона 3 хода"}\n'
        "4) Призыв Духа (summon):\n"
        '{"name":"Призыв духа","emoji":"👻","effect":"summon","damage_type":"none","aoe":false,"range":1,"value":0,'
        '"delay_turns":0,"particles":{"type":"emoji","value":"👻"},"ricochet":false,"cooldown":4,'
        '"summons":[{"name":"Дух","emoji":"👻","hp":20,"armor":0,"damage":6,"damage_type":"physical","lifetime":3}],'
        '"status_effect":null,"flavor_text":"Призывает духа на 3 хода"}\n'
        "5) Телепорт (blink):\n"
        '{"name":"Телепорт","emoji":"🌀","effect":"teleport","damage_type":"none","aoe":false,"range":4,"value":0,'
        '"delay_turns":0,"particles":{"type":"emoji","value":"🌀"},"ricochet":false,"cooldown":3,'
        '"summons":null,"status_effect":null,"flavor_text":"Мгновенный прыжок. КД: 3 хода"}\n'
    )

    user = (
        f"БЮДЖЕТ СИЛЫ: {budget} очков (строго не превышать).\n"
        f"ЗАПРОС ИГРОКА: \"{prompt}\"\n\n"
        f"{ABILITY_COST_TABLE}\n"
        f"{examples}\n"
        f"Сгенерируй способность по схеме:\n{ABILITY_SCHEMA}\n\n"
        "ВАЖНО: для бафф/дебафф без урона используй effect='buff', value=0.\n"
        "Для ускорения движения: status_effect.type='speed_boost', value = (желаемые клетки - 1).\n"
        "Если запрос невозможно реализовать в бюджете — упрости, сохранив суть.\n"
        "ТОЛЬКО JSON:"
    )

    raw = call_ai([
        {"role": "system", "content": system},
        {"role": "user",   "content": user},
    ])

    parsed = parse_ai_json(raw) if raw else None

    if not parsed or "name" not in parsed:
        print("[AI] ability fallback → base pool")
        return _default_ability()

    parsed["id"] = f"custom_{hash(parsed['name']) % 99999}"
    return validate_ability(parsed, budget)


# ─────────────────────────────────────────────────────────
#  ENEMY GENERATION
# ─────────────────────────────────────────────────────────

ENEMY_SCHEMA = """{
  "name": "string (до 25 символов)",
  "emoji": "ровно один эмодзи",
  "hp": 0,
  "armor": 0,
  "damage": 0,
  "damage_type": "fire | ice | lightning | physical | poison",
  "resistances": {"fire": 0.0, "ice": 0.0, "lightning": 0.0, "physical": 0.0, "poison": 0.0},
  "abilities": [
    {
      "name": "string",
      "effect": "damage | heal | buff | teleport",
      "damage_type": "fire | ice | lightning | physical | poison | none",
      "aoe": false,
      "range": 1,
      "value": 0,
      "cooldown": 0,
      "particles": {"type": "emoji | color", "value": "эмодзи или #RRGGBB"},
      "status_effect": null
    }
  ],
  "score_reward": 0,
  "flavor_text": "одна строка описания (до 60 символов)"
}
У каждого врага должно быть РОВНО 3 способности: 1 атакующая (effect=damage), 1 лечащая (effect=heal, value=лечение HP),
1 баффовая (effect=buff, value=0, status_effect с типом damage_boost/armor_boost/speed_boost).
cooldown=0 означает без перезарядки. Хотя бы одна способность должна иметь cooldown=0.
Для status_effect в способностях врага:
{"id": "poison", "name": "Яд", "emoji": "☠️", "type": "dot | slow | weakness | armor_reduce | damage_boost | armor_boost | speed_boost", "value": 5, "duration": 2}
heal и buff работают на себя/союзников — не задавай им damage_type."""


def _scale_enemy(enemy: dict, level: int, difficulty_mod: dict) -> dict:
    """Масштабирует параметры врага под уровень и сложность."""
    scale = 1.0 + (level - 1) * 0.18

    enemy["hp"]     = clamp(int(enemy.get("hp", 40) * scale * difficulty_mod["hp"]),  10, 500)
    enemy["max_hp"] = enemy["hp"]
    enemy["armor"]  = clamp(int(enemy.get("armor", 0) * scale),  0,  60)
    enemy["damage"] = clamp(int(enemy.get("damage", 10) * scale * difficulty_mod["dmg"]), 1, 80)

    # Сопротивления: 0.0 – 0.75
    res = enemy.get("resistances", {})
    for elem in ("fire", "ice", "lightning", "physical", "poison"):
        res[elem] = clamp(float(res.get(elem, 0.0)), 0.0, 0.75)
    enemy["resistances"] = res

    # Способности врага
    abilities = enemy.get("abilities", [])[:3]   # не больше 3
    for ab in abilities:
        effect = ab.get("effect", "damage")
        if effect == "damage":
            ab["value"] = clamp(int(ab.get("value", 8) * scale * difficulty_mod["dmg"]), 1, 60)
        elif effect == "heal":
            ab["value"] = clamp(int(ab.get("value", 8) * scale), 1, 60)
        elif effect == "teleport":
            ab["value"] = clamp(int(ab.get("value", 0) * scale * difficulty_mod["dmg"]), 0, 30)
        else:  # buff
            ab["value"] = 0
        ab["range"] = clamp(int(ab.get("range", 1)), 1, 4)
        ab.setdefault("aoe", False)
        ab.setdefault("particles", {"type": "emoji", "value": "✨"})
        ab.setdefault("status_effect", None)
        ab.setdefault("cooldown", 0)
        ab.setdefault("_cd", 0)
    # Гарантируем наличие хотя бы одной способности без кулдауна
    if abilities and not any(ab.get("cooldown", 0) == 0 for ab in abilities):
        abilities[0]["cooldown"] = 0
    enemy["abilities"] = abilities

    # Очки за убийство
    enemy["score_reward"] = clamp(int(enemy.get("score_reward", 100) * scale), 50, 1000)
    enemy.setdefault("effects", [])
    return enemy


def _default_enemy(level: int, difficulty_mod: dict) -> dict:
    templates = [
        {"name": "Гоблин", "emoji": "👺", "hp": 35, "armor": 2, "damage": 10,
         "damage_type": "physical", "resistances": {}, "score_reward": 120,
         "flavor_text": "Мелкий, но шустрый",
         "abilities": [
             {"name": "Укус", "effect": "damage", "damage_type": "physical",
              "aoe": False, "range": 1, "value": 8,
              "particles": {"type": "emoji", "value": "💢"}, "status_effect": None},
             {"name": "Перевязка", "effect": "heal", "damage_type": "none",
              "aoe": False, "range": 1, "value": 10,
              "particles": {"type": "emoji", "value": "💊"}, "status_effect": None},
             {"name": "Злоба", "effect": "buff", "damage_type": "none",
              "aoe": False, "range": 1, "value": 0,
              "particles": {"type": "emoji", "value": "😤"},
              "status_effect": {"id": "goblin_rage", "name": "Злоба", "emoji": "😤",
                                "type": "damage_boost", "value": 8, "duration": 2}},
         ]},
        {"name": "Тролль", "emoji": "👹", "hp": 80, "armor": 8, "damage": 18,
         "damage_type": "physical", "resistances": {"ice": 0.3}, "score_reward": 200,
         "flavor_text": "Медленный, но мощный",
         "abilities": [
             {"name": "Дубина", "effect": "damage", "damage_type": "physical",
              "aoe": True, "range": 1, "value": 14,
              "particles": {"type": "color", "value": "#8d6e63"}, "status_effect": None},
             {"name": "Регенерация", "effect": "heal", "damage_type": "none",
              "aoe": False, "range": 1, "value": 18,
              "particles": {"type": "emoji", "value": "💚"},
              "status_effect": {"id": "troll_regen", "name": "Регенерация", "emoji": "💚",
                                "type": "hot", "value": 5, "duration": 3}},
             {"name": "Каменная кожа", "effect": "buff", "damage_type": "none",
              "aoe": False, "range": 1, "value": 0,
              "particles": {"type": "emoji", "value": "🪨"},
              "status_effect": {"id": "troll_armor", "name": "Кам. кожа", "emoji": "🪨",
                                "type": "armor_boost", "value": 10, "duration": 3}},
         ]},
        {"name": "Скелет", "emoji": "💀", "hp": 25, "armor": 0, "damage": 12,
         "damage_type": "physical", "resistances": {"poison": 1.0}, "score_reward": 100,
         "flavor_text": "Давно мёртв, но не остановлен",
         "abilities": [
             {"name": "Кость", "effect": "damage", "damage_type": "physical",
              "aoe": False, "range": 2, "value": 10,
              "particles": {"type": "emoji", "value": "🦴"}, "status_effect": None},
             {"name": "Тёмный ритуал", "effect": "heal", "damage_type": "none",
              "aoe": False, "range": 2, "value": 12,
              "particles": {"type": "emoji", "value": "🌑"}, "status_effect": None},
             {"name": "Проклятие", "effect": "buff", "damage_type": "none",
              "aoe": False, "range": 2, "value": 0,
              "particles": {"type": "emoji", "value": "💀"},
              "status_effect": {"id": "skeleton_curse", "name": "Проклятие", "emoji": "💀",
                                "type": "armor_reduce", "value": 5, "duration": 2}},
         ]},
    ]
    t = random.choice(templates).copy()
    t["id"] = f"enemy_{random.randint(1000,9999)}"
    return _scale_enemy(t, level, difficulty_mod)


def _default_boss(level: int, difficulty_mod: dict) -> dict:
    scale = 1.0 + (level - 1) * 0.18
    hp = clamp(int(200 * scale * difficulty_mod["hp"]), 150, 800)
    dmg = clamp(int(18 * scale * difficulty_mod["dmg"]), 10, 60)

    phase1_abs = [
        {"name": "Тёмный удар", "effect": "damage", "damage_type": "physical",
         "aoe": False, "range": 2, "value": clamp(int(dmg*0.8), 5, 40),
         "particles": {"type": "emoji", "value": "💀"}, "status_effect": None, "cooldown": 0, "_cd": 0},
        {"name": "Лечение", "effect": "heal", "damage_type": "none",
         "aoe": False, "range": 1, "value": clamp(int(hp*0.06), 5, 40),
         "particles": {"type": "emoji", "value": "💚"}, "status_effect": None, "cooldown": 3, "_cd": 0},
        {"name": "Проклятие", "effect": "buff", "damage_type": "none",
         "aoe": False, "range": 1, "value": 0,
         "particles": {"type": "emoji", "value": "🌑"},
         "status_effect": {"id": "boss_weak", "name": "Слабость", "emoji": "💜",
                           "type": "weakness", "value": 8, "duration": 3},
         "cooldown": 4, "_cd": 0},
    ]
    phase2_abs = [
        {"name": "Тёмный взрыв", "effect": "damage", "damage_type": "physical",
         "aoe": True, "range": 2, "value": clamp(int(dmg*0.6), 5, 35),
         "particles": {"type": "emoji", "value": "💥"}, "status_effect": None, "cooldown": 0, "_cd": 0},
        {"name": "Лечение", "effect": "heal", "damage_type": "none",
         "aoe": False, "range": 1, "value": clamp(int(hp*0.08), 5, 50),
         "particles": {"type": "emoji", "value": "💚"}, "status_effect": None, "cooldown": 3, "_cd": 0},
        {"name": "Тьма", "effect": "buff", "damage_type": "none",
         "aoe": False, "range": 1, "value": 0,
         "particles": {"type": "emoji", "value": "🌑"},
         "status_effect": {"id": "boss_armor", "name": "Щит тьмы", "emoji": "🛡️",
                           "type": "armor_boost", "value": 15, "duration": 99},
         "cooldown": 99, "_cd": 0},
    ]
    phase3_abs = [
        {"name": "Смертельный удар", "effect": "damage", "damage_type": "physical",
         "aoe": False, "range": 3, "value": clamp(int(dmg*1.2), 10, 60),
         "particles": {"type": "emoji", "value": "☠️"}, "status_effect": None, "cooldown": 0, "_cd": 0},
        {"name": "Отчаяние", "effect": "damage", "damage_type": "physical",
         "aoe": True, "range": 2, "value": clamp(int(dmg*0.7), 5, 40),
         "particles": {"type": "color", "value": "#4a0000"}, "status_effect": None, "cooldown": 2, "_cd": 0},
        {"name": "Последний вздох", "effect": "heal", "damage_type": "none",
         "aoe": False, "range": 1, "value": clamp(int(hp*0.10), 10, 60),
         "particles": {"type": "emoji", "value": "💚"}, "status_effect": None, "cooldown": 5, "_cd": 0},
    ]

    boss = {
        "name": "Некромант",
        "emoji": "🧙",
        "hp": hp,
        "max_hp": hp,
        "armor": clamp(int(10 * scale), 5, 40),
        "damage": dmg,
        "damage_type": "physical",
        "resistances": {"poison": 0.3},
        "score_reward": clamp(int(800 * scale), 500, 3000),
        "is_boss": True,
        "effects": [],
        "abilities": phase1_abs,
        "current_phase": 0,
        "phases": [
            {
                "threshold": 1.0,
                "name": "Фаза 1: Тьма",
                "abilities": phase1_abs,
                "on_enter": None,
            },
            {
                "threshold": 0.6,
                "name": "Фаза 2: Призыв",
                "abilities": phase2_abs,
                "on_enter": {
                    "type": "summon",
                    "summons": [
                        {"name": "Скелет", "emoji": "💀", "hp": clamp(int(20*scale), 10, 60),
                         "armor": 0, "damage": clamp(int(8*scale), 3, 25), "damage_type": "physical", "lifetime": None},
                        {"name": "Скелет", "emoji": "💀", "hp": clamp(int(20*scale), 10, 60),
                         "armor": 0, "damage": clamp(int(8*scale), 3, 25), "damage_type": "physical", "lifetime": None},
                    ],
                },
            },
            {
                "threshold": 0.3,
                "name": "Фаза 3: Ярость",
                "abilities": phase3_abs,
                "on_enter": {
                    "type": "buff",
                    "status_effect": {"id": "boss_rage", "name": "Ярость", "emoji": "😡",
                                      "type": "damage_boost", "value": 20, "duration": 999},
                },
            },
        ],
        "flavor_text": "Мрачный повелитель смерти",
    }
    boss["id"] = f"boss_{random.randint(1000,9999)}"
    return boss


BOSS_SCHEMA = """{
  "name": "string (до 25 символов)",
  "emoji": "один эмодзи",
  "hp": 200,
  "armor": 10,
  "damage": 15,
  "damage_type": "physical | fire | ...",
  "resistances": {"fire": 0.0, ...},
  "is_boss": true,
  "score_reward": 800,
  "flavor_text": "string",
  "phases": [
    {
      "threshold": 1.0,
      "name": "Фаза 1: Имя",
      "abilities": [ <3 ability objects: damage+heal+buff/teleport, cooldown 0 for at least one> ],
      "on_enter": null
    },
    {
      "threshold": 0.6,
      "name": "Фаза 2: Имя",
      "abilities": [ <3 stronger abilities> ],
      "on_enter": {"type": "summon", "summons": [{"name":"..","emoji":"..","hp":20,"armor":0,"damage":8,"damage_type":"physical","lifetime":null}]}
    },
    {
      "threshold": 0.3,
      "name": "Фаза 3: Имя",
      "abilities": [ <3 most powerful abilities> ],
      "on_enter": {"type": "buff", "status_effect": {"id":"rage","name":"Ярость","emoji":"😡","type":"damage_boost","value":20,"duration":999}}
    }
  ]
}
on_enter types: null | {"type":"summon","summons":[...]} | {"type":"buff","status_effect":{...}} | {"type":"aoe_damage","value":20}
Each phase must have at least 1 ability with cooldown=0."""


def generate_boss_for_room(level: int, difficulty: str, player_abilities: list, player_score: int) -> dict:
    """Generate a boss enemy with AI or fall back to default template."""
    from game.config import DIFFICULTY
    diff_mod = DIFFICULTY.get(difficulty, DIFFICULTY["normal"])
    scale = 1.0 + (level - 1) * 0.18

    system = (
        "Ты генератор боссов для пошагового dungeon crawler. "
        "Боссы должны быть эпичными и иметь несколько фаз с нарастающей угрозой. "
        "Отвечай ТОЛЬКО валидным JSON без пояснений."
    )
    ability_names = [ab.get("name","") for ab in player_abilities if ab]
    user = (
        f"Уровень: {level}. Сложность: {difficulty}. Очки команды: {player_score}.\n"
        f"Способности игроков: {', '.join(ability_names) or 'базовые'}.\n"
        f"Базовый HP босса: {clamp(int(200*scale*diff_mod['hp']),150,800)}.\n\n"
        f"Сгенерируй ОДНОГО БОССА по схеме:\n{BOSS_SCHEMA}\n\n"
        "Правила:\n"
        "- 3 фазы с threshold 1.0, 0.6, 0.3\n"
        "- Каждая фаза: 3 способности (damage+heal+buff или teleport)\n"
        "- Хотя бы одна способность в фазе с cooldown=0\n"
        "- on_enter фаз 2 и 3 должны быть разными типами\n"
        "ТОЛЬКО JSON:"
    )

    raw = call_ai([{"role":"system","content":system},{"role":"user","content":user}])
    parsed = parse_ai_json(raw) if raw else None

    if parsed and "name" in parsed and "phases" in parsed:
        parsed["id"] = f"boss_{level}_{random.randint(100,999)}"
        parsed["is_boss"] = True
        parsed["effects"] = []
        parsed["current_phase"] = 0
        parsed["hp"] = clamp(int(parsed.get("hp", 200) * scale * diff_mod["hp"]), 150, 800)
        parsed["max_hp"] = parsed["hp"]
        parsed["armor"] = clamp(int(parsed.get("armor", 8) * scale), 5, 50)
        parsed["damage"] = clamp(int(parsed.get("damage", 15) * scale * diff_mod["dmg"]), 5, 60)
        parsed["score_reward"] = clamp(int(parsed.get("score_reward", 800) * scale), 500, 3000)
        # Set abilities from phase 1
        if parsed["phases"]:
            first_phase = parsed["phases"][0]
            parsed["abilities"] = first_phase.get("abilities", [])
            for ab in parsed["abilities"]:
                ab.setdefault("_cd", 0)
                ab.setdefault("cooldown", 0)
                ab.setdefault("status_effect", None)
                ab.setdefault("aoe", False)
                ab.setdefault("range", 1)
                ab.setdefault("value", 0)
                ab.setdefault("particles", {"type":"emoji","value":"💫"})
                ab["range"] = clamp(int(ab.get("range",1)), 1, 4)
                if ab.get("effect") == "damage":
                    ab["value"] = clamp(int(ab.get("value",10) * scale * diff_mod["dmg"]), 1, 60)
                elif ab.get("effect") == "heal":
                    ab["value"] = clamp(int(ab.get("value",10) * scale), 1, 60)
            if not any(ab.get("cooldown",0)==0 for ab in parsed["abilities"]):
                parsed["abilities"][0]["cooldown"] = 0
        return parsed

    print("[AI] boss fallback → default template")
    return _default_boss(level, diff_mod)


def generate_enemies_for_room(
    level: int,
    difficulty: str,
    player_abilities: list,
    player_score: int,
    enemy_count: int,
) -> list:
    """
    Генерирует список врагов для комнаты.
    Часть — через AI, часть — fallback-шаблоны.
    """
    from game.config import DIFFICULTY, BOSS_EVERY_N_LEVELS
    diff_mod = DIFFICULTY.get(difficulty, DIFFICULTY["normal"])
    boss_level = level >= BOSS_EVERY_N_LEVELS and level % BOSS_EVERY_N_LEVELS == 0

    ability_names = [ab.get("name", "") for ab in player_abilities if ab]
    ability_desc  = ", ".join(ability_names) if ability_names else "базовые атаки"

    system = (
        "Ты генератор врагов для пошагового dungeon crawler. "
        "Враги должны быть интересны стратегически: "
        "например, иметь слабость к стихиям игрока или нейтрализовывать их силы. "
        "Отвечай ТОЛЬКО валидным JSON без пояснений."
    )

    user = (
        f"Уровень подземелья: {level}. Сложность: {difficulty}.\n"
        f"Способности игроков: {ability_desc}.\n"
        f"Очки команды: {player_score}.\n\n"
        f"Сгенерируй ОДНОГО врага по схеме:\n{ENEMY_SCHEMA}\n\n"
        "Базовые HP: 30–120. Броня: 0–30. Урон: 8–35.\n"
        "Сопротивления суммарно не более 1.5.\n"
        "ТОЛЬКО JSON:"
    )

    enemies = []
    ai_generated = 0

    if boss_level:
        boss = generate_boss_for_room(level, difficulty, player_abilities, player_score)
        enemies.append(boss)
        enemy_count = max(0, enemy_count - 1)

    for i in range(enemy_count):
        if AI_API_KEY and ai_generated < min(2, enemy_count):
            raw = call_ai([
                {"role": "system", "content": system},
                {"role": "user",   "content": user},
            ])
            parsed = parse_ai_json(raw) if raw else None
            if parsed and "name" in parsed:
                parsed["id"] = f"enemy_{level}_{i}_{random.randint(100,999)}"
                enemy = _scale_enemy(parsed, level, diff_mod)
                enemies.append(enemy)
                ai_generated += 1
                continue

        # Fallback
        enemies.append(_default_enemy(level, diff_mod))

    return enemies
