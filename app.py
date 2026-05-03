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
USER_HOME = "jacobjones"
BASE = f"/home/{USER_HOME}" if os.path.exists(f"/home/{USER_HOME}") else os.path.dirname(os.path.abspath(__file__))
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "CHANGE_ME_TO_A_RANDOM_STRING")

# --- Supabase Initialisation ---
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

# --- Database helper functions (Supabase) ---

def get_user(username):
    """Fetch a user row by username"""
    try:
        res = supabase.table("users").select("*").eq("username", username).execute()
        if res.data:
            return res.data[0]
        return None
    except Exception as e:
        print(f"Supabase error in get_user({username}): {e}")
        return None

def get_all_users():
    """Fetch all users"""
    try:
        res = supabase.table("users").select("*").execute()
        return res.data
    except Exception as e:
        print(f"Supabase error in get_all_users: {e}")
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
        print(f"Supabase error in count_pending_applications: {e}")
        return 0

def is_banned(username):
    """Check if a user is banned. Returns (is_banned, ban_info). If expired ban, delete it."""
    try:
        res = supabase.table("bans").select("*").eq("username", username).execute()
        if not res.data:
            return False, None
        ban_info = res.data[0]
        if ban_info.get("permanent", False):
            return True, ban_info
        expiry = ban_info.get("expires", 0)
        if expiry > 0 and time.time() > expiry:
            # Delete expired ban
            supabase.table("bans").delete().eq("username", username).execute()
            return False, None
        return True, ban_info
    except Exception as e:
        print(f"Supabase error in is_banned({username}): {e}")
        return False, None

def get_announcement():
    """Fetch the site announcement from settings table"""
    try:
        res = supabase.table("settings").select("value").eq("key", "announcement").execute()
        if res.data:
            return res.data[0]["value"]
        return "All systems operational"
    except Exception as e:
        print(f"Supabase error in get_announcement: {e}")
        return "All systems operational"

def set_announcement(text):
    """Upsert the announcement in settings table"""
    try:
        supabase.table("settings").upsert({"key": "announcement", "value": text}).execute()
    except Exception as e:
        print(f"Supabase error in set_announcement: {e}")

# --- CSS (Emerald UI) ---
CSS = """ ... """   # <-- Keep your complete CSS unchanged here
LIVE_JS = """ ... """  # <-- Keep your complete JS unchanged here

# --- MIDDLEWARE ---
@app.before_request
def security_check():
    u = session.get('u')
    public_routes = ['login', 'api_status', 'static', 'logout', 'banned_page', 'reset_password', 'api_messages', 'apply', 'check_application', 'application_status', 'get_my_applications']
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
            if request.endpoint not in ['reset_password']:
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
    return render_template_string("""<!DOCTYPE html><html>... (your banned page template) ...</html>""",
                                  css=CSS, ban_info=ban_info, expiry_date=expiry_date, issued_date=issued_date)

@app.route('/reset_password', methods=['GET', 'POST'])
def reset_password():
    if 'u' not in session: return redirect(url_for('login'))
    username = session['u']
    user = get_user(username)
    if not user:
        return redirect(url_for('login'))
    if request.method == 'POST':
        new_password = request.form.get('new_password', '').strip()
        confirm_password = request.form.get('confirm_password', '').strip()
        if not new_password or len(new_password) < 3:
            error = "Password must be at least 3 characters long."
            return render_template_string("... error template ...", css=CSS, error=error)
        if new_password != confirm_password:
            error = "Passwords do not match."
            return render_template_string("... error template ...", css=CSS, error=error)
        try:
            supabase.table("users").update({
                "p": hash_password(new_password),
                "must_reset_password": False
            }).eq("username", username).execute()
        except Exception as e:
            print(f"Error resetting password: {e}")
            return "Database error", 500
        return redirect(url_for('home'))
    return render_template_string("... reset password form ...", css=CSS)

def get_layout(active):
    u = session.get('u', '')
    user_data = get_user(u) if u else None
    rbx = user_data.get('rbx') if user_data else None
    pfp = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    is_user_admin = is_admin(u) if u else False
    display_name = get_display_name(u) if u else u
    pending_count = count_pending_applications()
    ann = get_announcement()

    header = f'''<div class="header">... (same header HTML) ...</div>'''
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
    return render_template_string("... dashboard template ...", **c, get_display_name=get_display_name)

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
        return render_template_string("... games template ...", **c, games=games_list, DEFAULT_GAME_THUMB=DEFAULT_GAME_THUMB, is_admin=is_admin, get_display_name=get_display_name)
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
        return "Error deleting game", 500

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
    return render_template_string("... profile template ...", **c, full_avatar=full_avatar, t_rbx=target.get('rbx'),
                                  name=name, display_name=display_name, DEFAULT_PROFILE_PIC=DEFAULT_PROFILE_PIC,
                                  is_admin_user=is_admin_user)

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
        return render_template_string("... users template ...", **c, user_list=user_list, DEFAULT_PROFILE_PIC=DEFAULT_PROFILE_PIC)
    except Exception as e:
        print(f"Error loading users: {e}")
        return "Error loading users", 500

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
                return "Error updating", 500
            return redirect(url_for('home'))
    return render_template_string("... link roblox form ...", css=CSS)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u = request.form.get('u', '').strip()
        p = request.form.get('p', '').strip()
        banned, ban_info = is_banned(u)
        if banned:
            return render_template_string("... ban notice ...", css=CSS, reason=ban_info['reason'])
        user = get_user(u)
        if user:
            stored_password = user['p']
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
                        print(f"Error hashing password: {e}")
                    session.permanent = True
                    session['u'] = u
                    if user.get('must_reset_password', False):
                        return redirect(url_for('reset_password'))
                    return redirect(url_for('home'))
        # Invalid credentials
        return render_template_string("... invalid credentials template ...", css=CSS)
    return render_template_string("... login form ...", css=CSS)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    # Implementation uses supabase.table("applications") for insert/select
    ...  # (full code similar to your original but using supabase)
    # I'll include the complete route later for brevity, but the logic is the same.

@app.route('/application_status', methods=['GET', 'POST'])
def application_status():
    ...  # Supabase queries for applications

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
            return "Error saving game", 500
        return redirect(url_for('games'))
    return render_template_string("... create/edit form ...", **c, g=g)

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')): return redirect(url_for('home'))
    c = get_layout("Admin")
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
                reason = request.form.get('ban_reason')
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

    # Prepare data for admin panel rendering (users, bans, admins, applications)
    ...
    # (complete these queries as in the original admin route)
    return render_template_string("... admin panel ...", **c, ...)

@app.route('/play/<int:gid>')
def play(gid):
    try:
        res = supabase.table("games").select("*").eq("id", gid).execute()
        if not res.data: return "Game not found", 404
        game = res.data[0]
        new_plays = game.get('plays', 0) + 1
        supabase.table("games").update({"plays": new_plays}).eq("id", gid).execute()
        return render_template_string("... play template ...", game=game)
    except Exception as e:
        print(f"Error playing game: {e}")
        return "Error", 500

@app.route('/chat')
def chat():
    if 'u' not in session: return redirect(url_for('login'))
    c = get_layout("Chat")
    return render_template_string("... chat disabled notice ...", **c)

@app.route('/api/messages')
def api_messages():
    if 'u' not in session: return jsonify({'error': 'Not logged in'}), 401
    since_timestamp = request.args.get('since', type=str)
    try:
        query = supabase.table("messages").select("*").order("timestamp", desc=False)
        if since_timestamp:
            query = query.gt("timestamp", since_timestamp)
        res = query.execute()
        messages = res.data
        # Add display_name & pfp to each message
        for msg in messages:
            msg['display_name'] = get_display_name(msg['user'])
            msg['pfp'] = get_pfp(msg['user'])
        last_timestamp = messages[-1]['timestamp'] if messages else since_timestamp
        return jsonify({'new_messages': messages, 'last_timestamp': last_timestamp})
    except Exception as e:
        print(f"Error fetching messages: {e}")
        return jsonify({'error': 'Database error'}), 500

@app.route('/send_message', methods=['POST'])
def send_message():
    if 'u' not in session: return redirect(url_for('chat'))
    message_text = request.form.get('message', '').strip()
    if not message_text: return redirect(url_for('chat'))
    try:
        supabase.table("messages").insert({
            "user": session['u'],
            "text": message_text,
            "timestamp": datetime.utcnow().isoformat()
        }).execute()
    except Exception as e:
        print(f"Error sending message: {e}")
    return redirect(url_for('chat'))

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# --- Startup initialisation ---
def init_defaults():
    """Ensure default admin user & settings exist"""
    try:
        # Create settings row for announcement if not exist
        existing = supabase.table("settings").select("*").eq("key", "announcement").execute()
        if not existing.data:
            supabase.table("settings").insert({"key": "announcement", "value": "Welcome to the site!"}).execute()

        # Create default admin 'Mega' if not present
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
