import os
import time
import secrets
import string
import hashlib
import requests
from flask import Flask, request, redirect, url_for, session, jsonify
from datetime import timedelta, datetime
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2 import pool
import re
from functools import lru_cache

### --- CONFIGURATION ---
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "CHANGE_ME_TO_A_RANDOM_STRING")

if not NEON_DATABASE_URL:
    raise RuntimeError("Missing required environment variable: NEON_DATABASE_URL")

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024  # 1GB
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

GAME_CREATION_COST = 240
PASTE_CREATION_COST = 240

# --- Thread-Safe Connection Pooling ---
db_pool = pool.ThreadedConnectionPool(1, 20, NEON_DATABASE_URL)

def get_db():
    return db_pool.getconn()

def return_db(conn):
    db_pool.putconn(conn)

def get_db_cursor():
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    return conn, cur

def execute_query(query, params=None, fetch_one=False, fetch_all=False, commit=False):
    conn = None
    cur = None
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(query, params or ())
        result = None
        if fetch_one:
            result = cur.fetchone()
        elif fetch_all:
            result = cur.fetchall()
        if commit:
            conn.commit()
        else:
            conn.commit()  # Always clean up read-only transaction state blocks
        return result
    except Exception as e:
        if conn:
            conn.rollback()
        raise e
    finally:
        if cur:
            cur.close()
        if conn:
            return_db(conn)

# --- Helper Functions ---
def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def generate_random_password(length=8):
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(length))

def get_user_currency(username):
    result = execute_query(
        "SELECT currency FROM users WHERE username = %s;",
        (username,),
        fetch_one=True
    )
    return result['currency'] if result else 0

def add_currency(username, amount):
    execute_query(
        "UPDATE users SET currency = currency + %s WHERE username = %s;",
        (amount, username),
        commit=True
    )

def spend_currency(username, amount):
    result = execute_query(
        "UPDATE users SET currency = currency - %s WHERE username = %s AND currency >= %s RETURNING currency;",
        (amount, username, amount),
        fetch_one=True,
        commit=True
    )
    return result is not None

def create_promo_code(code, amount, max_uses=0, created_by=""):
    try:
        execute_query(
            "INSERT INTO promo_codes (code, amount, max_uses, uses, created_by, created_at) VALUES (%s, %s, %s, 0, %s, %s);",
            (code.upper(), amount, max_uses, created_by, time.time()),
            commit=True
        )
        return True
    except:
        return False

def redeem_promo_code(username, code):
    conn, cur = get_db_cursor()
    try:
        cur.execute("SELECT * FROM promo_codes WHERE code = %s;", (code.upper(),))
        promo = cur.fetchone()
        if not promo:
            return False, "Invalid promo code."
        
        if promo['max_uses'] > 0 and promo['uses'] >= promo['max_uses']:
            return False, "This code has reached its maximum uses."
        
        cur.execute("SELECT * FROM promo_redemptions WHERE username = %s AND code = %s;", (username, code.upper()))
        if cur.fetchone():
            return False, "You have already redeemed this code."
        
        cur.execute("UPDATE promo_codes SET uses = uses + 1 WHERE code = %s;", (code.upper(),))
        cur.execute("INSERT INTO promo_redemptions (username, code, redeemed_at) VALUES (%s, %s, %s);", 
                    (username, code.upper(), time.time()))
        cur.execute("UPDATE users SET currency = currency + %s WHERE username = %s;", (promo['amount'], username))
        conn.commit()
        return True, promo['amount']
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        return_db(conn)

def get_all_promo_codes():
    result = execute_query("SELECT * FROM promo_codes ORDER BY created_at DESC;", fetch_all=True)
    return [dict(r) for r in result] if result else []

def delete_promo_code(code):
    execute_query("DELETE FROM promo_codes WHERE code = %s;", (code.upper(),), commit=True)

def get_roblox_avatar_url(username):
    if not username:
        return DEFAULT_PROFILE_PIC
    try:
        u_res = requests.post(
            "https://users.roblox.com/v1/usernames/users",
            json={"usernames": [username], "excludeBannedUsers": True},
            timeout=5,
        )
        if u_res.status_code != 200:
            return DEFAULT_PROFILE_PIC
        user_data = u_res.json()
        if 'data' not in user_data or len(user_data['data']) == 0:
            return DEFAULT_PROFILE_PIC
        uid = user_data['data'][0]['id']
        t_res = requests.get(
            f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false",
            timeout=5,
        )
        if t_res.status_code != 200:
            return DEFAULT_PROFILE_PIC
        thumb_data = t_res.json()
        if 'data' not in thumb_data or len(thumb_data['data']) == 0:
            return DEFAULT_PROFILE_PIC
        return thumb_data['data'][0]['imageUrl']
    except Exception:
        return DEFAULT_PROFILE_PIC

@lru_cache(maxsize=128)
def cached_get_user(username):
    return get_user(username)

def invalidate_user_cache(username):
    cached_get_user.cache_clear()

def get_user(username):
    result = execute_query("SELECT * FROM users WHERE username = %s;", (username,), fetch_one=True)
    return dict(result) if result else None

def get_all_users():
    result = execute_query("SELECT * FROM users;", fetch_all=True)
    return [dict(r) for r in result] if result else []

def get_all_games(limit=None, offset=0):
    if limit is not None:
        result = execute_query(
            "SELECT * FROM games ORDER BY position ASC LIMIT %s OFFSET %s;",
            (limit, offset),
            fetch_all=True
        )
    else:
        result = execute_query("SELECT * FROM games ORDER BY position ASC;", fetch_all=True)
    return [dict(r) for r in result] if result else []

def get_games_count():
    result = execute_query("SELECT COUNT(*) as cnt FROM games;", fetch_one=True)
    return result['cnt'] if result else 0

def get_game(gid):
    result = execute_query("SELECT * FROM games WHERE id = %s;", (gid,), fetch_one=True)
    return dict(result) if result else None

def get_setting(key, default=""):
    result = execute_query("SELECT value FROM settings WHERE key = %s;", (key,), fetch_one=True)
    return result['value'] if result else default

def set_setting(key, value):
    execute_query(
        "INSERT INTO settings (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;",
        (key, value),
        commit=True
    )

def is_admin(username):
    user = get_user(username)
    return bool(user and user.get('is_admin', False))

def get_display_name(username):
    user = get_user(username)
    return user.get('display_name', username) if user else username

def get_pfp(username):
    user = get_user(username)
    rbx = user.get('rbx') if user else None
    return get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC

def count_pending_applications():
    result = execute_query("SELECT COUNT(*) as cnt FROM applications WHERE status = 'pending';", fetch_one=True)
    return result['cnt'] if result else 0

def is_banned(username):
    result = execute_query("SELECT * FROM bans WHERE username = %s;", (username,), fetch_one=True)
    if not result:
        return False, None
    ban_info = dict(result)
    if ban_info.get('permanent', False):
        return True, ban_info
    expiry = ban_info.get('expires', 0)
    if expiry and expiry > 0 and time.time() > expiry:
        execute_query("DELETE FROM bans WHERE username = %s;", (username,), commit=True)
        return False, None
    return True, ban_info

def update_last_online(username):
    execute_query("UPDATE users SET last_online = %s WHERE username = %s;", (time.time(), username), commit=True)

def format_last_online(ts):
    if not ts:
        return "Never"
    diff = time.time() - float(ts)
    if diff < 60:
        return "Just now"
    elif diff < 3600:
        m = int(diff // 60)
        return f"{m} minute{'s' if m != 1 else ''} ago"
    elif diff < 86400:
        h = int(diff // 3600)
        return f"{h} hour{'s' if h != 1 else ''} ago"
    elif diff < 604800:
        d = int(diff // 86400)
        return f"{d} day{'s' if d != 1 else ''} ago"
    else:
        return datetime.fromtimestamp(float(ts)).strftime('%Y-%m-%d')

def move_game_to_position(gid, new_pos):
    all_games = get_all_games()
    if len(all_games) <= 1:
        return
    game_to_move = next((g for g in all_games if g['id'] == gid), None)
    if game_to_move is None:
        return
    old_pos = game_to_move['position']
    new_pos = max(0, min(new_pos, len(all_games) - 1))
    if old_pos == new_pos:
        return
    
    conn, cur = get_db_cursor()
    try:
        if new_pos > old_pos:
            cur.execute("UPDATE games SET position = position - 1 WHERE position > %s AND position <= %s;", (old_pos, new_pos))
        else:
            cur.execute("UPDATE games SET position = position + 1 WHERE position >= %s AND position < %s;", (new_pos, old_pos))
        cur.execute("UPDATE games SET position = %s WHERE id = %s;", (new_pos, gid))
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        return_db(conn)

def create_paste(creator, title, content, privacy, expires_at=0, password=None):
    paste_id = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
    if password:
        password = hash_password(password)
    execute_query(
        "INSERT INTO pastes (id, creator, title, content, created_at, expires_at, privacy, password, views) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0);",
        (paste_id, creator, title, content, time.time(), expires_at, privacy, password),
        commit=True
    )
    return paste_id

def get_paste(paste_id):
    conn, cur = get_db_cursor()
    try:
        cur.execute("SELECT * FROM pastes WHERE id = %s;", (paste_id,))
        row = cur.fetchone()
        if not row:
            return None
        paste = dict(row)
        if paste.get('expires_at', 0) > 0 and time.time() > paste['expires_at']:
            cur.execute("DELETE FROM pastes WHERE id = %s;", (paste_id,))
            conn.commit()
            return None
        conn.commit()
        return paste
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        return_db(conn)

def update_paste(paste_id, title, content, privacy, expires_at=0, password=None):
    if password is not None:
        execute_query(
            "UPDATE pastes SET title=%s, content=%s, privacy=%s, expires_at=%s, password=%s WHERE id=%s;",
            (title, content, privacy, expires_at, hash_password(password) if password else None, paste_id),
            commit=True
        )
    else:
        execute_query(
            "UPDATE pastes SET title=%s, content=%s, privacy=%s, expires_at=%s WHERE id=%s;",
            (title, content, privacy, expires_at, paste_id),
            commit=True
        )

def delete_paste(paste_id):
    execute_query("DELETE FROM pastes WHERE id = %s;", (paste_id,), commit=True)

def get_user_pastes(username):
    result = execute_query(
        "SELECT * FROM pastes WHERE creator = %s ORDER BY created_at DESC;",
        (username,),
        fetch_all=True
    )
    return [dict(r) for r in result] if result else []

def get_recent_pastes(limit=20):
    result = execute_query(
        "SELECT * FROM pastes WHERE privacy IN ('public','unlisted') AND (expires_at = 0 OR expires_at > %s) ORDER BY created_at DESC LIMIT %s;",
        (int(time.time()), limit),
        fetch_all=True
    )
    return [dict(r) for r in result] if result else []

# --- CSS - Modern Dark Glassmorphism Architecture ---
CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap');

:root {
    --bg-primary: #08080c;
    --bg-secondary: rgba(15, 15, 25, 0.6);
    --bg-card: rgba(22, 22, 38, 0.45);
    --bg-card-hover: rgba(30, 30, 52, 0.6);
    --bg-input: rgba(10, 10, 18, 0.5);
    --border: rgba(255, 255, 255, 0.06);
    --border-hover: rgba(255, 255, 255, 0.12);
    --accent: #f3f4f6;
    --accent-dim: #9ca3af;
    --text-primary: #f9fafb;
    --text-secondary: #9ca3af;
    --text-muted: #6b7280;
    --danger: #ef4444;
    --danger-dim: #dc2626;
    --success: #10b981;
    --warning: #f59e0b;
    --sidebar-width: 240px;
    --header-height: 64px;
    --radius: 12px;
    --radius-lg: 16px;
    --transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
    --shadow: 0 4px 30px rgba(0, 0, 0, 0.4);
    --shadow-lg: 0 10px 40px rgba(0, 0, 0, 0.6);
    --glass: blur(12px);
}

* { margin: 0; padding: 0; box-sizing: border-box; }

body {
    font-family: 'Inter', sans-serif;
    background: var(--bg-primary);
    background-image: 
        radial-gradient(at 0% 0%, rgba(31, 27, 46, 0.3) 0px, transparent 50%),
        radial-gradient(at 100% 100%, rgba(21, 28, 41, 0.3) 0px, transparent 50%);
    color: var(--text-primary);
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    font-size: 14px;
    line-height: 1.5;
}

body::before {
    content: '';
    position: fixed;
    inset: 0;
    background-image: url("data:image/svg+xml,%3Csvg viewBox='0 0 200 200' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='0.02'/%3E%3C/svg%3E");
    pointer-events: none;
    z-index: 0;
}

.header {
    background: rgba(10, 10, 15, 0.5);
    backdrop-filter: var(--glass);
    -webkit-backdrop-filter: var(--glass);
    border-bottom: 1px solid var(--border);
    padding: 0 28px;
    height: var(--header-height);
    display: flex;
    align-items: center;
    justify-content: space-between;
    position: sticky;
    top: 0;
    z-index: 100;
    animation: slideDown 0.4s ease;
}

@keyframes slideDown {
    from { transform: translateY(-100%); opacity: 0; }
    to { transform: translateY(0); opacity: 1; }
}

.logo {
    display: flex;
    align-items: center;
    gap: 8px;
}

.logo-dot {
    width: 8px;
    height: 8px;
    background: var(--text-primary);
    border-radius: 50%;
    animation: pulse 2.5s ease infinite;
}

.logo-dot-2 {
    width: 6px;
    height: 6px;
    background: var(--text-secondary);
    border-radius: 50%;
    animation: pulse 2.5s ease infinite 0.4s;
}

.logo-dot-3 {
    width: 4px;
    height: 4px;
    background: var(--text-muted);
    border-radius: 50%;
    animation: pulse 2.5s ease infinite 0.8s;
}

@keyframes pulse {
    0%, 100% { opacity: 1; transform: scale(1); }
    50% { opacity: 0.3; transform: scale(0.8); }
}

.user-info {
    display: flex;
    align-items: center;
    gap: 12px;
    cursor: pointer;
    padding: 8px 16px;
    border-radius: var(--radius);
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid var(--border);
    backdrop-filter: var(--glass);
    -webkit-backdrop-filter: var(--glass);
    transition: var(--transition);
}

.user-info:hover {
    background: rgba(255, 255, 255, 0.07);
    border-color: var(--border-hover);
    transform: translateY(-1px);
}

.user-avatar {
    width: 26px;
    height: 26px;
    border-radius: 50%;
    object-fit: cover;
    border: 1px solid rgba(255, 255, 255, 0.1);
}

.username { font-size: 13px; font-weight: 500; color: var(--text-primary); }

.currency-badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 14px;
    background: rgba(245, 158, 11, 0.08);
    border: 1px solid rgba(245, 158, 11, 0.2);
    border-radius: var(--radius);
    font-size: 13px;
    font-weight: 600;
    color: var(--warning);
    backdrop-filter: var(--glass);
    -webkit-backdrop-filter: var(--glass);
}

.announcement {
    background: rgba(245, 158, 11, 0.05);
    color: var(--text-secondary);
    text-align: center;
    padding: 10px;
    font-size: 13px;
    border-bottom: 1px solid var(--border);
    backdrop-filter: var(--glass);
    -webkit-backdrop-filter: var(--glass);
}

.announcement i { margin-right: 8px; color: var(--warning); }

.layout { display: flex; flex: 1; overflow: hidden; position: relative; z-index: 1; }

.sidebar {
    width: var(--sidebar-width);
    background: rgba(10, 10, 15, 0.3);
    backdrop-filter: var(--glass);
    -webkit-backdrop-filter: var(--glass);
    border-right: 1px solid var(--border);
    padding: 24px 16px;
    overflow-y: auto;
    height: calc(100vh - var(--header-height));
    position: sticky;
    top: var(--header-height);
    animation: slideRight 0.4s ease;
}

@keyframes slideRight {
    from { transform: translateX(-20px); opacity: 0; }
    to { transform: translateX(0); opacity: 1; }
}

.nav-section {
    font-size: 11px;
    font-weight: 700;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 1.5px;
    padding: 0 12px;
    margin: 20px 0 8px 0;
}

.nav-section:first-child { margin-top: 0; }

.nav-item {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 11px 14px;
    color: var(--text-secondary);
    text-decoration: none;
    font-size: 14px;
    font-weight: 500;
    border-radius: var(--radius);
    margin-bottom: 4px;
    transition: var(--transition);
    position: relative;
    border: 1px solid transparent;
}

.nav-item i { width: 18px; font-size: 14px; text-align: center; color: var(--text-muted); transition: var(--transition); }

.nav-item:hover { 
    background: rgba(255, 255, 255, 0.04); 
    color: var(--text-primary);
    border-color: rgba(255, 255, 255, 0.02);
}

.nav-item:hover i { color: var(--text-primary); }

.nav-item.active {
    background: rgba(255, 255, 255, 0.06);
    color: var(--text-primary);
    border-color: var(--border);
}

.nav-item.active i { color: var(--text-primary); }

.pending-dot {
    position: absolute;
    top: 50%;
    transform: translateY(-50%);
    right: 14px;
    width: 6px;
    height: 6px;
    background: var(--danger);
    border-radius: 50%;
    box-shadow: 0 0 8px var(--danger);
}

.divider { height: 1px; background: var(--border); margin: 20px 0; }

.logout-item { color: var(--danger); }
.logout-item i { color: rgba(239, 68, 68, 0.6); }
.logout-item:hover { background: rgba(239, 68, 68, 0.08); color: var(--danger); border-color: rgba(239, 68, 68, 0.15); }
.logout-item:hover i { color: var(--danger); }

.main-content {
    flex: 1;
    overflow-y: auto;
    padding: 32px 40px 80px 40px;
    background: transparent;
    animation: fadeIn 0.4s ease;
}

@keyframes fadeIn {
    from { opacity: 0; transform: translateY(10px); }
    to { opacity: 1; transform: translateY(0); }
}

.card {
    background: var(--bg-card);
    backdrop-filter: var(--glass);
    -webkit-backdrop-filter: var(--glass);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    padding: 28px;
    margin-bottom: 24px;
    transition: var(--transition);
    box-shadow: var(--shadow);
    animation: cardIn 0.4s cubic-bezier(0.4, 0, 0.2, 1) both;
}

@keyframes cardIn {
    from { opacity: 0; transform: translateY(16px) scale(0.98); }
    to { opacity: 1; transform: translateY(0) scale(1); }
}

.card:hover { 
    border-color: var(--border-hover); 
    background: var(--bg-card-hover); 
    box-shadow: var(--shadow-lg); 
}

.page-title {
    font-size: 22px;
    font-weight: 700;
    color: var(--text-primary);
    margin-bottom: 24px;
    display: flex;
    align-items: center;
    gap: 12px;
    letter-spacing: -0.4px;
}

.page-title i { color: var(--accent-dim); font-size: 20px; }

.welcome-card {
    text-align: center;
    max-width: 580px;
    margin: 40px auto;
    padding: 52px 44px;
}

.welcome-icon {
    font-size: 52px;
    color: var(--accent-dim);
    margin-bottom: 24px;
    display: inline-block;
}

.welcome-title { font-size: 28px; font-weight: 700; color: var(--text-primary); margin-bottom: 12px; letter-spacing: -0.6px; }
.welcome-text { color: var(--text-secondary); font-size: 15px; line-height: 1.7; }

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 20px; margin-top: 20px; }

.game-card {
    cursor: pointer;
    overflow: hidden;
    padding: 0;
    background: var(--bg-card);
    backdrop-filter: var(--glass);
    -webkit-backdrop-filter: var(--glass);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    transition: var(--transition);
    box-shadow: var(--shadow);
}

.game-card:hover { 
    border-color: var(--border-hover); 
    transform: translateY(-4px); 
    box-shadow: var(--shadow-lg); 
    background: var(--bg-card-hover); 
}

.media-preview { width: 100%; height: 154px; object-fit: cover; background: rgba(0,0,0,0.2); transition: var(--transition); }
.media-title { font-size: 15px; font-weight: 600; margin: 14px 16px 4px 16px; color: var(--text-primary); }
.media-creator { font-size: 13px; color: var(--text-secondary); display: flex; align-items: center; gap: 6px; padding: 0 16px 14px 16px; }
.media-creator i { color: var(--text-muted); }
.manage-link { display: inline-flex; align-items: center; gap: 4px; margin: 4px 16px 14px 16px; font-size: 13px; color: var(--text-secondary); text-decoration: none; font-weight: 500; transition: var(--transition); }
.manage-link:hover { color: var(--text-primary); }

.form-group { margin-bottom: 20px; }
label { display: block; margin-bottom: 8px; font-size: 12px; font-weight: 600; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 0.8px; }

input, textarea, select {
    width: 100%;
    padding: 12px 16px;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    font-size: 14px;
    color: var(--text-primary);
    transition: var(--transition);
    font-family: inherit;
    outline: none;
}

input:focus, textarea:focus, select:focus {
    border-color: var(--border-hover);
    background: rgba(20, 20, 35, 0.6);
    box-shadow: 0 0 0 3px rgba(255,255,255,0.03);
}

textarea { resize: vertical; min-height: 100px; }
select option { background: #0f0f18; color: var(--text-primary); }

.btn {
    padding: 11px 22px;
    border: 1px solid transparent;
    border-radius: var(--radius);
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    transition: var(--transition);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    text-decoration: none;
    font-family: inherit;
}

.btn-primary { background: rgba(255, 255, 255, 0.9); color: #000; border-color: rgba(255, 255, 255, 0.9); }
.btn-primary:hover { background: #ffffff; transform: translateY(-1px); box-shadow: 0 4px 15px rgba(255,255,255,0.15); }
.btn-danger { background: transparent; color: var(--danger); border-color: rgba(239, 68, 68, 0.3); }
.btn-danger:hover { background: var(--danger); color: white; border-color: var(--danger); transform: translateY(-1px); box-shadow: 0 4px 15px rgba(239, 68, 68, 0.2); }
.btn-secondary { background: rgba(255,255,255,0.03); color: var(--text-primary); border-color: var(--border); }
.btn-secondary:hover { background: rgba(255,255,255,0.06); border-color: var(--border-hover); transform: translateY(-1px); }
.btn-success { background: transparent; color: var(--success); border-color: rgba(16, 185, 129, 0.3); }
.btn-success:hover { background: var(--success); color: white; border-color: var(--success); transform: translateY(-1px); box-shadow: 0 4px 15px rgba(16, 185, 129, 0.2); }
.btn-ghost { background: transparent; color: var(--text-secondary); border-color: transparent; padding: 6px 12px; font-size: 13px; }
.btn-ghost:hover { color: var(--text-primary); background: rgba(255,255,255,0.04); }

.btn:disabled {
    opacity: 0.4;
    cursor: not-allowed;
    pointer-events: none;
}

.search-bar { position: relative; flex: 1; max-width: 300px; }
.search-bar i { position: absolute; left: 14px; top: 50%; transform: translateY(-50%); color: var(--text-muted); font-size: 13px; pointer-events: none; }
.search-bar input { padding-left: 38px; height: 42px; }
.search-count { font-size: 13px; color: var(--text-muted); margin-top: 12px; min-height: 20px; }

.table-container { overflow-x: auto; margin-top: 16px; border-radius: var(--radius); border: 1px solid var(--border); background: rgba(0,0,0,0.1); }
table { width: 100%; border-collapse: collapse; }
th { text-align: left; padding: 14px 18px; border-bottom: 1px solid var(--border); font-weight: 600; color: var(--text-muted); font-size: 11px; text-transform: uppercase; letter-spacing: 1px; background: rgba(255,255,255,0.01); }
td { padding: 14px 18px; border-bottom: 1px solid var(--border); color: var(--text-primary); font-size: 14px; }
tr:last-child td { border-bottom: none; }
tr:hover td { background: rgba(255,255,255,0.01); }

.status-banned { color: var(--danger); font-weight: 600; }
.status-active { color: var(--success); font-weight: 600; }
.status-admin { color: var(--warning); font-weight: 600; }

.badge { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; border-radius: 6px; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.6px; }
.badge-admin { background: rgba(255, 255, 255, 0.05); color: var(--text-secondary); border: 1px solid var(--border); }
.badge-danger { background: rgba(239, 68, 68, 0.08); color: var(--danger); border: 1px solid rgba(239, 68, 68, 0.15); }
.badge-success { background: rgba(16, 185, 129, 0.08); color: var(--success); border: 1px solid rgba(16, 185, 129, 0.15); }
.badge-warning { background: rgba(245, 158, 11, 0.08); color: var(--warning); border: 1px solid rgba(245, 158, 11, 0.15); }

.ban-notice { max-width: 500px; margin: 80px auto; padding: 44px; background: var(--bg-card); backdrop-filter: var(--glass); -webkit-backdrop-filter: var(--glass); border: 1px solid var(--border); border-radius: var(--radius-lg); text-align: center; box-shadow: var(--shadow-lg); }
.ban-notice i { font-size: 52px; margin-bottom: 20px; color: var(--danger); }
.ban-notice h1 { font-size: 26px; margin-bottom: 18px; color: var(--danger); letter-spacing: -0.5px; }
.ban-notice p { color: var(--text-secondary); line-height: 1.7; margin-bottom: 8px; font-size: 14px; }
.ban-notice hr { border: none; border-top: 1px solid var(--border); margin: 24px 0; }

.application-card { background: rgba(255,255,255,0.01); border: 1px solid var(--border); border-radius: var(--radius); padding: 20px; margin-bottom: 14px; }
.application-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; padding-bottom: 12px; border-bottom: 1px solid var(--border); }
.application-actions { display: flex; gap: 12px; margin-top: 16px; }

/* --- PROFILE --- */
.profile-header { display: flex; gap: 32px; align-items: center; flex-wrap: wrap; }
.profile-avatar-wrap { position: relative; flex-shrink: 0; }
.profile-avatar { width: 100px; height: 100px; border-radius: 50%; object-fit: cover; border: 2px solid var(--border-hover); display: block; }
.profile-info { flex: 1; min-width: 220px; }
.profile-name { font-size: 24px; font-weight: 700; color: var(--text-primary); margin-bottom: 6px; letter-spacing: -0.5px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.profile-handle { font-size: 14px; color: var(--text-secondary); margin-bottom: 4px; display: flex; align-items: center; gap: 8px; }
.profile-handle i { color: var(--text-muted); }
.profile-meta { display: flex; gap: 20px; margin-top: 12px; flex-wrap: wrap; }
.profile-meta-item { font-size: 13px; color: var(--text-secondary); display: flex; align-items: center; gap: 6px; }

.about-section { margin-top: 24px; padding-top: 24px; border-top: 1px solid var(--border); }
.about-text { font-size: 14px; color: var(--text-secondary); line-height: 1.7; white-space: pre-wrap; }
.about-empty { font-size: 13px; color: var(--text-muted); font-style: italic; }
.about-edit-form { margin-top: 16px; }

.admin-form-group { margin-bottom: 14px; }
.admin-form-row { display: flex; gap: 12px; flex-wrap: wrap; align-items: flex-end; }
.admin-form-row input, .admin-form-row select { flex: 1; min-width: 140px; }

.section-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; flex-wrap: wrap; gap: 14px; }

.paste-content { font-family: 'Courier New', Courier, monospace; font-size: 14px; white-space: pre-wrap; word-break: break-word; line-height: 1.6; color: rgba(255,255,255,0.85); background: rgba(0,0,0,0.2); padding: 20px; border-radius: var(--radius); border: 1px solid var(--border); margin-top: 16px; }
.code-editor { font-family: 'Courier New', Courier, monospace; width: 100%; height: 420px; padding: 16px; background: rgba(0,0,0,0.2); border: 1px solid var(--border); border-radius: var(--radius); resize: vertical; color: var(--text-primary); font-size: 14px; line-height: 1.5; }

.empty-state { text-align: center; padding: 56px 28px; color: var(--text-secondary); }
.empty-state i { font-size: 44px; color: var(--text-muted); margin-bottom: 16px; display: block; }
.empty-state h3 { font-size: 17px; font-weight: 600; color: var(--text-secondary); margin-bottom: 6px; }
.empty-state p { font-size: 14px; color: var(--text-muted); }

.load-more { display: flex; justify-content: center; margin-top: 24px; }

.spinner {
    width: 22px; height: 22px;
    border: 2px solid rgba(255,255,255,0.1);
    border-top-color: var(--text-secondary);
    border-radius: 50%;
    animation: spin 0.6s linear infinite;
    display: inline-block;
}
@keyframes spin { to { transform: rotate(360deg); } }

::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.08); border-radius: 10px; }
::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.15); }

@media (max-width: 768px) {
    :root { --sidebar-width: 64px; --header-height: 60px; }
    .sidebar { padding: 20px 8px; }
    .nav-section { display: none; }
    .nav-item { padding: 12px; justify-content: center; border-radius: var(--radius); }
    .nav-item i { font-size: 18px; }
    .nav-item span { display: none; }
    .main-content { padding: 24px 20px 80px 20px; }
    .card { padding: 22px; }
    .grid { grid-template-columns: 1fr; }
    .search-bar { max-width: 100%; }
}
"""

LIVE_JS = """
setInterval(function(){
    fetch('/api/status').then(r => r.json()).then(d => {
        if(d.banned) { window.location.href = '/banned'; }
    }).catch(()=>{});
}, 5000);

document.addEventListener('DOMContentLoaded', function() {
    const cards = document.querySelectorAll('.card, .game-card, .application-card');
    cards.forEach((el, i) => {
        el.style.animationDelay = (i * 0.04) + 's';
    });
});
"""

FA = '<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">'
BASE = """<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">{fa}<style>{css}</style></head><body>{body}<script>{live}</script></body></html>"""

def render(body, extra_css=""):
    return BASE.format(fa=FA, css=CSS + extra_css, live=LIVE_JS, body=body)

# --- Middleware ---
@app.before_request
def security_check():
    if request.path.startswith('/static'):
        return None
    u = session.get('u')
    public_routes = [
        'login', 'api_status', 'static', 'logout', 'banned_page',
        'reset_password', 'api_messages', 'apply', 'application_status',
        'api_games', 'api_users', 'raw_paste'
    ]
    if request.endpoint in public_routes:
        return None
    if not u:
        return redirect(url_for('login'))
    banned, ban_info = is_banned(u)
    if banned:
        if request.endpoint != 'banned_page':
            return redirect(url_for('banned_page'))
    user_data = get_user(u)
    if user_data and user_data.get('must_reset_password', False):
        if request.endpoint not in ['reset_password']:
            return redirect(url_for('reset_password'))
    if user_data and not user_data.get('rbx'):
        if request.endpoint not in ['link_roblox', 'reset_password']:
            return redirect(url_for('link_roblox'))
    if u:
        update_last_online(u)

# --- API endpoints ---
@app.route('/api/status')
def api_status():
    u = session.get('u', '')
    banned, _ = is_banned(u) if u else (False, None)
    return jsonify({"u": u, "banned": banned})

@app.route('/api/games')
def api_games():
    if 'u' not in session:
        return jsonify({'error': 'Not logged in'}), 401
    u = session['u']
    offset = request.args.get('offset', 0, type=int)
    limit = request.args.get('limit', 5, type=int)
    q = request.args.get('q', '').strip()
    is_user_admin = is_admin(u)

    conn, cur = get_db_cursor()
    try:
        if q:
            pattern = f'%{q}%'
            cur.execute(
                "SELECT * FROM games WHERE LOWER(title) LIKE LOWER(%s) OR LOWER(creator) LIKE LOWER(%s) ORDER BY position ASC LIMIT %s OFFSET %s;",
                (pattern, pattern, limit, offset)
            )
            games = [dict(r) for r in cur.fetchall()]
            cur.execute(
                "SELECT COUNT(*) as cnt FROM games WHERE LOWER(title) LIKE LOWER(%s) OR LOWER(creator) LIKE LOWER(%s);",
                (pattern, pattern)
            )
        else:
            cur.execute("SELECT * FROM games ORDER BY position ASC LIMIT %s OFFSET %s;", (limit, offset))
            games = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT COUNT(*) as cnt FROM games;")
        total = cur.fetchone()['cnt']
        conn.commit()  # Clean up the connection state before returning it to the pool
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        return_db(conn)

    result = []
    for g in games:
        result.append({
            'id': g['id'],
            'title': g.get('title', ''),
            'thumb': g.get('thumb') or DEFAULT_GAME_THUMB,
            'creator': g.get('creator', ''),
            'creator_display': get_display_name(g.get('creator', '')),
            'can_edit': g['creator'] == u or is_user_admin,
            'position': g.get('position', 0),
        })
    return jsonify({'games': result, 'total': total, 'offset': offset, 'limit': limit})

@app.route('/api/users')
def api_users():
    if 'u' not in session:
        return jsonify({'error': 'Not logged in'}), 401
    all_users_list = get_all_users()
    result = []
    for u_row in all_users_list:
        uname = u_row['username']
        banned, _ = is_banned(uname)
        rbx = u_row.get('rbx')
        last_online_ts = u_row.get('last_online')
        is_online = bool(last_online_ts and (time.time() - float(last_online_ts)) < 180)
        result.append({
            'username': uname,
            'display_name': u_row.get('display_name', uname),
            'rbx': rbx or '',
            'pfp': get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC,
            'is_admin': bool(u_row.get('is_admin')),
            'banned': banned,
            'online': is_online,
        })
    return jsonify({'users': result})

@app.route('/api/messages')
def api_messages():
    if 'u' not in session:
        return jsonify({'error': 'Not logged in'}), 401
    result = execute_query('SELECT * FROM messages ORDER BY id DESC LIMIT 50;', fetch_all=True)
    msgs = [dict(r) for r in result] if result else []
    return jsonify(msgs[::-1])

# --- Page rendering helpers ---
def get_layout(active):
    u = session.get('u', '')
    user_data = get_user(u) or {}
    rbx = user_data.get('rbx')
    pfp = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    is_user_admin = is_admin(u)
    display_name = user_data.get('display_name', u)
    pending_count = count_pending_applications()
    ann = get_setting("ann", "")
    currency = get_user_currency(u) if u else 0

    currency_html = f'<span class="currency-badge"><i class="fas fa-coins"></i> {currency:,}</span>' if u else ''

    header = f'''<div class="header">
        <div class="logo">
            <div class="logo-dot"></div>
            <div class="logo-dot-2"></div>
            <div class="logo-dot-3"></div>
        </div>
        <div style="display:flex;align-items:center;gap:16px;">
            {currency_html}
            <div class="user-info" onclick="location.href='/profile/{u}'">
                <img src="{pfp}" class="user-avatar" onerror="this.src='{DEFAULT_PROFILE_PIC}'">
                <span class="username">{display_name}</span>
                <i class="fas fa-chevron-down" style="font-size:11px; color:var(--text-muted);"></i>
            </div>
        </div>
    </div>'''

    ann_html = f'<div class="announcement"><i class="fas fa-bullhorn"></i> {ann}</div>' if ann else ''

    tabs = [("/", "Dashboard", "fa-home"), ("/games", "Games", "fa-gamepad"),
            ("/pastebin", "Pastebin", "fa-paste"), ("/redeem", "Redeem", "fa-ticket"),
            ("/chat", "Chat", "fa-comments"),
            ("/users", "Users", "fa-users"), ("/create", "Create", "fa-plus")]
    if is_user_admin:
        tabs.insert(2, ("/admin", "Admin Panel", "fa-crown"))

    nav_items = []
    for url, name, icon in tabs:
        display_tab_name = "Admin" if name == "Admin Panel" else name
        active_name = "Admin" if name == "Admin Panel" else name
        active_class = "active" if active == active_name else ""
        dot = '<span class="pending-dot"></span>' if display_tab_name == "Admin" and pending_count > 0 else ''
        nav_items.append(f'<a href="{url}" class="nav-item {active_class}"><i class="fas {icon}"></i><span>{display_tab_name}</span>{dot}</a>')

    sidebar = f'''<div class="sidebar">
        <div class="nav-section">Menu</div>
        {"".join(nav_items)}
        <div class="divider"></div>
        <a href="/logout" class="nav-item logout-item"><i class="fas fa-sign-out-alt"></i><span>Logout</span></a>
    </div>'''

    return {
        "header": header,
        "sidebar": sidebar,
        "announcement": ann_html,
        "u": u,
        "is_user_admin": is_user_admin,
    }

def layout_page(active, content):
    c = get_layout(active)
    body = f'''{c["header"]}{c["announcement"]}
    <div class="layout">{c["sidebar"]}
    <div class="main-content">{content}</div></div>'''
    return render(body)

# --- Main Routes ---
@app.route('/')
def home():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    display_name = get_display_name(u)
    currency = get_user_currency(u)
    content = f'''
    <div class="welcome-card card">
        <div class="welcome-icon"><i class="fas fa-code" style="color: var(--text-primary);"></i></div>
        <div class="welcome-title">Welcome, {display_name}.</div>
        <p class="welcome-text">Access your personal home area here. Review available games, manage text entries, or browse the member directory.</p>
        <div style="margin-top:24px;padding:12px 20px;background:rgba(245,158,11,0.06);border:1px solid rgba(245,158,11,0.15);border-radius:var(--radius);display:inline-block;">
            <span style="color:var(--warning);font-size:15px;font-weight:600;"><i class="fas fa-coins"></i> Balance: {currency:,} coins</span>
        </div>
    </div>'''
    return layout_page("Dashboard", content)

@app.route('/redeem', methods=['GET', 'POST'])
def redeem():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    currency = get_user_currency(u)
    message = ""
    msg_type = ""
    
    if request.method == 'POST':
        code = request.form.get('code', '').strip()
        if code:
            if not re.match(r'^[A-Z0-9]{4,20}$', code.upper()):
                message = "Invalid code format."
                msg_type = "error"
            else:
                success, result = redeem_promo_code(u, code)
                if success:
                    message = f"Success! You received {result:,} coins."
                    msg_type = "success"
                    currency = get_user_currency(u)
                else:
                    message = result
                    msg_type = "error"
    
    msg_html = ''
    if message:
        color = 'var(--success)' if msg_type == 'success' else 'var(--danger)'
        border_color = 'rgba(16, 185, 129, 0.2)' if msg_type == 'success' else 'rgba(239, 68, 68, 0.2)'
        bg_color = 'rgba(16, 185, 129, 0.06)' if msg_type == 'success' else 'rgba(239, 68, 68, 0.06)'
        msg_html = f'<div style="padding:12px;margin-bottom:20px;background:{bg_color};border:1px solid {border_color};border-radius:var(--radius);color:{color};font-size:14px;">{message}</div>'
    
    content = f'''
    <div class="page-title"><i class="fas fa-ticket"></i> Redeem Code</div>
    <div class="card" style="max-width:500px;margin: 0 auto;">
        <div style="text-align:center;margin-bottom:24px;">
            <div style="font-size:36px;color:var(--warning);margin-bottom:8px;"><i class="fas fa-coins"></i></div>
            <div style="font-size:16px;font-weight:700;color:var(--text-primary);text-transform:uppercase;letter-spacing:0.5px;">Current Balance</div>
            <div style="font-size:32px;font-weight:800;color:var(--warning);margin-top:4px;">{currency:,} coins</div>
        </div>
        {msg_html}
        <form method="post">
            <div class="form-group">
                <label>Promo Code</label>
                <input type="text" name="code" placeholder="ENTER CODE..." required autofocus style="text-transform:uppercase;text-align:center;font-size:16px;letter-spacing:3px;" pattern="[A-Z0-9]{{4,20}}" title="4-20 uppercase letters and numbers">
            </div>
            <button type="submit" class="btn btn-primary" style="width:100%;height:44px;">Redeem Code</button>
        </form>
    </div>'''
    return layout_page("Redeem", content)

# Cache for game count
game_count_cache = {'count': 0, 'last_update': 0}
CACHE_TTL = 60

def get_cached_game_count():
    now = time.time()
    if now - game_count_cache['last_update'] > CACHE_TTL:
        game_count_cache['count'] = get_games_count()
        game_count_cache['last_update'] = now
    return game_count_cache['count']

@app.route('/games')
def games():
    if 'u' not in session:
        return redirect(url_for('login'))
    DEFAULT_THUMB = DEFAULT_GAME_THUMB
    DEFAULT_PFP   = DEFAULT_PROFILE_PIC
    content = f'''
    <div class="section-header">
        <div class="page-title"><i class="fas fa-gamepad"></i> Games</div>
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
            <div class="search-bar">
                <i class="fas fa-search"></i>
                <input type="text" id="game-search" placeholder="Search games..." autocomplete="off">
            </div>
            <a href="/create" class="btn btn-primary"><i class="fas fa-plus"></i> Create Game ({GAME_CREATION_COST} <i class="fas fa-coins"></i>)</a>
        </div>
    </div>
    <div class="search-count" id="game-count"></div>
    <div class="grid" id="games-grid"></div>
    <div class="empty-state" id="games-empty" style="display:none;">
        <i class="fas fa-gamepad"></i>
        <h3>No games found</h3>
        <p>Try a different search or be the first to create one.</p>
    </div>
    <div class="load-more" id="load-more-wrap" style="display:none;">
        <button class="btn btn-secondary" id="load-more-btn" onclick="loadMoreGames()">
            <i class="fas fa-chevron-down"></i> Load More
        </button>
    </div>

    <script>
    const DEFAULT_THUMB = '{DEFAULT_THUMB}';
    const DEFAULT_PFP   = '{DEFAULT_PFP}';
    const LIMIT = 5;
    let offset = 0;
    let total  = 0;
    let query  = '';
    let loading = false;

    function escHtml(s) {{
        if (!s) return '';
        return String(s)
            .replace(/&/g,'&amp;').replace(/</g,'&lt;')
            .replace(/>/g,'&gt;').replace(/"/g,'&quot;')
            .replace(/'/g,'&#39;');
    }}

    function buildCard(g) {{
        const editLinks = g.can_edit ? `
            <div style="padding:0 16px 14px; display:flex; gap:12px; border-top:1px solid var(--border); background:rgba(0,0,0,0.05); margin-top:4px; padding-top:10px;">
                <a href="/edit/${{g.id}}" class="manage-link" style="margin:0;" onclick="event.stopPropagation()">
                    <i class="fas fa-pen" style="font-size:11px; margin-right:4px;"></i> Edit
                </a>
                <a href="/delete_game/${{g.id}}" class="manage-link" style="margin:0; color:var(--danger);"
                   onclick="event.stopPropagation();return confirm('Delete this game?')"
                   style="color:var(--danger);">
                    <i class="fas fa-trash" style="font-size:11px; margin-right:4px;"></i> Delete
                </a>
            </div>` : '';
        return `
        <div class="game-card" onclick="location.href='/play/${{g.id}}'">
            <img src="${{escHtml(g.thumb)}}" class="media-preview"
                 onerror="this.src='${{DEFAULT_THUMB}}'">
            <div class="media-title">${{escHtml(g.title)}}</div>
            <div class="media-creator">
                <i class="fas fa-user"></i> ${{escHtml(g.creator_display)}}
            </div>
            ${editLinks}
        </div>`;
    }}

    async function fetchGames(append) {{
        if (loading) return;
        loading = true;
        const btn = document.getElementById('load-more-btn');
        if (btn) btn.innerHTML = '<span class="spinner"></span>';

        try {{
            const url = `/api/games?offset=${{offset}}&limit=${{LIMIT}}&q=${{encodeURIComponent(query)}}`;
            const res = await fetch(url);
            const data = await res.json();
            total = data.total;

            const grid  = document.getElementById('games-grid');
            const empty = document.getElementById('games-empty');
            const wrap  = document.getElementById('load-more-wrap');
            const count = document.getElementById('game-count');

            if (!append) grid.innerHTML = '';

            if (data.games.length === 0 && !append) {{
                empty.style.display = '';
                wrap.style.display  = 'none';
                count.textContent   = query ? `No results for "${{query}}"` : '';
            }} else {{
                empty.style.display = 'none';
                data.games.forEach(g => {{
                    const div = document.createElement('div');
                    div.innerHTML = buildCard(g);
                    grid.appendChild(div.firstElementChild);
                }});
                offset += data.games.length;

                const showing = Math.min(offset, total);
                count.textContent = query
                    ? `${{showing}} of ${{total}} result${{total !== 1 ? 's' : ''}} for "${{query}}"`
                    : `Showing ${{showing}} of ${{total}} game${{total !== 1 ? 's' : ''}}`;

                wrap.style.display = offset < total ? 'flex' : 'none';
            }}
        }} catch(e) {{
            console.error('Failed to load games:', e);
            const wrap = document.getElementById('load-more-wrap');
            if (wrap) wrap.style.display = 'none';
        }} finally {{
            loading = false;
            if (btn) btn.innerHTML = '<i class="fas fa-chevron-down"></i> Load More';
        }}
    }}

    function loadMoreGames() {{
        fetchGames(true);
    }}

    let searchTimer = null;
    const searchInput = document.getElementById('game-search');
    if (searchInput) {{
        searchInput.addEventListener('input', function() {{
            clearTimeout(searchTimer);
            const val = this.value.trim();
            searchTimer = setTimeout(() => {{
                query  = val;
                offset = 0;
                fetchGames(false);
            }}, 280);
        }});
    }}

    fetchGames(false);
    </script>'''
    return layout_page("Games", content)

@app.route('/delete_game/<int:gid>')
def delete_game(gid):
    if 'u' not in session:
        return redirect(url_for('login'))
    game = get_game(gid)
    if not game:
        return "Game not found", 404
    if game['creator'] != session['u'] and not is_admin(session['u']):
        return redirect(url_for('games'))
    execute_query("DELETE FROM games WHERE id = %s;", (gid,), commit=True)
    game_count_cache['last_update'] = 0
    return redirect(url_for('games'))

@app.route('/profile/<name>', methods=['GET', 'POST'])
def profile(name):
    if 'u' not in session:
        return redirect(url_for('login'))
    current_user = session['u']
    target = get_user(name)
    if not target:
        return "User not found", 404

    is_own_profile = current_user == name
    if request.method == 'POST' and is_own_profile:
        new_about = request.form.get('about', '').strip()
        if len(new_about) > 500:
            new_about = new_about[:500]
        execute_query(
            "UPDATE users SET about = %s WHERE username = %s;",
            (new_about, name),
            commit=True
        )
        invalidate_user_cache(name)
        target = get_user(name)

    rbx = target.get('rbx')
    full_avatar = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    admin_badge = '<span class="badge badge-admin"><i class="fas fa-crown"></i> Admin</span>' if target.get('is_admin') else ''

    last_online_ts = target.get('last_online')
    last_online_str = format_last_online(last_online_ts)
    is_online = last_online_ts and (time.time() - float(last_online_ts)) < 180
    online_indicator_color = 'var(--success)' if is_online else 'var(--text-muted)'
    online_status = '<span style="color:var(--success);font-size:13px;font-weight:600;">Online</span>' if is_online else f'<span style="color:var(--text-secondary);font-size:13px;">Last seen {last_online_str}</span>'

    about_text = target.get('about', '') or ''
    import html as html_module
    safe_about = html_module.escape(about_text)

    if is_own_profile:
        about_block = f'''
        <div class="about-section">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
                <span style="font-size:12px;font-weight:600;color:var(--text-muted);text-transform:uppercase;letter-spacing:0.8px;">About Summary</span>
                <button class="btn btn-ghost" onclick="document.getElementById('about-edit').style.display=document.getElementById('about-edit').style.display==='none'?'block':'none';document.getElementById('about-view').style.display=document.getElementById('about-view').style.display==='none'?'block':'none';">
                    <i class="fas fa-pen"></i> Edit
                </button>
            </div>
            <div id="about-view">
                {f'<p class="about-text">{safe_about}</p>' if about_text else '<p class="about-empty">No summary added yet. Click edit to add descriptions.</p>'}
            </div>
            <div id="about-edit" style="display:none;" class="about-edit-form">
                <form method="post">
                    <textarea name="about" placeholder="Write something about yourself..." maxlength="500">{safe_about}</textarea>
                    <div style="display:flex;gap:10px;margin-top:12px;">
                        <button type="submit" class="btn btn-primary" style="padding:8px 18px;font-size:13px;">Save Details</button>
                        <button type="button" class="btn btn-secondary" style="padding:8px 18px;font-size:13px;" onclick="document.getElementById('about-edit').style.display='none';document.getElementById('about-view').style.display='block';">Cancel</button>
                    </div>
                </form>
            </div>
        </div>'''
    else:
        about_block = f'''
        <div class="about-section">
            <div style="margin-bottom:12px;">
                <span style="font-size:12px;font-weight:600;color:var(--text-muted);text-transform:uppercase;letter-spacing:0.8px;">About Summary</span>
            </div>
            {f'<p class="about-text">{safe_about}</p>' if about_text else '<p class="about-empty">This user has not written a summary yet.</p>'}
        </div>'''

    content = f'''
    <div class="page-title"><i class="fas fa-user"></i> Profile</div>
    <div class="card" style="max-width: 680px; margin: 0 auto;">
        <div class="profile-header">
            <div class="profile-avatar-wrap">
                <img src="{full_avatar}" class="profile-avatar" onerror="this.src='{DEFAULT_PROFILE_PIC}'">
                <div style="position:absolute; bottom:2px; right:2px; width:14px; height:14px; background:{online_indicator_color}; border:3px solid #141423; border-radius:50%;"></div>
            </div>
            <div class="profile-info">
                <div class="profile-name">{target.get("display_name", name)} {admin_badge}</div>
                <div class="profile-handle"><i class="fas fa-at" style="width:14px;"></i> {name}</div>
                <div class="profile-handle" style="font-size:13px; margin-top:4px;">
                    <strong style="color:var(--text-muted)">R:</strong>&nbsp;{html_module.escape(rbx) if rbx else 'Not Linked'}
                </div>
                <div class="profile-meta">
                    <div class="profile-meta-item">{online_status}</div>
                </div>
            </div>
        </div>
        {about_block}
    </div>'''
    return layout_page("Users", content)

@app.route('/users')
def users():
    if 'u' not in session:
        return redirect(url_for('login'))
    DEFAULT_PFP = DEFAULT_PROFILE_PIC
    content = f'''
    <div class="section-header">
        <div class="page-title"><i class="fas fa-users"></i> Community</div>
        <div class="search-bar">
            <i class="fas fa-search"></i>
            <input type="text" id="user-search" placeholder="Search members..." autocomplete="off">
        </div>
    </div>
    <div class="search-count" id="user-count"></div>
    <div class="grid" id="users-grid"></div>
    <div class="empty-state" id="users-empty" style="display:none;">
        <i class="fas fa-users"></i>
        <h3>No members found</h3>
        <p>Try a different name or criteria.</p>
    </div>

    <script>
    const DEFAULT_PFP = '{DEFAULT_PFP}';
    let allUsers = [];

    function escHtml(s) {{
        if (!s) return '';
        return String(s)
            .replace(/&/g,'&amp;').replace(/</g,'&lt;')
            .replace(/>/g,'&gt;').replace(/"/g,'&quot;')
            .replace(/'/g,'&#39;');
    }}

    function buildUserCard(u) {{
        const adminBadge = u.is_admin
            ? `<span class="badge badge-admin" style="margin-left:6px;">
                <i class="fas fa-crown"></i> Admin</span>`
            : '';
        const banTag = u.banned
            ? `<div style="padding:0 16px 14px;">
                <span class="badge badge-danger">Suspended</span></div>`
            : '';
        const onlineDot = u.online
            ? `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;
                background:var(--success);margin-right:6px;vertical-align:middle;box-shadow: 0 0 6px var(--success);"></span>`
            : '';
        return `
        <div class="game-card" onclick="location.href='/profile/${{escHtml(u.username)}}'">
            <img src="${{escHtml(u.pfp)}}" class="media-preview"
                 onerror="this.src='${{DEFAULT_PFP}}'">
            <div class="media-title">
                ${{onlineDot}}${{escHtml(u.display_name)}} ${{adminBadge}}
            </div>
            <div class="media-creator" style="padding-bottom:4px;">
                <i class="fas fa-at"></i> ${{escHtml(u.username)}}
            </div>
            <div class="media-creator" style="padding-top:0;padding-bottom:14px; font-size:12px;">
                <strong style="color:var(--text-muted)">R:</strong>&nbsp;${{u.rbx ? escHtml(u.rbx) : 'Not Linked'}}
            </div>
            ${{banTag}}
        </div>`;
    }}

    function renderUsers(list) {{
        const grid  = document.getElementById('users-grid');
        const empty = document.getElementById('users-empty');
        const count = document.getElementById('user-count');
        if (!grid) return;
        grid.innerHTML = '';

        if (list.length === 0) {{
            empty.style.display = '';
            count.textContent   = '';
        }} else {{
            empty.style.display = 'none';
            list.forEach(u => {{
                const div = document.createElement('div');
                div.innerHTML = buildUserCard(u);
                grid.appendChild(div.firstElementChild);
            }});
            const q = document.getElementById('user-search').value.trim();
            count.textContent = q
                ? `${{list.length}} of ${{allUsers.length}} user${{allUsers.length !== 1 ? 's' : ''}} matching "${{q}}"`
                : `${{list.length}} member${{list.length !== 1 ? 's' : ''}} enrolled`;
        }}
    }}

    function filterUsers(q) {{
        if (!q) return allUsers;
        const lq = q.toLowerCase();
        return allUsers.filter(u =>
            u.username.toLowerCase().includes(lq) ||
            u.display_name.toLowerCase().includes(lq) ||
            (u.rbx && u.rbx.toLowerCase().includes(lq))
        );
    }}

    let searchTimer = null;
    const searchInput = document.getElementById('user-search');
    if (searchInput) {{
        searchInput.addEventListener('input', function() {{
            clearTimeout(searchTimer);
            searchTimer = setTimeout(() => {{
                renderUsers(filterUsers(this.value.trim()));
            }}, 180);
        }});
    }}

    fetch('/api/users')
        .then(r => r.json())
        .then(data => {{
            allUsers = data.users;
            renderUsers(allUsers);
        }})
        .catch(e => console.error('Failed to load users:', e));
    </script>'''
    return layout_page("Users", content)

@app.route('/link_roblox', methods=['GET', 'POST'])
def link_roblox():
    if 'u' not in session:
        return redirect(url_for('login'))
    if request.method == 'POST':
        rbx = request.form.get('rbx_user', '').strip()
        if rbx and len(rbx) <= 50:
            execute_query(
                "UPDATE users SET rbx = %s WHERE username = %s;",
                (rbx, session['u']),
                commit=True
            )
            invalidate_user_cache(session['u'])
            return redirect(url_for('home'))
    body = f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:400px;text-align:center; padding: 36px 32px;">
        <i class="fab fa-roblox" style="font-size:44px;color:var(--text-primary);margin-bottom:20px;"></i>
        <div class="welcome-title" style="font-size:22px;margin-bottom:8px;">Link Identity</div>
        <p style="color:var(--text-secondary);margin-bottom:24px;font-size:14px; line-height: 1.6;">Provide your standard username identifier to connect accounts and establish profiles.</p>
        <form method="post">
            <div class="form-group"><input type="text" name="rbx_user" placeholder="Enter username" style="text-align:center;" required autofocus maxlength="50"></div>
            <button type="submit" class="btn btn-primary" style="width:100%; height:44px;">Link Account</button>
        </form>
    </div></div>'''
    return render(body)

@app.route('/login', methods=['GET', 'POST'])
def login():
    error = ""
    if request.method == 'POST':
        u = request.form.get('u', '').strip()
        p = request.form.get('p', '').strip()
        if not u or not p:
            error = "Username and password required."
        else:
            banned, ban_info = is_banned(u)
            if banned:
                error = f"Account suspended: {ban_info['reason']}"
            else:
                user_data = get_user(u)
                if user_data:
                    stored = user_data['p']
                    matched = False
                    if len(stored) == 64 and all(c in '0123456789abcdef' for c in stored):
                        matched = stored == hash_password(p)
                    else:
                        if stored == p:
                            matched = True
                            execute_query(
                                "UPDATE users SET p = %s WHERE username = %s;",
                                (hash_password(p), u),
                                commit=True
                            )
                    if matched:
                        session.permanent = True
                        session['u'] = u
                        if user_data.get('must_reset_password', False):
                            return redirect(url_for('reset_password'))
                        return redirect(url_for('home'))
                    else:
                        error = "Invalid username or password."
                else:
                    error = "Invalid username or password."

    error_html = f'<p style="color:var(--danger);font-size:13px;margin-bottom:20px;padding:12px;background:rgba(239, 68, 68,0.06);border-radius:var(--radius);border:1px solid rgba(239, 68, 68,0.2); text-align:center;">{error}</p>' if error else ''
    body = f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:380px; padding: 40px 32px;">
        <div style="text-align:center;margin-bottom:32px;">
            <div style="display:flex;justify-content:center;gap:6px;margin-bottom:16px;">
                <div class="logo-dot"></div><div class="logo-dot-2"></div><div class="logo-dot-3"></div>
            </div>
            <p style="color:var(--text-secondary);font-size:13px;text-transform:uppercase;letter-spacing:1.5px; font-weight: 600;">Sign in to continue</p>
        </div>
        {error_html}
        <form method="post">
            <div class="form-group"><label>Username</label><input name="u" placeholder="Enter username" required autofocus maxlength="50"></div>
            <div class="form-group"><label>Password</label><input type="password" name="p" placeholder="Enter password" required></div>
            <button type="submit" class="btn btn-primary" style="width:100%;margin-top:6px; height:44px;">Sign In</button>
        </form>
        <div style="margin-top:24px;display:flex;flex-direction:column;gap:10px;">
            <a href="/apply" style="display:block;text-align:center;padding:11px;background:rgba(255,255,255,0.02);border:1px solid var(--border);border-radius:var(--radius);color:var(--text-secondary);text-decoration:none;font-size:13px;font-weight:500;transition:var(--transition);" onmouseover="this.style.borderColor='var(--border-hover)';this.style.color='var(--text-primary)'" onmouseout="this.style.borderColor='var(--border)';this.style.color='var(--text-secondary)'">Apply for Access</a>
            <a href="/application_status" style="display:block;text-align:center;padding:11px;background:rgba(255,255,255,0.02);border:1px solid var(--border);border-radius:var(--radius);color:var(--text-secondary);text-decoration:none;font-size:13px;font-weight:500;transition:var(--transition);" onmouseover="this.style.borderColor='var(--border-hover)';this.style.color='var(--text-primary)'" onmouseout="this.style.borderColor='var(--border)';this.style.color='var(--text-secondary)'">Check Entry Status</a>
        </div>
    </div></div>'''
    return render(body)

@app.route('/reset_password', methods=['GET', 'POST'])
def reset_password():
    if 'u' not in session:
        return redirect(url_for('login'))
    username = session['u']
    error = ""
    if request.method == 'POST':
        new_password = request.form.get('new_password', '').strip()
        confirm_password = request.form.get('confirm_password', '').strip()
        if not new_password or len(new_password) < 3:
            error = "Password must be at least 3 characters."
        elif len(new_password) > 100:
            error = "Password too long."
        elif new_password != confirm_password:
            error = "Passwords do not match."
        else:
            execute_query(
                "UPDATE users SET p = %s, must_reset_password = FALSE WHERE username = %s;",
                (hash_password(new_password), username),
                commit=True
            )
            invalidate_user_cache(username)
            return redirect(url_for('home'))
    error_html = f'<p style="color:var(--danger);font-size:13px;margin-bottom:16px;">{error}</p>' if error else ''
    body = f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:400px;text-align:center; padding: 40px 32px;">
        <i class="fas fa-key" style="font-size:40px;color:var(--text-primary);margin-bottom:20px;"></i>
        <div class="welcome-title" style="font-size:22px;margin-bottom:8px;">Set New Password</div>
        <p style="color:var(--text-secondary);margin-bottom:24px;font-size:14px;">Your account requires a password modification update.</p>
        {error_html}
        <form method="post" style="text-align:left;">
            <div class="form-group"><label>New Password</label><input type="password" name="new_password" placeholder="New password" required autofocus maxlength="100"></div>
            <div class="form-group"><label>Confirm Password</label><input type="password" name="confirm_password" placeholder="Confirm password" required></div>
            <button type="submit" class="btn btn-primary" style="width:100%; height:44px; margin-top:6px;">Update Password</button>
        </form>
    </div></div>'''
    return render(body)

@app.route('/banned')
def banned_page():
    u = session.get('u')
    if not u:
        return redirect(url_for('login'))
    banned, ban_info = is_banned(u)
    if not banned:
        return redirect(url_for('home'))
    expiry = 'Permanent' if ban_info.get('permanent') else datetime.fromtimestamp(ban_info['expires']).strftime('%Y-%m-%d %H:%M') if ban_info.get('expires') else 'N/A'
    body = f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="ban-notice">
        <i class="fas fa-ban"></i>
        <h1>Suspended</h1>
        <p><strong style="color:var(--text-primary);">Reason:</strong> {ban_info.get("reason","No reason specified")}</p>
        <p><strong style="color:var(--text-primary);">Duration:</strong> {expiry}</p>
        <p><strong style="color:var(--text-primary);">Issued by:</strong> {ban_info.get("issued_by","Admin")}</p>
        <hr>
        <p>If you believe this decision is an error, please reach out to assistance channels.</p>
        <a href="/logout" class="btn btn-secondary" style="margin-top:24px; width: 100%;">Return to Login</a>
    </div></div>'''
    return render(body)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        about = request.form.get('about', '').strip()
        interests = request.form.get('interests', '').strip()
        
        if not all([username, password, about, interests]):
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Error</h2><p style="color:var(--danger);margin-bottom:20px;">All form areas must be completed.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        
        if len(username) < 2 or len(username) > 50:
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Error</h2><p style="color:var(--danger);margin-bottom:20px;">Username choice must be 2 to 50 characters.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        
        if len(about) > 1000 or len(interests) > 1000:
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Error</h2><p style="color:var(--danger);margin-bottom:20px;">Descriptions exceed character length limits.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        
        if get_user(username):
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Username Taken</h2><p style="color:var(--danger);margin-bottom:20px;">That username choice is already in use.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        
        existing = execute_query(
            "SELECT * FROM applications WHERE username = %s;",
            (username,),
            fetch_one=True
        )
        if existing:
            status = existing.get('status', 'pending').title()
            return render(f'<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Already Applied</h2><p style="color:var(--text-secondary);margin-bottom:16px;">Status: <strong>{status}</strong></p><a href="/login" class="btn btn-primary">Go to Login</a></div></div>')
        
        app_id = f"APP_{int(time.time())}_{secrets.token_hex(4)}"
        execute_query(
            "INSERT INTO applications (app_id, username, password_hash, about, interests, timestamp, status) VALUES (%s,%s,%s,%s,%s,%s,'pending');",
            (app_id, username, hash_password(password), about, interests, time.time()),
            commit=True
        )
        session['last_applied_id'] = app_id
        return render(f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:440px;text-align:center; padding: 40px 32px;"><i class="fas fa-check-circle" style="font-size:44px;color:var(--success);margin-bottom:20px;"></i><div class="welcome-title" style="font-size:22px;margin-bottom:10px;">Form Submitted</div><p style="color:var(--text-secondary);margin-bottom:8px;font-size:14px;">Your application has been received and is under review.</p><p style="color:var(--text-muted);margin-bottom:24px;font-size:13px;">Form Identifier: <code style="background:rgba(0,0,0,0.2);border:1px solid var(--border);padding:4px 8px;border-radius:4px;">{app_id}</code></p><div style="display:flex; gap:10px; justify-content:center;"><a href="/application_status" class="btn btn-secondary">Check Status</a><a href="/login" class="btn btn-primary">Login</a></div></div></div>''')

    body = '''<div style="display:flex;align-items:center;justify-content:center;min-height:100vh;background:var(--bg-primary);padding:40px 16px;">
    <div class="card" style="width:500px; padding:36px 32px;">
        <div style="margin-bottom:28px;">
            <div style="font-size:22px;font-weight:700;margin-bottom:6px;">Apply for Access</div>
            <p style="color:var(--text-secondary);font-size:14px;">Provide details to request website account access.</p>
        </div>
        <form method="post">
            <div class="form-group"><label>Username</label><input name="username" placeholder="Choose a username" required minlength="2" maxlength="50"></div>
            <div class="form-group"><label>Password</label><input type="password" name="password" placeholder="Create a password" required minlength="3"></div>
            <div class="form-group"><label>About Description</label><textarea name="about" placeholder="Tell us about yourself..." required maxlength="1000"></textarea></div>
            <div class="form-group"><label>Interests & Background</label><textarea name="interests" placeholder="What are your areas of interest?" required maxlength="1000"></textarea></div>
            <button type="submit" class="btn btn-primary" style="width:100%; height:44px; margin-top:4px;">Submit Form</button>
        </form>
        <p style="margin-top:20px;text-align:center;"><a href="/login" style="color:var(--text-secondary);text-decoration:none;font-size:13px; font-weight:500;">Return to Login</a></p>
    </div></div>'''
    return render(body)

@app.route('/application_status', methods=['GET', 'POST'])
def application_status():
    def status_card(app_data):
        status = app_data.get('status', 'pending')
        color = 'var(--success)' if status == 'accepted' else 'var(--danger)' if status == 'denied' else 'var(--warning)'
        msg = 'Your application entry is currently under active evaluation.' if status == 'pending' else 'Approved! You are now cleared to log in.' if status == 'accepted' else 'Your entry request was not approved.'
        ts = datetime.fromtimestamp(app_data.get('timestamp', time.time())).strftime('%Y-%m-%d %H:%M')
        return f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
        <div class="card" style="width:440px;text-align:center; padding: 40px 32px;">
            <div style="font-size:22px;font-weight:700;margin-bottom:20px;">Request Status</div>
            <div style="display:inline-block; padding: 4px 14px; background: rgba(255,255,255,0.02); border:1px solid var(--border); border-radius: 6px; color:{color};font-weight:700; font-size:13px; text-transform:uppercase; letter-spacing:0.5px; margin-bottom:18px;">{status}</div>
            <p style="color:var(--text-secondary);font-size:14px;margin-bottom:6px;">Username: <strong style="color:var(--text-primary);">{app_data.get("username","")}</strong></p>
            <p style="color:var(--text-muted);font-size:13px;margin-bottom:18px;">Submitted on: {ts}</p>
            <p style="color:var(--text-secondary);font-size:14px;margin-bottom:24px; line-height:1.6;">{msg}</p>
            <div style="display:flex; gap:10px; justify-content:center;"><a href="/application_status" class="btn btn-secondary">Check Another</a>
            <a href="/login" class="btn btn-primary">Login</a></div>
        </div></div>'''

    if request.method == 'POST':
        app_id = request.form.get('app_id', '').strip()
        result = execute_query("SELECT * FROM applications WHERE app_id = %s;", (app_id,), fetch_one=True)
        if result:
            return render(status_card(dict(result)))
        return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Not Found</h2><p style="color:var(--danger);margin-bottom:20px;">No match found for that identification reference.</p><a href="/application_status" class="btn btn-primary">Try Again</a></div></div>')

    last_app_id = session.get('last_applied_id')
    if last_app_id:
        result = execute_query("SELECT * FROM applications WHERE app_id = %s;", (last_app_id,), fetch_one=True)
        if result:
            return render(status_card(dict(result)))

    body = '''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:420px; padding: 36px 32px;">
        <div style="margin-bottom:24px;"><div style="font-size:22px;font-weight:700;margin-bottom:6px;">Check Status</div>
        <p style="color:var(--text-secondary);font-size:14px;">Provide your form identity code reference code below.</p></div>
        <form method="post">
            <div class="form-group"><label>Form ID Reference</label><input name="app_id" placeholder="APP_..." style="text-align:center;" required autofocus pattern="APP_[A-Za-z0-9_]+"></div>
            <button type="submit" class="btn btn-primary" style="width:100%; height:44px;">Search Record</button>
        </form>
        <p style="margin-top:20px;text-align:center;"><a href="/login" style="color:var(--text-secondary);text-decoration:none;font-size:13px; font-weight:500;">Back to Login</a></p>
    </div></div>'''
    return render(body)

@app.route('/create', methods=['GET', 'POST'])
@app.route('/edit/<int:gid>', methods=['GET', 'POST'])
def create_edit(gid=None):
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    g = None
    if gid is not None:
        g = get_game(gid)
        if not g:
            return "Game not found", 404
        if g['creator'] != u and not is_admin(u):
            return redirect(url_for('home'))
    
    if request.method == 'POST':
        title = request.form.get('t', '').strip()
        thumb = request.form.get('i', '').strip() or DEFAULT_GAME_THUMB
        code = request.form.get('c', '')
        if not title:
            return "Game title required", 400
        if len(title) > 200:
            return "Title too long", 400
        if len(thumb) > 500:
            thumb = DEFAULT_GAME_THUMB
        
        if gid is None and not g:
            if get_user_currency(u) < GAME_CREATION_COST:
                return layout_page("Create", f'''
                <div class="page-title"><i class="fas fa-plus"></i> Create Game</div>
                <div class="card" style="text-align:center; max-width:500px; margin: 0 auto;">
                    <div class="empty-state">
                        <i class="fas fa-coins" style="color:var(--warning)"></i>
                        <h3>Insufficient Balance</h3>
                        <p>You need {GAME_CREATION_COST} coins to create a game record. Current balance: {get_user_currency(u):,} coins.</p>
                        <a href="/redeem" class="btn btn-primary" style="margin-top:16px;">Redeem Code</a>
                    </div>
                </div>''')
            if not spend_currency(u, GAME_CREATION_COST):
                return "Error processing payment", 500
        
        conn, cur = get_db_cursor()
        try:
            if gid is not None and g:
                cur.execute("UPDATE games SET title=%s, thumb=%s, code=%s WHERE id=%s;", (title, thumb, code, gid))
            else:
                cur.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM games;")
                next_id = cur.fetchone()['next_id']
                cur.execute("SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM games;")
                next_pos = cur.fetchone()['next_pos']
                cur.execute(
                    "INSERT INTO games (id, title, creator, thumb, code, plays, likes, position) VALUES (%s, %s, %s, %s, %s, 0, 0, %s);",
                    (next_id, title, u, thumb, code, next_pos)
                )
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            cur.close()
            return_db(conn)
        game_count_cache['last_update'] = 0
        return redirect(url_for('games'))

    title_val = g['title'] if g else ''
    thumb_val = g['thumb'] if g else ''
    code_val = g['code'] if g else ''
    heading = "Edit Game" if g else "Create Game"
    currency_info = ''
    if not g:
        user_bal = get_user_currency(u)
        currency_info = f'<div style="margin-bottom:20px;padding:12px 16px;background:rgba(245,158,11,0.06);border:1px solid rgba(245,158,11,0.15);border-radius:var(--radius);font-size:14px;color:var(--warning);"><i class="fas fa-coins"></i> Creation Cost: {GAME_CREATION_COST} coins | Your wallet balance: {user_bal:,} coins</div>'
    
    content = f'''
    <div class="page-title"><i class="fas fa-{"pen" if g else "plus"}"></i> {heading}</div>
    <div class="card">
        {currency_info}
        <form method="post">
            <div class="form-group"><label>Game Title</label><input name="t" value="{title_val}" placeholder="Enter a descriptive title" required maxlength="200"></div>
            <div class="form-group"><label>Thumbnail URL</label><input name="i" value="{thumb_val}" placeholder="https://domain.com/image.png" maxlength="500"></div>
            <div class="form-group"><label>Game Code Content (HTML/CSS/JS)</label><textarea name="c" class="code-editor" rows="25">{code_val}</textarea></div>
            <div style="display:flex;gap:12px;margin-top:8px;">
                <button type="submit" class="btn btn-primary" {'disabled' if not g and get_user_currency(u) < GAME_CREATION_COST else ''}>Save Code Document</button>
                <a href="/games" class="btn btn-secondary" style="text-decoration:none;">Cancel</a>
            </div>
        </form>
    </div>'''
    return layout_page("Create", content)

@app.route('/play/<int:gid>')
def play(gid):
    game = get_game(gid)
    if not game:
        return "Game not found", 404
    execute_query("UPDATE games SET plays = plays + 1 WHERE id = %s;", (gid,), commit=True)
    safe_code = game.get("code", "").replace("'", "&#39;")
    return f'''<!DOCTYPE html><html><head><meta charset="UTF-8"><style>*{{margin:0;padding:0;box-sizing:border-box;}}body{{background:#050508;}}.bar{{position:fixed;top:0;left:0;right:0;background:rgba(15,15,22,0.7);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);border-bottom:1px solid rgba(255,255,255,0.06);padding:0 24px;height:48px;display:flex;align-items:center;justify-content:space-between;z-index:100;font-family:sans-serif;}}.bar-title{{font-size:14px;font-weight:600;color:#f3f4f6;}}.bar-btn{{background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.08);padding:7px 16px;border-radius:8px;color:#f3f4f6;cursor:pointer;font-size:13px;text-decoration:none;transition:0.2s; font-weight:500;}}.bar-btn:hover{{background:rgba(255,255,255,0.1);border-color:rgba(255,255,255,0.15);}}</style></head><body><div class="bar"><span class="bar-title">{game.get("title","")}</span><a href="/games" class="bar-btn">← Exit View</a></div><iframe srcdoc='{safe_code}' sandbox="allow-same-origin allow-scripts allow-popups allow-forms allow-modals allow-fullscreen" style="width:100%;margin-top:48px;height:calc(100vh - 48px);border:none;"></iframe></body></html>'''

@app.route('/chat')
def chat():
    if 'u' not in session:
        return redirect(url_for('login'))
    content = '''
    <div class="page-title"><i class="fas fa-comments"></i> Chat</div>
    <div class="card" style="text-align:center;max-width:500px;margin:0 auto;">
        <div class="empty-state">
            <i class="fas fa-comment-slash" style="color: var(--text-muted)"></i>
            <h3>Room Offline</h3>
            <p>Communication features are temporarily offline. Please check back later.</p>
        </div>
    </div>'''
    return layout_page("Chat", content)

@app.route('/send_message', methods=['POST'])
def send_message():
    if 'u' not in session:
        return redirect(url_for('chat'))
    message_text = request.form.get('message', '').strip()
    if not message_text:
        return redirect(url_for('chat'))
    execute_query(
        'INSERT INTO messages ("user", text, timestamp) VALUES (%s, %s, %s);',
        (session['u'], message_text, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        commit=True
    )
    return redirect(url_for('chat'))

@app.route('/pastebin')
def pastebin():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    user_pastes = get_user_pastes(u)
    recent_pastes = [p for p in get_recent_pastes() if p['creator'] != u]

    def privacy_badge(p):
        if p == 'public': return '<span class="badge badge-success">Public</span>'
        if p == 'unlisted': return '<span class="badge badge-warning">Unlisted</span>'
        return '<span class="badge badge-admin">Private</span>'

    user_rows = ""
    for paste in user_pastes:
        created = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M')
        user_rows += f'''<tr>
            <td><strong>{paste.get("title") or "Untitled Entry"}</strong></td>
            <td><code style="background:rgba(0,0,0,0.2);border:1px solid var(--border);padding:3px 6px;border-radius:4px;font-size:12px;">{paste["id"]}</code></td>
            <td style="color:var(--text-secondary); font-size:13px;">{created}</td>
            <td>{privacy_badge(paste["privacy"])}</td>
            <td style="color:var(--text-secondary);">{paste["views"]}</td>
            <td>
                <div style="display:flex; gap:10px;">
                    <a href="/paste/{paste["id"]}" style="color:var(--text-secondary);text-decoration:none;font-size:13px;"><i class="fas fa-eye"></i></a>
                    <a href="/paste/{paste["id"]}/edit" style="color:var(--text-secondary);text-decoration:none;font-size:13px;"><i class="fas fa-pen"></i></a>
                    <a href="/paste/{paste["id"]}/delete" style="color:var(--danger);text-decoration:none;font-size:13px;" onclick="return confirm('Delete entries?')"><i class="fas fa-trash"></i></a>
                </div>
             </td>
        </tr>'''

    recent_rows = ""
    for paste in recent_pastes:
        created = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M')
        dn = get_display_name(paste['creator'])
        recent_rows += f'''<tr>
            <td><strong>{paste.get("title") or "Untitled Entry"}</strong></td>
            <td>{dn}</td>
            <td style="color:var(--text-secondary); font-size:13px;">{created}</td>
            <td style="color:var(--text-secondary);">{paste["views"]}</td>
            <td><a href="/paste/{paste["id"]}" style="color:var(--text-secondary);text-decoration:none;font-size:13px; font-weight:500;"><i class="fas fa-eye"></i> View</a></td>
        </tr>'''

    content = f'''
    <div class="section-header">
        <div class="page-title"><i class="fas fa-paste"></i> Pastebin Files</div>
        <a href="/pastebin/create" class="btn btn-primary"><i class="fas fa-plus"></i> New Paste Entry ({PASTE_CREATION_COST} <i class="fas fa-coins"></i>)</a>
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Your Content Entries</h3>
        {"<div class='table-container'><table><thead><tr><th>Title</th><th>Identifier</th><th>Created</th><th>Privacy</th><th>Views</th><th>Actions</th></tr></thead><tbody>" + user_rows + "</tbody></table></div>" if user_pastes else '<div class="empty-state" style="padding:32px;"><i class="fas fa-folder-open"></i><h3>No entries found</h3><p>Create a paste file to view items here.</p></div>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Recent Shared Entries</h3>
        {"<div class='table-container'><table><thead><tr><th>Title</th><th>Author</th><th>Created</th><th>Views</th><th>Actions</th></tr></thead><tbody>" + recent_rows + "</tbody></table></div>" if recent_pastes else '<div class="empty-state" style="padding:32px;"><i class="fas fa-globe"></i><h3>No shared public logs</h3></div>'}
    </div>'''
    return layout_page("Pastebin", content)

@app.route('/pastebin/create', methods=['GET', 'POST'])
def create_paste_route():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    
    if request.method == 'POST':
        if get_user_currency(u) < PASTE_CREATION_COST:
            return layout_page("Pastebin", f'''
            <div class="page-title"><i class="fas fa-plus"></i> New Paste Entry</div>
            <div class="card" style="text-align:center; max-width:500px; margin: 0 auto;">
                <div class="empty-state">
                    <i class="fas fa-coins" style="color:var(--warning)"></i>
                    <h3>Insufficient Balance</h3>
                    <p>You need {PASTE_CREATION_COST} coins to publish a text paste file. Remaining wallet balance: {get_user_currency(u):,} coins.</p>
                    <a href="/redeem" class="btn btn-primary" style="margin-top:16px;">Redeem Code</a>
                </div>
            </div>''')
        
        if not spend_currency(u, PASTE_CREATION_COST):
            return "Error processing payment", 500
        
        title = request.form.get('title', '').strip()
        content_text = request.form.get('content', '')
        privacy = request.form.get('privacy', 'public')
        expires_option = request.form.get('expires', 'never')
        password = request.form.get('password', '').strip()
        expires_at = 0
        now = time.time()
        if expires_option == '10m': expires_at = now + 600
        elif expires_option == '1h': expires_at = now + 3600
        elif expires_option == '1d': expires_at = now + 86400
        elif expires_option == '1w': expires_at = now + 604800
        paste_id = create_paste(creator=u, title=title, content=content_text, privacy=privacy, expires_at=expires_at, password=password if privacy == 'private' else None)
        return redirect(url_for('view_paste', paste_id=paste_id))

    user_bal = get_user_currency(u)
    currency_info = f'<div style="margin-bottom:20px;padding:12px 16px;background:rgba(245,158,11,0.06);border:1px solid rgba(245,158,11,0.15);border-radius:var(--radius);font-size:14px;color:var(--warning);"><i class="fas fa-coins"></i> Creation Cost: {PASTE_CREATION_COST} coins | Your wallet balance: {user_bal:,} coins</div>'

    content = f'''
    <div class="page-title"><i class="fas fa-plus"></i> New Paste Entry</div>
    <div class="card">
        {currency_info}
        <form method="post">
            <div class="form-group"><label>Title (optional)</label><input name="title" placeholder="Untitled document file" maxlength="200"></div>
            <div class="form-group"><label>Text Document Content</label><textarea name="content" class="code-editor" placeholder="Paste your text content or raw notes here..." required></textarea></div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-bottom:20px;">
                <div class="form-group" style="margin:0;"><label>Privacy View Mode</label>
                    <select name="privacy" onchange="document.getElementById('pwf').style.display=this.value==='private'?'block':'none'">
                        <option value="public">Public</option><option value="unlisted">Unlisted</option><option value="private">Private</option>
                    </select>
                </div>
                <div class="form-group" style="margin:0;"><label>Retention Limit</label>
                    <select name="expires">
                        <option value="never">Never</option><option value="10m">10 minutes</option><option value="1h">1 hour</option><option value="1d">1 day</option><option value="1w">1 week</option>
                    </select>
                </div>
                <div class="form-group" id="pwf" style="margin:0;display:none;"><label>Access Password</label><input type="password" name="password" placeholder="Set file password" maxlength="100"></div>
            </div>
            <div style="display:flex;gap:12px;">
                <button type="submit" class="btn btn-primary" {'disabled' if user_bal < PASTE_CREATION_COST else ''}>Create New Entry</button>
                <a href="/pastebin" class="btn btn-secondary" style="text-decoration:none;">Cancel</a>
            </div>
        </form>
    </div>'''
    return layout_page("Pastebin", content)

@app.route('/paste/<paste_id>')
def view_paste(paste_id):
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    paste = get_paste(paste_id)
    if not paste:
        return layout_page("Pastebin", '<div class="card"><div class="empty-state"><i class="fas fa-paste"></i><h3>Document Not Found</h3><p>This document content location is invalid or retention has expired.</p></div></div>')
    if paste['privacy'] == 'private' and paste['creator'] != u:
        return layout_page("Pastebin", '<div class="card"><div class="empty-state"><i class="fas fa-lock"></i><h3>Private Log</h3><p>Access restricted to the owner entry author.</p></div></div>')
    if paste['creator'] != u:
        execute_query("UPDATE pastes SET views = views + 1 WHERE id = %s;", (paste_id,), commit=True)
        paste['views'] += 1

    created = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M:%S')
    expires = 'Never'
    if paste.get('expires_at', 0) and paste['expires_at'] > 0:
        expires = datetime.fromtimestamp(paste['expires_at']).strftime('%Y-%m-%d %H:%M:%S')

    owner_btns = ''
    if paste['creator'] == u:
        owner_btns = f'<a href="/paste/{paste_id}/edit" class="btn btn-secondary"><i class="fas fa-pen"></i> Edit</a><a href="/paste/{paste_id}/delete" class="btn btn-danger" onclick="return confirm(\'Delete entry permanently?\')"><i class="fas fa-trash"></i> Delete</a>'

    import html as html_module
    safe_content = html_module.escape(paste.get('content', ''))

    content = f'''
    <div class="section-header">
        <div class="page-title"><i class="fas fa-paste"></i> {paste.get("title") or "Untitled Document"}</div>
    </div>
    <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;margin-bottom:20px;padding-bottom:16px;border-bottom:1px solid var(--border);">
            <div style="display:flex;gap:20px;font-size:13px;color:var(--text-secondary);">
                <span><i class="far fa-clock" style="margin-right:4px;"></i> Created: {created}</span>
                <span><i class="far fa-eye" style="margin-right:4px;"></i> Views: {paste["views"]}</span>
                <span><i class="far fa-hourglass" style="margin-right:4px;"></i> Retention: {expires}</span>
            </div>
        </div>
        <div class="paste-content">{safe_content}</div>
        <div style="display:flex;gap:12px;margin-top:20px;">
            {owner_btns}
            <a href="/paste/{paste_id}/raw" target="_blank" class="btn btn-secondary"><i class="fas fa-code"></i> View Raw text</a>
        </div>
    </div>'''
    return layout_page("Pastebin", content)

@app.route('/paste/<paste_id>/edit', methods=['GET', 'POST'])
def edit_paste(paste_id):
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    paste = get_paste(paste_id)
    if not paste or paste['creator'] != u:
        return redirect(url_for('pastebin'))
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        content_text = request.form.get('content', '')
        privacy = request.form.get('privacy', 'public')
        expires_option = request.form.get('expires', 'never')
        password = request.form.get('password', '').strip()
        expires_at = 0
        now = time.time()
        if expires_option == '10m': expires_at = now + 600
        elif expires_option == '1h': expires_at = now + 3600
        elif expires_option == '1d': expires_at = now + 86400
        elif expires_option == '1w': expires_at = now + 604800
        update_paste(paste_id, title, content_text, privacy, expires_at, password if privacy == 'private' else None)
        return redirect(url_for('view_paste', paste_id=paste_id))

    expires_option = 'never'
    if paste.get('expires_at', 0) > 0:
        diff = paste['expires_at'] - time.time()
        if diff <= 600: expires_option = '10m'
        elif diff <= 3600: expires_option = '1h'
        elif diff <= 86400: expires_option = '1d'
        else: expires_option = '1w'

    def sel(val, opt): return 'selected' if val == opt else ''

    content = f'''
    <div class="page-title"><i class="fas fa-pen"></i> Edit Paste Entry</div>
    <div class="card">
        <form method="post">
            <div class="form-group"><label>Title Summary</label><input name="title" value="{paste.get('title') or ''}" placeholder="Untitled document" maxlength="200"></div>
            <div class="form-group"><label>Document Text Body</label><textarea name="content" class="code-editor" required>{paste.get('content','')}</textarea></div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-bottom:20px;">
                <div class="form-group" style="margin:0;"><label>Privacy View Mode</label>
                    <select name="privacy" onchange="document.getElementById('pwf').style.display=this.value==='private'?'block':'none'">
                        <option value="public" {sel(paste["privacy"],"public")}>Public</option>
                        <option value="unlisted" {sel(paste["privacy"],"unlisted")}>Unlisted</option>
                        <option value="private" {sel(paste["privacy"],"private")}>Private</option>
                    </select>
                </div>
                <div class="form-group" style="margin:0;"><label>Retention Limit</label>
                    <select name="expires">
                        <option value="never" {sel(expires_option,"never")}>Never</option>
                        <option value="10m" {sel(expires_option,"10m")}>10 minutes</option>
                        <option value="1h" {sel(expires_option,"1h")}>1 hour</option>
                        <option value="1d" {sel(expires_option,"1d")}>1 day</option>
                        <option value="1w" {sel(expires_option,"1w")}>1 week</option>
                    </select>
                </div>
                <div class="form-group" id="pwf" style="margin:0;display:{'block' if paste['privacy']=='private' else 'none'};"><label>Access Password</label><input type="password" name="password" placeholder="Modify file password" maxlength="100"></div>
            </div>
            <div style="display:flex;gap:12px;">
                <button type="submit" class="btn btn-primary">Save Document Changes</button>
                <a href="/paste/{paste_id}" class="btn btn-secondary" style="text-decoration:none;">Cancel</a>
            </div>
        </form>
    </div>'''
    return layout_page("Pastebin", content)

@app.route('/paste/<paste_id>/delete')
def delete_paste_route(paste_id):
    if 'u' not in session:
        return redirect(url_for('login'))
    paste = get_paste(paste_id)
    if paste and paste['creator'] == session['u']:
        delete_paste(paste_id)
    return redirect(url_for('pastebin'))

@app.route('/paste/<paste_id>/raw')
def raw_paste(paste_id):
    paste = get_paste(paste_id)
    if not paste:
        return "Not found", 404
    if paste['privacy'] == 'private' and paste['creator'] != session.get('u'):
        return "Unauthorized", 401
    return app.response_class(response=paste['content'], status=200, mimetype='text/plain')

# --- Admin Route Area ---
@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')):
        return redirect(url_for('home'))
    u = session['u']

    if request.method == 'POST':
        action = request.form.get('action')
        conn, cur = get_db_cursor()
        try:
            if action == 'create_promo':
                code = request.form.get('promo_code', '').strip().upper()
                amount = int(request.form.get('promo_amount', 0))
                max_uses = int(request.form.get('promo_max_uses', 0))
                if code and amount > 0:
                    create_promo_code(code, amount, max_uses, u)
            elif action == 'delete_promo':
                code = request.form.get('delete_code', '').strip()
                if code:
                    delete_promo_code(code)
            elif action == 'add_currency':
                username = request.form.get('currency_user', '').strip()
                amount = int(request.form.get('currency_amount', 0))
                if username and amount > 0:
                    add_currency(username, amount)
            elif action == 'move_game_to_position':
                move_game_to_position(int(request.form.get('gid')), int(request.form.get('new_pos')))
                game_count_cache['last_update'] = 0
            elif action == 'create_user':
                username = request.form.get('new_username', '').strip()
                if username and not get_user(username):
                    rp = generate_random_password(8)
                    cur.execute("INSERT INTO users (username, p, rbx, must_reset_password, display_name, is_admin, currency) VALUES (%s,%s,NULL,TRUE,%s,FALSE,0);",
                                (username, hash_password(rp), username))
                    conn.commit()
                    session['last_created_password'] = rp
                    session['last_created_user'] = username
            elif action == 'update_display_name':
                username = request.form.get('dn_user', '').strip()
                new_dn = request.form.get('new_dn', '').strip()
                if username and new_dn:
                    cur.execute("UPDATE users SET display_name = %s WHERE username = %s;", (new_dn, username))
                    conn.commit()
                    invalidate_user_cache(username)
                    session['dn_updated'] = username
            elif action == 'add_admin':
                username = request.form.get('admin_username', '').strip()
                if username:
                    cur.execute("UPDATE users SET is_admin = TRUE WHERE username = %s;", (username,))
                    conn.commit()
                    invalidate_user_cache(username)
                    session['admin_added'] = username
            elif action == 'remove_admin':
                username = request.form.get('remove_admin_username', '').strip()
                if username:
                    cur.execute("UPDATE users SET is_admin = FALSE WHERE username = %s;", (username,))
                    conn.commit()
                    invalidate_user_cache(username)
                    session['admin_removed'] = username
            elif action == 'ban':
                username = request.form.get('ban_user')
                reason = request.form.get('ban_reason')
                duration = request.form.get('ban_duration')
                dval = int(request.form.get('ban_duration_value', 1))
                expires = 0
                permanent = False
                if duration == 'permanent':
                    permanent = True
                elif duration == 'hours':
                    expires = time.time() + dval * 3600
                elif duration == 'days':
                    expires = time.time() + dval * 86400
                elif duration == 'weeks':
                    expires = time.time() + dval * 604800
                cur.execute("INSERT INTO bans (username, reason, permanent, expires, issued_by, issued_at) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (username) DO UPDATE SET reason=EXCLUDED.reason,permanent=EXCLUDED.permanent,expires=EXCLUDED.expires,issued_by=EXCLUDED.issued_by,issued_at=EXCLUDED.issued_at;",
                            (username, reason, permanent, expires, u, time.time()))
                conn.commit()
                invalidate_user_cache(username)
            elif action == 'unban':
                username = request.form.get('unban_user')
                if username:
                    cur.execute("DELETE FROM bans WHERE username = %s;", (username,))
                    conn.commit()
                    invalidate_user_cache(username)
            elif action == 'accept_application':
                app_id = request.form.get('app_id')
                cur.execute("SELECT * FROM applications WHERE app_id = %s;", (app_id,))
                app_data = cur.fetchone()
                if app_data:
                    app_data = dict(app_data)
                    cur.execute("INSERT INTO users (username, p, rbx, must_reset_password, display_name, is_admin, currency) VALUES (%s,%s,NULL,FALSE,%s,FALSE,0) ON CONFLICT DO NOTHING;",
                                (app_data['username'], app_data['password_hash'], app_data['username']))
                    cur.execute("UPDATE applications SET status='accepted', processed_by=%s, processed_at=%s WHERE app_id=%s;",
                                (u, time.time(), app_id))
                    conn.commit()
            elif action == 'deny_application':
                app_id = request.form.get('app_id')
                cur.execute("UPDATE applications SET status='denied', processed_by=%s, processed_at=%s WHERE app_id=%s;",
                            (u, time.time(), app_id))
                conn.commit()
            elif 'ann' in request.form:
                set_setting("ann", request.form.get('ann', ''))
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            cur.close()
            return_db(conn)
        return redirect(url_for('admin'))

    last_password = session.pop('last_created_password', None)
    last_user = session.pop('last_created_user', None)
    admin_added = session.pop('admin_added', None)
    admin_removed = session.pop('admin_removed', None)
    dn_updated = session.pop('dn_updated', None)

    all_users_list = get_all_users()
    current_admins = [u_row['username'] for u_row in all_users_list if u_row.get('is_admin')]

    all_games = get_all_games()
    games_rows = ""
    for g in all_games:
        pos = g.get('position', 0)
        games_rows += f'''<tr class="game-row">
            <td><strong>{g.get('title', 'Untitled')}</strong></td>
            <td>{g.get('creator', '')}</td>
            <td style="color:var(--text-secondary);">{pos}</td>
            <td>
                <form method="post" style="display:flex; gap:8px; align-items:center;">
                    <input type="hidden" name="action" value="move_game_to_position">
                    <input type="hidden" name="gid" value="{g['id']}">
                    <input type="number" name="new_pos" value="{pos}" min="0" style="width:70px; padding:6px 10px;">
                    <button type="submit" class="btn btn-secondary" style="padding:6px 12px; font-size:13px;">Move</button>
                </form>
             </td>
        </tr>'''

    users_rows = ""
    for u_row in all_users_list:
        name = u_row['username']
        banned, _ = is_banned(name)
        status = '<span class="status-banned">Banned</span>' if banned else '<span class="status-active">Active</span>'
        admin_status = '<span class="status-admin"><i class="fas fa-crown"></i> Admin</span>' if u_row.get('is_admin') else '—'
        pw_status = '<span style="color:var(--warning);">Reset</span>' if u_row.get('must_reset_password') else '<span style="color:var(--success);">Set</span>'
        last_seen = format_last_online(u_row.get('last_online'))
        curr = u_row.get('currency', 0)
        users_rows += f'<tr><td><strong>@{name}</strong></td><td>{u_row.get("display_name", name)}</td><td>{status}</td><td>{admin_status}</td><td>{pw_status}</td><td style="color:var(--warning); font-weight:600;">{curr:,}</td><td style="color:var(--text-secondary);font-size:13px;">{last_seen}</td></tr>'

    promo_codes = get_all_promo_codes()
    promo_rows = ""
    for pc in promo_codes:
        uses = pc['uses']
        max_u = pc['max_uses']
        uses_str = f"{uses} / {max_u}" if max_u > 0 else f"{uses} / ∞"
        promo_rows += f'''<tr>
            <td><code style="background:rgba(0,0,0,0.2); border:1px solid var(--border); padding:3px 8px; border-radius:4px; font-weight:600; color:var(--text-primary);">{pc['code']}</code></td>
            <td style="color:var(--warning); font-weight:600;">{pc['amount']:,}</td>
            <td style="color:var(--text-secondary);">{uses_str}</td>
            <td>
                <form method="post" style="display:inline;">
                    <input type="hidden" name="action" value="delete_promo">
                    <input type="hidden" name="delete_code" value="{pc['code']}">
                    <button type="submit" class="btn btn-danger" style="padding:6px 12px; font-size:12px;" onclick="return confirm('Delete this code?')">Delete</button>
                </form>
            </td>
        </tr>'''

    conn, cur = get_db_cursor()
    try:
        cur.execute("SELECT * FROM applications ORDER BY timestamp ASC;")
        all_apps = [dict(r) for r in cur.fetchall()]
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        return_db(conn)

    pending_apps = [a for a in all_apps if a.get('status') == 'pending']
    processed_apps = [a for a in all_apps if a.get('status') in ['accepted', 'denied']]

    def app_card(a, show_actions=True):
        status_color = 'var(--success)' if a['status'] == 'accepted' else 'var(--danger)' if a['status'] == 'denied' else 'var(--warning)'
        ts = datetime.fromtimestamp(a['timestamp']).strftime('%Y-%m-%d %H:%M')
        actions = f'''<div class="application-actions">
            <form method="post" style="display:inline;"><input type="hidden" name="action" value="accept_application"><input type="hidden" name="app_id" value="{a["app_id"]}"><button type="submit" class="btn btn-success" style="padding:6px 14px;font-size:13px;">Accept Entry</button></form>
            <form method="post" style="display:inline;"><input type="hidden" name="action" value="deny_application"><input type="hidden" name="app_id" value="{a["app_id"]}"><button type="submit" class="btn btn-danger" style="padding:6px 14px;font-size:13px;" onclick="return confirm('Deny entry form?')">Deny</button></form>
        </div>''' if show_actions else ''
        return f'''<div class="application-card">
            <div class="application-header">
                <strong style="color:var(--text-primary); font-size:15px;">@{a["username"]}</strong>
                <span style="color:{status_color};font-size:12px;font-weight:700; text-transform:uppercase; letter-spacing:0.5px;">{a["status"]}</span>
            </div>
            <p style="font-size:14px;color:var(--text-secondary);margin-bottom:6px; line-height:1.6;"><strong style="color:var(--text-muted);">About description:</strong> {a["about"]}</p>
            <p style="font-size:14px;color:var(--text-secondary); line-height:1.6;"><strong style="color:var(--text-muted);">Interests summary:</strong> {a["interests"]}</p>
            <p style="font-size:12px;color:var(--text-muted);margin-top:10px;">Date: {ts} — ID Code: {a["app_id"]}</p>
            {actions}
        </div>'''

    notify_html = ""
    if last_password and last_user:
        notify_html += f'<div class="card" style="border-color:var(--success); background: rgba(16, 185, 129, 0.04);"><p style="font-size:14px; color: var(--success);">Created user entry account: <strong>{last_user}</strong> — Temporary Password key: <code style="background:rgba(0,0,0,0.3); border:1px solid rgba(16, 185, 129, 0.3); padding:3px 8px; border-radius:4px; color: var(--text-primary); font-weight:600;">{last_password}</code></p></div>'
    if dn_updated: notify_html += f'<div class="card"><p style="font-size:14px;">Display identity name changed for user entry: <strong>{dn_updated}</strong>.</p></div>'
    if admin_added: notify_html += f'<div class="card" style="border-color: var(--warning); background: rgba(245, 158, 11, 0.04);"><p style="font-size:14px; color: var(--warning);">Privilege role granted: <strong>{admin_added}</strong> is now listed as an administrator.</p></div>'
    if admin_removed: notify_html += f'<div class="card"><p style="font-size:14px;">Privilege role removed: <strong>{admin_removed}</strong> has regular credentials.</p></div>'

    ann = get_setting("ann", "")
    admin_tags = "".join([f'<span style="background:rgba(255,255,255,0.04); border:1px solid var(--border); padding:4px 12px; border-radius:6px; font-size:13px; margin:2px; display:inline-block; font-weight:500;">@{a}</span>' for a in current_admins])

    content = f'''
    <div class="page-title"><i class="fas fa-crown"></i> Admin Panel Area</div>
    {notify_html}
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:20px;">
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Create Promo Code</h3>
            <form method="post"><input type="hidden" name="action" value="create_promo">
                <div class="admin-form-group"><input type="text" name="promo_code" placeholder="Code text" required style="text-transform:uppercase;" pattern="[A-Z0-9]{{4,20}}"></div>
                <div class="admin-form-group"><input type="number" name="promo_amount" placeholder="Coin sum allocation" required min="1"></div>
                <div class="admin-form-group"><input type="number" name="promo_max_uses" placeholder="Max usage limit (0 = infinite)" value="0" min="0"></div>
                <button type="submit" class="btn btn-primary" style="width:100%; height:40px;">Create Code</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Add Currency</h3>
            <form method="post"><input type="hidden" name="action" value="add_currency">
                <div class="admin-form-group"><input type="text" name="currency_user" placeholder="Username" required></div>
                <div class="admin-form-group"><input type="number" name="currency_amount" placeholder="Coin sum count" required min="1"></div>
                <button type="submit" class="btn btn-primary" style="width:100%; height:40px;">Add Balance</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Create User Entry</h3>
            <form method="post"><input type="hidden" name="action" value="create_user">
                <div class="admin-form-group"><input type="text" name="new_username" placeholder="Username text" required minlength="2" maxlength="50"></div>
                <button type="submit" class="btn btn-primary" style="width:100%; height:40px;">Create Profile</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">System Alert Message</h3>
            <form method="post">
                <div class="admin-form-group"><input type="text" name="ann" value="{ann}" placeholder="Alert announcement text summary..." maxlength="200"></div>
                <button type="submit" class="btn btn-primary" style="width:100%; height:40px;">Update Alert Banner</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Change Display Name</h3>
            <form method="post"><input type="hidden" name="action" value="update_display_name">
                <div class="admin-form-group"><input type="text" name="dn_user" placeholder="Username" required></div>
                <div class="admin-form-group"><input type="text" name="new_dn" placeholder="New display name text" required maxlength="50"></div>
                <button type="submit" class="btn btn-primary" style="width:100%; height:40px;">Save Profile Name</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Manage Admin Roles</h3>
            <form method="post" style="margin-bottom:12px;"><input type="hidden" name="action" value="add_admin">
                <div class="admin-form-row"><input type="text" name="admin_username" placeholder="Username"><button type="submit" class="btn btn-primary" style="padding:0 16px; height:42px;">Grant</button></div>
            </form>
            <form method="post"><input type="hidden" name="action" value="remove_admin">
                <div class="admin-form-row"><input type="text" name="remove_admin_username" placeholder="Username"><button type="submit" class="btn btn-danger" style="padding:0 16px; height:42px;">Revoke</button></div>
            </form>
            {f'<div style="margin-top:16px;display:flex;flex-wrap:wrap;gap:6px; padding-top:12px; border-top:1px solid var(--border);">{admin_tags}</div>' if current_admins else ''}
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Suspend User Account</h3>
            <form method="post"><input type="hidden" name="action" value="ban">
                <div class="admin-form-group"><input type="text" name="ban_user" placeholder="Username" required></div>
                <div class="admin-form-group"><input type="text" name="ban_reason" placeholder="Reason details text" required maxlength="200"></div>
                <div class="admin-form-row" style="margin-bottom:14px;">
                    <select name="ban_duration"><option value="hours">Hours</option><option value="days">Days</option><option value="weeks">Weeks</option><option value="permanent">Permanent</option></select>
                    <input type="number" name="ban_duration_value" placeholder="Amount" value="1" min="1">
                </div>
                <button type="submit" class="btn btn-danger" style="width:100%; height:40px;">Issue Account Suspension</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Remove User Suspension</h3>
            <form method="post"><input type="hidden" name="action" value="unban">
                <div class="admin-form-group"><input type="text" name="unban_user" placeholder="Username" required></div>
                <button type="submit" class="btn btn-primary" style="width:100%; height:40px;">Restore Account Access</button>
            </form>
        </div>
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Active Promo Codes List</h3>
        {"<div class='table-container'><table><thead><tr><th>Code string</th><th>Value sum</th><th>Usage counts</th><th>Action</th></tr></thead><tbody>" + promo_rows + "</tbody></table></div>" if promo_codes else '<div class="empty-state" style="padding:24px;"><i class="fas fa-ticket"></i> Oscar<h3>No code entries</h3></div>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Pending Account Requests ({len(pending_apps)})</h3>
        {"".join([app_card(a) for a in pending_apps]) if pending_apps else '<div class="empty-state" style="padding:24px;"><i class="fas fa-inbox"></i><h3>No incoming requests</h3></div>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Processed Requests Logs</h3>
        {"".join([app_card(a, show_actions=False) for a in processed_apps]) if processed_apps else '<div class="empty-state" style="padding:24px;"><i class="fas fa-check"></i><h3>No processed entries cataloged</h3></div>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">Registered User Catalog Directory</h3>
        <div class="table-container"><table><thead><tr><th>Username</th><th>Display Name</th><th>Status</th><th>Admin status</th><th>Password setup</th><th>Coins wallet</th><th>Last Online Time</th></tr></thead><tbody>{users_rows}</tbody></table></div>
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-muted);margin-bottom:16px;">
            Reorder Catalog Games
            <span style="float:right; font-weight:400; margin-top:-6px;">
                <input type="text" id="gameSearch" placeholder="Filter records..." style="width:200px; padding:6px 12px; font-size:13px;" oninput="filterGames()">
            </span>
        </h3>
        <div class="table-container">
            <table id="gamesTable">
                <thead><tr><th>Game Title</th><th>Creator user</th><th>Order position</th><th>Action adjustment</th><tr></thead>
                <tbody>{games_rows}</tbody>
            </table>
        </div>
    </div>

    <script>
    function filterGames() {{
        var input = document.getElementById('gameSearch');
        var filter = input.value.toUpperCase();
        var rows = document.querySelectorAll('#gamesTable .game-row');
        rows.forEach(function(row) {{
            var text = row.textContent || row.innerText;
            row.style.display = text.toUpperCase().indexOf(filter) > -1 ? '' : 'none';
        }});
    }}
    </script>
    '''
    return layout_page("Admin", content)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# --- Run the app ---
application = app

if __name__ == '__main__':
    import sys
    debug_mode = '--debug' in sys.argv
    port = int(os.environ.get("PORT", 3000))
    print(f"Starting on port {port}...")
    app.run(debug=debug_mode, port=port, host='0.0.0.0')
