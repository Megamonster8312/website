import json
import os
import time
import secrets
import string
import hashlib
import requests
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from datetime import timedelta, datetime
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix
import mimetypes
from supabase import create_client, Client

### --- CONFIGURATION ---
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")

try:
    supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
    print("✅ Supabase client initialized.")
except Exception as e:
    print(f"❌ Error initializing Supabase client: {e}")
    supabase = None

SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "CHANGE_ME_TO_A_RANDOM_STRING")
app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

# --- Helper Functions ---
def get_roblox_avatar_url(username):
    if not username: return DEFAULT_PROFILE_PIC
    try:
        u_res = requests.post("https://users.roblox.com/v1/usernames/users",
                              json={"usernames": [username], "excludeBannedUsers": True}, timeout=5)
        user_data = u_res.json()
        if 'data' in user_data and len(user_data['data']) > 0:
            uid = user_data['data'][0]['id']
            t_res = requests.get(f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false", timeout=5)
            thumb_data = t_res.json()
            return thumb_data['data'][0]['imageUrl']
    except: pass
    return DEFAULT_PROFILE_PIC

def is_admin(username):
    if not supabase or not username: return False
    try:
        res = supabase.table("admins").select("username").eq("username", username).execute()
        return len(res.data) > 0
    except: return False

def get_display_name(username):
    if not supabase or not username: return username
    try:
        res = supabase.table("users").select("display_name").eq("username", username).execute()
        if res.data: return res.data[0].get('display_name', username)
    except: pass
    return username

def get_pfp(username):
    if not supabase or not username: return DEFAULT_PROFILE_PIC
    try:
        res = supabase.table("users").select("rbx").eq("username", username).execute()
        if res.data and res.data[0].get('rbx'):
            return get_roblox_avatar_url(res.data[0]['rbx'])
    except: pass
    return DEFAULT_PROFILE_PIC

def count_pending_applications():
    if not supabase: return 0
    try:
        res = supabase.table("applications").select("id").eq("status", "pending").execute()
        return len(res.data)
    except: return 0

def is_banned(username):
    if not supabase or not username: return False, None
    try:
        res = supabase.table("bans").select("*").eq("username", username).execute()
        if res.data:
            ban_info = res.data[0]
            if ban_info.get('permanent'): return True, ban_info
            if ban_info.get('expires', 0) > time.time(): return True, ban_info
            supabase.table("bans").delete().eq("username", username).execute()
    except: pass
    return False, None

### --- UI ELEMENTS (CSS/JS) ---
CSS = """:root {
    --bg-main: #0c0f15;
    --bg-glass: rgba(21, 26, 35, 0.7);
    --border-dim: rgba(255, 255, 255, 0.06);
    --accent: #2dd4bf;
    --text-main: #f1f5f9;
    --text-dim: #94a3b8;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body { font-family: sans-serif; background: var(--bg-main); color: var(--text-main); height: 100vh; overflow: hidden; display: flex; flex-direction: column; }
.header { height: 70px; background: rgba(12, 15, 21, 0.8); backdrop-filter: blur(10px); border-bottom: 1px solid var(--border-dim); display: flex; align-items: center; justify-content: space-between; padding: 0 30px; z-index: 10; }
.logo { font-size: 22px; font-weight: bold; color: var(--accent); }
.user-panel { display: flex; align-items: center; gap: 10px; background: var(--border-dim); padding: 5px 15px; border-radius: 30px; }
.user-avatar { width: 32px; height: 32px; border-radius: 50%; object-fit: cover; }
.layout { display: flex; flex: 1; overflow: hidden; }
.sidebar { width: 260px; background: rgba(12, 15, 21, 0.9); border-right: 1px solid var(--border-dim); padding: 20px 10px; }
.nav-link { display: flex; align-items: center; gap: 12px; padding: 12px 15px; color: var(--text-dim); text-decoration: none; border-radius: 10px; margin-bottom: 5px; transition: 0.2s; position: relative; }
.nav-link:hover, .nav-link.active { background: rgba(45, 212, 191, 0.1); color: var(--accent); }
.dot { position: absolute; right: 15px; width: 8px; height: 8px; background: #f87171; border-radius: 50%; }
.main-view { flex: 1; overflow-y: auto; padding: 30px; }
.card { background: var(--bg-glass); backdrop-filter: blur(10px); border: 1px solid var(--border-dim); border-radius: 20px; padding: 25px; }
.btn { padding: 10px 20px; border-radius: 30px; border: none; cursor: pointer; font-weight: bold; text-decoration: none; display: inline-flex; align-items: center; gap: 8px; }
.btn-primary { background: var(--accent); color: #0c0f15; }
input, textarea { width: 100%; padding: 12px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-dim); border-radius: 10px; color: white; margin-top: 5px; }
label { font-size: 14px; color: var(--text-dim); }
"""

### --- LOGIC ---
def get_layout(active_tab):
    u = session.get('u', '')
    pfp = get_pfp(u)
    display = get_display_name(u)
    is_u_admin = is_admin(u)
    pending = count_pending_applications()
    
    header = f'<div class="header"><div class="logo">✦ Nexus</div><div class="user-panel"><img src="{pfp}" class="user-avatar"><span>{display}</span></div></div>'
    
    links = [("/", "Home", "fa-home"), ("/games", "Games", "fa-gamepad"), ("/users", "Users", "fa-users")]
    if is_u_admin: links.insert(1, ("/admin", "Admin", "fa-crown"))
    
    sidebar = '<div class="sidebar">'
    for url, name, icon in links:
        active = "active" if active_tab == name else ""
        dot = '<span class="dot"></span>' if name == "Admin" and pending > 0 else ""
        sidebar += f'<a href="{url}" class="nav-link {active}"><i class="fas {icon}"></i><span>{name}</span>{dot}</a>'
    sidebar += '<div style="margin-top:20px; border-top:1px solid var(--border-dim); padding-top:10px;"><a href="/logout" class="nav-link">Logout</a></div></div>'
    
    return {"header": header, "sidebar": sidebar, "css": CSS, "u": u}

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u', '').strip(), request.form.get('p', '').strip()
        try:
            res = supabase.table("users").select("*").eq("username", u).execute()
            if res.data and res.data[0]['p'] == p:
                session.permanent = True
                session['u'] = u
                return redirect(url_for('home'))
        except: pass
        return render_template_string("<style>{{css}}</style><body style='background:#0c0f15;color:white;display:flex;justify-content:center;align-items:center;'><div><h2>Login Failed</h2><a href='/login' style='color:#2dd4bf;'>Try again</a></div></body>", css=CSS)
    
    return render_template_string("""
    <style>{{css}}</style>
    <body style="background:#0c0f15; display:flex; justify-content:center; align-items:center;">
        <div class="card" style="width:350px; text-align:center;">
            <h2 style="margin-bottom:20px; color:#2dd4bf;">Nexus</h2>
            <form method="post">
                <input name="u" placeholder="Username" required style="margin-bottom:10px;">
                <input type="password" name="p" placeholder="Password" required style="margin-bottom:20px;">
                <button type="submit" class="btn btn-primary" style="width:100%;">Login</button>
            </form>
            <p style="margin-top:15px;"><a href="/apply" style="color:var(--text-dim); text-decoration:none; font-size:14px;">Need an account? Apply here</a></p>
        </div>
    </body>
    """, css=CSS)

@app.route('/')
def home():
    if 'u' not in session: return redirect(url_for('login'))
    c = get_layout("Home")
    return render_template_string("""
    <style>{{css}}</style>
    {{header|safe}}
    <div class="layout">
        {{sidebar|safe}}
        <div class="main-view">
            <div class="card">
                <h1>Welcome, {{get_display_name(u)}}</h1>
                <p style="color:var(--text-dim); margin-top:10px;">System operational. Check out the games tab to get started.</p>
            </div>
        </div>
    </div>
    """, **c, get_display_name=get_display_name)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        u, p = request.form.get('username'), request.form.get('password')
        about, interests = request.form.get('about'), request.form.get('interests')
        app_id = f"APP_{int(time.time())}"
        try:
            supabase.table("applications").insert({
                'id': app_id, 'username': u, 'password_hash': p, 'about': about, 'interests': interests, 'status': 'pending', 'timestamp': time.time()
            }).execute()
            return "Application sent! Your ID is " + app_id + ". <a href='/login'>Back to login</a>"
        except: return "Error submitting application."
    return render_template_string("""
    <style>{{css}}</style>
    <body style="background:#0c0f15; padding:40px;">
        <div class="card" style="max-width:500px; margin:auto;">
            <h2>Apply for Access</h2>
            <form method="post" style="margin-top:20px;">
                <label>Username</label><input name="username" required>
                <label>Password</label><input type="password" name="password" required>
                <label>About You</label><textarea name="about" required></textarea>
                <label>Interests</label><textarea name="interests" required></textarea>
                <button type="submit" class="btn btn-primary" style="margin-top:20px;">Submit Application</button>
            </form>
        </div>
    </body>
    """, css=CSS)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

if __name__ == '__main__':
    app.run(port=int(os.environ.get("PORT", 3000)), host='0.0.0.0')
