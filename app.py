import os
import time
import secrets
import string
import hashlib
import requests
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from datetime import timedelta, datetime
from werkzeug.middleware.proxy_fix import ProxyFix
from supabase import create_client, Client

### --- CONFIGURATION ---
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "CHANGE_ME_TO_A_RANDOM_STRING")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

# ---------------------------------------------------------------------------
# DATABASE SCHEMA EXPECTED IN SUPABASE
# ---------------------------------------------------------------------------
# Table: users
#   username        text  PRIMARY KEY
#   p               text  (hashed password)
#   rbx             text  (nullable)
#   must_reset_password  boolean  DEFAULT true
#   display_name    text
#   avatar_file     text  (nullable)
#   is_admin        boolean  DEFAULT false
#
# Table: games
#   id              bigint  PRIMARY KEY GENERATED ALWAYS AS IDENTITY
#   title           text
#   creator         text  (username)
#   thumb           text
#   code            text
#   plays           bigint  DEFAULT 0
#   likes           bigint  DEFAULT 0
#   liked_by        text[]  DEFAULT '{}'
#   position        integer  DEFAULT 0
#
# Table: bans
#   username        text  PRIMARY KEY
#   reason          text
#   permanent       boolean
#   expires         float8  (unix timestamp, 0 = no expiry)
#   issued_by       text
#   issued_at       float8
#
# Table: applications
#   app_id          text  PRIMARY KEY
#   username        text
#   password_hash   text
#   about           text
#   interests       text
#   timestamp       float8
#   status          text  DEFAULT 'pending'
#   processed_by    text  (nullable)
#   processed_at    float8  (nullable)
#
# Table: settings
#   key             text  PRIMARY KEY
#   value           text
#
# Table: messages
#   id              bigint  PRIMARY KEY GENERATED ALWAYS AS IDENTITY
#   user            text
#   text            text
#   timestamp       text
#
# Table: pastes
#   id              text  PRIMARY KEY
#   creator         text  (username)
#   title           text
#   content         text
#   created_at      float8
#   expires_at      float8  (0 = no expiry)
#   privacy         text  ('public', 'unlisted', 'private')
#   password        text  (nullable, hashed)
#   views           bigint  DEFAULT 0
# ---------------------------------------------------------------------------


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
        u_res = requests.post(
            "https://users.roblox.com/v1/usernames/users",
            json={"usernames": [username], "excludeBannedUsers": True},
            timeout=5,
        )
        if u_res.status_code != 200:
            return DEFAULT_PROFILE_PIC
        user_data = u_res.json()
        if 'data' not in user_data or len(user_data['data']) == 0:
            return DEFAULT_PROFILE_PIC
        uid = user_data['data'][0]['id']
        t_res = requests.get(
            f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false",
            timeout=5,
        )
        if t_res.status_code != 200:
            return DEFAULT_PROFILE_PIC
        thumb_data = t_res.json()
        if 'data' not in thumb_data or len(thumb_data['data']) == 0:
            return DEFAULT_PROFILE_PIC
        return thumb_data['data'][0]['imageUrl']
    except Exception:
        return DEFAULT_PROFILE_PIC


# --- Paste Helper Functions ---
def create_paste(creator, title, content, privacy, expires_at=0, password=None):
    """Create a new paste with a random ID."""
    paste_id = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
    if password:
        password = hash_password(password)
    supabase.table("pastes").insert({
        "id": paste_id,
        "creator": creator,
        "title": title,
        "content": content,
        "created_at": time.time(),
        "expires_at": expires_at,
        "privacy": privacy,
        "password": password,
        "views": 0,
    }).execute()
    return paste_id

def get_paste(paste_id):
    """Get a paste by ID."""
    res = supabase.table("pastes").select("*").eq("id", paste_id).execute()
    if not res.data:
        return None
    paste = res.data[0]
    # Check if expired
    if paste.get('expires_at', 0) > 0 and time.time() > paste['expires_at']:
        supabase.table("pastes").delete().eq("id", paste_id).execute()
        return None
    return paste

def update_paste(paste_id, title, content, privacy, expires_at=0, password=None):
    """Update an existing paste."""
    update_data = {
        "title": title,
        "content": content,
        "expires_at": expires_at,
        "privacy": privacy,
    }
    if password is not None:  # Only update password if provided
        update_data["password"] = hash_password(password) if password else None
    supabase.table("pastes").update(update_data).eq("id", paste_id).execute()

def delete_paste(paste_id):
    """Delete a paste by ID."""
    supabase.table("pastes").delete().eq("id", paste_id).execute()

def get_user_pastes(username):
    """Get all pastes for a user (including private ones)."""
    res = supabase.table("pastes").select("*").eq("creator", username).order("created_at", desc=True).execute()
    return res.data or []

def get_public_pastes():
    """Get all public pastes."""
    res = supabase.table("pastes").select("*").eq("privacy", "public").order("created_at", desc=True).execute()
    return res.data or []

def get_recent_pastes(limit=20):
    """Get recent public and unlisted pastes."""
    res = supabase.table("pastes").select("*").in_("privacy", ["public", "unlisted"]).order("created_at", desc=True).limit(limit).execute()
    return res.data or []


# --- Supabase helpers ---

def get_user(username):
    """Return a single user row dict or None."""
    res = supabase.table("users").select("*").eq("username", username).execute()
    return res.data[0] if res.data else None


def get_all_users():
    """Return list of all user row dicts."""
    res = supabase.table("users").select("*").execute()
    return res.data or []


def get_all_games():
    """Return list of all game row dicts, ordered by position."""
    res = supabase.table("games").select("*").order("position").execute()
    return res.data or []


def get_game(gid):
    """Return a single game row dict by integer id or None."""
    res = supabase.table("games").select("*").eq("id", gid).execute()
    return res.data[0] if res.data else None


def get_setting(key, default=""):
    """Read a value from the settings table."""
    res = supabase.table("settings").select("value").eq("key", key).execute()
    return res.data[0]['value'] if res.data else default


def set_setting(key, value):
    """Upsert a key/value pair in the settings table."""
    supabase.table("settings").upsert({"key": key, "value": value}).execute()


def is_admin(username):
    user = get_user(username)
    return bool(user and user.get('is_admin', False))


def get_display_name(username):
    user = get_user(username)
    return user.get('display_name', username) if user else username


def get_pfp(username):
    user = get_user(username)
    rbx = user.get('rbx') if user else None
    return get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC


def count_pending_applications():
    res = supabase.table("applications").select("app_id").eq("status", "pending").execute()
    return len(res.data) if res.data else 0


def is_banned(username):
    """Return (bool, ban_dict_or_None)."""
    res = supabase.table("bans").select("*").eq("username", username).execute()
    if not res.data:
        return False, None
    ban_info = res.data[0]
    if ban_info.get('permanent', False):
        return True, ban_info
    expiry = ban_info.get('expires', 0)
    if expiry and expiry > 0 and time.time() > expiry:
        # Ban has expired — remove it
        supabase.table("bans").delete().eq("username", username).execute()
        return False, None
    return True, ban_info


def move_game_to_position(gid, new_pos):
    """Move a game to a specific position and adjust others accordingly."""
    all_games = get_all_games()
    if len(all_games) <= 1:
        return  # Nothing to reorder

    # Find the game to move
    game_to_move = None
    for game in all_games:
        if game['id'] == gid:
            game_to_move = game
            break

    if game_to_move is None:
        return  # Game not found

    old_pos = game_to_move['position']
    
    # Adjust new position to be within valid range
    if new_pos < 0:
        new_pos = 0
    if new_pos >= len(all_games):
        new_pos = len(all_games) - 1

    # If position didn't change, do nothing
    if old_pos == new_pos:
        return

    # Update positions based on direction of movement
    if new_pos > old_pos:
        # Moving down: shift items between old and new positions up
        supabase.table("games").update({"position": old_pos}).eq("id", gid).execute()
        supabase.table("games").update({"position": old_pos + 1}).gte("position", old_pos + 1).lt("position", new_pos + 1).execute()
        supabase.table("games").update({"position": new_pos}).eq("id", gid).execute()
    else:
        # Moving up: shift items between old and new positions down
        supabase.table("games").update({"position": old_pos}).eq("id", gid).execute()
        supabase.table("games").update({"position": old_pos - 1}).gt("position", new_pos).lte("position", old_pos).execute()
        supabase.table("games").update({"position": new_pos}).eq("id", gid).execute()


### --- CSS (Emerald UI) ---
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
    --warning: #fbbf24;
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
    font-size: 16px;
}

body::before {
    content: '';
    position: fixed;
    inset: 0;
    background: radial-gradient(circle at 20% 30%, rgba(45, 212, 191, 0.08) 0%, transparent 40%),
                radial-gradient(circle at 80% 70%, rgba(20, 184, 166, 0.06) 0%, transparent 40%);
    pointer-events: none;
    z-index: 0;
    animation: bgPulse 15s ease infinite alternate;
}

@keyframes bgPulse { 0% { opacity: 0.5; } 100% { opacity: 1; } }

.header {
    background: rgba(12, 15, 21, 0.85);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border-light);
    padding: 0 32px;
    height: var(--header-height);
    display: flex;
    align-items: center;
    justify-content: space-between;
    position: sticky;
    top: 0;
    z-index: 100;
    animation: slideDown 0.4s ease;
}

@keyframes slideDown { from { transform: translateY(-100%); opacity: 0; } to { transform: translateY(0); opacity: 1; } }

.logo {
    font-size: 24px;
    font-weight: 700;
    letter-spacing: -0.5px;
    background: linear-gradient(135deg, #fff, var(--accent-primary));
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
    position: relative;
}

.logo::after {
    content: '';
    position: absolute;
    bottom: -4px;
    left: 0;
    width: 100%;
    height: 2px;
    background: linear-gradient(90deg, transparent, var(--accent-primary), transparent);
    transform: scaleX(0);
    transition: transform 0.3s ease;
    transform-origin: left;
}

.logo:hover::after { transform: scaleX(1); }

.user-info {
    display: flex;
    align-items: center;
    gap: 12px;
    cursor: pointer;
    padding: 6px 16px 6px 12px;
    border-radius: 40px;
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid var(--border-light);
    transition: var(--transition);
}

.user-info:hover {
    background: rgba(45, 212, 191, 0.1);
    border-color: var(--border-accent);
    transform: translateY(-1px);
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
}

.user-avatar {
    width: 36px;
    height: 36px;
    border-radius: 50%;
    object-fit: cover;
    border: 2px solid var(--border-light);
    transition: var(--transition);
}

.user-info:hover .user-avatar { border-color: var(--accent-primary); transform: scale(1.05); }

.username { font-size: 14px; font-weight: 500; color: var(--text-primary); }

.announcement {
    background: linear-gradient(135deg, #0f2a2b, #0a1e1f);
    color: var(--accent-primary);
    text-align: center;
    padding: 10px;
    font-size: 13px;
    font-weight: 500;
    border-bottom: 1px solid rgba(45, 212, 191, 0.15);
    animation: slideDown 0.4s ease 0.05s both;
    position: relative;
    overflow: hidden;
}

.announcement::before {
    content: '';
    position: absolute;
    top: 0;
    left: -100%;
    width: 200%;
    height: 100%;
    background: linear-gradient(90deg, transparent, rgba(45, 212, 191, 0.05), transparent);
    animation: shimmer 4s infinite;
}

@keyframes shimmer { 0% { transform: translateX(-100%); } 100% { transform: translateX(100%); } }

.layout { display: flex; flex: 1; overflow: hidden; position: relative; z-index: 1; }

.sidebar {
    width: var(--sidebar-width);
    background: rgba(12, 15, 21, 0.9);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border-right: 1px solid var(--border-light);
    padding: 24px 12px;
    overflow-y: auto;
    height: calc(100vh - var(--header-height));
    position: sticky;
    top: var(--header-height);
    animation: slideRight 0.4s ease;
}

@keyframes slideRight { from { transform: translateX(-20px); opacity: 0; } to { transform: translateX(0); opacity: 1; } }

.nav-item {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 12px 16px;
    color: var(--text-secondary);
    text-decoration: none;
    font-size: 15px;
    font-weight: 500;
    border-radius: 12px;
    margin-bottom: 4px;
    transition: var(--transition);
    position: relative;
}

.nav-item i { width: 22px; font-size: 1.2rem; transition: var(--transition); }

.pending-dot {
    position: absolute;
    top: 12px;
    right: 12px;
    width: 8px;
    height: 8px;
    background-color: #f87171;
    border-radius: 50%;
    content: '';
}

.nav-item:hover {
    background: rgba(45, 212, 191, 0.08);
    color: var(--text-primary);
    transform: translateX(4px);
}

.nav-item:hover i { color: var(--accent-primary); }

.nav-item.active {
    background: rgba(45, 212, 191, 0.12);
    color: var(--accent-primary);
    border-left: 3px solid var(--accent-primary);
}

.nav-item.active i { color: var(--accent-primary); }

.divider {
    height: 1px;
    background: linear-gradient(90deg, transparent, var(--border-light), transparent);
    margin: 20px 12px;
}

.logout-item { color: var(--danger); }
.logout-item:hover { background: rgba(248, 113, 113, 0.1); color: var(--danger); }
.logout-item:hover i { color: var(--danger); }

.main-content {
    flex: 1;
    overflow-y: auto;
    padding: 32px 40px;
    background: transparent;
    animation: fadeIn 0.5s ease;
    margin-left: 0;
}

@keyframes fadeIn { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }

.card {
    background: var(--bg-card);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border: 1px solid var(--border-light);
    border-radius: 24px;
    padding: 28px;
    margin-bottom: 24px;
    transition: var(--transition);
    animation: cardAppear 0.4s ease both;
    box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
}

@keyframes cardAppear { from { opacity: 0; transform: scale(0.98); } to { opacity: 1; transform: scale(1); } }

.card:hover {
    border-color: var(--border-accent);
    box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.3);
    transform: translateY(-2px);
}

.welcome-card {
    text-align: center;
    max-width: 600px;
    margin: 0 auto;
    background: linear-gradient(135deg, rgba(21, 26, 35, 0.9), rgba(12, 15, 21, 0.95));
    border: 1px solid rgba(45, 212, 191, 0.15);
}

.welcome-icon { font-size: 64px; margin-bottom: 24px; color: var(--accent-primary); display: inline-block; animation: float 4s ease-in-out infinite; }

@keyframes float { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-10px); } }

.welcome-title {
    font-size: 32px;
    font-weight: 700;
    margin-bottom: 12px;
    background: linear-gradient(135deg, #fff, var(--accent-primary));
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
}

.welcome-text { color: var(--text-secondary); line-height: 1.6; font-size: 15px; }

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 24px; margin-top: 20px; }

.game-card { cursor: pointer; overflow: hidden; padding: 0; background: var(--bg-card); }

.media-preview {
    width: 100%;
    height: 160px;
    object-fit: cover;
    background: linear-gradient(135deg, #1e293b, #0f172a);
    transition: var(--transition);
}

.game-card:hover .media-preview { transform: scale(1.03); }

.media-title { font-size: 16px; font-weight: 600; margin: 16px 0 8px 0; padding: 0 16px; color: var(--text-primary); }

.media-creator { font-size: 13px; color: var(--text-secondary); display: flex; align-items: center; gap: 6px; padding: 0 16px 16px 16px; }

.manage-link { display: inline-block; margin: 8px 16px 16px 16px; font-size: 13px; color: var(--accent-primary); text-decoration: none; font-weight: 500; transition: var(--transition); }
.manage-link:hover { text-decoration: underline; opacity: 0.9; }

.form-group { margin-bottom: 20px; animation: slideUp 0.3s ease both; }

@keyframes slideUp { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }

label { display: block; margin-bottom: 6px; font-size: 14px; font-weight: 500; color: var(--text-secondary); }

input, textarea, select {
    width: 100%;
    padding: 12px 16px;
    background: rgba(15, 23, 31, 0.8);
    border: 1px solid var(--border-light);
    border-radius: 12px;
    font-size: 14px;
    color: var(--text-primary);
    transition: var(--transition);
    font-family: inherit;
}

input:focus, textarea:focus, select:focus {
    outline: none;
    border-color: var(--accent-primary);
    background: rgba(21, 26, 35, 0.9);
    box-shadow: 0 0 0 3px rgba(45, 212, 191, 0.1);
}

textarea { resize: vertical; min-height: 100px; }

.btn {
    padding: 10px 20px;
    border: none;
    border-radius: 40px;
    font-size: 14px;
    font-weight: 500;
    cursor: pointer;
    transition: var(--transition);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    text-decoration: none;
    border: 1px solid transparent;
}

.btn-primary { background: var(--accent-primary); color: #0c0f15; font-weight: 600; }
.btn-primary:hover { background: var(--accent-secondary); transform: translateY(-2px); box-shadow: 0 8px 20px rgba(45, 212, 191, 0.25); }
.btn-danger { background: var(--danger); color: white; }
.btn-danger:hover { background: #ef4444; transform: translateY(-2px); box-shadow: 0 8px 20px rgba(248, 113, 113, 0.25); }
.btn-secondary { background: rgba(255, 255, 255, 0.05); color: var(--text-primary); border: 1px solid var(--border-light); }
.btn-secondary:hover { background: rgba(255, 255, 255, 0.1); transform: translateY(-2px); }
.btn-success { background: var(--success); color: #0c0f15; font-weight: 600; }
.btn-success:hover { background: #22c55e; transform: translateY(-2px); box-shadow: 0 8px 20px rgba(74, 222, 128, 0.25); }

.modal { display: none; position: fixed; z-index: 1000; left: 0; top: 0; width: 100%; height: 100%; background-color: rgba(0, 0, 0, 0.95); backdrop-filter: blur(16px); cursor: pointer; animation: fadeIn 0.3s ease; }
.modal-content { margin: auto; display: block; max-width: 90%; max-height: 90%; position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); }
.modal-content img { width: auto; height: auto; max-width: 100%; max-height: 90vh; border-radius: 20px; box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5); }
.close-modal { position: absolute; top: 20px; right: 35px; color: #fff; font-size: 40px; font-weight: bold; transition: var(--transition); cursor: pointer; z-index: 1001; }
.close-modal:hover { color: var(--accent-primary); transform: rotate(90deg); }

.profile-container { display: flex; gap: 40px; align-items: center; flex-wrap: wrap; }
.profile-avatar { width: 140px; height: 140px; border-radius: 50%; object-fit: cover; border: 3px solid var(--border-light); transition: var(--transition); }
.profile-avatar:hover { border-color: var(--accent-primary); transform: scale(1.02); }
.profile-name { font-size: 32px; font-weight: 700; margin-bottom: 8px; background: linear-gradient(135deg, #fff, var(--accent-primary)); -webkit-background-clip: text; background-clip: text; color: transparent; }
.profile-display-name { font-size: 18px; color: var(--accent-primary); margin-bottom: 8px; }
.profile-roblox { color: var(--text-secondary); margin-bottom: 16px; font-size: 15px; }
.admin-badge { display: inline-block; background: linear-gradient(135deg, var(--accent-primary), var(--accent-secondary)); color: #0c0f15; padding: 4px 12px; border-radius: 20px; font-size: 12px; font-weight: 600; margin-left: 12px; }

.table-container { overflow-x: auto; margin-top: 16px; border-radius: 16px; }
table { width: 100%; border-collapse: collapse; }
th { text-align: left; padding: 14px; border-bottom: 2px solid var(--border-light); font-weight: 600; color: var(--text-secondary); font-size: 13px; text-transform: uppercase; letter-spacing: 0.5px; }
td { padding: 14px; border-bottom: 1px solid var(--border-light); color: var(--text-primary); transition: background 0.2s; }
tr:hover td { background: rgba(255, 255, 255, 0.02); }

.status-banned { color: var(--danger); font-weight: 500; }
.status-active { color: var(--success); font-weight: 500; }
.status-admin { color: var(--accent-primary); font-weight: 500; }

.ban-notice {
    max-width: 500px;
    margin: 80px auto;
    padding: 40px;
    background: var(--bg-card);
    backdrop-filter: blur(12px);
    border: 1px solid var(--border-light);
    border-radius: 32px;
    text-align: center;
    box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.2);
}
.ban-notice i { font-size: 56px; margin-bottom: 20px; color: var(--danger); }
.ban-notice h1 { font-size: 28px; margin-bottom: 20px; color: var(--danger); }
.ban-notice p { color: var(--text-secondary); line-height: 1.6; margin-bottom: 8px; }
.ban-notice hr { border-color: var(--border-light); margin: 24px 0; }

.application-card {
    background: rgba(30, 41, 59, 0.6);
    border: 1px solid rgba(45, 212, 191, 0.2);
    border-radius: 16px;
    padding: 20px;
    margin-bottom: 16px;
    animation: cardAppear 0.4s ease both;
}

.application-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 12px;
    padding-bottom: 12px;
    border-bottom: 1px solid var(--border-light);
}

.application-info {
    margin-bottom: 16px;
}

.application-actions {
    display: flex;
    gap: 12px;
    margin-top: 16px;
}

h1, h2, h3 { margin-bottom: 20px; font-weight: 600; }
h2 { font-size: 26px; background: linear-gradient(135deg, #fff, var(--text-secondary)); -webkit-background-clip: text; background-clip: text; color: transparent; display: inline-block; }
h3 { font-size: 18px; margin-bottom: 16px; color: var(--text-primary); }

.admin-form-group { margin-bottom: 16px; }
.admin-form-row { display: flex; gap: 12px; flex-wrap: wrap; align-items: flex-end; }
.admin-form-row input, .admin-form-row select { flex: 1; min-width: 140px; }

.chat-message { animation: messageAppear 0.3s ease; }
@keyframes messageAppear { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }

::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-track { background: var(--bg-secondary); }
::-webkit-scrollbar-thumb { background: #334155; border-radius: 10px; }
::-webkit-scrollbar-thumb:hover { background: var(--accent-primary); }

.draggable {
    cursor: move;
    cursor: grab;
    user-select: none;
}

.draggable:active {
    cursor: grabbing;
}

.reorder-section {
    position: relative;
    padding: 16px;
    border: 2px dashed var(--border-accent);
    border-radius: 16px;
    min-height: 50px;
    background: rgba(21, 26, 35, 0.5);
}

.drag-over {
    background: rgba(45, 212, 191, 0.1);
    border-color: var(--accent-primary);
}

.drop-target {
    border: 2px solid var(--accent-primary);
}

h1, h2, h3 { margin-bottom: 20px; font-weight: 600; }
h2 { font-size: 26px; background: linear-gradient(135deg, #fff, var(--text-secondary)); -webkit-background-clip: text; background-clip: text; color: transparent; display: inline-block; }
h3 { font-size: 18px; margin-bottom: 16px; color: var(--text-primary); }

.admin-form-group { margin-bottom: 16px; }
.admin-form-row { display: flex; gap: 12px; flex-wrap: wrap; align-items: flex-end; }
.admin-form-row input, .admin-form-row select { flex: 1; min-width: 140px; }

.chat-message { animation: messageAppear 0.3s ease; }
@keyframes messageAppear { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }

::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-track { background: var(--bg-secondary); }
::-webkit-scrollbar-thumb { background: #334155; border-radius: 10px; }
::-webkit-scrollbar-thumb:hover { background: var(--accent-primary); }

@media (max-width: 768px) {
    body { font-size: 16px; }
    :root { --sidebar-width: 80px; --header-height: 75px; }
    .header { padding: 0 18px; }
    .logo { font-size: 26px; }
    .user-info { padding: 6px 16px 6px 12px; }
    .user-avatar { width: 40px; height: 40px; }
    .username { font-size: 15px; }
    .sidebar { padding: 20px 10px; }
    .nav-item { padding: 14px; justify-content: center; }
    .nav-item i { font-size: 1.5rem; width: auto; }
    .nav-item span { display: none; }
    .main-content { padding: 22px 18px; }
    .card { padding: 22px; border-radius: 26px; }
    .welcome-title { font-size: 32px; }
    .welcome-text { font-size: 16px; }
    .welcome-icon { font-size: 72px; }
    .grid { grid-template-columns: 1fr; gap: 24px; }
    .media-preview { height: 180px; }
    .media-title { font-size: 18px; }
    .media-creator { font-size: 15px; }
    .btn { padding: 12px 22px; font-size: 15px; }
    h2 { font-size: 30px; }
    h3 { font-size: 20px; }
    input, textarea, select { padding: 14px 18px; font-size: 15px; border-radius: 14px; }
    label { font-size: 15px; margin-bottom: 7px; }
    .form-group { margin-bottom: 24px; }
    .profile-avatar { width: 160px; height: 160px; }
    .profile-name { font-size: 36px; }
    .profile-display-name { font-size: 20px; }
    .profile-roblox { font-size: 16px; }
    .admin-badge { font-size: 13px; padding: 5px 14px; }
    .table-container { font-size: 15px; }
    th, td { padding: 16px 14px; }
    .ban-notice { padding: 42px 28px; max-width: 90%; }
    .ban-notice i { font-size: 64px; }
    .ban-notice h1 { font-size: 32px; }
    .ban-notice p { font-size: 16px; }
    .application-card { padding: 16px; }
}
"""

LIVE_JS = """
if (typeof FontAwesome === 'undefined') {
    var link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = 'https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css';
    document.head.appendChild(link);
}
const observerOptions = { threshold: 0.1, rootMargin: '0px 0px -50px 0px' };
const observer = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
        if (entry.isIntersecting) {
            entry.target.style.opacity = '1';
            entry.target.style.transform = 'translateY(0)';
            observer.unobserve(entry.target);
        }
    });
}, observerOptions);
document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.card, .game-card, .media-card').forEach(el => {
        el.style.opacity = '0';
        el.style.transform = 'translateY(20px)';
        el.style.transition = 'opacity 0.5s ease, transform 0.5s ease';
        observer.observe(el);
    });
});
setInterval(function(){
    fetch('/api/status').then(r => r.json()).then(d => {
        if(d.banned && d.u !== 'Mega') { window.location.href = '/banned'; }
    });
}, 3000);

// Drag and drop functionality
let draggedElement = null;

function dragStart(e) {
    draggedElement = this;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/html', this.innerHTML);
    this.classList.add('drag-over');
}

function dragEnd(e) {
    this.classList.remove('drag-over');
    draggedElement = null;
}

function dragOver(e) {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    return false;
}

function dragEnter(e) {
    e.preventDefault();
    this.classList.add('drop-target');
}

function dragLeave(e) {
    this.classList.remove('drop-target');
}

function drop(e) {
    e.preventDefault();
    this.classList.remove('drop-target');
    
    if (draggedElement !== this) {
        // Get position of dropped element
        const items = Array.from(this.parentNode.children);
        const fromIndex = items.indexOf(draggedElement);
        const toIndex = items.indexOf(this);
        
        // Send position update to server
        fetch('/api/reorder', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                gid: draggedElement.dataset.gid,
                position: toIndex
            })
        })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                // Move elements in DOM
                if (fromIndex < toIndex) {
                    this.parentNode.insertBefore(draggedElement, this.nextSibling);
                } else {
                    this.parentNode.insertBefore(draggedElement, this);
                }
            } else {
                alert('Failed to reorder: ' + data.error);
            }
        })
        .catch(error => console.error('Error:', error));
    }
}

// Initialize drag and drop
document.addEventListener('DOMContentLoaded', function() {
    const draggableItems = document.querySelectorAll('.draggable');
    draggableItems.forEach(item => {
        item.setAttribute('draggable', true);
        item.addEventListener('dragstart', dragStart);
        item.addEventListener('dragend', dragEnd);
        item.addEventListener('dragover', dragOver);
        item.addEventListener('dragenter', dragEnter);
        item.addEventListener('dragleave', dragLeave);
        item.addEventListener('drop', drop);
    });
});
"""


### --- MIDDLEWARE ---
@app.before_request
def security_check():
    u = session.get('u')
    public_routes = [
        'login', 'api_status', 'static', 'logout', 'banned_page',
        'reset_password', 'api_messages', 'apply', 'check_application',
        'application_status', 'get_my_applications',
    ]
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


@app.route('/api/reorder', methods=['POST'])
def api_reorder():
    if not is_admin(session.get('u')):
        return jsonify({"success": False, "error": "Permission denied"}), 403
    
    data = request.get_json()
    gid = data.get('gid')
    position = data.get('position')
    
    if gid is None or position is None:
        return jsonify({"success": False, "error": "Missing parameters"}), 400
    
    try:
        move_game_to_position(gid, position)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/banned')
def banned_page():
    u = session.get('u')
    if not u:
        return redirect(url_for('login'))
    banned, ban_info = is_banned(u)
    if not banned:
        return redirect(url_for('home'))
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="ban-notice"><i class="fas fa-ban"></i><h1>Account Suspended</h1><p><strong>Reason:</strong> {{ ban_info.reason }}</p><p><strong>Duration:</strong> {% if ban_info.permanent %}Permanent{% else %}Until {{ expiry_date }}{% endif %}</p><p><strong>Issued by:</strong> {{ ban_info.issued_by }}</p><p><strong>Date:</strong> {{ issued_date }}</p><hr><p>If you believe this is a mistake, please contact support.</p><a href="/logout" class="btn btn-primary" style="margin-top:24px; display:inline-block;">Return to Login</a></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS,
        ban_info=ban_info,
        expiry_date=datetime.fromtimestamp(ban_info['expires']).strftime('%Y-%m-%d %H:%M:%S') if not ban_info.get('permanent') else 'N/A',
        issued_date=datetime.fromtimestamp(ban_info.get('issued_at', time.time())).strftime('%Y-%m-%d %H:%M:%S'),
        live=LIVE_JS,
    )


@app.route('/reset_password', methods=['GET', 'POST'])
def reset_password():
    if 'u' not in session:
        return redirect(url_for('login'))
    username = session['u']
    if request.method == 'POST':
        new_password = request.form.get('new_password', '').strip()
        confirm_password = request.form.get('confirm_password', '').strip()
        if not new_password or len(new_password) < 3:
            error = "Password must be at least 3 characters long."
            return render_template_string(
                """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-key" style="font-size: 48px; color: #fbbf24; margin-bottom: 16px;"></i><h2>Reset Password</h2><p style="color: #ff6b6b; margin-bottom: 20px;">{{ error }}</p><form method="post"><div class="form-group"><input type="password" name="new_password" placeholder="New Password" required></div><div class="form-group"><input type="password" name="confirm_password" placeholder="Confirm Password" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Update Password</button></form></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, error=error, live=LIVE_JS,
            )
        if new_password != confirm_password:
            error = "Passwords do not match."
            return render_template_string(
                """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-key" style="font-size: 48px; color: #fbbf24; margin-bottom: 16px;"></i><h2>Reset Password</h2><p style="color: #ff6b6b; margin-bottom: 20px;">{{ error }}</p><form method="post"><div class="form-group"><input type="password" name="new_password" placeholder="New Password" required></div><div class="form-group"><input type="password" name="confirm_password" placeholder="Confirm Password" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Update Password</button></form></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, error=error, live=LIVE_JS,
            )
        supabase.table("users").update({
            "p": hash_password(new_password),
            "must_reset_password": False,
        }).eq("username", username).execute()
        return redirect(url_for('home'))
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-key" style="font-size: 48px; color: #fbbf24; margin-bottom: 16px;"></i><h2>Set Your Password</h2><p style="color: #9a9aae; margin-bottom: 24px;">Your account was created by an administrator. Please set a secure password.</p><form method="post"><div class="form-group"><input type="password" name="new_password" placeholder="New Password" required autofocus></div><div class="form-group"><input type="password" name="confirm_password" placeholder="Confirm Password" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Set Password</button></form></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS, live=LIVE_JS,
    )


def get_layout(active):
    u = session.get('u', '')
    user_data = get_user(u) or {}
    rbx = user_data.get('rbx')
    pfp = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    is_user_admin = is_admin(u)
    display_name = user_data.get('display_name', u)
    pending_count = count_pending_applications()
    ann = get_setting("ann", "Welcome to the site!")

    header = f'''<div class="header"><div class="logo">✦ Nexus</div><div class="user-info" onclick="location.href='/profile/{u}'"><img src="{pfp}" class="user-avatar"><span class="username">{display_name}</span><i class="fas fa-chevron-down" style="font-size: 12px; color: #8b8b9e;"></i></div></div>'''
    
    # Updated tabs to include Pastebin
    tabs = [("/", "Dashboard", "fa-home"), ("/games", "Games", "fa-gamepad"), 
            ("/pastebin", "Pastebin", "fa-paste"), ("/chat", "Chat", "fa-comments"), 
            ("/users", "Users", "fa-users"), ("/create", "Create", "fa-plus-circle")]
    
    if is_user_admin:
        tabs.insert(2, ("/admin", "Admin", "fa-crown"))
    sidebar_items = []
    for url, name, icon in tabs:
        active_class = "active" if active == name else ""
        red_dot = '<span class="pending-dot"></span>' if name == "Admin" and pending_count > 0 else ''
        sidebar_items.append(f'<a href="{url}" class="nav-item {active_class}"><i class="fas {icon}"></i><span>{name}</span>{red_dot}</a>')
    sidebar = f'''<div class="sidebar">{" ".join(sidebar_items)}<div class="divider"></div><a href="/logout" class="nav-item logout-item"><i class="fas fa-sign-out-alt"></i><span>Logout</span></a></div>'''
    announcement = f'<div class="announcement"><i class="fas fa-bullhorn"></i> {ann or "All systems operational"}</div>'
    return {
        "header": header,
        "sidebar": sidebar,
        "announcement": announcement,
        "ann": ann,
        "u": u,
        "live": LIVE_JS,
        "css": CSS,
        "is_user_admin": is_user_admin,
    }


@app.route('/')
def home():
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Dashboard")
    display_name = get_display_name(c['u'])
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><div class="card welcome-card"><div class="welcome-icon"><i class="fas fa-hand-peace"></i></div><h1 class="welcome-title">Welcome back, {{ display_name }}!</h1><p class="welcome-text">Explore games, share media, and connect with the community. Start your journey by checking out the latest games or uploading your own creations.</p></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c,
        display_name=display_name,
    )


@app.route('/games')
def games():
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Games")
    u = c['u']
    raw_games = get_all_games()
    games_list = []
    for game in raw_games:
        games_list.append({
            'id': game['id'],
            'title': game.get('title'),
            'creator': game.get('creator'),
            'thumb': game.get('thumb') or DEFAULT_GAME_THUMB,
            'creator_display': get_display_name(game.get('creator', '')),
        })
    
    # Add drag-and-drop interface for admins
    reorder_html = ""
    if c['is_user_admin']:
        reorder_html = '''
        <div class="card">
            <h3><i class="fas fa-arrows-alt"></i> Reorder Games</h3>
            <p style="color: var(--text-secondary); margin-bottom: 20px;">Drag and drop games to reorder them</p>
            <div class="reorder-section">
                {% for g in games %}
                <div class="draggable card game-card" style="margin-bottom: 12px;" data-gid="{{g.id}}">
                    <img src="{{g.thumb}}" class="media-preview" onerror="this.src='{{ DEFAULT_GAME_THUMB }}'" style="width: 50px; height: 50px; object-fit: cover; border-radius: 8px; float: left; margin-right: 12px;">
                    <div style="overflow: hidden;">
                        <div class="media-title">{{g.title}}</div>
                        <div class="media-creator"><i class="fas fa-user"></i> {{g.creator_display}}</div>
                    </div>
                </div>
                {% endfor %}
            </div>
        </div>
        '''
    
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; flex-wrap: wrap; gap: 16px;"><h2><i class="fas fa-gamepad"></i> All Games</h2><a href="/create" class="btn btn-primary"><i class="fas fa-plus"></i> Create Game</a></div>{{ reorder_html|safe }}<div class="grid">{% for g in games %}<div class="card game-card" onclick="location.href='/play/{{g.id}}'"><img src="{{g.thumb}}" class="media-preview" onerror="this.src='{{ DEFAULT_GAME_THUMB }}'"><div class="media-title">{{g.title}}</div><div class="media-creator"><i class="fas fa-user"></i> {{g.creator_display}}</div>{% if g.creator == u or is_user_admin %}<div style="display: flex; gap: 8px; padding: 0 16px 16px 16px;"><a href="/edit/{{g.id}}" class="manage-link" onclick="event.stopPropagation()"><i class="fas fa-edit"></i> Edit</a><a href="/delete_game/{{g.id}}" class="manage-link" onclick="event.stopPropagation(); return confirm('Delete this game? This cannot be undone.')" style="color: #f87171;"><i class="fas fa-trash"></i> Delete</a></div>{% endif %}</div>{% endfor %}</div>{% if not games %}<div class="card" style="text-align:center;"><i class="fas fa-gamepad" style="font-size: 56px; color: #7cb8ff; margin-bottom: 20px;"></i><h3>No Games Yet</h3><p style="color: #9a9aae; margin-bottom: 20px;">Be the first to create a game!</p><a href="/create" class="btn btn-primary"><i class="fas fa-plus"></i> Create Game</a></div>{% endif %}</div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c,
        games=games_list,
        DEFAULT_GAME_THUMB=DEFAULT_GAME_THUMB,
        reorder_html=reorder_html if c['is_user_admin'] else '',
    )


@app.route('/delete_game/<int:gid>')
def delete_game(gid):
    if 'u' not in session:
        return redirect(url_for('login'))
    game = get_game(gid)
    if not game:
        return "Game not found", 404
    if game['creator'] != session['u'] and not is_admin(session['u']):
        return redirect(url_for('games'))
    supabase.table("games").delete().eq("id", gid).execute()
    return redirect(url_for('games'))


@app.route('/profile/<name>')
def profile(name):
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Users")
    target = get_user(name)
    if not target:
        return "User not found", 404
    rbx = target.get('rbx')
    full_avatar = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    is_admin_user = target.get('is_admin', False)
    display_name = target.get('display_name', name)
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><div class="card profile-container"><img src="{{ full_avatar }}" class="profile-avatar" onerror="this.src='{{ DEFAULT_PROFILE_PIC }}'"><div><div class="profile-name">{{ display_name }}{% if is_admin_user %}<span class="admin-badge"><i class="fas fa-crown"></i> Admin</span>{% endif %}</div><div class="profile-display-name"><i class="fas fa-at"></i> @{{ name }}</div><div class="profile-roblox"><i class="fab fa-roblox"></i> {{ t_rbx }}</div></div></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c,
        full_avatar=full_avatar,
        t_rbx=target.get('rbx', ''),
        name=name,
        display_name=display_name,
        DEFAULT_PROFILE_PIC=DEFAULT_PROFILE_PIC,
        is_admin_user=is_admin_user,
    )


@app.route('/users')
def users():
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Users")
    all_users = get_all_users()
    user_list = []
    for u_row in all_users:
        name = u_row['username']
        banned, _ = is_banned(name)
        rbx = u_row.get('rbx')
        pfp = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
        user_list.append({
            'name': name,
            'display_name': u_row.get('display_name', name),
            'pfp': pfp,
            'banned': banned,
            'is_admin': u_row.get('is_admin', False),
        })
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-users"></i> Community</h2><div class="grid">{% for usr in user_list %}<div class="card game-card" onclick="location.href='/profile/{{usr.name}}'"><img src="{{usr.pfp}}" class="media-preview" onerror="this.src='{{ DEFAULT_PROFILE_PIC }}'"><div class="media-title">{{usr.display_name}}{% if usr.is_admin %}<span class="admin-badge"><i class="fas fa-crown"></i> Admin</span>{% endif %}</div><div class="media-creator"><i class="fas fa-at"></i> @{{usr.name}}</div>{% if usr.banned %}<div style="color: #f87171; font-weight: 500;">Suspended</div>{% endif %}</div>{% endfor %}</div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c,
        user_list=user_list,
        DEFAULT_PROFILE_PIC=DEFAULT_PROFILE_PIC,
    )


@app.route('/link_roblox', methods=['GET', 'POST'])
def link_roblox():
    if 'u' not in session:
        return redirect(url_for('login'))
    if request.method == 'POST':
        rbx = request.form.get('rbx_user', '').strip()
        if rbx:
            supabase.table("users").update({"rbx": rbx}).eq("username", session['u']).execute()
            return redirect(url_for('home'))
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fab fa-roblox" style="font-size: 56px; color: #00a2ff; margin-bottom: 20px;"></i><h2>Connect Roblox</h2><p style="color: #9a9aae; margin-bottom: 32px;">Enter your Roblox username to continue</p><form method="post"><div class="form-group"><input type="text" name="rbx_user" placeholder="Roblox Username" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Connect</button></form></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS, live=LIVE_JS,
    )


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u = request.form.get('u', '').strip()
        p = request.form.get('p', '').strip()

        banned, ban_info = is_banned(u)
        if banned:
            return render_template_string(
                """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="ban-notice"><i class="fas fa-ban"></i><h1>Suspended</h1><p><strong>Reason:</strong> {{ reason }}</p><a href="/" class="btn btn-primary" style="text-decoration: none;">Return</a></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, reason=ban_info['reason'], live=LIVE_JS,
            )

        user_data = get_user(u)
        if user_data:
            stored_password = user_data['p']
            # Detect if stored password is already a sha256 hex hash
            if len(stored_password) == 64 and all(c in '0123456789abcdef' for c in stored_password):
                if stored_password == hash_password(p):
                    session.permanent = True
                    session['u'] = u
                    if user_data.get('must_reset_password', False):
                        return redirect(url_for('reset_password'))
                    return redirect(url_for('home'))
            else:
                # Plain-text legacy password — hash and update
                if stored_password == p:
                    supabase.table("users").update({"p": hash_password(p)}).eq("username", u).execute()
                    session.permanent = True
                    session['u'] = u
                    if user_data.get('must_reset_password', False):
                        return redirect(url_for('reset_password'))
                    return redirect(url_for('home'))

        return render_template_string(
            """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 420px; margin: 60px auto; text-align: center;"><i class="fas fa-exclamation-triangle" style="font-size: 56px; color: #f87171; margin-bottom: 20px;"></i><h2>Login Failed</h2><p style="color:#f87171; margin-bottom: 24px;">Invalid username or password</p><a href="/login" class="btn btn-primary" style="width:100%;">Try Again</a></div><script>{{ live|safe }}</script></body></html>""",
            css=CSS, live=LIVE_JS,
        )
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 420px; margin: 60px auto; text-align: center;"><i class="fas fa-gem" style="font-size: 56px; color: #7cb8ff; margin-bottom: 20px;"></i><h2>Welcome</h2><p style="color:#9a9aae; margin-bottom: 32px;">Sign in to your account</p><form method="post"><div class="form-group"><input name="u" placeholder="Username" required></div><div class="form-group"><input type="password" name="p" placeholder="Password" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Sign In</button></form><p style="margin-top: 20px;"><a href="/apply" style="color: #7cb8ff; text-decoration: none; display: inline-block; margin: 10px 0; padding: 10px 20px; background: rgba(124, 184, 255, 0.15); border-radius: 40px; border: 1px solid rgba(124, 184, 255, 0.3);">Apply for Account</a><br><a href="/application_status" style="color: #7cb8ff; text-decoration: none; display: inline-block; margin: 10px 0; padding: 10px 20px; background: rgba(45, 212, 191, 0.15); border-radius: 40px; border: 1px solid rgba(45, 212, 191, 0.3);">Check Application Status</a></p></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS, live=LIVE_JS,
    )


@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        about = request.form.get('about', '').strip()
        interests = request.form.get('interests', '').strip()

        if not username or not password or not about or not interests:
            return render_template_string(
                """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-exclamation-triangle" style="font-size: 56px; color: #f87171; margin-bottom: 20px;"></i><h2>Application Error</h2><p style="color:#f87171; margin-bottom: 20px;">All fields are required. Please fill out all information.</p><a href="/apply" class="btn btn-primary" style="width:100%;">Try Again</a></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, live=LIVE_JS,
            )

        # Check if username already taken
        if get_user(username):
            return render_template_string(
                """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-exclamation-triangle" style="font-size: 56px; color: #f87171; margin-bottom: 20px;"></i><h2>Username Taken</h2><p style="color:#f87171; margin-bottom: 20px;">This username is already taken. Please choose another one.</p><a href="/apply" class="btn btn-primary" style="width:100%;">Try Again</a></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, live=LIVE_JS,
            )

        # Check if application already exists for this username
        existing = supabase.table("applications").select("*").eq("username", username).execute()
        if existing.data:
            app_data = existing.data[0]
            app_id = app_data['app_id']
            status = app_data.get('status', 'pending')
            status_color = '#4ade80' if status == 'accepted' else ('#f87171' if status == 'denied' else '#fbbf24')
            return render_template_string(
                """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-info-circle" style="font-size: 56px; color: {{ status_color }}; margin-bottom: 20px;"></i><h2>Application Status</h2><p style="color:{{ status_color }}; margin-bottom: 10px;">Status: <strong>{{ status|title }}</strong></p><p style="color:#9a9aae; margin-bottom: 10px;">Application ID: {{ app_id }}</p><p style="color:#9a9aae; margin-bottom: 10px;">Username: <strong>{{ username }}</strong></p><p style="color:#9a9aae; margin-bottom: 20px;">Submitted: {{ timestamp }}</p><p style="color:#9a9aae; margin-bottom: 20px;">{% if status == 'pending' %}Your application is under review.{% elif status == 'accepted' %}Your application has been accepted. You can now log in with your credentials.{% else %}Your application has been denied.{% endif %}</p><a href="/application_status" class="btn btn-secondary" style="width:100%; margin-bottom: 10px;">Check Another Application</a><a href="/login" class="btn btn-primary" style="width:100%;">Go to Login</a></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, live=LIVE_JS,
                status=status, status_color=status_color, app_id=app_id,
                username=app_data.get('username', 'Unknown'),
                timestamp=datetime.fromtimestamp(app_data.get('timestamp', time.time())).strftime('%Y-%m-%d %H:%M:%S'),
            )

        app_id = f"APP_{int(time.time())}_{secrets.token_hex(4)}"
        supabase.table("applications").insert({
            "app_id": app_id,
            "username": username,
            "password_hash": hash_password(password),
            "about": about,
            "interests": interests,
            "timestamp": time.time(),
            "status": "pending",
        }).execute()

        session['last_applied_id'] = app_id

        return render_template_string(
            """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-check-circle" style="font-size: 56px; color: #4ade80; margin-bottom: 20px;"></i><h2>Application Submitted</h2><p style="color:#9a9aae; margin-bottom: 10px;">Your application has been submitted successfully.</p><p style="color:#9a9aae; margin-bottom: 10px;">Application ID: <strong>{{ app_id }}</strong></p><p style="color:#9a9aae; margin-bottom: 10px;">Password: <strong>{{ password }}</strong></p><p style="color:#9a9aae; margin-bottom: 20px;">An admin will review it soon. You can check the status using your application ID.</p><p style="color:#fbbf24; margin-bottom: 20px;">This ID has been saved to your browser for easy access.</p><a href="/application_status" class="btn btn-secondary" style="width:100%; margin-bottom: 10px;">Check Status</a><a href="/login" class="btn btn-primary" style="width:100%;">Go to Login</a></div><script>{{ live|safe }}</script></body></html>""",
            css=CSS, live=LIVE_JS, app_id=app_id, password=password,
        )

    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 500px; margin: 40px auto; text-align: center;"><i class="fas fa-user-plus" style="font-size: 56px; color: #7cb8ff; margin-bottom: 20px;"></i><h2>Apply for Account</h2><p style="color:#9a9aae; margin-bottom: 32px;">Fill out the form below to apply for an account</p><form method="post" style="text-align: left;"><div class="form-group"><label>Username</label><input name="username" placeholder="Choose a username" required></div><div class="form-group"><label>Password</label><input type="password" name="password" placeholder="Create a password" required></div><div class="form-group"><label>About You</label><textarea name="about" placeholder="Tell us about yourself" required></textarea></div><div class="form-group"><label>Your Interests</label><textarea name="interests" placeholder="What interests you? What do you enjoy?" required></textarea></div><button type="submit" class="btn btn-primary" style="width:100%;">Submit Application</button></form><p style="margin-top: 20px;"><a href="/login" style="color: #7cb8ff; text-decoration: none;">Already have an account? Sign in</a></p></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS, live=LIVE_JS,
    )


@app.route('/application_status', methods=['GET', 'POST'])
def application_status():
    if request.method == 'POST':
        app_id = request.form.get('app_id', '').strip()
        res = supabase.table("applications").select("*").eq("app_id", app_id).execute()
        if res.data:
            app_data = res.data[0]
            status = app_data.get('status', 'pending')
            status_color = '#4ade80' if status == 'accepted' else ('#f87171' if status == 'denied' else '#fbbf24')
            return render_template_string(
                """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-info-circle" style="font-size: 56px; color: {{ status_color }}; margin-bottom: 20px;"></i><h2>Application Status</h2><p style="color:{{ status_color }}; margin-bottom: 10px;">Status: <strong>{{ status|title }}</strong></p><p style="color:#9a9aae; margin-bottom: 10px;">Application ID: <strong>{{ app_id }}</strong></p><p style="color:#9a9aae; margin-bottom: 10px;">Username: <strong>{{ username }}</strong></p><p style="color:#9a9aae; margin-bottom: 20px;">Submitted: {{ timestamp }}</p><p style="color:#9a9aae; margin-bottom: 20px;">{% if status == 'pending' %}Your application is under review.{% elif status == 'accepted' %}Your application has been accepted. You can now log in with your credentials.{% else %}Your application has been denied.{% endif %}</p><a href="/application_status" class="btn btn-secondary" style="width:100%; margin-bottom: 10px;">Check Another Application</a><a href="/login" class="btn btn-primary" style="width:100%;">Go to Login</a></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, live=LIVE_JS,
                status=status, status_color=status_color, app_id=app_id,
                username=app_data.get('username', 'Unknown'),
                timestamp=datetime.fromtimestamp(app_data.get('timestamp', time.time())).strftime('%Y-%m-%d %H:%M:%S'),
            )
        else:
            return render_template_string(
                """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-exclamation-triangle" style="font-size: 56px; color: #f87171; margin-bottom: 20px;"></i><h2>Application Not Found</h2><p style="color:#f87171; margin-bottom: 20px;">No application found with that ID. Please check the ID and try again.</p><a href="/application_status" class="btn btn-primary" style="width:100%;">Try Again</a></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, live=LIVE_JS,
            )

    last_app_id = session.get('last_applied_id')
    if last_app_id:
        res = supabase.table("applications").select("*").eq("app_id", last_app_id).execute()
        if res.data:
            app_data = res.data[0]
            status = app_data.get('status', 'pending')
            status_color = '#4ade80' if status == 'accepted' else ('#f87171' if status == 'denied' else '#fbbf24')
            return render_template_string(
                """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 450px; margin: 60px auto; text-align: center;"><i class="fas fa-info-circle" style="font-size: 56px; color: {{ status_color }}; margin-bottom: 20px;"></i><h2>Your Recent Application</h2><p style="color:{{ status_color }}; margin-bottom: 10px;">Status: <strong>{{ status|title }}</strong></p><p style="color:#9a9aae; margin-bottom: 10px;">Application ID: <strong>{{ app_id }}</strong></p><p style="color:#9a9aae; margin-bottom: 10px;">Username: <strong>{{ username }}</strong></p><p style="color:#9a9aae; margin-bottom: 20px;">Submitted: {{ timestamp }}</p><p style="color:#9a9aae; margin-bottom: 20px;">{% if status == 'pending' %}Your application is under review.{% elif status == 'accepted' %}Your application has been accepted. You can now log in with your credentials.{% else %}Your application has been denied.{% endif %}</p><a href="/application_status" class="btn btn-secondary" style="width:100%; margin-bottom: 10px;">Check Another Application</a><a href="/login" class="btn btn-primary" style="width:100%;">Go to Login</a></div><script>{{ live|safe }}</script></body></html>""",
                css=CSS, live=LIVE_JS,
                status=status, status_color=status_color, app_id=last_app_id,
                username=app_data.get('username', 'Unknown'),
                timestamp=datetime.fromtimestamp(app_data.get('timestamp', time.time())).strftime('%Y-%m-%d %H:%M:%S'),
            )

    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body style="justify-content:center; align-items:center;"><div class="card" style="max-width: 500px; margin: 40px auto; text-align: center;"><i class="fas fa-search" style="font-size: 56px; color: #7cb8ff; margin-bottom: 20px;"></i><h2>Check Application Status</h2><p style="color:#9a9aae; margin-bottom: 32px;">Enter your application ID to check the status</p><form method="post" style="text-align: left;"><div class="form-group"><label>Application ID</label><input name="app_id" placeholder="Enter your application ID" required></div><button type="submit" class="btn btn-primary" style="width:100%;">Check Status</button></form><p style="margin-top: 20px;"><a href="/login" style="color: #7cb8ff; text-decoration: none;">Back to Login</a></p></div><script>{{ live|safe }}</script></body></html>""",
        css=CSS, live=LIVE_JS,
    )


@app.route('/create', methods=['GET', 'POST'])
@app.route('/edit/<int:gid>', methods=['GET', 'POST'])
def create_edit(gid=None):
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Create")
    u = c['u']
    g = None
    if gid is not None:
        g = get_game(gid)
        if not g:
            return "Game not found", 404
        if g['creator'] != u and not is_admin(u):
            return redirect(url_for('home'))

    if request.method == 'POST':
        new_g = {
            "title": request.form.get('t'),
            "creator": u,
            "thumb": request.form.get('i') or DEFAULT_GAME_THUMB,
            "code": request.form.get('c'),
            "plays": g.get('plays', 0) if g else 0,
            "likes": g.get('likes', 0) if g else 0,
            "liked_by": g.get('liked_by', []) if g else [],
        }
        if gid is not None and g:
            supabase.table("games").update(new_g).eq("id", gid).execute()
        else:
            supabase.table("games").insert(new_g).execute()
        return redirect(url_for('games'))

    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-edit"></i> {% if g %}Edit Game{% else %}Create Game{% endif %}</h2><div class="card"><form method="post"><div class="form-group"><label>Game Title</label><input name="t" value="{{ g.title if g else '' }}" required></div><div class="form-group"><label>Thumbnail URL</label><input name="i" value="{{ g.thumb if g else '' }}" placeholder="https://..."><small style="color:#9a9aae;">Leave empty for default thumbnail</small></div><div class="form-group"><label>Game Code (HTML/CSS/JS)</label><textarea name="c" rows="20">{{ g.code if g else '' }}</textarea><small style="color:#9a9aae;">Paste your game's HTML/CSS/JS code here</small></div><div style="display: flex; gap: 12px; flex-wrap: wrap;"><button type="submit" class="btn btn-primary">Save Game</button><a href="/games" class="btn btn-secondary" style="text-decoration: none;">Cancel</a></div></form></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c, g=g,
    )


@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not is_admin(session.get('u')):
        return redirect(url_for('home'))
    c = get_layout("Admin")
    u = c['u']

    if request.method == 'POST':
        action = request.form.get('action')

        if action == 'move_game_to_position':
            gid = int(request.form.get('gid'))
            new_pos = int(request.form.get('new_pos'))
            move_game_to_position(gid, new_pos)
            return redirect(url_for('admin'))

        elif action == 'create_user':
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
                    "is_admin": False,
                }).execute()
                session['last_created_password'] = random_password
                session['last_created_user'] = username
            return redirect(url_for('admin'))

        elif action == 'update_display_name':
            username = request.form.get('display_name_user', '').strip()
            new_display_name = request.form.get('new_display_name', '').strip()
            if username and new_display_name and get_user(username):
                supabase.table("users").update({"display_name": new_display_name}).eq("username", username).execute()
                session['display_name_updated'] = username
            return redirect(url_for('admin'))

        elif action == 'add_admin':
            username = request.form.get('admin_username', '').strip()
            if username and get_user(username):
                supabase.table("users").update({"is_admin": True}).eq("username", username).execute()
                session['admin_added'] = username
            return redirect(url_for('admin'))

        elif action == 'remove_admin':
            username = request.form.get('remove_admin_username', '').strip()
            if username and get_user(username):
                supabase.table("users").update({"is_admin": False}).eq("username", username).execute()
                session['admin_removed'] = username
            return redirect(url_for('admin'))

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
                    "issued_by": u,
                    "issued_at": time.time(),
                }).execute()
            return redirect(url_for('admin'))

        elif action == 'unban':
            username = request.form.get('unban_user')
            if username:
                supabase.table("bans").delete().eq("username", username).execute()
            return redirect(url_for('admin'))

        elif action == 'accept_application':
            app_id = request.form.get('app_id')
            res = supabase.table("applications").select("*").eq("app_id", app_id).execute()
            if res.data:
                app_data = res.data[0]
                username = app_data['username']
                # Create user account
                supabase.table("users").insert({
                    "username": username,
                    "p": app_data['password_hash'],
                    "rbx": None,
                    "must_reset_password": False,
                    "display_name": username,
                    "avatar_file": None,
                    "is_admin": False,
                }).execute()
                # Update application status
                supabase.table("applications").update({
                    "status": "accepted",
                    "processed_by": u,
                    "processed_at": time.time(),
                }).eq("app_id", app_id).execute()
            return redirect(url_for('admin'))

        elif action == 'deny_application':
            app_id = request.form.get('app_id')
            supabase.table("applications").update({
                "status": "denied",
                "processed_by": u,
                "processed_at": time.time(),
            }).eq("app_id", app_id).execute()
            return redirect(url_for('admin'))

        elif 'a' in request.form:
            set_setting("ann", request.form.get('a', ''))
            return redirect(url_for('admin'))

    last_password = session.pop('last_created_password', None)
    last_user = session.pop('last_created_user', None)
    admin_added = session.pop('admin_added', None)
    admin_removed = session.pop('admin_removed', None)
    display_name_updated = session.pop('display_name_updated', None)

    all_users = get_all_users()
    users_list = []
    for u_row in all_users:
        name = u_row['username']
        banned, _ = is_banned(name)
        users_list.append({
            'name': name,
            'display_name': u_row.get('display_name', name),
            'banned': banned,
            'must_reset': u_row.get('must_reset_password', False),
            'is_admin': u_row.get('is_admin', False),
        })

    current_admins = [u_row['username'] for u_row in all_users if u_row.get('is_admin', False)]

    apps_res = supabase.table("applications").select("*").order("timestamp").execute()
    all_apps = apps_res.data or []
    pending_apps = []
    processed_apps = []
    for app_data in all_apps:
        app_entry = {
            'app_id': app_data['app_id'],
            'username': app_data['username'],
            'about': app_data['about'],
            'interests': app_data['interests'],
            'status': app_data.get('status', 'pending'),
            'timestamp': datetime.fromtimestamp(app_data['timestamp']).strftime('%Y-%m-%d %H:%M:%S'),
        }
        if app_data.get('status') in ['accepted', 'denied']:
            processed_apps.append(app_entry)
        else:
            pending_apps.append(app_entry)

    ann = get_setting("ann", "Welcome to the site!")
    
    # Get all games for reordering
    all_games = get_all_games()

    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-crown"></i> Admin Panel</h2><div class="card"><h3><i class="fas fa-user-plus"></i> Create User</h3><form method="post"><input type="hidden" name="action" value="create_user"><div class="admin-form-group"><input type="text" name="new_username" placeholder="Username" required style="width: 100%;"></div><button type="submit" class="btn btn-success">Create Account</button></form></div>{% if last_password and last_user %}<div class="card" style="border: 1px solid #3fb950;"><h3><i class="fas fa-check-circle"></i> User Created</h3><p><strong>{{ last_user }}</strong></p><p>Password: <code style="background: #1a1a24; padding: 4px 8px; border-radius: 8px;">{{ last_password }}</code></p><p style="color: #fbbf24; margin-top: 8px;">⚠️ User must reset password on first login.</p></div>{% endif %}{% if display_name_updated %}<div class="card" style="border: 1px solid #7cb8ff;"><h3><i class="fas fa-user-edit"></i> Display Name Updated</h3><p><strong>{{ display_name_updated }}</strong>'s display name has been updated.</p></div>{% endif %}{% if admin_added %}<div class="card" style="border: 1px solid #7cb8ff;"><h3><i class="fas fa-user-shield"></i> Admin Added</h3><p><strong>{{ admin_added }}</strong> is now an administrator.</p></div>{% endif %}{% if admin_removed %}<div class="card" style="border: 1px solid #ff6b6b;"><h3><i class="fas fa-user-minus"></i> Admin Removed</h3><p><strong>{{ admin_removed }}</strong> is no longer an administrator.</p></div>{% endif %}<div class="card"><h3><i class="fas fa-user-edit"></i> Update Display Name</h3><form method="post"><input type="hidden" name="action" value="update_display_name"><div class="admin-form-group"><input type="text" name="display_name_user" placeholder="Username" required style="width: 100%;"></div><div class="admin-form-group"><input type="text" name="new_display_name" placeholder="New Display Name" required style="width: 100%;"></div><button type="submit" class="btn btn-primary"><i class="fas fa-pen"></i> Update Display Name</button></form></div><div class="card"><h3><i class="fas fa-user-shield"></i> Manage Admins</h3><div style="display: flex; gap: 20px; flex-wrap: wrap;"><form method="post" style="flex: 1;"><input type="hidden" name="action" value="add_admin"><div class="admin-form-group"><input type="text" name="admin_username" placeholder="Username to add as admin" required style="width: 100%;"></div><button type="submit" class="btn btn-primary"><i class="fas fa-plus"></i> Add Admin</button></form><form method="post" style="flex: 1;"><input type="hidden" name="action" value="remove_admin"><div class="admin-form-group"><input type="text" name="remove_admin_username" placeholder="Username to remove from admin" required style="width: 100%;"></div><button type="submit" class="btn btn-danger"><i class="fas fa-trash"></i> Remove Admin</button></form></div>{% if current_admins %}<div style="margin-top: 16px;"><strong>Current Admins:</strong><div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px;">{% for adm in current_admins %}<span style="background: rgba(124, 184, 255, 0.15); padding: 4px 12px; border-radius: 20px;"><i class="fas fa-crown" style="color: #7cb8ff;"></i> {{ adm }}</span>{% endfor %}</div></div>{% endif %}</div><div class="card"><h3><i class="fas fa-bullhorn"></i> Announcement</h3><form method="post"><div class="admin-form-group"><input type="text" name="a" value="{{ ann }}" placeholder="Announcement text" style="width: 100%;"></div><button type="submit" class="btn btn-primary">Update Announcement</button></form></div><div class="card"><h3><i class="fas fa-gavel"></i> Ban User</h3><form method="post"><input type="hidden" name="action" value="ban"><div class="admin-form-group"><input type="text" name="ban_user" placeholder="Username" required style="width: 100%;"></div><div class="admin-form-group"><input type="text" name="ban_reason" placeholder="Reason" required style="width: 100%;"></div><div class="admin-form-row"><select name="ban_duration"><option value="hours">Hours</option><option value="days">Days</option><option value="weeks">Weeks</option><option value="permanent">Permanent</option></select><input type="number" name="ban_duration_value" placeholder="Duration" value="1"><button type="submit" class="btn btn-danger">Ban User</button></div></form></div><div class="card"><h3><i class="fas fa-unlock-alt"></i> Unban User</h3><form method="post"><input type="hidden" name="action" value="unban"><div class="admin-form-group"><input type="text" name="unban_user" placeholder="Username" required style="width: 100%;"></div><button type="submit" class="btn btn-primary">Unban User</button></form></div><div class="card"><h3><i class="fas fa-user-check"></i> Pending Applications</h3>{% if pending_apps %}{% for app in pending_apps %}<div class="application-card"><div class="application-header"><h4 style="margin: 0; color: #fbbf24;">{{ app.username }}</h4><span style="color: #94a3b8; font-size: 0.9em;">ID: {{ app.app_id }} | Applied: {{ app.timestamp }}</span></div><div class="application-info"><p><strong>About:</strong> {{ app.about }}</p><p><strong>Interests:</strong> {{ app.interests }}</p></div><div class="application-actions"><form method="post" style="display: inline;"><input type="hidden" name="action" value="accept_application"><input type="hidden" name="app_id" value="{{ app.app_id }}"><button type="submit" class="btn btn-success">Accept</button></form><form method="post" style="display: inline;"><input type="hidden" name="action" value="deny_application"><input type="hidden" name="app_id" value="{{ app.app_id }}"><button type="submit" class="btn btn-danger" onclick="return confirm('Are you sure you want to deny this application?')">Deny</button></form></div></div>{% endfor %}{% else %}<p style="color: #94a3b8; text-align: center; padding: 20px;">No pending applications</p>{% endif %}</div><div class="card"><h3><i class="fas fa-history"></i> Processed Applications</h3>{% if processed_apps %}{% for app in processed_apps %}<div class="application-card" style="background: rgba(50, 30, 40, 0.6);"><div class="application-header"><h4 style="margin: 0; color: #{{ '4ade80' if app.status == 'accepted' else 'f87171' }};">{{ app.username }} - {{ app.status|title }}</h4><span style="color: #94a3b8; font-size: 0.9em;">ID: {{ app.app_id }} | Applied: {{ app.timestamp }}</span></div><div class="application-info"><p><strong>About:</strong> {{ app.about }}</p><p><strong>Interests:</strong> {{ app.interests }}</p></div></div>{% endfor %}{% else %}<p style="color: #94a3b8; text-align: center; padding: 20px;">No processed applications</p>{% endif %}</div><div class="card"><h3><i class="fas fa-list"></i> User List</h3><div class="table-container"><table><thead><tr><th>Username</th><th>Display Name</th><th>Status</th><th>Admin</th><th>Password</th></tr></thead><tbody>{% for user in users_list %}<tr><td><strong>@{{user.name}}</strong></td><td>{{user.display_name}}</td><td>{% if user.banned %}<span class="status-banned">Banned</span>{% else %}<span class="status-active">Active</span>{% endif %}</td><td>{% if user.is_admin %}<span class="status-admin"><i class="fas fa-crown"></i> Admin</span>{% else %}—{% endif %}</td><td>{% if user.must_reset %}<span style="color: #fbbf24;">Reset Required</span>{% else %}<span style="color: #3fb950;">Set</span>{% endif %}</td></tr>{% endfor %}</tbody></table></div></div><div class="card"><h3><i class="fas fa-gamepad"></i> Reorder Games</h3><div class="table-container"><table><thead><tr><th>Title</th><th>Creator</th><th>Plays</th><th>Current Position</th><th>Move To</th></tr></thead><tbody>{% for game in all_games %}<tr><td>{{ game.title }}</td><td>{{ get_display_name(game.creator) }}</td><td>{{ game.plays }}</td><td>{{ game.position }}</td><td><form method="post" style="display: inline;"><input type="hidden" name="action" value="move_game_to_position"><input type="hidden" name="gid" value="{{ game.id }}"><input type="number" name="new_pos" value="{{ game.position }}" min="0" max="{{ all_games|length - 1 }}" style="width: 80px; padding: 6px;"><button type="submit" class="btn btn-primary">Move</button></form></td></tr>{% endfor %}</tbody></table></div></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c,
        users_list=users_list,
        last_password=last_password,
        last_user=last_user,
        admin_added=admin_added,
        admin_removed=admin_removed,
        display_name_updated=display_name_updated,
        current_admins=current_admins,
        pending_apps=pending_apps,
        processed_apps=processed_apps,
        all_games=all_games,
        get_display_name=get_display_name
    )


@app.route('/play/<int:gid>')
def play(gid):
    game = get_game(gid)
    if not game:
        return "Game not found", 404
    # Increment play count
    supabase.table("games").update({"plays": game.get('plays', 0) + 1}).eq("id", gid).execute()
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>*{margin:0;padding:0;box-sizing:border-box;}body{background:#0f0f13;}.game-bar{position:fixed;top:0;left:0;right:0;background:rgba(18,18,24,0.98);backdrop-filter:blur(12px);padding:14px 28px;display:flex;justify-content:space-between;align-items:center;z-index:100;border-bottom:1px solid rgba(255,255,255,0.06);animation:slideInUp 0.5s ease;}.game-title{font-size:16px;font-weight:600;color:#ffffff;}.back-btn{background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.1);padding:8px 20px;border-radius:40px;color:white;cursor:pointer;font-size:14px;font-weight:500;transition:all 0.3s ease;text-decoration:none;}.back-btn:hover{background:rgba(255,255,255,0.15);transform:scale(1.05);text-decoration:none;}@keyframes slideInUp{from{opacity:0;transform:translateY(-30px);}to{opacity:1;transform:translateY(0);}}#game-frame{width:100%;height:100vh;border:none;background:#0f0f13;}</style></head><body><div class="game-bar"><span class="game-title"><i class="fas fa-gamepad" style="margin-right:8px;"></i>{{ game.title }}</span><button class="back-btn" onclick="location.href='/games'"><i class="fas fa-arrow-left"></i> Exit Game</button></div><iframe id="game-frame" srcdoc='{{ game.code|e }}' sandbox="allow-same-origin allow-scripts allow-popups allow-forms allow-modals allow-fullscreen" style="margin-top:55px;height:calc(100vh - 55px);"></iframe><script>{{ live|safe }}</script></body></html>""",
        game=game, live=LIVE_JS,
    )


@app.route('/chat')
def chat():
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Chat")
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-comments"></i> Chat</h2><div class="card" style="max-width: 600px; margin: 0 auto; text-align: center;"><i class="fas fa-comment-slash" style="font-size: 64px; color: #fbbf24; margin-bottom: 20px;"></i><h3>Chat Disabled</h3><p style="color: #9a9aae; margin-bottom: 20px;">The chat feature has been temporarily disabled due to database resets causing loss of chat history. We're working on a more stable solution.</p><p style="color: #f87171; font-style: italic;">Last reset: May 3, 2026</p></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c,
    )


@app.route('/api/messages')
def api_messages():
    if 'u' not in session:
        return jsonify({'error': 'Not logged in'}), 401
    since_timestamp = request.args.get('since', type=str)
    res = supabase.table("messages").select("*").order("id").execute()
    all_messages = res.data or []

    if since_timestamp:
        try:
            since_time = datetime.strptime(since_timestamp, "%Y-%m-%d %H:%M:%S")
            new_messages = []
            for msg in all_messages:
                msg_time = datetime.strptime(msg['timestamp'], "%Y-%m-%d %H:%M:%S")
                if msg_time > since_time:
                    msg_with_info = dict(msg)
                    msg_with_info['display_name'] = get_display_name(msg['user'])
                    msg_with_info['pfp'] = get_pfp(msg['user'])
                    new_messages.append(msg_with_info)
        except ValueError:
            new_messages = [
                {**m, 'display_name': get_display_name(m['user']), 'pfp': get_pfp(m['user'])}
                for m in all_messages
            ]
    else:
        new_messages = [
            {**m, 'display_name': get_display_name(m['user']), 'pfp': get_pfp(m['user'])}
            for m in all_messages
        ]

    last_timestamp = since_timestamp
    if new_messages:
        timestamps = [datetime.strptime(m['timestamp'], "%Y-%m-%d %H:%M:%S") for m in new_messages]
        last_timestamp = max(timestamps).strftime("%Y-%m-%d %H:%M:%S")
    return jsonify({'new_messages': new_messages, 'last_timestamp': last_timestamp})


@app.route('/send_message', methods=['POST'])
def send_message():
    if 'u' not in session:
        return redirect(url_for('chat'))
    message_text = request.form.get('message', '').strip()
    if not message_text:
        return redirect(url_for('chat'))
    try:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Keep only last 100 messages: fetch count, delete oldest if needed
        count_res = supabase.table("messages").select("id", count="exact").execute()
        total = count_res.count or 0
        if total >= 100:
            oldest_res = supabase.table("messages").select("id").order("id").limit(total - 99).execute()
            if oldest_res.data:
                ids_to_delete = [row['id'] for row in oldest_res.data]
                supabase.table("messages").delete().in_("id", ids_to_delete).execute()
        supabase.table("messages").insert({
            "user": session['u'],
            "text": message_text,
            "timestamp": timestamp,
        }).execute()
    except Exception as e:
        print(f"Error saving message: {e}")
    return redirect(url_for('chat'))


# --- Pastebin Routes ---
@app.route('/pastebin')
def pastebin():
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Pastebin")
    u = c['u']
    
    # Get user's pastes
    user_pastes = get_user_pastes(u)
    formatted_user_pastes = []
    for paste in user_pastes:
        created_at = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M')
        formatted_user_pastes.append({
            'id': paste['id'],
            'title': paste['title'] or 'Untitled',
            'created_at': created_at,
            'privacy': paste['privacy'],
            'views': paste['views'],
        })
    
    # Get recent public pastes
    recent_pastes = get_recent_pastes()
    formatted_recent_pastes = []
    for paste in recent_pastes:
        if paste['creator'] == u:  # Skip user's own pastes (already in user_pastes)
            continue
        created_at = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M')
        formatted_recent_pastes.append({
            'id': paste['id'],
            'title': paste['title'] or 'Untitled',
            'creator': paste['creator'],
            'creator_display': get_display_name(paste['creator']),
            'created_at': created_at,
            'privacy': paste['privacy'],
            'views': paste['views'],
        })
    
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; flex-wrap: wrap; gap: 16px;"><h2><i class="fas fa-paste"></i> Pastebin</h2><a href="/pastebin/create" class="btn btn-primary"><i class="fas fa-plus"></i> New Paste</a></div><div class="card"><h3><i class="fas fa-user"></i> Your Pastes</h3>{% if user_pastes %}<div class="table-container"><table><thead><tr><th>Title</th><th>ID</th><th>Created</th><th>Privacy</th><th>Views</th><th>Actions</th></tr></thead><tbody>{% for paste in user_pastes %}<tr><td>{{ paste.title }}</td><td><code>{{ paste.id }}</code></td><td>{{ paste.created_at }}</td><td>{% if paste.privacy == 'public' %}<span style="color: var(--success);">Public</span>{% elif paste.privacy == 'unlisted' %}<span style="color: var(--warning);">Unlisted</span>{% else %}<span style="color: var(--accent-primary);">Private</span>{% endif %}</td><td>{{ paste.views }}</td><td><a href="/paste/{{ paste.id }}" class="manage-link"><i class="fas fa-eye"></i> View</a> | <a href="/paste/{{ paste.id }}/edit" class="manage-link"><i class="fas fa-edit"></i> Edit</a> | <a href="/paste/{{ paste.id }}/delete" class="manage-link" style="color: var(--danger);" onclick="return confirm('Delete this paste? This cannot be undone.')"><i class="fas fa-trash"></i> Delete</a></td></tr>{% endfor %}</tbody></table></div>{% else %}<p style="color: var(--text-secondary); text-align: center; padding: 20px;">You haven't created any pastes yet.</p>{% endif %}</div><div class="card"><h3><i class="fas fa-globe"></i> Recent Public Pastes</h3>{% if recent_pastes %}<div class="table-container"><table><thead><tr><th>Title</th><th>Creator</th><th>Created</th><th>Views</th><th>Actions</th></tr></thead><tbody>{% for paste in recent_pastes %}<tr><td>{{ paste.title }}</td><td><i class="fas fa-user"></i> {{ paste.creator_display }}</td><td>{{ paste.created_at }}</td><td>{{ paste.views }}</td><td><a href="/paste/{{ paste.id }}" class="manage-link"><i class="fas fa-eye"></i> View</a> | <a href="/paste/{{ paste.id }}/raw" class="manage-link" target="_blank"><i class="fas fa-code"></i> Raw</a></td></tr>{% endfor %}</tbody></table></div>{% else %}<p style="color: var(--text-secondary); text-align: center; padding: 20px;">No public pastes available.</p>{% endif %}</div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c,
        user_pastes=formatted_user_pastes,
        recent_pastes=formatted_recent_pastes,
    )

@app.route('/pastebin/create', methods=['GET', 'POST'])
def create_paste_route():
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Pastebin")
    
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        content = request.form.get('content', '')
        privacy = request.form.get('privacy', 'public')
        expires_option = request.form.get('expires', 'never')
        password = request.form.get('password', '').strip()
        
        # Calculate expiration time
        expires_at = 0
        if expires_option != 'never':
            now = time.time()
            if expires_option == '10m':
                expires_at = now + 600
            elif expires_option == '1h':
                expires_at = now + 3600
            elif expires_option == '1d':
                expires_at = now + 86400
            elif expires_option == '1w':
                expires_at = now + 604800
        
        paste_id = create_paste(
            creator=session['u'],
            title=title,
            content=content,
            privacy=privacy,
            expires_at=expires_at,
            password=password if privacy == 'private' else None
        )
        return redirect(url_for('view_paste', paste_id=paste_id))
    
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>.code-editor { font-family: monospace; width: 100%; height: 400px; padding: 16px; background: rgba(15, 23, 31, 0.8); border: 1px solid var(--border-light); border-radius: 12px; resize: vertical; }</style></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-plus-circle"></i> Create New Paste</h2><div class="card"><form method="post"><div class="form-group"><label>Paste Title (optional)</label><input name="title" placeholder="Enter a title for your paste"></div><div class="form-group"><label>Content</label><textarea name="content" class="code-editor" placeholder="Enter your code or text here..." required></textarea></div><div class="form-group"><label>Privacy</label><select name="privacy" class="privacy-select" onchange="togglePasswordField(this.value)"><option value="public">Public (visible to everyone)</option><option value="unlisted">Unlisted (visible with link)</option><option value="private">Private (password protected)</option></select></div><div class="form-group" id="password-field" style="display: none;"><label>Password (for private pastes)</label><input type="password" name="password" placeholder="Enter a password"></div><div class="form-group"><label>Expiration</label><select name="expires"><option value="never">Never</option><option value="10m">10 minutes</option><option value="1h">1 hour</option><option value="1d">1 day</option><option value="1w">1 week</option></select></div><div style="display: flex; gap: 12px; flex-wrap: wrap;"><button type="submit" class="btn btn-primary">Create Paste</button><a href="/pastebin" class="btn btn-secondary" style="text-decoration: none;">Cancel</a></div></form></div></div></div><script>{{ live|safe }}</script><script>function togglePasswordField(privacy) { document.getElementById('password-field').style.display = privacy === 'private' ? 'block' : 'none'; }</script></body></html>""",
        **c,
    )

@app.route('/paste/<paste_id>')
def view_paste(paste_id):
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Pastebin")
    u = c['u']
    
    paste = get_paste(paste_id)
    if not paste:
        return render_template_string(
            """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><div class="card" style="text-align: center; max-width: 500px; margin: 0 auto;"><i class="fas fa-paste" style="font-size: 64px; color: var(--accent-primary); margin-bottom: 20px;"></i><h2>Paste Not Found</h2><p style="color: var(--text-secondary);">The paste you're looking for doesn't exist or has expired.</p><a href="/pastebin" class="btn btn-primary" style="margin-top: 20px;">Back to Pastebin</a></div></div></div><script>{{ live|safe }}</script></body></html>""",
            **c,
        )
    
    # Check privacy
    if paste['privacy'] == 'private' and paste['creator'] != u:
        return render_template_string(
            """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><div class="card" style="max-width: 450px; margin: 0 auto; text-align: center;"><i class="fas fa-lock" style="font-size: 64px; color: var(--warning); margin-bottom: 20px;"></i><h2>Private Paste</h2><p style="color: var(--text-secondary); margin-bottom: 20px;">This paste is private and can only be viewed by the creator.</p><a href="/pastebin" class="btn btn-primary">Back to Pastebin</a></div></div></div><script>{{ live|safe }}</script></body></html>""",
            **c,
        )
    
    # Increment view count
    if paste['creator'] != u:  # Don't count creator's views
        supabase.table("pastes").update({"views": paste['views'] + 1}).eq("id", paste_id).execute()
        paste['views'] += 1
    
    # Format timestamp
    created_at = datetime.fromtimestamp(paste['created_at']).strftime('%Y-%m-%d %H:%M:%S')
    expires_at = 'Never'
    if paste['expires_at'] > 0:
        expires_at = datetime.fromtimestamp(paste['expires_at']).strftime('%Y-%m-%d %H:%M:%S')
    
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>.paste-content { font-family: monospace; white-space: pre-wrap; word-break: break-word; line-height: 1.5; }</style></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-paste"></i> {{ paste.title or 'Untitled Paste' }}</h2><div class="card"><div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 16px;"><div><span style="color: var(--text-secondary);">Created: </span>{{ created_at }} | <span style="color: var(--text-secondary);">Expires: </span>{{ expires_at }} | <span style="color: var(--text-secondary);">Views: </span>{{ paste.views }}</div><div><span style="color: var(--text-secondary);">Privacy: </span>{% if paste.privacy == 'public' %}<span style="color: var(--success);">Public</span>{% elif paste.privacy == 'unlisted' %}<span style="color: var(--warning);">Unlisted</span>{% else %}<span style="color: var(--accent-primary);">Private</span>{% endif %}</div></div><div class="paste-content">{{ paste.content }}</div><div style="display: flex; gap: 12px; margin-top: 20px; flex-wrap: wrap;">{% if paste.creator == u %}<a href="/paste/{{ paste.id }}/edit" class="btn btn-primary"><i class="fas fa-edit"></i> Edit</a><a href="/paste/{{ paste.id }}/delete" class="btn btn-danger" onclick="return confirm('Delete this paste? This cannot be undone.')"><i class="fas fa-trash"></i> Delete</a>{% endif %}<a href="/paste/{{ paste.id }}/raw" class="btn btn-secondary" target="_blank"><i class="fas fa-code"></i> View Raw</a></div></div></div></div><script>{{ live|safe }}</script></body></html>""",
        **c,
        paste=paste,
        created_at=created_at,
        expires_at=expires_at,
    )

@app.route('/paste/<paste_id>/edit', methods=['GET', 'POST'])
def edit_paste(paste_id):
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Pastebin")
    u = c['u']
    
    paste = get_paste(paste_id)
    if not paste or paste['creator'] != u:
        return redirect(url_for('pastebin'))
    
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        content = request.form.get('content', '')
        privacy = request.form.get('privacy', 'public')
        expires_option = request.form.get('expires', 'never')
        password = request.form.get('password', '').strip()
        
        # Calculate expiration time
        expires_at = 0
        if expires_option != 'never':
            now = time.time()
            if expires_option == '10m':
                expires_at = now + 600
            elif expires_option == '1h':
                expires_at = now + 3600
            elif expires_option == '1d':
                expires_at = now + 86400
            elif expires_option == '1w':
                expires_at = now + 604800
        
        update_paste(
            paste_id=paste_id,
            title=title,
            content=content,
            privacy=privacy,
            expires_at=expires_at,
            password=password if privacy == 'private' else None
        )
        return redirect(url_for('view_paste', paste_id=paste_id))
    
    # Determine expiration option
    expires_option = 'never'
    if paste['expires_at'] > 0:
        now = time.time()
        diff = paste['expires_at'] - now
        if diff <= 600:
            expires_option = '10m'
        elif diff <= 3600:
            expires_option = '1h'
        elif diff <= 86400:
            expires_option = '1d'
        else:
            expires_option = '1w'
    
    return render_template_string(
        """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes"><style>{{ css }}</style><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css"><style>.code-editor { font-family: monospace; width: 100%; height: 400px; padding: 16px; background: rgba(15, 23, 31, 0.8); border: 1px solid var(--border-light); border-radius: 12px; resize: vertical; }</style></head><body>{{ header|safe }}{{ announcement|safe }}<div class="layout">{{ sidebar|safe }}<div class="main-content"><h2><i class="fas fa-edit"></i> Edit Paste</h2><div class="card"><form method="post"><div class="form-group"><label>Paste Title (optional)</label><input name="title" value="{{ paste.title }}" placeholder="Enter a title for your paste"></div><div class="form-group"><label>Content</label><textarea name="content" class="code-editor" placeholder="Enter your code or text here..." required>{{ paste.content }}</textarea></div><div class="form-group"><label>Privacy</label><select name="privacy" class="privacy-select" onchange="togglePasswordField(this.value)"><option value="public" {% if paste.privacy == 'public' %}selected{% endif %}>Public (visible to everyone)</option><option value="unlisted" {% if paste.privacy == 'unlisted' %}selected{% endif %}>Unlisted (visible with link)</option><option value="private" {% if paste.privacy == 'private' %}selected{% endif %}>Private (password protected)</option></select></div><div class="form-group" id="password-field" style="display: {% if paste.privacy == 'private' %}block{% else %}none{% endif %};"><label>Password (for private pastes)</label><input type="password" name="password" placeholder="Enter a password" value=""></div><div class="form-group"><label>Expiration</label><select name="expires"><option value="never" {% if expires_option == 'never' %}selected{% endif %}>Never</option><option value="10m" {% if expires_option == '10m' %}selected{% endif %}>10 minutes</option><option value="1h" {% if expires_option == '1h' %}selected{% endif %}>1 hour</option><option value="1d" {% if expires_option == '1d' %}selected{% endif %}>1 day</option><option value="1w" {% if expires_option == '1w' %}selected{% endif %}>1 week</option></select></div><div style="display: flex; gap: 12px; flex-wrap: wrap;"><button type="submit" class="btn btn-primary">Save Changes</button><a href="/paste/{{ paste.id }}" class="btn btn-secondary" style="text-decoration: none;">Cancel</a></div></form></div></div></div><script>{{ live|safe }}</script><script>function togglePasswordField(privacy) { document.getElementById('password-field').style.display = privacy === 'private' ? 'block' : 'none'; }</script></body></html>""",
        **c,
        paste=paste,
        expires_option=expires_option,
    )

@app.route('/paste/<paste_id>/delete')
def delete_paste_route(paste_id):
    if 'u' not in session:
        return redirect(url_for('login'))
    u = session['u']
    
    paste = get_paste(paste_id)
    if paste and paste['creator'] == u:
        delete_paste(paste_id)
    
    return redirect(url_for('pastebin'))

@app.route('/paste/<paste_id>/raw')
def raw_paste(paste_id):
    if 'u' not in session:
        return "Unauthorized", 401
    
    paste = get_paste(paste_id)
    if not paste:
        return "Paste not found", 404
    
    # Check privacy
    if paste['privacy'] == 'private' and paste['creator'] != session['u']:
        return "Unauthorized", 401
    
    response = app.response_class(
        response=paste['content'],
        status=200,
        mimetype='text/plain'
    )
    return response

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# Initialize positions for existing games if needed
all_games = get_all_games()
for i, game in enumerate(all_games):
    if game.get('position') is None or game.get('position') == 0:
        supabase.table("games").update({"position": i}).eq("id", game['id']).execute()


if __name__ == '__main__':
    # Ensure the default Mega admin account exists
    mega = get_user("Mega")
    if not mega:
        supabase.table("users").insert({
            "username": "Mega",
            "p": hash_password("defaultpass"),
            "rbx": "Megamonster8312",
            "must_reset_password": True,
            "display_name": "Mega",
            "avatar_file": None,
            "is_admin": True,
        }).execute()
        print("📌 Mega created as default admin")
    elif not mega.get('is_admin'):
        supabase.table("users").update({"is_admin": True}).eq("username", "Mega").execute()
        print("📌 Mega promoted to admin")
    else:
        print("📌 Mega already exists as admin")

    # Ensure default announcement exists
    if not get_setting("ann"):
        set_setting("ann", "Welcome to the site!")

    import sys
    debug_mode = '--debug' in sys.argv
    port = int(os.environ.get("PORT", 3000))
    print(f"🚀 Starting server on port {port} (debug={debug_mode})...")
    app.run(debug=debug_mode, port=port, host='0.0.0.0')
