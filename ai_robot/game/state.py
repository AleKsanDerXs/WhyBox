"""
Состояние игровой сессии: игроки, фазы, комнаты, очки.
"""

import random
import copy
from game.config import (
    GRID_COLS, GRID_ROWS, MAX_ABILITIES,
    ACTIONS_PER_TURN, BASE_PLAYER_HP, BASE_PLAYER_ARMOR,
    SCORE_PER_ENEMY_KILL, SCORE_ROOM_CLEAR, SCORE_BONUS_ACTIONS,
    DIFFICULTY,
)
from game.generators import generate_enemies_for_room
from game.combat import resolve_ability, enemy_ai_action


# ─────────────────────────────────────────────────────────
#  PLAYER
# ─────────────────────────────────────────────────────────

class Player:
    def __init__(self, sid: str, name: str, player_id: int):
        self.sid       = sid
        self.name      = name
        self.player_id = player_id           # 1 или 2
        self.hp        = BASE_PLAYER_HP
        self.max_hp    = BASE_PLAYER_HP
        self.armor     = BASE_PLAYER_ARMOR
        self.abilities: list = [None] * MAX_ABILITIES
        self.resistances = {e: 0.0 for e in ("fire","ice","lightning","physical","poison")}
        self.effects: list = []
        self.ability_cooldowns: dict = {}

        # Стартовая позиция
        if player_id == 1:
            self.pos = {"x": 1, "y": 3}
        else:
            self.pos = {"x": 1, "y": 4}

    @property
    def id(self):
        return f"player{self.player_id}"

    def to_dict(self):
        return {
            "id":          self.id,
            "name":        self.name,
            "player_id":   self.player_id,
            "hp":          self.hp,
            "max_hp":      self.max_hp,
            "armor":       self.armor,
            "abilities":   self.abilities,
            "pos":         self.pos,
            "resistances": self.resistances,
            "effects":     self.effects,
            "ability_cooldowns": self.ability_cooldowns,
        }


# ─────────────────────────────────────────────────────────
#  GAME SESSION
# ─────────────────────────────────────────────────────────

class GameSession:
    def __init__(self, room_id: str, player1: Player, player2: Player, difficulty: str = "normal"):
        self.room_id    = room_id
        self.player1    = player1
        self.player2    = player2
        self.difficulty = difficulty

        self.phase: str       = "waiting"     # waiting | ability_selection | player1_turn | player2_turn | npc_turn
        self.actions_left: int = ACTIONS_PER_TURN
        self.current_level: int = 1
        self.current_round: int = 1

        self.scores = {1: 0, 2: 0}
        self.ability_selection_done = {1: False, 2: False}

        self.current_room: dict = {}    # {"enemies": [...], "layout": [...]}
        self.leftover_actions: int = 0  # для бонусных очков
        self.summons: list = []

    # ── helpers ──

    def get_player_by_sid(self, sid: str) -> Player | None:
        if self.player1.sid == sid:
            return self.player1
        if self.player2.sid == sid:
            return self.player2
        return None

    def get_total_score(self) -> int:
        return self.scores[1] + self.scores[2]

    def get_ability_budget(self) -> int:
        from game.generators import calc_ability_budget
        return calc_ability_budget(self.current_level, self.get_total_score())

    def get_all_player_abilities(self) -> list:
        out = []
        for p in (self.player1, self.player2):
            out += [ab for ab in p.abilities if ab]
        return out

    def _build_game_state(self) -> dict:
        """Формирует словарь состояния для combat-модуля."""
        return {
            "players": {
                "player1": self.player1.__dict__ | {"id": "player1", "hp": self.player1.hp,
                                                     "pos": self.player1.pos,
                                                     "armor": self.player1.armor,
                                                     "resistances": self.player1.resistances},
                "player2": self.player2.__dict__ | {"id": "player2", "hp": self.player2.hp,
                                                     "pos": self.player2.pos,
                                                     "armor": self.player2.armor,
                                                     "resistances": self.player2.resistances},
            },
            "enemies": self.current_room.get("enemies", []),
            "summons": self.summons,
        }

    # ── room generation ──

    def generate_next_room(self) -> dict:
        diff_mod = DIFFICULTY.get(self.difficulty, DIFFICULTY["normal"])
        base_count = 2 + (self.current_level // 2)
        enemy_count = max(1, base_count + diff_mod["count_mod"])

        enemies = generate_enemies_for_room(
            level=self.current_level,
            difficulty=self.difficulty,
            player_abilities=self.get_all_player_abilities(),
            player_score=self.get_total_score(),
            enemy_count=enemy_count,
        )

        # Размещаем врагов в правой части сетки
        positions = self._gen_enemy_positions(len(enemies))
        for i, e in enumerate(enemies):
            e["pos"] = positions[i]

        # Сбрасываем HP игроков к начальным позициям
        self.player1.pos = {"x": 1, "y": 2}
        self.player2.pos = {"x": 1, "y": 5}

        self.summons = []
        self.current_room = {"enemies": enemies}
        self.leftover_actions = 0
        return self.get_state()

    def _gen_enemy_positions(self, count: int) -> list:
        """Случайные позиции в правой трети сетки."""
        used = set()
        positions = []
        attempts  = 0
        while len(positions) < count and attempts < 200:
            x = random.randint(GRID_COLS - 4, GRID_COLS - 1)
            y = random.randint(1, GRID_ROWS - 2)
            key = (x, y)
            if key not in used:
                used.add(key)
                positions.append({"x": x, "y": y})
            attempts += 1
        return positions

    # ── ability application ──

    def apply_ability(self, player: Player, ability: dict, target_pos: dict) -> dict:
        """Применяет способность игрока. Возвращает результаты."""
        state = self._build_game_state()

        # Проверяем дальность (от позиции игрока до target_pos)
        from game.combat import manhattan
        dist = manhattan(player.pos, target_pos)
        if dist > ability.get("range", 1) and not ability.get("aoe", False):
            return {"error": "Цель вне дальности"}

        results = resolve_ability(ability, player.to_dict(), target_pos, state)

        # Обновляем HP врагов (resolve_ability мутирует state["enemies"])
        for e_state in state["enemies"]:
            for e in self.current_room["enemies"]:
                if e["id"] == e_state["id"]:
                    e["hp"] = e_state["hp"]

        # Синхронизируем призывы если способность — summon
        for r in results:
            if r.get("effect") == "summon":
                self.summons = state.get("summons", self.summons)
                break

        # Обновляем HP и эффекты игроков (для heal/buff-способностей)
        for p_state in state["players"].values():
            if p_state.get("id") == "player1":
                self.player1.hp = p_state["hp"]
                self.player1.effects = p_state.get("effects", self.player1.effects)
            elif p_state.get("id") == "player2":
                self.player2.hp = p_state["hp"]
                self.player2.effects = p_state.get("effects", self.player2.effects)

        # Sync player position for teleport
        for r in results:
            if r.get("effect") == "teleport" and "to_pos" in r and not r.get("error"):
                player.pos = r["to_pos"]
                break

        # Очки за убийства
        for r in results:
            if r.get("hp_left", 1) <= 0 and r.get("effect") == "damage":
                for e in self.current_room["enemies"]:
                    if e["id"] == r["target_id"]:
                        reward = e.get("score_reward", SCORE_PER_ENEMY_KILL)
                        self.scores[player.player_id] += reward

        return {"hits": results}

    # ── NPC turn ──

    def execute_enemy_ai(self, enemy: dict) -> dict | None:
        state = self._build_game_state()
        action = enemy_ai_action(enemy, state)
        if not action:
            return None
        # Синхронизируем HP и эффекты игроков
        for p_state in state["players"].values():
            if p_state["id"] == "player1":
                self.player1.hp = p_state["hp"]
                self.player1.effects = p_state.get("effects", self.player1.effects)
            elif p_state["id"] == "player2":
                self.player2.hp = p_state["hp"]
                self.player2.effects = p_state.get("effects", self.player2.effects)
        return action

    def execute_summon_ai(self, summon: dict) -> dict | None:
        from game.combat import summon_ai_action
        state = self._build_game_state()
        action = summon_ai_action(summon, state)
        if not action:
            return None
        # Синхронизируем HP врагов обратно
        for e_state in state["enemies"]:
            for e in self.current_room["enemies"]:
                if e["id"] == e_state["id"]:
                    e["hp"] = e_state["hp"]
        return action

    def check_boss_phase_transitions(self) -> list[dict]:
        """Check all bosses for phase transitions. Returns list of transition events."""
        import random as _rand
        from game.effects import apply_effect
        events = []

        for enemy in self.current_room.get("enemies", []):
            if not enemy.get("is_boss") or enemy.get("hp", 0) <= 0:
                continue
            phases = enemy.get("phases", [])
            current_idx = enemy.get("current_phase", 0)
            next_idx = current_idx + 1

            while next_idx < len(phases):
                next_phase = phases[next_idx]
                ratio = enemy["hp"] / max(1, enemy.get("max_hp", 1))
                if ratio > next_phase.get("threshold", 0):
                    break

                # Advance phase
                enemy["current_phase"] = next_idx
                new_abs = next_phase.get("abilities", [])
                if new_abs:
                    enemy["abilities"] = new_abs
                    for ab in enemy["abilities"]:
                        ab.setdefault("_cd", 0)
                        ab.setdefault("cooldown", 0)
                    if not any(ab.get("cooldown", 0) == 0 for ab in enemy["abilities"]):
                        enemy["abilities"][0]["cooldown"] = 0

                spawned = []
                on_enter = next_phase.get("on_enter")
                if on_enter:
                    oe_type = on_enter.get("type")
                    if oe_type == "summon":
                        from game.combat import _find_free_pos_near
                        state_snap = self._build_game_state()
                        for tmpl in on_enter.get("summons", [])[:4]:
                            pos = _find_free_pos_near(enemy["pos"], state_snap)
                            if not pos:
                                continue
                            # Boss minions are enemies (fight against players)
                            minion = {
                                "id":          f"minion_{_rand.randint(10000,99999)}",
                                "name":        tmpl.get("name", "Миньон"),
                                "emoji":       tmpl.get("emoji", "👾"),
                                "hp":          max(1, int(tmpl.get("hp", 20))),
                                "max_hp":      max(1, int(tmpl.get("hp", 20))),
                                "armor":       max(0, int(tmpl.get("armor", 0))),
                                "damage":      max(1, int(tmpl.get("damage", 8))),
                                "damage_type": tmpl.get("damage_type", "physical"),
                                "pos":         pos,
                                "effects":     [],
                                "resistances": {},
                                "abilities":   [],
                                "score_reward": tmpl.get("score_reward", 50),
                            }
                            self.current_room["enemies"].append(minion)
                            spawned.append(minion)
                            state_snap = self._build_game_state()
                    elif oe_type == "buff":
                        se = on_enter.get("status_effect")
                        if se:
                            apply_effect(se, enemy)
                    elif oe_type == "aoe_damage":
                        from game.combat import calc_damage
                        val = on_enter.get("value", 15)
                        for p in (self.player1, self.player2):
                            if p.hp > 0:
                                fake_ab = {"value": val, "damage_type": "physical", "effect": "damage"}
                                dmg = calc_damage(fake_ab, p.__dict__ | {"id": p.id}, enemy)
                                p.hp = max(0, p.hp - dmg)

                events.append({
                    "boss_id":       enemy["id"],
                    "boss_name":     enemy["name"],
                    "boss_emoji":    enemy.get("emoji", "👾"),
                    "boss_pos":      dict(enemy.get("pos", {"x":0,"y":0})),
                    "new_phase":     next_idx,
                    "phase_name":    next_phase.get("name", f"Фаза {next_idx + 1}"),
                    "on_enter_type": on_enter.get("type") if on_enter else None,
                    "spawned":       spawned,
                })
                next_idx += 1

        return events

    # ── win/lose checks ──

    def check_room_clear(self) -> bool:
        return all(e["hp"] <= 0 for e in self.current_room.get("enemies", []))

    def check_player_death(self) -> bool:
        return self.player1.hp <= 0 or self.player2.hp <= 0

    def calc_room_score(self) -> int:
        score = SCORE_ROOM_CLEAR
        score += self.leftover_actions * SCORE_BONUS_ACTIONS
        return score

    # ── serialization ──

    def get_state(self) -> dict:
        return {
            "room_id":       self.room_id,
            "phase":         self.phase,
            "actions_left":  self.actions_left,
            "current_level": self.current_level,
            "current_round": self.current_round,
            "scores":        self.scores,
            "total_score":   self.get_total_score(),
            "win_score":     10000,
            "player1":       self.player1.to_dict(),
            "player2":       self.player2.to_dict(),
            "enemies":       self.current_room.get("enemies", []),
            "summons":       self.summons,
            "grid":          {"cols": GRID_COLS, "rows": GRID_ROWS},
        }
