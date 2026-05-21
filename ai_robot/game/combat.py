"""
Модуль боёвки — расчёт урона, применение способностей, движение и AI врагов.
"""

import random
from game.config import GRID_COLS, GRID_ROWS
from game.effects import (
    apply_effect, get_damage_bonus, get_armor_modifier, tick_effects
)


def manhattan(pos1: dict, pos2: dict) -> int:
    return abs(pos1["x"] - pos2["x"]) + abs(pos1["y"] - pos2["y"])


def get_cells_in_range(origin: dict, ability_range: int, aoe: bool) -> list[dict]:
    cells = []
    if aoe:
        for dx in range(-ability_range, ability_range + 1):
            for dy in range(-ability_range, ability_range + 1):
                if abs(dx) + abs(dy) <= ability_range:
                    nx, ny = origin["x"] + dx, origin["y"] + dy
                    if 0 <= nx < GRID_COLS and 0 <= ny < GRID_ROWS:
                        cells.append({"x": nx, "y": ny})
    else:
        cells.append(origin.copy())
    return cells


def calc_damage(ability: dict, target: dict, attacker: dict = None) -> int:
    base  = int(ability.get("value", 0))
    if attacker:
        base = max(0, base + get_damage_bonus(attacker))
    dtype  = ability.get("damage_type", "physical")
    resist = target.get("resistances", {}).get(dtype, 0.0)
    after_resist = base * (1.0 - resist)
    armor = max(0, target.get("armor", 0) + get_armor_modifier(target))
    if dtype == "physical":
        after_armor = max(1, after_resist - armor * 0.5)
    else:
        after_armor = max(1, after_resist - armor * 0.2)
    spread = random.uniform(0.85, 1.15)
    return max(1, int(after_armor * spread))


def apply_ability_to_target(ability: dict, attacker: dict, target: dict) -> dict:
    effect = ability.get("effect", "damage")
    value  = int(ability.get("value", 0))
    result = {
        "target_id":  target.get("id", "?"),
        "target_pos": target.get("pos"),
        "effect":     effect,
    }

    if effect == "damage":
        dmg = calc_damage(ability, target, attacker)
        target["hp"] = max(0, target["hp"] - dmg)
        result["damage"]  = dmg
        result["hp_left"] = target["hp"]
    elif effect == "heal":
        max_hp = target.get("max_hp", target["hp"] + value)
        heal   = min(value, max(0, max_hp - target["hp"]))
        target["hp"] = min(max_hp, target["hp"] + value)
        result["healed"]  = heal
        result["hp_left"] = target["hp"]
    elif effect == "buff":
        result["buffed"]  = True
        result["hp_left"] = target["hp"]

    # Применяем статусный эффект, если есть
    status_eff = ability.get("status_effect")
    if status_eff and isinstance(status_eff, dict) and status_eff.get("type"):
        apply_effect(status_eff, target)
        result["status_applied"] = {
            "name":     status_eff.get("name"),
            "emoji":    status_eff.get("emoji", "✨"),
            "type":     status_eff.get("type"),
            "value":    status_eff.get("value"),
            "duration": status_eff.get("duration"),
        }

    return result


def resolve_ability(ability: dict, attacker: dict, target_pos: dict, game_state: dict) -> list[dict]:
    effect   = ability.get("effect", "damage")
    aoe      = ability.get("aoe", False)
    rng      = int(ability.get("range", 1))
    ricochet = ability.get("ricochet", False)

    # heal и buff — действуют на игроков; damage — на врагов
    if effect in ("heal", "buff"):
        candidates = list(game_state["players"].values())
    else:
        candidates = [e for e in game_state["enemies"] if e["hp"] > 0]

    affected_cells = get_cells_in_range(target_pos, rng if aoe else 0, aoe)
    hit_ids = set()
    results = []

    if not aoe:
        for c in candidates:
            if c.get("pos") == target_pos:
                # Запрещаем self-damage, но разрешаем self-heal/buff
                if effect == "damage" and c.get("id") == attacker.get("id", ""):
                    continue
                r = apply_ability_to_target(ability, attacker, c)
                results.append(r)
                hit_ids.add(c["id"])
                break
    else:
        for cell in affected_cells:
            for c in candidates:
                if c.get("pos") == cell and c["id"] not in hit_ids:
                    if effect == "damage" and c.get("id") == attacker.get("id", ""):
                        continue
                    r = apply_ability_to_target(ability, attacker, c)
                    results.append(r)
                    hit_ids.add(c["id"])

    if ricochet and effect == "damage":
        remaining = [c for c in candidates if c["id"] not in hit_ids and c["hp"] > 0]
        if remaining:
            extra = min(remaining, key=lambda e: manhattan(target_pos, e["pos"]))
            r = apply_ability_to_target(ability, attacker, extra)
            r["ricochet"] = True
            results.append(r)

    elif effect == "teleport":
        occ = _occupied_positions(game_state)
        # Remove attacker's own position from occ (they're leaving)
        attacker_pos_key = (attacker.get("pos", {}).get("x"), attacker.get("pos", {}).get("y"))
        occ.discard(attacker_pos_key)

        tp = (target_pos["x"], target_pos["y"])
        if tp not in occ and 0 <= tp[0] < GRID_COLS and 0 <= tp[1] < GRID_ROWS:
            new_pos = {"x": tp[0], "y": tp[1]}
        else:
            new_pos = _find_free_pos_near(target_pos, game_state)

        if not new_pos:
            return [{"effect": "teleport", "error": "Нет свободного места"}]

        old_pos = dict(attacker.get("pos", {"x": 0, "y": 0}))
        attacker["pos"] = new_pos  # mutates the dict (for enemies this propagates; for players, apply_ability syncs back)

        damage_hits = []
        if int(ability.get("value", 0)) > 0:
            for c in [e for e in game_state["enemies"] if e.get("hp", 0) > 0]:
                if c.get("pos") == new_pos:
                    dmg = calc_damage(ability, c, attacker)
                    c["hp"] = max(0, c["hp"] - dmg)
                    damage_hits.append({"target_id": c["id"], "target_pos": new_pos, "damage": dmg, "hp_left": c["hp"]})

        return [{"effect": "teleport", "from_pos": old_pos, "to_pos": new_pos, "damage_hits": damage_hits}]

    elif effect == "summon":
        occ = _occupied_positions(game_state)
        spawned = []
        extra_occ = set()
        for tmpl in ability.get("summons", [])[:3]:
            # Попытка разместить на target_pos или рядом
            pos = None
            tp = target_pos
            if tp and (tp["x"], tp["y"]) not in occ and (tp["x"], tp["y"]) not in extra_occ \
               and 0 <= tp["x"] < GRID_COLS and 0 <= tp["y"] < GRID_ROWS:
                pos = {"x": tp["x"], "y": tp["y"]}
            else:
                pos = _find_free_pos_near(target_pos, game_state, extra_occ)
            if pos is None:
                continue
            summon = {
                "id":          f"summon_{random.randint(10000, 99999)}",
                "name":        tmpl.get("name", "Призыв"),
                "emoji":       tmpl.get("emoji", "👤"),
                "hp":          int(tmpl.get("hp", 20)),
                "max_hp":      int(tmpl.get("hp", 20)),
                "armor":       int(tmpl.get("armor", 0)),
                "damage":      int(tmpl.get("damage", 5)),
                "damage_type": tmpl.get("damage_type", "physical"),
                "lifetime":    tmpl.get("lifetime", None),
                "owner_id":    attacker.get("id"),
                "pos":         pos,
                "effects":     [],
                "resistances": {},
            }
            game_state.setdefault("summons", []).append(summon)
            extra_occ.add((pos["x"], pos["y"]))
            occ.add((pos["x"], pos["y"]))
            spawned.append(summon)
        return [{"effect": "summon", "spawned": spawned}]

    return results


# ─────────────────────────────────────────────────────────
#  NPC MOVEMENT
# ─────────────────────────────────────────────────────────

def _occupied_positions(game_state: dict) -> set:
    occ = set()
    for p in game_state["players"].values():
        if p.get("hp", 0) > 0:
            pos = p.get("pos")
            if pos:
                occ.add((pos["x"], pos["y"]))
    for e in game_state["enemies"]:
        if e.get("hp", 0) > 0:
            pos = e.get("pos")
            if pos:
                occ.add((pos["x"], pos["y"]))
    for s in game_state.get("summons", []):
        if s.get("hp", 0) > 0:
            pos = s.get("pos")
            if pos:
                occ.add((pos["x"], pos["y"]))
    return occ


def _find_free_pos_near(center: dict, game_state: dict, extra_occ: set = None) -> dict | None:
    occ = _occupied_positions(game_state)
    if extra_occ:
        occ |= extra_occ
    for dx, dy in [(0,1),(1,0),(0,-1),(-1,0),(1,1),(-1,1),(1,-1),(-1,-1)]:
        nx, ny = center["x"]+dx, center["y"]+dy
        if 0 <= nx < GRID_COLS and 0 <= ny < GRID_ROWS and (nx,ny) not in occ:
            return {"x": nx, "y": ny}
    return None


def find_path_step(enemy: dict, target_pos: dict, game_state: dict) -> dict | None:
    """
    BFS: находит первый шаг кратчайшего пути к клетке рядом с target_pos.
    Огибает всех союзников и игроков — не тупикуется в цепочках.
    """
    from collections import deque

    start = (enemy["pos"]["x"], enemy["pos"]["y"])
    goal  = (target_pos["x"],   target_pos["y"])

    if manhattan(enemy["pos"], target_pos) <= 1:
        return None  # уже рядом, незачем двигаться

    occ = _occupied_positions(game_state)
    occ.discard(start)  # враг не блокирует сам себя

    queue   = deque([(start, None)])  # (pos, first_step)
    visited = {start}

    while queue:
        pos, first_step = queue.popleft()
        for dx, dy in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
            nx, ny = pos[0] + dx, pos[1] + dy
            npos   = (nx, ny)

            if not (0 <= nx < GRID_COLS and 0 <= ny < GRID_ROWS):
                continue
            if npos in visited:
                continue

            this_first = npos if first_step is None else first_step

            # Клетка занята — нельзя шагать сюда
            if npos in occ:
                continue

            # Достигли клетки рядом с целью
            if manhattan({"x": nx, "y": ny}, target_pos) <= 1:
                return {"x": this_first[0], "y": this_first[1]}

            visited.add(npos)
            queue.append((npos, this_first))

    return None


# ─────────────────────────────────────────────────────────
#  NPC AI
# ─────────────────────────────────────────────────────────

def enemy_ai_action(enemy: dict, game_state: dict) -> dict | None:
    """
    Умная логика врага (приоритеты):
    1. Лечит себя при HP < 35%.
    2. Лечит наиболее раненого союзника (HP < 55%).
    3. Применяет бафф на себя (если ещё не активен).
    4. Атакует ближайшего игрока способностью.
    5. Базовый удар в ближнем бою.
    6. Движение к игроку по BFS (обходит союзников).
    """
    players = [p for p in game_state["players"].values() if p.get("hp", 0) > 0]
    if not players:
        return None

    allies  = [e for e in game_state["enemies"]
               if e.get("hp", 0) > 0 and e["id"] != enemy["id"]]
    nearest = min(players, key=lambda p: manhattan(enemy["pos"], p["pos"]))
    dist    = manhattan(enemy["pos"], nearest["pos"])

    abilities = list(enemy.get("abilities", []))
    max_hp    = max(1, enemy.get("max_hp", enemy["hp"]))
    hp_ratio  = enemy["hp"] / max_hp

    # ── 1. Лечение себя при критическом HP ──
    if hp_ratio < 0.35:
        for ab in abilities:
            if ab.get("effect") != "heal":
                continue
            if ab.get("_cd", 0) > 0:
                continue
            value  = int(ab.get("value", 0))
            room   = max_hp - enemy["hp"]
            if room <= 0:
                continue
            healed = min(value, room)
            enemy["hp"] = min(max_hp, enemy["hp"] + value)
            se = ab.get("status_effect")
            if se:
                apply_effect(se, enemy)
            ab["_cd"] = ab.get("cooldown", 0)
            return {
                "type": "heal", "enemy_id": enemy["id"],
                "enemy_name": enemy["name"], "enemy_pos": enemy["pos"],
                "enemy_emoji": enemy.get("emoji", "👾"),
                "target_id": enemy["id"], "target_pos": dict(enemy["pos"]),
                "ability_name": ab.get("name", "Лечение"),
                "ability": ab, "healed": healed, "hp_left": enemy["hp"],
            }

    # ── 2. Лечение наиболее раненого союзника ──
    if allies:
        hurt = [a for a in allies
                if a["hp"] < a.get("max_hp", a["hp"]) * 0.55]
        if hurt:
            most_hurt = min(hurt,
                key=lambda a: a["hp"] / max(1, a.get("max_hp", a["hp"])))
            for ab in abilities:
                if ab.get("effect") != "heal":
                    continue
                if ab.get("_cd", 0) > 0:
                    continue
                ab_range = int(ab.get("range", 1))
                if manhattan(enemy["pos"], most_hurt["pos"]) > ab_range:
                    continue
                value    = int(ab.get("value", 0))
                ally_max = max(most_hurt["hp"], most_hurt.get("max_hp", most_hurt["hp"] + value))
                healed   = min(value, max(0, ally_max - most_hurt["hp"]))
                if healed <= 0:
                    continue
                most_hurt["hp"] = min(ally_max, most_hurt["hp"] + value)
                se = ab.get("status_effect")
                if se:
                    apply_effect(se, most_hurt)
                ab["_cd"] = ab.get("cooldown", 0)
                return {
                    "type": "heal", "enemy_id": enemy["id"],
                    "enemy_name": enemy["name"], "enemy_pos": enemy["pos"],
                    "enemy_emoji": enemy.get("emoji", "👾"),
                    "target_id": most_hurt["id"], "target_pos": dict(most_hurt["pos"]),
                    "ability_name": ab.get("name", "Лечение"),
                    "ability": ab, "healed": healed, "hp_left": most_hurt["hp"],
                }

    # ── 3. Бафф себя если нужный эффект ещё не активен ──
    existing_effect_types = {e.get("type") for e in enemy.get("effects", [])}
    for ab in abilities:
        if ab.get("effect") != "buff":
            continue
        if ab.get("_cd", 0) > 0:
            continue
        se = ab.get("status_effect")
        if not se or se.get("type") in existing_effect_types:
            continue
        apply_effect(se, enemy)
        ab["_cd"] = ab.get("cooldown", 0)
        return {
            "type": "buff", "enemy_id": enemy["id"],
            "enemy_name": enemy["name"], "enemy_pos": enemy["pos"],
            "enemy_emoji": enemy.get("emoji", "👾"),
            "target_id": enemy["id"], "target_pos": dict(enemy["pos"]),
            "ability_name": ab.get("name", "Бафф"), "ability": ab,
        }

    # ── 3.5. Телепорт — если враг далеко от игрока ──
    if dist > 2:
        for ab in abilities:
            if ab.get("effect") != "teleport" or ab.get("_cd", 0) > 0:
                continue
            free = _find_free_pos_near(nearest["pos"], game_state)
            if not free:
                continue
            old_pos = dict(enemy["pos"])
            enemy["pos"] = free
            ab["_cd"] = ab.get("cooldown", 0)
            return {
                "type": "teleport",
                "enemy_id": enemy["id"],
                "enemy_name": enemy["name"],
                "enemy_pos": dict(enemy["pos"]),
                "enemy_emoji": enemy.get("emoji", "👾"),
                "from_pos": old_pos,
                "to_pos": free,
                "ability_name": ab.get("name", "Телепорт"),
                "ability": ab,
            }

    # ── 4. Атака способностью ──
    damage_abs = [ab for ab in abilities if ab.get("effect") == "damage"]
    random.shuffle(damage_abs)
    for ab in damage_abs:
        if ab.get("_cd", 0) > 0:
            continue
        ab_range = int(ab.get("range", 1))
        if dist > ab_range:
            continue
        dmg = calc_damage(ab, nearest, enemy)
        nearest["hp"] = max(0, nearest["hp"] - dmg)
        status_applied = None
        se = ab.get("status_effect")
        if se and nearest["hp"] > 0:
            apply_effect(se, nearest)
            status_applied = se
        ab["_cd"] = ab.get("cooldown", 0)
        return {
            "type": "attack", "enemy_id": enemy["id"],
            "enemy_name": enemy["name"], "enemy_pos": enemy["pos"],
            "enemy_emoji": enemy.get("emoji", "👾"),
            "target_id": nearest["id"], "target_pos": nearest["pos"],
            "ability_name": ab.get("name", "Атака"), "ability": ab,
            "hit": True, "damage": dmg, "hp_left": nearest["hp"],
            "status_applied": status_applied,
        }

    # ── 5. Базовая ближняя атака ──
    if dist <= 1:
        base_ab = {"value": enemy["damage"], "damage_type": enemy["damage_type"],
                   "effect": "damage"}
        dmg = calc_damage(base_ab, nearest, enemy)
        nearest["hp"] = max(0, nearest["hp"] - dmg)
        return {
            "type": "attack", "enemy_id": enemy["id"],
            "enemy_name": enemy["name"], "enemy_pos": enemy["pos"],
            "enemy_emoji": enemy.get("emoji", "👾"),
            "target_id": nearest["id"], "target_pos": nearest["pos"],
            "ability_name": "Удар", "ability": base_ab,
            "hit": True, "damage": dmg, "hp_left": nearest["hp"],
        }

    # ── 6. Движение по BFS (огибает союзников) ──
    new_pos = find_path_step(enemy, nearest["pos"], game_state)
    if new_pos:
        old_pos = dict(enemy["pos"])
        enemy["pos"] = new_pos
        return {
            "type": "move", "enemy_id": enemy["id"],
            "enemy_name": enemy["name"], "enemy_emoji": enemy.get("emoji", "👾"),
            "from_pos": old_pos, "to_pos": new_pos,
        }

    return None


def summon_ai_action(summon: dict, game_state: dict) -> dict | None:
    enemies = [e for e in game_state["enemies"] if e["hp"] > 0]
    if not enemies:
        return None
    nearest = min(enemies, key=lambda e: manhattan(summon["pos"], e["pos"]))
    dist = manhattan(summon["pos"], nearest["pos"])
    if dist <= 1:
        base_ab = {"value": summon["damage"], "damage_type": summon["damage_type"], "effect": "damage"}
        dmg = calc_damage(base_ab, nearest, summon)
        nearest["hp"] = max(0, nearest["hp"] - dmg)
        return {
            "type":         "summon_attack",
            "summon_id":    summon["id"], "summon_name": summon["name"],
            "summon_emoji": summon.get("emoji", "👤"), "summon_pos": dict(summon["pos"]),
            "target_id":    nearest["id"], "target_pos": nearest["pos"],
            "ability_name": "Удар", "ability": base_ab,
            "hit": True, "damage": dmg, "hp_left": nearest["hp"],
        }
    new_pos = find_path_step(summon, nearest["pos"], game_state)
    if new_pos:
        old_pos = dict(summon["pos"])
        summon["pos"] = new_pos
        return {
            "type":         "summon_move",
            "summon_id":    summon["id"], "summon_name": summon["name"],
            "summon_emoji": summon.get("emoji", "👤"),
            "from_pos": old_pos, "to_pos": new_pos,
        }
    return None
