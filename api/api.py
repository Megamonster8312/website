import os
import time
from datetime import timedelta
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
from psycopg2.extras import RealDictCursor

### --- CONFIGURATION ---
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "DEVELOPMENT_KEY")
DEFAULT_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

### --- DATABASE HELPERS ---
def get_db():
    return psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)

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

def get_all_games():
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM games ORDER BY id DESC;")
        return cur.fetchall()
    finally:
        cur.close()
        conn.close()

### --- UI DESIGN (Glassmorphism Sidebar & Dark) ---
CSS = """
:root {
    --bg: #080a0f;
    --sidebar-bg: rgba(255, 255, 255, 0.02);
    --glass: rgba(255, 255, 255, 0.03);
    --glass-border: rgba(255, 255, 255, 0.08);
    --accent: #2dd4bf;
    --text: #f1f5f9;
    --text-dim: #94a3b8;
    --sidebar-width: 260px;
}

body { 
    margin: 0; 
    font-family: 'Inter', sans-serif; 
    background: var(--bg); 
    color: var(--text); 
    display: flex; 
    min-height: 100vh;
}

/* Sidebar Styling */
.sidebar {
    width: var(--sidebar-width);
    background: var(--sidebar-bg);
    backdrop-filter: blur(20px);
    border-right: 1px solid var(--glass-border);
    display: flex;
    flex-direction: column;
    padding: 30px 20px;
    position: fixed;
    height: 100vh;
}

.logo {
    font-size: 22px;
    font-weight: 800;
    margin-bottom: 40px;
    padding-left: 15px;
    color: var(--accent);
}

.nav-item {
    padding: 12px 15px;
    color: var(--text-dim);
    text-decoration: none;
    border-radius: 12px;
    margin-bottom: 8px;
    transition: 0.2s;
    display: block;
    font-weight: 500;
}

.nav-item:hover, .nav-item.active {
    background: var(--glass);
    color: var(--text);
    border: 1px solid var(--glass-border);
}

/* Main Content Area */
.main-content {
    margin-left: var(--sidebar-width);
    flex: 1;
    padding: 40px;
}

.glass-card {
    background: var(--glass);
    backdrop-filter: blur(12px);
    border: 1px solid var(--glass-border);
    border-radius: 20px;
    padding: 30px;
}

.grid { 
    display: grid; 
    grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); 
    gap: 20px; 
}

.game-card {
    cursor: pointer;
    overflow: hidden;
    transition: 0.3s;
}

.game-card:hover { transform: translateY(-5px); border-color: var(--accent); }
.game-thumb { width: 100%; height: 180px; object-fit: cover; border-radius: 12px; }

input, textarea { 
    width: 100%; 
    padding: 12px; 
    background: rgba(0,0,0,0.3); 
    border: 1px solid var(--glass-border); 
    border-radius: 10px; 
    color: white; 
    margin-top: 8px;
}

.btn { 
    padding: 12px 24px; 
    border: none; 
    border-radius: 10px; 
    background: var(--accent); 
    color: #000; 
    font-weight: 700; 
    cursor: pointer; 
    text-decoration: none;
}

/* Auth Screens */
.auth-center {
    display: flex;
    justify-content: center;
    align-items: center;
    width: 100%;
}
"""

def get_layout(active_tab):
    u = session.get('u')
    sidebar = f"""
    <div class="sidebar">
        <div class="logo">✦ Nexus</div>
        <a href="/" class="nav-item {'active' if active_tab == 'home' else ''}">Home</a>
        <a href="/create" class="nav-item {'active' if active_tab == 'create' else ''}">Create</a>
        <div style="margin-top: auto;">
            <div style="padding: 15px; font-size: 14px; color: var(--text-dim);">Logged in as: <b>{u}</b></div>
            <a href="/logout" class="nav-item" style="color: #f87171;">Logout</a>
        </div>
    </div>
    """
    return sidebar

### --- ROUTES ---

@app.route('/')
def home():
    if 'u' not in session: return redirect(url_for('login'))
    games = get_all_games()
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>
        {{ sidebar|safe }}
        <div class="main-content">
            <h1 style="margin-bottom: 30px;">Dashboard</h1>
            <div class="grid">
                {% for g in games %}
                <div class="glass-card game-card" onclick="location.href='/play/{{g.id}}'">
                    <img src="{{g.thumb or default_thumb}}" class="game-thumb">
                    <div style="padding-top:15px;">
                        <div style="font-weight:600; font-size:18px;">{{g.title}}</div>
                        <div style="color:var(--text-dim); font-size:14px;">By {{g.creator}}</div>
                    </div>
                </div>
                {% endfor %}
            </div>
        </div>
    </body></html>
    """, css=CSS, sidebar=get_layout('home'), games=games, default_thumb=DEFAULT_THUMB)

@app.route('/create', methods=['GET', 'POST'])
def create():
    if 'u' not in session: return redirect(url_for('login'))
    if request.method == 'POST':
        title, code, thumb = request.form.get('t'), request.form.get('c'), request.form.get('i') or DEFAULT_THUMB
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO games (title, creator, thumb, code) VALUES (%s, %s, %s, %s)", 
                    (title, session['u'], thumb, code))
        conn.commit(); return redirect(url_for('home'))
    
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>
        {{ sidebar|safe }}
        <div class="main-content">
            <div class="glass-card" style="max-width: 800px;">
                <h2>Create New Game</h2>
                <form method="post">
                    <label>Game Title</label><input name="t" required>
                    <label>Thumbnail URL</label><input name="i" placeholder="https://...">
                    <label>Code (HTML/R3F/JS)</label><textarea name="c" rows="15" required placeholder="Paste your R3F logic here..."></textarea>
                    <button type="submit" class="btn" style="margin-top:20px;">Publish Game</button>
                </form>
            </div>
        </div>
    </body></html>
    """, css=CSS, sidebar=get_layout('create'))

@app.route('/play/<int:gid>')
def play(gid):
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM games WHERE id = %s", (gid,))
    game = cur.fetchone()
    if not game: return "Game not found", 404
    
    return render_template_string("""
    <!DOCTYPE html><html><head>
    <style>body,html{margin:0;padding:0;height:100%;overflow:hidden;background:#000;}</style>
    </head><body>
        <div style="position:fixed;top:20px;left:20px;z-index:100;">
            <a href="/" style="background:rgba(255,255,255,0.1);padding:10px 20px;color:white;text-decoration:none;border-radius:10px;backdrop-filter:blur(10px);border:1px solid rgba(255,255,255,0.1);font-family:sans-serif;font-size:14px;">Exit</a>
        </div>
        <iframe srcdoc="{{game.code|e}}" style="width:100%;height:100%;border:none;" sandbox="allow-scripts allow-same-origin"></iframe>
    </body></html>
    """, game=game)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u', '').strip(), request.form.get('p', '').strip()
        user = get_user(u)
        if user and user['p'] == p:
            session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body class="auth-center"><div class="glass-card" style="width:380px;">
        <h2>Login</h2><form method="post">
        <label>Username</label><input name="u" required>
        <label>Password</label><input type="password" name="p" required>
        <button type="submit" class="btn" style="width:100%; margin-top:20px;">Sign In</button>
        <p style="text-align:center;"><a href="/apply" style="font-size:14px; color:var(--accent);">No account? Sign up</a></p>
    </form></div></body></html>""", css=CSS)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        u, p = request.form.get('u', '').strip(), request.form.get('p', '').strip()
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO users (username, p, display_name) VALUES (%s, %s, %s)", (u, p, u))
        conn.commit(); session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body class="auth-center"><div class="glass-card" style="width:380px;">
        <h2>Join Community</h2><form method="post">
        <label>Username</label><input name="u" required>
        <label>Password</label><input type="password" name="p" required>
        <button type="submit" class="btn" style="width:100%; margin-top:20px;">Register</button>
        <p style="text-align:center;"><a href="/login" style="font-size:14px; color:var(--accent);">Back to Login</a></p>
    </form></div></body></html>""", css=CSS)

@app.route('/logout')
def logout():
    session.clear(); return redirect(url_for('login'))

application = app
