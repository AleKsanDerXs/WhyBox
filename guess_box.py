# AI-Угадайка — игра, где ИИ собирает объект/существо деталь за деталью, а игроки угадывают что это.

import eventlet
eventlet.monkey_patch()

from flask import Flask, render_template, request
from flask_socketio import SocketIO, emit, join_room
import time
import json
import requests
import random

words = [
    "кот", "собака", "слон", "жираф", "краб", "осьминог", "черепаха", "попугай", "медуза", "пингвин",
    "акула", "кит", "лиса", "волк", "сова", "крокодил", "верблюд", "кенгуру", "броненосец", "хамелеон",
    "самолёт", "велосипед", "ракета", "паровоз", "подводная лодка", "вертолёт", "трамвай", "лодка",
    "гитара", "пианино", "скрипка", "барабан", "труба", "арфа",
    "чайник", "холодильник", "телевизор", "телефон", "микроволновка", "вентилятор", "пылесос",
    "замок", "маяк", "мельница", "шалаш", "пагода", "иглу",
    "кактус", "гриб", "подсолнух", "баобаб", "кувшинка",
    "робот", "дракон", "единорог", "инопланетянин", "зомби",
    "пирамида", "статуя Свободы", "Эйфелева башня", "сфинкс",
    "торт", "мороженое", "суши", "бургер", "пицца",
]


app = Flask(__name__)
socketio = SocketIO(app,
                    async_mode='eventlet',
                    cors_allowed_origins="*",
                    ping_interval=10,
                    ping_timeout=300)

# ====================== НАСТРОЙКИ AI ======================
AI_API_URL = "https://api.groq.com/openai/v1/chat/completions"
AI_API_KEY = "YOUR_GROQ_API_KEY"
# AI_MODEL = "llama-3.1-8b-instant"
AI_MODEL = "openai/gpt-oss-120b"


def call_ai(prompt):
    print(f"[AI] Запрос → {prompt[:120]}...")
    max_retries = 3
    retry_delay = 1
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(
                AI_API_URL,
                headers={"Authorization": f"Bearer {AI_API_KEY}"},
                json={"model": AI_MODEL, "messages": [{"role": "user", "content": prompt}], "temperature": 0.7, "max_tokens": 3000},
                timeout=90
            )
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"].strip()
            print(f"[AI] Ответ OK, длина: {len(text)}")
            return text
        except Exception as e:
            print(f"[AI ERROR] Попытка {attempt}/{max_retries}: {e}")
            if attempt < max_retries:
                print(f"[AI] Повтор через {retry_delay} сек...")
                time.sleep(retry_delay)
            else:
                print("[AI] Все попытки исчерпаны, возвращаем заглушку")
                return "AI временно недоступен"

# ====================== ГЛОБАЛЬНОЕ СОСТОЯНИЕ ======================

lobbies = {}
player_room = {}

def broadcast_to_room(room_code, event, data):
    socketio.emit(event, data, room=room_code)

def broadcast_loading_to_room(room_code, show, msg=""):
    broadcast_to_room(room_code, "loading", {"show": show, "msg": msg})

# ====================== SOCKET EVENTS ======================
@socketio.on("connect")
def on_connect():
    print(f"[+] Новый клиент: {request.sid}")
    emit("connected", {"status": "ok"})

@socketio.on("create_lobby")
def on_create(data):
    nick = data.get("nick", "Игрок")[:20]
    player_id = data.get("playerId")
    room_code = data.get("roomCode", "").strip()
    sphere = ""
    difficulty = 5
    time_per_stage = 60
    role = "пират"

    if not room_code or len(room_code) != 4 or not room_code.isdigit():
        emit("error", {"msg": "Неверный код комнаты"})
        return
    if room_code in lobbies:
        emit("error", {"msg": "Комната с таким кодом уже существует"})
        return

    sid = request.sid
    lobbies[room_code] = {
        "players": [],
        "game": None,
        "settings": {
            "sphere": sphere,
            "difficulty": difficulty,
            "time": time_per_stage,
            "role": role,
            "allow_spectators": True
        }
    }
    player = {"sid": sid, "id": player_id, "nick": nick, "is_host": True, "points": 0, "spectator": False, "connected": True}
    lobbies[room_code]["players"].append(player)
    player_room[sid] = room_code
    join_room(room_code)

    broadcast_to_room(room_code, "lobby_update", {
        "players": [p["nick"] for p in lobbies[room_code]["players"]],
        "host": nick,
        "roomCode": room_code
    })
    emit("joined_lobby", {"is_host": True, "nick": nick, "roomCode": room_code})
    emit("settings_updated", lobbies[room_code]["settings"])

@socketio.on("join_lobby")
def on_join(data):
    nick = data.get("nick", "")[:20]
    player_id = data.get("playerId")
    room_code = data.get("roomCode", "").strip()
    if not room_code or room_code not in lobbies:
        emit("error", {"msg": "Комната не найдена"})
        return
    sid = request.sid
    print(f"[LOBBY] join_lobby от {sid} ник={nick} id={player_id} комната={room_code}")

    lobby = lobbies[room_code]
    if player_id:
        for p in lobby["players"]:
            if p.get("id") == player_id:
                old_sid = p["sid"]
                p["sid"] = sid
                p["connected"] = True
                player_room[sid] = room_code
                join_room(room_code)
                print(f"[RECONNECT] Восстановлен {nick} по id {player_id} (старый sid {old_sid})")
                emit("joined_lobby", {"is_host": p["is_host"], "nick": nick, "roomCode": room_code})
                if lobby.get("game") and lobby["game"].get("started"):
                    game = lobby["game"]
                    emit("game_started", {"time_per_stage": game["time_per_stage"]})
                    emit("new_stage", {
                        "stage": game["stage"],
                        "html": game["current_html"],
                        "time": game["time_per_stage"]
                    })
                    for nick, guess in game["guesses"].items():
                        emit("player_guessed", {"nick": nick, "guess": guess})
                    if p.get("spectator"):
                        emit("you_are_spectator")
                broadcast_to_room(room_code, "lobby_update", {
                    "players": [p["nick"] for p in lobby["players"]],
                    "host": next((p["nick"] for p in lobby["players"] if p.get("is_host")), ""),
                    "roomCode": room_code
                })
                return

    for p in lobby["players"]:
        if p["nick"] == nick:
            old_sid = p["sid"]
            p["sid"] = sid
            if player_id and not p.get("id"):
                p["id"] = player_id
            player_room[sid] = room_code
            join_room(room_code)
            print(f"[RECONNECT] Восстановлен {nick} по нику (старый sid {old_sid})")
            emit("joined_lobby", {"is_host": p["is_host"], "nick": nick, "roomCode": room_code})
            if lobby.get("game") and lobby["game"].get("started"):
                game = lobby["game"]
                emit("game_started", {"time_per_stage": game["time_per_stage"]})
                emit("new_stage", {
                    "stage": game["stage"],
                    "html": game["current_html"],
                    "time": game["time_per_stage"]
                })
                for nick, guess in game["guesses"].items():
                    emit("player_guessed", {"nick": nick, "guess": guess})
                if p.get("spectator"):
                    emit("you_are_spectator")
            broadcast_to_room(room_code, "lobby_update", {
                "players": [p["nick"] for p in lobby["players"]],
                "host": next((p["nick"] for p in lobby["players"] if p.get("is_host")), ""),
                "roomCode": room_code
            })
            return

    is_spectator = False
    if lobby.get("game") and lobby["game"].get("started"):
        if lobby["settings"].get("allow_spectators", True):
            is_spectator = True
        else:
            emit("error", {"msg": "Игра уже началась, присоединение невозможно"})
            return

    if not player_id:
        player_id = f"gen_{time.time()}_{sid}"
    lobby["players"].append({"sid": sid, "id": player_id, "nick": nick, "is_host": False, "points": 0, "spectator": is_spectator, "connected": True})
    player_room[sid] = room_code
    join_room(room_code)

    if lobby.get("game") and lobby["game"].get("started"):
        game = lobby["game"]
        emit("game_started", {"time_per_stage": game["time_per_stage"]})
        emit("new_stage", {
            "stage": game["stage"],
            "html": game["current_html"],
            "time": game["time_per_stage"]
        })
        for nick, guess in game["guesses"].items():
            emit("player_guessed", {"nick": nick, "guess": guess})
        if any(p.get("spectator") for p in lobby["players"] if p["sid"] == sid):
            emit("you_are_spectator")

    broadcast_to_room(room_code, "lobby_update", {
        "players": [p["nick"] for p in lobby["players"]],
        "host": next((p["nick"] for p in lobby["players"] if p.get("is_host")), ""),
        "roomCode": room_code
    })
    if is_spectator:
        emit("you_are_spectator")
    else:
        emit("joined_lobby", {"is_host": False, "nick": nick, "roomCode": room_code})

@socketio.on("update_settings")
def on_update_settings(data):
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    if not any(p["sid"] == sid and p.get("is_host") for p in lobby["players"]):
        return
    settings = lobby["settings"]
    settings["sphere"] = data.get("sphere", settings["sphere"])
    try:
        settings["difficulty"] = int(data.get("difficulty", settings["difficulty"]))
    except:
        pass
    try:
        settings["time"] = int(data.get("time", settings["time"]))
    except:
        pass
    settings["role"] = data.get("role", settings["role"])
    allow_spectators = data.get("allow_spectators")
    if allow_spectators is not None:
        settings["allow_spectators"] = bool(allow_spectators)
    broadcast_to_room(room_code, "settings_updated", settings)

@socketio.on("start_game")
def on_start_game(data):
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    if not any(p["is_host"] and p["sid"] == sid for p in lobby["players"]):
        return
    if len([p for p in lobby["players"] if not p.get("spectator")]) < 1:
        emit("error", {"msg": "Нужно минимум 2 игрока"})
        return

    settings = lobby["settings"]
    lobby["game"] = {
        "game_id": time.time(),
        "stage": 0, "max_stages": 5,
        "theme": "", "current_html": "",
        "time_per_stage": settings["time"],
        "role": settings["role"],
        "guesses": {}, "started": True
    }

    for p in lobby["players"]:
        p["spectator"] = False

    broadcast_to_room(room_code, "game_started", {"time_per_stage": lobby["game"]["time_per_stage"]})
    start_stage(room_code)

@socketio.on("submit_guess")
def on_guess(data):
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    if not lobby.get("game") or not lobby["game"].get("started"): return
    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid and not p.get("spectator")), None)
    if not nick: return
    game = lobby["game"]

    if time.time() > game.get("stage_end_time", 0) + 0.5:
        print(f"[GUESS] Отклонено (время вышло): {nick} в комнате {room_code}")
        return

    guess = data.get("guess", "").strip()[:150]
    if guess:
        game["guesses"][nick] = guess
        print(f"[GUESS] {nick}: {guess} в комнате {room_code}")
        broadcast_to_room(room_code, "player_guessed", {"nick": nick, "guess": guess})

    active_players = [p for p in lobby["players"] if not p.get("spectator") and p.get("connected")]
    all_guessed = all(p["nick"] in game["guesses"] for p in active_players)
    if all_guessed and not game.get("stage_ended"):
        print(f"[STAGE] Все игроки ответили, завершаем этап {game['stage']} досрочно в комнате {room_code}")
        end_stage(room_code)

@socketio.on("disconnect")
def on_disconnect():
    sid = request.sid
    room_code = player_room.pop(sid, None)
    if room_code and room_code in lobbies:
        lobby = lobbies[room_code]
        for p in lobby["players"]:
            if p["sid"] == sid:
                p["connected"] = False
                break
        connected_players = [p for p in lobby["players"] if p.get("connected", False)]
        if not connected_players:
            del lobbies[room_code]
            print(f"[LOBBY] Комната {room_code} удалена (все игроки отключились)")
        else:
            if not any(p.get("is_host") and p.get("connected") for p in lobby["players"]):
                for p in lobby["players"]:
                    if p.get("connected"):
                        p["is_host"] = True
                        print(f"[LOBBY] Новый хост в комнате {room_code}: {p['nick']}")
                        break
            broadcast_to_room(room_code, "lobby_update", {
                "players": [p["nick"] for p in lobby["players"] if p.get("connected")],
                "host": next((p["nick"] for p in lobby["players"] if p.get("is_host") and p.get("connected")), ""),
                "roomCode": room_code
            })

@socketio.on("check_player")
def on_check_player(data):
    player_id = data.get("playerId")
    room_code = data.get("roomCode")
    print(f"[CHECK] Проверка игрока с id {player_id} в комнате {room_code}")
    if room_code and room_code in lobbies:
        for p in lobbies[room_code]["players"]:
            if p.get("id") == player_id:
                emit("player_check_result", {"exists": True, "nick": p["nick"], "roomCode": room_code})
                return
    emit("player_check_result", {"exists": False})


@socketio.on("restart_game")
def on_restart_game():
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    lobby["game"] = None
    for p in lobby["players"]:
        p["points"] = 0
    broadcast_to_room(room_code, "game_reset", {})
    broadcast_to_room(room_code, "lobby_update", {
        "players": [p["nick"] for p in lobby["players"]],
        "host": next((p["nick"] for p in lobby["players"] if p.get("is_host")), ""),
        "roomCode": room_code
    })

@socketio.on("exit_lobby")
def on_exit_lobby():
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return

    lobby = lobbies[room_code]
    lobby["players"] = [p for p in lobby["players"] if p["sid"] != sid]

    if sid in player_room:
        del player_room[sid]

    if not lobby["players"]:
        del lobbies[room_code]
        print(f"[LOBBY] Комната {room_code} удалена (все игроки вышли)")
    else:
        if not any(p.get("is_host") for p in lobby["players"]):
            lobby["players"][0]["is_host"] = True
            print(f"[LOBBY] Новый хост в комнате {room_code}: {lobby['players'][0]['nick']}")

        broadcast_to_room(room_code, "lobby_update", {
            "players": [p["nick"] for p in lobby["players"]],
            "host": next((p["nick"] for p in lobby["players"] if p.get("is_host")), ""),
            "roomCode": room_code
        })

    emit("lobby_exited", {})

# ====================== ИГРОВАЯ ЛОГИКА ======================
def start_stage(room_code):
    lobby = lobbies[room_code]

    if not lobby.get("game") or lobby["game"]["stage"] >= lobby["game"]["max_stages"]:
        end_game(room_code)
        return

    game = lobby["game"]
    stage = game["stage"]
    print(f"[STAGE] Начинаем этап {stage+1}")

    broadcast_loading_to_room(room_code, True, "ИИ рисует следующую деталь...")

    if lobby["settings"]["sphere"]:
        theme_seed = lobby["settings"]["sphere"]
    else:
        theme_seed = random.choice(words)

    difficulty = lobby["settings"]["difficulty"]

    if stage == 0:
        combined_prompt = (
            f"Придумай загадку — конкретный объект или живое существо, тематически связанное с '{theme_seed}' (назови его 2-4 словами, не абстрактно). "
            "Нарисуй его с помощью HTML+CSS: покажи ТОЛЬКО ОДНУ деталь или часть (например, только лапу, только угол крыши, только ручку). "
            "Используй яркие цвета, CSS-формы, анимации — без тегов <img> и внешних ресурсов. Тему не называй и не намекай прямо. "
            "Верни ТОЛЬКО валидный JSON: {\"theme\": \"название\", \"html\": \"полный HTML\"}. Никаких пояснений."
        )
        ai_response = call_ai(combined_prompt)

        try:
            start_idx = ai_response.find("{")
            end_idx = ai_response.rfind("}") + 1
            result = json.loads(ai_response[start_idx:end_idx])
            theme = result.get("theme", "").strip()
            html = result.get("html", "").strip()
            if not theme or not html:
                raise ValueError("Отсутствуют поля theme или html")
            game["theme"] = theme
            game["current_html"] = html
            print(f"[STAGE] Тема от AI: {theme}")
        except Exception as e:
            print(f"[STAGE] Ошибка парсинга комбинированного ответа: {e}")
            theme_prompt = f"Придумай один конкретный объект или живое существо, связанный с '{theme_seed}' (2-4 слова). Только название."
            game["theme"] = call_ai(theme_prompt).strip()
            html_prompt = f'Нарисуй с помощью HTML+CSS ОДНУ деталь объекта "{game["theme"]}". Без <img>. Выдай ТОЛЬКО полный HTML.'
            game["current_html"] = call_ai(html_prompt)
    else:
        hint = "можно добавить узнаваемую характерную деталь" if difficulty <= 3 else "старайся не выдавать объект слишком явно"
        html_prompt = f"""Секретный объект: {game["theme"]}.
Текущий рисунок:
{game["current_html"]}
Добавь ОДНУ новую деталь или часть этого объекта/существа к рисунку (используй только HTML+CSS, без <img>). {hint}.
Выдай ТОЛЬКО полный обновлённый HTML."""
        game["current_html"] = call_ai(html_prompt)

    if "```" in game["current_html"]:
        parts = game["current_html"].split("```")
        if len(parts) > 1:
            game["current_html"] = parts[1].strip()

    game["guesses"] = {}
    game["stage"] += 1

    broadcast_loading_to_room(room_code, False)
    broadcast_to_room(room_code, "new_stage", {"stage": game["stage"], "html": game["current_html"], "time": game["time_per_stage"]})
    game["stage_end_time"] = time.time() + game["time_per_stage"]
    game["stage_ended"] = False

    def timer():
        saved_stage = game["stage"]
        saved_game_id = game["game_id"]
        time.sleep(game["time_per_stage"])
        if room_code in lobbies and lobbies[room_code].get("game") and lobbies[room_code]["game"].get("game_id") == saved_game_id and lobbies[room_code]["game"]["stage"] == saved_stage and not lobbies[room_code]["game"].get("stage_ended"):
            end_stage(room_code)
    socketio.start_background_task(timer)

def end_stage(room_code):
    lobby = lobbies[room_code]
    game = lobby["game"]
    if not game: return
    if game.get("stage_ended"):
        return
    game["stage_ended"] = True
    print(f"[STAGE] Завершаем этап {game['stage']}")

    broadcast_loading_to_room(room_code, True, "ИИ судит и рисует следующую деталь...")

    def analyze_task():
        lobby = lobbies[room_code]
        game = lobby["game"]
        guesses_str = "\n".join([f"{p['nick']}: {game['guesses'].get(p['nick'], '—')}"
                                 for p in lobby["players"] if not p.get("spectator") and p.get("connected")])

        hint_rule = "можно добавить узнаваемую характерную деталь" if lobby['settings']['difficulty'] <= 3 else "старайся не раскрывать объект слишком явно"
        analyze_prompt = f"""Ты судья викторины «Угадай объект/существо».
Уровень сложности: {lobby['settings']['difficulty']} из 10 (1 — максимальные подсказки, 10 — минимальные намёки).
Правильный ответ (секрет): {game["theme"]}.
Текущий рисунок:
{game["current_html"]}
Догадки игроков:
{guesses_str}

Текущая деталь: {game['stage']} из {game['max_stages']}.

Твоя задача:
1. Оцени догадки: определи, кто угадал правильно (догадка должна на >70% соответствовать правильному ответу).
2. Назначь каждому игроку оценку от 1 до 100 (чем точнее ответ, тем выше). Если оценка >70 — ответ считается верным и игрок попадает в correct.
3. Дай краткое объяснение (не называй объект прямо, чтобы остальные продолжали угадывать). Общайся как {game["role"]}.

Правила для поля "new_html":
- Если correct пуст И текущий этап меньше {game['max_stages']}: ТЫ ОБЯЗАН добавить ОДНУ новую деталь объекта к рисунку ({hint_rule}). Используй только HTML+CSS без <img>. Верни полный обновлённый HTML в поле "new_html".
- Если кто-то угадал или достигнут лимит этапов: оставь "new_html" пустой строкой.

Верни ТОЛЬКО валидный JSON:
{{"correct": ["никнейм1", ...], "scores": {{"никнейм1": 95, ...}}, "explanation": "короткое объяснение", "new_html": "полный HTML (если требуется)"}}
"""
        ai_result = call_ai(analyze_prompt)
        try:
            start_idx = ai_result.find("{")
            end_idx = ai_result.rfind("}") + 1
            result = json.loads(ai_result[start_idx:end_idx])
            print(f"[ANALYSIS] Результат: {result}")
        except Exception as e:
            print(f"[ANALYSIS] Ошибка парсинга JSON: {e}")
            result = {"correct": [], "scores": {}, "explanation": "AI не смог разобрать", "new_html": None}

        for p in lobby["players"]:
            p["points"] += result.get("scores", {}).get(p["nick"], 100)

        broadcast_loading_to_room(room_code, False)
        broadcast_to_room(room_code, "stage_result", {
            "correct": result.get("correct", []),
            "scores": result.get("scores", {}),
            "explanation": result.get("explanation", ""),
            "html": game["current_html"]
        })

        new_html = result.get("new_html")
        if new_html and len(result.get("correct", [])) == 0 and game["stage"] < game["max_stages"]:
            if "```" in new_html:
                parts = new_html.split("```")
                if len(parts) > 1:
                    new_html = parts[1].strip()
            game["current_html"] = new_html
            game["guesses"] = {}
            game["stage"] += 1
            game["stage_ended"] = False
            broadcast_to_room(room_code, "new_stage", {"stage": game["stage"], "html": game["current_html"], "time": game["time_per_stage"]})
            game["stage_end_time"] = time.time() + game["time_per_stage"]
            def timer():
                saved_stage = game["stage"]
                saved_game_id = game["game_id"]
                time.sleep(game["time_per_stage"])
                if lobby.get("game") and lobby["game"].get("game_id") == saved_game_id and lobby["game"]["stage"] == saved_stage:
                    end_stage(room_code)
            socketio.start_background_task(timer)
        else:
            time.sleep(2)
            end_game(room_code)

    socketio.start_background_task(analyze_task)

def end_game(room_code):
    lobby = lobbies[room_code]
    game = lobby["game"]
    if not game: return
    print("[GAME] Игра окончена")
    broadcast_to_room(room_code, "game_end", {
        "theme": game["theme"],
        "final_html": game["current_html"],
        "leaderboard": sorted(lobby["players"], key=lambda x: x.get("points", 0), reverse=True)
    })
    lobby["game"] = None

# ====================== FRONTEND ======================

@app.route("/")
def index():
    return render_template('guess.html')

@app.route("/api/lobby/<room_code>")
def api_lobby_info(room_code):
    if room_code in lobbies:
        players = [p["nick"] for p in lobbies[room_code]["players"] if p.get("connected")]
        return {"exists": True, "players": players, "game_started": lobbies[room_code].get("game") is not None}
    return {"exists": False}, 404

if __name__ == "__main__":
    print("=== AI-Угадайка v1.0 ЗАПУЩЕН ===")
    print("http://localhost:5005")
    socketio.run(app, host="0.0.0.0", port=5005, debug=False)
