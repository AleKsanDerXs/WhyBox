# launcher.py — WH?Box Launcher v2.0
# Отслеживает статус игровых серверов с интервалом, позволяет войти в игру кликом

import os
from flask import Flask, render_template_string, jsonify
import requests as req_lib

app = Flask(__name__)

# ─── Конфигурация игр ───────────────────────────────────────────────────────
GAMES = {
    "detective": {
        "id": "detective",
        "name": "Детектив против ИИ",
        "emoji": "🕵️",
        "desc": "Допрашивай подозреваемого ИИ и раскрывай преступление вместе с командой",
        "url": "http://localhost:5004",
        "health_url": "http://localhost:5004/",
        "color_from": "#c9a84c",
        "color_to": "#a8893a",
        "bg": "#1c1a14",
        "border": "#3d3520",
        "tags": ["Детектив", "Мультиплеер", "ИИ"],
    },
    "dungeon": {
        "id": "dungeon",
        "name": "Dungeon Game",
        "emoji": "⚔️",
        "desc": "Кооперативный данжен-кроулер: создавай способности с помощью ИИ и побеждай врагов вместе с напарником",
        "url": "http://localhost:5008",
        "health_url": "http://localhost:5008/",
        "color_from": "#60a5fa",
        "color_to": "#2563eb",
        "bg": "#0d1525",
        "border": "#1e3a5f",
        "tags": ["Экшн", "Кооператив", "ИИ"],
    },
    "secret": {
        "id": "secret",
        "name": "Секрет ИИ",
        "emoji": "🔐",
        "desc": "Выпытай секретный пароль у нейросети за ограниченное число раундов",
        "url": "http://localhost:5002",
        "health_url": "http://localhost:5002/",
        "color_from": "#a855f7",
        "color_to": "#7c3aed",
        "bg": "#1a1025",
        "border": "#4c1d95",
        "tags": ["Угадайка", "Мультиплеер", "ИИ"],
    },
    "guesser": {
        "id": "guesser",
        "name": "AI-Угадайка",
        "emoji": "🧩",
        "desc": "ИИ собирает объект или существо деталь за деталью — угадай, что это, раньше всех",
        "url": "http://localhost:5005",
        "health_url": "http://localhost:5005/",
        "color_from": "#34d399",
        "color_to": "#059669",
        "bg": "#0d1f18",
        "border": "#064e3b",
        "tags": ["Угадайка", "Мультиплеер", "ИИ"],
    },
    "whoisai": {
        "id": "whoisai",
        "name": "Кто ИИ?",
        "emoji": "🤖",
        "desc": "Многопользовательская игра: Угадыватель должен вычислить ИИ-бота среди настоящих игроков",
        "url": "http://localhost:5001",
        "health_url": "http://localhost:5001/",
        "color_from": "#f97316",
        "color_to": "#c2410c",
        "bg": "#1c1208",
        "border": "#431407",
        "tags": ["Детектив", "Мультиплеер", "ИИ"],
    },
    "imaginator": {
        "id": "imaginator",
        "name": "AI-Воображатор",
        "emoji": "🎨",
        "desc": "ИИ создаёт HTML-макет сайта по скрытой теме — угадай тему раньше остальных игроков",
        "url": "http://localhost:5006",
        "health_url": "http://localhost:5006/",
        "color_from": "#22c55e",
        "color_to": "#15803d",
        "bg": "#0a1a10",
        "border": "#14532d",
        "tags": ["Угадайка", "Мультиплеер", "ИИ"],
    },
    
}

# ─── API: статус игр ─────────────────────────────────────────────────────────
@app.route("/api/status")
def api_status():
    result = {}
    for gid, game in GAMES.items():
        try:
            r = req_lib.get(game["health_url"], timeout=2)
            online = r.status_code < 500
        except Exception:
            online = False
        result[gid] = {"online": online}
    return jsonify(result)

# ─── Главная страница ─────────────────────────────────────────────────────────
@app.route("/")
def launcher():
    return render_template_string(HTML_LAUNCHER, games=GAMES)


HTML_LAUNCHER = """<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <title>WH?Box — Лаунчер</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <style>
        body { background: radial-gradient(ellipse at top, #111827 0%, #0a0a0f 80%); min-height: 100vh; }

        .game-card {
            position: relative;
            cursor: pointer;
            transition: transform 0.25s ease, box-shadow 0.25s ease;
            border-radius: 1.25rem;
            overflow: hidden;
        }
        .game-card:hover { transform: translateY(-6px); }
        .game-card.online:hover { box-shadow: 0 0 32px rgba(255,255,255,0.08); }
        .game-card.offline { opacity: 0.55; cursor: not-allowed; }

        .status-badge {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 3px 12px;
            border-radius: 999px;
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
        }
        .status-dot {
            width: 8px; height: 8px;
            border-radius: 50%;
            flex-shrink: 0;
        }
        .status-dot.online  { background: #22c55e; box-shadow: 0 0 6px #22c55e; animation: pulse-green 1.5s infinite; }
        .status-dot.offline { background: #ef4444; }
        .status-dot.checking { background: #f59e0b; animation: pulse-amber 1s infinite; }

        @keyframes pulse-green {
            0%, 100% { opacity: 1; transform: scale(1); }
            50%       { opacity: 0.6; transform: scale(0.75); }
        }
        @keyframes pulse-amber {
            0%, 100% { opacity: 1; }
            50%       { opacity: 0.4; }
        }

        .tag {
            display: inline-block;
            padding: 2px 10px;
            border-radius: 999px;
            font-size: 0.7rem;
            font-weight: 600;
            letter-spacing: 0.04em;
            background: rgba(255,255,255,0.07);
            color: #9ca3af;
            border: 1px solid rgba(255,255,255,0.1);
        }

        .enter-btn {
            width: 100%;
            padding: 0.75rem 1.5rem;
            border-radius: 0.75rem;
            font-weight: 700;
            font-size: 1rem;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            transition: all 0.2s;
            border: none;
            cursor: pointer;
        }
        .enter-btn:disabled { opacity: 0.4; cursor: not-allowed; }
        .enter-btn:not(:disabled):hover { filter: brightness(1.15); transform: translateY(-1px); }

        .refresh-btn {
            background: rgba(255,255,255,0.06);
            border: 1px solid rgba(255,255,255,0.12);
            color: #9ca3af;
            padding: 6px 16px;
            border-radius: 8px;
            font-size: 0.8rem;
            cursor: pointer;
            transition: all 0.2s;
        }
        .refresh-btn:hover { background: rgba(255,255,255,0.12); color: #e5e7eb; }

        .last-check { font-size: 0.72rem; color: #4b5563; }

        /* Анимация появления карточек */
        .game-card { animation: fadeUp 0.4s ease both; }
        .game-card:nth-child(2) { animation-delay: 0.1s; }
        @keyframes fadeUp {
            from { opacity: 0; transform: translateY(20px); }
            to   { opacity: 1; transform: translateY(0); }
        }
    </style>
</head>
<body class="text-white">

<div class="max-w-5xl mx-auto px-4 py-12">

    <!-- Заголовок -->
    <div class="text-center mb-12">
        <h1 class="text-5xl font-extrabold bg-clip-text text-transparent bg-gradient-to-r from-green-400 to-emerald-300 mb-3">
            WH?Box
        </h1>
        <p class="text-zinc-400 text-lg">Выбери игру и присоединяйся</p>
        <div class="flex items-center justify-center gap-3 mt-4">
            <button class="refresh-btn" onclick="checkStatus()">🔄 Обновить статус</button>
            <span class="last-check" id="last-check-text">Проверка...</span>
        </div>
    </div>

    <!-- Сетка игр -->
    <div class="grid md:grid-cols-2 gap-8" id="games-grid">

        <!-- Детектив против ИИ -->
        <div class="game-card offline" id="card-detective"
             style="background: #1c1a14; border: 2px solid #3d3520;"
             onclick="enterGame('detective')">
            <div class="p-7">
                <div class="flex items-start justify-between mb-4">
                    <div class="text-5xl">🕵️</div>
                    <div class="status-badge" id="badge-detective"
                         style="background: rgba(239,68,68,0.15); color: #f87171; border: 1px solid rgba(239,68,68,0.3);">
                        <span class="status-dot offline" id="dot-detective"></span>
                        <span id="badge-text-detective">Офлайн</span>
                    </div>
                </div>
                <h2 class="text-2xl font-bold mb-2" style="color: #c9a84c;">Детектив против ИИ</h2>
                <p class="text-zinc-400 text-sm leading-relaxed mb-4">
                    Допрашивай подозреваемого ИИ и раскрывай преступление вместе с командой
                </p>
                <div class="flex flex-wrap gap-2 mb-6">
                    <span class="tag">Детектив</span>
                    <span class="tag">Мультиплеер</span>
                    <span class="tag">ИИ</span>
                </div>
                <button class="enter-btn" id="btn-detective" disabled
                        style="background: linear-gradient(135deg, #c9a84c, #a8893a); color: #0f0e0c;"
                        onclick="event.stopPropagation(); enterGame('detective')">
                    🚪 Войти в игру
                </button>
            </div>
        </div>

        <!-- Dungeon Game -->
        <div class="game-card offline" id="card-dungeon"
             style="background: #0d1525; border: 2px solid #1e3a5f;"
             onclick="enterGame('dungeon')">
            <div class="p-7">
                <div class="flex items-start justify-between mb-4">
                    <div class="text-5xl">⚔️</div>
                    <div class="status-badge" id="badge-dungeon"
                         style="background: rgba(239,68,68,0.15); color: #f87171; border: 1px solid rgba(239,68,68,0.3);">
                        <span class="status-dot offline" id="dot-dungeon"></span>
                        <span id="badge-text-dungeon">Офлайн</span>
                    </div>
                </div>
                <h2 class="text-2xl font-bold mb-2" style="color: #60a5fa;">Dungeon Game</h2>
                <p class="text-zinc-400 text-sm leading-relaxed mb-4">
                    Кооперативный данжен-кроулер: создавай способности с помощью ИИ и побеждай врагов вместе с напарником
                </p>
                <div class="flex flex-wrap gap-2 mb-6">
                    <span class="tag">Экшн</span>
                    <span class="tag">Кооператив</span>
                    <span class="tag">ИИ</span>
                </div>
                <button class="enter-btn" id="btn-dungeon" disabled
                        style="background: linear-gradient(135deg, #60a5fa, #2563eb); color: #fff;"
                        onclick="event.stopPropagation(); enterGame('dungeon')">
                    🚪 Войти в игру
                </button>
            </div>
        </div>

        <!-- Секрет ИИ -->
        <div class="game-card offline" id="card-secret"
             style="background: #1a1025; border: 2px solid #4c1d95;"
             onclick="enterGame('secret')">
            <div class="p-7">
                <div class="flex items-start justify-between mb-4">
                    <div class="text-5xl">🔐</div>
                    <div class="status-badge" id="badge-secret"
                         style="background: rgba(239,68,68,0.15); color: #f87171; border: 1px solid rgba(239,68,68,0.3);">
                        <span class="status-dot offline" id="dot-secret"></span>
                        <span id="badge-text-secret">Офлайн</span>
                    </div>
                </div>
                <h2 class="text-2xl font-bold mb-2" style="color: #a855f7;">Секрет ИИ</h2>
                <p class="text-zinc-400 text-sm leading-relaxed mb-4">
                    Выпытай секретный пароль у нейросети за ограниченное число раундов
                </p>
                <div class="flex flex-wrap gap-2 mb-6">
                    <span class="tag">Угадайка</span>
                    <span class="tag">Мультиплеер</span>
                    <span class="tag">ИИ</span>
                </div>
                <button class="enter-btn" id="btn-secret" disabled
                        style="background: linear-gradient(135deg, #a855f7, #7c3aed); color: #fff;"
                        onclick="event.stopPropagation(); enterGame('secret')">
                    🚪 Войти в игру
                </button>
            </div>
        </div>

        <!-- AI-Угадайка -->
        <div class="game-card offline" id="card-guesser"
             style="background: #0d1f18; border: 2px solid #064e3b;"
             onclick="enterGame('guesser')">
            <div class="p-7">
                <div class="flex items-start justify-between mb-4">
                    <div class="text-5xl">🧩</div>
                    <div class="status-badge" id="badge-guesser"
                         style="background: rgba(239,68,68,0.15); color: #f87171; border: 1px solid rgba(239,68,68,0.3);">
                        <span class="status-dot offline" id="dot-guesser"></span>
                        <span id="badge-text-guesser">Офлайн</span>
                    </div>
                </div>
                <h2 class="text-2xl font-bold mb-2" style="color: #34d399;">AI-Угадайка</h2>
                <p class="text-zinc-400 text-sm leading-relaxed mb-4">
                    ИИ собирает объект или существо деталь за деталью — угадай, что это, раньше всех
                </p>
                <div class="flex flex-wrap gap-2 mb-6">
                    <span class="tag">Угадайка</span>
                    <span class="tag">Мультиплеер</span>
                    <span class="tag">ИИ</span>
                </div>
                <button class="enter-btn" id="btn-guesser" disabled
                        style="background: linear-gradient(135deg, #34d399, #059669); color: #0a1f14;"
                        onclick="event.stopPropagation(); enterGame('guesser')">
                    🚪 Войти в игру
                </button>
            </div>
        </div>

        <!-- Кто ИИ? -->
        <div class="game-card offline" id="card-whoisai"
             style="background: #1c1208; border: 2px solid #431407;"
             onclick="enterGame('whoisai')">
            <div class="p-7">
                <div class="flex items-start justify-between mb-4">
                    <div class="text-5xl">🤖</div>
                    <div class="status-badge" id="badge-whoisai"
                         style="background: rgba(239,68,68,0.15); color: #f87171; border: 1px solid rgba(239,68,68,0.3);">
                        <span class="status-dot offline" id="dot-whoisai"></span>
                        <span id="badge-text-whoisai">Офлайн</span>
                    </div>
                </div>
                <h2 class="text-2xl font-bold mb-2" style="color: #f97316;">Кто ИИ?</h2>
                <p class="text-zinc-400 text-sm leading-relaxed mb-4">
                    Многопользовательская игра: Угадыватель должен вычислить ИИ-бота среди настоящих игроков
                </p>
                <div class="flex flex-wrap gap-2 mb-6">
                    <span class="tag">Детектив</span>
                    <span class="tag">Мультиплеер</span>
                    <span class="tag">ИИ</span>
                </div>
                <button class="enter-btn" id="btn-whoisai" disabled
                        style="background: linear-gradient(135deg, #f97316, #c2410c); color: #fff;"
                        onclick="event.stopPropagation(); enterGame('whoisai')">
                    🚪 Войти в игру
                </button>
            </div>
        </div>

        <!-- AI-Воображатор -->
        <div class="game-card offline" id="card-imaginator"
             style="background: #0a1a10; border: 2px solid #14532d;"
             onclick="enterGame('imaginator')">
            <div class="p-7">
                <div class="flex items-start justify-between mb-4">
                    <div class="text-5xl">🎨</div>
                    <div class="status-badge" id="badge-imaginator"
                         style="background: rgba(239,68,68,0.15); color: #f87171; border: 1px solid rgba(239,68,68,0.3);">
                        <span class="status-dot offline" id="dot-imaginator"></span>
                        <span id="badge-text-imaginator">Офлайн</span>
                    </div>
                </div>
                <h2 class="text-2xl font-bold mb-2" style="color: #22c55e;">AI-Воображатор</h2>
                <p class="text-zinc-400 text-sm leading-relaxed mb-4">
                    ИИ создаёт HTML-макет сайта по скрытой теме — угадай тему раньше остальных игроков
                </p>
                <div class="flex flex-wrap gap-2 mb-6">
                    <span class="tag">Угадайка</span>
                    <span class="tag">Мультиплеер</span>
                    <span class="tag">ИИ</span>
                </div>
                <button class="enter-btn" id="btn-imaginator" disabled
                        style="background: linear-gradient(135deg, #22c55e, #15803d); color: #fff;"
                        onclick="event.stopPropagation(); enterGame('imaginator')">
                    🚪 Войти в игру
                </button>
            </div>
        </div>


    </div>

    <!-- Подсказка -->
    <p class="text-center text-zinc-600 text-sm mt-10">
        Статус обновляется каждые 10 секунд. Кликни по карточке или кнопке, чтобы открыть игру.
    </p>
</div>

<script>
    const GAME_URLS = {
        detective: 'http://localhost:5004',
        secret:    'http://localhost:5002',
        guesser:   'http://localhost:5005',
        whoisai:   'http://localhost:5001',
        dungeon:     'http://localhost:5008',
        imaginator:  'http://localhost:5006',
    };

    // Состояние статусов
    const gameStatus = { detective: null, secret: null, guesser: null, whoisai: null, dungeon: null, imaginator: null };

    function setChecking(gameId) {
        const dot   = document.getElementById('dot-' + gameId);
        const badge = document.getElementById('badge-' + gameId);
        const text  = document.getElementById('badge-text-' + gameId);
        dot.className   = 'status-dot checking';
        badge.style.background = 'rgba(245,158,11,0.15)';
        badge.style.color      = '#fbbf24';
        badge.style.border     = '1px solid rgba(245,158,11,0.3)';
        text.textContent = 'Проверка...';
    }

    function applyStatus(gameId, online) {
        gameStatus[gameId] = online;
        const card  = document.getElementById('card-' + gameId);
        const dot   = document.getElementById('dot-' + gameId);
        const badge = document.getElementById('badge-' + gameId);
        const text  = document.getElementById('badge-text-' + gameId);
        const btn   = document.getElementById('btn-' + gameId);

        if (online) {
            card.classList.remove('offline');
            card.classList.add('online');
            dot.className   = 'status-dot online';
            badge.style.background = 'rgba(34,197,94,0.15)';
            badge.style.color      = '#4ade80';
            badge.style.border     = '1px solid rgba(34,197,94,0.3)';
            text.textContent = 'Онлайн';
            btn.disabled = false;
        } else {
            card.classList.add('offline');
            card.classList.remove('online');
            dot.className   = 'status-dot offline';
            badge.style.background = 'rgba(239,68,68,0.15)';
            badge.style.color      = '#f87171';
            badge.style.border     = '1px solid rgba(239,68,68,0.3)';
            text.textContent = 'Офлайн';
            btn.disabled = true;
        }
    }

    async function checkStatus() {
        // Показываем «проверка» для всех
        ['detective', 'secret', 'guesser', 'whoisai', 'dungeon', 'imaginator'].forEach(setChecking);
        document.getElementById('last-check-text').textContent = 'Проверяем...';

        try {
            const resp = await fetch('/api/status');
            const data = await resp.json();
            for (const [gameId, info] of Object.entries(data)) {
                applyStatus(gameId, info.online);
            }
        } catch (e) {
            // Если лаунчер сам недоступен — помечаем всё офлайн
            ['detective', 'secret', 'guesser', 'whoisai', 'dungeon', 'imaginator'].forEach(id => applyStatus(id, false));
        }

        const now = new Date();
        document.getElementById('last-check-text').textContent =
            'Последняя проверка: ' + now.toLocaleTimeString('ru-RU');
    }

    function enterGame(gameId) {
        if (!gameStatus[gameId]) {
            // Игра офлайн — показываем подсказку
            showToast('⚠️ Игра сейчас недоступна. Запустите сервер и попробуйте снова.', '#ef4444');
            return;
        }
        window.open(GAME_URLS[gameId], '_blank');
    }

    // Тост-уведомление
    function showToast(msg, color = '#22c55e') {
        const el = document.createElement('div');
        el.style.cssText = `
            position: fixed; bottom: 24px; right: 24px; z-index: 9999;
            background: #1f2937; border: 1px solid ${color}44;
            color: #e5e7eb; padding: 12px 20px; border-radius: 12px;
            font-size: 0.9rem; box-shadow: 0 4px 24px rgba(0,0,0,0.5);
            transform: translateX(120%); transition: transform 0.3s ease;
        `;
        el.textContent = msg;
        document.body.appendChild(el);
        setTimeout(() => el.style.transform = 'translateX(0)', 10);
        setTimeout(() => {
            el.style.transform = 'translateX(120%)';
            setTimeout(() => el.remove(), 350);
        }, 3500);
    }

    // Первая проверка при загрузке
    checkStatus();

    // Автоматическая проверка каждые 10 секунд
    setInterval(checkStatus, 10000);
</script>
</body>
</html>
"""


if __name__ == "__main__":
    print("=== WH?Box Лаунчер v2.0 ===")
    print("Откройте: http://localhost:50001")
    print("Игры:")
    print("  🕵️  Детектив против ИИ → http://localhost:5004")
    print("  🔐  Секрет ИИ          → http://localhost:5002")
    print("  🧩  AI-Угадайка        → http://localhost:5005")
    print("  🤖  Кто ИИ?            → http://localhost:5001")
    print("  🎨  AI-Воображатор     → http://localhost:5006")
    print("  ⚔️   Dungeon Game       → http://localhost:5008")
    app.run(host="0.0.0.0", port=50001, debug=False)
