"""
Dungeon Game — Flask + SocketIO сервер.
"""

import os
import uuid
import threading

from flask import Flask, render_template, request
from flask_socketio import SocketIO, emit, join_room, leave_room

from game.state import GameSession, Player
from game.generators import generate_ability
from game.base_data import BASE_ABILITIES_POOL

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dungeon-dev-secret")
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

# ── storage ──
games: dict[str, GameSession]  = {}
waiting_rooms: dict[str, dict] = {}
sid_to_room: dict[str, str]    = {}   # sid → room_id (быстрый lookup)


# ─────────────────────────────────────────────────────────
#  ROUTES
# ─────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


# ─────────────────────────────────────────────────────────
#  SOCKET EVENTS — LOBBY
# ─────────────────────────────────────────────────────────

@socketio.on("create_room")
def on_create_room(data):
    room_id    = str(uuid.uuid4())[:6].upper()
    name       = data.get("name", "Игрок 1")[:20]
    difficulty = data.get("difficulty", "normal")

    waiting_rooms[room_id] = {
        "players":    [{"sid": request.sid, "name": name}],
        "difficulty": difficulty,
    }
    join_room(room_id)
    sid_to_room[request.sid] = room_id

    emit("room_created", {"room_id": room_id, "name": name})


@socketio.on("join_room_game")
def on_join_room(data):
    room_id = data.get("room_id", "").strip().upper()
    name    = data.get("name", "Игрок 2")[:20]

    if room_id not in waiting_rooms:
        emit("error", {"message": "Комната не найдена"})
        return
    room = waiting_rooms[room_id]
    if len(room["players"]) >= 2:
        emit("error", {"message": "Комната уже заполнена"})
        return

    room["players"].append({"sid": request.sid, "name": name})
    join_room(room_id)
    sid_to_room[request.sid] = room_id

    p1 = room["players"][0]
    p2 = room["players"][1]

    player1 = Player(p1["sid"], p1["name"], 1)
    player2 = Player(p2["sid"], p2["name"], 2)

    game = GameSession(room_id, player1, player2, room["difficulty"])
    games[room_id] = game
    del waiting_rooms[room_id]

    socketio.emit("game_starting", {"room_id": room_id}, to=room_id)
    _start_ability_selection(room_id)


# ─────────────────────────────────────────────────────────
#  SOCKET EVENTS — ABILITY SELECTION
# ─────────────────────────────────────────────────────────

def _start_ability_selection(room_id: str):
    game = games[room_id]
    game.phase = "ability_selection"
    game.ability_selection_done = {1: False, 2: False}

    socketio.emit("ability_selection_start", {
        "base_pool":  BASE_ABILITIES_POOL,
        "level":      game.current_level,
        "budget":     game.get_ability_budget(),
        "state":      game.get_state(),
    }, to=room_id)


@socketio.on("select_ability")
def on_select_ability(data):
    game, player = _get_game_and_player()
    if not game:
        return

    ability = data.get("ability")
    slot    = int(data.get("slot", 0))

    if 0 <= slot < 4:
        player.abilities[slot] = ability
    else:
        # Сдвиг: заменяем первую найденную пустую или самую старую
        for i in range(4):
            if player.abilities[i] is None:
                player.abilities[i] = ability
                break
        else:
            player.abilities = player.abilities[1:] + [ability]

    socketio.emit("ability_updated", {
        "player_id": player.player_id,
        "abilities": player.abilities,
    }, to=game.room_id)


@socketio.on("generate_ability_ai")
def on_generate_ability_ai(data):
    game, player = _get_game_and_player()
    if not game:
        return

    prompt = data.get("prompt", "")
    player_sid = request.sid
    emit("ability_generating", {})

    def _gen():
        ability = generate_ability(
            player_prompt=prompt,
            level=game.current_level,
            player_score=game.get_total_score(),
        )
        socketio.emit("ability_generated", {"ability": ability, "player_id": player.player_id},
                      to=player_sid)

    threading.Thread(target=_gen, daemon=True).start()


@socketio.on("player_ready")
def on_player_ready(_data):
    game, player = _get_game_and_player()
    if not game:
        return

    game.ability_selection_done[player.player_id] = True

    socketio.emit("player_ready_ack", {
        "player_id": player.player_id,
        "ready":     game.ability_selection_done,
    }, to=game.room_id)

    if all(game.ability_selection_done.values()):
        socketio.emit("generating_room", {}, to=game.room_id)

        def _generate():
            game.generate_next_room()
            game.phase        = "player1_turn"
            game.actions_left = 4
            socketio.emit("room_ready", {"state": game.get_state()}, to=game.room_id)

        threading.Thread(target=_generate, daemon=True).start()


# ─────────────────────────────────────────────────────────
#  SOCKET EVENTS — COMBAT
# ─────────────────────────────────────────────────────────

@socketio.on("use_ability")
def on_use_ability(data):
    game, player = _get_game_and_player()
    if not game:
        return

    if game.phase != f"player{player.player_id}_turn":
        emit("error", {"message": "Сейчас не ваш ход"})
        return
    if game.actions_left <= 0:
        emit("error", {"message": "У вас нет действий"})
        return

    ability_idx = int(data.get("ability_idx", 0))
    target_pos  = data.get("target")

    if ability_idx < 0 or ability_idx >= 4:
        emit("error", {"message": "Неверный индекс способности"})
        return
    ability = player.abilities[ability_idx]
    if not ability:
        emit("error", {"message": "Слот способности пуст"})
        return

    cd_key = str(ability_idx)
    if player.ability_cooldowns.get(cd_key, 0) > 0:
        emit("error", {"message": f"Кулдаун: ещё {player.ability_cooldowns[cd_key]} ход(а)"})
        return

    if not target_pos:
        emit("error", {"message": "Не выбрана цель"})
        return

    result = game.apply_ability(player, ability, target_pos)

    # Check boss phase transitions after damage
    boss_events = game.check_boss_phase_transitions()
    for bev in boss_events:
        socketio.emit("boss_phase_changed", {**bev, "state": game.get_state()}, to=game.room_id)

    game.actions_left -= 1

    cooldown = ability.get("cooldown", 0)
    if cooldown > 0:
        player.ability_cooldowns[str(ability_idx)] = cooldown

    socketio.emit("ability_used", {
        "player_id":     player.player_id,
        "attacker_pos":  player.pos,
        "ability":       ability,
        "target_pos":    target_pos,
        "result":        result,
        "actions_left":  game.actions_left,
        "state":         game.get_state(),
    }, to=game.room_id)

    if game.check_room_clear():
        _handle_room_clear(game.room_id)
        return
    if game.check_player_death():
        _handle_game_over(game.room_id)
        return
    if game.actions_left == 0:
        _advance_phase(game.room_id)


@socketio.on("end_turn")
def on_end_turn(_data):
    game, player = _get_game_and_player()
    if not game:
        return
    if game.phase == f"player{player.player_id}_turn":
        game.leftover_actions += game.actions_left
        _advance_phase(game.room_id)


@socketio.on("move_player")
def on_move_player(data):
    game, player = _get_game_and_player()
    if not game:
        return
    if game.phase != f"player{player.player_id}_turn":
        emit("error", {"message": "Сейчас не ваш ход"})
        return
    if game.actions_left <= 0:
        emit("error", {"message": "Нет действий для движения"})
        return

    new_pos = data.get("pos")
    if not new_pos:
        return

    from game.combat import manhattan
    from game.effects import get_speed_bonus
    from game.config import GRID_COLS, GRID_ROWS

    nx, ny = new_pos["x"], new_pos["y"]
    if not (0 <= nx < GRID_COLS and 0 <= ny < GRID_ROWS):
        emit("error", {"message": "Вне поля"})
        return

    move_range = max(1, 1 + get_speed_bonus({"effects": player.effects}))
    dist = manhattan(player.pos, new_pos)
    if dist == 0:
        emit("error", {"message": "Вы уже здесь"})
        return
    steps_needed = (dist + move_range - 1) // move_range  # ceil(dist / move_range)
    if steps_needed > game.actions_left:
        emit("error", {"message": f"Нужно {steps_needed} действий, осталось {game.actions_left}"})
        return

    # Check target cell not occupied by another entity
    occ = set()
    for p in (game.player1, game.player2):
        if p.hp > 0 and p.player_id != player.player_id:
            occ.add((p.pos["x"], p.pos["y"]))
    for e in game.current_room.get("enemies", []):
        if e.get("hp", 0) > 0 and e.get("pos"):
            occ.add((e["pos"]["x"], e["pos"]["y"]))
    for s in game.summons:
        if s.get("hp", 0) > 0 and s.get("pos"):
            occ.add((s["pos"]["x"], s["pos"]["y"]))
    if (nx, ny) in occ:
        emit("error", {"message": "Клетка занята"})
        return

    player.pos = new_pos
    game.actions_left -= steps_needed

    socketio.emit("player_moved", {
        "player_id":    player.player_id,
        "pos":          new_pos,
        "actions_left": game.actions_left,
        "steps_used":   steps_needed,
        "state":        game.get_state(),
    }, to=game.room_id)

    if game.actions_left == 0:
        _advance_phase(game.room_id)


# ─────────────────────────────────────────────────────────
#  PHASE MANAGEMENT
# ─────────────────────────────────────────────────────────

def _decrement_cooldowns(player):
    for slot in list(player.ability_cooldowns):
        player.ability_cooldowns[slot] -= 1
        if player.ability_cooldowns[slot] <= 0:
            del player.ability_cooldowns[slot]


def _tick_player_effects(player) -> list:
    """Тикает эффекты игрока и синхронизирует HP/effects обратно."""
    from game.effects import tick_effects
    proxy = {"id": player.id, "hp": player.hp, "max_hp": player.max_hp, "effects": player.effects}
    results = tick_effects(proxy)
    player.hp      = proxy["hp"]
    player.effects = proxy["effects"]
    return results


def _advance_phase(room_id: str):
    game = games.get(room_id)
    if not game:
        return

    if game.phase == "player1_turn":
        # Тикаем эффекты игрока 2 в начале его хода
        tick_p2 = _tick_player_effects(game.player2)
        _decrement_cooldowns(game.player2)
        game.phase        = "player2_turn"
        game.actions_left = 4
        socketio.emit("phase_changed", {
            "phase": "player2_turn", "actions_left": 4,
            "state": game.get_state(), "effect_ticks": tick_p2,
        }, to=room_id)
        if game.check_player_death():
            _handle_game_over(room_id)

    elif game.phase == "player2_turn":
        game.phase = "npc_turn"
        socketio.emit("phase_changed", {
            "phase": "npc_turn", "state": game.get_state()
        }, to=room_id)
        threading.Thread(target=_execute_npc_turns, args=(room_id,), daemon=True).start()

    elif game.phase == "npc_turn":
        if game.check_player_death():
            _handle_game_over(room_id)
            return
        # Тикаем эффекты игрока 1 в начале его хода
        tick_p1 = _tick_player_effects(game.player1)
        _decrement_cooldowns(game.player1)
        game.phase        = "player1_turn"
        game.actions_left = 4
        game.current_round += 1
        socketio.emit("phase_changed", {
            "phase": "player1_turn", "actions_left": 4,
            "round": game.current_round, "state": game.get_state(),
            "effect_ticks": tick_p1,
        }, to=room_id)
        if game.check_player_death():
            _handle_game_over(room_id)


def _execute_npc_turns(room_id: str):
    import time
    from game.config import NPC_ACTIONS_PER_TURN, NPC_THINK_DELAY, NPC_ATTACK_DELAY, NPC_MOVE_DELAY, SUMMON_ACTIONS_PER_TURN
    from game.effects import tick_effects

    game = games.get(room_id)
    if not game:
        return

    for enemy in game.current_room.get("enemies", []):
        if enemy["hp"] <= 0:
            continue

        # Check boss phase transition at start of its turn (e.g. from DoT damage)
        if enemy.get("is_boss"):
            for bev in game.check_boss_phase_transitions():
                socketio.emit("boss_phase_changed", {**bev, "state": game.get_state()}, to=room_id)
                time.sleep(0.5)

        # 1. Тикаем эффекты (DOT/HOT) в начале хода врага
        tick_results = tick_effects(enemy)
        if tick_results:
            socketio.emit("effect_ticks", {
                "ticks": tick_results,
                "state": game.get_state(),
            }, to=room_id)
            time.sleep(0.4)

        if enemy["hp"] <= 0:
            continue  # DOT убил врага — пропускаем

        # 2. Подсвечиваем активного врага один раз
        socketio.emit("npc_active", {
            "enemy_id":    enemy["id"],
            "enemy_pos":   enemy["pos"],
            "enemy_name":  enemy["name"],
            "enemy_emoji": enemy.get("emoji", "👾"),
        }, to=room_id)
        time.sleep(NPC_THINK_DELAY)

        # 3. N действий врага
        for _ in range(NPC_ACTIONS_PER_TURN):
            if enemy["hp"] <= 0:
                break
            action = game.execute_enemy_ai(enemy)
            if not action:
                break  # некуда ходить / атаковать
            socketio.emit("npc_action", {
                "action": action,
                "state":  game.get_state(),
            }, to=room_id)
            delay = NPC_ATTACK_DELAY if action.get("type") in ("attack", "heal", "buff") else NPC_MOVE_DELAY
            time.sleep(delay)
            if game.check_player_death():
                break

    # Снимаем подсветку
    socketio.emit("npc_active", {"enemy_id": None, "enemy_pos": None}, to=room_id)

    if game.check_player_death():
        _handle_game_over(room_id)
        return

    # ── Ходы призывов ──
    for summon in list(game.summons):
        if summon.get("hp", 0) <= 0:
            continue
        for _ in range(SUMMON_ACTIONS_PER_TURN):
            if summon.get("hp", 0) <= 0:
                break
            action = game.execute_summon_ai(summon)
            if action is None:
                break
            delay = NPC_ATTACK_DELAY if action.get("type") == "summon_attack" else NPC_MOVE_DELAY
            socketio.emit("summon_action", {
                "action": action,
                "state":  game.get_state(),
            }, to=room_id)
            time.sleep(delay)

    # ── Тик времени жизни призывов ──
    for summon in list(game.summons):
        if summon.get("lifetime") is not None:
            summon["lifetime"] -= 1
            if summon["lifetime"] <= 0:
                game.summons.remove(summon)
                socketio.emit("summon_expired", {"state": game.get_state()}, to=room_id)

    # ── Тик кулдаунов способностей врагов ──
    for enemy in game.current_room.get("enemies", []):
        for ab in enemy.get("abilities", []):
            if ab.get("_cd", 0) > 0:
                ab["_cd"] -= 1

    time.sleep(0.4)
    _advance_phase(room_id)


def _handle_room_clear(room_id: str):
    game = games[room_id]
    score = game.calc_room_score()
    game.scores[1] += score // 2
    game.scores[2] += score // 2
    game.current_level += 1

    total = game.get_total_score()
    socketio.emit("room_cleared", {
        "score_gained": score,
        "total_score":  total,
        "level":        game.current_level,
        "state":        game.get_state(),
    }, to=room_id)

    if total >= 10000:
        socketio.emit("game_won", {
            "scores":      game.scores,
            "total_score": total,
            "level":       game.current_level,
        }, to=room_id)
        return

    # Следующий этап выбора способностей
    def _next():
        import time; time.sleep(3)
        if room_id in games:
            # Немного восстанавливаем HP игроков между комнатами
            for p in (game.player1, game.player2):
                p.hp = min(p.max_hp, p.hp + 25)
            _start_ability_selection(room_id)

    threading.Thread(target=_next, daemon=True).start()


def _handle_game_over(room_id: str):
    game = games.get(room_id)
    if not game:
        return
    socketio.emit("game_over", {
        "scores":      game.scores,
        "total_score": game.get_total_score(),
        "level":       game.current_level,
    }, to=room_id)


# ─────────────────────────────────────────────────────────
#  DISCONNECT
# ─────────────────────────────────────────────────────────

@socketio.on("disconnect")
def on_disconnect():
    sid = request.sid
    room_id = sid_to_room.pop(sid, None)
    if room_id:
        if room_id in games:
            socketio.emit("player_disconnected", {"sid": sid}, to=room_id)
        if room_id in waiting_rooms:
            del waiting_rooms[room_id]


# ─────────────────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────────────────

def _get_game_and_player():
    """Возвращает (game, player) для текущего sid или (None, None)."""
    sid     = request.sid
    room_id = sid_to_room.get(sid)
    if not room_id or room_id not in games:
        return None, None
    game   = games[room_id]
    player = game.get_player_by_sid(sid)
    return game, player


# ─────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    socketio.run(app, debug=True, host="0.0.0.0", port=5008)
