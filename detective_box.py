# detective_game.py — «Детектив против ИИ» v1.0
# Архитектура: Flask + SocketIO + eventlet (взята из app_box.py v4.3)
# Механика: ИИ играет подозреваемого, игроки задают вопросы и пытаются его поймать на противоречии

import eventlet
eventlet.monkey_patch()

from flask import Flask, render_template_string, request
from flask import render_template
from flask_socketio import SocketIO, emit, join_room
import time
import json
import requests
import random

app = Flask(__name__)
socketio = SocketIO(app,
                    async_mode='eventlet',
                    cors_allowed_origins="*",
                    ping_interval=10,
                    ping_timeout=300)

# ==== НАСТРОЙКИ AI ====
AI_API_URL = "https://api.groq.com/openai/v1/chat/completions"
AI_API_KEY = "YOUR_GROQ_API_KEY"
# AI_MODEL = "openai/gpt-oss-20b"
AI_MODEL = "llama-3.1-8b-instant"

# ==== СЦЕНАРИИ ПРЕСТУПЛЕНИЙ ====
CRIME_SCENARIOS = [
    "Кража редкой картины из музея",
    "Исчезновение ценного бриллианта на светском вечере",
    "Отравление известного шеф-повара на кулинарном конкурсе",
    "Взлом банковского сейфа в ночь новолуния",
    "Похищение секретных чертежей из лаборатории",
    "Убийство миллионера в запертой комнате",
    "Поджог старинной библиотеки",
    "Кража формулы нового лекарства из фармацевтической компании",
    "Исчезновение известного учёного накануне важного открытия",
    "Мошенничество на международном аукционе",
    "Изнасилование маленькой девочки",
    "Изнасилование пьяного мужчины",
]

SUSPECT_ROLES = [
    "дворецкий с тёмным прошлым",
    "ревнивый коллега",
    "таинственный незнакомец",
    "бывший партнёр по бизнесу",
    "обиженный наследник",
    "секретный агент под прикрытием",
    "известный авантюрист",
    "хитрый антиквар",
]


def call_ai(messages, max_tokens=1500):
    """Вызов AI с поддержкой истории сообщений (список messages)."""
    print(f"[AI] Запрос, сообщений: {len(messages)}")
    max_retries = 3
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(
                AI_API_URL,
                headers={"Authorization": f"Bearer {AI_API_KEY}"},
                json={
                    "model": AI_MODEL,
                    "messages": messages,
                    "temperature": 0.85,
                    "max_tokens": max_tokens
                },
                timeout=90
            )
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"].strip()
            print(f"[AI] Ответ OK, длина: {len(text)}")
            return text
        except Exception as e:
            print(f"[AI ERROR] Попытка {attempt}/{max_retries}: {e}")
            if attempt < max_retries:
                time.sleep(1)
            else:
                return "ИИ временно недоступен. Попробуйте ещё раз."


def call_ai_simple(prompt, max_tokens=1500):
    return call_ai([{"role": "user", "content": prompt}], max_tokens)


# ==== ГЛОБАЛЬНОЕ СОСТОЯНИЕ ====
lobbies = {}
player_room = {}


def broadcast_to_room(room_code, event, data):
    socketio.emit(event, data, room=room_code)


def broadcast_loading(room_code, show, msg=""):
    broadcast_to_room(room_code, "loading", {"show": show, "msg": msg})


# ==== SOCKET EVENTS ====

@socketio.on("connect")
def on_connect():
    print(f"[+] Новый клиент: {request.sid}")
    emit("connected", {"status": "ok"})


@socketio.on("create_lobby")
def on_create(data):
    nick = data.get("nick", "Детектив")[:20]
    player_id = data.get("playerId")
    room_code = data.get("roomCode", "").strip()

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
            "scenario": "",
            "difficulty": 5,
            "time_per_question": 60,
            "rounds": 5,
            "allow_spectators": True,
        }
    }
    player = {
        "sid": sid, "id": player_id, "nick": nick,
        "is_host": True, "points": 0,
        "spectator": False, "connected": True
    }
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
    lobby = lobbies[room_code]

    # Reconnect по ID
    if player_id:
        for p in lobby["players"]:
            if p.get("id") == player_id:
                old_sid = p["sid"]
                p["sid"] = sid
                p["connected"] = True
                player_room[sid] = room_code
                join_room(room_code)
                print(f"[RECONNECT] {nick} по id (старый sid {old_sid})")
                emit("joined_lobby", {"is_host": p["is_host"], "nick": nick, "roomCode": room_code})
                _send_game_state_on_reconnect(lobby, sid)
                _broadcast_lobby_update(room_code)
                return

    # Reconnect по нику
    for p in lobby["players"]:
        if p["nick"] == nick:
            p["sid"] = sid
            if player_id and not p.get("id"):
                p["id"] = player_id
            p["connected"] = True
            player_room[sid] = room_code
            join_room(room_code)
            print(f"[RECONNECT] {nick} по нику")
            emit("joined_lobby", {"is_host": p["is_host"], "nick": nick, "roomCode": room_code})
            _send_game_state_on_reconnect(lobby, sid)
            _broadcast_lobby_update(room_code)
            return

    # Новый игрок
    is_spectator = False
    if lobby.get("game") and lobby["game"].get("started"):
        if lobby["settings"].get("allow_spectators", True):
            is_spectator = True
        else:
            emit("error", {"msg": "Игра уже началась, присоединение невозможно"})
            return

    if not player_id:
        player_id = f"gen_{time.time()}_{sid}"

    lobby["players"].append({
        "sid": sid, "id": player_id, "nick": nick,
        "is_host": False, "points": 0,
        "spectator": is_spectator, "connected": True
    })
    player_room[sid] = room_code
    join_room(room_code)

    if lobby.get("game") and lobby["game"].get("started"):
        _send_game_state_on_reconnect(lobby, sid)

    _broadcast_lobby_update(room_code)

    if is_spectator:
        emit("you_are_spectator")
    else:
        emit("joined_lobby", {"is_host": False, "nick": nick, "roomCode": room_code})


def _send_game_state_on_reconnect(lobby, sid):
    """Отправляет текущее состояние игры переподключившемуся игроку."""
    game = lobby.get("game")
    if not game or not game.get("started"):
        return
    # Находим ник переподключившегося игрока
    reconnect_nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid), None)

    emit("game_started", {
        "scenario": game["scenario"],
        "suspect_name": game["suspect_name"],
        "suspect_role": game["suspect_role"],
        "time_per_question": game["time_per_question"],
        "rounds": game["rounds"],
        "clues": [{"id": c["id"], "title": c["title"], "cost": c.get("cost", 10)} for c in game["clues"]]
    })
    # Восстанавливаем личные улики этого игрока
    if reconnect_nick:
        for clue in game.get("player_clues", {}).get(reconnect_nick, []):
            emit("clue_revealed", {"clue": clue})
    # Отправляем историю чата
    for msg in game.get("chat_history_public", []):
        emit("chat_message", msg)
    # Текущий раунд
    emit("round_update", {
        "round": game["round"],
        "max_rounds": game["rounds"],
        "time": game["time_per_question"],
        "phase": game.get("phase", "questioning"),
    })
    # Отправляем уже сделанные вопросы этого раунда
    for nick, q in game.get("round_questions", {}).items():
        emit("player_asked", {"nick": nick, "question": q})


def _broadcast_lobby_update(room_code):
    lobby = lobbies[room_code]
    broadcast_to_room(room_code, "lobby_update", {
        "players": [p["nick"] for p in lobby["players"] if p.get("connected")],
        "host": next((p["nick"] for p in lobby["players"] if p.get("is_host") and p.get("connected")), ""),
        "roomCode": room_code
    })


@socketio.on("update_settings")
def on_update_settings(data):
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    if not any(p["sid"] == sid and p.get("is_host") for p in lobby["players"]):
        return
    s = lobby["settings"]
    s["scenario"] = data.get("scenario", s["scenario"])
    try:
        s["difficulty"] = int(data.get("difficulty", s["difficulty"]))
    except:
        pass
    try:
        s["time_per_question"] = int(data.get("time_per_question", s["time_per_question"]))
    except:
        pass
    try:
        s["rounds"] = int(data.get("rounds", s["rounds"]))
    except:
        pass
    if data.get("allow_spectators") is not None:
        s["allow_spectators"] = bool(data["allow_spectators"])
    broadcast_to_room(room_code, "settings_updated", s)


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
        emit("error", {"msg": "Нужен хотя бы 1 игрок"})
        return

    settings = lobby["settings"]
    scenario = settings.get("scenario") or random.choice(CRIME_SCENARIOS)
    suspect_role = random.choice(SUSPECT_ROLES)

    lobby["game"] = {
        "game_id": time.time(),
        "started": True,
        "scenario": scenario,
        "suspect_name": "",
        "suspect_role": suspect_role,
        "suspect_secret": "",       # что скрывает подозреваемый
        "suspect_system": "",       # system prompt для ИИ-подозреваемого
        "chat_history": [],         # полная история (включая system)
        "chat_history_public": [],  # только для клиентов
        "round": 0,
        "rounds": settings.get("rounds", 5),
        "time_per_question": settings.get("time_per_question", 60),
        "difficulty": settings.get("difficulty", 5),
        "round_questions": {},      # nick -> question текущего раунда
        "accusations": {},          # nick -> accusation (финальный раунд)
        "phase": "loading",         # loading | questioning | voting | result | end
        "stage_ended": False,
        "stage_end_time": 0,
        "contradictions_found": [], # список игроков, поймавших на противоречии
        "scores_history": [],       # история очков по раундам
        "clues": [],                # список всех фактов: [{"id":0, "title":"...", "content":"...", "cost": N}, ...]
        "revealed_clues": [],       # устарело, оставлено для совместимости
        "player_clues": {},         # { nick: [{"id":..., "title":..., "content":...}] } — личные улики каждого игрока
        "clue_votes": {},           # { player_nick: clue_id } для текущей фазы выбора
        "clue_phase_active": False,
        "clue_phase_end_time": 0,
        "minigame_count": 0,        # сколько мини-игр уже было в этой сессии
        "minigame": {},             # текущее состояние мини-игры (лупа)
        "witnesses": [],            # [{id,name,role,desc,owner_nicks,public,chat_history,...}]
        "witness_interrogation": {  # состояние допроса свидетеля
            "active": False, "witness_id": None, "interrogator_nick": None,
            "round": 0, "max_rounds": 3, "questions": {},
            "code_phrase": "", "code_masked": "",
            "code_guesses": {}, "unlocked_nicks": set(),
        },
        "phone_game": {             # мини-игра «набери номер»
            "active": False, "numbers": [], "scores": {}, "answered": {}, "game_id": None
        },
        "clue_phase_responded": set(),  # ники, уже закрывших окно покупки улик
        "witness_interrogated": {},     # {nick: set(witness_ids)} — кто кого уже допросил
    }

    for p in lobby["players"]:
        p["spectator"] = False
        p["points"] = 0

    broadcast_loading(room_code, True, "ИИ создаёт подозреваемого и легенду...")
    socketio.start_background_task(_init_game_task, room_code)


def _init_game_task(room_code):
    """Фоновая задача: генерация персонажа + фактов."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]

    init_prompt = f"""Ты — мастер детективных историй. Создай подозреваемого для игры «Детектив против ИИ».

Преступление: {game['scenario']}
Роль подозреваемого: {game['suspect_role']}
Сложность (1=легко поймать, 10=очень хитрый): {game['difficulty']}

Создай персонажа и 5-7 фактов (улик), которые помогают детективам приблизиться к истине, но не раскрывают главный секрет полностью.
Верни ТОЛЬКО валидный JSON:
{{
  "name": "Имя Фамилия подозреваемого",
  "age": 35,
  "occupation": "профессия",
  "alibi": "алиби (правдоподобное, но с дырами)",
  "secret": "что на самом деле скрывает (настоящая правда)",
  "personality": "характер и манера речи (2-3 черты)",
  "contradiction_hint": "одно конкретное противоречие в показаниях, которое можно поймать",
  "system_prompt": "Ты играешь роль [имя], [профессия]. Преступление: {game['scenario']}. Твоё алиби: [алиби]. Ты скрываешь: [secret]. Отвечай в образе, будь уклончив, но не груб. Если тебя поймают на противоречии — слегка нервничай, но не признавайся сразу. Говори по-русски. Не выходи из роли.",
  "clues": [
    {{"title": "Короткий заголовок улики", "content": "Развёрнутое описание, дающее подсказку", "cost": 15}},
    ...
  ]
}}
Поле cost — стоимость улики в очках (от 5 до 30): чем ценнее улика для раскрытия дела, тем выше цена."""

    result_str = call_ai_simple(init_prompt, max_tokens=2000)
    try:
        start = result_str.find("{")
        end = result_str.rfind("}") + 1
        result = json.loads(result_str[start:end])
        game["suspect_name"] = result.get("name", "Неизвестный")
        game["suspect_secret"] = result.get("secret", "")
        game["suspect_alibi"] = result.get("alibi", "")
        game["suspect_contradiction"] = result.get("contradiction_hint", "")
        game["suspect_personality"] = result.get("personality", "")

        # Генерация фактов
        clues_raw = result.get("clues", [])
        if not clues_raw or len(clues_raw) < 3:
            # Запасные факты на случай ошибки ИИ
            clues_raw = [
                {"title": "Странный звук", "content": "Сосед слышал громкий хлопок около полуночи.", "cost": 8},
                {"title": "Разбитая ваза", "content": "В гостиной найдены осколки старинной вазы, которой ранее не было.", "cost": 10},
                {"title": "Записка", "content": "Обрывок письма: «…встретимся в полночь, как договаривались».", "cost": 20},
                {"title": "Следы обуви", "content": "Грязные отпечатки ботинок ведут к задней двери.", "cost": 12},
                {"title": "Пропавший ключ", "content": "Ключ от сейфа исчез из кабинета жертвы.", "cost": 15}
            ]
        game["clues"] = []
        for i, clue in enumerate(clues_raw[:7]):   # не более 7
            game["clues"].append({
                "id": i,
                "title": clue.get("title", f"Улика {i+1}"),
                "content": clue.get("content", "Нет описания."),
                "cost": max(5, min(30, int(clue.get("cost", 10))))
            })
        game["revealed_clues"] = []   # пока ни одной открытой

        # Формируем system prompt для подозреваемого
        system_prompt = result.get("system_prompt", "")
        if not system_prompt:
            system_prompt = (
                f"Ты играешь роль {result['name']}, {result.get('occupation','')}, {game['suspect_role']}. "
                f"Преступление: {game['scenario']}. "
                f"Твоё алиби: {result.get('alibi','')}. "
                f"Ты скрываешь: {result.get('secret','')}. "
                f"Характер: {result.get('personality','')}. "
                f"Отвечай в образе, будь уклончив. Говори по-русски. Не выходи из роли."
            )
        game["suspect_system"] = system_prompt
        game["chat_history"] = [{"role": "system", "content": system_prompt}]

        print(f"[GAME] Подозреваемый создан: {game['suspect_name']}, фактов: {len(game['clues'])}")
    except Exception as e:
        print(f"[GAME] Ошибка парсинга персонажа: {e}")
        game["suspect_name"] = "Виктор Тёмный"
        game["suspect_secret"] = "Был на месте преступления"
        game["suspect_system"] = (
            f"Ты подозреваемый по делу: {game['scenario']}. "
            "Отвечай уклончиво, говори по-русски, не выходи из роли."
        )
        game["chat_history"] = [{"role": "system", "content": game["suspect_system"]}]
        # Факты по умолчанию
        game["clues"] = [
            {"id": 0, "title": "Подозрительный след", "content": "Возле места преступления найден окурок сигарет редкой марки.", "cost": 8},
            {"id": 1, "title": "Ссора с жертвой", "content": "Свидетели слышали громкий спор накануне.", "cost": 15},
            {"id": 2, "title": "Запертая дверь", "content": "Дверь в кабинет была заперта изнутри, но окно открыто.", "cost": 20}
        ]
        game["revealed_clues"] = []

    broadcast_loading(room_code, False)
    broadcast_to_room(room_code, "game_started", {
        "scenario": game["scenario"],
        "suspect_name": game["suspect_name"],
        "suspect_role": game["suspect_role"],
        "time_per_question": game["time_per_question"],
        "rounds": game["rounds"],
        "clues": [{"id": c["id"], "title": c["title"], "cost": c.get("cost", 10)} for c in game["clues"]]
    })
    _start_round(room_code)


def _start_round(room_code):
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    game["round"] += 1
    game["round_questions"] = {}
    game["stage_ended"] = False
    game["phase"] = "questioning"

    is_final = game["round"] >= game["rounds"]

    # Отправляем round_started (как ожидает фронтенд) со всеми нужными полями
    broadcast_to_room(room_code, "round_started", {
        "round": game["round"],
        "max_rounds": game["rounds"],
        "suspect_name": game["suspect_name"],
        "suspect_role": game["suspect_role"],
        "suspect_emoji": "🕵️",
        "suspect_desc": game.get("suspect_personality", ""),
        "case_title": game["scenario"],
        "time_per_question": game["time_per_question"],
        "questions_per_round": 1,
        "is_final": is_final,
        "phase": "questioning",
    })

    broadcast_to_room(room_code, "question_phase", {
        "question_num": 1,
        "time": game["time_per_question"],
    })

    game["stage_end_time"] = time.time() + game["time_per_question"]

    saved_round = game["round"]
    saved_game_id = game["game_id"]

    def timer():
        time.sleep(game["time_per_question"])
        # Ждём окончания допроса свидетеля (если активен)
        for _ in range(120):
            cl = lobbies.get(room_code)
            if not cl or not cl.get("game"):
                return
            if cl["game"].get("witness_interrogation", {}).get("active"):
                time.sleep(5)
            else:
                break
        current_lobby = lobbies.get(room_code)
        if (current_lobby and current_lobby.get("game") and
                current_lobby["game"].get("game_id") == saved_game_id and
                current_lobby["game"]["round"] == saved_round and
                not current_lobby["game"].get("stage_ended")):
            _end_round(room_code)

    socketio.start_background_task(timer)


@socketio.on("submit_question")  
def on_ask_question(data):
    """Игрок задаёт вопрос подозреваемому."""
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game or not game.get("started") or game.get("phase") != "questioning":
        return

    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid and not p.get("spectator")), None)
    if not nick:
        return

    if time.time() > game.get("stage_end_time", 0) + 0.5:
        return

    question = data.get("question", "").strip()[:300]
    if not question:
        return

    # Каждый игрок может задать только один вопрос за раунд
    if nick in game["round_questions"]:
        emit("error", {"msg": "Вы уже задали вопрос в этом раунде"})
        return

    game["round_questions"][nick] = question
    broadcast_to_room(room_code, "player_asked", {"nick": nick, "question": question})

    # Проверяем, все ли задали вопросы
    active_players = [p for p in lobby["players"] if not p.get("spectator") and p.get("connected")]
    all_asked = all(p["nick"] in game["round_questions"] for p in active_players)
    if all_asked and not game.get("stage_ended"):
        _end_round(room_code)


@socketio.on("submit_accusation")
def on_accusation(data):
    """Финальное обвинение игрока."""
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game or game.get("phase") != "voting":
        return

    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid and not p.get("spectator")), None)
    if not nick:
        return

    accusation = data.get("accusation", "").strip()[:500]
    motive = data.get("motive", "").strip()[:300]
    if not accusation:
        return

    game["accusations"][nick] = {"accusation": accusation, "motive": motive}
    broadcast_to_room(room_code, "player_accused", {"nick": nick})

    active_players = [p for p in lobby["players"] if not p.get("spectator") and p.get("connected")]
    all_accused = all(p["nick"] in game["accusations"] for p in active_players)
    if all_accused:
        _end_voting(room_code)

@socketio.on("submit_vote")
def on_submit_vote(data):
    """Обёртка для голосования (фронтенд отправляет submit_vote)."""
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game or game.get("phase") != "voting":
        return

    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid and not p.get("spectator")), None)
    if not nick:
        return

    suspect = data.get("suspect", "").strip()
    if not suspect:
        return

    # Унифицируем с submit_accusation
    game["accusations"][nick] = {"accusation": suspect, "motive": ""}
    broadcast_to_room(room_code, "player_accused", {"nick": nick})

    active_players = [p for p in lobby["players"] if not p.get("spectator") and p.get("connected")]
    all_accused = all(p["nick"] in game["accusations"] for p in active_players)
    if all_accused:
        _end_voting(room_code)


def _end_round(room_code):
    """Завершить раунд: ИИ отвечает на все вопросы."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    if not game or game.get("stage_ended"):
        return
    game["stage_ended"] = True
    game["phase"] = "loading"

    is_final = game["round"] >= game["rounds"]

    if is_final:
        broadcast_loading(room_code, True, "Подозреваемый отвечает на последние вопросы...")
    else:
        broadcast_loading(room_code, True, "Подозреваемый обдумывает ответы...")

    socketio.start_background_task(_process_round_task, room_code, is_final)


def _process_round_task(room_code, is_final):
    """Фоновая задача: ИИ отвечает на вопросы раунда."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]

    questions = game["round_questions"]
    if not questions:
        broadcast_loading(room_code, False)
        if is_final:
            _start_voting(room_code)
        else:
            # Если нет вопросов, всё равно предлагаем выбрать факт
            _start_clue_selection(room_code)
        return

    # Формируем сводный вопрос для ИИ ... (остаётся без изменений)
    questions_text = "\n".join([f"- {nick} спрашивает: {q}" for nick, q in questions.items()])
    difficulty = game.get("difficulty", 5)

    user_message = (
        f"Детективы задают тебе следующие вопросы (раунд {game['round']} из {game['rounds']}):\n"
        f"{questions_text}\n\n"
        f"Ответь на каждый вопрос отдельно, обращаясь к детективу по имени. "
        f"Будь {'очень уклончив и запутан' if difficulty > 7 else 'умеренно уклончив' if difficulty > 4 else 'немного нервным и с оговорками'}. "
        f"Формат ответа:\n[Имя детектива]: твой ответ\n..."
    )

    game["chat_history"].append({"role": "user", "content": user_message})
    ai_response = call_ai(game["chat_history"], max_tokens=1200)
    game["chat_history"].append({"role": "assistant", "content": ai_response})

    # Публичная история
    for nick, q in questions.items():
        game["chat_history_public"].append({
            "type": "question",
            "nick": nick,
            "text": q,
            "round": game["round"]
        })
    game["chat_history_public"].append({
        "type": "answer",
        "nick": game["suspect_name"],
        "text": ai_response,
        "round": game["round"]
    })

    # Анализируем ответ на противоречия (без изменений)
    analysis_prompt = (
        f"Проанализируй ответ подозреваемого на противоречия.\n"
        f"Секрет подозреваемого (только для тебя): {game['suspect_secret']}\n"
        f"Известное противоречие: {game.get('suspect_contradiction','')}\n"
        f"Вопросы детективов:\n{questions_text}\n"
        f"Ответ подозреваемого:\n{ai_response}\n\n"
        f"Для каждого детектива оцени, насколько его вопрос был острым и близким к правде (0-100). "
        f"Если вопрос напрямую касается противоречия или секрета — оценка выше 70.\n"
        f"Верни ТОЛЬКО JSON: {{\"scores\": {{\"ник\": число, ...}}, \"caught_contradiction\": [\"ник\", ...], \"hint\": \"подсказка для детективов\"}}"
    )
    analysis_str = call_ai_simple(analysis_prompt, max_tokens=500)
    analysis = {}
    try:
        s = analysis_str.find("{")
        e = analysis_str.rfind("}") + 1
        analysis = json.loads(analysis_str[s:e])
    except:
        analysis = {"scores": {}, "caught_contradiction": [], "hint": ""}

    scores = analysis.get("scores", {})
    caught = analysis.get("caught_contradiction", [])
    hint = analysis.get("hint", "")

    for p in lobby["players"]:
        base_score = scores.get(p["nick"], 0)
        if p["nick"] in caught:
            base_score = max(base_score, 80)
            if p["nick"] not in game["contradictions_found"]:
                game["contradictions_found"].append(p["nick"])
        p["points"] += base_score

    broadcast_loading(room_code, False)

    broadcast_to_room(room_code, "suspect_answer", {
        "suspect_name": game["suspect_name"],
        "answer": ai_response,
        "round": game["round"],
        "scores": scores,
        "caught": caught,
        "hint": hint,
        "questions": dict(questions),
    })

    time.sleep(3)

    if is_final:
        _start_voting(room_code)
    else:
        # После ответа ИИ — сначала мини-игра (если лимит не исчерпан), потом выбор улики
        _start_minigame_phase(room_code)


def _start_voting(room_code):
    """Финальная фаза: игроки выдвигают обвинения."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    game["phase"] = "voting"
    game["accusations"] = {}

    # Формируем карточку подозреваемого для фронтенда
    suspects = [{
        "name": game["suspect_name"],
        "role": game["suspect_role"],
        "emoji": "🕵️",
        "desc": game.get("suspect_personality", ""),
    }]

    broadcast_to_room(room_code, "voting_phase", {
        "suspect_name": game["suspect_name"],
        "suspects": suspects,
        "round": game["round"],
        "time": 90,
    })

    saved_game_id = game["game_id"]

    def timer():
        time.sleep(90)
        current_lobby = lobbies.get(room_code)
        if (current_lobby and current_lobby.get("game") and
                current_lobby["game"].get("game_id") == saved_game_id and
                current_lobby["game"].get("phase") == "voting"):
            _end_voting(room_code)

    socketio.start_background_task(timer)


def _end_voting(room_code):
    """Завершить голосование и подвести итоги."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    if game.get("phase") == "end":
        return
    game["phase"] = "end"

    broadcast_loading(room_code, True, "ИИ оценивает обвинения и раскрывает правду...")
    socketio.start_background_task(_final_verdict_task, room_code)


def _final_verdict_task(room_code):
    """Финальный вердикт: ИИ оценивает обвинения."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]

    accusations_text = "\n".join([
        f"- {nick}: {acc['accusation']} (мотив: {acc.get('motive', 'не указан')})"
        for nick, acc in game["accusations"].items()
    ]) or "Никто не выдвинул обвинений."

    verdict_prompt = (
        f"Ты судья детективной игры. Подведи итоги.\n\n"
        f"Преступление: {game['scenario']}\n"
        f"Подозреваемый: {game['suspect_name']} ({game['suspect_role']})\n"
        f"Настоящий секрет: {game['suspect_secret']}\n"
        f"Алиби: {game.get('suspect_alibi','')}\n"
        f"Противоречие: {game.get('suspect_contradiction','')}\n\n"
        f"Обвинения детективов:\n{accusations_text}\n\n"
        f"Для каждого детектива:\n"
        f"1. Оцени точность обвинения (0-100): насколько близко к правде?\n"
        f"2. Если оценка >70 — детектив раскрыл дело.\n\n"
        f"Верни ТОЛЬКО JSON:\n"
        f"{{\"winners\": [\"ник\", ...], \"verdict_scores\": {{\"ник\": число, ...}}, "
        f"\"full_story\": \"полная история преступления (3-5 предложений)\", "
        f"\"suspect_reaction\": \"финальная реплика подозреваемого после разоблачения\"}}"
    )

    verdict_str = call_ai_simple(verdict_prompt, max_tokens=800)
    verdict = {}
    try:
        s = verdict_str.find("{")
        e = verdict_str.rfind("}") + 1
        verdict = json.loads(verdict_str[s:e])
    except:
        verdict = {
            "winners": [],
            "verdict_scores": {},
            "full_story": "Правда так и осталась нераскрытой...",
            "suspect_reaction": "Вы ничего не докажете!"
        }

    # Финальные очки за обвинение
    for p in lobby["players"]:
        bonus = verdict.get("verdict_scores", {}).get(p["nick"], 0)
        p["points"] += bonus

    broadcast_loading(room_code, False)

    leaderboard = sorted(
        [{"nick": p["nick"], "points": p["points"]} for p in lobby["players"]],
        key=lambda x: x["points"], reverse=True
    )

    broadcast_to_room(room_code, "game_end", {
        "scenario": game["scenario"],
        "suspect_name": game["suspect_name"],
        "suspect_role": game["suspect_role"],
        "suspect_secret": game["suspect_secret"],
        "suspect_alibi": game.get("suspect_alibi", ""),
        "contradiction": game.get("suspect_contradiction", ""),
        "full_story": verdict.get("full_story", ""),
        "suspect_reaction": verdict.get("suspect_reaction", ""),
        "winners": verdict.get("winners", []),
        "solved": len(verdict.get("winners", [])) > 0,   # ← флаг победы
        "contradictions_found": game.get("contradictions_found", []),
        "leaderboard": leaderboard,
    })

    lobby["game"] = None

# ==== CLUE SELECTION PHASE ====
def _start_clue_selection(room_code):
    """Начать фазу выбора факта (улики) для всех детективов."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    if game.get("clue_phase_active"):
        return
    game["clue_phase_active"] = True
    game["phase"] = "clue_selection"
    game["clue_votes"] = {}
    game["clue_phase_responded"] = set()

    if not game["clues"]:
        game["clue_phase_active"] = False
        _start_round(room_code)
        return

    game["clue_phase_end_time"] = time.time() + 20

    # Каждому игроку отправляем список с учётом его уже купленных улик
    for p in lobby["players"]:
        if p.get("spectator") or not p.get("connected"):
            continue
        owned_ids = {c["id"] for c in game["player_clues"].get(p["nick"], [])}
        available = [
            {"id": c["id"], "title": c["title"], "cost": c.get("cost", 10), "owned": c["id"] in owned_ids}
            for c in game["clues"]
        ]
        socketio.emit("clue_selection_phase", {"clues": available, "time_left": 20}, to=p["sid"])

    # Запускаем таймер
    saved_game_id = game["game_id"]

    def timer():
        time.sleep(20)
        current_lobby = lobbies.get(room_code)
        if (current_lobby and current_lobby.get("game") and
                current_lobby["game"].get("game_id") == saved_game_id and
                current_lobby["game"].get("clue_phase_active")):
            _end_clue_selection(room_code)

    socketio.start_background_task(timer)


def _end_clue_selection(room_code):
    """Завершить фазу выбора улик: каждый уже получил свою улику индивидуально."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    if not game.get("clue_phase_active"):
        return
    game["clue_phase_active"] = False

    # Закрываем оверлей у всех, кто ещё не выбрал
    broadcast_to_room(room_code, "clue_phase_ended", {})
    _start_round(room_code)


def _check_clue_phase_complete(room_code):
    """Заканчивает фазу улик досрочно, если все игроки уже ответили."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    if not game or not game.get("clue_phase_active"):
        return
    active = [p for p in lobby["players"] if not p.get("spectator") and p.get("connected")]
    responded = game.get("clue_phase_responded", set())
    if active and all(p["nick"] in responded for p in active):
        _end_clue_selection(room_code)


@socketio.on("skip_clue_vote_done")
def on_skip_clue_vote_done():
    """Игрок закрыл оверлей выбора улики без покупки."""
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game or not game.get("clue_phase_active"):
        return
    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid), None)
    if nick:
        game.setdefault("clue_phase_responded", set()).add(nick)
        _check_clue_phase_complete(room_code)


# ==== MINIGAME PHASE ====
MAX_MINIGAMES_PER_GAME = 2

def _start_minigame_phase(room_code):
    """Чередует мини-игры: 1-я — лупа (улики), 2-я — телефон (свидетели)."""
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    count = game.get("minigame_count", 0)
    if count >= MAX_MINIGAMES_PER_GAME:
        _start_clue_selection(room_code)
        return
    game["minigame_count"] = count + 1
    game["phase"] = "minigame"
    if count == 0:
        broadcast_loading(room_code, True, "Осматриваем место преступления...")
        socketio.start_background_task(_minigame_generate_task, room_code)
    else:
        socketio.start_background_task(_start_phone_minigame, room_code)


def _minigame_generate_task(room_code):
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    mg_data = _generate_magnifying_game(lobby)
    game["minigame"] = {
        "active": True,
        "type": "magnifying_glass",
        "data": mg_data,
        "start_time": time.time(),
        "duration": mg_data["duration"],
    }
    broadcast_loading(room_code, False)
    broadcast_to_room(room_code, "minigame_start", {
        "type": "magnifying_glass",
        "grid": mg_data["grid"],
        "items": mg_data["items_metadata"],
        "duration": mg_data["duration"],
        "lens_size": mg_data["lens_size"],
    })
    saved_game_id = game["game_id"]
    socketio.start_background_task(_minigame_timeout_task, room_code, saved_game_id, mg_data["duration"])


def _minigame_timeout_task(room_code, game_id, duration):
    time.sleep(duration + 2)
    current_lobby = lobbies.get(room_code)
    if (current_lobby and current_lobby.get("game") and
            current_lobby["game"].get("game_id") == game_id and
            current_lobby["game"].get("phase") == "minigame" and
            current_lobby["game"].get("minigame", {}).get("active")):
        _end_minigame(room_code, "timeout")


def _generate_magnifying_game(lobby):
    game = lobby["game"]
    difficulty = game.get("difficulty", 5)
    if difficulty <= 3:
        rows, cols, lens_size, duration = 6, 6, 3, 45
    elif difficulty <= 7:
        rows, cols, lens_size, duration = 8, 8, 2, 60
    else:
        rows, cols, lens_size, duration = 8, 10, 1, 90

    detective_count = sum(1 for p in lobby["players"] if not p.get("spectator") and p.get("connected"))
    num_items = max(1, min(rows * cols, detective_count))
    positions = random.sample([(r, c) for r in range(rows) for c in range(cols)], num_items)

    existing_ids = [c["id"] for c in game["clues"]]
    clues_ref = ", ".join(f"id={c['id']}: {c['title']}" for c in game["clues"][:5])
    prompt = (
        f"Преступление: {game['scenario']}. "
        f"Создай {num_items} предметов-улик для осмотра места преступления. "
        f"Улики в деле (можно ссылаться по id): {clues_ref}. "
        f"Верни ТОЛЬКО JSON-массив без пояснений: "
        f'[{{"name":"название","points":15,"clue_id":null,"description":"подсказка"}}]'
    )
    items_data = []
    try:
        resp = call_ai_simple(prompt, max_tokens=600)
        s, e = resp.find("["), resp.rfind("]") + 1
        if s >= 0 and e > s:
            items_data = json.loads(resp[s:e])
    except Exception as ex:
        print(f"[MINIGAME] AI error: {ex}")
    if not items_data or len(items_data) < num_items:
        items_data = _default_minigame_items(num_items)

    items = {}
    items_metadata = []
    for idx, (pos, d) in enumerate(zip(positions, items_data[:num_items])):
        cid = d.get("clue_id")
        if cid is not None and cid not in existing_ids:
            cid = None
        items[idx] = {
            "name": d.get("name", f"Предмет {idx+1}"),
            "points": max(10, min(25, int(d.get("points", 15)))),
            "clue_id": cid,
            "description": d.get("description", ""),
            "row": pos[0], "col": pos[1],
            "found_by": None,
        }
        items_metadata.append({"id": idx, "name": items[idx]["name"], "row": pos[0], "col": pos[1]})

    return {
        "grid": {"rows": rows, "cols": cols},
        "items": items,
        "duration": duration,
        "lens_size": lens_size,
        "items_metadata": items_metadata,
    }


def _default_minigame_items(num_items):
    pool = [
        {"name": "Окурок", "points": 15, "clue_id": None, "description": "Погасшая сигарета"},
        {"name": "Отпечаток пальца", "points": 20, "clue_id": None, "description": "Чёткий след на поверхности"},
        {"name": "Разорванная записка", "points": 25, "clue_id": None, "description": "Обрывки со следами текста"},
        {"name": "Волос", "points": 10, "clue_id": None, "description": "Одиночный волос на полу"},
        {"name": "Пятно крови", "points": 20, "clue_id": None, "description": "Засохшее пятно"},
        {"name": "Сломанный ключ", "points": 15, "clue_id": None, "description": "Обломок старого ключа"},
        {"name": "Монета", "points": 10, "clue_id": None, "description": "Иностранная монета"},
        {"name": "Нитка", "points": 12, "clue_id": None, "description": "Нитка от дорогого пиджака"},
        {"name": "Перчатка", "points": 18, "clue_id": None, "description": "Одна кожаная перчатка"},
        {"name": "Осколок стекла", "points": 10, "clue_id": None, "description": "Острый осколок"},
        {"name": "Смятый чек", "points": 14, "clue_id": None, "description": "Кассовый чек"},
        {"name": "Флакон духов", "points": 16, "clue_id": None, "description": "Наполовину пустой флакон"},
        {"name": "Пуговица", "points": 10, "clue_id": None, "description": "Оторванная пуговица"},
        {"name": "Фотография", "points": 22, "clue_id": None, "description": "Размытый снимок"},
        {"name": "Нож", "points": 25, "clue_id": None, "description": "Складной нож со следами"},
        {"name": "Телефон", "points": 20, "clue_id": None, "description": "Разбитый смартфон"},
    ]
    if num_items <= len(pool):
        return pool[:num_items]
    return (pool * (num_items // len(pool) + 1))[:num_items]


def _end_minigame(room_code, reason):
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    if not game or not game.get("minigame", {}).get("active"):
        return
    game["minigame"]["active"] = False
    game["phase"] = "clue_selection"
    broadcast_to_room(room_code, "minigame_end", {"reason": reason})
    time.sleep(1)
    _start_clue_selection(room_code)


@socketio.on("minigame_action")
def handle_minigame_action(data):
    """Игрок нашёл предмет лупой."""
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game or game.get("phase") != "minigame":
        return
    mg = game.get("minigame", {})
    if not mg.get("active"):
        return
    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid and not p.get("spectator")), None)
    if not nick:
        return
    try:
        item_id = int(data.get("item_id"))
    except (TypeError, ValueError):
        return
    items = mg.get("data", {}).get("items", {})
    item = items.get(item_id)
    if not item or item.get("found_by"):
        return

    item["found_by"] = nick
    item["found_at"] = time.time()

    reward = item.get("points", 10)
    player = next((p for p in lobby["players"] if p["nick"] == nick), None)
    if player:
        player["points"] += reward

    clue_gained = False
    clue_id = item.get("clue_id")
    if clue_id is not None:
        clue = next((c for c in game["clues"] if c["id"] == clue_id), None)
        if clue:
            player_clues = game["player_clues"].setdefault(nick, [])
            if not any(c["id"] == clue_id for c in player_clues):
                pc = {"id": clue["id"], "title": clue["title"], "content": clue["content"]}
                player_clues.append(pc)
                socketio.emit("clue_revealed", {"clue": pc}, to=sid)
                clue_gained = True

    broadcast_to_room(room_code, "minigame_item_found", {
        "item_id": item_id,
        "found_by": nick,
        "item_name": item["name"],
        "points_gained": reward,
        "clue_gained": clue_gained,
    })
    if player:
        socketio.emit("score_update", {"delta": reward, "points": player["points"]}, to=sid)

    all_found = all(i.get("found_by") for i in items.values())
    if all_found:
        socketio.start_background_task(_end_minigame, room_code, "all_found")


@socketio.on("skip_minigame")
def handle_skip_minigame():
    """Хост пропускает мини-игру."""
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    if not any(p["sid"] == sid and p.get("is_host") for p in lobby["players"]):
        return
    game = lobby.get("game")
    if game and game.get("phase") == "minigame":
        socketio.start_background_task(_end_minigame, room_code, "skipped")


# ==== PHONE MINIGAME (свидетели) ====

def _start_phone_minigame(room_code):
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    nums = [
        f"+7 ({random.randint(900,999)}) {random.randint(100,999)}-{random.randint(10,99)}-{random.randint(10,99)}"
        for _ in range(8)
    ]
    pg_id = time.time()
    game["phone_game"] = {
        "active": True, "numbers": nums, "game_id": pg_id,
        "scores": {p["nick"]: 0 for p in lobby["players"] if not p.get("spectator")},
        "answered": {p["nick"]: -1 for p in lobby["players"] if not p.get("spectator")},
    }
    broadcast_loading(room_code, False)
    broadcast_to_room(room_code, "phone_minigame_start", {"numbers": nums, "duration": 30})
    saved_gid = game["game_id"]

    def timer():
        time.sleep(32)
        cl = lobbies.get(room_code)
        if (cl and cl.get("game") and
                cl["game"].get("game_id") == saved_gid and
                cl["game"].get("phone_game", {}).get("game_id") == pg_id and
                cl["game"]["phone_game"].get("active")):
            _end_phone_minigame(room_code)

    socketio.start_background_task(timer)


def _end_phone_minigame(room_code):
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    pg = game.get("phone_game", {})
    if not pg.get("active"):
        return
    pg["active"] = False
    scores = pg.get("scores", {})
    broadcast_to_room(room_code, "phone_minigame_end", {"scores": scores})
    winner_nick = max(scores, key=scores.get) if scores else None
    winner_score = scores.get(winner_nick, 0) if winner_nick else 0
    if winner_nick and winner_score > 0:
        socketio.start_background_task(_generate_witness_task, room_code, winner_nick)
    else:
        time.sleep(1)
        _start_clue_selection(room_code)


def _generate_witness_task(room_code, winner_nick):
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    broadcast_loading(room_code, True, f"{winner_nick} получает свидетеля...")
    prompt = (
        f"Преступление: {game['scenario']}. Создай свидетеля для детективного расследования. "
        "Верни ТОЛЬКО JSON без пояснений: "
        '{"name":"имя","role":"роль","desc":"описание (1-2 предл.)",'
        '"secret":"что скрывает",'
        '"code_phrase":"КОДОВОЕ СЛОВО (1-2 слова заглавными по-русски, связаны с тайной свидетеля)",'
        '"system_prompt":"ты [имя], [роль]. По делу знаешь: [что знает]. Скрываешь: [secret]. '
        'Отвечай уклончиво по-русски."}'
    )
    witness_id = len(game["witnesses"])
    result_str = call_ai_simple(prompt, max_tokens=500)
    try:
        s, e = result_str.find("{"), result_str.rfind("}") + 1
        r = json.loads(result_str[s:e])
        name = r.get("name", f"Свидетель {witness_id+1}")
        role = r.get("role", "прохожий")
        desc = r.get("desc", "")
        code_phrase = r.get("code_phrase", "ТАЙНА").upper().strip()
        system_prompt = r.get("system_prompt", f"Ты свидетель. Дело: {game['scenario']}. Говори по-русски.")
    except Exception as ex:
        print(f"[WITNESS] AI error: {ex}")
        name = f"Свидетель {witness_id+1}"
        role = "прохожий"
        desc = "Видел кое-что важное"
        code_phrase = "СВИДЕТЕЛЬ"
        system_prompt = f"Ты свидетель. Дело: {game['scenario']}. Говори по-русски."

    visible_indices = _make_code_mask(code_phrase)
    witness = {
        "id": witness_id, "name": name, "role": role, "desc": desc,
        "code_phrase": code_phrase, "code_mask_indices": visible_indices,
        "system_prompt": system_prompt,
        "chat_history": [{"role": "system", "content": system_prompt}],
        "owner_nicks": {winner_nick}, "public": False, "round_questions": {},
    }
    game["witnesses"].append(witness)
    broadcast_loading(room_code, False)
    winner_sid = next((p["sid"] for p in lobby["players"] if p["nick"] == winner_nick), None)
    if winner_sid:
        socketio.emit("witness_unlocked", {
            "id": witness_id, "name": name, "role": role, "desc": desc,
        }, to=winner_sid)
    broadcast_to_room(room_code, "witness_available", {
        "id": witness_id, "winner_nick": winner_nick,
    })
    time.sleep(1)
    _start_clue_selection(room_code)


def _make_code_mask(phrase):
    letters = [i for i, c in enumerate(phrase) if c.isalpha()]
    num_vis = min(4, max(2, len(letters) // 3))
    return random.sample(letters, min(num_vis, len(letters)))


def _build_masked(phrase, visible_indices):
    return "".join(c if (c == " " or i in visible_indices) else "_" for i, c in enumerate(phrase))


@socketio.on("phone_answer")
def handle_phone_answer(data):
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game:
        return
    pg = game.get("phone_game", {})
    if not pg.get("active"):
        return
    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid and not p.get("spectator")), None)
    if not nick:
        return
    idx = int(data.get("index", -1))
    value = str(data.get("value", ""))
    nums = pg.get("numbers", [])
    if idx < 0 or idx >= len(nums):
        return
    if idx <= pg["answered"].get(nick, -1):
        return
    expected = "".join(c for c in nums[idx] if c.isdigit())
    actual   = "".join(c for c in value if c.isdigit())
    if expected == actual:
        pg["scores"][nick] = pg["scores"].get(nick, 0) + 1
        pg["answered"][nick] = idx
        emit("phone_answer_ok", {"index": idx, "score": pg["scores"][nick]})
    else:
        emit("phone_answer_wrong", {"index": idx})


# ==== WITNESS INTERROGATION ====

@socketio.on("start_witness_interrogation")
def handle_start_witness_interrogation(data):
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game:
        return
    wi = game.get("witness_interrogation", {})
    if wi.get("active"):
        emit("error", {"msg": "Допрос свидетеля уже идёт"})
        return
    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid and not p.get("spectator")), None)
    if not nick:
        return
    witness_id = int(data.get("witness_id", -1))
    witness = next((w for w in game["witnesses"] if w["id"] == witness_id), None)
    if not witness:
        return
    if nick not in witness["owner_nicks"] and not witness["public"]:
        emit("error", {"msg": "У вас нет доступа к этому свидетелю"})
        return
    # Проверяем: каждый детектив может допросить свидетеля лишь один раз
    already_done = game.get("witness_interrogated", {}).get(nick, set())
    if witness_id in already_done:
        emit("error", {"msg": f"Вы уже допрашивали этого свидетеля"})
        return
    game.setdefault("witness_interrogated", {}).setdefault(nick, set()).add(witness_id)

    unlocked = set(witness["owner_nicks"])
    if witness["public"]:
        unlocked = {p["nick"] for p in lobby["players"] if not p.get("spectator")}
    masked = _build_masked(witness["code_phrase"], witness["code_mask_indices"])
    game["witness_interrogation"] = {
        "active": True, "witness_id": witness_id, "interrogator_nick": nick,
        "round": 0, "max_rounds": 3, "questions": {},
        "code_phrase": witness["code_phrase"], "code_masked": masked,
        "code_guesses": {}, "unlocked_nicks": unlocked,
        "start_time": time.time(),
    }
    witness["round_questions"] = {}
    for p in lobby["players"]:
        if p.get("spectator") or not p.get("connected"):
            continue
        if p["nick"] in unlocked:
            socketio.emit("witness_interrogation_started", {
                "witness_id": witness_id, "name": witness["name"],
                "role": witness["role"], "desc": witness["desc"],
                "you_can_see": True, "max_rounds": 3, "interrogator": nick,
            }, to=p["sid"])
        else:
            socketio.emit("witness_interrogation_started", {
                "witness_id": witness_id, "you_can_see": False,
                "code_masked": masked, "interrogator": nick,
            }, to=p["sid"])
    socketio.start_background_task(_start_witness_question_phase, room_code)


def _start_witness_question_phase(room_code):
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    wi = game["witness_interrogation"]
    wi["round"] += 1
    wi["questions"] = {}
    unlocked = wi["unlocked_nicks"]
    saved_game_id = game["game_id"]
    saved_wi_round = wi["round"]
    for p in lobby["players"]:
        if p.get("spectator") or not p.get("connected"):
            continue
        if p["nick"] in unlocked:
            socketio.emit("witness_question_phase", {
                "round": wi["round"], "max_rounds": wi["max_rounds"], "time": 30,
            }, to=p["sid"])

    def timer():
        time.sleep(32)
        cl = lobbies.get(room_code)
        if (cl and cl.get("game") and
                cl["game"].get("game_id") == saved_game_id and
                cl["game"].get("witness_interrogation", {}).get("active") and
                cl["game"]["witness_interrogation"]["round"] == saved_wi_round and
                not cl["game"]["witness_interrogation"].get("round_processed")):
            _process_witness_round(room_code)

    socketio.start_background_task(timer)


@socketio.on("submit_witness_question")
def handle_witness_question(data):
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game:
        return
    wi = game.get("witness_interrogation", {})
    if not wi.get("active"):
        return
    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid and not p.get("spectator")), None)
    if not nick or nick not in wi["unlocked_nicks"]:
        return
    q = data.get("question", "").strip()[:300]
    if not q or nick in wi["questions"]:
        return
    wi["questions"][nick] = q
    for p in lobby["players"]:
        if p["nick"] in wi["unlocked_nicks"] and p.get("connected"):
            socketio.emit("witness_player_asked", {"nick": nick, "question": q}, to=p["sid"])
    active_unlocked = [p for p in lobby["players"]
                       if p["nick"] in wi["unlocked_nicks"] and p.get("connected") and not p.get("spectator")]
    if all(p["nick"] in wi["questions"] for p in active_unlocked):
        socketio.start_background_task(_process_witness_round, room_code)


def _process_witness_round(room_code):
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    wi = game["witness_interrogation"]
    if not wi.get("active") or wi.get("round_processed"):
        return
    wi["round_processed"] = True
    witness = next((w for w in game["witnesses"] if w["id"] == wi["witness_id"]), None)
    if not witness:
        return
    questions = wi["questions"]
    if questions:
        difficulty = game.get("difficulty", 5)
        questions_text = "\n".join(f"- {n} спрашивает: {q}" for n, q in questions.items())
        user_message = (
            f"Детективы задают тебе вопросы (раунд допроса {wi['round']} из {wi['max_rounds']}):\n"
            f"{questions_text}\n\n"
            f"Ответь на каждый вопрос СТРОГО ОТДЕЛЬНО, обращаясь к детективу по имени. "
            f"Отвечай только тем людям, чьи имена перечислены выше — не придумывай других. "
            f"Будь {'очень осторожен и уклончив' if difficulty > 7 else 'слегка нервным и уклончивым' if difficulty > 4 else 'напуган, иногда проговариваешься'}. "
            f"Формат ответа (строго по одному блоку на каждого детектива из списка выше):\n"
            f"[Имя детектива]: твой ответ\n..."
        )
        witness["chat_history"].append({"role": "user", "content": user_message})
        ai_resp = call_ai(witness["chat_history"], max_tokens=600)
        witness["chat_history"].append({"role": "assistant", "content": ai_resp})
        for p in lobby["players"]:
            if p["nick"] in wi["unlocked_nicks"] and p.get("connected"):
                socketio.emit("witness_answer", {
                    "name": witness["name"], "answer": ai_resp,
                    "round": wi["round"], "questions": dict(questions),
                }, to=p["sid"])
    wi["round_processed"] = False
    if wi["round"] >= wi["max_rounds"]:
        time.sleep(3)
        _end_witness_interrogation(room_code)
    else:
        time.sleep(2)
        _start_witness_question_phase(room_code)


def _end_witness_interrogation(room_code):
    lobby = lobbies.get(room_code)
    if not lobby:
        return
    game = lobby["game"]
    wi = game.get("witness_interrogation", {})
    if not wi.get("active"):
        return
    wi["active"] = False
    # Продлеваем stage_end_time на длительность допроса
    duration = time.time() - wi.get("start_time", time.time())
    if game.get("stage_end_time"):
        game["stage_end_time"] += duration
    remaining = max(0, int(game.get("stage_end_time", 0) - time.time()))
    broadcast_to_room(room_code, "witness_interrogation_ended", {
        "code_phrase": wi["code_phrase"],
        "remaining_time": remaining,
    })


@socketio.on("guess_code_phrase")
def handle_guess_code_phrase(data):
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game:
        return
    wi = game.get("witness_interrogation", {})
    if not wi.get("active"):
        return
    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid), None)
    if not nick or nick in wi["unlocked_nicks"] or nick in wi["code_guesses"]:
        return
    guess = data.get("guess", "").strip().upper()
    wi["code_guesses"][nick] = guess
    if guess == wi["code_phrase"].upper():
        wi["unlocked_nicks"].add(nick)
        witness = next((w for w in game["witnesses"] if w["id"] == wi["witness_id"]), None)
        chat_log = [{"role": m["role"], "content": m["content"]}
                    for m in (witness["chat_history"][1:] if witness else [])]
        emit("witness_code_correct", {
            "witness_id": wi["witness_id"],
            "name": witness["name"] if witness else "",
            "chat_log": chat_log,
        })
    else:
        emit("witness_code_wrong", {})


@socketio.on("publish_witness")
def handle_publish_witness(data):
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game:
        return
    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid), None)
    if not nick:
        return
    witness_id = int(data.get("witness_id", -1))
    witness = next((w for w in game["witnesses"] if w["id"] == witness_id), None)
    if not witness or nick not in witness["owner_nicks"]:
        return
    witness["public"] = True
    broadcast_to_room(room_code, "witness_published", {
        "id": witness_id, "name": witness["name"],
        "role": witness["role"], "desc": witness["desc"], "published_by": nick,
    })


@socketio.on("submit_clue_vote")
def on_submit_clue_vote(data):
    """Игрок выбирает улику для личного изучения."""
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game or game.get("phase") != "clue_selection" or not game.get("clue_phase_active"):
        return

    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid and not p.get("spectator")), None)
    if not nick:
        return

    clue_id = data.get("clue_id")
    clue = next((c for c in game["clues"] if c["id"] == clue_id), None)
    if not clue:
        return

    # Проверяем, нет ли уже этой улики у игрока
    player_clues = game["player_clues"].setdefault(nick, [])
    if any(c["id"] == clue_id for c in player_clues):
        emit("error", {"msg": "У вас уже есть эта улика"})
        return

    # Вычитаем очки за улику
    cost = clue.get("cost", 10)
    player = next((p for p in lobby["players"] if p["nick"] == nick), None)
    if player:
        player["points"] = max(0, player["points"] - cost)

    # Сохраняем улику у игрока
    player_clue = {"id": clue["id"], "title": clue["title"], "content": clue["content"]}
    player_clues.append(player_clue)

    # Отправляем улику только этому игроку
    emit("clue_revealed", {"clue": player_clue, "cost": cost})

    # Отправляем обновление счёта этому игроку
    emit("score_update", {
        "delta": -cost,
        "points": player["points"] if player else 0
    })

    broadcast_to_room(room_code, "clue_vote_update", {"nick": nick, "clue_id": clue_id})
    game.setdefault("clue_phase_responded", set()).add(nick)
    _check_clue_phase_complete(room_code)


@socketio.on("publish_clue")
def on_publish_clue(data):
    """Игрок публикует улику — она становится видна всем."""
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    game = lobby.get("game")
    if not game:
        return

    nick = next((p["nick"] for p in lobby["players"] if p["sid"] == sid), None)
    if not nick:
        return

    clue_id = data.get("clue_id")
    clue = next((c for c in game.get("player_clues", {}).get(nick, []) if c["id"] == clue_id), None)
    if not clue:
        return

    broadcast_to_room(room_code, "clue_published", {
        "clue": {"id": clue["id"], "title": clue["title"], "content": clue["content"]},
        "published_by": nick
    })


# ==== DISCONNECT / RECONNECT ====

@socketio.on("disconnect")
def on_disconnect():
    sid = request.sid
    room_code = player_room.pop(sid, None)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    for p in lobby["players"]:
        if p["sid"] == sid:
            p["connected"] = False
            break
    connected = [p for p in lobby["players"] if p.get("connected")]
    if not connected:
        del lobbies[room_code]
        print(f"[LOBBY] Комната {room_code} удалена")
        return
    if not any(p.get("is_host") and p.get("connected") for p in lobby["players"]):
        for p in lobby["players"]:
            if p.get("connected"):
                p["is_host"] = True
                break
    _broadcast_lobby_update(room_code)


@socketio.on("check_player")
def on_check_player(data):
    player_id = data.get("playerId")
    room_code = data.get("roomCode")
    if room_code and room_code in lobbies:
        for p in lobbies[room_code]["players"]:
            if p.get("id") == player_id:
                emit("player_check_result", {"exists": True, "nick": p["nick"], "roomCode": room_code})
                return
    emit("player_check_result", {"exists": False})


@socketio.on("restart_game")
def on_restart():
    sid = request.sid
    room_code = player_room.get(sid)
    if not room_code or room_code not in lobbies:
        return
    lobby = lobbies[room_code]
    lobby["game"] = None
    for p in lobby["players"]:
        p["points"] = 0
    broadcast_to_room(room_code, "game_reset", {})
    _broadcast_lobby_update(room_code)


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
    else:
        if not any(p.get("is_host") for p in lobby["players"]):
            lobby["players"][0]["is_host"] = True
        _broadcast_lobby_update(room_code)
    emit("lobby_exited", {})


# ==== FRONTEND ====


@app.route("/")
def index():
    return render_template('detective.html')

@app.route("/api/lobby/<room_code>")
def api_lobby_info(room_code):
    if room_code in lobbies:
        players = [p["nick"] for p in lobbies[room_code]["players"] if p.get("connected")]
        return {
            "exists": True,
            "players": players,
            "game_started": lobbies[room_code].get("game") is not None
        }
    return {"exists": False}, 404


if __name__ == "__main__":
    print("=== Detective vs AI v1.0 (background tasks + reconnect) ЗАПУЩЕН ===")
    print("http://localhost:5004")
    socketio.run(app, host="0.0.0.0", port=5004, debug=False)