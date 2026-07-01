import asyncio
import logging
import random
import aiosqlite
import os
import tempfile
import requests
import traceback
from datetime import datetime, timedelta
from io import BytesIO

import matplotlib
matplotlib.use('Agg')  # Headless режим
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import numpy as np
from PIL import Image, ImageFont, ImageDraw

from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton, FSInputFile
)
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder

# ==================== КОНФИГУРАЦИЯ ====================
BOT_TOKEN = "8342407843:AAGi_e-DmYarz8DsVWxqKs1O3xGS7mbh5Oo"
CHANNEL_USERNAME = "@testhp404bot"
SHOP_BOT = "@hp404shopbot"
CHAT_LINK = "https://t.me/hpfaceitchat"
NEWS_CHANNEL = "@hp404news"
LEADER_USERNAME = "nelinner"
DB_NAME = "faceit.db"

MAPS = ["Dune", "Province", "Sandstone", "Hanami", "Rust", "Prison", "Breeze",
        "Bridge", "Pool", "Cableway", "Pipeline", "Village", "Arena"]

MAP_IMAGES = {
    "Dune": "https://i.ibb.co/qYRzXhvH/dune.png",
    "Province": "https://i.ibb.co/rfm56cRm/province.png",
    "Sandstone": "https://i.ibb.co/5W8tW0D1/sandstone.png",
    "Hanami": "https://i.ibb.co/Y7zNwp6r/hanami.png",
    "Rust": "https://i.ibb.co/gLyjnXQ8/rust.png",
    "Prison": "https://i.ibb.co/QF6ZL1ww/prison.png",
    "Breeze": "https://i.ibb.co/7J66n9dN/breeze.png",
    "Bridge": "https://i.ibb.co/qYRzXhvH/dune.png",
    "Pool": "https://i.ibb.co/rfm56cRm/province.png",
    "Cableway": "https://i.ibb.co/5W8tW0D1/sandstone.png",
    "Pipeline": "https://i.ibb.co/Y7zNwp6r/hanami.png",
    "Village": "https://i.ibb.co/gLyjnXQ8/rust.png",
    "Arena": "https://i.ibb.co/7J66n9dN/breeze.png"
}

# ==================== БАЗА ДАННЫХ ====================
async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                nickname TEXT,
                game_id TEXT,
                elo INTEGER DEFAULT 1000
            );
            CREATE TABLE IF NOT EXISTS admins (
                user_id INTEGER PRIMARY KEY,
                role TEXT DEFAULT 'admin'
            );
            CREATE TABLE IF NOT EXISTS bans (
                user_id INTEGER PRIMARY KEY,
                reason TEXT,
                banned_until TEXT
            );
            CREATE TABLE IF NOT EXISTS lobbies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                host_id INTEGER,
                format TEXT,
                map TEXT,
                status TEXT DEFAULT 'open',
                message_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS lobby_players (
                lobby_id INTEGER,
                user_id INTEGER,
                team INTEGER DEFAULT 0,
                PRIMARY KEY (lobby_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                type TEXT,
                content TEXT,
                status TEXT DEFAULT 'open',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lobby_id INTEGER,
                result_data TEXT,
                screenshot_id TEXT,
                played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        for col, col_def in [
            ("premium", "INTEGER DEFAULT 0"),
            ("verified", "INTEGER DEFAULT 0"),
            ("frame", "TEXT DEFAULT ''"),
            ("banner", "TEXT DEFAULT ''"),
            ("color_nick", "TEXT DEFAULT ''"),
            ("matches_played", "INTEGER DEFAULT 0"),
            ("kills", "INTEGER DEFAULT 0"),
            ("deaths", "INTEGER DEFAULT 0"),
            ("avatar_path", "TEXT DEFAULT ''"),
            ("avatar_file_id", "TEXT DEFAULT ''")
        ]:
            try:
                await db.execute(f"ALTER TABLE users ADD COLUMN {col} {col_def}")
            except:
                pass
        await db.commit()

# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================
async def check_subscription(bot: Bot, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(CHANNEL_USERNAME, user_id)
        return member.status not in ['left', 'kicked']
    except:
        return False

async def get_elo_rank(user_id: int) -> tuple:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT elo FROM users WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
        if not row:
            return 0, 0
        elo = row[0]
        cursor = await db.execute("SELECT COUNT(*) FROM users WHERE elo > ?", (elo,))
        better = await cursor.fetchone()
        rank = better[0] + 1
        return elo, rank

async def is_admin(user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT role FROM admins WHERE user_id = ?", (user_id,))
        return await cursor.fetchone() is not None

async def is_leader(user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT role FROM admins WHERE user_id = ? AND role = 'leader'", (user_id,))
        return await cursor.fetchone() is not None

async def is_banned(user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT banned_until FROM bans WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
        if not row:
            return False
        banned_until = row[0]
        if banned_until == "permanent":
            return True
        try:
            until = datetime.fromisoformat(banned_until)
            if until > datetime.now():
                return True
            else:
                await db.execute("DELETE FROM bans WHERE user_id = ?", (user_id,))
                await db.commit()
                return False
        except:
            return False

async def get_admin_ids() -> list:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT user_id FROM admins")
        return [row[0] for row in await cursor.fetchall()]

async def db_get_account(user_id: int) -> dict | None:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT nickname, game_id, avatar_file_id FROM users WHERE user_id=?", (user_id,))
        row = await cursor.fetchone()
        if row:
            return {"nickname": row[0], "game_id": row[1], "avatar_file_id": row[2]}
        return None

async def db_get_player(user_id: int) -> dict | None:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT elo, kills, deaths, matches_played, premium, verified FROM users WHERE user_id=?", (user_id,))
        row = await cursor.fetchone()
        if row:
            return {
                "elo": row[0],
                "kills": row[1],
                "deaths": row[2],
                "matches_played": row[3],
                "premium": row[4],
                "verified": row[5],
                "wins": 0,
                "losses": 0
            }
        return None

async def is_premium(user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT premium FROM users WHERE user_id=?", (user_id,))
        row = await cursor.fetchone()
        return row[0] == 1 if row else False

async def is_verified(user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT verified FROM users WHERE user_id=?", (user_id,))
        row = await cursor.fetchone()
        return row[0] == 1 if row else False

async def find_user_by_nickname(nickname: str) -> int | None:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT user_id FROM users WHERE nickname=?", (nickname,))
        row = await cursor.fetchone()
        return row[0] if row else None

def get_level(elo: int) -> int:
    return max(1, elo // 200)

# ==================== ГЕНЕРАТОРЫ НА MATPLOTLIB ====================
def save_figure_to_pil(fig) -> Image.Image:
    """Конвертирует matplotlib figure в PIL Image."""
    buf = BytesIO()
    fig.savefig(buf, format='png', dpi=200, bbox_inches='tight', facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)
    return Image.open(buf).convert('RGB')

# --- ПРОФИЛЬ ---
def create_profile_image_mlp(player_data, acc, avatar_path=None):
    fig = plt.figure(figsize=(12, 9), facecolor='#141419')
    ax = fig.add_subplot(111)
    ax.set_xlim(0, 1200)
    ax.set_ylim(0, 900)
    ax.axis('off')

    PANEL_COLOR = '#1E1E28'
    ACCENT_PINK = '#FF3296'
    ACCENT_BLUE = '#00B4FF'
    TEXT_LIGHT = '#E6E6EB'
    TEXT_GRAY = '#A0A0B0'

    def draw_rounded_rect(x, y, w, h, radius=16, color=PANEL_COLOR, alpha=1.0):
        rect = patches.FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad={radius}",
                                      facecolor=color, edgecolor='none', alpha=alpha, zorder=1)
        ax.add_patch(rect)

    # Header
    draw_rounded_rect(40, 760, 500, 140, radius=16)
    if avatar_path and os.path.exists(avatar_path):
        try:
            img = plt.imread(avatar_path)
            ax.imshow(img, extent=[60, 170, 780, 890], zorder=2)
        except:
            ax.add_patch(patches.Rectangle((60, 780), 110, 110, facecolor='#502850', zorder=2))
    else:
        ax.add_patch(patches.Rectangle((60, 780), 110, 110, facecolor='#502850', zorder=2))

    # Никнейм и ID
    nickname = acc['nickname']
    ax.text(195, 835, nickname, fontsize=52, fontweight='bold', color=TEXT_LIGHT, zorder=3)
    ax.text(195, 795, "#" + acc['game_id'], fontsize=28, color=TEXT_GRAY, zorder=3)
    ax.text(195, 770, f"ID: {acc['game_id']}", fontsize=18, color=TEXT_GRAY, zorder=3)

    # Статистика
    draw_rounded_rect(40, 400, 720, 340, radius=16)

    kd = player_data.get('kills', 0) / max(1, player_data.get('deaths', 1))
    circle = patches.Circle((130, 570), 70, facecolor='#282830', edgecolor='none', zorder=2)
    ax.add_patch(circle)
    ax.add_patch(patches.Arc((130, 570), 140, 140, theta1=20, theta2=200, edgecolor=ACCENT_PINK, lw=14, zorder=3))
    ax.add_patch(patches.Arc((130, 570), 140, 140, theta1=200, theta2=340, edgecolor=ACCENT_BLUE, lw=14, zorder=3))
    ax.text(95, 575, f"{kd:.2f}", fontsize=58, fontweight='bold', color=TEXT_LIGHT, ha='center', zorder=4)
    ax.text(130, 495, "Kill/Deaths", fontsize=18, color=TEXT_GRAY, ha='center', zorder=4)
    ax.text(245, 610, f"K = {player_data.get('kills', 0)}", fontsize=24, color=ACCENT_BLUE, zorder=4)
    ax.text(245, 575, f"D = {player_data.get('deaths', 0)}", fontsize=24, color=ACCENT_PINK, zorder=4)

    draw_rounded_rect(290, 570, 280, 80, radius=12)
    ax.text(310, 615, "Calibration", fontsize=22, color=TEXT_LIGHT, zorder=4)
    ax.text(320, 575, f"{player_data.get('matches_played', 0)}/10", fontsize=42, fontweight='bold', color=ACCENT_PINK, zorder=4)
    ax.add_patch(patches.Rectangle((310, 555), 240, 8, facecolor='#3A3A45', zorder=3))
    ax.add_patch(patches.Rectangle((310, 555), 85, 8, facecolor=ACCENT_PINK, zorder=4))

    stats = [
        ("Rating", "1.2", "Strong", 70, 430),
        ("AVG", "19", "Strong", 260, 430),
        ("Impact", "1.34", "Strong", 450, 430),
        ("KPR", "0.97", "Strong", 70, 355),
        ("Assists", "11", "Low", 260, 355),
        ("SVR", "0.38", "Strong", 450, 355),
    ]
    for label, value, status, x, y in stats:
        draw_rounded_rect(x, y, 170, 68, radius=10)
        ax.text(x+15, y+48, label, fontsize=14, color=TEXT_GRAY, zorder=4)
        ax.text(x+15, y+25, value, fontsize=26, fontweight='bold', color=TEXT_LIGHT, zorder=4)
        color_status = ACCENT_BLUE if status == "Strong" else ACCENT_PINK
        ax.text(x+15, y+8, status, fontsize=13, color=color_status, zorder=4)

    # Правая панель
    draw_rounded_rect(800, 760, 360, 140, radius=16)
    ax.text(860, 855, "Playtime", fontsize=16, color=TEXT_GRAY)
    ax.text(860, 825, "0h", fontsize=32, fontweight='bold', color=TEXT_LIGHT)
    ax.text(860, 775, "Join Date", fontsize=16, color=TEXT_GRAY)
    ax.text(860, 750, "01.07.2025", fontsize=20, color=TEXT_LIGHT)

    draw_rounded_rect(800, 580, 360, 160, radius=16)
    ax.text(830, 700, "League", fontsize=20, color=TEXT_LIGHT, fontweight='bold')
    ax.text(830, 665, "Default", fontsize=36, color=TEXT_LIGHT, fontweight='bold')

    draw_rounded_rect(40, 40, 720, 300, radius=16)
    ax.add_patch(patches.Circle((130, 170), 65, facecolor='#282830', zorder=2))
    ax.add_patch(patches.Arc((130, 170), 130, 130, theta1=-90, theta2=90, edgecolor=ACCENT_PINK, lw=16, zorder=3))
    ax.text(130, 175, "50%", fontsize=52, fontweight='bold', color=TEXT_LIGHT, ha='center', zorder=4)
    ax.text(130, 115, "Win Rate", fontsize=20, color=TEXT_GRAY, ha='center', zorder=4)
    ax.text(130, 85, "W = 1   L = 1", fontsize=16, color=TEXT_LIGHT, ha='center', zorder=4)

    draw_rounded_rect(800, 40, 360, 440, radius=16)
    ax.text(830, 430, "Recent Matches", fontsize=22, color=TEXT_LIGHT, fontweight='bold')
    ax.add_patch(patches.Rectangle((830, 370), 50, 50, facecolor='#B82020', zorder=3))
    ax.text(845, 385, "L", fontsize=36, color='white', fontweight='bold', zorder=4)
    ax.add_patch(patches.Rectangle((900, 370), 50, 50, facecolor='#20B050', zorder=3))
    ax.text(915, 385, "W", fontsize=36, color='white', fontweight='bold', zorder=4)
    for i in range(5):
        for j in range(8):
            ax.add_patch(patches.Rectangle((830 + j*38, 280 - i*38), 32, 32, facecolor='#2A2A35', edgecolor='none', zorder=2))

    return save_figure_to_pil(fig)

# --- ЛОББИ ---
def create_lobby_image_mlp(lobby_data):
    fig = plt.figure(figsize=(12.5, 8.5), facecolor='#0F0F14')
    ax = fig.add_subplot(111)
    ax.set_xlim(0, 1250)
    ax.set_ylim(0, 850)
    ax.axis('off')

    ORANGE = '#FF6A00'
    DARK_BG = '#1A1A22'
    PANEL_BG = '#21212B'

    def draw_rounded_rect(x, y, w, h, r=16, color=PANEL_BG):
        rect = patches.FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad={r}",
                                      facecolor=color, edgecolor='none', linewidth=0)
        ax.add_patch(rect)

    # Header
    draw_rounded_rect(30, 760, 220, 70, 12, ORANGE)
    ax.text(55, 795, f"LOBBY #{lobby_data['number']}", fontsize=22, fontweight='bold', color='white')
    ax.text(380, 805, "РЕГИСТРАЦИЯ НА МАТЧ", fontsize=32, fontweight='bold', color='white', ha='center')
    ax.text(380, 770, "404HP FACEIT", fontsize=22, color=ORANGE, ha='center', fontweight='bold')
    draw_rounded_rect(1030, 760, 170, 70, 12, ORANGE)
    ax.text(1110, 795, "5X5", fontsize=28, fontweight='bold', color='white', ha='center')

    # Left panel (map)
    draw_rounded_rect(40, 380, 520, 370, 16)
    map_url = MAP_IMAGES.get(lobby_data.get('map', 'Rust'))
    if map_url:
        try:
            resp = requests.get(map_url, timeout=10)
            if resp.status_code == 200:
                map_img = plt.imread(BytesIO(resp.content))
                ax.imshow(map_img, extent=[55, 545, 400, 660], aspect='auto')
        except:
            ax.add_patch(patches.Rectangle((55, 400), 490, 260, facecolor='#2A2A35', edgecolor=ORANGE, linewidth=3))
    else:
        ax.add_patch(patches.Rectangle((55, 400), 490, 260, facecolor='#2A2A35', edgecolor=ORANGE, linewidth=3))

    ax.text(70, 390, "MAPS GAMES:", fontsize=16, color=ORANGE, fontweight='bold')
    ax.text(70, 355, lobby_data.get('map', 'Rust'), fontsize=42, color='white', fontweight='bold')
    ax.text(70, 310, "MATCHMAKING 5x5", fontsize=18, color='white')
    ax.text(70, 280, f"BY HOST: {lobby_data.get('host_name', '')}", fontsize=18, color=ORANGE, fontweight='bold')

    # Right panel (players)
    draw_rounded_rect(590, 380, 620, 370, 16)
    y_pos = 700
    for i, p in enumerate(lobby_data.get('players', [])[:7]):
        draw_rounded_rect(610, y_pos-45, 580, 65, 12)
        ax.add_patch(patches.Circle((645, y_pos-12), 22, facecolor='#333344'))
        ax.text(645, y_pos-12, "👤", fontsize=28, ha='center', va='center')
        ax.text(685, y_pos+5, p['name'], fontsize=20, color='white', fontweight='bold')
        ax.text(685, y_pos-20, f"ID {p['id']}", fontsize=14, color='#AAAAAA')
        ax.text(685, y_pos-38, p['role'], fontsize=13, color=p.get('color', '#33FF88'), fontweight='bold')
        ax.add_patch(patches.Circle((940, y_pos-12), 22, facecolor='#00CC66'))
        ax.text(940, y_pos-15, "1", fontsize=18, color='white', ha='center', fontweight='bold')
        ax.add_patch(patches.Circle((1060, y_pos-12), 18, facecolor='#333344', edgecolor='#555566', linewidth=2))
        ax.text(1060, y_pos-13, "+", fontsize=24, color='#8888AA', ha='center', va='center')
        y_pos -= 85

    # Progress
    draw_rounded_rect(40, 80, 520, 150, 16)
    progress = lobby_data.get('progress', 0)
    ax.add_patch(patches.Circle((130, 155), 55, facecolor='#1A1A22', edgecolor=ORANGE, linewidth=8))
    ax.text(130, 155, f"{progress}%", fontsize=36, color='white', ha='center', va='center', fontweight='bold')
    ax.text(220, 175, "СОБРАНО ПРОЦЕНТОВ", fontsize=16, color='#AAAAAA')
    ax.text(220, 145, "ИГРОКОВ НА МАТЧ", fontsize=20, color=ORANGE, fontweight='bold')
    ax.text(780, 165, f"СОБРАНО: {len(lobby_data.get('players', []))} / 10", fontsize=18, color='white', fontweight='bold')
    ax.text(780, 110, "T.ME/HP404BOT", fontsize=16, color='#8888AA')
    ax.text(1050, 70, "404", fontsize=52, color=ORANGE, fontweight='bold')
    ax.text(1120, 65, "HP", fontsize=28, color=ORANGE, fontweight='bold')

    return save_figure_to_pil(fig)

# --- ЖЕРЕБЬЁВКА ---
def create_draft_image_mlp(lobby_data):
    fig = plt.figure(figsize=(16, 9.5), facecolor='#0F0A14')
    ax = fig.add_subplot(111)
    ax.set_xlim(0, 1600)
    ax.set_ylim(0, 950)
    ax.axis('off')

    CT_COLOR = '#4A90E2'
    T_COLOR = '#E74C3C'
    PANEL_DARK = '#1C1C2B'
    TEXT_LIGHT = '#E0E0E8'
    TEXT_GRAY = '#A0A0B8'

    def draw_panel(x, y, w, h, color=PANEL_DARK, radius=18):
        patch = patches.FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad={radius}",
                                       facecolor=color, edgecolor='none')
        ax.add_patch(patch)

    teams = lobby_data.get('teams', {})
    ct_players = lobby_data.get('ct_players', [])
    t_players = lobby_data.get('t_players', [])

    # CT
    draw_panel(40, 580, 480, 340, CT_COLOR)
    ax.text(80, 860, "Counter-Terrorists", fontsize=18, color='white', fontweight='bold')
    ax.text(80, 820, "Team", fontsize=14, color=TEXT_GRAY)
    ax.text(210, 820, ct_players[0]['name'] if ct_players else "CT", fontsize=18, color='white', fontweight='bold')
    ax.text(380, 820, "50%", fontsize=18, color='white')
    ax.text(480, 820, str(lobby_data.get('ct_elo', 0)), fontsize=18, color='white')

    y = 720
    for p in ct_players[:5]:
        draw_panel(50, y-70, 450, 65)
        if p.get('rank'):
            ax.text(75, y-25, str(p['rank']), fontsize=22, color='white', fontweight='bold')
        ax.text(130, y-25, p['name'], fontsize=17, color='white', fontweight='bold')
        ax.text(320, y-40, str(p.get('matches', 0)), fontsize=14, color=TEXT_GRAY)
        ax.text(390, y-40, f"{p.get('kd', 0):.2f}", fontsize=14, color=TEXT_GRAY)
        ax.text(460, y-40, str(p.get('avg', 0)), fontsize=14, color=TEXT_GRAY)
        y -= 85

    # T
    draw_panel(1120, 580, 480, 340, T_COLOR)
    ax.text(1150, 860, "Terrorists", fontsize=18, color='white', fontweight='bold')
    ax.text(1150, 820, "Team", fontsize=14, color=TEXT_GRAY)
    ax.text(1280, 820, t_players[0]['name'] if t_players else "T", fontsize=18, color='white', fontweight='bold')
    ax.text(1480, 820, "50%", fontsize=18, color='white')
    ax.text(1550, 820, str(lobby_data.get('t_elo', 0)), fontsize=18, color='white')

    y = 720
    for p in t_players[:5]:
        draw_panel(1130, y-70, 450, 65)
        if p.get('rank'):
            ax.text(1160, y-25, str(p['rank']), fontsize=22, color='white', fontweight='bold')
        ax.text(1220, y-25, p['name'], fontsize=17, color='white', fontweight='bold')
        ax.text(1410, y-40, str(p.get('matches', 0)), fontsize=14, color=TEXT_GRAY)
        ax.text(1480, y-40, f"{p.get('kd', 0):.2f}", fontsize=14, color=TEXT_GRAY)
        ax.text(1550, y-40, str(p.get('avg', 0)), fontsize=14, color=TEXT_GRAY)
        y -= 85

    # Center
    draw_panel(540, 580, 560, 340, PANEL_DARK)
    ax.text(580, 860, "🇷🇺 Сервер", fontsize=14, color=TEXT_GRAY)
    ax.text(580, 835, "Moscow", fontsize=16, color='white')
    ax.text(760, 860, "Карта", fontsize=14, color=TEXT_GRAY)
    ax.text(760, 835, lobby_data.get('map', 'Rust'), fontsize=16, color='white')
    ax.text(950, 860, "Время захода", fontsize=14, color=TEXT_GRAY)
    ax.text(950, 835, "5 мин.", fontsize=16, color='white')

    draw_panel(570, 650, 500, 90)
    ax.text(600, 710, "Host", fontsize=14, color=TEXT_GRAY)
    ax.text(600, 680, lobby_data.get('host_name', ''), fontsize=20, color='white', fontweight='bold')
    ax.text(850, 690, f"ID {lobby_data.get('host_id', '')}", fontsize=16, color=TEXT_GRAY)

    draw_panel(570, 500, 500, 70)
    ax.text(620, 545, "ELO", fontsize=22, color='white', fontweight='bold')
    ax.add_patch(patches.Rectangle((720, 515), 320, 18, facecolor='#2A2A3A'))
    ct_elo = lobby_data.get('ct_elo', 1)
    t_elo = lobby_data.get('t_elo', 1)
    total_elo = ct_elo + t_elo
    ct_width = int(320 * ct_elo / total_elo)
    t_width = 320 - ct_width
    ax.add_patch(patches.Rectangle((720, 515), ct_width, 18, facecolor=CT_COLOR))
    ax.add_patch(patches.Rectangle((720+ct_width, 515), t_width, 18, facecolor='#E67E22'))
    ax.text(720, 490, str(ct_elo), fontsize=14, color=CT_COLOR)
    ax.text(1020, 490, str(t_elo), fontsize=14, color='#E67E22')

    draw_panel(570, 150, 500, 320)
    ax.text(820, 420, lobby_data.get('map', 'Rust').upper(), fontsize=18, color=TEXT_GRAY, ha='center')
    map_url = MAP_IMAGES.get(lobby_data.get('map', 'Rust'))
    if map_url:
        try:
            resp = requests.get(map_url, timeout=10)
            if resp.status_code == 200:
                map_img = plt.imread(BytesIO(resp.content))
                ax.imshow(map_img, extent=[620, 1020, 200, 430], aspect='auto')
        except:
            ax.add_patch(patches.Rectangle((620, 200), 400, 230, facecolor='#1F2A3A', alpha=0.7))
    else:
        ax.add_patch(patches.Rectangle((620, 200), 400, 230, facecolor='#1F2A3A', alpha=0.7))

    ax.text(780, 60, "CYBER FACEIT", fontsize=14, color='#8888AA', ha='center')

    return save_figure_to_pil(fig)

# ================== АСИНХРОННЫЕ ОБЁРТКИ ==================
async def generate_lobby_image(lobby: dict, bot: Bot) -> Image.Image:
    players = []
    for uid in lobby.get('registered_players', []):
        acc = await db_get_account(uid)
        player = await db_get_player(uid)
        if acc:
            players.append({
                "name": acc['nickname'],
                "id": acc['game_id'],
                "role": "ИГРОК",
                "color": "#33FF88" if player and player.get('premium') else "#FFAA00"
            })
    host_acc = await db_get_account(lobby.get('host_id'))
    host_name = host_acc['nickname'] if host_acc else str(lobby.get('host_id'))
    progress = int((len(players) / 10) * 100) if lobby.get('format') == '5x5' else 50

    lobby_data = {
        "number": lobby['number'],
        "map": lobby.get('map', 'Rust'),
        "players": players,
        "progress": progress,
        "host_name": host_name
    }
    return create_lobby_image_mlp(lobby_data)

async def generate_draft_image(lobby: dict, bot: Bot) -> Image.Image:
    teams = lobby.get('teams', {})
    ct_players = []
    t_players = []
    ct_elo = 0
    t_elo = 0
    for uid, side in teams.items():
        acc = await db_get_account(uid)
        player = await db_get_player(uid)
        if not acc:
            continue
        pinfo = {
            "name": acc['nickname'],
            "matches": player.get('matches_played', 0) if player else 0,
            "kd": player['kills'] / max(1, player['deaths']) if player else 0,
            "avg": player['kills'] // max(1, player['matches_played']) if player else 0,
            "rank": None,
        }
        if side == "CT":
            ct_players.append(pinfo)
            ct_elo += player.get('elo', 0) if player else 0
        else:
            t_players.append(pinfo)
            t_elo += player.get('elo', 0) if player else 0

    host_acc = await db_get_account(lobby.get('host_id'))
    host_name = host_acc['nickname'] if host_acc else "Host"
    host_id = host_acc['game_id'] if host_acc else ""

    draft_data = {
        "ct_players": ct_players,
        "t_players": t_players,
        "ct_elo": ct_elo,
        "t_elo": t_elo,
        "map": lobby.get('map', 'Rust'),
        "host_name": host_name,
        "host_id": host_id,
        "teams": teams
    }
    return create_draft_image_mlp(draft_data)

async def generate_profile_image(player: dict, acc: dict, bot: Bot) -> Image.Image:
    avatar_path = None
    if player.get('avatar_file_id'):
        try:
            file = await bot.get_file(player['avatar_file_id'])
            resp = requests.get(file.file_path, timeout=10)
            if resp.status_code == 200:
                temp_av = f"temp_av_{player['user_id']}.png"
                with open(temp_av, "wb") as f:
                    f.write(resp.content)
                avatar_path = temp_av
        except:
            pass
    if not avatar_path and player.get('avatar_path') and os.path.exists(player['avatar_path']):
        avatar_path = player['avatar_path']
    if not avatar_path:
        try:
            photos = await bot.get_user_profile_photos(player['user_id'], limit=1)
            if photos.total_count > 0:
                file = await bot.get_file(photos.photos[0][-1].file_id)
                resp = requests.get(file.file_path, timeout=10)
                if resp.status_code == 200:
                    temp_av = f"temp_av_tg_{player['user_id']}.png"
                    with open(temp_av, "wb") as f:
                        f.write(resp.content)
                    avatar_path = temp_av
        except:
            pass

    pil_img = create_profile_image_mlp(player, acc, avatar_path)
    if avatar_path and avatar_path.startswith("temp_av"):
        try:
            os.remove(avatar_path)
        except:
            pass
    return pil_img

def save_image_temp(img: Image.Image) -> str:
    fd, path = tempfile.mkstemp(suffix='.png')
    os.close(fd)
    img.save(path, format='PNG', optimize=True)
    return path

# ==================== СОСТОЯНИЯ ====================
class RegStates(StatesGroup):
    waiting_nickname = State()
    waiting_game_id = State()
    confirm = State()

class LobbyStates(StatesGroup):
    choosing_format = State()
    choosing_map = State()
    creating_lobby = State()

class TicketPlayerStates(StatesGroup):
    nick = State()
    description = State()
    from_nick = State()
    photo = State()

class TicketHostStates(StatesGroup):
    host_nick = State()
    lobby_number = State()
    description = State()
    photo = State()
    from_nick = State()

class TicketAdminStates(StatesGroup):
    admin_nick = State()
    description = State()
    from_nick = State()
    photo = State()

class ResultStates(StatesGroup):
    waiting_screenshot = State()
    entering_results = State()

class AdminNickInput(StatesGroup):
    waiting_nickname = State()

class AdminReasonInput(StatesGroup):
    waiting_reason = State()

class AdminDurationInput(StatesGroup):
    waiting_duration = State()

class AdminTicketReview(StatesGroup):
    waiting_ticket_id = State()

class AdminTestShuffle(StatesGroup):
    waiting_lobby_id = State()

class AvatarUpload(StatesGroup):
    waiting_photo = State()

# ==================== КЛАВИАТУРЫ ====================
def main_keyboard():
    builder = ReplyKeyboardBuilder()
    buttons = ["👤 Профиль", "🔍 Найти матч", "➕ Создать матч", "🎟 Тикет поддержки",
               "🛒 Магазин", "🏆 Топ игроков FACEIT", "📰 Новости", "💬 Чат проекта",
               "📜 Регламент проекта", "🛠 Админ-панель", "🖼 Установить аватар"]
    for b in buttons:
        builder.button(text=b)
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)

def back_to_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 В главное меню", callback_data="main_menu")]
    ])

def admin_panel_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="1. Выдать премиум", callback_data="admin_give_premium")],
        [InlineKeyboardButton(text="2. Забрать премиум", callback_data="admin_remove_premium")],
        [InlineKeyboardButton(text="3. Выдать верификацию", callback_data="admin_give_verify")],
        [InlineKeyboardButton(text="4. Забрать верификацию", callback_data="admin_remove_verify")],
        [InlineKeyboardButton(text="5. Забанить", callback_data="admin_ban")],
        [InlineKeyboardButton(text="6. Разбанить", callback_data="admin_unban")],
        [InlineKeyboardButton(text="7. Тестовая жеребьёвка", callback_data="admin_test_shuffle")],
        [InlineKeyboardButton(text="8. Рассмотреть тикет", callback_data="admin_review_ticket")],
        [InlineKeyboardButton(text="9. Выдать админку", callback_data="admin_add_admin")],
        [InlineKeyboardButton(text="10. Забрать админку", callback_data="admin_remove_admin")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="main_menu")]
    ])

# ==================== ОБРАБОТЧИКИ ====================
dp = Dispatcher(storage=MemoryStorage())

WELCOME_TEXT = (
    "✊ Добро пожаловать, на наш платформер FACEIT по игре standoff 2, внутри telegram\n\n"
    "⭐️ Становись лучшим игроком на нашем проекте"
)

@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext, bot: Bot):
    user_id = message.from_user.id
    username = message.from_user.username
    if username and username.lower() == LEADER_USERNAME.lower():
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("INSERT OR REPLACE INTO admins VALUES (?, 'leader')", (user_id,))
            await db.commit()
    if await is_banned(user_id):
        await message.answer("Вы забанены.")
        return
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT nickname FROM users WHERE user_id=?", (user_id,))
        if await cursor.fetchone():
            await message.answer(WELCOME_TEXT + "\n\nДобро пожаловать обратно!", reply_markup=main_keyboard())
            return
    if not await check_subscription(bot, user_id):
        markup = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔗 Подписаться на канал", url=f"https://t.me/{CHANNEL_USERNAME[1:]}")],
            [InlineKeyboardButton(text="🔎 Проверить подписку", callback_data="check_sub")]
        ])
        await message.answer(WELCOME_TEXT + "\n\nДля доступа подпишитесь на @testhp404bot", reply_markup=markup)
    else:
        await message.answer(WELCOME_TEXT)
        await start_registration(message, state)

@dp.callback_query(F.data == "check_sub")
async def check_sub_callback(callback: CallbackQuery, state: FSMContext, bot: Bot):
    if await check_subscription(bot, callback.from_user.id):
        await callback.message.delete()
        await start_registration(callback.message, state)
    else:
        await callback.answer("❌ Вы не подписаны!", show_alert=True)

async def start_registration(message: Message, state: FSMContext):
    await message.answer("Введи игровой ник:")
    await state.set_state(RegStates.waiting_nickname)

@dp.message(RegStates.waiting_nickname)
async def reg_nickname(message: Message, state: FSMContext):
    await state.update_data(nickname=message.text)
    await message.answer("Введи игровой ID (число):")
    await state.set_state(RegStates.waiting_game_id)

@dp.message(RegStates.waiting_game_id)
async def reg_game_id(message: Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("ID должен быть числом.")
        return
    data = await state.get_data()
    await state.update_data(game_id=message.text)
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Подтвердить", callback_data="confirm_reg")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_reg")]
    ])
    await message.answer(f"Ник: {data['nickname']}\nID: {message.text}", reply_markup=markup)
    await state.set_state(RegStates.confirm)

@dp.callback_query(RegStates.confirm, F.data == "confirm_reg")
async def reg_confirm(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR REPLACE INTO users (user_id, nickname, game_id) VALUES (?,?,?)",
                         (callback.from_user.id, data['nickname'], data['game_id']))
        await db.commit()
    await callback.message.delete()
    await callback.message.answer("Регистрация завершена!", reply_markup=main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "cancel_reg")
async def reg_cancel(callback: CallbackQuery, state: FSMContext):
    await callback.message.delete()
    await callback.message.answer("Регистрация отменена.")
    await state.clear()

# --- ПРОФИЛЬ ---
@dp.message(F.text == "👤 Профиль")
async def profile(message: Message, bot: Bot):
    user_id = message.from_user.id
    acc = await db_get_account(user_id)
    if not acc:
        await message.answer("Вы не зарегистрированы. /start")
        return
    player = await db_get_player(user_id) or {}
    player['user_id'] = user_id
    player['avatar_file_id'] = acc.get('avatar_file_id')
    player['avatar_path'] = None
    try:
        img = await generate_profile_image(player, acc, bot)
        if img is None:
            raise Exception("Генерация вернула None")
        temp_path = save_image_temp(img)
        bio = FSInputFile(temp_path)
        elo = player.get('elo', 0)
        rank = (await get_elo_rank(user_id))[1]
        kd = player['kills'] / max(1, player['deaths'])
        premium = "✅" if await is_premium(user_id) else "❌"
        verified = "✅" if await is_verified(user_id) else "❌"
        caption = (
            f"🪪 {acc['nickname']}\n"
            f"🔗 ID: {acc['game_id']}\n"
            f"🔫 K/D: {kd:.2f}\n"
            f"🏆 Место в топе: #{rank}\n"
            f"⭐️ Premium: {premium}\n"
            f"✊ Количество ELO: {elo}\n"
            f"✅ Верификация: {verified}"
        )
        await message.answer_photo(bio, caption=caption)
        os.unlink(temp_path)
    except Exception as e:
        logging.error(f"Ошибка профиля: {e}\n{traceback.format_exc()}")
        await message.answer("Ошибка создания карточки. Попробуйте позже.")

@dp.message(F.text == "🖼 Установить аватар")
async def set_avatar_start(message: Message, state: FSMContext):
    await message.answer("Отправьте изображение для аватара.")
    await state.set_state(AvatarUpload.waiting_photo)

@dp.message(AvatarUpload.waiting_photo, F.photo)
async def avatar_photo_handler(message: Message, state: FSMContext):
    file_id = message.photo[-1].file_id
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET avatar_file_id=? WHERE user_id=?", (file_id, message.from_user.id))
        await db.commit()
    await message.answer("✅ Аватар обновлён!", reply_markup=main_keyboard())
    await state.clear()

@dp.message(AvatarUpload.waiting_photo, ~F.photo)
async def avatar_not_photo(message: Message):
    await message.answer("Пожалуйста, отправьте изображение.")

# --- ЛОББИ ---
async def update_lobby_image(bot: Bot, lobby_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT message_id, format, map, host_id FROM lobbies WHERE id=?", (lobby_id,))
        lobby = await cursor.fetchone()
        if not lobby: return
        msg_id, fmt, map_name, host_id = lobby
        cursor = await db.execute("SELECT user_id FROM lobby_players WHERE lobby_id=?", (lobby_id,))
        players = [row[0] for row in await cursor.fetchall()]
        lobby_data = {
            "number": lobby_id,
            "format": fmt,
            "map": map_name,
            "host_id": host_id,
            "registered_players": players
        }
        try:
            img = await generate_lobby_image(lobby_data, bot)
            if not img: return
            temp_path = save_image_temp(img)
            bio = FSInputFile(temp_path)
            markup = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✊ Присоединиться", callback_data=f"join_{lobby_id}")],
                [InlineKeyboardButton(text="🔙 Выйти из лобби", callback_data=f"leave_{lobby_id}")]
            ])
            if msg_id:
                try: await bot.delete_message(chat_id=CHANNEL_USERNAME, message_id=msg_id)
                except: pass
            msg = await bot.send_photo(chat_id=CHANNEL_USERNAME, photo=bio,
                                       caption=f"Лобби #{lobby_id} | {fmt} | {map_name}",
                                       reply_markup=markup)
            await db.execute("UPDATE lobbies SET message_id=? WHERE id=?", (msg.message_id, lobby_id))
            await db.commit()
            os.unlink(temp_path)
        except Exception as e:
            logging.error(f"Ошибка публикации лобби: {e}\n{traceback.format_exc()}")
            try:
                await bot.send_message(host_id, "⚠️ Не удалось опубликовать лобби в канале. Проверьте права бота.")
            except: pass

@dp.message(F.text == "➕ Создать матч")
async def create_match(message: Message, state: FSMContext):
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="5x5", callback_data="format_5x5")],
        [InlineKeyboardButton(text="2x2", callback_data="format_2x2")],
        [InlineKeyboardButton(text="1x1", callback_data="format_1x1")]
    ])
    await message.answer("Выбери формат:", reply_markup=markup)
    await state.set_state(LobbyStates.choosing_format)

@dp.callback_query(LobbyStates.choosing_format)
async def format_chosen(callback: CallbackQuery, state: FSMContext):
    fmt = callback.data.split("_")[1]
    await state.update_data(format=fmt)
    await callback.message.delete()
    maps = {"5x5": ["Dune","Sandstone","Rust","Province","Hanami","Breeze","Prison"],
            "2x2": ["Dune","Sandstone","Rust","Province","Hanami","Breeze","Prison"],
            "1x1": ["Bridge","Pool","Cableway","Pipeline","Village","Arena"]}
    builder = InlineKeyboardBuilder()
    for m in maps[fmt]:
        builder.button(text=m, callback_data=f"map_{m}")
    builder.adjust(2)
    await callback.message.answer("Выбери карту:", reply_markup=builder.as_markup())
    await state.set_state(LobbyStates.choosing_map)

@dp.callback_query(LobbyStates.choosing_map)
async def map_chosen(callback: CallbackQuery, state: FSMContext):
    map_name = callback.data.split("_", 1)[1]
    data = await state.get_data()
    fmt = data['format']
    await state.update_data(map=map_name)
    guide = {
        "5x5": "1. Выберите формат «Турнир»\n2. 13 раундов\n3. Баланс до 16к",
        "2x2": "1. Формат «Союзники»\n2. 13 раундов\n3. Баланс 16к",
        "1x1": "1. Формат «Дуэли»\n2. Раунды по умолчанию"
    }
    text = f"⚙️ Настройки ({fmt})\n\n{guide[fmt]}\n\nКарта: {map_name}\nГотов создать лобби?"
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Создать", callback_data="create_lobby")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_lobby")]
    ])
    await callback.message.delete()
    await callback.message.answer(text, reply_markup=markup)
    await state.set_state(LobbyStates.creating_lobby)

@dp.callback_query(LobbyStates.creating_lobby, F.data == "create_lobby")
async def lobby_created(callback: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    fmt, map_name = data['format'], data['map']
    host_id = callback.from_user.id
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("INSERT INTO lobbies (host_id, format, map) VALUES (?,?,?)", (host_id, fmt, map_name))
        lobby_id = cursor.lastrowid
        await db.execute("INSERT INTO lobby_players VALUES (?,?,0)", (lobby_id, host_id))
        await db.commit()
    await update_lobby_image(bot, lobby_id)
    await callback.message.delete()
    await callback.message.answer(f"✅ Лобби #{lobby_id} создано!", reply_markup=back_to_menu())
    await state.clear()

@dp.callback_query(F.data == "cancel_lobby")
async def cancel_lobby(callback: CallbackQuery, state: FSMContext):
    await callback.message.delete()
    await callback.message.answer("Создание отменено.", reply_markup=main_keyboard())
    await state.clear()

@dp.callback_query(F.data.startswith("join_"))
async def join_lobby(callback: CallbackQuery, bot: Bot):
    lobby_id = int(callback.data.split("_")[1])
    user_id = callback.from_user.id
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT format, status FROM lobbies WHERE id=?", (lobby_id,))
        lobby = await cursor.fetchone()
        if not lobby or lobby[1] != 'open':
            await callback.answer("Лобби закрыто.", show_alert=True)
            return
        fmt = lobby[0]
        needed = {"5x5":10, "2x2":4, "1x1":2}[fmt]
        cursor = await db.execute("SELECT * FROM lobby_players WHERE lobby_id=? AND user_id=?", (lobby_id, user_id))
        if await cursor.fetchone():
            await callback.answer("Ты уже в лобби.", show_alert=True)
            return
        cursor = await db.execute("SELECT COUNT(*) FROM lobby_players WHERE lobby_id=?", (lobby_id,))
        count = (await cursor.fetchone())[0]
        if count >= needed:
            await callback.answer("Лобби заполнено.", show_alert=True)
            return
        await db.execute("INSERT INTO lobby_players VALUES (?,?,0)", (lobby_id, user_id))
        await db.commit()
    await update_lobby_image(bot, lobby_id)
    if count+1 == needed:
        cursor = await db.execute("SELECT host_id FROM lobbies WHERE id=?", (lobby_id,))
        host_id = (await cursor.fetchone())[0]
        try:
            await bot.send_message(host_id, f"Лобби #{lobby_id} заполнено! Жеребьёвка.",
                                   reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                       [InlineKeyboardButton(text="🔄 Жеребьёвка", callback_data=f"shuffle_{lobby_id}")]
                                   ]))
        except: pass
    await callback.answer("Ты присоединился!")

@dp.callback_query(F.data.startswith("leave_"))
async def leave_lobby(callback: CallbackQuery, bot: Bot):
    lobby_id = int(callback.data.split("_")[1])
    user_id = callback.from_user.id
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM lobby_players WHERE lobby_id=? AND user_id=?", (lobby_id, user_id))
        await db.commit()
    await update_lobby_image(bot, lobby_id)
    await callback.answer("Ты вышел.")

@dp.callback_query(F.data.startswith("shuffle_"))
async def shuffle_lobby(callback: CallbackQuery, bot: Bot):
    lobby_id = int(callback.data.split("_")[1])
    user_id = callback.from_user.id
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT host_id, format, map, message_id FROM lobbies WHERE id=?", (lobby_id,))
        lobby = await cursor.fetchone()
        if not lobby or lobby[0] != user_id:
            await callback.answer("Только хост может.", show_alert=True)
            return
        host_id, fmt, map_name, msg_id = lobby
        cursor = await db.execute("SELECT user_id FROM lobby_players WHERE lobby_id=?", (lobby_id,))
        players = [row[0] for row in await cursor.fetchall()]
        random.shuffle(players)
        half = len(players)//2
        team1, team2 = players[:half], players[half:]
        for uid in team1:
            await db.execute("UPDATE lobby_players SET team=1 WHERE lobby_id=? AND user_id=?", (lobby_id, uid))
        for uid in team2:
            await db.execute("UPDATE lobby_players SET team=2 WHERE lobby_id=? AND user_id=?", (lobby_id, uid))
        await db.execute("UPDATE lobbies SET status='in_progress' WHERE id=?", (lobby_id,))
        await db.commit()

    teams = {}
    for uid in team1: teams[uid] = "CT"
    for uid in team2: teams[uid] = "T"
    draw_data = {"number": lobby_id, "map": map_name, "format": fmt, "teams": teams, "host_id": host_id}
    try:
        img = await generate_draft_image(draw_data, bot)
        if img:
            temp_path = save_image_temp(img)
            bio = FSInputFile(temp_path)
            if msg_id:
                try: await bot.delete_message(chat_id=CHANNEL_USERNAME, message_id=msg_id)
                except: pass
            await bot.send_photo(chat_id=CHANNEL_USERNAME, photo=bio,
                                 caption=f"⚔️ Жеребьёвка лобби #{lobby_id}")
            os.unlink(temp_path)
    except Exception as e:
        logging.error(f"Ошибка жеребьёвки: {e}")

    for uid in players:
        try: await bot.send_message(uid, f"Лобби #{lobby_id}: ты в {'защите' if uid in team1 else 'атаке'}. Игра началась!")
        except: pass
    await bot.send_message(user_id, "Матч начался! Пришли скриншот результатов /result")
    await callback.answer("Жеребьёвка проведена!")

@dp.message(F.text == "🔍 Найти матч")
async def find_match(message: Message):
    try:
        async with aiosqlite.connect(DB_NAME) as db:
            cursor = await db.execute("SELECT id, format, map FROM lobbies WHERE status='open' ORDER BY created_at DESC LIMIT 10")
            lobbies = await cursor.fetchall()
        if not lobbies:
            await message.answer("Нет открытых лобби.")
            return
        for lid, fmt, map_name in lobbies:
            async with aiosqlite.connect(DB_NAME) as db:
                cursor = await db.execute("SELECT COUNT(*) FROM lobby_players WHERE lobby_id=?", (lid,))
                count = (await cursor.fetchone())[0]
            needed = {"5x5":10, "2x2":4, "1x1":2}.get(fmt, 10)
            markup = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✊ Присоединиться", callback_data=f"join_{lid}")],
                [InlineKeyboardButton(text="🔙 Выйти", callback_data=f"leave_{lid}")]
            ])
            await message.answer(f"Лобби #{lid} ({fmt})\nКарта: {map_name}\nИгроков: {count}/{needed}", reply_markup=markup)
    except Exception as e:
        logging.error(f"Ошибка поиска лобби: {e}")
        await message.answer("Ошибка при поиске лобби.")

# --- РЕЗУЛЬТАТЫ ---
@dp.message(Command("result"))
async def result_command(message: Message, state: FSMContext):
    await message.answer("Пришли скриншот результатов.")
    await state.set_state(ResultStates.waiting_screenshot)

@dp.message(ResultStates.waiting_screenshot, F.photo)
async def got_screenshot(message: Message, state: FSMContext):
    await state.update_data(screenshot=message.photo[-1].file_id)
    await message.answer("Введи результаты: ID киллы смерти (каждая строка)")
    await state.set_state(ResultStates.entering_results)

@dp.message(ResultStates.entering_results)
async def process_results(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    screenshot = data['screenshot']
    lines = message.text.strip().split('\n')
    result_text = "🏁 Результаты:\n"
    for line in lines:
        parts = line.split()
        if len(parts) >= 3:
            uid, k, d = parts[0], int(parts[1]), int(parts[2])
            change = k*10 - d*5
            async with aiosqlite.connect(DB_NAME) as db:
                await db.execute("UPDATE users SET elo=elo+?, kills=kills+?, deaths=deaths+?, matches_played=matches_played+1 WHERE user_id=?",
                                 (change, k, d, uid))
                await db.commit()
            result_text += f"ID {uid}: {k}/{d} (ELO {change:+d})\n"
    try:
        await bot.send_photo(chat_id=CHANNEL_USERNAME, photo=screenshot, caption=result_text)
    except:
        await bot.send_message(chat_id=CHANNEL_USERNAME, text=result_text)
    await message.answer("Сохранено.", reply_markup=main_keyboard())
    await state.clear()

# --- ТИКЕТЫ (полный код) ---
@dp.message(F.text == "🎟 Тикет поддержки")
async def ticket_menu(message: Message):
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="1. Жалоба на игрока", callback_data="ticket_player")],
        [InlineKeyboardButton(text="2. Жалоба на хоста", callback_data="ticket_host")],
        [InlineKeyboardButton(text="3. Жалоба на администрацию", callback_data="ticket_admin")],
        [InlineKeyboardButton(text="4. Вопросы по проекту", callback_data="ticket_faq")],
        [InlineKeyboardButton(text="5. Верификация", callback_data="ticket_verify")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="main_menu")]
    ])
    await message.answer("Тикет:", reply_markup=markup)

@dp.callback_query(F.data == "ticket_player")
async def ticket_player(callback: CallbackQuery, state: FSMContext):
    await callback.message.delete()
    await callback.message.answer("Введи ник игрока:")
    await state.set_state(TicketPlayerStates.nick)

@dp.message(TicketPlayerStates.nick)
async def player_nick(message: Message, state: FSMContext):
    await state.update_data(target_nick=message.text)
    await message.answer("Опиши жалобу:")
    await state.set_state(TicketPlayerStates.description)

@dp.message(TicketPlayerStates.description)
async def player_desc(message: Message, state: FSMContext):
    await state.update_data(description=message.text)
    await message.answer("От кого (твой ник):")
    await state.set_state(TicketPlayerStates.from_nick)

@dp.message(TicketPlayerStates.from_nick)
async def player_from(message: Message, state: FSMContext):
    await state.update_data(from_nick=message.text)
    await message.answer("Прикрепи скриншот (или '-')")
    await state.set_state(TicketPlayerStates.photo)

@dp.message(TicketPlayerStates.photo)
async def player_photo(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    photo_id = message.photo[-1].file_id if message.photo else "нет"
    content = f"👤 Жалоба на игрока\nНик цели: {data['target_nick']}\nОписание: {data['description']}\nОт: {data['from_nick']}"
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT INTO tickets (user_id, type, content) VALUES (?, 'player', ?)", (message.from_user.id, content))
        await db.commit()
    for admin_id in await get_admin_ids():
        try:
            if photo_id != "нет": await bot.send_photo(admin_id, photo_id, caption=content)
            else: await bot.send_message(admin_id, content)
        except: pass
    await message.answer("Отправлено.", reply_markup=main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "ticket_host")
async def ticket_host(callback: CallbackQuery, state: FSMContext):
    await callback.message.delete()
    await callback.message.answer("Введи ник хоста:")
    await state.set_state(TicketHostStates.host_nick)
@dp.message(TicketHostStates.host_nick)
async def host_nick(message: Message, state: FSMContext):
    await state.update_data(host_nick=message.text)
    await message.answer("Номер лобби:")
    await state.set_state(TicketHostStates.lobby_number)
@dp.message(TicketHostStates.lobby_number)
async def host_lobby(message: Message, state: FSMContext):
    if not message.text.isdigit(): await message.answer("Число."); return
    await state.update_data(lobby_number=message.text)
    await message.answer("Описание:")
    await state.set_state(TicketHostStates.description)
@dp.message(TicketHostStates.description)
async def host_desc(message: Message, state: FSMContext):
    await state.update_data(description=message.text)
    await message.answer("Скриншот (или '-'):")
    await state.set_state(TicketHostStates.photo)
@dp.message(TicketHostStates.photo)
async def host_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id if message.photo else "нет"
    await state.update_data(photo=photo_id)
    await message.answer("От кого:")
    await state.set_state(TicketHostStates.from_nick)
@dp.message(TicketHostStates.from_nick)
async def host_from(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    content = f"🎮 Жалоба на хоста\nНик: {data['host_nick']}\nЛобби: {data['lobby_number']}\nОписание: {data['description']}\nОт: {message.text}"
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT INTO tickets (user_id, type, content) VALUES (?, 'host', ?)", (message.from_user.id, content))
        await db.commit()
    for admin_id in await get_admin_ids():
        try:
            if data['photo'] != "нет": await bot.send_photo(admin_id, data['photo'], caption=content)
            else: await bot.send_message(admin_id, content)
        except: pass
    await message.answer("Отправлено.", reply_markup=main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "ticket_admin")
async def ticket_admin(callback: CallbackQuery, state: FSMContext):
    await callback.message.delete()
    await callback.message.answer("Ник админа:")
    await state.set_state(TicketAdminStates.admin_nick)
@dp.message(TicketAdminStates.admin_nick)
async def admin_nick(message: Message, state: FSMContext):
    await state.update_data(admin_nick=message.text)
    await message.answer("Описание:")
    await state.set_state(TicketAdminStates.description)
@dp.message(TicketAdminStates.description)
async def admin_desc(message: Message, state: FSMContext):
    await state.update_data(description=message.text)
    await message.answer("От кого:")
    await state.set_state(TicketAdminStates.from_nick)
@dp.message(TicketAdminStates.from_nick)
async def admin_from(message: Message, state: FSMContext):
    await state.update_data(from_nick=message.text)
    await message.answer("Скриншот:")
    await state.set_state(TicketAdminStates.photo)
@dp.message(TicketAdminStates.photo)
async def admin_photo(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    photo_id = message.photo[-1].file_id if message.photo else "нет"
    content = f"👮 Жалоба на админа\nНик: {data['admin_nick']}\nОписание: {data['description']}\nОт: {data['from_nick']}"
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT INTO tickets (user_id, type, content) VALUES (?, 'admin', ?)", (message.from_user.id, content))
        await db.commit()
    for admin_id in await get_admin_ids():
        if await is_leader(admin_id):
            try:
                if photo_id != "нет": await bot.send_photo(admin_id, photo_id, caption=content)
                else: await bot.send_message(admin_id, content)
            except: pass
    await message.answer("Отправлено.", reply_markup=main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "ticket_faq")
async def faq(callback: CallbackQuery):
    await callback.message.edit_text("❓ FAQ:\n1. Как повысить ELO? – Играть.\n2. Верификация – требования в 5 пункте.\n3. Правила – в регламенте.", reply_markup=back_to_menu())

@dp.callback_query(F.data == "ticket_verify")
async def verify(callback: CallbackQuery):
    text = ("Верификация:\nYouTube: 500 подписчиков, 800 просмотров, 2 видео в неделю.\n"
            "TikTok: 500 сабов, 500 просмотров, 1 видео в неделю.")
    await callback.message.edit_text(text, reply_markup=back_to_menu())

# --- МАГАЗИН ---
@dp.message(F.text == "🛒 Магазин")
async def shop(message: Message):
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎨 Раздел профиля", callback_data="shop_profile")],
        [InlineKeyboardButton(text="🛍 Прочие товары", callback_data="shop_other")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="main_menu")]
    ])
    await message.answer("Магазин:", reply_markup=markup)

@dp.callback_query(F.data == "shop_profile")
async def shop_profile(callback: CallbackQuery):
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Анимированная рамка", callback_data="buy_frame")],
        [InlineKeyboardButton(text="Анимированный баннер", callback_data="buy_banner")],
        [InlineKeyboardButton(text="Цветной ник", callback_data="buy_color_nick")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="main_menu")]
    ])
    await callback.message.edit_text("Товары для профиля:", reply_markup=markup)

@dp.callback_query(F.data.startswith("buy_"))
async def buy_item(callback: CallbackQuery):
    item = callback.data[4:]
    await callback.answer(f"Покупка '{item}' через {SHOP_BOT}.", show_alert=True)
    await callback.message.answer("Регламент: покупайте в @hp404shopbot", reply_markup=back_to_menu())

@dp.callback_query(F.data == "shop_other")
async def shop_other(callback: CallbackQuery):
    await callback.message.edit_text(f"Прочие товары (разбан, анмут, премиум) в {SHOP_BOT}", reply_markup=back_to_menu())

# --- ТОП ---
@dp.message(F.text == "🏆 Топ игроков FACEIT")
async def top_players(message: Message):
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT user_id, nickname, elo FROM users ORDER BY elo DESC LIMIT 5")
        top5 = await cursor.fetchall()
    medals = ["🥇","🥈","🥉","🏆","🏆"]
    text = "🏆 Топ FACEIT:\n"
    for i, row in enumerate(top5):
        text += f"{medals[i]} {row[1]} : {row[2]} ELO | TOP {i+1}\n"
    text += "————————————————\n"
    elo, rank = await get_elo_rank(message.from_user.id)
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT nickname FROM users WHERE user_id=?", (message.from_user.id,))
        user = await cursor.fetchone()
    if user:
        text += f"🔎 Твоё место: #{rank}\n🪪 {user[0]}\n🔫 ELO: {elo}"
    else:
        text += "Ты не зарегистрирован."
    await message.answer(text)

@dp.message(F.text == "📰 Новости")
async def news(message: Message):
    await message.answer(f"Новости: {NEWS_CHANNEL}")

@dp.message(F.text == "💬 Чат проекта")
async def chat(message: Message):
    await message.answer(f"Чат: {CHAT_LINK}")

@dp.message(F.text == "📜 Регламент проекта")
async def reglament(message: Message):
    text = ("📜 РЕГЛАМЕНТ «404HP FACEIT»\n\n"
            "1.1 Стороннее ПО – бан.\n"
            "1.2 Запрос СС МС – обязателен.\n"
            "1.3 Додж скрина – бан 3ч.\n"
            "1.4 ПК/ноутбуки – навсегда.\n"
            "1.5 Запись экрана – обязательна.\n"
            "2.1 Оскорбления – бан.\n"
            "2.2 Жалобы на админов – через тикет.\n"
            "2.3 Выход из матча – бан 5ч.\n"
            "2.4 Руина – бан.\n"
            "2.5 Провокации – бан 1ч.\n"
            "2.6 Оскорбление религии – вплоть до навсегда.")
    await message.answer(text)

# --- АДМИН-ПАНЕЛЬ (полная) ---
@dp.message(F.text == "🛠 Админ-панель")
async def admin_panel(message: Message):
    if not await is_admin(message.from_user.id):
        await message.answer("Нет прав.")
        return
    await message.answer("Админ-панель", reply_markup=admin_panel_keyboard())

async def _ask_nickname_for(message: Message, state: FSMContext, action: str):
    await state.update_data(action=action)
    await message.answer("Введи ник игрока:")
    await state.set_state(AdminNickInput.waiting_nickname)

async def _process_nickname(message: Message, state: FSMContext, bot: Bot):
    action = (await state.get_data()).get('action')
    nickname = message.text.strip()
    user_id = await find_user_by_nickname(nickname)
    if not user_id:
        await message.answer(f"Игрок с ником '{nickname}' не найден.")
        await state.clear()
        return
    await state.update_data(user_id=user_id)
    if action == "give_premium":
        await _give_premium(message, state, bot, user_id)
    elif action == "remove_premium":
        await _remove_premium(message, state, bot, user_id)
    elif action == "give_verify":
        await _give_verify(message, state, bot, user_id)
    elif action == "remove_verify":
        await _remove_verify(message, state, bot, user_id)
    elif action == "ban":
        await state.update_data(ban_user_id=user_id)
        await message.answer("Введи причину бана:")
        await state.set_state(AdminReasonInput.waiting_reason)
    elif action == "unban":
        await _unban(message, state, bot, user_id)
    elif action == "add_admin":
        await _add_admin(message, state, bot, user_id)
    elif action == "remove_admin":
        await _remove_admin(message, state, bot, user_id)
    await state.clear()

async def _give_premium(message: Message, state: FSMContext, bot: Bot, user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET premium=1 WHERE user_id=?", (user_id,))
        await db.commit()
    await message.answer(f"✅ Премиум выдан пользователю {user_id}.", reply_markup=main_keyboard())
    try: await bot.send_message(user_id, "🎉 Вам выдан премиум статус!")
    except: pass

async def _remove_premium(message: Message, state: FSMContext, bot: Bot, user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET premium=0 WHERE user_id=?", (user_id,))
        await db.commit()
    await message.answer(f"✅ Премиум снят с пользователя {user_id}.", reply_markup=main_keyboard())
    try: await bot.send_message(user_id, "💔 Ваш премиум статус был снят.")
    except: pass

async def _give_verify(message: Message, state: FSMContext, bot: Bot, user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET verified=1 WHERE user_id=?", (user_id,))
        await db.commit()
    await message.answer(f"✅ Верификация выдана пользователю {user_id}.", reply_markup=main_keyboard())
    try: await bot.send_message(user_id, "✅ Вы получили верификацию! Теперь у вас галочка рядом с ником.")
    except: pass

async def _remove_verify(message: Message, state: FSMContext, bot: Bot, user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET verified=0 WHERE user_id=?", (user_id,))
        await db.commit()
    await message.answer(f"✅ Верификация снята с пользователя {user_id}.", reply_markup=main_keyboard())
    try: await bot.send_message(user_id, "❌ Ваша верификация была снята.")
    except: pass

async def _unban(message: Message, state: FSMContext, bot: Bot, user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM bans WHERE user_id=?", (user_id,))
        await db.commit()
    await message.answer(f"✅ Пользователь {user_id} разбанен.", reply_markup=main_keyboard())
    try: await bot.send_message(user_id, "🔓 Вы были разбанены и снова можете пользоваться ботом.")
    except: pass

async def _add_admin(message: Message, state: FSMContext, bot: Bot, user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR REPLACE INTO admins VALUES (?, 'admin')", (user_id,))
        await db.commit()
    await message.answer(f"✅ Пользователь {user_id} назначен администратором.", reply_markup=main_keyboard())
    try: await bot.send_message(user_id, "🛡️ Вы были назначены администратором проекта 404hp FACEIT.")
    except: pass

async def _remove_admin(message: Message, state: FSMContext, bot: Bot, user_id: int):
    if user_id == message.from_user.id:
        await message.answer("Нельзя удалить самого себя.")
        return
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT role FROM admins WHERE user_id=?", (user_id,))
        row = await cursor.fetchone()
        if row and row[0] == 'leader':
            await message.answer("Нельзя удалить руководителя.")
            return
        await db.execute("DELETE FROM admins WHERE user_id=?", (user_id,))
        await db.commit()
    await message.answer(f"✅ Пользователь {user_id} снят с должности администратора.", reply_markup=main_keyboard())
    try: await bot.send_message(user_id, "⚠️ Вы были сняты с должности администратора.")
    except: pass

@dp.callback_query(F.data == "admin_give_premium")
async def give_premium_cb(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id): return
    await callback.message.delete()
    await _ask_nickname_for(callback.message, state, "give_premium")

@dp.callback_query(F.data == "admin_remove_premium")
async def remove_premium_cb(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id): return
    await callback.message.delete()
    await _ask_nickname_for(callback.message, state, "remove_premium")

@dp.callback_query(F.data == "admin_give_verify")
async def give_verify_cb(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id): return
    await callback.message.delete()
    await _ask_nickname_for(callback.message, state, "give_verify")

@dp.callback_query(F.data == "admin_remove_verify")
async def remove_verify_cb(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id): return
    await callback.message.delete()
    await _ask_nickname_for(callback.message, state, "remove_verify")

@dp.callback_query(F.data == "admin_ban")
async def ban_cb(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id): return
    await callback.message.delete()
    await _ask_nickname_for(callback.message, state, "ban")

@dp.callback_query(F.data == "admin_unban")
async def unban_cb(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id): return
    await callback.message.delete()
    await _ask_nickname_for(callback.message, state, "unban")

@dp.callback_query(F.data == "admin_add_admin")
async def add_admin_cb(callback: CallbackQuery, state: FSMContext):
    if not await is_leader(callback.from_user.id):
        await callback.answer("Только руководитель.", show_alert=True)
        return
    await callback.message.delete()
    await _ask_nickname_for(callback.message, state, "add_admin")

@dp.callback_query(F.data == "admin_remove_admin")
async def remove_admin_cb(callback: CallbackQuery, state: FSMContext):
    if not await is_leader(callback.from_user.id):
        await callback.answer("Только руководитель.", show_alert=True)
        return
    await callback.message.delete()
    await _ask_nickname_for(callback.message, state, "remove_admin")

@dp.message(AdminNickInput.waiting_nickname)
async def admin_nickname_handler(message: Message, state: FSMContext, bot: Bot):
    await _process_nickname(message, state, bot)

@dp.message(AdminReasonInput.waiting_reason)
async def admin_reason_handler(message: Message, state: FSMContext):
    await state.update_data(reason=message.text)
    await message.answer("Введи срок бана (часов или 'permanent'):")
    await state.set_state(AdminDurationInput.waiting_duration)

@dp.message(AdminDurationInput.waiting_duration)
async def admin_duration_handler(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    user_id = data['ban_user_id']
    reason = data['reason']
    dur = message.text.lower()
    if dur == "permanent":
        until = "permanent"
    else:
        try:
            hours = int(dur)
            until = (datetime.now() + timedelta(hours=hours)).isoformat()
        except:
            await message.answer("Неверный формат. Введите число часов или 'permanent'.")
            return
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR REPLACE INTO bans VALUES (?,?,?)", (user_id, reason, until))
        await db.commit()
    await message.answer(f"✅ Пользователь {user_id} забанен до {until}.", reply_markup=main_keyboard())
    try: await bot.send_message(user_id, f"🚫 Вы были забанены. Причина: {reason}. Срок: {until}")
    except: pass
    await state.clear()

@dp.callback_query(F.data == "admin_test_shuffle")
async def test_shuffle_cb(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id): return
    await callback.message.delete()
    await callback.message.answer("Введи ID лобби для тестовой жеребьёвки:")
    await state.set_state(AdminTestShuffle.waiting_lobby_id)

@dp.message(AdminTestShuffle.waiting_lobby_id)
async def test_shuffle_process(message: Message, state: FSMContext, bot: Bot):
    lid = int(message.text)
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT host_id, format, map FROM lobbies WHERE id=?", (lid,))
        lobby = await cursor.fetchone()
        if not lobby:
            await message.answer("Лобби не найдено.")
            await state.clear()
            return
        host_id, fmt, map_name = lobby
        cursor = await db.execute("SELECT user_id FROM lobby_players WHERE lobby_id=?", (lid,))
        players = [row[0] for row in await cursor.fetchall()]
        if len(players) < 2:
            await message.answer("⚠️ В лобби меньше 2 игроков, тестовая жеребьёвка невозможна.")
            await state.clear()
            return
        random.shuffle(players)
        half = len(players)//2
        team1, team2 = players[:half], players[half:]
        for uid in team1: await db.execute("UPDATE lobby_players SET team=1 WHERE lobby_id=? AND user_id=?", (lid, uid))
        for uid in team2: await db.execute("UPDATE lobby_players SET team=2 WHERE lobby_id=? AND user_id=?", (lid, uid))
        await db.execute("UPDATE lobbies SET status='in_progress' WHERE id=?", (lid,))
        await db.commit()

    teams = {}
    for uid in team1: teams[uid] = "CT"
    for uid in team2: teams[uid] = "T"
    draw_data = {"number": lid, "map": map_name, "format": fmt, "teams": teams, "host_id": host_id}
    try:
        img = await generate_draft_image(draw_data, bot)
        if img:
            temp_path = save_image_temp(img)
            bio = FSInputFile(temp_path)
            await message.answer_photo(bio, caption="Тестовая жеребьёвка")
            os.unlink(temp_path)
    except:
        pass
    await message.answer("✅ Тестовая жеребьёвка выполнена.", reply_markup=main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "admin_review_ticket")
async def review_tickets_cb(callback: CallbackQuery):
    if not await is_admin(callback.from_user.id): return
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT id, user_id, type, content FROM tickets WHERE status='open' LIMIT 10")
        tickets = await cursor.fetchall()
    if not tickets:
        await callback.message.edit_text("Нет открытых тикетов.", reply_markup=back_to_menu())
        return
    text = "📋 Открытые тикеты:\n"
    for t in tickets:
        text += f"#{t[0]} от {t[1]} ({t[2]}): {t[3][:100]}...\n\n"
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Закрыть тикет", callback_data="admin_close_ticket")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="admin_panel_back")]
    ])
    await callback.message.edit_text(text, reply_markup=markup)

@dp.callback_query(F.data == "admin_close_ticket")
async def close_ticket_cb(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введи номер тикета:")
    await state.set_state(AdminTicketReview.waiting_ticket_id)

@dp.message(AdminTicketReview.waiting_ticket_id)
async def close_ticket_process(message: Message, state: FSMContext):
    if not message.text.isdigit(): await message.answer("Число."); return
    tid = int(message.text)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE tickets SET status='closed' WHERE id=?", (tid,))
        await db.commit()
    await message.answer(f"Тикет #{tid} закрыт.", reply_markup=main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "admin_panel_back")
async def back_admin_cb(callback: CallbackQuery):
    await callback.message.edit_text("Админ-панель", reply_markup=admin_panel_keyboard())

@dp.callback_query(F.data == "main_menu")
async def go_main_menu_cb(callback: CallbackQuery):
    await callback.message.delete()
    await callback.message.answer("Главное меню", reply_markup=main_keyboard())

# ==================== ЗАПУСК ====================
async def main():
    await init_db()
    bot = Bot(token=BOT_TOKEN)
    await dp.start_polling(bot)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
