import os
import time
import secrets
import string
import hashlib
import requests
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from datetime import timedelta, datetime
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
from psycopg2.extras import RealDictCursor

### --- CONFIGURATION ---
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "CHANGE_ME")

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

# --- Database Helper Function ---
def get_db():
    return psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)

# --- User Helpers ---
def get_user(username):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM users WHERE username = %s;", (username,))
        user = cur.fetchone()
        return dict(user) if user else None
    finally:
        cur.close()
        conn.close()

def is_admin(username):
    user = get_user(username)
    return bool(user and user.get('is_admin', False))

def get_setting(key, default=""):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT value FROM settings WHERE key = %s;", (key,))
        row = cur.fetchone()
        return row['value'] if row else default
    finally:
        cur.close()
        conn.close()

### --- 100% ORIGINAL EMERALD UI CSS ---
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
    font-size: 16px;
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
    -webkit-backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border-light);
    padding: 0 32px;
    height: var(--header-height);
    display: flex;
    align-items: center;
    justify-content: space-between;
    position: sticky;
    top: 0;
    z-index: 100;
    animation: slideDown 0.4s ease;
}

@keyframes slideDown { from { transform: translateY(-100%); opacity: 0; } to { transform: translateY(0); opacity: 1; } }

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
    padding: 6px 16px 6px 12px;
    border-radius: 40px;
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid var(--border-light);
}

.announcement {
    background: linear-gradient(135deg, #0f2a2b, #0a1e1f);
    color: var(--accent-primary);
    text-align: center;
    padding: 10px;
    font-size: 13px;
    font-weight: 500;
    border-bottom: 1px solid rgba(45, 212, 191, 0.15);
}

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

.nav-item:hover, .nav-item.active {
    background: rgba(45, 212, 191, 0.1);
    color: var(--accent-primary);
}

.main-content {
    flex: 1;
    overflow-y: auto;
    padding: 32px 40px;
}

.card {
    background: var(--bg-card);
    backdrop-filter: blur(8px);
    border: 1px solid var(--border-light);
    border-radius: 24px;
    padding: 28px;
    margin-bottom: 24px;
    transition: var(--transition);
}

.card:hover {
    border-color: var(--border-accent);
}

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 24px; }

.game-card { cursor: pointer; overflow: hidden; padding: 0; }

.media-preview {
    width: 100%;
    height: 160px;
    object-fit: cover;
}

.media-title { font-size: 16px; font-weight: 600; padding: 16px 16px 8px 16px; }

.btn {
    padding: 10px 20px;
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
    margin-top: 6px;
}

table { width: 100%; border-collapse: collapse; margin-top: 16px; }
th { text-align: left; padding: 14px; border-bottom: 2px solid var(--border-light); color: var(--text-secondary); font-size: 13px; }
td { padding: 14px; border-bottom: 1px solid var(--border-light); }
"""

# --- Layout Wrapper ---
def get_layout(active):
    u = session.get('u')
    is_user_admin = is_admin(u)
    ann = get_setting("ann", "Welcome back to the Nexus.")
    
    header = f'''<div class="header"><div class="logo">✦ Nexus</div><div class="user-info"><span style="font-size:14px; font-weight:500;">{u}</span></div></div>'''
    
    sidebar_links = [("/", "Dashboard"), ("/games", "Games"), ("/create", "Create")]
    if is_user_admin:
        sidebar_links.insert(2, ("/admin", "Admin"))
        
    sidebar_html = "".join([f'<a href="{link[0]}" class="nav-item {"active" if active == link[1] else ""}"><span>{link[1]}</span></a>' for link in sidebar_links])
    
    sidebar = f'''<div class="sidebar">{sidebar_html}<div style="margin-top:20px; border-top:1px solid var(--border-light); padding-top:20px;"><a href="/logout" class="nav-item" style="color:var(--danger);">Logout</a></div></div>'''
    
    announcement = f'<div class="announcement">{ann}</div>' if ann else ""
    
    return {"header": header, "sidebar": sidebar, "announcement": announcement, "css": CSS}

### --- ROUTES ---

@app.route('/')
def home():
    if 'u' not in session: return redirect(url_for('login'))
    l = get_layout("Dashboard")
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}
    <div class="main-content">
        <div class="card" style="text-align:center; max-width:600px; margin:0 auto;">
            <h1 style="font-size:32px; margin-bottom:12px;">Welcome, {{session['u']}}</h1>
            <p style="color:var(--text-secondary);">Access granted. Use the sidebar to navigate through games and tools.</p>
        </div>
    </div></div></body></html>""", **l)

@app.route('/games')
def games():
    if 'u' not in session: return redirect(url_for('login'))
    l = get_layout("Games")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM games ORDER BY position ASC, id DESC;"); gs = cur.fetchall()
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}
    <div class="main-content">
        <h2 style="margin-bottom:24px;">Community Games</h2>
        <div class="grid">
            {% for g in gs %}
            <div class="card game-card" onclick="location.href='/play/{{g.id}}'">
                <img src="{{g.thumb or default_thumb}}" class="media-preview">
                <div class="media-title">{{g.title}}</div>
                <div style="padding:0 16px 16px 16px; color:var(--text-secondary); font-size:13px;">by {{g.creator}}</div>
            </div>
            {% endfor %}
        </div>
    </div></div></body></html>""", **l, gs=gs, default_thumb=DEFAULT_GAME_THUMB)

@app.route('/create', methods=['GET', 'POST'])
def create():
    if 'u' not in session: return redirect(url_for('login'))
    if request.method == 'POST':
        t, c, i = request.form.get('t'), request.form.get('c'), request.form.get('i') or DEFAULT_GAME_THUMB
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO games (title, creator, thumb, code) VALUES (%s, %s, %s, %s)", (t, session['u'], i, c))
        conn.commit(); return redirect(url_for('games'))
    l = get_layout("Create")
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}
    <div class="main-content"><div class="card">
        <h2>Submit New Game</h2>
        <form method="post"><label>Title</label><input name="t" required><label>Thumb URL</label><input name="i"><label>R3F Code</label><textarea name="c" rows="12" required></textarea>
        <button type="submit" class="btn btn-primary" style="margin-top:20px;">Publish</button></form>
    </div></div></div></body></html>""", **l)

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')): return redirect(url_for('home'))
    conn = get_db(); cur = conn.cursor()
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'ann':
            cur.execute("INSERT INTO settings (key, value) VALUES ('ann', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (request.form.get('val'),))
        elif action == 'pos':
            cur.execute("UPDATE games SET position = %s WHERE id = %s", (request.form.get('p'), request.form.get('gid')))
        elif action == 'ban':
            cur.execute("INSERT INTO bans (username, reason) VALUES (%s, %s) ON CONFLICT (username) DO NOTHING", (request.form.get('user'), "Admin Action"))
        conn.commit(); return redirect(url_for('admin'))
    
    cur.execute("SELECT * FROM games ORDER BY position ASC;"); gs = cur.fetchall()
    cur.execute("SELECT * FROM users;"); us = cur.fetchall()
    l = get_layout("Admin")
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}
    <div class="main-content">
        <div class="card"><h3>Site Notice</h3><form method="post"><input type="hidden" name="action" value="ann"><input name="val" placeholder="Notice text..."><button class="btn btn-primary" style="margin-top:10px;">Update</button></form></div>
        <div class="card"><h3>Manage Users</h3><table><thead><tr><th>User</th><th>Action</th></tr></thead>
        {% for u in us %}<tr><td>{{u.username}}</td><td><form method="post"><input type="hidden" name="action" value="ban"><input type="hidden" name="user" value="{{u.username}}"><button class="btn btn-danger" style="padding:5px 10px;">Ban</button></form></td></tr>{% endfor %}</table></div>
        <div class="card"><h3>Order Games</h3><table>{% for g in gs %}<tr><td>{{g.title}}</td><td><form method="post"><input type="hidden" name="action" value="pos"><input type="hidden" name="gid" value="{{g.id}}"><input name="p" value="{{g.position}}" style="width:50px;"><button class="btn btn-primary" style="padding:5px 10px;">Set</button></form></td></tr>{% endfor %}</table></div>
    </div></div></body></html>""", **l, gs=gs, us=us)

@app.route('/play/<int:gid>')
def play(gid):
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM games WHERE id = %s", (gid,)); g = cur.fetchone()
    return render_template_string("""<body style="margin:0; background:#000;"><a href="/games" style="position:fixed; top:20px; left:20px; color:#fff; z-index:10; background:rgba(0,0,0,0.5); padding:10px 20px; border-radius:40px; text-decoration:none; font-family:sans-serif; font-weight:600; border:1px solid rgba(255,255,255,0.2);">Exit</a><iframe srcdoc="{{c|e}}" style="width:100vw; height:100vh; border:none;" sandbox="allow-scripts allow-same-origin"></iframe></body>""", c=g['code'])

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        user = get_user(u)
        if user and user['p'] == p:
            session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:360px; text-align:center;"><h2>Login</h2><form method="post"><input name="u" placeholder="Username" required><input type="password" name="p" placeholder="Password" required><button type="submit" class="btn btn-primary" style="width:100%; margin-top:20px;">Sign In</button></form><br><a href="/apply" style="color:var(--accent-primary); font-size:13px;">Create Account</a></div></body></html>""", css=CSS)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO users (username, p, display_name) VALUES (%s, %s, %s)", (u, p, u))
        conn.commit(); session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:360px; text-align:center;"><h2>Join</h2><form method="post"><input name="u" placeholder="Username" required><input type="password" name="p" placeholder="Password" required><button type="submit" class="btn btn-primary" style="width:100%; margin-top:20px;">Sign Up</button></form><br><a href="/login" style="color:var(--accent-primary); font-size:13px;">Back to Login</a></div></body></html>""", css=CSS)

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('login'))

application = app
