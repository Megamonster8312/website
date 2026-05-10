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

# DDoS protection – simple request count per IP (no external dependency)
request_counts = defaultdict(list)
BLOCK_THRESHOLD = 60   # max requests per minute from one IP
BLOCK_WINDOW = 60      # seconds

@app.before_request
def block_ddos():
    # allow raw paste without limits
    if request.endpoint == 'raw_paste':
        return None

    ip = request.remote_addr or '127.0.0.1'
    now = time.time()

    # remove entries older than the window
    request_counts[ip] = [t for t in request_counts[ip] if now - t < BLOCK_WINDOW]

    if len(request_counts[ip]) >= BLOCK_THRESHOLD:
        return "Too many requests. Please slow down.", 429

    request_counts[ip].append(now)
    return None

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

GAME_CREATION_COST = 240
PASTE_CREATION_COST = 240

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
        cur.execute(
            "INSERT INTO promo_codes (code, amount, max_uses, uses, created_by, created_at) VALUES (%s, %s, %s, 0, %s, %s);",
            (code.upper(), amount, max_uses, created_by, time.time())
        )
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

def create_frame(creator, name, html_code, price):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO frames (creator, name, html_code, price, listed, created_at) VALUES (%s, %s, %s, %s, TRUE, %s) RETURNING id;",
            (creator, name, html_code, price, time.time())
        )
        frame_id = cur.fetchone()['id']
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

def buy_frame(buyer, frame_id):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT price, creator FROM frames WHERE id = %s AND listed = TRUE;", (frame_id,))
        frame = cur.fetchone()
        if not frame:
            return False
        price = frame['price']
        cur.execute("SELECT 1 FROM user_frames WHERE username = %s AND frame_id = %s;", (buyer, frame_id))
        if cur.fetchone():
            return False
        cur.execute("SELECT currency FROM users WHERE username = %s FOR UPDATE;", (buyer,))
        buyer_data = cur.fetchone()
        if not buyer_data or buyer_data['currency'] < price:
            return False
        cur.execute("UPDATE users SET currency = currency - %s WHERE username = %s;", (price, buyer))
        cur.execute("INSERT INTO user_frames (username, frame_id) VALUES (%s, %s);", (buyer, frame_id))
        cur.execute("UPDATE users SET currency = currency + %s WHERE username = %s;", (price, frame['creator']))
        conn.commit()
        return True
    finally:
        cur.close(); conn.close()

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
        return dict(cur.fetchone()) if cur.fetchone() else None
    finally:
        cur.close(); conn.close()

def get_user_frames(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT f.* FROM frames f JOIN user_frames uf ON f.id = uf.frame_id WHERE uf.username = %s ORDER BY f.created_at DESC;", (username,))
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()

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

def get_games_count():
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) as cnt FROM games;")
        return cur.fetchone()['cnt']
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
        cur.execute(
            "INSERT INTO settings (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;",
            (key, value)
        )
        conn.commit()
    finally:
        cur.close(); conn.close()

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
        cur.execute(
            "INSERT INTO pastes (id, creator, title, content, created_at, expires_at, privacy, password, views) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0);",
            (paste_id, creator, title, content, time.time(), expires_at, privacy, password)
        )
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
            cur.execute(
                "UPDATE pastes SET title=%s, content=%s, privacy=%s, expires_at=%s, password=%s WHERE id=%s;",
                (title, content, privacy, expires_at, hash_password(password) if password else None, paste_id)
            )
        else:
            cur.execute(
                "UPDATE pastes SET title=%s, content=%s, privacy=%s, expires_at=%s WHERE id=%s;",
                (title, content, privacy, expires_at, paste_id)
            )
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
        cur.execute(
            "SELECT * FROM pastes WHERE privacy IN ('public','unlisted') AND (expires_at = 0 OR expires_at > %s) ORDER BY created_at DESC LIMIT %s;",
            (int(time.time()), limit)
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()


### --- CSS (same as before, omitted for brevity – same large block) ---
CSS = """..."""  # Place your full CSS here (unchanged)

LIVE_JS = """..."""  # Same as before

FA = '<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">'
BASE = """<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">{fa}<style>{css}</style></head><body>{body}<script>{live}</script></body></html>"""

def render(body, extra_css=""):
    return BASE.format(fa=FA, css=CSS + extra_css, live=LIVE_JS, body=body)


### --- MIDDLEWARE ---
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


### --- ROUTES ---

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


# --- SHOP ROUTES ---
@app.route('/shop')
def shop():
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    frames = get_shop_frames()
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
    equipped_id = get_equipped_frame(u)
    equipped_id = equipped_id['id'] if equipped_id else None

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


# ── REDEEM ROUTE ──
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


@app.route('/games')
def games():
    if 'u' not in session:
        return redirect(url_for('login'))

    DEFAULT_THUMB = DEFAULT_GAME_THUMB
    DEFAULT_PFP   = DEFAULT_PROFILE_PIC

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
    const DEFAULT_PFP   = '{DEFAULT_PFP}';
    const LIMIT = 5;
    let offset = 0;
    let total  = 0;
    let query  = '';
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

    is_own_profile = current_user == name
    if request.method == 'POST' and is_own_profile:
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

    last_online_ts = target.get('last_online')
    last_online_str = format_last_online(last_online_ts)
    is_online = last_online_ts and (time.time() - float(last_online_ts)) < 180
    online_status = '<span style="color:var(--success);font-size:12px;font-weight:600;">Online</span>' if is_online else f'<span style="color:var(--text-muted);font-size:12px;">Last seen {last_online_str}</span>'

    about_text = target.get('about', '') or ''
    import html as html_module
    safe_about = html_module.escape(about_text)

    # Frame rendering
    equipped_frame = get_equipped_frame(name)
    frame_html = ''
    if equipped_frame:
        frame_code = equipped_frame['html_code'].replace('{avatar_url}', full_avatar)
        frame_html = f'''
        <div class="profile-avatar-wrap">
            <iframe srcdoc="{frame_code.replace('"', '&quot;')}" 
                    style="width:120px;height:120px;border:none;overflow:hidden;" sandbox="allow-same-origin"></iframe>
        </div>'''
    else:
        frame_html = f'''
        <div class="profile-avatar-wrap">
            <img src="{full_avatar}" class="profile-avatar" onerror="this.src='{DEFAULT_PROFILE_PIC}'">
        </div>'''

    if is_own_profile:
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
                    <div class="profile-meta-item"><i class="fas fa-circle" style="font-size:8px;color:{'var(--success)' if is_online else 'var(--text-muted)'};"></i> {online_status}</div>
                </div>
            </div>
        </div>
        {about_block}
    </div>'''
    return layout_page("Users", content)


# (continue with all remaining routes: /users, /link_roblox, /login, /reset_password, /banned, /apply, /application_status,
#  /create, /edit, /play, /chat, /api/messages, /send_message, /pastebin, /pastebin/create,
#  /paste/..., /admin, /logout – all copied exactly as in the previous full answer but without any @limiter decorators.)

# --- LOGIN ROUTE (no rate limiting) ---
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

# (then the rest of the routes: reset_password, banned, apply, application_status, create, play, chat, api/messages, send_message,
#  pastebin, pastebin/create, paste/view, edit, delete, raw, admin, logout. Include them exactly as before but remove any @limiter lines.)

# --- FINAL BOILERPLATE ---
application = app

if __name__ == '__main__':
    import sys
    debug_mode = '--debug' in sys.argv
    port = int(os.environ.get("PORT", 3000))
    print(f"Starting on port {port}...")
    app.run(debug=debug_mode, port=port, host='0.0.0.0')
