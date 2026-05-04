import os
import time
import secrets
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

### --- UI DESIGN (Glassmorphism Dark) ---
CSS = """
:root {
    --bg: #05070a;
    --glass: rgba(255, 255, 255, 0.03);
    --glass-border: rgba(255, 255, 255, 0.08);
    --accent: #2dd4bf;
    --text: #f1f5f9;
    --text-dim: #94a3b8;
}
body { margin: 0; font-family: 'Inter', sans-serif; background: var(--bg); color: var(--text); min-height: 100vh; overflow-x: hidden; }
.navbar { padding: 20px 40px; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--glass-border); background: rgba(0,0,0,0.2); backdrop-filter: blur(10px); }
.container { padding: 40px; max-width: 1200px; margin: 0 auto; }
.glass-card { background: var(--glass); backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); border: 1px solid var(--glass-border); border-radius: 20px; padding: 30px; transition: 0.3s; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 25px; }
.game-card { cursor: pointer; padding: 0; overflow: hidden; }
.game-card:hover { transform: translateY(-5px); border-color: var(--accent); }
.game-thumb { width: 100%; height: 160px; object-fit: cover; }
.game-info { padding: 15px; }
input, textarea { width: 100%; padding: 12px; background: rgba(0,0,0,0.3); border: 1px solid var(--glass-border); border-radius: 10px; color: white; margin-top: 5px; }
.btn { padding: 12px 24px; border: none; border-radius: 10px; background: var(--accent); color: #000; font-weight: 600; cursor: pointer; transition: 0.2s; text-decoration: none; display: inline-block; }
.btn-secondary { background: var(--glass); color: white; border: 1px solid var(--glass-border); }
"""

### --- ROUTES ---

@app.route('/')
def home():
    if 'u' not in session:
        return redirect(url_for('login'))
    games = get_all_games()
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>
        <div class="navbar">
            <div style="font-weight:700; font-size:20px;">✦ Nexus</div>
            <div>
                <a href="/create" class="btn" style="margin-right:10px;">Create</a>
                <a href="/logout" class="btn btn-secondary">Logout</a>
            </div>
        </div>
        <div class="container">
            <h2 style="margin-bottom:30px;">Dashboard</h2>
            <div class="grid">
                {% for g in games %}
                <div class="glass-card game-card" onclick="location.href='/play/{{g.id}}'">
                    <img src="{{g.thumb or default_thumb}}" class="game-thumb">
                    <div class="game-info">
                        <div style="font-weight:600;">{{g.title}}</div>
                        <div style="font-size:12px; color:var(--text-dim);">By {{g.creator}}</div>
                    </div>
                </div>
                {% endfor %}
            </div>
        </div>
    </body></html>
    """, css=CSS, games=games, default_thumb=DEFAULT_THUMB)

@app.route('/create', methods=['GET', 'POST'])
def create():
    if 'u' not in session: return redirect(url_for('login'))
    if request.method == 'POST':
        title = request.form.get('t')
        code = request.form.get('c')
        thumb = request.form.get('i') or DEFAULT_THUMB
        conn = get_db()
        cur = conn.cursor()
        cur.execute("INSERT INTO games (title, creator, thumb, code) VALUES (%s, %s, %s, %s)", 
                    (title, session['u'], thumb, code))
        conn.commit()
        return redirect(url_for('home'))
    
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body><div class="container"><div class="glass-card">
        <h2>Create R3F Game</h2>
        <form method="post">
            <label>Title</label><input name="t" required>
            <label>Thumbnail URL</label><input name="i">
            <label>Code (HTML/R3F/JS)</label><textarea name="c" rows="15" required></textarea>
            <div style="margin-top:20px;">
                <button type="submit" class="btn">Publish</button>
                <a href="/" class="btn btn-secondary">Cancel</a>
            </div>
        </form>
    </div></div></body></html>
    """, css=CSS)

@app.route('/play/<int:gid>')
def play(gid):
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM games WHERE id = %s", (gid,))
    game = cur.fetchone()
    if not game: return "Not found", 404
    
    return render_template_string("""
    <!DOCTYPE html><html><head>
    <style>body,html{margin:0;padding:0;height:100%;overflow:hidden;background:#000;}</style>
    </head><body>
        <div style="position:fixed;top:20px;left:20px;z-index:100;">
            <a href="/" style="background:rgba(255,255,255,0.1);padding:10px 20px;color:white;text-decoration:none;border-radius:10px;backdrop-filter:blur(10px);border:1px solid rgba(255,255,255,0.1);">Exit</a>
        </div>
        <iframe srcdoc="{{game.code|e}}" style="width:100%;height:100%;border:none;" sandbox="allow-scripts allow-same-origin"></iframe>
    </body></html>
    """, game=game)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        u, p = request.form.get('u', '').strip(), request.form.get('p', '').strip()
        if not u or not p: return "Error", 400
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO users (username, p, display_name) VALUES (%s, %s, %s)", (u, p, u))
        conn.commit()
        session['u'] = u
        return redirect(url_for('home'))
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body><div class="glass-card" style="width:350px; margin:auto; margin-top:100px;">
        <h2>Sign Up</h2><form method="post">
        <label>Username</label><input name="u" required>
        <label>Password</label><input type="password" name="p" required>
        <button type="submit" class="btn" style="width:100%; margin-top:20px;">Join</button>
        </form></div></body></html>""", css=CSS)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u', '').strip(), request.form.get('p', '').strip()
        user = get_user(u)
        if user and user['p'] == p:
            session['u'] = u
            return redirect(url_for('home'))
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body><div class="glass-card" style="width:350px; margin:auto; margin-top:100px;">
        <h2>Login</h2><form method="post">
        <label>Username</label><input name="u" required>
        <label>Password</label><input type="password" name="p" required>
        <button type="submit" class="btn" style="width:100%; margin-top:20px;">Enter</button>
        <p style="text-align:center;"><a href="/apply" style="font-size:12px;">Create Account</a></p>
        </form></div></body></html>""", css=CSS)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

application = app
