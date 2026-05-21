import os
from dotenv import load_dotenv

load_dotenv()

# AI
AI_API_URL = "https://api.groq.com/openai/v1/chat/completions"
AI_API_KEY = os.getenv("GROQ_API_KEY", "YOUR_GROQ_API_KEY")
AI_MODEL   = "llama-3.1-8b-instant"

# Grid
GRID_COLS = 10
GRID_ROWS = 8

# Game rules
MAX_ABILITIES    = 4
ACTIONS_PER_TURN = 4
WIN_SCORE        = 10_000
BASE_PLAYER_HP   = 100
BASE_PLAYER_ARMOR = 5

# NPC turn settings
NPC_ACTIONS_PER_TURN = 3     # действий каждого врага за его ход (1–5)
NPC_THINK_DELAY      = 0.70  # сек. "размышления" перед действиями врага
NPC_ATTACK_DELAY     = 0.85  # сек. после атаки (время анимации снаряда)
NPC_MOVE_DELAY       = 0.40  # сек. после движения
SUMMON_ACTIONS_PER_TURN = 2   # actions per summoned entity per NPC turn

BOSS_EVERY_N_LEVELS = 3        # boss appears every 3rd level (level 3, 6, 9...)
BOSS_SCORE_REWARD   = 1000     # base score reward multiplier for boss

# Ability budget formula:  base + level*12 - min(score//500, 40)
BUDGET_BASE     = 100
BUDGET_PER_LVL  = 12
BUDGET_SCORE_CAP = 40

# Score rewards
SCORE_PER_ENEMY_KILL = 150    # base, multiplied by enemy level
SCORE_ROOM_CLEAR     = 500
SCORE_BONUS_ACTIONS  = 20     # per leftover action on room clear

# Difficulty multipliers (enemy HP/damage)
DIFFICULTY = {
    "easy":   {"hp": 0.7,  "dmg": 0.7,  "count_mod": -1},
    "normal": {"hp": 1.0,  "dmg": 1.0,  "count_mod":  0},
    "hard":   {"hp": 1.4,  "dmg": 1.3,  "count_mod":  1},
}

# Element colors (for frontend particles)
ELEMENT_COLORS = {
    "fire":      "#ff5722",
    "ice":       "#64b5f6",
    "lightning": "#ffeb3b",
    "physical":  "#9e9e9e",
    "poison":    "#76ff03",
    "heal":      "#69f0ae",
}
