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

# --- Connection Pooling ---
db_pool = pool.SimpleConnectionPool(1, 20, NEON_DATABASE_URL)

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
        return result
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
        return paste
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

# --- CSS - Roblox Dark Theme Architecture ---
CSS = """
@import url('https://fonts.googleapis.com/css2?family=Hinter:wght@300;400;500;600;700;800&display=swap');

:root {
    --bg-primary: #191B1D;
    --bg-secondary: #232527;
    --bg-card: #2B2D2F;
    --bg-card-hover: #353739;
    --bg-input: #111214;
    --border: #393B3D;
    --border-hover: #4F5153;
    --accent: #FFFFFF;
    --accent-dim: #BDC3C7;
    --text-primary: #FFFFFF;
    --text-secondary: #A7AEB2;
    --text-muted: #656D72;
    --danger: #F44336;
    --danger-dim: #D32F2F;
    --success: #00E676;
    --warning: #FFA000;
    --sidebar-width: 200px;
    --header-height: 48px;
    --radius: 0px;
    --radius-lg: 0px;
    --transition: none;
    --shadow: none;
    --shadow-lg: none;
}

* { margin: 0; padding: 0; box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }

body {
    background: var(--bg-primary);
    color: var(--text-primary);
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    font-size: 15px;
}

.header {
    background: var(--bg-secondary);
    border-bottom: 1px solid var(--border);
    padding: 0 20px;
    height: var(--header-height);
    display: flex;
    align-items: center;
    justify-content: flex-end;
    position: sticky;
    top: 0;
    z-index: 100;
}

.user-info {
    display: flex;
    align-items: center;
    gap: 8px;
    cursor: pointer;
    padding: 4px 8px;
    background: transparent;
    border: none;
    transition: background 0.1s;
}

.user-info:hover {
    background: rgba(255, 255, 255, 0.05);
}

.user-avatar {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    object-fit: cover;
    background: var(--bg-input);
    border: 1px solid var(--border);
}

.username { font-size: 14px; font-weight: 600; color: var(--text-primary); }

.currency-badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 4px 8px;
    font-size: 14px;
    font-weight: 700;
    color: var(--text-primary);
}
.currency-badge i {
    color: #E2B231;
}

.announcement {
    background: #3A3D40;
    color: var(--text-primary);
    text-align: center;
    padding: 8px;
    font-size: 13px;
    border-bottom: 1px solid var(--border);
}

.layout { display: flex; flex: 1; overflow: hidden; }

.sidebar {
    width: var(--sidebar-width);
    background: var(--bg-secondary);
    border-right: 1px solid var(--border);
    padding: 16px 0;
    overflow-y: auto;
    height: calc(100vh - var(--header-height));
}

.nav-section {
    font-size: 12px;
    font-weight: 700;
    color: var(--text-muted);
    text-transform: uppercase;
    padding: 0 16px;
    margin: 12px 0 6px 0;
}

.nav-item {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px 16px;
    color: var(--text-primary);
    text-decoration: none;
    font-size: 14px;
    font-weight: 500;
    position: relative;
    border-left: 4px solid transparent;
}

.nav-item i { width: 18px; font-size: 15px; text-align: center; color: var(--text-secondary); }

.nav-item:hover { 
    background: rgba(255, 255, 255, 0.05);
}

.nav-item.active {
    background: rgba(255, 255, 255, 0.08);
    border-left-color: var(--accent);
}

.pending-dot {
    position: absolute;
    top: 50%;
    transform: translateY(-50%);
    right: 16px;
    width: 6px;
    height: 6px;
    background: var(--danger);
}

.divider { height: 1px; background: var(--border); margin: 16px 0; }

.logout-item { color: var(--danger); }
.logout-item i { color: var(--danger); }

.main-content {
    flex: 1;
    overflow-y: auto;
    padding: 24px;
    background: var(--bg-primary);
}

.card {
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    padding: 24px;
    margin-bottom: 24px;
}

.page-title {
    font-size: 20px;
    font-weight: 700;
    color: var(--text-primary);
    margin-bottom: 20px;
}

.welcome-card {
    text-align: left;
}

.welcome-title { font-size: 24px; font-weight: 700; color: var(--text-primary); margin-bottom: 8px; }
.welcome-text { color: var(--text-secondary); font-size: 14px; line-height: 1.6; }

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 16px; margin-top: 16px; }

.game-card {
    cursor: pointer;
    overflow: hidden;
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    padding: 8px;
}

.game-card:hover { 
    border-color: var(--border-hover); 
}

.media-preview { width: 100%; aspect-ratio: 1; object-fit: cover; background: var(--bg-input); }
.media-title { font-size: 14px; font-weight: 600; margin: 8px 0 2px 0; color: var(--text-primary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.media-creator { font-size: 12px; color: var(--text-secondary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.form-group { margin-bottom: 16px; }
label { display: block; margin-bottom: 6px; font-size: 12px; font-weight: 700; color: var(--text-secondary); }

input, textarea, select {
    width: 100%;
    padding: 10px 12px;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: 3px;
    font-size: 14px;
    color: var(--text-primary);
    outline: none;
}

input:focus, textarea:focus, select:focus {
    border-color: #A7AEB2;
}

select option { background: var(--bg-secondary); color: var(--text-primary); }

.btn {
    padding: 8px 16px;
    border: 1px solid var(--border);
    border-radius: 3px;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    text-decoration: none;
}

.btn-primary { background: #0084FF; color: #FFFFFF; border-color: #0084FF; }
.btn-primary:hover { background: #0074E0; }
.btn-danger { background: var(--danger); color: white; border-color: var(--danger); }
.btn-danger:hover { background: #CC2929; }
.btn-secondary { background: #393B3D; color: var(--text-primary); border-color: #393B3D; }
.btn-secondary:hover { background: #4F5153; }
.btn-success { background: #22C55E; color: white; border-color: #22C55E; }

.btn:disabled {
    opacity: 0.5;
    cursor: not-allowed;
}

.search-bar input { height: 36px; }
.search-count { font-size: 12px; color: var(--text-muted); margin-top: 8px; }

.table-container { overflow-x: auto; margin-top: 16px; border: 1px solid var(--border); }
table { width: 100%; border-collapse: collapse; background: var(--bg-secondary); }
th { text-align: left; padding: 10px 14px; border-bottom: 1px solid var(--border); font-weight: 700; color: var(--text-secondary); font-size: 12px; text-transform: uppercase; background: rgba(0,0,0,0.1); }
td { padding: 12px 14px; border-bottom: 1px solid var(--border); color: var(--text-primary); font-size: 14px; }
tr:last-child td { border-bottom: none; }

.badge { display: inline-flex; align-items: center; padding: 2px 6px; font-size: 11px; font-weight: 700; text-transform: uppercase; border-radius: 2px; }
.badge-admin { background: #393B3D; color: var(--text-primary); }
.badge-danger { background: rgba(244,67,54,0.2); color: #FF7043; }
.badge-success { background: rgba(0,230,118,0.2); color: #69F0AE; }

.ban-notice { max-width: 480px; margin: 60px auto; padding: 32px; background: var(--bg-secondary); border: 1px solid var(--border); text-align: center; }
.ban-notice i { font-size: 40px; margin-bottom: 16px; color: var(--danger); }
.ban-notice h1 { font-size: 22px; margin-bottom: 12px; color: var(--danger); }

.application-card { border: 1px solid var(--border); background: rgba(0,0,0,0.1); padding: 16px; margin-bottom: 12px; }
.application-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }

/* --- PROFILE --- */
.profile-header { display: flex; gap: 24px; align-items: center; flex-wrap: wrap; }
.profile-avatar-wrap { position: relative; }
.profile-avatar { width: 90px; height: 90px; border-radius: 50%; object-fit: cover; border: 1px solid var(--border); }
.profile-name { font-size: 22px; font-weight: 700; color: var(--text-primary); }
.profile-handle { font-size: 13px; color: var(--text-secondary); margin-top: 2px; }

.about-section { margin-top: 20px; padding-top: 20px; border-top: 1px solid var(--border); }
.about-text { font-size: 14px; color: var(--text-secondary); white-space: pre-wrap; line-height: 1.6; }

.code-editor { font-family: "Courier New", Courier, monospace; width: 100%; height: 400px; padding: 12px; background: #000000; border: 1px solid var(--border); color: #FFFFFF; font-size: 14px; outline: none; }

::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: var(--bg-primary); }
::-webkit-scrollbar-thumb { background: var(--border); }
"""

LIVE_JS = """
setInterval(function(){
    fetch('/api/status').then(r => r.json()).then(d => {
        if(d.banned) { window.location.href = '/banned'; }
    }).catch(()=>{});
}, 5000);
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
            total = cur.fetchone()['cnt']
        else:
            cur.execute("SELECT * FROM games ORDER BY position ASC LIMIT %s OFFSET %s;", (limit, offset))
            games = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT COUNT(*) as cnt FROM games;")
            total = cur.fetchone()['cnt']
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
        <div style="display:flex;align-items:center;gap:16px;">
            {currency_html}
            <div class="user-info" onclick="location.href=\'/profile/{u}\'">
                <img src="{pfp}" class="user-avatar" onerror="this.src=\'{DEFAULT_PROFILE_PIC}\'">
                <span class="username">{display_name}</span>
                <i class="fas fa-chevron-down" style="font-size:11px; color:var(--text-muted);"></i>
            </div>
        </div>
    </div>'''

    ann_html = f'<div class="announcement">{ann}</div>' if ann else ''

    tabs = [("/", "Home", "fa-home"), ("/games", "Games", "fa-gamepad"),
            ("/pastebin", "Pastebin", "fa-paste"), ("/redeem", "Promo Codes", "fa-ticket"),
            ("/chat", "Chat", "fa-comments"),
            ("/users", "Members", "fa-users"), ("/create", "Create", "fa-plus")]
    if is_user_admin:
        tabs.insert(2, ("/admin", "Admin", "fa-crown"))

    nav_items = []
    for url, name, icon in tabs:
        active_class = "active" if active == name else ""
        dot = '<span class="pending-dot"></span>' if name == "Admin" and pending_count > 0 else ''
        nav_items.append(f'<a href="{url}" class="nav-item {active_class}"><i class="fas {icon}"></i><span>{name}</span>{dot}</a>')

    sidebar = f'''<div class="sidebar">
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
    <div class="page-title">Home</div>
    <div class="welcome-card card">
        <div class="welcome-title">Hello, {display_name}!</div>
        <p class="welcome-text">Manage your text entries, discover user creations, or browse the member directory catalog layout.</p>
        <div style="margin-top:16px; font-weight:700;">
            <span style="color:#E2B231;"><i class="fas fa-coins"></i> Balance: {currency:,} coins</span>
        </div>
    </div>'''
    return layout_page("Home", content)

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
        msg_html = f'<div style="padding:10px;margin-bottom:16px;border:1px solid var(--border);color:{color};font-size:14px;background:var(--bg-input);">{message}</div>'
    
    content = f'''
    <div class="page-title">Promo Codes</div>
    <div class="card" style="max-width:440px;">
        <div style="margin-bottom:20px;">
            <div style="font-size:14px;font-weight:700;color:var(--text-secondary);text-transform:uppercase;">Current Balance</div>
            <div style="font-size:24px;font-weight:800;color:#E2B231;margin-top:2px;">{currency:,} coins</div>
        </div>
        {msg_html}
        <form method="post">
            <div class="form-group">
                <label>Enter Promo Code</label>
                <input type="text" name="code" placeholder="CODE..." required autofocus style="text-transform:uppercase;font-size:14px;" pattern="[A-Z0-9]{{4,20}}">
            </div>
            <button type="submit" class="btn btn-primary" style="width:100%;">Redeem</button>
        </form>
    </div>'''
    return layout_page("Promo Codes", content)

# Cache for game count
game_count_cache = {'count': 0, 'last_update': 0}
CACHE_TTL = 60

def get_cached_game_count():
    now = time.time()
    if now - game_count_cache['last_update'] > CACHE_TTL:
        game_count_cache['count'] = get_games_count()
        game_count_cache['last_update'] = now
    return game_count_cache['count']

GAMES_PAGE_BLOCK = '''
    <div class="section-header">
        <div class="page-title">Games</div>
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px;">
            <div class="search-bar" style="flex:1; max-width:240px;">
                <input type="text" id="game-search" placeholder="Search games..." autocomplete="off">
            </div>
            <a href="/create" class="btn btn-primary">Create Game ({cost} Coins)</a>
        </div>
    </div>
    <div class="search-count" id="game-count"></div>
    <div class="grid" id="games-grid"></div>
    <div class="empty-state" id="games-empty" style="display:none;">
        <i class="fas fa-gamepad"></i>
        <h3>No games found</h3>
    </div>
    <div class="load-more" id="load-more-wrap" style="display:none;">
        <button class="btn btn-secondary" id="load-more-btn" onclick="loadMoreGames()">Load More</button>
    </div>

    <script>
    const DEFAULT_THUMB = '{thumb}';
    const DEFAULT_PFP   = '{pfp}';
    const LIMIT = 12;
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
            <div style="padding:6px; display:flex; gap:8px; border-top:1px solid var(--border); background:rgba(0,0,0,0.1); margin-top:6px;">
                <a href="/edit/` + g.id + `" class="manage-link" style="margin:0; font-size:12px; text-decoration:none; color:var(--text-primary);" onclick="event.stopPropagation()">Edit</a>
                <a href="/delete_game/` + g.id + `" class="manage-link" style="margin:0; font-size:12px; text-decoration:none; color:var(--danger);" onclick="event.stopPropagation();return confirm('Delete this game?')">Delete</a>
            </div>` : '';
        return `
        <div class="game-card" onclick="location.href='/play/` + g.id + `'">
            <img src="` + escHtml(g.thumb) + `" class="media-preview" onerror="this.src='` + DEFAULT_THUMB + `'">
            <div class="media-title">` + escHtml(g.title) + `</div>
            <div class="media-creator">By ` + escHtml(g.creator_display) + `</div>
            ` + editLinks + `
        </div>`;
    }}

    async function fetchGames(append) {{
        if (loading) return;
        loading = true;
        const btn = document.getElementById('load-more-btn');
        if (btn) btn.textContent = 'Loading...';

        try {{
            const url = '/api/games?offset=' + offset + '&limit=' + LIMIT + '&q=' + encodeURIComponent(query);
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
                count.textContent   = '';
            }} else {{
                empty.style.display = 'none';
                data.games.forEach(g => {{
                    const div = document.createElement('div');
                    div.innerHTML = buildCard(g);
                    grid.appendChild(div.firstElementChild);
                }});
                offset += data.games.length;
                wrap.style.display = offset < total ? 'block' : 'none';
            }}
        }} catch(e) {{
            console.error(e);
        }} finally {{
            loading = false;
            if (btn) btn.textContent = 'Load More';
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

@app.route('/games')
def games():
    if 'u' not in session:
        return redirect(url_for('login'))
    content = GAMES_PAGE_BLOCK.format(
        cost=GAME_CREATION_COST, 
        thumb=DEFAULT_GAME_THUMB, 
        pfp=DEFAULT_PROFILE_PIC
    )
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
    admin_badge = '<span class="badge badge-admin">Admin</span>' if target.get('is_admin') else ''

    last_online_ts = target.get('last_online')
    last_online_str = format_last_online(last_online_ts)
    is_online = last_online_ts and (time.time() - float(last_online_ts)) < 180
    online_indicator_color = 'var(--success)' if is_online else 'var(--text-muted)'
    online_status = '<span style="color:var(--success);font-size:13px;font-weight:700;">Online</span>' if is_online else f'<span style="color:var(--text-secondary);font-size:13px;">Last seen {last_online_str}</span>'

    about_text = target.get('about', '') or ''
    import html as html_module
    safe_about = html_module.escape(about_text)

    if is_own_profile:
        about_block = f'''
        <div class="about-section">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                <span style="font-size:12px;font-weight:700;color:var(--text-secondary);text-transform:uppercase;">About</span>
                <button class="btn btn-ghost" style="padding:4px 8px; font-size:12px; background:var(--bg-input);" onclick="document.getElementById(\'about-edit\').style.display=document.getElementById(\'about-edit\').style.display===\'none\'?\'block\':\'none\';document.getElementById(\'about-view\').style.display=document.getElementById(\'about-view\').style.display===\'none\'?\'block\':\'none\';">Edit</button>
            </div>
            <div id="about-view">
                {f'<p class="about-text">{safe_about}</p>' if about_text else '<p style="color:var(--text-muted); font-style:italic;">No description summary yet.</p>'}
            </div>
            <div id="about-edit" style="display:none;" class="about-edit-form">
                <form method="post">
                    <textarea name="about" placeholder="Write about yourself..." maxlength="500">{safe_about}</textarea>
                    <div style="display:flex;gap:8px;margin-top:8px;">
                        <button type="submit" class="btn btn-primary">Save</button>
                        <button type="button" class="btn btn-secondary" onclick="document.getElementById(\'about-edit\').style.display=\'none\';document.getElementById(\'about-view\').style.display=\'block\';">Cancel</button>
                    </div>
                </form>
            </div>
        </div>'''
    else:
        about_block = f'''
        <div class="about-section">
            <div style="margin-bottom:8px;">
                <span style="font-size:12px;font-weight:700;color:var(--text-secondary);text-transform:uppercase;">About</span>
            </div>
            {f'<p class="about-text">{safe_about}</p>' if about_text else '<p style="color:var(--text-muted); font-style:italic;">This member has not specified descriptions yet.</p>'}
        </div>'''

    content = f'''
    <div class="page-title">Profile</div>
    <div class="card">
        <div class="profile-header">
            <div class="profile-avatar-wrap">
                <img src="{full_avatar}" class="profile-avatar" onerror="this.src=\'{DEFAULT_PROFILE_PIC}\'">
                <div style="position:absolute; bottom:0; right:0; width:12px; height:12px; background:{online_indicator_color}; border:2px solid var(--bg-secondary);"></div>
            </div>
            <div>
                <div class="profile-name" style="display:flex; align-items:center; gap:8px;">{target.get("display_name", name)} {admin_badge}</div>
                <div class="profile-handle">@{name}</div>
                <div class="profile-handle" style="margin-top:6px;">
                    <span style="color:var(--text-muted)">Identity:</span> {html_module.escape(rbx) if rbx else 'Not Linked'}
                </div>
                <div style="margin-top:8px;">{online_status}</div>
            </div>
        </div>
        {about_block}
    </div>'''
    return layout_page("Members", content)

USERS_PAGE_BLOCK = '''
    <div class="section-header">
        <div class="page-title">Members</div>
        <div class="search-bar" style="margin-bottom:16px; max-width:240px;">
            <input type="text" id="user-search" placeholder="Search members..." autocomplete="off">
        </div>
    </div>
    <div class="grid" id="users-grid"></div>
    <div class="empty-state" id="users-empty" style="display:none;">
        <h3>No members found</h3>
    </div>

    <script>
    const DEFAULT_PFP = '{pfp}';
    let allUsers = [];

    function escHtml(s) {{
        if (!s) return '';
        return String(s)
            .replace(/&/g,'&amp;').replace(/</g,'&lt;')
            .replace(/>/g,'&gt;').replace(/"/g,'&quot;')
            .replace(/'/g,'&#39;');
    }}

    function buildUserCard(u) {{
        const adminBadge = u.is_admin ? `<span class="badge badge-admin" style="margin-left:4px;">Admin</span>` : '';
        const banTag = u.banned ? `<div style="margin-top:4px;"><span class="badge badge-danger">Banned</span></div>` : '';
        const onlineIndicator = u.online ? `<span style="display:inline-block; width:8px; height:8px; background:var(--success); margin-right:4px;"></span>` : '';
        const rbxString = u.rbx ? escHtml(u.rbx) : 'Not Linked';
        return `
        <div class="game-card" onclick="location.href=\'/profile/\' + encodeURIComponent(u.username)">
            <img src="` + escHtml(u.pfp) + `" class="media-preview" onerror="this.src='` + DEFAULT_PFP + `'">
            <div class="media-title">` + onlineIndicator + escHtml(u.display_name) + adminBadge + `</div>
            <div class="media-creator">@` + escHtml(u.username) + `</div>
            <div class="media-creator" style="color:var(--text-muted); font-size:11px;">R: ` + rbxString + `</div>
            ` + banTag + `
        </div>`;
    }}

    function renderUsers(list) {{
        const grid  = document.getElementById('users-grid');
        const empty = document.getElementById('users-empty');
        if (!grid) return;
        grid.innerHTML = '';

        if (list.length === 0) {{
            empty.style.display = '';
        }} else {{
            empty.style.display = 'none';
            list.forEach(u => {{
                const div = document.createElement('div');
                div.innerHTML = buildUserCard(u);
                grid.appendChild(div.firstElementChild);
            }});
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
        .catch(e => console.error(e));
    </script>'''

@app.route('/users')
def users():
    if 'u' not in session:
        return redirect(url_for('login'))
    content = USERS_PAGE_BLOCK.format(pfp=DEFAULT_PROFILE_PIC)
    return layout_page("Members", content)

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
    <div class="card" style="width:360px;">
        <div class="welcome-title" style="font-size:20px;margin-bottom:8px; text-align:center;">Link Identity</div>
        <p style="color:var(--text-secondary);margin-bottom:16px;font-size:13px; line-height: 1.5; text-align:center;">Provide account standard username info to set profile records properties.</p>
        <form method="post">
            <div class="form-group"><input type="text" name="rbx_user" placeholder="Username" style="text-align:center;" required autofocus maxlength="50"></div>
            <button type="submit" class="btn btn-primary" style="width:100%;">Link Account</button>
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

    error_html = f'<p style="color:var(--danger);font-size:13px;margin-bottom:16px;padding:8px;background:var(--bg-input);border:1px solid var(--border); text-align:center;">{error}</p>' if error else ''
    body = f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:360px;">
        <div style="text-align:center;margin-bottom:20px;">
            <p style="color:var(--text-primary);font-size:16px;font-weight:700;letter-spacing:0.5px;">Sign In</p>
        </div>
        {error_html}
        <form method="post">
            <div class="form-group"><label>Username</label><input name="u" placeholder="Username" required autofocus maxlength="50"></div>
            <div class="form-group"><label>Password</label><input type="password" name="p" placeholder="Password" required></div>
            <button type="submit" class="btn btn-primary" style="width:100%;margin-top:4px;">Sign In</button>
        </form>
        <div style="margin-top:16px;display:flex;flex-direction:column;gap:8px;">
            <a href="/apply" class="btn btn-secondary" style="width:100%; font-size:13px;">Apply for Access</a>
            <a href="/application_status" class="btn btn-secondary" style="width:100%; font-size:13px;">Check Entry Status</a>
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
    error_html = f'<p style="color:var(--danger);font-size:13px;margin-bottom:12px;">{error}</p>' if error else ''
    body = f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:360px;">
        <div class="welcome-title" style="font-size:20px;margin-bottom:8px;text-align:center;">Set New Password</div>
        <p style="color:var(--text-secondary);margin-bottom:16px;font-size:13px;text-align:center;">Your account profile security records request password initialization update configuration settings.</p>
        {error_html}
        <form method="post">
            <div class="form-group"><label>New Password</label><input type="password" name="new_password" placeholder="New password" required autofocus maxlength="100"></div>
            <div class="form-group"><label>Confirm Password</label><input type="password" name="confirm_password" placeholder="Confirm password" required></div>
            <button type="submit" class="btn btn-primary" style="width:100%;">Update Password</button>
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
        <p style="margin-bottom:8px;"><strong style="color:var(--text-primary);">Reason:</strong> {ban_info.get("reason","No reason specified")}</p>
        <p style="margin-bottom:8px;"><strong style="color:var(--text-primary);">Duration:</strong> {expiry}</p>
        <p><strong style="color:var(--text-primary);">Issued by:</strong> {ban_info.get("issued_by","Admin")}</p>
        <div class="divider"></div>
        <a href="/logout" class="btn btn-secondary" style="width: 100%;">Return to Login</a>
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
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:360px;text-align:center;"><h2 style="margin-bottom:12px;">Error</h2><p style="color:var(--danger);margin-bottom:20px;">All areas must be completed.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        
        if len(username) < 2 or len(username) > 50:
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:360px;text-align:center;"><h2 style="margin-bottom:12px;">Error</h2><p style="color:var(--danger);margin-bottom:20px;">Username choice must be 2 to 50 characters.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        
        if len(about) > 1000 or len(interests) > 1000:
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:360px;text-align:center;"><h2 style="margin-bottom:12px;">Error</h2><p style="color:var(--danger);margin-bottom:20px;">Descriptions exceed limits length parameters.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        
        if get_user(username):
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:360px;text-align:center;"><h2 style="margin-bottom:12px;">Username Taken</h2><p style="color:var(--danger);margin-bottom:20px;">That username choice is already in use.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        
        existing = execute_query(
            "SELECT * FROM applications WHERE username = %s;",
            (username,),
            fetch_one=True
        )
        if existing:
            status = existing.get('status', 'pending').title()
            return render(f'<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:360px;text-align:center;"><h2 style="margin-bottom:12px;">Already Applied</h2><p style="color:var(--text-secondary);margin-bottom:16px;">Status: <strong>{status}</strong></p><a href="/login" class="btn btn-primary">Go to Login</a></div></div>')
        
        app_id = f"APP_{int(time.time())}_{secrets.token_hex(4)}"
        execute_query(
            "INSERT INTO applications (app_id, username, password_hash, about, interests, timestamp, status) VALUES (%s,%s,%s,%s,%s,%s,\'pending\');",
            (app_id, username, hash_password(password), about, interests, time.time()),
            commit=True
        )
        session['last_applied_id'] = app_id
        return render(f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:380px;text-align:center;"><i class="fas fa-check-circle" style="font-size:36px;color:var(--success);margin-bottom:12px;"></i><div class="welcome-title" style="font-size:20px;margin-bottom:8px;">Form Submitted</div><p style="color:var(--text-secondary);margin-bottom:16px;font-size:14px;">Your access application requested setup parameters options entry has been parsed.</p><div style="display:flex; gap:8px; justify-content:center;"><a href="/application_status" class="btn btn-secondary">Check Status</a><a href="/login" class="btn btn-primary">Login</a></div></div></div>''')

    body = '''<div style="display:flex;align-items:center;justify-content:center;min-height:100vh;background:var(--bg-primary);padding:24px 16px;">
    <div class="card" style="width:440px;">
        <div style="margin-bottom:20px;">
            <div style="font-size:18px;font-weight:700;margin-bottom:4px;">Apply for Access</div>
            <p style="color:var(--text-secondary);font-size:13px;">Provide details profile information to request account database clearance option fields.</p>
        </div>
        <form method="post">
            <div class="form-group"><label>Username</label><input name="username" placeholder="Username" required minlength="2" maxlength="50"></div>
            <div class="form-group"><label>Password</label><input type="password" name="password" placeholder="Password" required minlength="3"></div>
            <div class="form-group"><label>About Description</label><textarea name="about" placeholder="Tell us about yourself..." required maxlength="1000"></textarea></div>
            <div class="form-group"><label>Interests Background</label><textarea name="interests" placeholder="Specify user interests summary info summary..." required maxlength="1000"></textarea></div>
            <button type="submit" class="btn btn-primary" style="width:100%;">Submit Application</button>
        </form>
        <p style="margin-top:16px;text-align:center;"><a href="/login" style="color:var(--text-secondary);text-decoration:none;font-size:13px; font-weight:600;">Return to Login</a></p>
    </div></div>'''
    return render(body)

@app.route('/application_status', methods=['GET', 'POST'])
def application_status():
    def status_card(app_data):
        status = app_data.get('status', 'pending')
        color = 'var(--success)' if status == 'accepted' else 'var(--danger)' if status == 'denied' else 'var(--warning)'
        msg = 'Your application record configuration parameters info is under evaluation.' if status == 'pending' else 'Approved account setup options parsed successfully.' if status == 'accepted' else 'Your catalog entries profile access application request fields was not accepted.'
        ts = datetime.fromtimestamp(app_data.get('timestamp', time.time())).strftime('%Y-%m-%d %H:%M')
        return f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
        <div class="card" style="width:400px;text-align:center;">
            <div style="font-size:18px;font-weight:700;margin-bottom:16px;">Request Status</div>
            <div style="display:inline-block; padding: 2px 8px; background: var(--bg-input); border:1px solid var(--border); color:{color};font-weight:700; font-size:12px; text-transform:uppercase; margin-bottom:12px;">{status}</div>
            <p style="color:var(--text-secondary);font-size:13px;margin-bottom:4px;">User reference: <strong style="color:var(--text-primary);">{app_data.get("username","")}</strong></p>
            <p style="color:var(--text-muted);font-size:12px;margin-bottom:12px;">Date: {ts}</p>
            <p style="color:var(--text-secondary);font-size:13px;margin-bottom:20px; line-height:1.5;">{msg}</p>
            <div style="display:flex; gap:8px; justify-content:center;"><a href="/application_status" class="btn btn-secondary">Check Another</a>
            <a href="/login" class="btn btn-primary">Login</a></div>
        </div></div>'''

    if request.method == 'POST':
        app_id = request.form.get('app_id', '').strip()
        result = execute_query("SELECT * FROM applications WHERE app_id = %s;", (app_id,), fetch_one=True)
        if result:
            return render(status_card(dict(result)))
        return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:360px;text-align:center;"><h2 style="margin-bottom:12px;">Not Found</h2><p style="color:var(--danger);margin-bottom:20px;">No application match parsed for that option parameter.</p><a href="/application_status" class="btn btn-primary">Try Again</a></div></div>')

    last_app_id = session.get('last_applied_id')
    if last_app_id:
        result = execute_query("SELECT * FROM applications WHERE app_id = %s;", (last_app_id,), fetch_one=True)
        if result:
            return render(status_card(dict(result)))

    body = '''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:380px;">
        <div style="margin-bottom:16px;"><div style="font-size:18px;font-weight:700;margin-bottom:4px;">Check Status</div>
        <p style="color:var(--text-secondary);font-size:13px;">Provide access registration form reference key token identifier strings code.</p></div>
        <form method="post">
            <div class="form-group"><label>Reference Token ID</label><input name="app_id" placeholder="APP_..." style="text-align:center;" required autofocus pattern="APP_[A-Za-z0-9_]+"></div>
            <button type="submit" class="btn btn-primary" style="width:100%;">Search</button>
        </form>
        <p style="margin-top:16px;text-align:center;"><a href="/login" style="color:var(--text-secondary);text-decoration:none;font-size:13px; font-weight:600;">Back to Login</a></p>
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
                <div class="page-title">Create Game</div>
                <div class="card">
                    <p style="color:var(--danger); margin-bottom:12px; font-weight:700;">Insufficient Balance</p>
                    <p style="font-size:14px; color:var(--text-secondary); margin-bottom:16px;">You need {GAME_CREATION_COST} coins to create a game record entry options file config property summary fields.</p>
                    <a href="/redeem" class="btn btn-primary">Redeem Code</a>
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
        currency_info = f'<div style="margin-bottom:16px;padding:10px;background:var(--bg-input);border:1px solid var(--border);font-size:13px;color:var(--warning);font-weight:700;">Creation Cost: {GAME_CREATION_COST} coins | Balance: {user_bal:,} coins</div>'
    
    content = f'''
    <div class="page-title">{heading}</div>
    <div class="card">
        {currency_info}
        <form method="post">
            <div class="form-group"><label>Game Title</label><input name="t" value="{title_val}" placeholder="Title option configuration summary..." required maxlength="200"></div>
            <div class="form-group"><label>Thumbnail Asset URL</label><input name="i" value="{thumb_val}" placeholder="https://domain.com/image.png" maxlength="500"></div>
            <div class="form-group"><label>Game Source Document Code (HTML/CSS/JS)</label><textarea name="c" class="code-editor" rows="20">{code_val}</textarea></div>
            <div style="display:flex;gap:8px;margin-top:4px;">
                <button type="submit" class="btn btn-primary" {'disabled' if not g and get_user_currency(u) < GAME_CREATION_COST else ''}>Save Code Document</button>
                <a href="/games" class="btn btn-secondary">Cancel</a>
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
    return f'''<!DOCTYPE html><html><head><meta charset="UTF-8"><style>*{{margin:0;padding:0;box-sizing:border-box;}}body{{background:#191B1D;}}.bar{{position:fixed;top:0;left:0;right:0;background:#232527;border-bottom:1px solid #393B3D;padding:0 16px;height:40px;display:flex;align-items:center;justify-content:space-between;z-index:100; font-family:sans-serif;}}.bar-title{{font-size:14px;font-weight:700;color:#FFF;}}.bar-btn{{background:#393B3D;border:none;padding:6px 12px;border-radius:3px;color:#FFF;cursor:pointer;font-size:13px;text-decoration:none;font-weight:600;}}.bar-btn:hover{{background:#4F5153;}}</style></head><body><div class="bar"><span class="bar-title">{game.get("title","")}</span><a href="/games" class="bar-btn">← Leave</a></div><iframe srcdoc=\'{safe_code}\' sandbox="allow-same-origin allow-scripts allow-popups allow-forms allow-modals allow-fullscreen" style="width:100%;margin-top:40px;height:calc(100vh - 40px);border:none;"></iframe></body></html>'''

@app.route('/chat')
def chat():
    if 'u' not in session:
        return redirect(url_for('login'))
    content = '''
    <div class="page-title">Chat</div>
    <div class="card" style="max-width:440px;">
        <div style="color:var(--text-muted); text-align:center; padding:16px 0;">
            <i class="fas fa-comment-slash" style="font-size:24px; margin-bottom:8px; display:block;"></i>
            <span style="font-weight:700; font-size:14px;">Chat System Offline</span>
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
        if p == 'unlisted': return '<span class="badge badge-admin">Unlisted</span>'
        return '<span class="badge badge-admin">Private</span>'

    user_rows = ""
    for paste in user_pastes:
        created = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M')
        user_rows += f'''<tr>
            <td><strong>{paste.get("title") or "Untitled Document"}</strong></td>
            <td><code style="background:var(--bg-input);border:1px solid var(--border);padding:2px 4px;font-size:12px;">{paste["id"]}</code></td>
            <td style="color:var(--text-secondary); font-size:12px;">{created}</td>
            <td>{privacy_badge(paste["privacy"])}</td>
            <td style="color:var(--text-secondary);">{paste["views"]}</td>
            <td>
                <div style="display:flex; gap:8px;">
                    <a href="/paste/{paste["id"]}" style="color:var(--text-primary);text-decoration:none;font-size:13px;"><i class="fas fa-eye"></i></a>
                    <a href="/paste/{paste["id"]}/edit" style="color:var(--text-primary);text-decoration:none;font-size:13px;"><i class="fas fa-pen"></i></a>
                    <a href="/paste/{paste["id"]}/delete" style="color:var(--danger);text-decoration:none;font-size:13px;" onclick="return confirm(\'Delete selection config text?\')"><i class="fas fa-trash"></i></a>
                </div>
             </td>
        </tr>'''

    recent_rows = ""
    for paste in recent_pastes:
        created = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M')
        dn = get_display_name(paste['creator'])
        recent_rows += f'''<tr>
            <td><strong>{paste.get("title") or "Untitled Document"}</strong></td>
            <td>{dn}</td>
            <td style="color:var(--text-secondary); font-size:12px;">{created}</td>
            <td style="color:var(--text-secondary);">{paste["views"]}</td>
            <td><a href="/paste/{paste["id"]}" style="color:var(--text-primary);text-decoration:none;font-size:13px; font-weight:700;">View</a></td>
        </tr>'''

    content = f'''
    <div class="section-header">
        <div class="page-title">Pastebin</div>
        <div style="margin-bottom:16px;">
            <a href="/pastebin/create" class="btn btn-primary">New Paste Entry ({PASTE_CREATION_COST} Coins)</a>
        </div>
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Your Entries</h3>
        {"<div class=\'table-container\'><table><thead><tr><th>Title</th><th>ID</th><th>Created</th><th>Privacy</th><th>Views</th><th>Actions</th></tr></thead><tbody>" + user_rows + "</tbody></table></div>" if user_pastes else '<p style="color:var(--text-muted); font-size:13px; font-style:italic;">No logged items entry saved elements found.</p>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Shared Shared Entries</h3>
        {"<div class=\'table-container\'><table><thead><tr><th>Title</th><th>Author</th><th>Created</th><th>Views</th><th>Actions</th></tr></thead><tbody>" + recent_rows + "</tbody></table></div>" if recent_pastes else '<p style="color:var(--text-muted); font-size:13px; font-style:italic;">No log parameters parsed list available items.</p>'}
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
            <div class="page-title">New Paste Entry</div>
            <div class="card">
                <p style="color:var(--danger); font-weight:700; margin-bottom:8px;">Insufficient balance option configuration parsed parameters.</p>
                <p style="font-size:14px; color:var(--text-secondary); margin-bottom:16px;">Wallet currency tokens remaining count size: {get_user_currency(u):,} coins.</p>
                <a href="/redeem" class="btn btn-primary">Redeem Code</a>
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
    currency_info = f'<div style="margin-bottom:16px;padding:10px;background:var(--bg-input);border:1px solid var(--border);font-size:13px;color:var(--warning);font-weight:700;">Creation Cost: {PASTE_CREATION_COST} coins | Balance: {user_bal:,} coins</div>'

    content = f'''
    <div class="page-title">New Paste Entry</div>
    <div class="card">
        {currency_info}
        <form method="post">
            <div class="form-group"><label>Title (optional)</label><input name="title" placeholder="Untitled file asset options" maxlength="200"></div>
            <div class="form-group"><label>Text Body Content</label><textarea name="content" class="code-editor" placeholder="Paste body textual information context text lines here..." required></textarea></div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:16px;">
                <div class="form-group" style="margin:0;"><label>Privacy View Mode</label>
                    <select name="privacy" onchange="document.getElementById(\'pwf\').style.display=this.value===\'private\'?\'block\':\'none\'">
                        <option value="public">Public</option><option value="unlisted">Unlisted</option><option value="private">Private</option>
                    </select>
                </div>
                <div class="form-group" style="margin:0;"><label>Retention Limit</label>
                    <select name="expires">
                        <option value="never">Never</option><option value="10m">10 minutes</option><option value="1h">1 hour</option><option value="1d">1 day</option><option value="1w">1 week</option>
                    </select>
                </div>
            </div>
            <div class="form-group" id="pwf" style="display:none; margin-bottom:16px;"><label>Access Password</label><input type="password" name="password" placeholder="Password setting configuration parameter" maxlength="100"></div>
            <div style="display:flex;gap:8px;">
                <button type="submit" class="btn btn-primary" {'disabled' if user_bal < PASTE_CREATION_COST else ''}>Create Entry</button>
                <a href="/pastebin" class="btn btn-secondary">Cancel</a>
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
        return layout_page("Pastebin", '<div class="card"><p style="color:var(--text-muted); font-style:italic;">Document text resource information missing or initialization reference expired properties.</p></div>')
    if paste['privacy'] == 'private' and paste['creator'] != u:
        return layout_page("Pastebin", '<div class="card"><p style="color:var(--danger); font-weight:700;">Access Denied fields parsed restricted options setup parameters elements profile author user.</p></div>')
    if paste['creator'] != u:
        execute_query("UPDATE pastes SET views = views + 1 WHERE id = %s;", (paste_id,), commit=True)
        paste['views'] += 1

    created = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M:%S')
    expires = 'Never'
    if paste.get('expires_at', 0) and paste['expires_at'] > 0:
        expires = datetime.fromtimestamp(paste['expires_at']).strftime('%Y-%m-%d %H:%M:%S')

    owner_btns = ''
    if paste['creator'] == u:
        owner_btns = f'<a href="/paste/{paste_id}/edit" class="btn btn-secondary">Edit</a><a href="/paste/{paste_id}/delete" class="btn btn-danger" onclick="return confirm(\'Delete raw paste information catalog entry permanently field option settings data?\')">Delete</a>'

    import html as html_module
    safe_content = html_module.escape(paste.get('content', ''))

    content = f'''
    <div class="page-title">{paste.get("title") or "Untitled Entry"}</div>
    <div class="card">
        <div style="display:flex;gap:16px;font-size:12px;color:var(--text-secondary);margin-bottom:16px;padding-bottom:12px;border-bottom:1px solid var(--border);flex-wrap:wrap;">
            <span>Created: {created}</span>
            <span>Views: {paste["views"]}</span>
            <span>Retention: {expires}</span>
        </div>
        <div class="paste-content" style="background:var(--bg-input); padding:14px; border:1px solid var(--border); font-family:monospace; font-size:14px; white-space:pre-wrap; color:#FFF;">{safe_content}</div>
        <div style="display:flex;gap:8px;margin-top:16px;">
            {owner_btns}
            <a href="/paste/{paste_id}/raw" target="_blank" class="btn btn-secondary">View Raw</a>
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
    <div class="page-title">Edit Paste Entry</div>
    <div class="card">
        <form method="post">
            <div class="form-group"><label>Title Summary</label><input name="title" value="{paste.get('title') or ''}" placeholder="Untitled options log description" maxlength="200"></div>
            <div class="form-group"><label>Text Document Body</label><textarea name="content" class="code-editor" required>{paste.get('content','')}</textarea></div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:16px;">
                <div class="form-group" style="margin:0;"><label>Privacy View Mode</label>
                    <select name="privacy" onchange="document.getElementById(\'pwf\').style.display=this.value===\'private\'?\'block\':\'none\'">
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
            </div>
            <div class="form-group" id="pwf" style="display:{'block' if paste['privacy']=='private' else 'none'}; margin-bottom:16px;"><label>Access Password</label><input type="password" name="password" placeholder="Modify password setting field layout entry context properties strings" maxlength="100"></div>
            <div style="display:flex;gap:8px;">
                <button type="submit" class="btn btn-primary">Save Changes</button>
                <a href="/paste/{paste_id}" class="btn btn-secondary">Cancel</a>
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
                gid_val = request.form.get('gid')
                pos_val = request.form.get('new_pos')
                if gid_val is not None and pos_val is not None:
                    move_game_to_position(int(gid_val), int(pos_val))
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
                if username:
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
                    <input type="number" name="new_pos" value="{pos}" min="0" style="width:60px; padding:6px 10px;">
                    <button type="submit" class="btn btn-secondary">Move</button>
                </form>
             </td>
        </tr>'''

    users_rows = ""
    for u_row in all_users_list:
        name = u_row['username']
        banned, _ = is_banned(name)
        status = '<span class="status-banned">Banned</span>' if banned else '<span class="status-active">Active</span>'
        admin_status = '<span class="status-admin">Admin</span>' if u_row.get('is_admin') else '—'
        pw_status = '<span style="color:var(--warning);">Reset</span>' if u_row.get('must_reset_password') else '<span style="color:var(--success);">Set</span>'
        last_seen = format_last_online(u_row.get('last_online'))
        curr = u_row.get('currency', 0)
        users_rows += f'<tr><td><strong>@{name}</strong></td><td>{u_row.get("display_name", name)}</td><td>{status}</td><td>{admin_status}</td><td>{pw_status}</td><td style="color:var(--warning); font-weight:700;">{curr:,}</td><td style="color:var(--text-secondary);font-size:13px;">{last_seen}</td></tr>'

    promo_codes = get_all_promo_codes()
    promo_rows = ""
    for pc in promo_codes:
        uses = pc['uses']
        max_u = pc['max_uses']
        uses_str = f"{uses} / {max_u}" if max_u > 0 else f"{uses} / ∞"
        promo_rows += f'''<tr>
            <td><code style="background:var(--bg-input); border:1px solid var(--border); padding:2px 6px;">{pc['code']}</code></td>
            <td style="color:var(--warning); font-weight:700;">{pc['amount']:,}</td>
            <td style="color:var(--text-secondary);">{uses_str}</td>
            <td>
                <form method="post" style="display:inline;">
                    <input type="hidden" name="action" value="delete_promo">
                    <input type="hidden" name="delete_code" value="{pc['code']}">
                    <button type="submit" class="btn btn-danger" onclick="return confirm(\'Delete code entry parameters layout?\')">Delete</button>
                </form>
            </td>
        </tr>'''

    conn, cur = get_db_cursor()
    try:
        cur.execute("SELECT * FROM applications ORDER BY timestamp ASC;")
        all_apps = [dict(r) for r in cur.fetchall()]
    finally:
        cur.close()
        return_db(conn)

    pending_apps = [a for a in all_apps if a.get('status') == 'pending']
    processed_apps = [a for a in all_apps if a.get('status') in ['accepted', 'denied']]

    def app_card(a, show_actions=True):
        status_color = 'var(--success)' if a['status'] == 'accepted' else 'var(--danger)' if a['status'] == 'denied' else 'var(--warning)'
        ts = datetime.fromtimestamp(a['timestamp']).strftime('%Y-%m-%d %H:%M')
        actions = f'''<div class="application-actions">
            <form method="post" style="display:inline;"><input type="hidden" name="action" value="accept_application"><input type="hidden" name="app_id" value="{a["app_id"]}"><button type="submit" class="btn btn-success">Accept</button></form>
            <form method="post" style="display:inline;"><input type="hidden" name="action" value="deny_application"><input type="hidden" name="app_id" value="{a["app_id"]}"><button type="submit" class="btn btn-danger" onclick="return confirm(\'Deny option properties configuration parsed list data?\')">Deny</button></form>
        </div>''' if show_actions else ''
        return f'''<div class="application-card">
            <div class="application-header">
                <strong style="color:var(--text-primary);">@{a["username"]}</strong>
                <span style="color:{status_color};font-weight:700; text-transform:uppercase; font-size:11px;">{a["status"]}</span>
            </div>
            <p style="font-size:13px;color:var(--text-secondary);margin-bottom:4px;"><strong style="color:var(--text-muted);">About:</strong> {a["about"]}</p>
            <p style="font-size:13px;color:var(--text-secondary);"><strong style="color:var(--text-muted);">Interests:</strong> {a["interests"]}</p>
            <p style="font-size:11px;color:var(--text-muted);margin-top:8px;">Date: {ts} — ID Reference: {a["app_id"]}</p>
            {actions}
        </div>'''

    notify_html = ""
    if last_password and last_user:
        notify_html += f'<div class="card" style="border-color:var(--success);"><p style="font-size:14px; color: var(--success);">Created account catalog user: <strong>{last_user}</strong> — Temp key: <code style="background:var(--bg-input); padding:2px 6px;">{last_password}</code></p></div>'
    if dn_updated: notify_html += f'<div class="card"><p style="font-size:14px;">Profile display configurations applied updated: <strong>{dn_updated}</strong>.</p></div>'
    if admin_added: notify_html += f'<div class="card" style="border-color: var(--warning);"><p style="font-size:14px; color: var(--warning);">Privilege configuration assigned option fields elements entry catalog: <strong>{admin_added}</strong> has been granted administrator clearance parameters values keys list.</p></div>'
    if admin_removed: notify_html += f'<div class="card"><p style="font-size:14px;">Privilege parameter removed catalog user layout: <strong>{admin_removed}</strong>.</p></div>'

    ann = get_setting("ann", "")
    admin_tags = "".join([f'<span style="background:var(--bg-input); border:1px solid var(--border); padding:2px 6px; font-size:12px; margin:2px; display:inline-block;">@{a}</span>' for a in current_admins])

    content = f'''
    <div class="page-title">Admin Panel</div>
    {notify_html}
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Create Promo Code</h3>
            <form method="post"><input type="hidden" name="action" value="create_promo">
                <div class="admin-form-group"><input type="text" name="promo_code" placeholder="Code string reference" required style="text-transform:uppercase;" pattern="[A-Z0-9]{{4,20}}"></div>
                <div class="admin-form-group"><input type="number" name="promo_amount" placeholder="Tokens value sum count allocation size" required min="1"></div>
                <div class="admin-form-group"><input type="number" name="promo_max_uses" placeholder="Usage limit count options (0 = infinity field)" value="0" min="0"></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Create Code</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Add Currency</h3>
            <form method="post"><input type="hidden" name="action" value="add_currency">
                <div class="admin-form-group"><input type="text" name="currency_user" placeholder="Username" required></div>
                <div class="admin-form-group"><input type="number" name="currency_amount" placeholder="Token value properties count sum size elements allocation layout data" required min="1"></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Add Balance</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Create User Profile</h3>
            <form method="post"><input type="hidden" name="action" value="create_user">
                <div class="admin-form-group"><input type="text" name="new_username" placeholder="Username entry token properties options key string content description layout selection" required minlength="2" maxlength="50"></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Create Account</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">System Alert Banner</h3>
            <form method="post">
                <div class="admin-form-group"><input type="text" name="ann" value="{ann}" placeholder="System text alert summary content notes description element context fields properties options data reference keys logs entries catalog layout" maxlength="200"></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Update System Alert Message Summary Context Banner Description</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Change Display Name</h3>
            <form method="post"><input type="hidden" name="action" value="update_display_name">
                <div class="admin-form-group"><input type="text" name="dn_user" placeholder="Username" required></div>
                <div class="admin-form-group"><input type="text" name="new_dn" placeholder="New display name layout configuration option string context text content descriptions" required maxlength="50"></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Save Name</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Manage Admin Credentials</h3>
            <form method="post" style="margin-bottom:8px;"><input type="hidden" name="action" value="add_admin">
                <div class="admin-form-row"><input type="text" name="admin_username" placeholder="Username"><button type="submit" class="btn btn-primary">Grant</button></div>
            </form>
            <form method="post"><input type="hidden" name="action" value="remove_admin">
                <div class="admin-form-row"><input type="text" name="remove_admin_username" placeholder="Username"><button type="submit" class="btn btn-danger">Revoke</button></div>
            </form>
            {f'<div style="margin-top:12px; border-top:1px solid var(--border); padding-top:8px;">{admin_tags}</div>' if current_admins else ''}
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Suspend User Profile</h3>
            <form method="post"><input type="hidden" name="action" value="ban">
                <div class="admin-form-group"><input type="text" name="ban_user" placeholder="Username" required></div>
                <div class="admin-form-group"><input type="text" name="ban_reason" placeholder="Reason summary notes content options description parameters values log data fields context" required maxlength="200"></div>
                <div class="admin-form-row" style="margin-bottom:12px;">
                    <select name="ban_duration"><option value="hours">Hours</option><option value="days">Days</option><option value="weeks">Weeks</option><option value="permanent">Permanent</option></select>
                    <input type="number" name="ban_duration_value" placeholder="Amount" value="1" min="1">
                </div>
                <button type="submit" class="btn btn-danger" style="width:100%;">Apply Account Suspension Profile</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Lift Account Suspension</h3>
            <form method="post"><input type="hidden" name="action" value="unban">
                <div class="admin-form-group"><input type="text" name="unban_user" placeholder="Username" required></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Restore Profile Database Access Settings Options</button>
            </form>
        </div>
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Active Promo Code Codes List</h3>
        {"<div class=\'table-container\'><table><thead><tr><th>Code reference string parameters value key text options design elements catalog layout entries logs config context data</th><th>Amount</th><th>Uses</th><th>Action</th></tr></thead><tbody>" + promo_rows + "</tbody></table></div>" if promo_codes else '<p style="color:var(--text-muted); font-size:13px; font-style:italic;">No custom promo codes parsed fields entries listing.</p>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Pending Incoming Forms ({len(pending_apps)})</h3>
        {"".join([app_card(a) for a in pending_apps]) if pending_apps else '<p style="color:var(--text-muted); font-size:13px; font-style:italic;">No entry applications requests records listed elements.</p>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Processed Requests Logs Archive</h3>
        {"".join([app_card(a, show_actions=False) for a in processed_apps]) if processed_apps else '<p style="color:var(--text-muted); font-size:13px; font-style:italic;">No parsed database records archive log documentation fields context.</p>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">Registered User Profile Directory Index</h3>
        <div class="table-container"><table><thead><tr><th>Username</th><th>Display Name</th><th>Status</th><th>Clearance Level Credentials Role Permission Type Badge Status Elements Options Setup Parameters List Configurations</th><th>Password Status Options Key Context</th><th>Coins Wallet Size Sum Allocation Values Count Data Properties</th><th>Last Online Activity Date Log Time Entry Timestamp Information Elements Reference Keys Context Details Summary Logs Directory Index Fields Map Profiling Configurations Setup Parameters</th></tr></thead><tbody>{users_rows}</tbody></table></div>
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:12px;">
            Reorder Catalog Games List Layout Elements
            <span style="float:right; font-weight:400; margin-top:-4px;">
                <input type="text" id="gameSearch" placeholder="Filter games..." style="width:160px; padding:4px 8px; font-size:12px;" oninput="filterGames()">
            </span>
        </h3>
        <div class="table-container">
            <table id="gamesTable">
                <thead><tr><th>Game Title</th><th>Creator user references identifier profiles listing catalog elements parameter keys text notes maps summary logs</th><th>Order placement sequence layout configuration options parameters indexes maps context values key fields parameters setup positioning summary list rows item index entry records directory profile element files block document data data</th><th>Action</th></tr></thead>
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
