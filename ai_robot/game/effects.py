"""
Временные модификаторы (статусные эффекты).
Работают на игроков и врагов. Тикают в начале хода сущности.
"""

# Метаданные типов эффектов (для UI и валидации)
EFFECT_META = {
    "dot":          {"label": "Урон за ход",    "color": "#f44336"},
    "hot":          {"label": "Лечение за ход", "color": "#4caf50"},
    "speed_boost":  {"label": "Ускорение",      "color": "#ffeb3b"},
    "slow":         {"label": "Замедление",     "color": "#90a4ae"},
    "damage_boost": {"label": "Усиление",       "color": "#ff9800"},
    "weakness":     {"label": "Слабость",       "color": "#7e57c2"},
    "armor_boost":  {"label": "Защита",         "color": "#42a5f5"},
    "armor_reduce": {"label": "Пробитие брони", "color": "#8d6e63"},
}

VALID_EFFECT_TYPES = set(EFFECT_META.keys())

# Стоимость эффектов для бюджета способностей
EFFECT_COST_MAP = {
    "dot":          1.5,
    "hot":          2.0,
    "speed_boost":  10.0,
    "slow":         8.0,
    "damage_boost": 1.2,
    "weakness":     1.0,
    "armor_boost":  0.8,
    "armor_reduce": 0.8,
}


def tick_effects(entity: dict) -> list[dict]:
    """
    Тикает все эффекты на сущности (уменьшает duration, применяет DOT/HOT).
    Модифицирует entity["hp"] и entity["effects"] на месте.
    Возвращает список результатов каждого тика.
    """
    effects = entity.get("effects", [])
    results = []
    surviving = []

    for eff in effects:
        eff_type = eff.get("type", "")
        value = int(eff.get("value", 0))
        tick = {
            "effect_id":    eff.get("id"),
            "effect_name":  eff.get("name", "Эффект"),
            "effect_emoji": eff.get("emoji", "✨"),
            "effect_type":  eff_type,
            "entity_id":    entity.get("id"),
        }

        if eff_type == "dot":
            dmg = max(1, value)
            entity["hp"] = max(0, entity["hp"] - dmg)
            tick["damage"] = dmg
            tick["hp_left"] = entity["hp"]

        elif eff_type == "hot":
            max_hp = entity.get("max_hp", entity["hp"] + value)
            heal = min(value, max(0, max_hp - entity["hp"]))
            entity["hp"] = min(max_hp, entity["hp"] + value)
            tick["healed"] = heal
            tick["hp_left"] = entity["hp"]

        eff["duration"] -= 1
        tick["duration_left"] = eff["duration"]
        results.append(tick)

        if eff["duration"] > 0:
            surviving.append(eff)

    entity["effects"] = surviving
    return results


def apply_effect(effect_def: dict, target: dict):
    """
    Накладывает статусный эффект на цель.
    Если такой ID уже есть — продлевает и усиливает (берём максимум).
    """
    if not effect_def or not effect_def.get("type"):
        return
    effects = target.setdefault("effects", [])
    eid = effect_def.get("id") or effect_def.get("type")
    existing = next((e for e in effects if e.get("id") == eid), None)
    if existing:
        existing["duration"] = max(existing["duration"], int(effect_def.get("duration", 1)))
        if int(effect_def.get("value", 0)) > int(existing.get("value", 0)):
            existing["value"] = effect_def["value"]
    else:
        eff = dict(effect_def)
        eff.setdefault("id", eid)
        effects.append(eff)


def get_speed_bonus(entity: dict) -> int:
    """Суммарный бонус к дальности движения от эффектов."""
    bonus = 0
    for e in entity.get("effects", []):
        if e.get("type") == "speed_boost":
            bonus += int(e.get("value", 0))
        elif e.get("type") == "slow":
            bonus -= int(e.get("value", 0))
    return bonus


def get_damage_bonus(entity: dict) -> int:
    """Бонус к урону от эффектов (может быть отрицательным при weakness)."""
    bonus = 0
    for e in entity.get("effects", []):
        if e.get("type") == "damage_boost":
            bonus += int(e.get("value", 0))
        elif e.get("type") == "weakness":
            bonus -= int(e.get("value", 0))
    return bonus


def get_armor_modifier(entity: dict) -> int:
    """Модификатор брони от эффектов (может быть отрицательным)."""
    mod = 0
    for e in entity.get("effects", []):
        if e.get("type") == "armor_boost":
            mod += int(e.get("value", 0))
        elif e.get("type") == "armor_reduce":
            mod -= int(e.get("value", 0))
    return mod


def validate_status_effect(se: dict) -> dict | None:
    """Проверяет и обрезает параметры статусного эффекта."""
    if not se or not isinstance(se, dict):
        return None
    se_type = se.get("type", "")
    if se_type not in VALID_EFFECT_TYPES:
        return None
    se["value"] = max(1, min(25, int(se.get("value", 1))))
    se["duration"] = max(1, min(5, int(se.get("duration", 1))))
    # Ограничения по типу
    if se_type == "speed_boost":
        se["value"] = min(se["value"], 2)
    elif se_type == "slow":
        se["value"] = min(se["value"], 1)
    se.setdefault("id", se_type)
    se.setdefault("name", EFFECT_META[se_type]["label"])
    se.setdefault("emoji", "✨")
    return se


def calc_effect_cost(se: dict) -> float:
    """Считает стоимость статусного эффекта для бюджета."""
    if not se:
        return 0.0
    se_type = se.get("type", "")
    val = int(se.get("value", 0))
    dur = int(se.get("duration", 1))
    rate = EFFECT_COST_MAP.get(se_type, 1.0)
    return val * dur * rate
