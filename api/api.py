import os
import time
import secrets
import string
import requests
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
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

# --- Database Helper ---
def get_db():
    return psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)

# --- Logic Helpers ---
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

def get_roblox_avatar_url(username):
    if not username: return DEFAULT_PROFILE_PIC
    try:
        u_res = requests.post("https://users.roblox.com/v1/usernames/users", json={"usernames": [username]}, timeout=5)
        uid = u_res.json()['data'][0]['id']
        t_res = requests.get(f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false", timeout=5)
        return t_res.json()['data'][0]['imageUrl']
    except: return DEFAULT_PROFILE_PIC

def get_setting(key, default=""):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT value FROM settings WHERE key = %s;", (key,))
        row = cur.fetchone(); return row['value'] if row else default
    finally:
        cur.close(); conn.close()

### --- CSS (Pure Emerald UI) ---
CSS = """
:root {
    --bg-primary: #0c0f15; --bg-card: rgba(21, 26, 35, 0.7);
    --border-light: rgba(255, 255, 255, 0.06); --border-accent: rgba(45, 212, 191, 0.25);
    --accent-primary: #2dd4bf; --text-primary: #f1f5f9; --text-secondary: #94a3b8;
    --danger: #f87171; --sidebar-width: 280px; --header-height: 70px;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body { font-family: 'Inter', sans-serif; background: var(--bg-primary); color: var(--text-primary); height: 100vh; display: flex; flex-direction: column; overflow: hidden; position: relative; }
body::before { content: ''; position: fixed; inset: 0; background: radial-gradient(circle at 20% 30%, rgba(45, 212, 191, 0.08) 0%, transparent 40%), radial-gradient(circle at 80% 70%, rgba(20, 184, 166, 0.06) 0%, transparent 40%); z-index: 0; animation: bgPulse 15s ease infinite alternate; }
@keyframes bgPulse { 0% { opacity: 0.5; } 100% { opacity: 1; } }
.header { background: rgba(12, 15, 21, 0.85); backdrop-filter: blur(12px); border-bottom: 1px solid var(--border-light); padding: 0 32px; height: var(--header-height); display: flex; align-items: center; justify-content: space-between; position: sticky; top: 0; z-index: 100; }
.logo { font-size: 24px; font-weight: 700; background: linear-gradient(135deg, #fff, var(--accent-primary)); -webkit-background-clip: text; background-clip: text; color: transparent; }
.layout { display: flex; flex: 1; overflow: hidden; position: relative; z-index: 1; }
.sidebar { width: var(--sidebar-width); background: rgba(12, 15, 21, 0.9); border-right: 1px solid var(--border-light); padding: 24px 12px; display: flex; flex-direction: column; }
.nav-item { display: flex; align-items: center; gap: 14px; padding: 12px 16px; color: var(--text-secondary); text-decoration: none; font-size: 15px; border-radius: 12px; margin-bottom: 4px; transition: 0.25s; }
.nav-item:hover, .nav-item.active { background: rgba(45, 212, 191, 0.1); color: var(--accent-primary); }
.nav-item i { width: 20px; font-size: 1.1rem; text-align: center; }
.main-content { flex: 1; overflow-y: auto; padding: 32px 40px; }
.card { background: var(--bg-card); backdrop-filter: blur(8px); border: 1px solid var(--border-light); border-radius: 24px; padding: 28px; margin-bottom: 24px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 24px; }
.btn { padding: 12px 24px; border: none; border-radius: 40px; font-size: 14px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 8px; text-decoration: none; transition: 0.2s; }
.btn-primary { background: var(--accent-primary); color: #0c0f15; }
.btn-secondary { background: rgba(255, 255, 255, 0.05); color: var(--text-primary); border: 1px solid var(--border-light); }
input, textarea, select { width: 100%; padding: 12px 16px; background: rgba(15, 23, 31, 0.8); border: 1px solid var(--border-light); border-radius: 12px; color: white; margin-top: 8px; }
.admin-badge { background: var(--accent-primary); color: #000; padding: 2px 8px; border-radius: 10px; font-size: 10px; font-weight: 800; margin-left: 8px; }
"""

# --- Layout Helper ---
def get_layout(active):
    u = session.get('u'); user_data = get_user(u)
    pfp = get_roblox_avatar_url(user_data.get('rbx')) if user_data else DEFAULT_PROFILE_PIC
    links = [("/", "Dashboard", "fa-home"), ("/games", "Games", "fa-gamepad"), ("/pastebin", "Pastebin", "fa-paste"), ("/chat", "Chat", "fa-comments"), ("/users", "Users", "fa-users"), ("/create", "Create", "fa-plus")]
    if is_admin(u): links.insert(2, ("/admin", "Admin", "fa-crown"))
    sidebar_html = "".join([f'<a href="{l[0]}" class="nav-item {"active" if active == l[1] else ""}"><i class="fas {l[2]}"></i><span>{l[1]}</span></a>' for l in links])
    ann = get_setting("ann", "")
    ann_html = f'<div style="background:rgba(45,212,191,0.05); color:var(--accent-primary); text-align:center; padding:10px; font-size:13px; border-bottom:1px solid var(--border-light);"><i class="fas fa-bullhorn"></i> {ann}</div>' if ann else ""
    return {
        "header": f'<div class="header"><div class="logo">✦ Nexus</div><div style="display:flex; align-items:center; gap:12px; cursor:pointer;" onclick="location.href=\'/profile/{u}\'"><img src="{pfp}" style="width:32px; height:32px; border-radius:50%; border:1px solid var(--accent-primary);"><span>{u}</span></div></div>',
        "sidebar": f'<div class="sidebar">{sidebar_html}<div style="margin-top:auto; border-top:1px solid var(--border-light); padding-top:20px;"><a href="/logout" class="nav-item" style="color:var(--danger);"><i class="fas fa-sign-out-alt"></i><span>Logout</span></a></div></div>',
        "announcement": ann_html, "css": CSS
    }

### --- ROUTES ---

@app.route('/')
def home():
    if 'u' not in session: return redirect(url_for('login'))
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card" style="text-align:center;"><h1>Dashboard</h1><p style="color:var(--text-secondary); margin-top:10px;">Welcome back to your central hub.</p></div></div></div></body></html>""", **get_layout("Dashboard"))

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        about, interests = request.form.get('a'), request.form.get('i')
        conn = get_db(); cur = conn.cursor()
        # Auto-Accept Sign Up
        cur.execute("INSERT INTO users (username, p, display_name) VALUES (%s, %s, %s)", (u, p, u))
        cur.execute("INSERT INTO applications (app_id, username, password_hash, about, interests, timestamp, status) VALUES (%s, %s, %s, %s, %s, %s, %s)", 
                    (secrets.token_hex(4), u, p, about, interests, time.time(), 'accepted'))
        conn.commit(); session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:450px;"><h2>Create Account</h2><form method="post"><input name="u" placeholder="Username" required><input type="password" name="p" placeholder="Password" required><textarea name="a" placeholder="About you..." required></textarea><textarea name="i" placeholder="Your interests..." required></textarea><button class="btn btn-primary" style="width:100%; margin-top:20px;">Register</button></form></div></body></html>""", css=CSS)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        user = get_user(u)
        if user and user['p'] == p: session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:360px; text-align:center;"><div style="font-size:40px; color:var(--accent-primary); margin-bottom:15px;"><i class="fas fa-gem"></i></div><h2>Nexus Login</h2><form method="post"><input name="u" placeholder="Username" required><input type="password" name="p" placeholder="Password" required><button type="submit" class="btn btn-primary" style="width:100%; margin-top:20px;">Access</button></form><br><a href="/apply" style="color:var(--accent-primary); font-size:13px; text-decoration:none;">Create Credentials</a></div></body></html>""", css=CSS)

@app.route('/games')
def games():
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor(); cur.execute("SELECT * FROM games ORDER BY position ASC;"); gs = cur.fetchall()
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><h2>Games</h2><div class="grid">{% for g in gs %}<div class="card" style="padding:0; overflow:hidden; cursor:pointer;" onclick="location.href='/play/{{g.id}}'"><img src="{{g.thumb}}" style="width:100%; height:160px; object-fit:cover;"> <div style="padding:15px;"><h4>{{g.title}}</h4></div></div>{% endfor %}</div></div></div></body></html>""", **get_layout("Games"), gs=gs)

@app.route('/chat')
def chat():
    if 'u' not in session: return redirect(url_for('login'))
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card" style="height:70vh; display:flex; flex-direction:column;"><h2>Global Chat</h2><div id="box" style="flex:1; overflow-y:auto; margin:20px 0;"></div><form id="f" style="display:flex; gap:10px;"><input id="i" placeholder="Message..." required><button class="btn btn-primary">Send</button></form></div></div></div><script>
    const b = document.getElementById('box');
    function load(){ fetch('/api/messages').then(r=>r.json()).then(d=>{ b.innerHTML=d.map(m=>`<div><b>${m.user}:</b> ${m.text}</div>`).join(''); b.scrollTop=b.scrollHeight; }); }
    document.getElementById('f').onsubmit=(e)=>{ e.preventDefault(); const i=document.getElementById('i'); fetch('/send_message',{method:'POST', body:new URLSearchParams({'message':i.value})}).then(()=>{i.value='';load();}); };
    setInterval(load,3000); load();
    </script></body></html>""", **get_layout("Chat"))

@app.route('/api/messages')
def get_messages():
    conn = get_db(); cur = conn.cursor(); cur.execute("SELECT * FROM messages ORDER BY id DESC LIMIT 50;"); msgs = cur.fetchall()
    return jsonify(msgs[::-1])

@app.route('/send_message', methods=['POST'])
def send_msg():
    conn = get_db(); cur = conn.cursor(); cur.execute("INSERT INTO messages (\"user\", text, timestamp) VALUES (%s, %s, %s)", (session['u'], request.form.get('message'), time.time())); conn.commit(); return "OK"

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')): return redirect(url_for('home'))
    conn = get_db(); cur = conn.cursor()
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'ann': cur.execute("INSERT INTO settings (key, value) VALUES ('ann', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (request.form.get('v'),))
        elif action == 'promote': cur.execute("UPDATE users SET is_admin = TRUE WHERE username = %s", (request.form.get('u'),))
        conn.commit(); return redirect(url_for('admin'))
    cur.execute("SELECT * FROM users;"); us = cur.fetchall()
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card"><h3>Broadcaster</h3><form method="post"><input type="hidden" name="action" value="ann"><input name="v" placeholder="Announcement..."><button class="btn btn-primary" style="margin-top:10px;">Update</button></form></div><div class="card"><h3>Users</h3><table>{% for u in us %}<tr><td>{{u.username}}</td><td>{% if not u.is_admin %}<form method="post"><input type="hidden" name="action" value="promote"><input type="hidden" name="u" value="{{u.username}}"><button class="btn btn-secondary">Make Admin</button></form>{% endif %}</td></tr>{% endfor %}</table></div></div></div></body></html>""", **get_layout("Admin"), us=us)

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('login'))

application = app
