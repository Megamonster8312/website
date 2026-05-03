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
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "CHANGE_ME_TO_A_RANDOM_STRING")

# Supabase Initialisation
supabase_url = os.environ.get("SUPABASE_URL")
supabase_key = os.environ.get("SUPABASE_KEY")
if not supabase_url or not supabase_key:
    raise RuntimeError("SUPABASE_URL and SUPABASE_KEY environment variables must be set")
supabase: Client = create_client(supabase_url, supabase_key)

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

# --- Helper Functions ---
def hash_password(password):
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

def get_user(username):
    try:
        res = supabase.table("users").select("*").eq("username", username).execute()
        return res.data[0] if res.data else None
    except Exception as e:
        print(f"Supabase error get_user({username}): {e}")
        return None

def get_all_users():
    try:
        res = supabase.table("users").select("*").execute()
        return res.data
    except Exception as e:
        print(f"Supabase error get_all_users: {e}")
        return []

def is_admin(username):
    user = get_user(username)
    return user.get("is_admin", False) if user else False

def get_display_name(username):
    user = get_user(username)
    return user.get("display_name", username) if user else username

def get_pfp(username):
    user = get_user(username)
    rbx = user.get("rbx") if user else None
    return get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC

def count_pending_applications():
    try:
        res = supabase.table("applications").select("*", count="exact").eq("status", "pending").execute()
        return res.count
    except Exception as e:
        print(f"Supabase error count_pending: {e}")
        return 0

def is_banned(username):
    try:
        res = supabase.table("bans").select("*").eq("username", username).execute()
        if not res.data:
            return False, None
        ban_info = res.data[0]
        if ban_info.get("permanent", False):
            return True, ban_info
        expiry = ban_info.get("expires", 0)
        if expiry > 0 and time.time() > expiry:
            supabase.table("bans").delete().eq("username", username).execute()
            return False, None
        return True, ban_info
    except Exception as e:
        print(f"Supabase error is_banned({username}): {e}")
        return False, None

def get_announcement():
    try:
        res = supabase.table("settings").select("value").eq("key", "announcement").execute()
        return res.data[0]["value"] if res.data else "All systems operational"
    except Exception as e:
        print(f"Supabase error get_announcement: {e}")
        return "All systems operational"

def set_announcement(text):
    try:
        supabase.table("settings").upsert({"key": "announcement", "value": text}).execute()
    except Exception as e:
        print(f"Supabase error set_announcement: {e}")

# --- CSS (Emerald UI) ---
CSS = """ ... """  # ← paste your full CSS string here
LIVE_JS = """ ... """  # ← paste your full JS string here

# --- MIDDLEWARE ---
@app.before_request
def security_check():
    u = session.get('u')
    public_routes = ['login', 'api_status', 'static', 'logout', 'banned_page', 'reset_password',
                     'api_messages', 'apply', 'application_status', 'link_roblox']
    if request.endpoint in public_routes:
        return None
    if u:
        banned, ban_info = is_banned(u)
        if banned:
            session['banned'] = True
            if request.endpoint != 'banned_page':
                return redirect(url_for('banned_page'))
        user_data = get_user(u)
        if user_data and user_data.get('must_reset_password', False):
            if request.endpoint not in ['reset_password', 'link_roblox']:
                return redirect(url_for('reset_password'))
        if user_data and not user_data.get('rbx'):
            if request.endpoint not in ['link_roblox', 'reset_password']:
                return redirect(url_for('link_roblox'))

### --- ROUTES ---
@app.route('/api/status')
def api_status():
    u = session.get('u', '')
    banned, _ = is_banned(u) if u else (False, None)
    return jsonify({"u": u, "banned": banned})

@app.route('/banned')
def banned_page():
    u = session.get('u')
    if not u: return redirect(url_for('login'))
    banned, ban_info = is_banned(u)
    if not banned: return redirect(url_for('home'))
    expiry_date = datetime.fromtimestamp(ban_info['expires']).strftime('%Y-%m-%d %H:%M:%S') if not ban_info.get('permanent') else 'N/A'
    issued_date = datetime.fromtimestamp(ban_info.get('issued_at', time.time())).strftime('%Y-%m-%d %H:%M:%S')
    return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="ban-notice"><i class="fas fa-ban"></i><h1>Account Suspended</h1><p><strong>Reason:</strong> {{ ban_info.reason }}</p><p><strong>Duration:</strong> {% if ban_info.permanent %}Permanent{% else %}Until {{ expiry_date }}{% endif %}</p><p><strong>Issued by:</strong> {{ ban_info.issued_by }}</p><p><strong>Date:</strong> {{ issued_date }}</p><hr><p>If you believe this is a mistake, please contact support.</p><a href="/logout" class="btn btn-primary" style="margin-top:24px; display:inline-block;">Return to Login</a></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS, ban_info=ban_info, expiry_date=expiry_date, issued_date=issued_date, live=LIVE_JS)

@app.route('/reset_password', methods=['GET', 'POST'])
def reset_password():
    if 'u' not in session: return redirect(url_for('login'))
    username = session['u']
    if request.method == 'POST':
        new_password = request.form.get('new_password', '').strip()
        confirm_password = request.form.get('confirm_password', '').strip()
        if not new_password or len(new_password) < 3:
            error = "Password must be at least 3 characters long."
            return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-key" style="font-size: 48px; color: #fbbf24; margin-bottom: 16px;"></i><h2>Reset Password</h2><p style="color: #ff6b6b; margin-bottom: 20px;">{{ error }}</p><form method="post"><div class="form-group"><input type="password" name="new_password" placeholder="New Password" required></div><div class="form-group"><input type="password" name="confirm_password" placeholder="Confirm Password" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Update Password</button></form></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, error=error, live=LIVE_JS)
        if new_password != confirm_password:
            error = "Passwords do not match."
            return render_template_string("""<!DOCTYPE html><html>... same as above ...</html>""",
                css=CSS, error=error, live=LIVE_JS)
        try:
            supabase.table("users").update({"p": hash_password(new_password), "must_reset_password": False}).eq("username", username).execute()
        except Exception as e:
            print(f"Password reset error: {e}")
            return "Database error", 500
        return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-key" style="font-size: 48px; color: #fbbf24; margin-bottom: 16px;"></i><h2>Set Your Password</h2><p style="color: #9a9aae; margin-bottom: 24px;">Your account was created by an administrator. Please set a secure password.</p><form method="post"><div class="form-group"><input type="password" name="new_password" placeholder="New Password" required autofocus></div><div class="form-group"><input type="password" name="confirm_password" placeholder="Confirm Password" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Set Password</button></form></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS, live=LIVE_JS)

def get_layout(active):
    u = session.get('u', '')
    user_data = get_user(u) if u else None
    rbx = user_data.get('rbx') if user_data else None
    pfp = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    is_user_admin = is_admin(u) if u else False
    display_name = get_display_name(u) if u else u
    pending_count = count_pending_applications()
    ann = get_announcement()
    header = f'''<div class="header"><div class="logo">✦ Nexus</div><div class="user-info" onclick="location.href='/profile/{u}'"><img src="{pfp}" class="user-avatar"><span class="username">{display_name}</span><i class="fas fa-chevron-down" style="font-size: 12px; color: #8b8b9e;"></i></div></div>'''
    tabs = [("/", "Dashboard", "fa-home"), ("/games", "Games", "fa-gamepad"), ("/chat", "Chat", "fa-comments"), ("/users", "Users", "fa-users"), ("/create", "Create", "fa-plus-circle")]
    if is_user_admin: tabs.insert(2, ("/admin", "Admin", "fa-crown"))
    sidebar_items = []
    for url, name, icon in tabs:
        active_class = "active" if active == name else ""
        red_dot = '<span class="pending-dot"></span>' if name == "Admin" and pending_count > 0 else ''
        sidebar_items.append(f'<a href="{url}" class="nav-item {active_class}"><i class="fas {icon}"></i><span>{name}</span>{red_dot}</a>')
    sidebar = f'''<div class="sidebar">{" ".join(sidebar_items)}<div class="divider"></div><a href="/logout" class="nav-item logout-item"><i class="fas fa-sign-out-alt"></i><span>Logout</span></a></div>'''
    announcement = f'<div class="announcement"><i class="fas fa-bullhorn"></i> {ann}</div>'
    return {"header": header, "sidebar": sidebar, "announcement": announcement, "u": u, "live": LIVE_JS, "css": CSS}

@app.route('/')
def home():
    if 'u' not in session: return redirect(url_for('login'))
    c = get_layout("Dashboard")
    return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><div class="card welcome-card"><div class="welcome-icon"><i class="fas fa-hand-peace"></i></div><h1 class="welcome-title">Welcome back, {{ get_display_name(u) }}!</h1><p class="welcome-text">Explore games, share media, and connect with the community. Start your journey by checking out the latest games or uploading your own creations.</p></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c, get_display_name=get_display_name)

@app.route('/games')
def games():
    if 'u' not in session: return redirect(url_for('login'))
    c = get_layout("Games")
    try:
        games_res = supabase.table("games").select("*").execute()
        games_list = []
        for game in games_res.data:
            games_list.append({
                'id': game['id'],
                'title': game.get('title'),
                'creator': game.get('creator'),
                'thumb': game.get('thumb', DEFAULT_GAME_THUMB),
                'creator_display': get_display_name(game.get('creator'))
            })
        return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; flex-wrap: wrap; gap: 16px;"><h2><i class="fas fa-gamepad"></i> All Games</h2><a href="/create" class="btn btn-primary"><i class="fas fa-plus"></i> Create Game</a></div><div class="grid">{% for g in games %}<div class="card game-card" onclick="location.href='/play/{{g.id}}'"><img src="{{g.thumb}}" class="media-preview" onerror="this.src='{{ DEFAULT_GAME_THUMB }}'"><div class="media-title">{{g.title}}</div><div class="media-creator"><i class="fas fa-user"></i> {{g.creator_display}}</div>{% if g.creator == u or is_admin(u) %}<div style="display: flex; gap: 8px; padding: 0 16px 16px 16px;"><a href="/edit/{{g.id}}" class="manage-link" onclick="event.stopPropagation()"><i class="fas fa-edit"></i> Edit</a><a href="/delete_game/{{g.id}}" class="manage-link" onclick="event.stopPropagation(); return confirm('Delete this game? This cannot be undone.')" style="color: #f87171;"><i class="fas fa-trash"></i> Delete</a></div>{% endif %}</div>{% endfor %}</div>{% if not games %}<div class="card" style="text-align:center;"><i class="fas fa-gamepad" style="font-size: 56px; color: #7cb8ff; margin-bottom: 20px;"></i><h3>No Games Yet</h3><p style="color: #9a9aae; margin-bottom: 20px;">Be the first to create a game!</p><a href="/create" class="btn btn-primary"><i class="fas fa-plus"></i> Create Game</a></div>{% endif %}</div></div></div><script>{{ live|safe }}</script></body></html>""",
            **c, games=games_list, DEFAULT_GAME_THUMB=DEFAULT_GAME_THUMB, is_admin=is_admin, get_display_name=get_display_name)
    except Exception as e:
        print(f"Error loading games: {e}")
        return "Error loading games", 500

@app.route('/delete_game/<int:gid>')
def delete_game(gid):
    if 'u' not in session: return redirect(url_for('login'))
    try:
        res = supabase.table("games").select("*").eq("id", gid).execute()
        if not res.data: return "Game not found", 404
        game = res.data[0]
        if game['creator'] != session['u'] and not is_admin(session['u']):
            return redirect(url_for('games'))
        supabase.table("games").delete().eq("id", gid).execute()
        return redirect(url_for('games'))
    except Exception as e:
        print(f"Error deleting game: {e}")
        return "Error", 500

@app.route('/profile/<name>')
def profile(name):
    if 'u' not in session: return redirect(url_for('login'))
    c = get_layout("Users")
    target = get_user(name)
    if not target: return "User not found", 404
    rbx = target.get('rbx')
    full_avatar = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    is_admin_user = is_admin(name)
    display_name = get_display_name(name)
    return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><div class="card profile-container"><img src="{{ full_avatar }}" class="profile-avatar" onerror="this.src='{{ DEFAULT_PROFILE_PIC }}'"><div><div class="profile-name">{{ display_name }}{% if is_admin_user %}<span class="admin-badge"><i class="fas fa-crown"></i> Admin</span>{% endif %}</div><div class="profile-display-name"><i class="fas fa-at"></i> @{{ name }}</div><div class="profile-roblox"><i class="fab fa-roblox"></i> {{ t_rbx }}</div></div></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c, full_avatar=full_avatar, t_rbx=target.get('rbx'), name=name, display_name=display_name,
        DEFAULT_PROFILE_PIC=DEFAULT_PROFILE_PIC, is_admin_user=is_admin_user)

@app.route('/users')
def users():
    if 'u' not in session: return redirect(url_for('login'))
    c = get_layout("Users")
    try:
        all_users = get_all_users()
        user_list = []
        for user in all_users:
            name = user['username']
            banned, _ = is_banned(name)
            rbx = user.get('rbx')
            pfp = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
            user_list.append({
                'name': name,
                'display_name': user.get('display_name', name),
                'pfp': pfp,
                'banned': banned,
                'is_admin': user.get('is_admin', False)
            })
        return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-users"></i> Community</h2><div class="grid">{% for usr in user_list %}<div class="card game-card" onclick="location.href='/profile/{{usr.name}}'"><img src="{{usr.pfp}}" class="media-preview" onerror="this.src='{{ DEFAULT_PROFILE_PIC }}'"><div class="media-title">{{usr.display_name}}{% if usr.is_admin %}<span class="admin-badge"><i class="fas fa-crown"></i> Admin</span>{% endif %}</div><div class="media-creator"><i class="fas fa-at"></i> @{{usr.name}}</div>{% if usr.banned %}<div style="color: #f87171; font-weight: 500;">Suspended</div>{% endif %}</div>{% endfor %}</div></div></div><script>{{ live|safe }}</script></body></html>""",
            **c, user_list=user_list, DEFAULT_PROFILE_PIC=DEFAULT_PROFILE_PIC)
    except Exception as e:
        print(f"Error loading users: {e}")
        return "Error", 500

@app.route('/link_roblox', methods=['GET', 'POST'])
def link_roblox():
    if 'u' not in session: return redirect(url_for('login'))
    if request.method == 'POST':
        rbx = request.form.get('rbx_user', '').strip()
        if rbx:
            try:
                supabase.table("users").update({"rbx": rbx}).eq("username", session['u']).execute()
            except Exception as e:
                print(f"Error linking Roblox: {e}")
                return "Error", 500
            return redirect(url_for('home'))
    return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fab fa-roblox" style="font-size: 56px; color: #00a2ff; margin-bottom: 20px;"></i><h2>Connect Roblox</h2><p style="color: #9a9aae; margin-bottom: 32px;">Enter your Roblox username to continue</p><form method="post"><div class="form-group"><input type="text" name="rbx_user" placeholder="Roblox Username" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Connect</button></form></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS, live=LIVE_JS)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u = request.form.get('u', '').strip()
        p = request.form.get('p', '').strip()
        banned, ban_info = is_banned(u)
        if banned:
            return render_template_string("""<div class="ban-notice">... reason: {{ reason }} ...""", css=CSS, reason=ban_info['reason'])
        user = get_user(u)
        if user:
            stored_password = user['p']
            # Check if stored password is already SHA-256 hashed
            if len(stored_password) == 64 and all(c in '0123456789abcdef' for c in stored_password):
                if stored_password == hash_password(p):
                    session.permanent = True
                    session['u'] = u
                    if user.get('must_reset_password', False):
                        return redirect(url_for('reset_password'))
                    return redirect(url_for('home'))
            else:
                if stored_password == p:
                    try:
                        supabase.table("users").update({"p": hash_password(p)}).eq("username", u).execute()
                    except Exception as e:
                        print(f"Password hash upgrade error: {e}")
                    session.permanent = True
                    session['u'] = u
                    if user.get('must_reset_password', False):
                        return redirect(url_for('reset_password'))
                    return redirect(url_for('home'))
        return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 420px; margin: 60px auto; text-align: center;"><i class="fas fa-exclamation-triangle" style="font-size: 56px; color: #f87171; margin-bottom: 20px;"></i><h2>Login Failed</h2><p style="color:#f87171; margin-bottom: 24px;">Invalid username or password</p><a href="/login" class="btn btn-primary" style="width:100%;">Try Again</a></div><script>{{ live|safe }}</script></body></html>""",
            css=CSS, live=LIVE_JS)
    return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 420px; margin: 60px auto; text-align: center;"><i class="fas fa-gem" style="font-size: 56px; color: #7cb8ff; margin-bottom: 20px;"></i><h2>Welcome</h2><p style="color:#9a9aae; margin-bottom: 32px;">Sign in to your account</p><form method="post"><div class="form-group"><input name="u" placeholder="Username" required></div><div class="form-group"><input type="password" name="p" placeholder="Password" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Sign In</button></form><p style="margin-top: 20px;"><a href="/apply" style="color: #7cb8ff; text-decoration: none; display: inline-block; margin: 10px 0; padding: 10px 20px; background: rgba(124, 184, 255, 0.15); border-radius: 40px; border: 1px solid rgba(124, 184, 255, 0.3);">Apply for Account</a><br><a href="/application_status" style="color: #7cb8ff; text-decoration: none; display: inline-block; margin: 10px 0; padding: 10px 20px; background: rgba(45, 212, 191, 0.15); border-radius: 40px; border: 1px solid rgba(45, 212, 191, 0.3);">Check Application Status</a></p></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS, live=LIVE_JS)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        about = request.form.get('about', '').strip()
        interests = request.form.get('interests', '').strip()
        if not username or not password or not about or not interests:
            return render_template_string("""<div class="card">All fields required</div>""", css=CSS)
        # Check if user already exists
        if get_user(username):
            return render_template_string("""<div class="card">Username taken</div>""", css=CSS)
        # Check existing application
        app_res = supabase.table("applications").select("*").eq("username", username).execute()
        if app_res.data:
            app_data = app_res.data[0]
            status = app_data.get('status', 'pending')
            status_color = '#4ade80' if status == 'accepted' else ('#f87171' if status == 'denied' else '#fbbf24')
            return render_template_string("""... application status display ...""", css=CSS, status=status, status_color=status_color, app_id=app_data['app_id'])
        # Create application
        app_id = f"APP_{int(time.time())}_{secrets.token_hex(4)}"
        supabase.table("applications").insert({
            "app_id": app_id,
            "username": username,
            "password_hash": hash_password(password),
            "about": about,
            "interests": interests,
            "timestamp": time.time(),
            "status": "pending"
        }).execute()
        session['last_applied_id'] = app_id
        return render_template_string("""... application submitted ...""", css=CSS, app_id=app_id, password=password)
    return render_template_string("""... application form ...""", css=CSS)

@app.route('/application_status', methods=['GET', 'POST'])
def application_status():
    if request.method == 'POST':
        app_id = request.form.get('app_id', '').strip()
        res = supabase.table("applications").select("*").eq("app_id", app_id).execute()
        if res.data:
            app_data = res.data[0]
            status = app_data.get('status', 'pending')
            status_color = '#4ade80' if status == 'accepted' else ('#f87171' if status == 'denied' else '#fbbf24')
            timestamp = datetime.fromtimestamp(app_data['timestamp']).strftime('%Y-%m-%d %H:%M:%S')
            return render_template_string("""... status display ...""", css=CSS, status=status, status_color=status_color,
                app_id=app_id, username=app_data['username'], timestamp=timestamp)
        else:
            return render_template_string("""... not found ...""", css=CSS)
    # GET: show last applied if available
    last_id = session.get('last_applied_id')
    if last_id:
        res = supabase.table("applications").select("*").eq("app_id", last_id).execute()
        if res.data:
            app_data = res.data[0]
            status = app_data.get('status', 'pending')
            status_color = '#4ade80' if status == 'accepted' else ('#f87171' if status == 'denied' else '#fbbf24')
            timestamp = datetime.fromtimestamp(app_data['timestamp']).strftime('%Y-%m-%d %H:%M:%S')
            return render_template_string("""... status of recent ...""", css=CSS, status=status, status_color=status_color,
                app_id=last_id, username=app_data['username'], timestamp=timestamp)
    return render_template_string("""... check form ...""", css=CSS)

@app.route('/create', methods=['GET', 'POST'])
@app.route('/edit/<int:gid>', methods=['GET', 'POST'])
def create_edit(gid=None):
    if 'u' not in session: return redirect(url_for('login'))
    c = get_layout("Create")
    g = None
    if gid is not None:
        try:
            res = supabase.table("games").select("*").eq("id", gid).execute()
            if res.data:
                g = res.data[0]
                if g['creator'] != session['u'] and not is_admin(session['u']):
                    return redirect(url_for('home'))
        except Exception as e:
            print(f"Error fetching game: {e}")
            return "Error", 500
    if request.method == 'POST':
        game_data = {
            "title": request.form.get('t'),
            "creator": session['u'],
            "thumb": request.form.get('i') or DEFAULT_GAME_THUMB,
            "code": request.form.get('c'),
            "plays": g.get('plays', 0) if g else 0,
            "likes": g.get('likes', 0) if g else 0,
            "liked_by": g.get('liked_by', []) if g else []
        }
        try:
            if gid is not None and g:
                supabase.table("games").update(game_data).eq("id", gid).execute()
            else:
                supabase.table("games").insert(game_data).execute()
        except Exception as e:
            print(f"Error saving game: {e}")
            return "Error", 500
        return redirect(url_for('games'))
    return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-edit"></i> {% if g %}Edit Game{% else %}Create Game{% endif %}</h2><div class="card"><form method="post"><div class="form-group"><label>Game Title</label><input name="t" value="{{ g.title if g else '' }}" required></div><div class="form-group"><label>Thumbnail URL</label><input name="i" value="{{ g.thumb if g else '' }}" placeholder="https://..."><small style="color:#9a9aae;">Leave empty for default thumbnail</small></div><div class="form-group"><label>Game Code (HTML/CSS/JS)</label><textarea name="c" rows="20">{{ g.code if g else '' }}</textarea><small style="color:#9a9aae;">Paste your game's HTML/CSS/JS code here</small></div><div style="display: flex; gap: 12px; flex-wrap: wrap;"><button type="submit" class="btn btn-primary">Save Game</button><a href="/games" class="btn btn-secondary" style="text-decoration: none;">Cancel</a></div></form></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c, g=g)

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')): return redirect(url_for('home'))
    c = get_layout("Admin")
    last_password = session.pop('last_created_password', None)
    last_user = session.pop('last_created_user', None)
    admin_added = session.pop('admin_added', None)
    admin_removed = session.pop('admin_removed', None)
    display_name_updated = session.pop('display_name_updated', None)

    if request.method == 'POST':
        action = request.form.get('action')
        try:
            if action == 'create_user':
                username = request.form.get('new_username', '').strip()
                if username and not get_user(username):
                    random_password = generate_random_password(8)
                    supabase.table("users").insert({
                        "username": username,
                        "p": hash_password(random_password),
                        "rbx": None,
                        "must_reset_password": True,
                        "display_name": username,
                        "avatar_file": None,
                        "is_admin": False
                    }).execute()
                    session['last_created_password'] = random_password
                    session['last_created_user'] = username
            elif action == 'update_display_name':
                username = request.form.get('display_name_user', '').strip()
                new_display_name = request.form.get('new_display_name', '').strip()
                if username and new_display_name:
                    supabase.table("users").update({"display_name": new_display_name}).eq("username", username).execute()
                    session['display_name_updated'] = username
            elif action == 'add_admin':
                username = request.form.get('admin_username', '').strip()
                if username:
                    supabase.table("users").update({"is_admin": True}).eq("username", username).execute()
                    session['admin_added'] = username
            elif action == 'remove_admin':
                username = request.form.get('remove_admin_username', '').strip()
                if username:
                    supabase.table("users").update({"is_admin": False}).eq("username", username).execute()
                    session['admin_removed'] = username
            elif action == 'ban':
                username = request.form.get('ban_user')
                reason = request.form.get('ban_reason', '')
                duration = request.form.get('ban_duration')
                duration_value = int(request.form.get('ban_duration_value', 0))
                if username and get_user(username):
                    expires = 0
                    permanent = False
                    if duration == 'permanent':
                        permanent = True
                    elif duration == 'hours':
                        expires = time.time() + (duration_value * 3600)
                    elif duration == 'days':
                        expires = time.time() + (duration_value * 86400)
                    elif duration == 'weeks':
                        expires = time.time() + (duration_value * 604800)
                    supabase.table("bans").upsert({
                        "username": username,
                        "reason": reason,
                        "permanent": permanent,
                        "expires": expires,
                        "issued_by": session.get('u'),
                        "issued_at": time.time()
                    }, on_conflict="username").execute()
            elif action == 'unban':
                username = request.form.get('unban_user')
                if username:
                    supabase.table("bans").delete().eq("username", username).execute()
            elif action == 'accept_application':
                app_id = request.form.get('app_id')
                app_res = supabase.table("applications").select("*").eq("app_id", app_id).execute()
                if app_res.data:
                    app_data = app_res.data[0]
                    supabase.table("users").insert({
                        "username": app_data['username'],
                        "p": app_data['password_hash'],
                        "rbx": None,
                        "must_reset_password": False,
                        "display_name": app_data['username'],
                        "avatar_file": None,
                        "is_admin": False
                    }).execute()
                    supabase.table("applications").update({
                        "status": "accepted",
                        "processed_by": session.get('u'),
                        "processed_at": time.time()
                    }).eq("app_id", app_id).execute()
            elif action == 'deny_application':
                app_id = request.form.get('app_id')
                supabase.table("applications").update({
                    "status": "denied",
                    "processed_by": session.get('u'),
                    "processed_at": time.time()
                }).eq("app_id", app_id).execute()
            elif 'a' in request.form:
                set_announcement(request.form.get('a', ''))
        except Exception as e:
            print(f"Admin action error: {e}")
            return "Database error", 500
        return redirect(url_for('admin'))

    # Fetch data for page rendering
    try:
        users_all = get_all_users()
        users_list = []
        for user in users_all:
            name = user['username']
            banned, _ = is_banned(name)
            users_list.append({
                'name': name,
                'display_name': user.get('display_name', name),
                'banned': banned,
                'must_reset': user.get('must_reset_password', False),
                'is_admin': user.get('is_admin', False)
            })
        current_admins = [u['username'] for u in users_all if u.get('is_admin')]
        apps_all = supabase.table("applications").select("*").order("timestamp", desc=True).execute()
        pending_apps = []
        processed_apps = []
        for app in apps_all.data:
            entry = {
                'app_id': app['app_id'],
                'username': app['username'],
                'about': app.get('about', ''),
                'interests': app.get('interests', ''),
                'status': app.get('status', 'pending'),
                'timestamp': datetime.fromtimestamp(app['timestamp']).strftime('%Y-%m-%d %H:%M:%S')
            }
            if app.get('status') in ['accepted', 'denied']:
                processed_apps.append(entry)
            else:
                pending_apps.append(entry)
        ann = get_announcement()
    except Exception as e:
        print(f"Admin data fetch error: {e}")
        return "Error loading admin data", 500

    return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content">
<h2><i class="fas fa-crown"></i> Admin Panel</h2>
<div class="card"><h3><i class="fas fa-user-plus"></i> Create User</h3>
<form method="post"><input type="hidden" name="action" value="create_user">
<div class="admin-form-group"><input type="text" name="new_username" placeholder="Username" required style="width:100%;"></div>
<button type="submit" class="btn btn-success">Create Account</button></form></div>
{% if last_password and last_user %}<div class="card" style="border:1px solid #3fb950;"><h3><i class="fas fa-check-circle"></i> User Created</h3><p><strong>{{ last_user }}</strong></p><p>Password: <code style="background:#1a1a24; padding:4px 8px; border-radius:8px;">{{ last_password }}</code></p><p style="color:#fbbf24; margin-top:8px;">⚠️ User must reset password on first login.</p></div>{% endif %}
{% if display_name_updated %}<div class="card" style="border:1px solid #7cb8ff;"><h3><i class="fas fa-user-edit"></i> Display Name Updated</h3><p><strong>{{ display_name_updated }}</strong>'s display name has been updated.</p></div>{% endif %}
{% if admin_added %}<div class="card" style="border:1px solid #7cb8ff;"><h3><i class="fas fa-user-shield"></i> Admin Added</h3><p><strong>{{ admin_added }}</strong> is now an administrator.</p></div>{% endif %}
{% if admin_removed %}<div class="card" style="border:1px solid #ff6b6b;"><h3><i class="fas fa-user-minus"></i> Admin Removed</h3><p><strong>{{ admin_removed }}</strong> is no longer an administrator.</p></div>{% endif %}
<div class="card"><h3><i class="fas fa-user-edit"></i> Update Display Name</h3>
<form method="post"><input type="hidden" name="action" value="update_display_name">
<div class="admin-form-group"><input type="text" name="display_name_user" placeholder="Username" required style="width:100%;"></div>
<div class="admin-form-group"><input type="text" name="new_display_name" placeholder="New Display Name" required style="width:100%;"></div>
<button type="submit" class="btn btn-primary"><i class="fas fa-pen"></i> Update Display Name</button></form></div>
<div class="card"><h3><i class="fas fa-user-shield"></i> Manage Admins</h3>
<div style="display:flex; gap:20px; flex-wrap:wrap;">
<form method="post" style="flex:1;"><input type="hidden" name="action" value="add_admin">
<div class="admin-form-group"><input type="text" name="admin_username" placeholder="Username to add as admin" required style="width:100%;"></div>
<button type="submit" class="btn btn-primary"><i class="fas fa-plus"></i> Add Admin</button></form>
<form method="post" style="flex:1;"><input type="hidden" name="action" value="remove_admin">
<div class="admin-form-group"><input type="text" name="remove_admin_username" placeholder="Username to remove from admin" required style="width:100%;"></div>
<button type="submit" class="btn btn-danger"><i class="fas fa-trash"></i> Remove Admin</button></form></div>
{% if current_admins %}<div style="margin-top:16px;"><strong>Current Admins:</strong><div style="display:flex; flex-wrap:wrap; gap:8px; margin-top:8px;">{% for admin in current_admins %}<span style="background:rgba(124,184,255,0.15); padding:4px 12px; border-radius:20px;"><i class="fas fa-crown" style="color:#7cb8ff;"></i> {{ admin }}</span>{% endfor %}</div></div>{% endif %}</div>
<div class="card"><h3><i class="fas fa-bullhorn"></i> Announcement</h3>
<form method="post"><div class="admin-form-group"><input type="text" name="a" value="{{ ann }}" placeholder="Announcement text" style="width:100%;"></div>
<button type="submit" class="btn btn-primary">Update Announcement</button></form></div>
<div class="card"><h3><i class="fas fa-gavel"></i> Ban User</h3>
<form method="post"><input type="hidden" name="action" value="ban">
<div class="admin-form-group"><input type="text" name="ban_user" placeholder="Username" required style="width:100%;"></div>
<div class="admin-form-group"><input type="text" name="ban_reason" placeholder="Reason" required style="width:100%;"></div>
<div class="admin-form-row"><select name="ban_duration"><option value="hours">Hours</option><option value="days">Days</option><option value="weeks">Weeks</option><option value="permanent">Permanent</option></select>
<input type="number" name="ban_duration_value" placeholder="Duration" value="1">
<button type="submit" class="btn btn-danger">Ban User</button></div></form></div>
<div class="card"><h3><i class="fas fa-unlock-alt"></i> Unban User</h3>
<form method="post"><input type="hidden" name="action" value="unban">
<div class="admin-form-group"><input type="text" name="unban_user" placeholder="Username" required style="width:100%;"></div>
<button type="submit" class="btn btn-primary">Unban User</button></form></div>
<div class="card"><h3><i class="fas fa-user-check"></i> Pending Applications</h3>
{% if pending_apps %}{% for app in pending_apps %}<div class="application-card"><div class="application-header"><h4 style="margin:0; color:#fbbf24;">{{ app.username }}</h4><span style="color:#94a3b8; font-size:0.9em;">ID: {{ app.app_id }} | Applied: {{ app.timestamp }}</span></div><div class="application-info"><p><strong>About:</strong> {{ app.about }}</p><p><strong>Interests:</strong> {{ app.interests }}</p></div><div class="application-actions"><form method="post" style="display:inline;"><input type="hidden" name="action" value="accept_application"><input type="hidden" name="app_id" value="{{ app.app_id }}"><button type="submit" class="btn btn-success">Accept</button></form><form method="post" style="display:inline;"><input type="hidden" name="action" value="deny_application"><input type="hidden" name="app_id" value="{{ app.app_id }}"><button type="submit" class="btn btn-danger" onclick="return confirm('Are you sure you want to deny this application?')">Deny</button></form></div></div>{% endfor %}{% else %}<p style="color:#94a3b8; text-align:center; padding:20px;">No pending applications</p>{% endif %}</div>
<div class="card"><h3><i class="fas fa-history"></i> Processed Applications</h3>
{% if processed_apps %}{% for app in processed_apps %}<div class="application-card" style="background:rgba(30,41,59,0.6);"><div class="application-header"><h4 style="margin:0; color:{{ '#4ade80' if app.status == 'accepted' else '#f87171' }};">{{ app.username }} - {{ app.status|title }}</h4><span style="color:#94a3b8; font-size:0.9em;">ID: {{ app.app_id }} | Applied: {{ app.timestamp }}</span></div><div class="application-info"><p><strong>About:</strong> {{ app.about }}</p><p><strong>Interests:</strong> {{ app.interests }}</p></div></div>{% endfor %}{% else %}<p style="color:#94a3b8; text-align:center; padding:20px;">No processed applications</p>{% endif %}</div>
<div class="card"><h3><i class="fas fa-list"></i> User List</h3><div class="table-container"><table><thead><tr><th>Username</th><th>Display Name</th><th>Status</th><th>Admin</th><th>Password</th></tr></thead><tbody>{% for user in users_list %}<tr><td><strong>@{{user.name}}</strong></td><td>{{user.display_name}}</td><td>{% if user.banned %}<span class="status-banned">Banned</span>{% else %}<span class="status-active">Active</span>{% endif %}</td><td>{% if user.is_admin %}<span class="status-admin"><i class="fas fa-crown"></i> Admin</span>{% else %}—{% endif %}</td><td>{% if user.must_reset %}<span style="color:#fbbf24;">Reset Required</span>{% else %}<span style="color:#3fb950;">Set</span>{% endif %}</td></tr>{% endfor %}</tbody></table></div></div>
</div></div><script>{{ live|safe }}</script></body></html>""",
        **c, users_list=users_list, last_password=last_password, last_user=last_user,
        admin_added=admin_added, admin_removed=admin_removed, display_name_updated=display_name_updated,
        current_admins=current_admins, pending_apps=pending_apps, processed_apps=processed_apps, ann=ann)

@app.route('/play/<int:gid>')
def play(gid):
    try:
        res = supabase.table("games").select("*").eq("id", gid).execute()
        if not res.data: return "Game not found", 404
        game = res.data[0]
        new_plays = game.get('plays', 0) + 1
        supabase.table("games").update({"plays": new_plays}).eq("id", gid).execute()
        return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>*{margin:0;padding:0;box-sizing:border-box;}body{background:#0f0f13;}.game-bar{position:fixed;top:0;left:0;right:0;background:rgba(18,18,24,0.98);backdrop-filter:blur(12px);padding:14px 28px;display:flex;justify-content:space-between;align-items:center;z-index:100;border-bottom:1px solid rgba(255,255,255,0.06);}.game-title{font-size:16px;font-weight:600;color:#ffffff;}.back-btn{background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.1);padding:8px 20px;border-radius:40px;color:white;cursor:pointer;font-size:14px;font-weight:500;transition:all 0.3s ease;text-decoration:none;}.back-btn:hover{background:rgba(255,255,255,0.15);transform:scale(1.05);}@keyframes slideInUp{from{opacity:0;transform:translateY(-30px);}to{opacity:1;transform:translateY(0);}}#game-frame{width:100%;height:100vh;border:none;background:#0f0f13;}</style></head><body><div class="game-bar"><span class="game-title"><i class="fas fa-gamepad" style="margin-right:8px;"></i>{{ game.title }}</span><button class="back-btn" onclick="location.href='/games'"><i class="fas fa-arrow-left"></i> Exit Game</button></div><iframe id="game-frame" srcdoc='{{ game.code|e }}' sandbox="allow-same-origin allow-scripts allow-popups allow-forms allow-modals allow-fullscreen" style="margin-top:55px;height:calc(100vh - 55px);"></iframe><script>{{ live|safe }}</script></body></html>""",
            game=game, live=LIVE_JS)
    except Exception as e:
        print(f"Error playing game: {e}")
        return "Error", 500

@app.route('/chat')
def chat():
    if 'u' not in session: return redirect(url_for('login'))
    c = get_layout("Chat")
    return render_template_string("""<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-comments"></i> Chat</h2><div class="card" style="max-width:600px; margin:0 auto; text-align:center;"><i class="fas fa-comment-slash" style="font-size:64px; color:#fbbf24; margin-bottom:20px;"></i><h3>Chat Disabled</h3><p style="color:#9a9aae; margin-bottom:20px;">The chat feature has been temporarily disabled due to database resets causing loss of chat history. We're working on a more stable solution.</p><p style="color:#f87171; font-style:italic;">Last reset: May 3, 2026</p></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c)

@app.route('/api/messages')
def api_messages():
    if 'u' not in session: return jsonify({'error': 'Not logged in'}), 401
    since = request.args.get('since')
    try:
        query = supabase.table("messages").select("*").order("timestamp", desc=False)
        if since:
            query = query.gt("timestamp", since)
        res = query.execute()
        messages = res.data
        for msg in messages:
            msg['display_name'] = get_display_name(msg['user'])
            msg['pfp'] = get_pfp(msg['user'])
        last = messages[-1]['timestamp'] if messages else since
        return jsonify({'new_messages': messages, 'last_timestamp': last})
    except Exception as e:
        print(f"API messages error: {e}")
        return jsonify({'error': 'Database error'}), 500

@app.route('/send_message', methods=['POST'])
def send_message():
    if 'u' not in session: return redirect(url_for('chat'))
    text = request.form.get('message', '').strip()
    if not text: return redirect(url_for('chat'))
    try:
        supabase.table("messages").insert({
            "user": session['u'],
            "text": text,
            "timestamp": datetime.utcnow().isoformat()
        }).execute()
    except Exception as e:
        print(f"Error sending message: {e}")
    return redirect(url_for('chat'))

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

def init_defaults():
    """Create default admin and settings if not exist"""
    try:
        # Ensure announcement setting exists
        ann = supabase.table("settings").select("*").eq("key", "announcement").execute()
        if not ann.data:
            supabase.table("settings").insert({"key": "announcement", "value": "Welcome to the site!"}).execute()
        # Create default admin Mega if not present
        mega = get_user("Mega")
        if not mega:
            supabase.table("users").insert({
                "username": "Mega",
                "p": hash_password("defaultpass"),
                "rbx": "Megamonster8312",
                "must_reset_password": True,
                "display_name": "Mega",
                "avatar_file": None,
                "is_admin": True
            }).execute()
            print("📌 Default admin 'Mega' created")
    except Exception as e:
        print(f"Warning: Could not initialise defaults - {e}")

if __name__ == '__main__':
    init_defaults()
    import sys
    debug_mode = '--debug' in sys.argv
    port = int(os.environ.get("PORT", 3000))
    print(f"🚀 Starting server on port {port} (debug={debug_mode})...")
    app.run(debug=debug_mode, port=port, host='0.0.0.0')
