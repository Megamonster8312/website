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
def hash_password(password):
    """Note: Keeping this for compatibility, but moving to plain text for your logic."""
    return hashlib.sha256(password.encode()).hexdigest()

def generate_random_password(length=8):
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(length))

def get_roblox_avatar_url(username):
    if not username:
        return DEFAULT_PROFILE_PIC
    try:
        u_res = requests.post("https://users.roblox.com/v1/usernames/users",
                              json={"usernames": [username], "excludeBannedUsers": True}, timeout=5)
        if u_res.status_code != 200:
            return DEFAULT_PROFILE_PIC
        user_data = u_res.json()
        if 'data' not in user_data or len(user_data['data']) == 0:
            return DEFAULT_PROFILE_PIC
        uid = user_data['data'][0]['id']
        t_res = requests.get(f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false", timeout=5)
        if t_res.status_code != 200:
            return DEFAULT_PROFILE_PIC
        thumb_data = t_res.json()
        if 'data' not in thumb_data or len(thumb_data['data']) == 0:
            return DEFAULT_PROFILE_PIC
        return thumb_data['data'][0]['imageUrl']
    except:
        return DEFAULT_PROFILE_PIC

def is_admin(username):
    if not supabase: return False
    try:
        response = supabase.table("admins").select("username").eq("username", username).execute()
        return len(response.data) > 0
    except:
        return False

def get_display_name(username):
    if not supabase: return username
    try:
        response = supabase.table("users").select("display_name").eq("username", username).execute()
        if len(response.data) > 0:
            return response.data[0].get('display_name', username)
        return username
    except:
        return username

def get_pfp(username):
    if not supabase: return DEFAULT_PROFILE_PIC
    try:
        response = supabase.table("users").select("rbx").eq("username", username).execute()
        if len(response.data) > 0:
            rbx = response.data[0].get('rbx')
            return get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
        return DEFAULT_PROFILE_PIC
    except:
        return DEFAULT_PROFILE_PIC

def count_pending_applications():
    if not supabase: return 0
    try:
        response = supabase.table("applications").select("*").eq("status", "pending").execute()
        return len(response.data)
    except:
        return 0

def is_banned(username):
    if not supabase: return False, None
    try:
        response = supabase.table("bans").select("*").eq("username", username).execute()
        if len(response.data) == 0: return False, None
        ban_info = response.data[0]
        if ban_info.get('permanent', False): return True, ban_info
        expiry = ban_info.get('expires', 0)
        if expiry > 0 and time.time() > expiry:
            supabase.table("bans").delete().eq("username", username).execute()
            return False, None
        return True, ban_info
    except:
        return False, None

### --- CSS ---
CSS = """:root {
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
    font-family: 'Inter', sans-serif;
    background: var(--bg-primary);
    color: var(--text-primary);
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    position: relative;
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
.user-info { display: flex; align-items: center; gap: 12px; cursor: pointer; padding: 6px 16px; border-radius: 40px; background: rgba(255, 255, 255, 0.03); border: 1px solid var(--border-light); }
.user-avatar { width: 36px; height: 36px; border-radius: 50%; object-fit: cover; }
.announcement { background: #0f2a2b; color: var(--accent-primary); text-align: center; padding: 10px; font-size: 13px; border-bottom: 1px solid rgba(45, 212, 191, 0.15); }
.layout { display: flex; flex: 1; overflow: hidden; }
.sidebar { width: var(--sidebar-width); background: rgba(12, 15, 21, 0.9); border-right: 1px solid var(--border-light); padding: 24px 12px; overflow-y: auto; }
.nav-item { display: flex; align-items: center; gap: 14px; padding: 12px 16px; color: var(--text-secondary); text-decoration: none; border-radius: 12px; margin-bottom: 4px; transition: var(--transition); position: relative; }
.nav-item:hover { background: rgba(45, 212, 191, 0.08); color: var(--text-primary); }
.nav-item.active { background: rgba(45, 212, 191, 0.12); color: var(--accent-primary); border-left: 3px solid var(--accent-primary); }
.pending-dot { position: absolute; top: 12px; right: 12px; width: 8px; height: 8px; background: var(--danger); border-radius: 50%; }
.main-content { flex: 1; overflow-y: auto; padding: 32px 40px; }
.card { background: var(--bg-card); backdrop-filter: blur(8px); border: 1px solid var(--border-light); border-radius: 24px; padding: 28px; margin-bottom: 24px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 24px; }
.game-card { cursor: pointer; overflow: hidden; padding: 0; }
.media-preview { width: 100%; height: 160px; object-fit: cover; }
.form-group { margin-bottom: 20px; }
input, textarea, select { width: 100%; padding: 12px 16px; background: rgba(15, 23, 31, 0.8); border: 1px solid var(--border-light); border-radius: 12px; color: white; }
.btn { padding: 10px 20px; border-radius: 40px; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 8px; border: none; font-weight: 600; }
.btn-primary { background: var(--accent-primary); color: #0c0f15; }
.btn-danger { background: var(--danger); color: white; }
.btn-secondary { background: rgba(255, 255, 255, 0.05); color: white; border: 1px solid var(--border-light); }
.btn-success { background: var(--success); color: #0c0f15; }
.admin-badge { background: var(--accent-primary); color: #0c0f15; padding: 2px 8px; border-radius: 10px; font-size: 10px; margin-left: 5px; }
.application-card { background: rgba(30, 41, 59, 0.6); border: 1px solid var(--border-accent); border-radius: 16px; padding: 20px; margin-bottom: 16px; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 14px; text-align: left; border-bottom: 1px solid var(--border-light); }
"""

LIVE_JS = """
setInterval(function(){
    fetch('/api/status').then(r => r.json()).then(d => {
        if(d.banned) { window.location.href = '/banned'; }
    });
}, 3000);
"""

### --- MIDDLEWARE ---
@app.before_request
def security_check():
    u = session.get('u')
    public_routes = ['login', 'api_status', 'static', 'logout', 'banned_page', 'apply', 'application_status']
    if request.endpoint in public_routes: return None
    if u:
        banned, _ = is_banned(u)
        if banned and request.endpoint != 'banned_page': return redirect(url_for('banned_page'))
        try:
            res = supabase.table("users").select("must_reset_password", "rbx").eq("username", u).execute()
            if res.data:
                ud = res.data[0]
                if ud.get('must_reset_password') and request.endpoint != 'reset_password': return redirect(url_for('reset_password'))
                if not ud.get('rbx') and request.endpoint not in ['link_roblox', 'reset_password']: return redirect(url_for('link_roblox'))
        except: pass
    elif request.endpoint not in public_routes: return redirect(url_for('login'))

### --- ROUTES ---
@app.route('/api/status')
def api_status():
    u = session.get('u', '')
    banned, _ = is_banned(u) if u else (False, None)
    return jsonify({"u": u, "banned": banned})

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u', '').strip(), request.form.get('p', '').strip()
        banned, info = is_banned(u)
        if banned: return render_template_string("<style>{{css}}</style><h1>Banned: {{r}}</h1>", css=CSS, r=info['reason'])
        
        res = supabase.table("users").select("*").eq("username", u).execute()
        if res.data:
            user = res.data[0]
            if user['p'] == p: # Plain text check
                session.permanent = True
                session['u'] = u
                return redirect(url_for('home'))
        return render_template_string("<style>{{css}}</style><div class='card'><h2>Failed</h2><a href='/login'>Try again</a></div>", css=CSS)
    
    return render_template_string("""
    <style>{{css}}</style>
    <body style="display:flex;justify-content:center;align-items:center;background:#0c0f15;">
    <div class="card" style="width:400px;text-align:center;">
        <h2 style="margin-bottom:20px;">Nexus Login</h2>
        <form method="post">
            <div class="form-group"><input name="u" placeholder="Username" required></div>
            <div class="form-group"><input type="password" name="p" placeholder="Password" required></div>
            <button type="submit" class="btn btn-primary" style="width:100%">Sign In</button>
        </form>
        <p style="margin-top:20px;"><a href="/apply" style="color:var(--accent-primary)">Apply for Account</a></p>
    </div>
    </body>
    """, css=CSS)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        u, p = request.form.get('username').strip(), request.form.get('password').strip()
        about, interests = request.form.get('about'), request.form.get('interests')
        app_id = f"APP_{int(time.time())}_{secrets.token_hex(2)}"
        
        # FIXED: Removed hashing, storing plain text for admin approval
        supabase.table("applications").insert({
            'id': app_id, 'username': u, 'password_hash': p, 
            'about': about, 'interests': interests, 'timestamp': time.time(), 'status': 'pending'
        }).execute()
        return render_template_string("<style>{{css}}</style><div class='card'><h2>Submitted</h2><p>ID: {{i}}</p><a href='/login'>Back</a></div>", css=CSS, i=app_id)
    
    return render_template_string("""
    <style>{{css}}</style>
    <div class="card" style="max-width:500px;margin:50px auto;">
        <h2>Apply</h2>
        <form method="post">
            <div class="form-group"><label>Username</label><input name="username" required></div>
            <div class="form-group"><label>Password</label><input type="password" name="password" required></div>
            <div class="form-group"><label>About</label><textarea name="about" required></textarea></div>
            <div class="form-group"><label>Interests</label><textarea name="interests" required></textarea></div>
            <button type="submit" class="btn btn-primary">Submit</button>
        </form>
    </div>
    """, css=CSS)

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')): return redirect(url_for('home'))
    if request.method == 'POST':
        act = request.form.get('action')
        if act == 'accept_application':
            aid = request.form.get('app_id')
            res = supabase.table("applications").select("*").eq("id", aid).execute()
            if res.data:
                ad = res.data[0]
                # FIXED: Carrying over the plain text password to the user table
                supabase.table("users").insert({
                    "username": ad['username'], "p": ad['password_hash'], 
                    "must_reset_password": True, "display_name": ad['username']
                }).execute()
                supabase.table("applications").update({'status': 'accepted'}).eq("id", aid).execute()
        return redirect(url_for('admin'))

    apps = supabase.table("applications").select("*").eq("status", "pending").execute().data
    users = supabase.table("users").select("*").execute().data
    c = get_layout("Admin")
    return render_template_string("""
    <style>{{css}}</style>{{header|safe}}<div class="layout">{{sidebar|safe}}
    <div class="main-content">
        <h2>Admin</h2>
        <div class="card">
            <h3>Pending Apps</h3>
            {% for a in apps %}
            <div class="application-card">
                <p><strong>{{a.username}}</strong></p>
                <form method="post">
                    <input type="hidden" name="action" value="accept_application">
                    <input type="hidden" name="app_id" value="{{a.id}}">
                    <button type="submit" class="btn btn-success">Accept</button>
                </form>
            </div>
            {% endfor %}
        </div>
    </div></div>
    """, **c, apps=apps, users=users)

# --- Remaining Core Logic ---
def get_layout(active):
    u = session.get('u', '')
    pfp = get_pfp(u)
    is_u_admin = is_admin(u)
    disp = get_display_name(u)
    pending = count_pending_applications()
    
    header = f'<div class="header"><div class="logo">✦ Nexus</div><div class="user-info"><img src="{pfp}" class="user-avatar"><span>{disp}</span></div></div>'
    tabs = [("/", "Dashboard", "fa-home"), ("/games", "Games", "fa-gamepad"), ("/chat", "Chat", "fa-comments"), ("/users", "Users", "fa-users")]
    if is_u_admin: tabs.insert(1, ("/admin", "Admin", "fa-crown"))
    
    sb = '<div class="sidebar">'
    for url, name, icon in tabs:
        act = "active" if active == name else ""
        dot = '<span class="pending-dot"></span>' if name == "Admin" and pending > 0 else ""
        sb += f'<a href="{url}" class="nav-item {act}"><i class="fas {icon}"></i><span>{name}</span>{dot}</a>'
    sb += '<div class="divider"></div><a href="/logout" class="nav-item">Logout</a></div>'
    
    return {"header": header, "sidebar": sb, "announcement": "", "u": u, "css": CSS, "live": LIVE_JS}

@app.route('/')
def home():
    c = get_layout("Dashboard")
    return render_template_string("<style>{{css}}</style>{{header|safe}}<div class='layout'>{{sidebar|safe}}<div class='main-content'><h1>Welcome</h1></div></div>", **c)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

if __name__ == '__main__':
    if supabase:
        try:
            res = supabase.table("users").select("username").eq("username", "Mega").execute()
            if not res.data:
                supabase.table("users").insert({"username":"Mega","p":"defaultpass","must_reset_password":True,"display_name":"Mega"}).execute()
                supabase.table("admins").insert({"username":"Mega"}).execute()
        except: pass
    app.run(port=int(os.environ.get("PORT", 3000)), host='0.0.0.0')
