import os
import time
import secrets
import string
import requests
import hashlib
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from datetime import timedelta, datetime
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
from psycopg2.extras import RealDictCursor

### --- CONFIGURATION ---
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "DEVELOPMENT_KEY")

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

# --- Database Helper Function ---
def get_db():
    return psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)

# --- Helper Functions ---
def get_user(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM users WHERE username = %s;", (username,))
        user = cur.fetchone()
        return dict(user) if user else None
    finally:
        cur.close(); conn.close()

def is_admin(username):
    user = get_user(username)
    return bool(user and user.get('is_admin', False))

def get_setting(key, default=""):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT value FROM settings WHERE key = %s;", (key,))
        row = cur.fetchone()
        return row['value'] if row else default
    finally:
        cur.close(); conn.close()

def get_roblox_avatar_url(username):
    if not username: return DEFAULT_PROFILE_PIC
    try:
        u_res = requests.post("https://users.roblox.com/v1/usernames/users", 
                              json={"usernames": [username], "excludeBannedUsers": True}, timeout=5)
        user_data = u_res.json()
        if 'data' not in user_data or len(user_data['data']) == 0: return DEFAULT_PROFILE_PIC
        uid = user_data['data'][0]['id']
        t_res = requests.get(f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false", timeout=5)
        thumb_data = t_res.json()
        return thumb_data['data'][0]['imageUrl'] if 'data' in thumb_data else DEFAULT_PROFILE_PIC
    except: return DEFAULT_PROFILE_PIC

### --- 100% PURITY EMERALD UI CSS ---
CSS = """
:root {
    --bg-primary: #0c0f15;
    --bg-secondary: #151a23;
    --bg-card: rgba(21, 26, 35, 0.7);
    --border-light: rgba(255, 255, 255, 0.06);
    --border-accent: rgba(45, 212, 191, 0.25);
    --accent-primary: #2dd4bf;
    --accent-secondary: #14b8a6;
    --text-primary: #f1f5f9;
    --text-secondary: #94a3b8;
    --danger: #f87171;
    --success: #4ade80;
    --warning: #fbbf24;
    --sidebar-width: 280px;
    --header-height: 70px;
    --transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
}

* { margin: 0; padding: 0; box-sizing: border-box; }

body {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    background: var(--bg-primary);
    color: var(--text-primary);
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    position: relative;
}

body::before {
    content: '';
    position: fixed;
    inset: 0;
    background: radial-gradient(circle at 20% 30%, rgba(45, 212, 191, 0.08) 0%, transparent 40%),
                radial-gradient(circle at 80% 70%, rgba(20, 184, 166, 0.06) 0%, transparent 40%);
    pointer-events: none;
    z-index: 0;
    animation: bgPulse 15s ease infinite alternate;
}

@keyframes bgPulse { 0% { opacity: 0.5; } 100% { opacity: 1; } }

.header {
    background: rgba(12, 15, 21, 0.85);
    backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border-light);
    padding: 0 32px;
    height: var(--header-height);
    display: flex;
    align-items: center;
    justify-content: space-between;
    position: sticky;
    top: 0;
    z-index: 100;
}

.logo {
    font-size: 24px;
    font-weight: 700;
    letter-spacing: -0.5px;
    background: linear-gradient(135deg, #fff, var(--accent-primary));
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
}

.user-info {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 6px 16px;
    border-radius: 40px;
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid var(--border-light);
    cursor: pointer;
    transition: var(--transition);
}

.user-info:hover { background: rgba(45, 212, 191, 0.1); border-color: var(--border-accent); }

.user-avatar { width: 32px; height: 32px; border-radius: 50%; object-fit: cover; border: 1px solid var(--accent-primary); }

.layout { display: flex; flex: 1; overflow: hidden; position: relative; z-index: 1; }

.sidebar {
    width: var(--sidebar-width);
    background: rgba(12, 15, 21, 0.9);
    backdrop-filter: blur(12px);
    border-right: 1px solid var(--border-light);
    padding: 24px 12px;
    overflow-y: auto;
}

.nav-item {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 12px 16px;
    color: var(--text-secondary);
    text-decoration: none;
    font-size: 15px;
    font-weight: 500;
    border-radius: 12px;
    margin-bottom: 4px;
    transition: var(--transition);
}

.nav-item:hover, .nav-item.active { background: rgba(45, 212, 191, 0.1); color: var(--accent-primary); }

.nav-item i { width: 20px; font-size: 18px; text-align: center; }

.main-content { flex: 1; overflow-y: auto; padding: 32px 40px; }

.card {
    background: var(--bg-card);
    backdrop-filter: blur(8px);
    border: 1px solid var(--border-light);
    border-radius: 24px;
    padding: 28px;
    margin-bottom: 24px;
    animation: fadeIn 0.4s ease;
}

@keyframes fadeIn { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 24px; }

.game-card { cursor: pointer; overflow: hidden; padding: 0; transition: var(--transition); }
.game-card:hover { border-color: var(--border-accent); transform: translateY(-2px); }

.media-preview { width: 100%; height: 160px; object-fit: cover; border-bottom: 1px solid var(--border-light); }

.btn {
    padding: 12px 24px;
    border: none;
    border-radius: 40px;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    transition: var(--transition);
    display: inline-flex;
    align-items: center;
    gap: 8px;
    text-decoration: none;
}

.btn-primary { background: var(--accent-primary); color: #0c0f15; }
.btn-secondary { background: rgba(255, 255, 255, 0.05); color: var(--text-primary); border: 1px solid var(--border-light); }
.btn-danger { background: var(--danger); color: white; }

input, textarea, select {
    width: 100%;
    padding: 12px 16px;
    background: rgba(15, 23, 31, 0.8);
    border: 1px solid var(--border-light);
    border-radius: 12px;
    color: white;
    font-size: 14px;
    margin-top: 8px;
    font-family: inherit;
}

input:focus { outline: none; border-color: var(--accent-primary); }

table { width: 100%; border-collapse: collapse; }
th { text-align: left; padding: 14px; color: var(--text-secondary); border-bottom: 2px solid var(--border-light); font-size: 13px; text-transform: uppercase; }
td { padding: 14px; border-bottom: 1px solid var(--border-light); }

.admin-badge { background: var(--accent-primary); color: #000; padding: 2px 8px; border-radius: 10px; font-size: 10px; font-weight: 800; margin-left: 8px; }
"""

# --- Middleware ---
@app.before_request
def security_check():
    u = session.get('u')
    public = ['login', 'apply', 'static', 'logout']
    if request.endpoint in public or not u: return None
    user = get_user(u)
    if user and not user.get('rbx') and request.endpoint != 'link_roblox':
        return redirect(url_for('link_roblox'))

# --- Layout Wrapper ---
def get_layout(active):
    u = session.get('u'); user_data = get_user(u)
    pfp = get_roblox_avatar_url(user_data.get('rbx')) if user_data else DEFAULT_PROFILE_PIC
    is_user_admin = is_admin(u)
    ann = get_setting("ann", "")
    
    header = f'''<div class="header"><div class="logo">✦ Nexus</div><div class="user-info" onclick="location.href='/profile/{u}'"><img src="{pfp}" class="user-avatar"><span>{u}</span></div></div>'''
    
    links = [("/", "Dashboard", "fa-home"), ("/games", "Games", "fa-gamepad"), ("/users", "Users", "fa-users"), ("/create", "Create", "fa-plus")]
    if is_user_admin: links.insert(2, ("/admin", "Admin", "fa-crown"))
    
    sidebar_html = "".join([f'<a href="{l[0]}" class="nav-item {"active" if active == l[1] else ""}"><i class="fas {l[2]}"></i><span>{l[1]}</span></a>' for l in links])
    sidebar = f'<div class="sidebar">{sidebar_html}<div style="margin-top:auto; border-top:1px solid var(--border-light); padding-top:20px;"><a href="/logout" class="nav-item" style="color:var(--danger);"><i class="fas fa-sign-out-alt"></i><span>Logout</span></a></div></div>'
    
    announcement = f'<div style="background:rgba(45,212,191,0.05); color:var(--accent-primary); text-align:center; padding:10px; font-size:13px; border-bottom:1px solid var(--border-light); font-weight:500;"><i class="fas fa-bullhorn"></i> {ann}</div>' if ann else ""
    
    return {"header": header, "sidebar": sidebar, "announcement": announcement, "css": CSS}

### --- ROUTES ---

@app.route('/')
def home():
    if 'u' not in session: return redirect(url_for('login'))
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card" style="text-align:center; max-width:700px; margin:0 auto;"><h1>Welcome to the Nexus</h1><p style="color:var(--text-secondary); margin-top:15px; line-height:1.6;">Your portal is active. Explore community creations, manage your projects, or connect with other users in the network.</p></div></div></div></body></html>""", **get_layout("Dashboard"))

@app.route('/link_roblox', methods=['GET', 'POST'])
def link_roblox():
    if 'u' not in session: return redirect(url_for('login'))
    if request.method == 'POST':
        rbx = request.form.get('rbx_user', '').strip()
        conn = get_db(); cur = conn.cursor()
        cur.execute("UPDATE users SET rbx = %s WHERE username = %s;", (rbx, session['u']))
        conn.commit(); return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:400px; text-align:center;"><i class="fab fa-roblox" style="font-size:48px; color:var(--accent-primary); margin-bottom:20px;"></i><h2>Identity Link</h2><p style="color:var(--text-secondary); margin-bottom:20px;">Link your Roblox account to finalize your profile.</p><form method="post"><input name="rbx_user" placeholder="Roblox Username" required><button type="submit" class="btn btn-primary" style="width:100%; margin-top:20px;">Finalize</button></form></div></body></html>""", css=CSS)

@app.route('/games')
def games():
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor(); cur.execute("SELECT * FROM games ORDER BY position ASC;"); gs = cur.fetchall()
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><h2 style="margin-bottom:25px;"><i class="fas fa-gamepad"></i> Explore Games</h2><div class="grid">{% for g in gs %}<div class="card game-card" onclick="location.href='/play/{{g.id}}'"><img src="{{g.thumb or default_thumb}}" class="media-preview"><div style="padding:16px;"><strong>{{g.title}}</strong><div style="color:var(--text-secondary); font-size:12px; margin-top:4px;">by {{g.creator}}</div></div></div>{% endfor %}</div></div></div></body></html>""", **get_layout("Games"), gs=gs, default_thumb=DEFAULT_GAME_THUMB)

@app.route('/users')
def users():
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor(); cur.execute("SELECT * FROM users;"); users_list = cur.fetchall()
    processed = []
    for u in users_list:
        processed.append({**u, 'pfp': get_roblox_avatar_url(u.get('rbx'))})
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><h2><i class="fas fa-users"></i> Community</h2><div class="grid">{% for u in users_list %}<div class="card game-card" onclick="location.href='/profile/{{u.username}}'"><div style="padding:20px; text-align:center;"><img src="{{u.pfp}}" style="width:80px; height:80px; border-radius:50%; border:2px solid var(--accent-primary); margin-bottom:12px;"><h4 style="margin-bottom:4px;">{{u.username}}</h4>{% if u.is_admin %}<span class="admin-badge">Admin</span>{% endif %}</div></div>{% endfor %}</div></div></div></body></html>""", **get_layout("Users"), users_list=processed)

@app.route('/profile/<name>')
def profile(name):
    if 'u' not in session: return redirect(url_for('login'))
    target = get_user(name)
    if not target: return "404", 404
    pfp = get_roblox_avatar_url(target.get('rbx'))
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card" style="display:flex; align-items:center; gap:32px;"><img src="{{pfp}}" style="width:140px; height:140px; border-radius:50%; border:4px solid var(--accent-primary);"><div><h1 style="margin-bottom:8px;">{{name}} {% if is_adm %}<span class="admin-badge">Admin</span>{% endif %}</h1><p style="color:var(--text-secondary);"><i class="fab fa-roblox"></i> Roblox: <strong>{{rbx}}</strong></p></div></div></div></div></body></html>""", **get_layout("Users"), name=name, pfp=pfp, rbx=target.get('rbx', 'Unlinked'), is_adm=target.get('is_admin'))

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')): return redirect(url_for('home'))
    conn = get_db(); cur = conn.cursor()
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'ann': cur.execute("INSERT INTO settings (key, value) VALUES ('ann', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (request.form.get('val'),))
        elif action == 'pos': cur.execute("UPDATE games SET position = %s WHERE id = %s", (request.form.get('p'), request.form.get('gid')))
        elif action == 'promote': cur.execute("UPDATE users SET is_admin = TRUE WHERE username = %s", (request.form.get('user'),))
        conn.commit(); return redirect(url_for('admin'))
    cur.execute("SELECT * FROM games ORDER BY position ASC;"); gs = cur.fetchall()
    cur.execute("SELECT * FROM users;"); us = cur.fetchall()
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><h2><i class="fas fa-crown"></i> Admin Terminal</h2>
    <div class="card"><h3>System Notice</h3><form method="post"><input type="hidden" name="action" value="ann"><input name="val" placeholder="Notice content..."><button class="btn btn-primary" style="margin-top:15px;">Broadcast</button></form></div>
    <div class="card"><h3>User Database</h3><table><thead><tr><th>User</th><th>Access</th></tr></thead>{% for u in us %}<tr><td>{{u.username}}</td><td>{% if not u.is_admin %}<form method="post"><input type="hidden" name="action" value="promote"><input type="hidden" name="user" value="{{u.username}}"><button class="btn btn-secondary" style="padding:6px 15px; font-size:12px;">Grant Admin</button></form>{% else %}<span class="admin-badge">Admin</span>{% endif %}</td></tr>{% endfor %}</table></div>
    <div class="card"><h3>Curation</h3><table><thead><tr><th>Title</th><th>Order</th></tr></thead>{% for g in gs %}<tr><td>{{g.title}}</td><td><form method="post"><input type="hidden" name="action" value="pos"><input type="hidden" name="gid" value="{{g.id}}"><input name="p" value="{{g.position}}" style="width:60px; margin:0;"><button class="btn btn-primary" style="padding:6px 15px; font-size:12px;">Set</button></form></td></tr>{% endfor %}</table></div>
    </div></div></body></html>""", **get_layout("Admin"), gs=gs, us=us)

@app.route('/create', methods=['GET', 'POST'])
def create():
    if 'u' not in session: return redirect(url_for('login'))
    if request.method == 'POST':
        t, c, i = request.form.get('t'), request.form.get('c'), request.form.get('i') or DEFAULT_GAME_THUMB
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO games (title, creator, thumb, code) VALUES (%s, %s, %s, %s)", (t, session['u'], i, c))
        conn.commit(); return redirect(url_for('games'))
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card"><h2><i class="fas fa-plus"></i> New Creation</h2><form method="post"><label>Title</label><input name="t" required><label>Thumbnail URL</label><input name="i"><label>R3F Code</label><textarea name="c" rows="12" required></textarea><button class="btn btn-primary" style="margin-top:20px;">Deploy</button></form></div></div></div></body></html>""", **get_layout("Create"))

@app.route('/play/<int:gid>')
def play(gid):
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor(); cur.execute("SELECT * FROM games WHERE id = %s", (gid,)); g = cur.fetchone()
    return render_template_string("""<body style="margin:0; background:#000;"><a href="/games" style="position:fixed; top:20px; left:20px; color:#fff; z-index:10; background:rgba(0,0,0,0.5); padding:10px 25px; border-radius:40px; text-decoration:none; font-family:sans-serif; font-weight:600; border:1px solid rgba(255,255,255,0.2);"><i class="fas fa-arrow-left"></i> Exit</a><iframe srcdoc="{{c|e}}" style="width:100vw; height:100vh; border:none;" sandbox="allow-scripts allow-same-origin"></iframe></body>""", c=g['code'])

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        user = get_user(u)
        if user and user['p'] == p: session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:360px; text-align:center;"><div style="font-size:40px; color:var(--accent-primary); margin-bottom:15px;"><i class="fas fa-gem"></i></div><h2>Nexus Login</h2><form method="post"><input name="u" placeholder="Username" required><input type="password" name="p" placeholder="Password" required><button type="submit" class="btn btn-primary" style="width:100%; margin-top:20px;">Access</button></form><br><a href="/apply" style="color:var(--accent-primary); font-size:13px; text-decoration:none;">Create Credentials</a></div></body></html>""", css=CSS)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO users (username, p, display_name) VALUES (%s, %s, %s)", (u, p, u))
        conn.commit(); session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:360px; text-align:center;"><h2>Join Nexus</h2><form method="post"><input name="u" placeholder="Desired Username" required><input type="password" name="p" placeholder="Password" required><button type="submit" class="btn btn-primary" style="width:100%; margin-top:20px;">Register</button></form><br><a href="/login" style="color:var(--accent-primary); font-size:13px; text-decoration:none;">Existing User?</a></div></body></html>""", css=CSS)

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('login'))

application = app
