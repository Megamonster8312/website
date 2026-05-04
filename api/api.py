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

if not NEON_DATABASE_URL:
    raise RuntimeError("Missing required environment variable: NEON_DATABASE_URL")

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024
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

def is_banned(username):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM bans WHERE username = %s;", (username,))
        ban = cur.fetchone()
        return (True, dict(ban)) if ban else (False, None)
    finally:
        cur.close(); conn.close()

### --- CSS (Pure Emerald UI with Animations) ---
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
    content: ''; position: fixed; inset: 0;
    background: radial-gradient(circle at 20% 30%, rgba(45, 212, 191, 0.08) 0%, transparent 40%),
                radial-gradient(circle at 80% 70%, rgba(20, 184, 166, 0.06) 0%, transparent 40%);
    z-index: 0; pointer-events: none;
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
    position: sticky; top: 0; z-index: 100;
}
.logo { font-size: 24px; font-weight: 700; background: linear-gradient(135deg, #fff, var(--accent-primary)); -webkit-background-clip: text; background-clip: text; color: transparent; }
.layout { display: flex; flex: 1; overflow: hidden; position: relative; z-index: 1; }
.sidebar {
    width: var(--sidebar-width);
    background: rgba(12, 15, 21, 0.9);
    backdrop-filter: blur(12px);
    border-right: 1px solid var(--border-light);
    padding: 24px 12px;
    display: flex; flex-direction: column;
}
.nav-item {
    display: flex; align-items: center; gap: 14px; padding: 12px 16px;
    color: var(--text-secondary); text-decoration: none;
    font-size: 15px; font-weight: 500; border-radius: 12px;
    margin-bottom: 4px; transition: var(--transition);
}
.nav-item i { width: 20px; font-size: 1.1rem; text-align: center; }
.nav-item:hover, .nav-item.active { background: rgba(45, 212, 191, 0.1); color: var(--accent-primary); }
.main-content { flex: 1; overflow-y: auto; padding: 32px 40px; }
.card {
    background: var(--bg-card); backdrop-filter: blur(8px);
    border: 1px solid var(--border-light); border-radius: 24px;
    padding: 28px; margin-bottom: 24px; transition: var(--transition);
}
.card:hover { border-color: var(--border-accent); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 24px; }
.btn {
    padding: 12px 24px; border: none; border-radius: 40px;
    font-size: 14px; font-weight: 600; cursor: pointer;
    display: inline-flex; align-items: center; gap: 8px;
    text-decoration: none; transition: 0.2s;
}
.btn-primary { background: var(--accent-primary); color: #0c0f15; }
.btn-secondary { background: rgba(255, 255, 255, 0.05); color: var(--text-primary); border: 1px solid var(--border-light); }
.btn-danger { background: var(--danger); color: white; }
input, textarea, select {
    width: 100%; padding: 12px 16px; background: rgba(15, 23, 31, 0.8);
    border: 1px solid var(--border-light); border-radius: 12px; color: white;
    font-size: 14px; margin-top: 8px; font-family: inherit;
}
.announcement { background: linear-gradient(135deg, #0f2a2b, #0a1e1f); color: var(--accent-primary); text-align: center; padding: 10px; font-size: 13px; font-weight: 500; border-bottom: 1px solid rgba(45, 212, 191, 0.15); }
.admin-badge { background: var(--accent-primary); color: #000; padding: 2px 8px; border-radius: 10px; font-size: 10px; font-weight: 800; text-transform: uppercase; margin-left: 8px; }
table { width: 100%; border-collapse: collapse; margin-top: 10px; }
th { text-align: left; padding: 12px; color: var(--text-secondary); font-size: 12px; text-transform: uppercase; border-bottom: 1px solid var(--border-light); }
td { padding: 12px; border-bottom: 1px solid var(--border-light); font-size: 14px; }
"""

### --- MIDDLEWARE ---
@app.before_request
def security_check():
    u = session.get('u')
    public = ['login', 'apply', 'static', 'logout']
    if request.endpoint in public or not u: return None
    
    banned, info = is_banned(u)
    if banned:
        session.clear()
        return f"Suspended: {info['reason']}", 403
        
    user = get_user(u)
    if user and not user.get('rbx') and request.endpoint != 'link_roblox':
        return redirect(url_for('link_roblox'))

### --- LAYOUT HELPER ---
def get_layout(active):
    u = session.get('u'); user_data = get_user(u)
    pfp = get_roblox_avatar_url(user_data.get('rbx')) if user_data else DEFAULT_PROFILE_PIC
    is_user_admin = is_admin(u)
    ann = get_setting("ann", "")
    
    header = f'''<div class="header"><div class="logo">✦ Nexus</div><div class="user-info" onclick="location.href='/profile/{u}'"><img src="{pfp}" class="user-avatar" style="width:32px; height:32px; border-radius:50%; border:1px solid var(--accent-primary);"><span>{u}</span></div></div>'''
    
    tabs = [("/", "Dashboard", "fa-home"), ("/games", "Games", "fa-gamepad"), ("/pastebin", "Pastebin", "fa-paste"), ("/chat", "Chat", "fa-comments"), ("/users", "Users", "fa-users"), ("/create", "Create", "fa-plus")]
    if is_user_admin: tabs.insert(2, ("/admin", "Admin", "fa-crown"))
    
    sidebar_html = "".join([f'<a href="{t[0]}" class="nav-item {"active" if active == t[1] else ""}"><i class="fas {t[2]}"></i><span>{t[1]}</span></a>' for t in tabs])
    sidebar = f'<div class="sidebar">{sidebar_html}<div style="margin-top:auto; border-top:1px solid var(--border-light); padding-top:20px;"><a href="/logout" class="nav-item" style="color:var(--danger);"><i class="fas fa-sign-out-alt"></i><span>Logout</span></a></div></div>'
    
    ann_html = f'<div class="announcement"><i class="fas fa-bullhorn"></i> {ann}</div>' if ann else ""
    return {"header": header, "sidebar": sidebar, "announcement": ann_html, "css": CSS}

### --- ROUTES ---

@app.route('/')
def home():
    if 'u' not in session: return redirect(url_for('login'))
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card" style="text-align:center;"><h1>Dashboard</h1><p style="color:var(--text-secondary); margin-top:10px;">Welcome to your centralized hub.</p></div></div></div></body></html>""", **get_layout("Dashboard"))

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        about, interests = request.form.get('a'), request.form.get('i')
        if get_user(u): return "User already exists", 400
        conn = get_db(); cur = conn.cursor()
        # Auto-Accept Logic
        cur.execute("INSERT INTO users (username, p, display_name) VALUES (%s, %s, %s)", (u, p, u))
        cur.execute("INSERT INTO applications (app_id, username, password_hash, about, interests, timestamp, status) VALUES (%s, %s, %s, %s, %s, %s, %s)", 
                    (secrets.token_hex(4), u, p, about, interests, time.time(), 'accepted'))
        conn.commit(); session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:450px;"><h2>Create Account</h2><form method="post"><input name="u" placeholder="Username" required><input type="password" name="p" placeholder="Password" required><textarea name="a" placeholder="About you..." required></textarea><textarea name="i" placeholder="Your interests..." required></textarea><button class="btn btn-primary" style="width:100%; margin-top:20px;">Join Community</button></form><br><center><a href="/login" style="color:var(--accent-primary); font-size:13px; text-decoration:none;">Already registered? Login</a></center></div></body></html>""", css=CSS)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        user = get_user(u)
        if user and user['p'] == p: session['u'] = u; return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:360px; text-align:center;"><div style="font-size:40px; color:var(--accent-primary); margin-bottom:15px;"><i class="fas fa-gem"></i></div><h2>Login</h2><form method="post"><input name="u" placeholder="Username" required><input type="password" name="p" placeholder="Password" required><button type="submit" class="btn btn-primary" style="width:100%; margin-top:20px;">Access</button></form><br><a href="/apply" style="color:var(--accent-primary); font-size:13px; text-decoration:none;">Apply for Access</a></div></body></html>""", css=CSS)

@app.route('/games')
def games():
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor(); cur.execute("SELECT * FROM games ORDER BY position ASC;"); gs = cur.fetchall()
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><h2>Explore</h2><div class="grid">{% for g in gs %}<div class="card" style="padding:0; overflow:hidden; cursor:pointer;" onclick="location.href='/play/{{g.id}}'"><img src="{{g.thumb or default_thumb}}" style="width:100%; height:160px; object-fit:cover;"><div style="padding:15px;"><h4>{{g.title}}</h4><p style="color:var(--text-secondary); font-size:12px;">by {{g.creator}}</p></div></div>{% endfor %}</div></div></div></body></html>""", **get_layout("Games"), gs=gs, default_thumb=DEFAULT_GAME_THUMB)

@app.route('/play/<int:gid>')
def play(gid):
    conn = get_db(); cur = conn.cursor(); cur.execute("SELECT code FROM games WHERE id = %s", (gid,)); g = cur.fetchone()
    return render_template_string("""<body style="margin:0; background:#000;"><a href="/games" style="position:fixed; top:20px; left:20px; color:#fff; z-index:10; background:rgba(0,0,0,0.5); padding:10px 20px; border-radius:40px; text-decoration:none; font-family:sans-serif; font-weight:600; border:1px solid rgba(255,255,255,0.2);">Exit</a><iframe srcdoc="{{c|e}}" style="width:100vw; height:100vh; border:none;" sandbox="allow-scripts allow-same-origin"></iframe></body>""", c=g['code'])

@app.route('/pastebin')
def pastebin():
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT * FROM pastes WHERE privacy = 'public' OR creator = %s ORDER BY created_at DESC;", (session['u'],))
    ps = cur.fetchall()
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}{{announcement|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:20px;"><h2>Pastebin</h2><a href="/pastebin/create" class="btn btn-primary">New Paste</a></div><div class="card"><table><thead><tr><th>Title</th><th>Creator</th><th>Actions</th></tr></thead>{% for p in ps %}<tr><td>{{p.title or 'Untitled'}}</td><td>{{p.creator}}</td><td><a href="/paste/{{p.id}}" style="color:var(--accent-primary);">View</a></td></tr>{% endfor %}</table></div></div></div></body></html>""", **get_layout("Pastebin"), ps=ps)

@app.route('/pastebin/create', methods=['GET', 'POST'])
def create_paste():
    if request.method == 'POST':
        pid = secrets.token_hex(4)
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO pastes (id, creator, title, content, created_at, privacy) VALUES (%s, %s, %s, %s, %s, %s)", 
                    (pid, session['u'], request.form.get('t'), request.form.get('c'), time.time(), request.form.get('p')))
        conn.commit(); return redirect(url_for('pastebin'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card"><h2>New Paste</h2><form method="post"><input name="t" placeholder="Title"><textarea name="c" rows="10" placeholder="Paste content here..." required></textarea><select name="p"><option value="public">Public</option><option value="private">Private</option></select><button class="btn btn-primary" style="margin-top:20px;">Create</button></form></div></div></div></body></html>""", **get_layout("Pastebin"))

@app.route('/paste/<pid>')
def view_paste(pid):
    conn = get_db(); cur = conn.cursor(); cur.execute("SELECT * FROM pastes WHERE id = %s", (pid,)); p = cur.fetchone()
    if not p: return "404", 404
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card"><h2>{{p.title or 'Untitled'}}</h2><hr style="border:1px solid var(--border-light); margin:15px 0;"><pre style="white-space:pre-wrap; color:var(--text-secondary);">{{p.content}}</pre></div></div></div></body></html>""", **get_layout("Pastebin"), p=p)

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

@app.route('/users')
def users():
    if 'u' not in session: return redirect(url_for('login'))
    conn = get_db(); cur = conn.cursor(); cur.execute("SELECT * FROM users;"); us = cur.fetchall()
    processed = [{**u, 'pfp': get_roblox_avatar_url(u['rbx'])} for u in us]
    return render_template_string("""<!DOCTYPE html><html><head><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><h2>Network</h2><div class="grid">{% for u in processed %}<div class="card" onclick="location.href='/profile/{{u.username}}'" style="cursor:pointer; text-align:center;"><img src="{{u.pfp}}" style="width:80px; height:80px; border-radius:50%; border:2px solid var(--accent-primary); margin-bottom:12px;"><h4>{{u.username}}</h4></div>{% endfor %}</div></div></div></body></html>""", **get_layout("Users"), processed=processed)

@app.route('/profile/<name>')
def profile(name):
    t = get_user(name); pfp = get_roblox_avatar_url(t['rbx'])
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card" style="display:flex; align-items:center; gap:32px;"><img src="{{pfp}}" style="width:140px; height:140px; border-radius:50%; border:4px solid var(--accent-primary);"><div><h1>{{name}} {% if is_adm %}<span class="admin-badge">Admin</span>{% endif %}</h1><p style="color:var(--text-secondary);">Roblox: {{rbx or 'Unlinked'}}</p></div></div></div></div></body></html>""", **get_layout("Users"), name=name, pfp=pfp, rbx=t.get('rbx'), is_adm=t.get('is_admin'))

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')): return redirect(url_for('home'))
    conn = get_db(); cur = conn.cursor()
    if request.method == 'POST':
        act = request.form.get('action')
        if act == 'ann': cur.execute("INSERT INTO settings (key, value) VALUES ('ann', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (request.form.get('v'),))
        elif act == 'pos': cur.execute("UPDATE games SET position = %s WHERE id = %s", (request.form.get('p'), request.form.get('gid')))
        elif act == 'promote': cur.execute("UPDATE users SET is_admin = TRUE WHERE username = %s", (request.form.get('u'),))
        elif act == 'ban': cur.execute("INSERT INTO bans (username, reason) VALUES (%s, %s) ON CONFLICT DO NOTHING", (request.form.get('u'), "Admin action"))
        conn.commit(); return redirect(url_for('admin'))
    cur.execute("SELECT * FROM games ORDER BY position ASC;"); gs = cur.fetchall()
    cur.execute("SELECT * FROM users;"); us = cur.fetchall()
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><h2>Admin</h2>
    <div class="card"><h3>Broadcast</h3><form method="post"><input type="hidden" name="action" value="ann"><input name="v"><button class="btn btn-primary" style="margin-top:10px;">Update</button></form></div>
    <div class="card"><h3>Users</h3><table>{% for u in us %}<tr><td>{{u.username}}</td><td>{% if not u.is_admin %}<form method="post" style="display:inline;"><input type="hidden" name="action" value="promote"><input type="hidden" name="u" value="{{u.username}}"><button class="btn btn-secondary">Admin</button></form>{% endif %} <form method="post" style="display:inline;"><input type="hidden" name="action" value="ban"><input type="hidden" name="u" value="{{u.username}}"><button class="btn btn-danger">Ban</button></form></td></tr>{% endfor %}</table></div>
    <div class="card"><h3>Ordering</h3><table>{% for g in gs %}<tr><td>{{g.title}}</td><td><form method="post"><input type="hidden" name="action" value="pos"><input type="hidden" name="gid" value="{{g.id}}"><input name="p" value="{{g.position}}" style="width:50px;"><button class="btn btn-primary">Set</button></form></td></tr>{% endfor %}</table></div>
    </div></div></body></html>""", **get_layout("Admin"), gs=gs, us=us)

@app.route('/create', methods=['GET', 'POST'])
def create_game():
    if request.method == 'POST':
        conn = get_db(); cur = conn.cursor()
        cur.execute("INSERT INTO games (title, creator, thumb, code) VALUES (%s, %s, %s, %s)", (request.form.get('t'), session['u'], request.form.get('i'), request.form.get('c')))
        conn.commit(); return redirect(url_for('games'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body>{{header|safe}}<div class="layout">{{sidebar|safe}}<div class="main-content"><div class="card"><h2>Publish</h2><form method="post"><input name="t" placeholder="Title" required><input name="i" placeholder="Thumb URL"><textarea name="c" rows="12" placeholder="R3F Code" required></textarea><button class="btn btn-primary" style="margin-top:20px;">Deploy</button></form></div></div></div></body></html>""", **get_layout("Create"))

@app.route('/link_roblox', methods=['GET', 'POST'])
def link_roblox():
    if request.method == 'POST':
        conn = get_db(); cur = conn.cursor(); cur.execute("UPDATE users SET rbx = %s WHERE username = %s;", (request.form.get('r'), session['u'])); conn.commit(); return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><style>{{css}}</style></head><body style="display:flex; align-items:center; justify-content:center; height:100vh;"><div class="card" style="width:400px; text-align:center;"><h2>Identity Link</h2><form method="post"><input name="r" placeholder="Roblox Username" required><button class="btn btn-primary" style="width:100%; margin-top:20px;">Link</button></form></div></body></html>""", css=CSS)

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('login'))

application = app
