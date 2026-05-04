import os
import time
import secrets
from datetime import timedelta, datetime
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
from psycopg2.extras import RealDictCursor

### --- CONFIGURATION ---
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "DEVELOPMENT_KEY")
DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

### --- DATABASE HELPERS ---
def get_db():
    return psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)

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

### --- ORIGINAL EMERALD CSS ---
CSS = """
:root {
    --bg-primary: #0c0f15;
    --bg-secondary: #151a23;
    --bg-card: rgba(21, 26, 35, 0.7);
    --border-light: rgba(255, 255, 255, 0.06);
    --border-accent: rgba(45, 212, 191, 0.25);
    --accent-primary: #2dd4bf;
    --text-primary: #f1f5f9;
    --text-secondary: #94a3b8;
    --danger: #f87171;
    --sidebar-width: 280px;
    --header-height: 70px;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
    font-family: 'Inter', sans-serif;
    background: var(--bg-primary);
    color: var(--text-primary);
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
}
.header {
    background: rgba(12, 15, 21, 0.85);
    backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border-light);
    padding: 0 32px;
    height: var(--header-height);
    display: flex;
    align-items: center;
    justify-content: space-between;
    z-index: 100;
}
.logo { font-size: 24px; font-weight: 700; color: var(--accent-primary); }
.layout { display: flex; flex: 1; overflow: hidden; }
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
    padding: 12px 16px;
    color: var(--text-secondary);
    text-decoration: none;
    font-size: 15px;
    border-radius: 12px;
    margin-bottom: 4px;
    transition: 0.2s;
}
.nav-item:hover, .nav-item.active {
    background: rgba(45, 212, 191, 0.1);
    color: var(--accent-primary);
}
.main-content { flex: 1; overflow-y: auto; padding: 32px 40px; }
.card {
    background: var(--bg-card);
    backdrop-filter: blur(8px);
    border: 1px solid var(--border-light);
    border-radius: 24px;
    padding: 28px;
    margin-bottom: 24px;
}
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 24px; }
.game-card { overflow: hidden; padding: 0; cursor: pointer; transition: 0.3s; }
.game-card:hover { border-color: var(--accent-primary); transform: translateY(-2px); }
.media-preview { width: 100%; height: 160px; object-fit: cover; }
input, textarea, select {
    width: 100%; padding: 12px; background: rgba(15, 23, 31, 0.8);
    border: 1px solid var(--border-light); border-radius: 12px; color: white; margin-top: 8px;
}
.btn {
    padding: 10px 20px; border-radius: 40px; border: none; font-weight: 600;
    cursor: pointer; transition: 0.2s; text-decoration: none; display: inline-block;
}
.btn-primary { background: var(--accent-primary); color: #0c0f15; }
.btn-secondary { background: rgba(255, 255, 255, 0.05); color: white; border: 1px solid var(--border-light); }
.announcement {
    background: rgba(45, 212, 191, 0.05); color: var(--accent-primary);
    text-align: center; padding: 10px; font-size: 13px; border-bottom: 1px solid var(--border-light);
}
table { width: 100%; border-collapse: collapse; }
th { text-align: left; padding: 12px; color: var(--text-secondary); border-bottom: 2px solid var(--border-light); }
td { padding: 12px; border-bottom: 1px solid var(--border-light); }
"""

### --- LAYOUT HELPER ---
def get_layout(active):
    u = session.get('u')
    is_user_admin = is_admin(u)
    ann = get_setting("ann", "Welcome to the site!")
    
    sidebar_tabs = [("/", "Dashboard"), ("/games", "Games"), ("/create", "Create")]
    if is_user_admin:
        sidebar_tabs.insert(2, ("/admin", "Admin"))
    
    sidebar_html = "".join([
        f'<a href="{url}" class="nav-item {"active" if active == name else ""}">{name}</a>' 
        for url, name in sidebar_tabs
    ])
    
    return {
        "header": f'<div class="header"><div class="logo">✦ Nexus</div><div style="font-size:14px;">{u}</div></div>',
        "sidebar": f'<div class="sidebar">{sidebar_html}<div style="margin-top:20px; border-top:1px solid var(--border-light); padding-top:20px;"><a href="/logout" class="nav-item" style="color:var(--danger);">Logout</a></div></div>',
        "announcement": f'<div class="announcement">{ann}</div>' if ann else "",
        "css": CSS
    }

### --- ROUTES ---

@app.route('/')
def home():
    if 'u' not in session: return redirect(url_for('login'))
    l = get_layout("Dashboard")
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}
    <div class="main-content">
        <div class="card" style="text-align:center; max-width:600px; margin: 0 auto;">
            <h1 style="font-size:32px; margin-bottom:10px;">Welcome back!</h1>
            <p style="color:var(--text-secondary);">Your account is active. Explore or create games below.</p>
        </div>
    </div></div></body></html>""", **l)

@app.route('/games')
def games():
    if 'u' not in session: return redirect(url_for('login'))
    l = get_layout("Games")
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM games ORDER BY position ASC, id DESC;"); games_list = cur.fetchall()
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}
    <div class="main-content">
        <h2 style="margin-bottom:24px;">All Games</h2>
        <div class="grid">
            {% for g in games %}
            <div class="card game-card" onclick="location.href='/play/{{g.id}}'">
                <img src="{{g.thumb or default_thumb}}" class="media-preview">
                <div style="padding:16px;">
                    <div style="font-weight:600;">{{g.title}}</div>
                    <div style="color:var(--text-secondary); font-size:13px;">By {{g.creator}}</div>
                </div>
            </div>
            {% endfor %}
        </div>
    </div></div></body></html>""", **l, games=games_list, default_thumb=DEFAULT_GAME_THUMB)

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
    <div class="main-content">
        <div class="card"><h2>Publish Game</h2><form method="post">
            <label>Title</label><input name="t" required>
            <label>Thumb URL</label><input name="i">
            <label>R3F Code</label><textarea name="c" rows="12" required></textarea>
            <button type="submit" class="btn btn-primary" style="margin-top:20px;">Publish</button>
        </form></div>
    </div></div></body></html>""", **l)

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
        conn.commit(); return redirect(url_for('admin'))
    
    cur.execute("SELECT * FROM games ORDER BY position ASC;"); games = cur.fetchall()
    l = get_layout("Admin")
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}
    <div class="main-content">
        <div class="card"><h3>Notice</h3><form method="post"><input type="hidden" name="action" value="ann">
        <input name="val" placeholder="Update site notice..."><button type="submit" class="btn btn-primary" style="margin-top:10px;">Update</button></form></div>
        <div class="card"><h3>Game Order</h3><table>{% for g in games %}<tr><td>{{g.title}}</td><td>
        <form method="post"><input type="hidden" name="action" value="pos"><input type="hidden" name="gid" value="{{g.id}}">
        <input name="p" value="{{g.position}}" style="width:50px; margin:0;"><button type="submit" class="btn btn-primary" style="padding:5px 10px;">Set</button></form>
        </td></tr>{% endfor %}</table></div>
    </div></div></body></html>""", **l, games=games)

@app.route('/play/<int:gid>')
def play(gid):
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM games WHERE id = %s", (gid,)); game = cur.fetchone()
    return render_template_string("""<body style="margin:0; background:#000;"><a href="/games" style="position:fixed; top:20px; left:20px; color:#fff; z-index:10; background:rgba(0,0,0,0.5); padding:10px; border-radius:10px; text-decoration:none; font-family:sans-serif;">Exit</a><iframe srcdoc="{{c|e}}" style="width:100vw; height:100vh; border:none;" sandbox="allow-scripts allow-same-origin"></iframe></body>""", c=game['code'])

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        user = get_user(u)
        if user and user['p'] == p:
            session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:340px; text-align:center;"><h2>Login</h2><form method="post"><input name="u" placeholder="Username" required><input type="password" name="p" placeholder="Password" required><button type="submit" class="btn btn-primary" style="width:100%; margin-top:20px;">Enter</button></form><br><a href="/apply" style="color:var(--accent-primary); font-size:13px;">Create Account</a></div></body></html>""", css=CSS)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO users (username, p, display_name) VALUES (%s, %s, %s)", (u, p, u))
        conn.commit(); session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:340px; text-align:center;"><h2>Sign Up</h2><form method="post"><input name="u" placeholder="Username" required><input type="password" name="p" placeholder="Password" required><button type="submit" class="btn btn-primary" style="width:100%; margin-top:20px;">Join</button></form><br><a href="/login" style="color:var(--accent-primary); font-size:13px;">Back to Login</a></div></body></html>""", css=CSS)

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('login'))

application = app
