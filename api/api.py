import os
import time
from datetime import timedelta, datetime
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

def set_setting(key, value):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("INSERT INTO settings (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;", (key, value))
        conn.commit()
    finally:
        cur.close(); conn.close()

### --- UI DESIGN ---
CSS = """
:root {
    --bg: #080a0f;
    --sidebar-bg: rgba(255, 255, 255, 0.02);
    --glass: rgba(255, 255, 255, 0.03);
    --glass-border: rgba(255, 255, 255, 0.08);
    --accent: #2dd4bf;
    --danger: #f87171;
    --text: #f1f5f9;
    --text-dim: #94a3b8;
    --sidebar-width: 260px;
}
body { margin: 0; font-family: 'Inter', sans-serif; background: var(--bg); color: var(--text); display: flex; min-height: 100vh; }
.sidebar { width: var(--sidebar-width); background: var(--sidebar-bg); backdrop-filter: blur(20px); border-right: 1px solid var(--glass-border); display: flex; flex-direction: column; padding: 30px 20px; position: fixed; height: 100vh; }
.logo { font-size: 22px; font-weight: 800; margin-bottom: 40px; padding-left: 15px; color: var(--accent); }
.nav-item { padding: 12px 15px; color: var(--text-dim); text-decoration: none; border-radius: 12px; margin-bottom: 8px; transition: 0.2s; display: block; font-weight: 500; }
.nav-item:hover, .nav-item.active { background: var(--glass); color: var(--text); border: 1px solid var(--glass-border); }
.main-content { margin-left: var(--sidebar-width); flex: 1; padding: 40px; }
.glass-card { background: var(--glass); backdrop-filter: blur(12px); border: 1px solid var(--glass-border); border-radius: 20px; padding: 30px; margin-bottom: 20px; }
.announcement { background: rgba(45, 212, 191, 0.1); border: 1px solid var(--accent); padding: 12px; border-radius: 12px; margin-bottom: 20px; color: var(--accent); font-size: 14px; }
table { width: 100%; border-collapse: collapse; margin-top: 15px; }
th { text-align: left; color: var(--text-dim); font-size: 13px; padding: 10px; border-bottom: 1px solid var(--glass-border); }
td { padding: 12px 10px; border-bottom: 1px solid var(--glass-border); font-size: 14px; }
input, textarea, select { width: 100%; padding: 12px; background: rgba(0,0,0,0.3); border: 1px solid var(--glass-border); border-radius: 10px; color: white; margin-top: 8px; }
.btn { padding: 12px 24px; border: none; border-radius: 10px; background: var(--accent); color: #000; font-weight: 700; cursor: pointer; text-decoration: none; display: inline-block; }
.btn-danger { background: var(--danger); color: white; }
.auth-center { display: flex; justify-content: center; align-items: center; width: 100%; height: 100vh; }
"""

def get_layout(active_tab):
    u = session.get('u')
    admin_link = f'<a href="/admin" class="nav-item {"active" if active_tab == "admin" else ""}"><span style="color:var(--accent);">★</span> Admin</a>' if is_admin(u) else ""
    return f"""
    <div class="sidebar">
        <div class="logo">✦ Nexus</div>
        <a href="/" class="nav-item {'active' if active_tab == 'home' else ''}">Dashboard</a>
        <a href="/create" class="nav-item {'active' if active_tab == 'create' else ''}">Create</a>
        {admin_link}
        <div style="margin-top: auto;">
            <div style="padding: 15px; font-size: 13px; color: var(--text-dim);">User: <b>{u}</b></div>
            <a href="/logout" class="nav-item" style="color: var(--danger);">Logout</a>
        </div>
    </div>
    """

### --- ROUTES ---

@app.route('/')
def home():
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM games ORDER BY position ASC, id DESC;"); games = cur.fetchall()
    ann = get_setting("ann", "Welcome to the Nexus.")
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{ sidebar|safe }}
        <div class="main-content">
            {% if ann %}<div class="announcement"><b>Notice:</b> {{ann}}</div>{% endif %}
            <h1 style="margin-bottom:30px;">Available Games</h1>
            <div style="display:grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap:20px;">
                {% for g in games %}
                <div class="glass-card" style="cursor:pointer; padding:0; overflow:hidden;" onclick="location.href='/play/{{g.id}}'">
                    <img src="{{g.thumb or default_thumb}}" style="width:100%; height:160px; object-fit:cover;">
                    <div style="padding:15px;">
                        <div style="font-weight:600;">{{g.title}}</div>
                        <div style="font-size:12px; color:var(--text-dim);">by {{g.creator}}</div>
                    </div>
                </div>
                {% endfor %}
            </div>
        </div>
    </body></html>
    """, css=CSS, sidebar=get_layout('home'), games=games, ann=ann, default_thumb=DEFAULT_THUMB)

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')): return redirect(url_for('home'))
    conn = get_db(); cur = conn.cursor()
    
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'announcement':
            set_setting("ann", request.form.get('ann_text'))
        elif action == 'ban':
            target = request.form.get('user')
            cur.execute("INSERT INTO bans (username, reason) VALUES (%s, %s) ON CONFLICT (username) DO NOTHING;", (target, "Banned by Admin"))
        elif action == 'unban':
            cur.execute("DELETE FROM bans WHERE username = %s;", (request.form.get('user'),))
        elif action == 'promote':
            cur.execute("UPDATE users SET is_admin = TRUE WHERE username = %s;", (request.form.get('user'),))
        elif action == 'reorder':
            cur.execute("UPDATE games SET position = %s WHERE id = %s;", (request.form.get('pos'), request.form.get('gid')))
        conn.commit()
        return redirect(url_for('admin'))

    cur.execute("SELECT * FROM users;"); users = cur.fetchall()
    cur.execute("SELECT * FROM games ORDER BY position ASC;"); games = cur.fetchall()
    cur.execute("SELECT username FROM bans;"); banned = [r['username'] for r in cur.fetchall()]
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{ sidebar|safe }}
        <div class="main-content">
            <h2>Admin Control</h2>
            <div class="glass-card">
                <h3>Global Announcement</h3>
                <form method="post"><input type="hidden" name="action" value="announcement">
                <input name="ann_text" placeholder="Update site-wide notice..." value="{{ann}}"><br><br>
                <button type="submit" class="btn">Update Notice</button></form>
            </div>
            <div class="glass-card">
                <h3>User Management</h3>
                <table><thead><tr><th>User</th><th>Role</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>{% for u in users %}
                <tr><td>{{u.username}}</td><td>{{ 'Admin' if u.is_admin else 'User' }}</td>
                <td>{{ 'Banned' if u.username in banned else 'Active' }}</td>
                <td>
                    <form method="post" style="display:inline;"><input type="hidden" name="user" value="{{u.username}}">
                    {% if u.username not in banned %}<button name="action" value="ban" class="btn btn-danger" style="padding:5px 10px; font-size:12px;">Ban</button>
                    {% else %}<button name="action" value="unban" class="btn" style="padding:5px 10px; font-size:12px;">Unban</button>{% endif %}
                    {% if not u.is_admin %}<button name="action" value="promote" class="btn" style="padding:5px 10px; font-size:12px; background:#fbbf24;">Promote</button>{% endif %}
                    </form>
                </td></tr>{% endfor %}</tbody></table>
            </div>
            <div class="glass-card">
                <h3>Game Management</h3>
                <table><thead><tr><th>Title</th><th>Position</th><th>Update</th></tr></thead>
                <tbody>{% for g in games %}
                <tr><td>{{g.title}}</td>
                <form method="post"><td><input type="hidden" name="gid" value="{{g.id}}"><input type="hidden" name="action" value="reorder">
                <input type="number" name="pos" value="{{g.position}}" style="width:60px; margin:0;"></td>
                <td><button type="submit" class="btn" style="padding:5px 10px; font-size:12px;">Set</button></td></form></tr>{% endfor %}</tbody></table>
            </div>
        </div>
    </body></html>
    """, css=CSS, sidebar=get_layout('admin'), users=users, games=games, banned=banned, ann=get_setting("ann"))

@app.route('/play/<int:gid>')
def play(gid):
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM games WHERE id = %s", (gid,)); game = cur.fetchone()
    if not game: return "404", 404
    return render_template_string("""
    <!DOCTYPE html><html><body style="margin:0; background:#000;">
    <div style="position:fixed;top:15px;left:15px;z-index:99;"><a href="/" style="color:#fff; text-decoration:none; background:rgba(255,255,255,0.1); padding:8px 15px; border-radius:8px; font-family:sans-serif;">Exit</a></div>
    <iframe srcdoc="{{game.code|e}}" style="width:100vw; height:100vh; border:none;" sandbox="allow-scripts allow-same-origin"></iframe>
    </body></html>""", game=game)

@app.route('/create', methods=['GET', 'POST'])
def create():
    if 'u' not in session: return redirect(url_for('login'))
    if request.method == 'POST':
        t, c, i = request.form.get('t'), request.form.get('c'), request.form.get('i') or DEFAULT_THUMB
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO games (title, creator, thumb, code) VALUES (%s, %s, %s, %s)", (t, session['u'], i, c))
        conn.commit(); return redirect(url_for('home'))
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body>{{ sidebar|safe }}<div class="main-content"><div class="glass-card">
    <h2>Submit Game</h2><form method="post"><label>Title</label><input name="t" required>
    <label>Thumb URL</label><input name="i"><label>R3F Code</label><textarea name="c" rows="12" required></textarea>
    <button type="submit" class="btn" style="margin-top:20px;">Publish</button></form></div></div></body></html>""", css=CSS, sidebar=get_layout('create'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u', '').strip(), request.form.get('p', '').strip()
        user = get_user(u)
        if user and user['p'] == p:
            session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body class="auth-center"><div class="glass-card" style="width:340px;"><h2>Login</h2><form method="post"><label>User</label><input name="u" required><label>Pass</label><input type="password" name="p" required><button type="submit" class="btn" style="width:100%; margin-top:20px;">Enter</button></form></div></body></html>""", css=CSS)

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('login'))

application = app
