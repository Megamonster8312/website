import os
import time
import secrets
import string
import hashlib
import requests
from collections import defaultdict
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from datetime import timedelta, datetime
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
from psycopg2.extras import RealDictCursor

### --- CONFIGURATION ---
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "CHANGE_ME_TO_A_RANDOM_STRING")

if not NEON_DATABASE_URL:
    raise RuntimeError("Missing required environment variable: NEON_DATABASE_URL")

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# Simple DDoS protection
request_counts = defaultdict(list)
BLOCK_THRESHOLD = 60
BLOCK_WINDOW = 60

@app.before_request
def block_ddos():
    if request.endpoint == 'raw_paste':
        return None
    ip = request.remote_addr or '127.0.0.1'
    now = time.time()
    request_counts[ip] = [t for t in request_counts[ip] if now - t < BLOCK_WINDOW]
    if len(request_counts[ip]) >= BLOCK_THRESHOLD:
        return "Too many requests. Please slow down.", 429
    request_counts[ip].append(now)

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

GAME_CREATION_COST = 240
PASTE_CREATION_COST = 240

# Cache for shop frames
SHOP_CACHE = {"data": None, "time": 0}
SHOP_CACHE_DURATION = 30  # seconds

# ----------------------------------------------------------------
# DATABASE HELPERS
# ----------------------------------------------------------------
def get_db():
    return psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def generate_random_password(length=8):
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(length))

def get_user_currency(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT currency FROM users WHERE username = %s;", (username,))
        row = cur.fetchone()
        return row['currency'] if row else 0
    finally:
        cur.close(); conn.close()

def add_currency(username, amount):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("UPDATE users SET currency = currency + %s WHERE username = %s;", (amount, username))
        conn.commit()
    finally:
        cur.close(); conn.close()

def spend_currency(username, amount):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("UPDATE users SET currency = currency - %s WHERE username = %s AND currency >= %s;",
                    (amount, username, amount))
        conn.commit()
        return cur.rowcount > 0
    finally:
        cur.close(); conn.close()

def create_promo_code(code, amount, max_uses=0, created_by=""):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("INSERT INTO promo_codes (code, amount, max_uses, uses, created_by, created_at) VALUES (%s,%s,%s,0,%s,%s);",
                    (code.upper(), amount, max_uses, created_by, time.time()))
        conn.commit()
        return True
    except:
        return False
    finally:
        cur.close(); conn.close()

def redeem_promo_code(username, code):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM promo_codes WHERE code = %s;", (code.upper(),))
        promo = cur.fetchone()
        if not promo:
            return False, "Invalid promo code."
        if promo['max_uses'] > 0 and promo['uses'] >= promo['max_uses']:
            return False, "This code has reached its maximum uses."
        cur.execute("SELECT 1 FROM promo_redemptions WHERE username = %s AND code = %s;", (username, code.upper()))
        if cur.fetchone():
            return False, "You have already redeemed this code."
        cur.execute("UPDATE promo_codes SET uses = uses + 1 WHERE code = %s;", (code.upper(),))
        cur.execute("INSERT INTO promo_redemptions (username, code, redeemed_at) VALUES (%s,%s,%s);",
                    (username, code.upper(), time.time()))
        cur.execute("UPDATE users SET currency = currency + %s WHERE username = %s;", (promo['amount'], username))
        conn.commit()
        return True, promo['amount']
    finally:
        cur.close(); conn.close()

def get_all_promo_codes():
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM promo_codes ORDER BY created_at DESC;")
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()

def delete_promo_code(code):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("DELETE FROM promo_codes WHERE code = %s;", (code.upper(),))
        conn.commit()
    finally:
        cur.close(); conn.close()

# --- Frame functions (with auto-own fix) ---
def create_frame(creator, name, html_code, price):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO frames (creator, name, html_code, price, listed, created_at) VALUES (%s,%s,%s,%s,TRUE,%s) RETURNING id;",
            (creator, name, html_code, price, time.time())
        )
        frame_id = cur.fetchone()['id']
        # Auto-own the frame for the creator
        cur.execute("INSERT INTO user_frames (username, frame_id) VALUES (%s,%s);", (creator, frame_id))
        conn.commit()
        return frame_id
    finally:
        cur.close(); conn.close()

def get_frame(frame_id):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM frames WHERE id = %s;", (frame_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        cur.close(); conn.close()

def get_shop_frames():
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM frames WHERE listed = TRUE ORDER BY created_at DESC;")
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()

# --- Fixed buy_frame with transaction ---
def buy_frame(buyer, frame_id):
    conn = get_db()
    conn.autocommit = False
    cur = conn.cursor()
    try:
        cur.execute("SELECT price, creator FROM frames WHERE id = %s AND listed = TRUE;", (frame_id,))
        frame = cur.fetchone()
        if not frame:
            conn.rollback()
            return False

        price = frame['price']

        cur.execute("SELECT 1 FROM user_frames WHERE username = %s AND frame_id = %s;", (buyer, frame_id))
        if cur.fetchone():
            conn.rollback()
            return False

        cur.execute("SELECT currency FROM users WHERE username = %s FOR UPDATE;", (buyer,))
        buyer_data = cur.fetchone()
        if not buyer_data or buyer_data['currency'] < price:
            conn.rollback()
            return False

        cur.execute("UPDATE users SET currency = currency - %s WHERE username = %s;", (price, buyer))
        cur.execute("INSERT INTO user_frames (username, frame_id) VALUES (%s,%s);", (buyer, frame_id))
        cur.execute("UPDATE users SET currency = currency + %s WHERE username = %s;", (price, frame['creator']))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        return False
    finally:
        cur.close()
        conn.close()

def equip_frame(username, frame_id):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM user_frames WHERE username = %s AND frame_id = %s;", (username, frame_id))
        if not cur.fetchone():
            return False
        cur.execute("UPDATE users SET equipped_frame = %s WHERE username = %s;", (frame_id, username))
        conn.commit()
        return True
    finally:
        cur.close(); conn.close()

def unequip_frame(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("UPDATE users SET equipped_frame = NULL WHERE username = %s;", (username,))
        conn.commit()
    finally:
        cur.close(); conn.close()

def get_equipped_frame(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT equipped_frame FROM users WHERE username = %s;", (username,))
        user_row = cur.fetchone()
        if not user_row or not user_row['equipped_frame']:
            return None
        frame_id = user_row['equipped_frame']
        cur.execute("SELECT * FROM frames WHERE id = %s;", (frame_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        cur.close(); conn.close()

def get_user_frames(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT f.* FROM frames f JOIN user_frames uf ON f.id = uf.frame_id WHERE uf.username = %s ORDER BY f.created_at DESC;", (username,))
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()

# Other helpers (unchanged)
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

def get_user(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM users WHERE username = %s;", (username,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        cur.close(); conn.close()

def get_all_users():
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM users;")
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()

def get_all_games(limit=None, offset=0):
    conn = get_db(); cur = conn.cursor()
    try:
        if limit is not None:
            cur.execute("SELECT * FROM games ORDER BY position ASC LIMIT %s OFFSET %s;", (limit, offset))
        else:
            cur.execute("SELECT * FROM games ORDER BY position ASC;")
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()

def get_game(gid):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM games WHERE id = %s;", (gid,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        cur.close(); conn.close()

def get_setting(key, default=""):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT value FROM settings WHERE key = %s;", (key,))
        row = cur.fetchone()
        return row['value'] if row else default
    finally:
        cur.close(); conn.close()

def set_setting(key, value):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("INSERT INTO settings (key, value) VALUES (%s,%s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;",
                    (key, value))
        conn.commit()
    finally:
        cur.close(); conn.close()

def is_admin(username):
    user = get_user(username)
    return bool(user and user.get('is_admin', False))

def get_display_name(username):
    user = get_user(username)
    return user.get('display_name', username) if user else username

def count_pending_applications():
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) as cnt FROM applications WHERE status = 'pending';")
        row = cur.fetchone()
        return row['cnt'] if row else 0
    finally:
        cur.close(); conn.close()

def is_banned(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM bans WHERE username = %s;", (username,))
        row = cur.fetchone()
        if not row:
            return False, None
        ban_info = dict(row)
        if ban_info.get('permanent', False):
            return True, ban_info
        expiry = ban_info.get('expires', 0)
        if expiry and expiry > 0 and time.time() > expiry:
            cur.execute("DELETE FROM bans WHERE username = %s;", (username,))
            conn.commit()
            return False, None
        return True, ban_info
    finally:
        cur.close(); conn.close()

def update_last_online(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("UPDATE users SET last_online = %s WHERE username = %s;", (time.time(), username))
        conn.commit()
    finally:
        cur.close(); conn.close()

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
    conn = get_db(); cur = conn.cursor()
    try:
        if new_pos > old_pos:
            cur.execute("UPDATE games SET position = position - 1 WHERE position > %s AND position <= %s;", (old_pos, new_pos))
        else:
            cur.execute("UPDATE games SET position = position + 1 WHERE position >= %s AND position < %s;", (new_pos, old_pos))
        cur.execute("UPDATE games SET position = %s WHERE id = %s;", (new_pos, gid))
        conn.commit()
    finally:
        cur.close(); conn.close()

def create_paste(creator, title, content, privacy, expires_at=0, password=None):
    paste_id = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
    if password:
        password = hash_password(password)
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("INSERT INTO pastes (id, creator, title, content, created_at, expires_at, privacy, password, views) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0);",
                    (paste_id, creator, title, content, time.time(), expires_at, privacy, password))
        conn.commit()
    finally:
        cur.close(); conn.close()
    return paste_id

def get_paste(paste_id):
    conn = get_db(); cur = conn.cursor()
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
        cur.close(); conn.close()

def update_paste(paste_id, title, content, privacy, expires_at=0, password=None):
    conn = get_db(); cur = conn.cursor()
    try:
        if password is not None:
            cur.execute("UPDATE pastes SET title=%s, content=%s, privacy=%s, expires_at=%s, password=%s WHERE id=%s;",
                        (title, content, privacy, expires_at, hash_password(password) if password else None, paste_id))
        else:
            cur.execute("UPDATE pastes SET title=%s, content=%s, privacy=%s, expires_at=%s WHERE id=%s;",
                        (title, content, privacy, expires_at, paste_id))
        conn.commit()
    finally:
        cur.close(); conn.close()

def delete_paste(paste_id):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("DELETE FROM pastes WHERE id = %s;", (paste_id,))
        conn.commit()
    finally:
        cur.close(); conn.close()

def get_user_pastes(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM pastes WHERE creator = %s ORDER BY created_at DESC;", (username,))
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()

def get_recent_pastes(limit=20):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM pastes WHERE privacy IN ('public','unlisted') AND (expires_at = 0 OR expires_at > %s) ORDER BY created_at DESC LIMIT %s;",
                    (int(time.time()), limit))
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()

# ----------------------------------------------------------------
# CSS (same as before – huge block)
# ----------------------------------------------------------------
CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap');
:root {
    --bg-primary: #111111;
    --bg-secondary: #1a1a1a;
    --bg-card: #1e1e1e;
    --bg-card-hover: #242424;
    --bg-input: #161616;
    --border: #2a2a2a;
    --border-hover: #3a3a3a;
    --accent: #e0e0e0;
    --accent-dim: #888888;
    --text-primary: #f0f0f0;
    --text-secondary: #888888;
    --text-muted: #555555;
    --danger: #e05555;
    --danger-dim: #c04444;
    --success: #55b055;
    --warning: #c09040;
    --sidebar-width: 240px;
    --header-height: 60px;
    --radius: 8px;
    --radius-lg: 12px;
    --transition: all 0.2s ease;
    --shadow: 0 2px 8px rgba(0,0,0,0.4);
    --shadow-lg: 0 8px 24px rgba(0,0,0,0.5);
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    background: var(--bg-primary);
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
    background-image: url("data:image/svg+xml,%3Csvg viewBox='0 0 200 200' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='0.03'/%3E%3C/svg%3E");
    pointer-events: none;
    z-index: 0;
    opacity: 0.4;
}
.header {
    background: #0d0d0d;
    border-bottom: 1px solid var(--border);
    padding: 0 24px;
    height: var(--header-height);
    display: flex;
    align-items: center;
    justify-content: space-between;
    position: sticky;
    top: 0;
    z-index: 100;
    animation: slideDown 0.3s ease;
}
@keyframes slideDown {
    from { transform: translateY(-100%); opacity: 0; }
    to { transform: translateY(0); opacity: 1; }
}
.logo { display: flex; align-items: center; gap: 8px; }
.logo-dot { width: 7px; height: 7px; background: var(--text-primary); border-radius: 50%; animation: pulse 2.5s ease infinite; }
.logo-dot-2 { width: 5px; height: 5px; background: var(--text-muted); border-radius: 50%; animation: pulse 2.5s ease infinite 0.4s; }
.logo-dot-3 { width: 3px; height: 3px; background: var(--border-hover); border-radius: 50%; animation: pulse 2.5s ease infinite 0.8s; }
@keyframes pulse {
    0%, 100% { opacity: 1; transform: scale(1); }
    50% { opacity: 0.3; transform: scale(0.7); }
}
.user-info {
    display: flex;
    align-items: center;
    gap: 10px;
    cursor: pointer;
    padding: 6px 12px;
    border-radius: var(--radius);
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    transition: var(--transition);
}
.user-info:hover {
    background: var(--bg-card);
    border-color: var(--border-hover);
    transform: translateY(-1px);
    box-shadow: var(--shadow);
}
.user-avatar { width: 28px; height: 28px; border-radius: 50%; object-fit: cover; border: 1px solid var(--border-hover); }
.username { font-size: 13px; font-weight: 500; color: var(--text-primary); }
.currency-badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 4px 10px;
    background: rgba(192, 144, 64, 0.15);
    border: 1px solid rgba(192, 144, 64, 0.3);
    border-radius: var(--radius);
    font-size: 12px;
    font-weight: 600;
    color: var(--warning);
    margin-right: 10px;
}
.announcement {
    background: #0d0d0d;
    color: var(--text-secondary);
    text-align: center;
    padding: 8px;
    font-size: 12px;
    border-bottom: 1px solid var(--border);
    letter-spacing: 0.3px;
}
.announcement i { margin-right: 6px; color: var(--text-muted); }
.layout { display: flex; flex: 1; overflow: hidden; position: relative; z-index: 1; }
.sidebar {
    width: var(--sidebar-width);
    background: #0d0d0d;
    border-right: 1px solid var(--border);
    padding: 20px 12px;
    overflow-y: auto;
    height: calc(100vh - var(--header-height));
    position: sticky;
    top: var(--header-height);
    animation: slideRight 0.3s ease;
}
@keyframes slideRight {
    from { transform: translateX(-20px); opacity: 0; }
    to { transform: translateX(0); opacity: 1; }
}
.nav-section {
    font-size: 10px;
    font-weight: 700;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 1.5px;
    padding: 0 10px;
    margin: 16px 0 6px 0;
}
.nav-section:first-child { margin-top: 0; }
.nav-item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 9px 10px;
    color: var(--text-secondary);
    text-decoration: none;
    font-size: 13px;
    font-weight: 500;
    border-radius: var(--radius);
    margin-bottom: 2px;
    transition: var(--transition);
    position: relative;
}
.nav-item i { width: 16px; font-size: 13px; text-align: center; transition: var(--transition); }
.nav-item:hover { background: var(--bg-secondary); color: var(--text-primary); }
.nav-item.active {
    background: var(--bg-secondary);
    color: var(--text-primary);
    border-left: 2px solid var(--text-primary);
}
.pending-dot {
    position: absolute;
    top: 10px;
    right: 10px;
    width: 6px;
    height: 6px;
    background: var(--danger);
    border-radius: 50%;
    animation: blink 1.5s ease infinite;
}
@keyframes blink { 0%, 100% { opacity: 1; } 50% { opacity: 0.2; } }
.divider { height: 1px; background: var(--border); margin: 16px 0; }
.logout-item { color: var(--danger); }
.logout-item:hover { background: rgba(224,85,85,0.08); color: var(--danger); }
.main-content {
    flex: 1;
    overflow-y: auto;
    padding: 28px 32px 80px 32px;
    background: var(--bg-primary);
    animation: fadeIn 0.3s ease;
}
@keyframes fadeIn {
    from { opacity: 0; transform: translateY(8px); }
    to { opacity: 1; transform: translateY(0); }
}
.card {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    padding: 24px;
    margin-bottom: 20px;
    transition: var(--transition);
    box-shadow: var(--shadow);
    animation: cardIn 0.3s ease both;
}
@keyframes cardIn {
    from { opacity: 0; transform: translateY(12px) scale(0.99); }
    to { opacity: 1; transform: translateY(0) scale(1); }
}
.card:hover { border-color: var(--border-hover); background: var(--bg-card-hover); box-shadow: var(--shadow-lg); }
.page-title {
    font-size: 20px;
    font-weight: 700;
    color: var(--text-primary);
    margin-bottom: 20px;
    display: flex;
    align-items: center;
    gap: 10px;
    letter-spacing: -0.3px;
}
.page-title i { color: var(--accent-dim); font-size: 18px; }
.welcome-card { text-align: center; max-width: 560px; margin: 40px auto; padding: 48px 40px; }
.welcome-icon {
    font-size: 48px;
    color: var(--accent-dim);
    margin-bottom: 20px;
    display: inline-block;
    animation: float 4s ease-in-out infinite;
}
@keyframes float { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-8px); } }
.welcome-title { font-size: 26px; font-weight: 700; color: var(--text-primary); margin-bottom: 10px; letter-spacing: -0.5px; }
.welcome-text { color: var(--text-secondary); font-size: 14px; line-height: 1.7; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 16px; margin-top: 16px; }
.game-card {
    cursor: pointer;
    overflow: hidden;
    padding: 0;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    transition: var(--transition);
}
.game-card:hover { border-color: var(--border-hover); transform: translateY(-3px); box-shadow: var(--shadow-lg); background: var(--bg-card-hover); }
.media-preview { width: 100%; height: 148px; object-fit: cover; background: var(--bg-secondary); transition: var(--transition); }
.media-title { font-size: 14px; font-weight: 600; margin: 12px 14px 4px 14px; color: var(--text-primary); }
.media-creator { font-size: 12px; color: var(--text-secondary); display: flex; align-items: center; gap: 5px; padding: 0 14px 14px 14px; }
.manage-link { display: inline-block; margin: 4px 14px 12px 14px; font-size: 12px; color: var(--text-secondary); text-decoration: none; font-weight: 500; transition: var(--transition); }
.manage-link:hover { color: var(--text-primary); }
.form-group { margin-bottom: 16px; }
label { display: block; margin-bottom: 5px; font-size: 12px; font-weight: 600; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 0.5px; }
input, textarea, select {
    width: 100%;
    padding: 10px 14px;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    font-size: 13px;
    color: var(--text-primary);
    transition: var(--transition);
    font-family: inherit;
    outline: none;
}
input:focus, textarea:focus, select:focus {
    border-color: var(--border-hover);
    background: var(--bg-secondary);
    box-shadow: 0 0 0 3px rgba(255,255,255,0.04);
}
textarea { resize: vertical; min-height: 90px; }
select option { background: var(--bg-secondary); }
.btn {
    padding: 9px 18px;
    border: 1px solid transparent;
    border-radius: var(--radius);
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    transition: var(--transition);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    text-decoration: none;
    font-family: inherit;
    letter-spacing: 0.2px;
}
.btn-primary { background: var(--text-primary); color: var(--bg-primary); border-color: var(--text-primary); }
.btn-primary:hover { background: #cccccc; border-color: #cccccc; transform: translateY(-1px); box-shadow: 0 4px 12px rgba(255,255,255,0.1); }
.btn-danger { background: transparent; color: var(--danger); border-color: var(--danger); }
.btn-danger:hover { background: var(--danger); color: white; transform: translateY(-1px); }
.btn-secondary { background: transparent; color: var(--text-secondary); border-color: var(--border); }
.btn-secondary:hover { background: var(--bg-secondary); color: var(--text-primary); border-color: var(--border-hover); transform: translateY(-1px); }
.btn-success { background: transparent; color: var(--success); border-color: var(--success); }
.btn-success:hover { background: var(--success); color: white; transform: translateY(-1px); }
.btn-ghost { background: transparent; color: var(--text-muted); border-color: transparent; font-size: 12px; padding: 6px 10px; }
.btn-ghost:hover { color: var(--text-secondary); background: var(--bg-secondary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; pointer-events: none; }
.search-bar { position: relative; flex: 1; max-width: 280px; }
.search-bar i {
    position: absolute;
    left: 12px;
    top: 50%;
    transform: translateY(-50%);
    color: var(--text-muted);
    font-size: 12px;
    pointer-events: none;
}
.search-bar input { padding-left: 34px; height: 38px; }
.search-count { font-size: 12px; color: var(--text-muted); margin-top: 10px; min-height: 18px; }
.table-container { overflow-x: auto; margin-top: 12px; }
table { width: 100%; border-collapse: collapse; }
th { text-align: left; padding: 10px 14px; border-bottom: 1px solid var(--border); font-weight: 600; color: var(--text-muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; }
td { padding: 12px 14px; border-bottom: 1px solid var(--border); color: var(--text-primary); font-size: 13px; }
tr:last-child td { border-bottom: none; }
tr:hover td { background: rgba(255,255,255,0.02); }
.status-banned { color: var(--danger); font-weight: 600; }
.status-active { color: var(--success); font-weight: 600; }
.status-admin { color: var(--accent-dim); font-weight: 600; }
.badge { display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; }
.badge-admin { background: rgba(255,255,255,0.06); color: var(--text-secondary); border: 1px solid var(--border); }
.badge-danger { background: rgba(224,85,85,0.1); color: var(--danger); border: 1px solid rgba(224,85,85,0.2); }
.badge-success { background: rgba(85,176,85,0.1); color: var(--success); border: 1px solid rgba(85,176,85,0.2); }
.badge-warning { background: rgba(192,144,64,0.1); color: var(--warning); border: 1px solid rgba(192,144,64,0.2); }
.ban-notice { max-width: 480px; margin: 80px auto; padding: 40px; background: var(--bg-card); border: 1px solid var(--border); border-radius: var(--radius-lg); text-align: center; box-shadow: var(--shadow-lg); }
.ban-notice i { font-size: 48px; margin-bottom: 16px; color: var(--danger); }
.ban-notice h1 { font-size: 24px; margin-bottom: 16px; color: var(--danger); }
.ban-notice p { color: var(--text-secondary); line-height: 1.7; margin-bottom: 6px; font-size: 13px; }
.ban-notice hr { border: none; border-top: 1px solid var(--border); margin: 20px 0; }
.application-card { background: var(--bg-secondary); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px; margin-bottom: 12px; animation: cardIn 0.3s ease both; }
.application-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; padding-bottom: 10px; border-bottom: 1px solid var(--border); }
.application-actions { display: flex; gap: 10px; margin-top: 12px; }
.profile-header { display: flex; gap: 28px; align-items: flex-start; flex-wrap: wrap; margin-bottom: 0; }
.profile-avatar-wrap { position: relative; flex-shrink: 0; }
.profile-avatar { width: 96px; height: 96px; border-radius: 50%; object-fit: cover; border: 2px solid var(--border-hover); transition: var(--transition); display: block; }
.profile-avatar:hover { border-color: var(--accent-dim); }
.online-indicator { position: absolute; bottom: 4px; right: 4px; width: 12px; height: 12px; border-radius: 50%; border: 2px solid var(--bg-card); }
.online-indicator.online { background: var(--success); }
.online-indicator.offline { background: var(--text-muted); }
.profile-info { flex: 1; min-width: 200px; }
.profile-name { font-size: 22px; font-weight: 700; color: var(--text-primary); margin-bottom: 4px; letter-spacing: -0.3px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.profile-handle { font-size: 13px; color: var(--text-secondary); margin-bottom: 2px; display: flex; align-items: center; gap: 6px; }
.profile-meta { display: flex; gap: 16px; margin-top: 10px; flex-wrap: wrap; }
.profile-meta-item { font-size: 12px; color: var(--text-muted); display: flex; align-items: center; gap: 5px; }
.about-section { margin-top: 20px; padding-top: 20px; border-top: 1px solid var(--border); }
.about-text { font-size: 14px; color: var(--text-secondary); line-height: 1.7; white-space: pre-wrap; }
.about-empty { font-size: 13px; color: var(--text-muted); font-style: italic; }
.about-edit-form { margin-top: 12px; }
.about-edit-form textarea { min-height: 80px; font-size: 13px; }
.admin-form-group { margin-bottom: 12px; }
.admin-form-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: flex-end; }
.admin-form-row input, .admin-form-row select { flex: 1; min-width: 120px; }
.section-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; flex-wrap: wrap; gap: 12px; }
.paste-content { font-family: 'Courier New', Courier, monospace; font-size: 13px; white-space: pre-wrap; word-break: break-word; line-height: 1.6; color: var(--text-secondary); background: var(--bg-input); padding: 16px; border-radius: var(--radius); border: 1px solid var(--border); margin-top: 12px; }
.code-editor { font-family: 'Courier New', Courier, monospace; width: 100%; height: 400px; padding: 14px; background: var(--bg-input); border: 1px solid var(--border); border-radius: var(--radius); resize: vertical; color: var(--text-primary); font-size: 13px; }
.empty-state { text-align: center; padding: 48px 24px; color: var(--text-secondary); }
.empty-state i { font-size: 40px; color: var(--text-muted); margin-bottom: 12px; display: block; }
.empty-state h3 { font-size: 16px; font-weight: 600; color: var(--text-secondary); margin-bottom: 6px; }
.empty-state p { font-size: 13px; color: var(--text-muted); }
.load-more { display: flex; justify-content: center; margin-top: 20px; }
.spinner {
    width: 20px; height: 20px;
    border: 2px solid var(--border);
    border-top-color: var(--text-secondary);
    border-radius: 50%;
    animation: spin 0.6s linear infinite;
    display: inline-block;
}
@keyframes spin { to { transform: rotate(360deg); } }
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: #2a2a2a; border-radius: 10px; }
::-webkit-scrollbar-thumb:hover { background: #3a3a3a; }
@media (max-width: 768px) {
    :root { --sidebar-width: 56px; --header-height: 56px; }
    .sidebar { padding: 16px 8px; }
    .nav-section { display: none; }
    .nav-item { padding: 10px; justify-content: center; }
    .nav-item i { width: auto; font-size: 16px; }
    .nav-item span { display: none; }
    .main-content { padding: 20px 16px 80px 16px; }
    .card { padding: 18px; }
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


# ----------------------------------------------------------------
# MIDDLEWARE
# ----------------------------------------------------------------
@app.before_request
def security_check():
    u = session.get('u')
    public_routes = [
        'login', 'api_status', 'static', 'logout', 'banned_page',
        'reset_password', 'api_messages', 'apply', 'application_status',
        'api_games', 'api_users', 'raw_paste',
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

    conn = get_db(); cur = conn.cursor()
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
    finally:
        cur.close(); conn.close()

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
        <div style="display:flex;align-items:center;gap:12px;">
            {currency_html}
            <div class="user-info" onclick="location.href='/profile/{u}'">
                <img src="{pfp}" class="user-avatar" onerror="this.src='{DEFAULT_PROFILE_PIC}'">
                <span class="username">{display_name}</span>
                <i class="fas fa-chevron-down" style="font-size:10px; color:var(--text-muted);"></i>
            </div>
        </div>
    </div>'''

    ann_html = f'<div class="announcement"><i class="fas fa-circle" style="font-size:6px;"></i> {ann}</div>' if ann else ''

    tabs = [("/", "Dashboard", "fa-home"), ("/games", "Games", "fa-gamepad"),
            ("/pastebin", "Pastebin", "fa-paste"), ("/shop", "Shop", "fa-store"),
            ("/redeem", "Redeem", "fa-ticket"),
            ("/chat", "Chat", "fa-comments"),
            ("/users", "Users", "fa-users"), ("/create", "Create", "fa-plus")]
    if is_user_admin:
        tabs.insert(2, ("/admin", "Admin", "fa-crown"))

    nav_items = []
    for url, name, icon in tabs:
        active_class = "active" if active == name else ""
        dot = '<span class="pending-dot"></span>' if name == "Admin" and pending_count > 0 else ''
        nav_items.append(f'<a href="{url}" class="nav-item {active_class}"><i class="fas {icon}"></i><span>{name}</span>{dot}</a>')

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


# ----------------------------------------------------------------
# ALL ROUTES (complete)
# ----------------------------------------------------------------

@app.route('/')
def home():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    display_name = get_display_name(u)
    currency = get_user_currency(u)
    content = f'''
    <div class="welcome-card card">
        <div class="welcome-icon"><i class="fas fa-terminal"></i></div>
        <div class="welcome-title">Hey, {display_name}.</div>
        <p class="welcome-text">Welcome back to your dashboard. Explore games, drop pastes, and connect with the network.</p>
        <div style="margin-top:20px;padding:12px;background:rgba(192,144,64,0.1);border-radius:var(--radius);display:inline-block;">
            <span style="color:var(--warning);font-size:14px;font-weight:600;"><i class="fas fa-coins"></i> Balance: {currency:,} coins</span>
        </div>
    </div>'''
    return layout_page("Dashboard", content)


# SHOP ROUTES (with caching and fixes)
@app.route('/shop')
def shop():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']

    global SHOP_CACHE
    now = time.time()
    if SHOP_CACHE["data"] is not None and now - SHOP_CACHE["time"] < SHOP_CACHE_DURATION:
        frames = SHOP_CACHE["data"]
    else:
        frames = get_shop_frames()
        SHOP_CACHE["data"] = frames
        SHOP_CACHE["time"] = now

    currency = get_user_currency(u)

    frame_cards = ""
    for f in frames:
        owned = False
        conn = get_db(); cur = conn.cursor()
        try:
            cur.execute("SELECT 1 FROM user_frames WHERE username = %s AND frame_id = %s;", (u, f['id']))
            owned = cur.fetchone() is not None
        finally:
            cur.close(); conn.close()

        buy_btn = ""
        if not owned and f['creator'] != u:
            can_buy = currency >= f['price']
            buy_btn = f'''
            <form method="post" action="/shop/buy/{f['id']}" style="margin-top:8px;">
                <button type="submit" class="btn btn-primary" {'disabled' if not can_buy else ''}>
                    Buy for {f['price']:,} <i class="fas fa-coins"></i>
                </button>
            </form>'''
        elif owned:
            buy_btn = '<span class="badge badge-success" style="margin-top:8px;">Owned</span>'

        frame_cards += f'''
        <div class="game-card" style="cursor:default;">
            <div style="height:100px;display:flex;align-items:center;justify-content:center;background:var(--bg-secondary);">
                <iframe srcdoc="{f['html_code'].replace('{avatar_url}', DEFAULT_PROFILE_PIC).replace('"', '&quot;')}" 
                        style="width:100%;height:100%;border:none;pointer-events:none;" sandbox="allow-same-origin"></iframe>
            </div>
            <div class="media-title">{f['name']}</div>
            <div class="media-creator">by {get_display_name(f['creator'])}</div>
            <div style="padding:0 14px 12px;">
                <span style="color:var(--warning);font-weight:600;">{f['price']:,} <i class="fas fa-coins"></i></span>
                {buy_btn}
            </div>
        </div>'''

    content = f'''
    <div class="section-header">
        <div class="page-title"><i class="fas fa-store"></i> Shop</div>
        <div style="display:flex;gap:10px;">
            <a href="/shop/my" class="btn btn-secondary"><i class="fas fa-box"></i> My Frames</a>
            <a href="/shop/create" class="btn btn-primary"><i class="fas fa-plus"></i> Create Frame</a>
        </div>
    </div>
    <div class="grid">
        {frame_cards}
    </div>
    {'' if frames else '<div class="empty-state"><i class="fas fa-store-slash"></i><h3>No frames listed</h3><p>Be the first to create one!</p></div>'}
    '''
    return layout_page("Shop", content)


@app.route('/shop/create', methods=['GET', 'POST'])
def create_frame_route():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        html_code = request.form.get('html_code', '').strip()
        price = int(request.form.get('price', 0))

        if not name or not html_code or price < 1:
            return layout_page("Shop", '<div class="card"><div class="empty-state"><i class="fas fa-exclamation-triangle"></i><h3>Invalid input</h3><p>All fields are required and price must be positive.</p></div></div>')

        create_frame(u, name, html_code, price)
        # Invalidate shop cache
        global SHOP_CACHE
        SHOP_CACHE["time"] = 0
        return redirect(url_for('shop'))

    content = '''
    <div class="page-title"><i class="fas fa-plus"></i> Create Frame</div>
    <div class="card">
        <form method="post">
            <div class="form-group"><label>Frame Name</label><input name="name" placeholder="e.g. Golden Ring" required></div>
            <div class="form-group"><label>HTML Code</label>
                <textarea name="html_code" class="code-editor" placeholder="Use {avatar_url} to place the avatar image." required></textarea>
                <p style="font-size:11px;color:var(--text-muted);margin-top:4px;">Example: <code>&lt;div style="border:3px solid gold;padding:5px;display:inline-block;"&gt;&lt;img src="{avatar_url}" width="96"&gt;&lt;/div&gt;</code></p>
            </div>
            <div class="form-group"><label>Price (coins)</label><input type="number" name="price" placeholder="100" min="1" required></div>
            <button type="submit" class="btn btn-primary">List for Sale</button>
            <a href="/shop" class="btn btn-secondary">Cancel</a>
        </form>
    </div>'''
    return layout_page("Shop", content)


@app.route('/shop/buy/<int:frame_id>', methods=['POST'])
def buy_frame_route(frame_id):
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    buy_frame(u, frame_id)
    return redirect(url_for('shop'))


@app.route('/shop/my')
def my_frames():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    frames = get_user_frames(u)
    equipped = get_equipped_frame(u)
    equipped_id = equipped['id'] if equipped else None

    rows = ""
    for f in frames:
        is_equipped = f['id'] == equipped_id
        action = ""
        if is_equipped:
            action = '<span class="badge badge-success">Equipped</span> <a href="/shop/unequip" class="btn btn-ghost">Remove</a>'
        else:
            action = f'<a href="/shop/equip/{f["id"]}" class="btn btn-primary">Equip</a>'

        rows += f'''
        <tr>
            <td>{f['name']}</td>
            <td>{f['price']:,}</td>
            <td>{action}</td>
        </tr>'''

    content = f'''
    <div class="section-header">
        <div class="page-title"><i class="fas fa-box"></i> My Frames</div>
        <a href="/shop" class="btn btn-secondary"><i class="fas fa-store"></i> Back to Shop</a>
    </div>
    <div class="card">
        {f'<div class="table-container"><table><thead><tr><th>Name</th><th>Price</th><th>Action</th></tr></thead><tbody>{rows}</tbody></table></div>' if frames else '<div class="empty-state"><i class="fas fa-box-open"></i><h3>No frames owned</h3><p>Visit the shop to buy some!</p></div>'}
    </div>'''
    return layout_page("Shop", content)


@app.route('/shop/equip/<int:frame_id>')
def equip_frame_route(frame_id):
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    equip_frame(u, frame_id)
    return redirect(url_for('my_frames'))


@app.route('/shop/unequip')
def unequip_frame_route():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    unequip_frame(u)
    return redirect(url_for('my_frames'))


# REDEEM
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
        msg_html = f'<div style="padding:10px;margin-bottom:16px;background:rgba({ "85,176,85" if msg_type == "success" else "224,85,85" },0.1);border:1px solid {color};border-radius:var(--radius);color:{color};font-size:13px;">{message}</div>'

    content = f'''
    <div class="page-title"><i class="fas fa-ticket"></i> Redeem Code</div>
    <div class="card" style="max-width:500px;">
        <div style="text-align:center;margin-bottom:20px;">
            <div style="font-size:32px;color:var(--warning);margin-bottom:8px;"><i class="fas fa-coins"></i></div>
            <div style="font-size:18px;font-weight:700;color:var(--text-primary);">Current Balance</div>
            <div style="font-size:28px;font-weight:800;color:var(--warning);margin-top:4px;">{currency:,} coins</div>
        </div>
        {msg_html}
        <form method="post">
            <div class="form-group">
                <label>Promo Code</label>
                <input type="text" name="code" placeholder="Enter code..." required autofocus style="text-transform:uppercase;text-align:center;font-size:16px;letter-spacing:2px;">
            </div>
            <button type="submit" class="btn btn-primary" style="width:100%;">Redeem</button>
        </form>
    </div>'''
    return layout_page("Redeem", content)


# GAMES
@app.route('/games')
def games():
    if 'u' not in session:
        return redirect(url_for('login'))
    DEFAULT_THUMB = DEFAULT_GAME_THUMB
    DEFAULT_PFP = DEFAULT_PROFILE_PIC
    content = f'''
    <div class="section-header">
        <div class="page-title"><i class="fas fa-gamepad"></i> Games</div>
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <div class="search-bar">
                <i class="fas fa-search"></i>
                <input type="text" id="game-search" placeholder="Search games..." autocomplete="off">
            </div>
            <a href="/create" class="btn btn-primary"><i class="fas fa-plus"></i> Create ({GAME_CREATION_COST} <i class="fas fa-coins"></i>)</a>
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
    const DEFAULT_PFP = '{DEFAULT_PFP}';
    const LIMIT = 5;
    let offset = 0;
    let total = 0;
    let query = '';
    let loading = false;

    function escHtml(s) {{
        return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
    }}

    function buildCard(g) {{
        const editLinks = g.can_edit ? `
            <div style="padding:0 14px 12px;">
                <a href="/edit/${{g.id}}" class="manage-link" onclick="event.stopPropagation()">
                    <i class="fas fa-pen"></i> Edit
                </a>
                <a href="/delete_game/${{g.id}}" class="manage-link"
                   onclick="event.stopPropagation();return confirm('Delete this game?')"
                   style="color:var(--danger);">
                    <i class="fas fa-trash"></i> Delete
                </a>
            </div>` : '';
        return `
        <div class="game-card" onclick="location.href='/play/${{g.id}}'">
            <img src="${{escHtml(g.thumb)}}" class="media-preview" onerror="this.src='${{DEFAULT_THUMB}}'">
            <div class="media-title">${{escHtml(g.title)}}</div>
            <div class="media-creator"><i class="fas fa-user"></i> ${{escHtml(g.creator_display)}}</div>
            ${{editLinks}}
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
            const grid = document.getElementById('games-grid');
            const empty = document.getElementById('games-empty');
            const wrap = document.getElementById('load-more-wrap');
            const count = document.getElementById('game-count');
            if (!append) grid.innerHTML = '';
            if (data.games.length === 0 && !append) {{
                empty.style.display = '';
                wrap.style.display = 'none';
                count.textContent = query ? `No results for "${{query}}"` : '';
            }} else {{
                empty.style.display = 'none';
                data.games.forEach(g => {{
                    const div = document.createElement('div');
                    div.innerHTML = buildCard(g);
                    grid.appendChild(div.firstElementChild);
                }});
                offset += data.games.length;
                const showing = Math.min(offset, total);
                count.textContent = query ? `${{showing}} of ${{total}} result${{total !== 1 ? 's' : ''}} for "${{query}}"` : `Showing ${{showing}} of ${{total}} game${{total !== 1 ? 's' : ''}}`;
                wrap.style.display = offset < total ? 'flex' : 'none';
            }}
        }} catch(e) {{ console.error('Failed to load games:', e); }} finally {{
            loading = false;
            if (btn) btn.innerHTML = '<i class="fas fa-chevron-down"></i> Load More';
        }}
    }}

    function loadMoreGames() {{ fetchGames(true); }}

    let searchTimer = null;
    document.getElementById('game-search').addEventListener('input', function() {{
        clearTimeout(searchTimer);
        const val = this.value.trim();
        searchTimer = setTimeout(() => {{ query = val; offset = 0; fetchGames(false); }}, 280);
    }});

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
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("DELETE FROM games WHERE id = %s;", (gid,))
        conn.commit()
    finally:
        cur.close(); conn.close()
    return redirect(url_for('games'))


@app.route('/profile/<name>', methods=['GET', 'POST'])
def profile(name):
    if 'u' not in session:
        return redirect(url_for('login'))
    current_user = session['u']
    target = get_user(name)
    if not target:
        return "User not found", 404

    is_own = current_user == name
    if request.method == 'POST' and is_own:
        new_about = request.form.get('about', '').strip()
        conn = get_db(); cur = conn.cursor()
        try:
            cur.execute("UPDATE users SET about = %s WHERE username = %s;", (new_about, name))
            conn.commit()
        finally:
            cur.close(); conn.close()
        target = get_user(name)

    rbx = target.get('rbx')
    full_avatar = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    admin_badge = '<span class="badge badge-admin"><i class="fas fa-crown"></i> Admin</span>' if target.get('is_admin') else ''
    last_seen_ts = target.get('last_online')
    last_seen_str = format_last_online(last_seen_ts)
    online = last_seen_ts and (time.time() - float(last_seen_ts)) < 180
    about_text = target.get('about', '') or ''
    import html as html_module
    safe_about = html_module.escape(about_text)

    equipped_frame = get_equipped_frame(name)
    if equipped_frame:
        frame_code = equipped_frame['html_code'].replace('{avatar_url}', full_avatar)
        frame_html = f'<div class="profile-avatar-wrap"><iframe srcdoc="{frame_code.replace(chr(34), "&quot;")}" style="width:120px;height:120px;border:none;overflow:hidden;" sandbox="allow-same-origin"></iframe></div>'
    else:
        frame_html = f'<div class="profile-avatar-wrap"><img src="{full_avatar}" class="profile-avatar" onerror="this.src=\'{DEFAULT_PROFILE_PIC}\'"></div>'

    if is_own:
        about_block = f'''
        <div class="about-section">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <span style="font-size:12px;font-weight:600;color:var(--text-muted);text-transform:uppercase;letter-spacing:0.5px;">About</span>
                <button class="btn btn-ghost" onclick="document.getElementById('about-edit').style.display=document.getElementById('about-edit').style.display==='none'?'block':'none';document.getElementById('about-view').style.display=document.getElementById('about-view').style.display==='none'?'block':'none';">
                    <i class="fas fa-pen"></i> Edit
                </button>
            </div>
            <div id="about-view">
                {f'<p class="about-text">{safe_about}</p>' if about_text else '<p class="about-empty">No about yet. Click Edit to add one.</p>'}
            </div>
            <div id="about-edit" style="display:none;" class="about-edit-form">
                <form method="post">
                    <textarea name="about" placeholder="Write something about yourself..." maxlength="500">{safe_about}</textarea>
                    <div style="display:flex;gap:8px;margin-top:8px;">
                        <button type="submit" class="btn btn-primary" style="padding:7px 16px;font-size:12px;">Save</button>
                        <button type="button" class="btn btn-ghost" onclick="document.getElementById('about-edit').style.display='none';document.getElementById('about-view').style.display='block';">Cancel</button>
                    </div>
                </form>
            </div>
        </div>'''
    else:
        about_block = f'''
        <div class="about-section">
            <div style="margin-bottom:10px;">
                <span style="font-size:12px;font-weight:600;color:var(--text-muted);text-transform:uppercase;letter-spacing:0.5px;">About</span>
            </div>
            {f'<p class="about-text">{safe_about}</p>' if about_text else '<p class="about-empty">This user hasn\'t written anything yet.</p>'}
        </div>'''

    content = f'''
    <div class="page-title"><i class="fas fa-user"></i> Profile</div>
    <div class="card">
        <div class="profile-header">
            {frame_html}
            <div class="profile-info">
                <div class="profile-name">{target.get("display_name", name)} {admin_badge}</div>
                <div class="profile-handle"><i class="fas fa-at" style="width:14px;"></i> {name}</div>
                <div class="profile-handle"><strong>(R):</strong> {rbx if rbx else "Unlinked"}</div>
                <div class="profile-meta">
                    <div class="profile-meta-item"><i class="fas fa-circle" style="font-size:8px;color:{'var(--success)' if online else 'var(--text-muted)'};"></i> {'Online' if online else f'Last seen {last_seen_str}'}</div>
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
            <input type="text" id="user-search" placeholder="Search users..." autocomplete="off">
        </div>
    </div>
    <div class="search-count" id="user-count"></div>
    <div class="grid" id="users-grid"></div>
    <div class="empty-state" id="users-empty" style="display:none;">
        <i class="fas fa-users"></i>
        <h3>No users found</h3>
        <p>Try a different search term.</p>
    </div>
    <script>
    const DEFAULT_PFP = '{DEFAULT_PFP}';
    let allUsers = [];
    function escHtml(s) {{ return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }}
    function buildUserCard(u) {{
        const adminBadge = u.is_admin ? '<span class="badge badge-admin" style="margin-left:6px;"><i class="fas fa-crown"></i> Admin</span>' : '';
        const banTag = u.banned ? '<div style="padding:0 14px 12px;"><span class="badge badge-danger">Suspended</span></div>' : '';
        const onlineDot = u.online ? '<span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--success);margin-right:4px;vertical-align:middle;"></span>' : '';
        return `<div class="game-card" onclick="location.href='/profile/${{escHtml(u.username)}}'">
            <img src="${{escHtml(u.pfp)}}" class="media-preview" onerror="this.src='${{DEFAULT_PFP}}'">
            <div class="media-title">${{onlineDot}}${{escHtml(u.display_name)}} ${{adminBadge}}</div>
            <div class="media-creator"><i class="fas fa-at"></i> ${{escHtml(u.username)}}</div>
            <div class="media-creator"><strong>(R):</strong>&nbsp;${{u.rbx ? escHtml(u.rbx) : 'Unlinked'}}</div>
            ${{banTag}}
        </div>`;
    }}
    function renderUsers(list) {{
        const grid = document.getElementById('users-grid');
        const empty = document.getElementById('users-empty');
        const count = document.getElementById('user-count');
        grid.innerHTML = '';
        if (list.length === 0) {{
            empty.style.display = '';
            count.textContent = '';
        }} else {{
            empty.style.display = 'none';
            list.forEach(u => {{
                const div = document.createElement('div');
                div.innerHTML = buildUserCard(u);
                grid.appendChild(div.firstElementChild);
            }});
            const q = document.getElementById('user-search').value.trim();
            count.textContent = q ? `${{list.length}} of ${{allUsers.length}} user${{allUsers.length !== 1 ? 's' : ''}} matching "${{q}}"` : `${{list.length}} member${{list.length !== 1 ? 's' : ''}}`;
        }}
    }}
    function filterUsers(q) {{
        if (!q) return allUsers;
        const lq = q.toLowerCase();
        return allUsers.filter(u => u.username.toLowerCase().includes(lq) || u.display_name.toLowerCase().includes(lq) || (u.rbx && u.rbx.toLowerCase().includes(lq)));
    }}
    let searchTimer = null;
    document.getElementById('user-search').addEventListener('input', function() {{
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => {{ renderUsers(filterUsers(this.value.trim())); }}, 180);
    }});
    fetch('/api/users').then(r => r.json()).then(data => {{ allUsers = data.users; renderUsers(allUsers); }}).catch(e => console.error('Failed to load users:', e));
    </script>'''
    return layout_page("Users", content)


@app.route('/link_roblox', methods=['GET', 'POST'])
def link_roblox():
    if 'u' not in session:
        return redirect(url_for('login'))
    if request.method == 'POST':
        rbx = request.form.get('rbx_user', '').strip()
        if rbx:
            conn = get_db(); cur = conn.cursor()
            try:
                cur.execute("UPDATE users SET rbx = %s WHERE username = %s;", (rbx, session['u']))
                conn.commit()
            finally:
                cur.close(); conn.close()
            return redirect(url_for('home'))
    body = f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:380px;text-align:center;">
        <i class="fab fa-roblox" style="font-size:40px;color:var(--accent-dim);margin-bottom:16px;"></i>
        <div class="welcome-title" style="font-size:20px;margin-bottom:6px;">Link Roblox</div>
        <p style="color:var(--text-secondary);margin-bottom:24px;font-size:13px;">Enter your Roblox username to continue</p>
        <form method="post">
            <div class="form-group"><input type="text" name="rbx_user" placeholder="Roblox username" required autofocus></div>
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
                        conn = get_db(); cur = conn.cursor()
                        try:
                            cur.execute("UPDATE users SET p = %s WHERE username = %s;", (hash_password(p), u))
                            conn.commit()
                        finally:
                            cur.close(); conn.close()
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

    error_html = f'<p style="color:var(--danger);font-size:13px;margin-bottom:16px;padding:10px;background:rgba(224,85,85,0.08);border-radius:var(--radius);border:1px solid rgba(224,85,85,0.2);">{error}</p>' if error else ''
    body = f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:360px;">
        <div style="text-align:center;margin-bottom:28px;">
            <div style="display:flex;justify-content:center;gap:6px;margin-bottom:12px;">
                <div class="logo-dot"></div><div class="logo-dot-2"></div><div class="logo-dot-3"></div>
            </div>
            <p style="color:var(--text-muted);font-size:12px;text-transform:uppercase;letter-spacing:1px;">Sign in to continue</p>
        </div>
        {error_html}
        <form method="post">
            <div class="form-group"><label>Username</label><input name="u" placeholder="Enter username" required autofocus></div>
            <div class="form-group"><label>Password</label><input type="password" name="p" placeholder="Enter password" required></div>
            <button type="submit" class="btn btn-primary" style="width:100%;margin-top:4px;">Sign In</button>
        </form>
        <div style="margin-top:20px;display:flex;flex-direction:column;gap:8px;">
            <a href="/apply" style="display:block;text-align:center;padding:9px;border:1px solid var(--border);border-radius:var(--radius);color:var(--text-secondary);text-decoration:none;font-size:13px;transition:var(--transition);" onmouseover="this.style.borderColor='var(--border-hover)';this.style.color='var(--text-primary)'" onmouseout="this.style.borderColor='var(--border)';this.style.color='var(--text-secondary)'">Apply for Access</a>
            <a href="/application_status" style="display:block;text-align:center;padding:9px;border:1px solid var(--border);border-radius:var(--radius);color:var(--text-secondary);text-decoration:none;font-size:13px;transition:var(--transition);" onmouseover="this.style.borderColor='var(--border-hover)';this.style.color='var(--text-primary)'" onmouseout="this.style.borderColor='var(--border)';this.style.color='var(--text-secondary)'">Check Application Status</a>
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
        elif new_password != confirm_password:
            error = "Passwords do not match."
        else:
            conn = get_db(); cur = conn.cursor()
            try:
                cur.execute("UPDATE users SET p = %s, must_reset_password = FALSE WHERE username = %s;",
                            (hash_password(new_password), username))
                conn.commit()
            finally:
                cur.close(); conn.close()
            return redirect(url_for('home'))
    error_html = f'<p style="color:var(--danger);font-size:13px;margin-bottom:16px;">{error}</p>' if error else ''
    body = f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:380px;text-align:center;">
        <i class="fas fa-key" style="font-size:36px;color:var(--accent-dim);margin-bottom:16px;"></i>
        <div class="welcome-title" style="font-size:20px;margin-bottom:6px;">Set New Password</div>
        <p style="color:var(--text-secondary);margin-bottom:20px;font-size:13px;">Your account requires a password reset.</p>
        {error_html}
        <form method="post" style="text-align:left;">
            <div class="form-group"><label>New Password</label><input type="password" name="new_password" placeholder="New password" required autofocus></div>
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
        <p><strong style="color:var(--text-primary);">Reason:</strong> {ban_info.get("reason","No reason given")}</p>
        <p><strong style="color:var(--text-primary);">Duration:</strong> {expiry}</p>
        <p><strong style="color:var(--text-primary);">Issued by:</strong> {ban_info.get("issued_by","Admin")}</p>
        <hr>
        <p>If you believe this is a mistake, contact support.</p>
        <a href="/logout" class="btn btn-secondary" style="margin-top:20px;">Return to Login</a>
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
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Error</h2><p style="color:var(--danger);margin-bottom:20px;">All fields are required.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        if get_user(username):
            return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Username Taken</h2><p style="color:var(--danger);margin-bottom:20px;">Please choose a different username.</p><a href="/apply" class="btn btn-primary">Try Again</a></div></div>')
        conn = get_db(); cur = conn.cursor()
        try:
            cur.execute("SELECT * FROM applications WHERE username = %s;", (username,))
            existing = cur.fetchone()
        finally:
            cur.close(); conn.close()
        if existing:
            existing = dict(existing)
            return render(f'<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Already Applied</h2><p style="color:var(--text-secondary);margin-bottom:8px;">Status: <strong>{existing.get("status","pending").title()}</strong></p><a href="/login" class="btn btn-primary">Go to Login</a></div></div>')
        app_id = f"APP_{int(time.time())}_{secrets.token_hex(4)}"
        conn = get_db(); cur = conn.cursor()
        try:
            cur.execute(
                "INSERT INTO applications (app_id, username, password_hash, about, interests, timestamp, status) VALUES (%s,%s,%s,%s,%s,%s,'pending');",
                (app_id, username, hash_password(password), about, interests, time.time())
            )
            conn.commit()
        finally:
            cur.close(); conn.close()
        session['last_applied_id'] = app_id
        return render(f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:420px;text-align:center;"><i class="fas fa-check-circle" style="font-size:40px;color:var(--success);margin-bottom:16px;"></i><div class="welcome-title" style="font-size:20px;margin-bottom:8px;">Application Submitted</div><p style="color:var(--text-secondary);margin-bottom:6px;font-size:13px;">Your application is under review.</p><p style="color:var(--text-muted);margin-bottom:20px;font-size:12px;">ID: <code style="background:var(--bg-input);padding:2px 6px;border-radius:4px;">{app_id}</code></p><a href="/application_status" class="btn btn-secondary" style="margin-right:8px;">Check Status</a><a href="/login" class="btn btn-primary">Login</a></div></div>''')

    body = '''<div style="display:flex;align-items:center;justify-content:center;min-height:100vh;background:var(--bg-primary);padding:40px 16px;">
    <div class="card" style="width:480px;">
        <div style="margin-bottom:24px;">
            <div style="font-size:20px;font-weight:700;margin-bottom:4px;">Apply for Access</div>
            <p style="color:var(--text-secondary);font-size:13px;">Fill out the form below to request an account.</p>
        </div>
        <form method="post">
            <div class="form-group"><label>Username</label><input name="username" placeholder="Choose a username" required></div>
            <div class="form-group"><label>Password</label><input type="password" name="password" placeholder="Create a password" required></div>
            <div class="form-group"><label>About You</label><textarea name="about" placeholder="Tell us about yourself..." required></textarea></div>
            <div class="form-group"><label>Interests</label><textarea name="interests" placeholder="What are your interests?" required></textarea></div>
            <button type="submit" class="btn btn-primary" style="width:100%;">Submit Application</button>
        </form>
        <p style="margin-top:16px;text-align:center;"><a href="/login" style="color:var(--text-secondary);text-decoration:none;font-size:13px;">Already have an account?</a></p>
    </div></div>'''
    return render(body)


@app.route('/application_status', methods=['GET', 'POST'])
def application_status():
    def status_card(app_data):
        status = app_data.get('status', 'pending')
        color = 'var(--success)' if status == 'accepted' else 'var(--danger)' if status == 'denied' else 'var(--warning)'
        msg = 'Your application is under review.' if status == 'pending' else 'Accepted! You can now log in.' if status == 'accepted' else 'Your application was denied.'
        ts = datetime.fromtimestamp(app_data.get('timestamp', time.time())).strftime('%Y-%m-%d %H:%M')
        return f'''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
        <div class="card" style="width:420px;text-align:center;">
            <div style="font-size:20px;font-weight:700;margin-bottom:16px;">Application Status</div>
            <p style="color:{color};font-weight:600;margin-bottom:8px;">{status.title()}</p>
            <p style="color:var(--text-secondary);font-size:13px;margin-bottom:4px;">Username: <strong style="color:var(--text-primary);">{app_data.get("username","")}</strong></p>
            <p style="color:var(--text-muted);font-size:12px;margin-bottom:16px;">Submitted: {ts}</p>
            <p style="color:var(--text-secondary);font-size:13px;margin-bottom:20px;">{msg}</p>
            <a href="/application_status" class="btn btn-secondary" style="margin-right:8px;">Check Another</a>
            <a href="/login" class="btn btn-primary">Login</a>
        </div></div>'''

    if request.method == 'POST':
        app_id = request.form.get('app_id', '').strip()
        conn = get_db(); cur = conn.cursor()
        try:
            cur.execute("SELECT * FROM applications WHERE app_id = %s;", (app_id,))
            row = cur.fetchone()
        finally:
            cur.close(); conn.close()
        if row:
            return render(status_card(dict(row)))
        return render('<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);"><div class="card" style="width:400px;text-align:center;"><h2 style="margin-bottom:12px;">Not Found</h2><p style="color:var(--danger);margin-bottom:20px;">No application found with that ID.</p><a href="/application_status" class="btn btn-primary">Try Again</a></div></div>')

    last_app_id = session.get('last_applied_id')
    if last_app_id:
        conn = get_db(); cur = conn.cursor()
        try:
            cur.execute("SELECT * FROM applications WHERE app_id = %s;", (last_app_id,))
            row = cur.fetchone()
        finally:
            cur.close(); conn.close()
        if row:
            return render(status_card(dict(row)))

    body = '''<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:var(--bg-primary);">
    <div class="card" style="width:420px;">
        <div style="margin-bottom:20px;"><div style="font-size:20px;font-weight:700;margin-bottom:4px;">Check Status</div>
        <p style="color:var(--text-secondary);font-size:13px;">Enter your application ID.</p></div>
        <form method="post">
            <div class="form-group"><label>Application ID</label><input name="app_id" placeholder="APP_..." required autofocus></div>
            <button type="submit" class="btn btn-primary" style="width:100%;">Check</button>
        </form>
        <p style="margin-top:16px;text-align:center;"><a href="/login" style="color:var(--text-secondary);text-decoration:none;font-size:13px;">Back to Login</a></p>
    </div></div>'''
    return render(body)


# CREATE/EDIT GAME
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
        if gid is None:
            if get_user_currency(u) < GAME_CREATION_COST:
                return layout_page("Create", f'''
                <div class="page-title"><i class="fas fa-plus"></i> Create Game</div>
                <div class="card" style="text-align:center;">
                    <div class="empty-state">
                        <i class="fas fa-coins"></i>
                        <h3>Not Enough Coins</h3>
                        <p>You need {GAME_CREATION_COST} coins. You have {get_user_currency(u):,} coins.</p>
                        <a href="/redeem" class="btn btn-primary" style="margin-top:12px;">Redeem Code</a>
                    </div>
                </div>''')
            if not spend_currency(u, GAME_CREATION_COST):
                return "Error processing payment", 500
        title = request.form.get('t')
        thumb = request.form.get('i') or DEFAULT_GAME_THUMB
        code = request.form.get('c')
        conn = get_db(); cur = conn.cursor()
        try:
            if gid is not None and g:
                cur.execute("UPDATE games SET title=%s, thumb=%s, code=%s WHERE id=%s;", (title, thumb, code, gid))
            else:
                cur.execute("SELECT COALESCE(MAX(id),0)+1 AS next_id FROM games;")
                next_id = cur.fetchone()['next_id']
                cur.execute("SELECT COALESCE(MAX(position),-1)+1 AS next_pos FROM games;")
                next_pos = cur.fetchone()['next_pos']
                cur.execute("INSERT INTO games (id, title, creator, thumb, code, plays, likes, position) VALUES (%s,%s,%s,%s,%s,0,0,%s);",
                            (next_id, title, u, thumb, code, next_pos))
            conn.commit()
        finally:
            cur.close(); conn.close()
        return redirect(url_for('games'))

    title_val = g['title'] if g else ''
    thumb_val = g['thumb'] if g else ''
    code_val = g['code'] if g else ''
    heading = "Edit Game" if g else "Create Game"
    currency_info = ''
    if not g:
        user_bal = get_user_currency(u)
        currency_info = f'<div style="margin-bottom:16px;padding:10px;background:rgba(192,144,64,0.1);border-radius:var(--radius);font-size:13px;color:var(--warning);"><i class="fas fa-coins"></i> Cost: {GAME_CREATION_COST} coins | Your balance: {user_bal:,} coins</div>'

    content = f'''
    <div class="page-title"><i class="fas fa-{"pen" if g else "plus"}"></i> {heading}</div>
    <div class="card">
        {currency_info}
        <form method="post">
            <div class="form-group"><label>Game Title</label><input name="t" value="{title_val}" placeholder="Enter a title" required></div>
            <div class="form-group"><label>Thumbnail URL</label><input name="i" value="{thumb_val}" placeholder="https://..."></div>
            <div class="form-group"><label>Game Code (HTML/CSS/JS)</label><textarea name="c" class="code-editor" rows="20">{code_val}</textarea></div>
            <div style="display:flex;gap:10px;margin-top:4px;">
                <button type="submit" class="btn btn-primary"{' disabled' if not g and get_user_currency(u) < GAME_CREATION_COST else ''}>Save Game</button>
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
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("UPDATE games SET plays = plays + 1 WHERE id = %s;", (gid,))
        conn.commit()
    finally:
        cur.close(); conn.close()
    return f'''<!DOCTYPE html><html><head><meta charset="UTF-8"><style>*{{margin:0;padding:0;box-sizing:border-box;}}body{{background:#000;}}.bar{{position:fixed;top:0;left:0;right:0;background:#0d0d0d;border-bottom:1px solid #2a2a2a;padding:0 20px;height:44px;display:flex;align-items:center;justify-content:space-between;z-index:100;font-family:sans-serif;}}.bar-title{{font-size:13px;font-weight:600;color:#f0f0f0;}}.bar-btn{{background:#1e1e1e;border:1px solid #2a2a2a;padding:6px 14px;border-radius:6px;color:#f0f0f0;cursor:pointer;font-size:12px;text-decoration:none;transition:0.2s;}}.bar-btn:hover{{background:#2a2a2a;}}</style></head><body><div class="bar"><span class="bar-title">{game.get("title","")}</span><a href="/games" class="bar-btn">← Exit</a></div><iframe srcdoc='{game.get("code","").replace("'","&#39;")}' sandbox="allow-same-origin allow-scripts allow-popups allow-forms allow-modals allow-fullscreen" style="width:100%;margin-top:44px;height:calc(100vh - 44px);border:none;"></iframe></body></html>'''


@app.route('/chat')
def chat():
    if 'u' not in session:
        return redirect(url_for('login'))
    content = '''
    <div class="page-title"><i class="fas fa-comments"></i> Chat</div>
    <div class="card" style="text-align:center;max-width:500px;margin:0 auto;">
        <div class="empty-state">
            <i class="fas fa-comment-slash"></i>
            <h3>Chat Disabled</h3>
            <p>Temporarily unavailable. Check back soon.</p>
        </div>
    </div>'''
    return layout_page("Chat", content)


@app.route('/api/messages')
def api_messages():
    if 'u' not in session:
        return jsonify({'error': 'Not logged in'}), 401
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute('SELECT * FROM messages ORDER BY id DESC LIMIT 50;')
        msgs = [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()
    return jsonify(msgs[::-1])


@app.route('/send_message', methods=['POST'])
def send_message():
    if 'u' not in session:
        return redirect(url_for('chat'))
    message_text = request.form.get('message', '').strip()
    if not message_text:
        return redirect(url_for('chat'))
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute('INSERT INTO messages ("user", text, timestamp) VALUES (%s, %s, %s);',
                    (session['u'], message_text, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
    finally:
        cur.close(); conn.close()
    return redirect(url_for('chat'))


# PASTEBIN
@app.route('/pastebin')
def pastebin():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    user_pastes = get_user_pastes(u)
    recent = [p for p in get_recent_pastes() if p['creator'] != u]

    def privacy_badge(p):
        if p == 'public': return '<span class="badge badge-success">Public</span>'
        if p == 'unlisted': return '<span class="badge badge-warning">Unlisted</span>'
        return '<span class="badge badge-admin">Private</span>'

    user_rows = ""
    for paste in user_pastes:
        created = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M')
        user_rows += f'''<tr>
            <td>{paste.get("title") or "Untitled"}</td>
            <td><code style="background:var(--bg-input);padding:2px 6px;border-radius:4px;font-size:11px;">{paste["id"]}</code></td>
            <td>{created}</td>
            <td>{privacy_badge(paste["privacy"])}</td>
            <td>{paste["views"]}</td>
            <td>
                <a href="/paste/{paste["id"]}" style="color:var(--text-secondary);text-decoration:none;margin-right:8px;font-size:12px;"><i class="fas fa-eye"></i></a>
                <a href="/paste/{paste["id"]}/edit" style="color:var(--text-secondary);text-decoration:none;margin-right:8px;font-size:12px;"><i class="fas fa-pen"></i></a>
                <a href="/paste/{paste["id"]}/delete" style="color:var(--danger);text-decoration:none;font-size:12px;" onclick="return confirm('Delete?')"><i class="fas fa-trash"></i></a>
            </td>
        </tr>'''

    recent_rows = ""
    for p in recent:
        created = datetime.fromtimestamp(p['created_at']).strftime('%Y-%m-%d %H:%M')
        dn = get_display_name(p['creator'])
        recent_rows += f'''<tr>
            <td>{p.get("title") or "Untitled"}</td>
            <td>{dn}</td>
            <td>{created}</td>
            <td>{p["views"]}</td>
            <td><a href="/paste/{p["id"]}" style="color:var(--text-secondary);text-decoration:none;font-size:12px;"><i class="fas fa-eye"></i> View</a></td>
        </tr>'''

    content = f'''
    <div class="section-header">
        <div class="page-title"><i class="fas fa-paste"></i> Pastebin</div>
        <a href="/pastebin/create" class="btn btn-primary"><i class="fas fa-plus"></i> New Paste ({PASTE_CREATION_COST} <i class="fas fa-coins"></i>)</a>
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Your Pastes</h3>
        {"<div class='table-container'><table><thead><tr><th>Title</th><th>ID</th><th>Created</th><th>Privacy</th><th>Views</th><th>Actions</th></tr></thead><tbody>" + user_rows + "</tbody></table></div>" if user_pastes else '<div class="empty-state" style="padding:24px;"><i class="fas fa-paste"></i><h3>No pastes yet</h3></div>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Recent Public Pastes</h3>
        {"<div class='table-container'><table><thead><tr><th>Title</th><th>Creator</th><th>Created</th><th>Views</th><th>Actions</th></tr></thead><tbody>" + recent_rows + "</tbody></table></div>" if recent else '<div class="empty-state" style="padding:24px;"><i class="fas fa-globe"></i><h3>No public pastes</h3></div>'}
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
            <div class="page-title"><i class="fas fa-plus"></i> New Paste</div>
            <div class="card" style="text-align:center;">
                <div class="empty-state">
                    <i class="fas fa-coins"></i>
                    <h3>Not Enough Coins</h3>
                    <p>You need {PASTE_CREATION_COST} coins. You have {get_user_currency(u):,} coins.</p>
                    <a href="/redeem" class="btn btn-primary" style="margin-top:12px;">Redeem Code</a>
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
        paste_id = create_paste(u, title, content_text, privacy, expires_at, password if privacy == 'private' else None)
        return redirect(url_for('view_paste', paste_id=paste_id))

    user_bal = get_user_currency(u)
    currency_info = f'<div style="margin-bottom:16px;padding:10px;background:rgba(192,144,64,0.1);border-radius:var(--radius);font-size:13px;color:var(--warning);"><i class="fas fa-coins"></i> Cost: {PASTE_CREATION_COST} coins | Your balance: {user_bal:,} coins</div>'

    content = f'''
    <div class="page-title"><i class="fas fa-plus"></i> New Paste</div>
    <div class="card">
        {currency_info}
        <form method="post">
            <div class="form-group"><label>Title (optional)</label><input name="title" placeholder="Untitled paste"></div>
            <div class="form-group"><label>Content</label><textarea name="content" class="code-editor" placeholder="Paste your code or text here..." required></textarea></div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin-bottom:16px;">
                <div class="form-group" style="margin:0;"><label>Privacy</label>
                    <select name="privacy" onchange="document.getElementById('pwf').style.display=this.value==='private'?'block':'none'">
                        <option value="public">Public</option><option value="unlisted">Unlisted</option><option value="private">Private</option>
                    </select>
                </div>
                <div class="form-group" style="margin:0;"><label>Expiration</label>
                    <select name="expires">
                        <option value="never">Never</option><option value="10m">10 min</option><option value="1h">1 hour</option><option value="1d">1 day</option><option value="1w">1 week</option>
                    </select>
                </div>
                <div class="form-group" id="pwf" style="margin:0;display:none;"><label>Password</label><input type="password" name="password" placeholder="Set password"></div>
            </div>
            <div style="display:flex;gap:10px;">
                <button type="submit" class="btn btn-primary" {'disabled' if user_bal < PASTE_CREATION_COST else ''}>Create Paste</button>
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
        return layout_page("Pastebin", '<div class="card"><div class="empty-state"><i class="fas fa-paste"></i><h3>Paste Not Found</h3><p>This paste does not exist or has expired.</p></div></div>')
    if paste['privacy'] == 'private' and paste['creator'] != u:
        return layout_page("Pastebin", '<div class="card"><div class="empty-state"><i class="fas fa-lock"></i><h3>Private Paste</h3><p>This paste is private.</p></div></div>')
    if paste['creator'] != u:
        conn = get_db(); cur = conn.cursor()
        try:
            cur.execute("UPDATE pastes SET views = views + 1 WHERE id = %s;", (paste_id,))
            conn.commit()
        finally:
            cur.close(); conn.close()
        paste['views'] += 1

    created = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M:%S')
    expires = 'Never'
    if paste.get('expires_at', 0) and paste['expires_at'] > 0:
        expires = datetime.fromtimestamp(paste['expires_at']).strftime('%Y-%m-%d %H:%M:%S')

    owner_btns = ''
    if paste['creator'] == u:
        owner_btns = f'<a href="/paste/{paste_id}/edit" class="btn btn-secondary"><i class="fas fa-pen"></i> Edit</a><a href="/paste/{paste_id}/delete" class="btn btn-danger" onclick="return confirm(\'Delete?\')"><i class="fas fa-trash"></i> Delete</a>'

    import html as html_module
    safe_content = html_module.escape(paste.get('content', ''))

    content = f'''
    <div class="section-header">
        <div class="page-title"><i class="fas fa-paste"></i> {paste.get("title") or "Untitled"}</div>
    </div>
    <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:16px;padding-bottom:16px;border-bottom:1px solid var(--border);">
            <div style="display:flex;gap:16px;font-size:12px;color:var(--text-muted);">
                <span><i class="fas fa-clock"></i> {created}</span>
                <span><i class="fas fa-eye"></i> {paste["views"]} views</span>
                <span><i class="fas fa-hourglass"></i> {expires}</span>
            </div>
        </div>
        <div class="paste-content">{safe_content}</div>
        <div style="display:flex;gap:10px;margin-top:16px;">
            {owner_btns}
            <a href="/paste/{paste_id}/raw" target="_blank" class="btn btn-secondary"><i class="fas fa-code"></i> Raw</a>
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

    def sel(val, opt): return 'selected' if val == opt else ''
    expires_option = 'never'
    if paste.get('expires_at', 0) > 0:
        diff = paste['expires_at'] - time.time()
        if diff <= 600: expires_option = '10m'
        elif diff <= 3600: expires_option = '1h'
        elif diff <= 86400: expires_option = '1d'
        else: expires_option = '1w'

    content = f'''
    <div class="page-title"><i class="fas fa-pen"></i> Edit Paste</div>
    <div class="card">
        <form method="post">
            <div class="form-group"><label>Title</label><input name="title" value="{paste.get('title') or ''}" placeholder="Untitled paste"></div>
            <div class="form-group"><label>Content</label><textarea name="content" class="code-editor" required>{paste.get('content','')}</textarea></div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin-bottom:16px;">
                <div class="form-group" style="margin:0;"><label>Privacy</label>
                    <select name="privacy" onchange="document.getElementById('pwf').style.display=this.value==='private'?'block':'none'">
                        <option value="public" {sel(paste["privacy"],"public")}>Public</option>
                        <option value="unlisted" {sel(paste["privacy"],"unlisted")}>Unlisted</option>
                        <option value="private" {sel(paste["privacy"],"private")}>Private</option>
                    </select>
                </div>
                <div class="form-group" style="margin:0;"><label>Expiration</label>
                    <select name="expires">
                        <option value="never" {sel(expires_option,"never")}>Never</option>
                        <option value="10m" {sel(expires_option,"10m")}>10 min</option>
                        <option value="1h" {sel(expires_option,"1h")}>1 hour</option>
                        <option value="1d" {sel(expires_option,"1d")}>1 day</option>
                        <option value="1w" {sel(expires_option,"1w")}>1 week</option>
                    </select>
                </div>
                <div class="form-group" id="pwf" style="margin:0;display:{'block' if paste['privacy']=='private' else 'none'};"><label>Password</label><input type="password" name="password" placeholder="New password"></div>
            </div>
            <div style="display:flex;gap:10px;">
                <button type="submit" class="btn btn-primary">Save</button>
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


# ADMIN ROUTE (unchanged from previous full version with promo, currency, etc.)
@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')):
        return redirect(url_for('home'))
    u = session['u']

    if request.method == 'POST':
        action = request.form.get('action')
        conn = get_db(); cur = conn.cursor()
        try:
            if action == 'create_promo':
                code = request.form.get('promo_code','').strip().upper()
                amount = int(request.form.get('promo_amount',0))
                max_uses = int(request.form.get('promo_max_uses',0))
                if code and amount > 0:
                    create_promo_code(code, amount, max_uses, u)
            elif action == 'delete_promo':
                code = request.form.get('delete_code','').strip()
                if code:
                    delete_promo_code(code)
            elif action == 'add_currency':
                username = request.form.get('currency_user','').strip()
                amount = int(request.form.get('currency_amount',0))
                if username and amount > 0:
                    add_currency(username, amount)
            elif action == 'move_game_to_position':
                move_game_to_position(int(request.form.get('gid')), int(request.form.get('new_pos')))
            elif action == 'create_user':
                username = request.form.get('new_username','').strip()
                if username and not get_user(username):
                    rp = generate_random_password(8)
                    cur.execute("INSERT INTO users (username, p, rbx, must_reset_password, display_name, is_admin, currency) VALUES (%s,%s,NULL,TRUE,%s,FALSE,0);",
                                (username, hash_password(rp), username))
                    conn.commit()
                    session['last_created_password'] = rp
                    session['last_created_user'] = username
            elif action == 'update_display_name':
                username = request.form.get('dn_user','').strip()
                new_dn = request.form.get('new_dn','').strip()
                if username and new_dn:
                    cur.execute("UPDATE users SET display_name=%s WHERE username=%s;", (new_dn, username))
                    conn.commit()
                    session['dn_updated'] = username
            elif action == 'add_admin':
                username = request.form.get('admin_username','').strip()
                if username:
                    cur.execute("UPDATE users SET is_admin=TRUE WHERE username=%s;", (username,))
                    conn.commit()
                    session['admin_added'] = username
            elif action == 'remove_admin':
                username = request.form.get('remove_admin_username','').strip()
                if username:
                    cur.execute("UPDATE users SET is_admin=FALSE WHERE username=%s;", (username,))
                    conn.commit()
                    session['admin_removed'] = username
            elif action == 'ban':
                username = request.form.get('ban_user')
                reason = request.form.get('ban_reason')
                duration = request.form.get('ban_duration')
                dval = int(request.form.get('ban_duration_value',1))
                expires = 0; permanent = False
                if duration == 'permanent': permanent = True
                elif duration == 'hours': expires = time.time() + dval*3600
                elif duration == 'days': expires = time.time() + dval*86400
                elif duration == 'weeks': expires = time.time() + dval*604800
                cur.execute("INSERT INTO bans (username, reason, permanent, expires, issued_by, issued_at) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (username) DO UPDATE SET reason=EXCLUDED.reason,permanent=EXCLUDED.permanent,expires=EXCLUDED.expires,issued_by=EXCLUDED.issued_by,issued_at=EXCLUDED.issued_at;",
                            (username, reason, permanent, expires, u, time.time()))
                conn.commit()
            elif action == 'unban':
                username = request.form.get('unban_user')
                if username:
                    cur.execute("DELETE FROM bans WHERE username=%s;", (username,))
                    conn.commit()
            elif action == 'accept_application':
                app_id = request.form.get('app_id')
                cur.execute("SELECT * FROM applications WHERE app_id=%s;", (app_id,))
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
                set_setting("ann", request.form.get('ann',''))
        finally:
            cur.close(); conn.close()
        return redirect(url_for('admin'))

    last_password = session.pop('last_created_password',None)
    last_user = session.pop('last_created_user',None)
    admin_added = session.pop('admin_added',None)
    admin_removed = session.pop('admin_removed',None)
    dn_updated = session.pop('dn_updated',None)

    all_users_list = get_all_users()
    current_admins = [ur['username'] for ur in all_users_list if ur.get('is_admin')]

    all_games = get_all_games()
    games_rows = ""
    for g in all_games:
        pos = g.get('position',0)
        games_rows += f'''<tr class="game-row">
            <td>{g.get('title','Untitled')}</td>
            <td>{g.get('creator','')}</td>
            <td>{pos}</td>
            <td>
                <form method="post" style="display:inline;">
                    <input type="hidden" name="action" value="move_game_to_position">
                    <input type="hidden" name="gid" value="{g['id']}">
                    <input type="number" name="new_pos" value="{pos}" min="0" style="width:60px;display:inline;">
                    <button type="submit" class="btn btn-secondary" style="padding:4px 8px;font-size:12px;">Move</button>
                </form>
            </td>
        </tr>'''
    load_more = ""

    users_rows = ""
    for ur in all_users_list:
        name = ur['username']
        banned, _ = is_banned(name)
        status = '<span class="status-banned">Banned</span>' if banned else '<span class="status-active">Active</span>'
        admin_status = '<span class="status-admin"><i class="fas fa-crown"></i> Admin</span>' if ur.get('is_admin') else '—'
        pw_status = '<span style="color:var(--warning);">Reset</span>' if ur.get('must_reset_password') else '<span style="color:var(--success);">Set</span>'
        last_seen = format_last_online(ur.get('last_online'))
        curr = ur.get('currency',0)
        users_rows += f'<tr><td><strong>@{name}</strong></td><td>{ur.get("display_name",name)}</td><td>{status}</td><td>{admin_status}</td><td>{pw_status}</td><td>{curr:,}</td><td style="color:var(--text-muted);font-size:12px;">{last_seen}</td></tr>'

    promo_codes = get_all_promo_codes()
    promo_rows = ""
    for pc in promo_codes:
        uses = pc['uses']
        max_u = pc['max_uses']
        uses_str = f"{uses}/{max_u}" if max_u>0 else f"{uses}/∞"
        promo_rows += f'''<tr>
            <td><code style="background:var(--bg-input);padding:2px 8px;border-radius:4px;">{pc['code']}</code></td>
            <td>{pc['amount']:,}</td>
            <td>{uses_str}</td>
            <td>
                <form method="post" style="display:inline;">
                    <input type="hidden" name="action" value="delete_promo">
                    <input type="hidden" name="delete_code" value="{pc['code']}">
                    <button type="submit" class="btn btn-danger" style="padding:4px 10px;font-size:11px;" onclick="return confirm('Delete this code?')">Delete</button>
                </form>
            </td>
        </tr>'''

    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM applications ORDER BY timestamp ASC;")
        all_apps = [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()

    pending_apps = [a for a in all_apps if a.get('status') == 'pending']
    processed_apps = [a for a in all_apps if a.get('status') in ['accepted','denied']]

    def app_card(a, show_actions=True):
        status_color = 'var(--success)' if a['status']=='accepted' else 'var(--danger)' if a['status']=='denied' else 'var(--warning)'
        ts = datetime.fromtimestamp(a['timestamp']).strftime('%Y-%m-%d %H:%M')
        actions = f'''<div class="application-actions">
            <form method="post" style="display:inline;"><input type="hidden" name="action" value="accept_application"><input type="hidden" name="app_id" value="{a["app_id"]}"><button type="submit" class="btn btn-success" style="padding:6px 14px;font-size:12px;">Accept</button></form>
            <form method="post" style="display:inline;"><input type="hidden" name="action" value="deny_application"><input type="hidden" name="app_id" value="{a["app_id"]}"><button type="submit" class="btn btn-danger" style="padding:6px 14px;font-size:12px;" onclick="return confirm('Deny?')">Deny</button></form>
        </div>''' if show_actions else ''
        return f'''<div class="application-card">
            <div class="application-header">
                <strong style="color:var(--text-primary);">{a["username"]}</strong>
                <span style="color:{status_color};font-size:12px;font-weight:600;">{a["status"].upper()}</span>
            </div>
            <p style="font-size:13px;color:var(--text-secondary);margin-bottom:4px;"><strong style="color:var(--text-muted);">About:</strong> {a["about"]}</p>
            <p style="font-size:13px;color:var(--text-secondary);"><strong style="color:var(--text-muted);">Interests:</strong> {a["interests"]}</p>
            <p style="font-size:11px;color:var(--text-muted);margin-top:6px;">{ts} — ID: {a["app_id"]}</p>
            {actions}
        </div>'''

    notify_html = ""
    if last_password and last_user:
        notify_html += f'<div class="card" style="border-color:var(--success);"><p style="font-size:13px;">Created <strong>{last_user}</strong> — Password: <code style="background:var(--bg-input);padding:2px 8px;border-radius:4px;">{last_password}</code></p></div>'
    if dn_updated: notify_html += f'<div class="card"><p style="font-size:13px;">Display name updated for <strong>{dn_updated}</strong>.</p></div>'
    if admin_added: notify_html += f'<div class="card"><p style="font-size:13px;"><strong>{admin_added}</strong> is now an admin.</p></div>'
    if admin_removed: notify_html += f'<div class="card"><p style="font-size:13px;"><strong>{admin_removed}</strong> removed from admin.</p></div>'

    ann = get_setting("ann","")
    admin_tags = "".join([f'<span style="background:var(--bg-input);padding:3px 10px;border-radius:4px;font-size:12px;margin:2px;display:inline-block;">{a}</span>' for a in current_admins])

    content = f'''
    <div class="page-title"><i class="fas fa-crown"></i> Admin Panel</div>
    {notify_html}
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Create Promo Code</h3>
            <form method="post"><input type="hidden" name="action" value="create_promo">
                <div class="admin-form-group"><input type="text" name="promo_code" placeholder="Code" required style="text-transform:uppercase;"></div>
                <div class="admin-form-group"><input type="number" name="promo_amount" placeholder="Coin amount" required min="1"></div>
                <div class="admin-form-group"><input type="number" name="promo_max_uses" placeholder="Max uses (0 = unlimited)" value="0" min="0"></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Create</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Add Currency</h3>
            <form method="post"><input type="hidden" name="action" value="add_currency">
                <div class="admin-form-group"><input type="text" name="currency_user" placeholder="Username" required></div>
                <div class="admin-form-group"><input type="number" name="currency_amount" placeholder="Amount" required min="1"></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Add</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Create User</h3>
            <form method="post"><input type="hidden" name="action" value="create_user">
                <div class="admin-form-group"><input type="text" name="new_username" placeholder="Username" required></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Create Account</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Announcement</h3>
            <form method="post">
                <div class="admin-form-group"><input type="text" name="ann" value="{ann}" placeholder="Announcement text..."></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Update</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Update Display Name</h3>
            <form method="post"><input type="hidden" name="action" value="update_display_name">
                <div class="admin-form-group"><input type="text" name="dn_user" placeholder="Username" required></div>
                <div class="admin-form-group"><input type="text" name="new_dn" placeholder="New display name" required></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Update</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Manage Admins</h3>
            <form method="post" style="margin-bottom:8px;"><input type="hidden" name="action" value="add_admin">
                <div class="admin-form-row"><input type="text" name="admin_username" placeholder="Username"><button type="submit" class="btn btn-primary">Add</button></div>
            </form>
            <form method="post"><input type="hidden" name="action" value="remove_admin">
                <div class="admin-form-row"><input type="text" name="remove_admin_username" placeholder="Username"><button type="submit" class="btn btn-danger">Remove</button></div>
            </form>
            {f'<div style="margin-top:12px;display:flex;flex-wrap:wrap;gap:4px;">{admin_tags}</div>' if current_admins else ''}
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Ban User</h3>
            <form method="post"><input type="hidden" name="action" value="ban">
                <div class="admin-form-group"><input type="text" name="ban_user" placeholder="Username" required></div>
                <div class="admin-form-group"><input type="text" name="ban_reason" placeholder="Reason" required></div>
                <div class="admin-form-row" style="margin-bottom:10px;">
                    <select name="ban_duration"><option value="hours">Hours</option><option value="days">Days</option><option value="weeks">Weeks</option><option value="permanent">Permanent</option></select>
                    <input type="number" name="ban_duration_value" placeholder="Amount" value="1" min="1">
                </div>
                <button type="submit" class="btn btn-danger" style="width:100%;">Ban User</button>
            </form>
        </div>
        <div class="card">
            <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Unban User</h3>
            <form method="post"><input type="hidden" name="action" value="unban">
                <div class="admin-form-group"><input type="text" name="unban_user" placeholder="Username" required></div>
                <button type="submit" class="btn btn-primary" style="width:100%;">Unban</button>
            </form>
        </div>
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Active Promo Codes</h3>
        {"<div class='table-container'><table><thead><tr><th>Code</th><th>Amount</th><th>Uses</th><th>Action</th></tr></thead><tbody>" + promo_rows + "</tbody></table></div>" if promo_codes else '<div class="empty-state" style="padding:20px;"><i class="fas fa-ticket"></i><h3>No promo codes</h3></div>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Pending Applications ({len(pending_apps)})</h3>
        {"".join([app_card(a) for a in pending_apps]) if pending_apps else '<div class="empty-state" style="padding:20px;"><i class="fas fa-inbox"></i><h3>No pending applications</h3></div>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">Processed Applications</h3>
        {"".join([app_card(a, show_actions=False) for a in processed_apps]) if processed_apps else '<div class="empty-state" style="padding:20px;"><i class="fas fa-check"></i><h3>None yet</h3></div>'}
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">User List</h3>
        <div class="table-container"><table><thead><tr><th>Username</th><th>Display Name</th><th>Status</th><th>Admin</th><th>Password</th><th>Coins</th><th>Last Online</th></tr></thead><tbody>{users_rows}</tbody></table></div>
    </div>
    <div class="card">
        <h3 style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.8px;color:var(--text-muted);margin-bottom:14px;">
            Reorder Games
            <span style="float:right; font-weight:400;">
                <input type="text" id="gameSearch" placeholder="Search games..." style="width:200px; padding:4px 8px; font-size:12px; background:var(--bg-input); border:1px solid var(--border); border-radius:4px; color:var(--text-primary);" oninput="filterGames()">
            </span>
        </h3>
        <div class="table-container">
            <table id="gamesTable">
                <thead><tr><th>Title</th><th>Creator</th><th>Position</th><th>Move To</th></tr></thead>
                <tbody>{games_rows}</tbody>
            </table>
        </div>
        {load_more}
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


application = app

if __name__ == '__main__':
    import sys
    debug_mode = '--debug' in sys.argv
    port = int(os.environ.get("PORT", 3000))
    print(f"Starting on port {port}...")
    app.run(debug=debug_mode, port=port, host='0.0.0.0')
