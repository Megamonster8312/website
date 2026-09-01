import datetime
from functools import wraps
import json
import os
import sys
import uuid
import firebase_admin
from firebase_admin import credentials, db
from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

# ─── Config & Initialization ─────────────────────────────────────
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "premium_purple_glassmorphism_secret_key_2026")

ALLOWED_GAME_EXTENSIONS = {"html", "htm"}

FIREBASE_DATABASE_URL = os.environ.get(
    "FIREBASE_DATABASE_URL",
    "https://device-streaming-272daf52-default-rtdb.europe-west1.firebasedatabase.app/"
)
FIREBASE_RAW_JSON = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON")
FIREBASE_CRED_PATH = os.environ.get("FIREBASE_CREDENTIALS_PATH", "serviceAccountKey.json")

try:
    if not firebase_admin._apps:
        cred = None
        if FIREBASE_RAW_JSON:
            cert_dict = json.loads(FIREBASE_RAW_JSON)
            cred = credentials.Certificate(cert_dict)
        elif os.path.exists(FIREBASE_CRED_PATH):
            cred = credentials.Certificate(FIREBASE_CRED_PATH)

        options = {
            "databaseURL": FIREBASE_DATABASE_URL,
        }

        if cred:
            firebase_admin.initialize_app(cred, options)
        else:
            firebase_admin.initialize_app(options=options)
except Exception as e:
    print(f"CRITICAL: Failed to initialize Firebase Admin SDK: {e}", file=sys.stderr)

# ─── Helpers & Realtime Database Data Layer ──────────────────────
def hash_password(password: str) -> str:
    return generate_password_hash(password)

def verify_password(stored_hash: str, password: str) -> bool:
    if not stored_hash or not password:
        return False
    return check_password_hash(stored_hash, password)

def allowed_game_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_GAME_EXTENSIONS

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

def get_current_user():
    if "user_id" not in session:
        return None
    if not hasattr(g, "current_user"):
        try:
            uid = str(session["user_id"])
            user_data = db.reference(f"users/{uid}").get()
            if user_data and isinstance(user_data, dict):
                user_data["id"] = uid
                g.current_user = user_data
            else:
                g.current_user = None
        except Exception as e:
            print(f"Error fetching current user: {e}", file=sys.stderr)
            g.current_user = None
    return g.current_user

def get_user_by_id(user_id):
    try:
        user_data = db.reference(f"users/{user_id}").get()
        if user_data and isinstance(user_data, dict):
            user_data["id"] = str(user_id)
            return user_data
        return None
    except Exception as e:
        print(f"Error fetching user by ID: {e}", file=sys.stderr)
        return None

def update_user_field(user_id, field, value):
    try:
        db.reference(f"users/{user_id}").update({field: value})
        return True
    except Exception as e:
        print(f"Error updating user field: {e}", file=sys.stderr)
        return False

def delete_user_by_id(user_id):
    try:
        db.reference(f"users/{user_id}").delete()
    except Exception as e:
        print(f"Error deleting user: {e}", file=sys.stderr)

def create_user(username, password_hash, avatar_url=None, bio=""):
    try:
        now = datetime.datetime.utcnow().isoformat()
        user_data = {
            "username": username,
            "password_hash": password_hash,
            "avatar_url": avatar_url or "",
            "bio": bio,
            "created_at": now,
            "last_active": now,
        }
        user_id = str(uuid.uuid4().int)[:8]
        db.reference(f"users/{user_id}").set(user_data)
        user_data["id"] = user_id
        return user_data
    except Exception as e:
        print(f"Error creating user row: {e}", file=sys.stderr)
        return None

def get_all_users():
    try:
        users_dict = db.reference("users").get()
        if not users_dict:
            return []
        users = []
        if isinstance(users_dict, dict):
            for uid, udata in users_dict.items():
                if isinstance(udata, dict):
                    udata["id"] = str(uid)
                    users.append(udata)
        elif isinstance(users_dict, list):
            for idx, udata in enumerate(users_dict):
                if isinstance(udata, dict):
                    udata["id"] = str(idx)
                    users.append(udata)
        users.sort(key=lambda x: str(x.get("id", "")))
        return users
    except Exception as e:
        print(f"Error fetching all users: {e}", file=sys.stderr)
        return []

def get_user_by_username(username):
    try:
        users = get_all_users()
        for u in users:
            if u.get("username", "").lower() == username.strip().lower():
                return u
        return None
    except Exception as e:
        print(f"Error fetching username: {e}", file=sys.stderr)
        return None

def is_online(last_active_str):
    if not last_active_str:
        return False
    try:
        clean_str = last_active_str.replace("Z", "").split("+")[0]
        last_active = datetime.datetime.fromisoformat(clean_str)
        return (datetime.datetime.utcnow() - last_active).total_seconds() < 300
    except Exception:
        return False

# ─── Games Data Layer (Realtime Database) ────────────────────────
def create_game(title, html_code, creator_id, creator_username):
    try:
        now = datetime.datetime.utcnow().isoformat()
        game_id = str(uuid.uuid4().hex[:12])
        game_data = {
            "title": title,
            "html_code": html_code,
            "creator_id": str(creator_id),
            "creator_username": creator_username,
            "created_at": now,
        }
        db.reference(f"games/{game_id}").set(game_data)
        game_data["id"] = game_id
        return game_data
    except Exception as e:
        print(f"DATABASE INSERTION CRASH: {e}", file=sys.stderr)
        return None

def get_all_games():
    try:
        games_dict = db.reference("games").get()
        if not games_dict:
            return []
        games = []
        if isinstance(games_dict, dict):
            for gid, gdata in games_dict.items():
                if isinstance(gdata, dict):
                    games.append({
                        "id": str(gid),
                        "title": gdata.get("title", "Untitled Game"),
                        "creator_id": gdata.get("creator_id"),
                        "creator_username": gdata.get("creator_username", "Unknown"),
                        "created_at": gdata.get("created_at", ""),
                    })
        elif isinstance(games_dict, list):
            for idx, gdata in enumerate(games_dict):
                if isinstance(gdata, dict):
                    games.append({
                        "id": str(idx),
                        "title": gdata.get("title", "Untitled Game"),
                        "creator_id": gdata.get("creator_id"),
                        "creator_username": gdata.get("creator_username", "Unknown"),
                        "created_at": gdata.get("created_at", ""),
                    })
        games.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return games
    except Exception as e:
        print(f"Error pulling arcade database rows: {e}", file=sys.stderr)
        return []

def get_game_by_id(game_id):
    try:
        gdata = db.reference(f"games/{game_id}").get()
        if gdata and isinstance(gdata, dict):
            gdata["id"] = str(game_id)
            return gdata
        return None
    except Exception as e:
        print(f"Error loading single game details: {e}", file=sys.stderr)
        return None

def update_game_fields(game_id, update_data):
    try:
        db.reference(f"games/{game_id}").update(update_data)
        return get_game_by_id(game_id)
    except Exception as e:
        print(f"Error updating game payload: {e}", file=sys.stderr)
        return None

def delete_game_by_id(game_id):
    try:
        db.reference(f"games/{game_id}").delete()
    except Exception as e:
        print(f"Error deleting arcade game row: {e}", file=sys.stderr)

# ─── Chat Data Layer ──────────────────────────────────────────────
def send_chat_message(sender_id, sender_username, sender_avatar, message):
    try:
        now = datetime.datetime.utcnow().isoformat()
        msg_id = str(uuid.uuid4().hex[:12])
        msg_payload = {
            "sender_id": str(sender_id),
            "sender_username": sender_username,
            "sender_avatar": sender_avatar or "",
            "message": message.strip(),
            "timestamp": now,
        }
        db.reference(f"chat_messages/{msg_id}").set(msg_payload)
        msg_payload["id"] = msg_id
        return msg_payload
    except Exception as e:
        print(f"Error sending chat message: {e}", file=sys.stderr)
        return None

def get_recent_chat_messages(limit=100):
    try:
        raw = db.reference("chat_messages").get()
        if not raw:
            return []
        messages = []
        if isinstance(raw, dict):
            for mid, mdata in raw.items():
                if isinstance(mdata, dict):
                    mdata["id"] = str(mid)
                    messages.append(mdata)
        elif isinstance(raw, list):
            for idx, mdata in enumerate(raw):
                if isinstance(mdata, dict):
                    mdata["id"] = str(idx)
                    messages.append(mdata)
        messages.sort(key=lambda x: x.get("timestamp", ""))
        return messages[-limit:]
    except Exception as e:
        print(f"Error fetching chat messages: {e}", file=sys.stderr)
        return []

def delete_chat_message_by_id(message_id):
    try:
        db.reference(f"chat_messages/{message_id}").delete()
        return True
    except Exception as e:
        print(f"Error deleting chat message: {e}", file=sys.stderr)
        return False

@app.before_request
def update_last_active():
    if "user_id" in session:
        now = datetime.datetime.utcnow().isoformat()
        update_user_field(session["user_id"], "last_active", now)

@app.context_processor
def utility_processor():
    return dict(is_online=is_online)

# ─── SVG Icons ───────────────────────────────────────────────────
ICONS = {
    "home": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
    "users": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    "chat": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
    "user": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>',
    "settings": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/></svg>',
    "logout": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>',
    "lock": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>',
    "image": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/></svg>',
    "upload": '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>',
    "edit": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>',
    "trash": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>',
    "calendar": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/></svg>',
    "hash": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="9" x2="20" y2="9"/><line x1="4" y1="15" x2="20" y2="15"/><line x1="10" y1="3" x2="8" y2="21"/><line x1="16" y1="3" x2="14" y2="21"/></svg>',
    "alert": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    "x": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
    "check": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>',
    "arrow-left": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>',
    "chevron-right": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"/></svg>',
    "sparkle": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/></svg>',
    "at-sign": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-4 8"/></svg>',
    "text": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 6.1H3"/><path d="M21 12.1H3"/><path d="M15.1 18H3"/></svg>',
    "circle-dot": '<svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor" stroke="none"><circle cx="12" cy="12" r="12"/></svg>',
    "menu": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="6" x2="20" y2="6"/><line x1="4" y1="18" x2="20" y2="18"/></svg>',
    "terminal": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>',
    "send": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>'
}

@app.context_processor
def inject_icons():
    return dict(icons=ICONS)

# ─── Glassmorphism UI Style Architecture ────────────────────────
BASE_CSS = r"""
:root {
    --bg: #0a0a0c;
    --bg-soft: #121216;
    --surface: rgba(22, 22, 28, 0.45);
    --surface-hover: rgba(28, 28, 36, 0.6);
    --bg-input: rgba(30, 30, 38, 0.4);
    --bg-hover: rgba(38, 38, 48, 0.5);
    --bg-sidebar: rgba(17, 17, 22, 0.85);
    --bg-elevated: rgba(26, 26, 32, 0.75);
    --border: rgba(255, 255, 255, 0.08);
    --border-hover: rgba(124, 107, 245, 0.4);
    --border-subtle: rgba(255, 255, 255, 0.04);
    --text: #ececef;
    --text-secondary: #a0a0ab;
    --text-muted: #55555f;
    --accent: #7c6bf5;
    --accent-hover: #8d7ef7;
    --accent-subtle: rgba(124, 107, 245, 0.12);
    --accent-glow: rgba(124, 107, 245, 0.25);
    --success: #34d399;
    --error: #f87171;
    --warning: #fbbf24;
    --info: #60a5fa;
    --radius: 12px;
    --radius-lg: 16px;
    --radius-xl: 24px;
    --sidebar-width: 240px;
    --header-height: 56px;
    --transition: 0.25s cubic-bezier(0.16, 1, 0.3, 1);
}

*, *::before, *::after { margin: 0; padding: 0; box-sizing: border-box; }
html, body { min-height: 100%; height: auto; width: 100%; overflow-x: hidden; }
body {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
    background-attachment: fixed;
}
a { color: inherit; text-decoration: none; }
button { font-family: inherit; border: none; background: none; cursor: pointer; }
input, textarea { font-family: inherit; width: 100%; }

.header {
    position: fixed; top: 0; left: 0; right: 0;
    height: var(--header-height);
    background: rgba(12, 12, 14, 0.7);
    backdrop-filter: blur(20px) saturate(180%);
    -webkit-backdrop-filter: blur(20px) saturate(180%);
    border-bottom: 1px solid var(--border-subtle);
    display: flex; align-items: center; justify-content: space-between;
    padding: 0 20px; z-index: 100;
}
.header-brand {
    font-size: 17px; font-weight: 850; letter-spacing: -0.3px;
    display: flex; align-items: center; gap: 8px;
    color: var(--text);
}
.header-brand svg { color: var(--accent); }
.header-toggle-btn { display: none; }
.header-right { display: flex; align-items: center; gap: 12px; }
.header-right a {
    font-size: 13px; font-weight: 600; color: var(--text-secondary);
    padding: 7px 14px; border-radius: var(--radius);
    transition: var(--transition);
    border: 1px solid transparent;
}
.header-right a:hover { background: var(--bg-hover); color: var(--text); }
.btn-nav {
    background: var(--accent);
    color: white !important;
    box-shadow: 0 4px 12px var(--accent-glow);
}
.btn-nav:hover { background: var(--accent-hover) !important; }
.header-user {
    display: flex; align-items: center; gap: 10px;
    padding: 4px 14px 4px 4px;
    border-radius: 28px;
    background: var(--surface);
    border: 1px solid var(--border);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    transition: var(--transition);
}
.header-user:hover { border-color: var(--border-hover); background: var(--surface-hover); }
.header-user img, .header-user .ph-avatar {
    width: 28px; height: 28px; border-radius: 50%; object-fit: cover;
}
.ph-avatar {
    background: linear-gradient(135deg, var(--accent), #a78bfa);
    display: flex; align-items: center; justify-content: center;
    font-size: 12px; font-weight: 700; color: white;
}
.header-user .uname { font-size: 13px; font-weight: 600; }

.sidebar {
    position: fixed; top: var(--header-height); left: 0; bottom: 0;
    width: var(--sidebar-width);
    background: var(--bg-sidebar);
    backdrop-filter: blur(20px);
    -webkit-backdrop-filter: blur(20px);
    border-right: 1px solid var(--border-subtle);
    padding: 24px 16px;
    display: flex; flex-direction: column; gap: 4px;
    z-index: 95; overflow-y: auto;
    transition: transform var(--transition);
}
.sidebar-item {
    display: flex; align-items: center; gap: 12px;
    padding: 10px 16px; border-radius: var(--radius);
    font-size: 13.5px; font-weight: 550;
    color: var(--text-secondary);
    transition: var(--transition);
    position: relative;
}
.sidebar-item:hover { background: var(--bg-hover); color: var(--text); }
.sidebar-item.active {
    background: var(--accent-subtle);
    color: var(--text);
    font-weight: 600;
}
.sidebar-item.active::before {
    content: ''; position: absolute; left: 0; top: 8px; bottom: 8px; width: 3px; border-radius: 0 4px 4px 0; background: var(--accent);
}
.sidebar-divider { height: 1px; background: var(--border-subtle); margin: 12px 8px; }
.sidebar-bottom { margin-top: auto; padding-top: 16px; border-top: 1px solid var(--border-subtle); }

.sidebar-overlay {
    position: fixed; inset: 0; background: rgba(0, 0, 0, 0.4); backdrop-filter: blur(4px); -webkit-backdrop-filter: blur(4px); z-index: 92; opacity: 0; pointer-events: none; transition: opacity var(--transition);
}
body.sidebar-open .sidebar-overlay { opacity: 1; pointer-events: auto; }

.page {
    margin-left: var(--sidebar-width); margin-top: var(--header-height); padding: 40px; min-height: calc(100vh - var(--header-height)); height: auto; background: transparent; transition: margin-left var(--transition);
}
.page-auth {
    margin-left: 0; margin-top: var(--header-height); display: flex; align-items: center; justify-content: center; min-height: calc(100vh - var(--header-height)); height: auto; padding: 40px 20px; background: transparent;
}

.flash-container { position: fixed; top: 76px; right: 24px; z-index: 200; display: flex; flex-direction: column; gap: 8px; max-width: 380px; width: calc(100% - 48px); }
.flash {
    padding: 14px 20px; font-size: 13.5px; font-weight: 600; background: rgba(22, 22, 28, 0.85); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: 0 10px 30px rgba(0,0,0,0.3); display: flex; align-items: center; gap: 10px; animation: slideIn 0.3s cubic-bezier(0.16, 1, 0.3, 1);
}
@keyframes slideIn { from { opacity: 0; transform: translateY(-10px) scale(0.98); } to { opacity: 1; transform: translateY(0) scale(1); } }
.flash.success { border-color: rgba(52, 211, 153, 0.3); color: var(--success); }
.flash.error   { border-color: rgba(248, 113, 113, 0.3); color: var(--error); }
.flash.warning { border-color: rgba(251, 191, 36, 0.3); color: var(--warning); }
.flash.info    { border-color: rgba(96, 165, 250, 0.3); color: var(--info); }

.card {
    background: var(--surface); backdrop-filter: blur(24px); -webkit-backdrop-filter: blur(24px); border: 1px solid var(--border); border-radius: var(--radius-xl); padding: 40px; width: 100%; max-width: 440px; box-shadow: 0 20px 50px rgba(0,0,0,0.5), inset 0 1px 0 rgba(255,255,255,0.05);
}
.card-header { text-align: center; margin-bottom: 32px; }
.card-icon { width: 52px; height: 52px; border-radius: var(--radius); background: var(--accent-subtle); border: 1px solid var(--border); display: flex; align-items: center; justify-content: center; margin: 0 auto 16px; color: var(--accent); box-shadow: 0 4px 12px rgba(124, 107, 245, 0.1); }
.card-header h1 { font-size: 24px; font-weight: 700; letter-spacing: -0.5px; }
.card-header p { font-size: 14px; color: var(--text-secondary); margin-top: 4px; }

.form-group { margin-bottom: 20px; width: 100%; }
.form-group label { display: flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 600; margin-bottom: 8px; color: var(--text-secondary); }
.form-group label svg { width: 14px; height: 14px; opacity: 0.6; }
.form-input, .form-textarea { width: 100%; background: var(--bg-input); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px 14px; font-size: 14px; color: var(--text); outline: none; transition: var(--transition); }
.form-input { height: 44px; }
.form-textarea { min-height: 90px; resize: vertical; line-height: 1.55; }
.form-input:focus, .form-textarea:focus { border-color: var(--accent); background: var(--bg-hover); box-shadow: 0 0 0 3px var(--accent-glow); }
.form-hint { font-size: 11.5px; color: var(--text-muted); margin-top: 6px; }
.form-footer { text-align: center; margin-top: 24px; font-size: 13.5px; color: var(--text-secondary); }
.form-footer a { color: var(--accent); font-weight: 600; }
.form-footer a:hover { text-decoration: underline; color: var(--accent-hover); }

.btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; height: 42px; padding: 0 22px; border-radius: var(--radius); font-size: 13.5px; font-weight: 650; transition: all var(--transition); white-space: nowrap; max-width: 100%; }
.btn-full { width: 100%; }
.btn-primary { background: var(--accent); color: white; box-shadow: 0 4px 12px var(--accent-glow); }
.btn-primary:hover { background: var(--accent-hover); transform: translateY(-1px); }
.btn-danger { background: rgba(248,113,113,0.1); color: var(--error); border: 1px solid rgba(248,113,113,0.15); }
.btn-danger:hover { background: rgba(248,113,113,0.22); }
.btn-secondary { background: var(--bg-input); color: var(--text-secondary); border: 1px solid var(--border); }
.btn-secondary:hover { background: var(--bg-hover); color: var(--text); border-color: var(--border-hover); }

.panel { background: var(--surface); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px); border: 1px solid var(--border); border-radius: var(--radius-lg); padding: 28px; margin-bottom: 24px; box-shadow: 0 8px 32px rgba(0,0,0,0.2); width: 100%; }
.panel-title { font-size: 15px; font-weight: 750; margin-bottom: 20px; display: flex; align-items: center; gap: 10px; color: var(--text); }
.panel-title svg { color: var(--text-secondary); }

.users-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 14px; width: 100%; }
.user-card {
    background: var(--surface); backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); border: 1px solid var(--border); border-radius: var(--radius-lg); padding: 30px 24px; min-height: 180px; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; gap: 16px; transition: var(--transition); cursor: pointer; color: inherit; position: relative; width: 100%;
}
.user-card:hover { transform: translateY(-4px); border-color: var(--border-hover); background: var(--surface-hover); box-shadow: 0 12px 30px rgba(0,0,0,0.35); }
.user-card .avatar, .user-card .avatar-ph { width: 64px; height: 64px; border-radius: 50%; flex-shrink: 0; box-shadow: 0 4px 14px rgba(0,0,0,0.25); }
.user-card .avatar { object-fit: cover; border: 2.5px solid var(--border); transition: border-color var(--transition); }
.user-card:hover .avatar { border-color: var(--accent); }
.user-card .avatar-ph { background: linear-gradient(135deg, var(--accent), #a78bfa); display: flex; align-items: center; justify-content: center; font-size: 24px; font-weight: 800; color: white; }
.user-card .user-details { display: flex; flex-direction: column; align-items: center; gap: 6px; width: 100%; min-width: 0; }
.user-card .user-name { font-size: 16px; font-weight: 750; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display: flex; align-items: center; gap: 6px; justify-content: center; color: var(--text); width: 100%; }
.user-card .user-id { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; border-radius: 20px; background: rgba(0, 0, 0, 0.15); border: 1px solid var(--border-subtle); font-size: 11px; font-weight: 700; color: var(--text-secondary); }
.card-arrow { position: absolute; bottom: 16px; right: 16px; color: var(--text-muted); transition: var(--transition); opacity: 0; }
.user-card:hover .card-arrow { color: var(--accent); opacity: 1; transform: translateX(2px); }

.profile-card-wrapper { display: flex; justify-content: center; padding-top: 12px; width: 100%; }
.profile-card { width: 100%; max-width: 580px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-xl); overflow: hidden; box-shadow: 0 16px 64px rgba(0,0,0,0.35); }
.profile-body { padding: 28px 32px; position: relative; width: 100%; }
.profile-avatar-wrap { margin-top: 0; margin-bottom: 20px; display: flex; align-items: flex-end; gap: 20px; }
.profile-avatar, .profile-avatar-ph { width: 96px; height: 96px; border-radius: 50%; border: 3px solid var(--border); flex-shrink: 0; }
.profile-avatar { object-fit: cover; box-shadow: 0 4px 20px rgba(0,0,0,0.3); }
.profile-avatar-ph { background: linear-gradient(135deg, var(--accent), #a78bfa); display: flex; align-items: center; justify-content: center; font-size: 38px; font-weight: 800; color: white; box-shadow: 0 4px 20px rgba(0,0,0,0.3); }
.profile-name-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding-bottom: 6px; width: 100%; }
.profile-name { font-size: 22px; font-weight: 800; letter-spacing: -0.3px; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.profile-username { font-size: 14px; color: var(--text-secondary); display: flex; align-items: center; gap: 4px; width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.profile-status { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; font-weight: 600; margin-top: 4px; }
.profile-status.online { color: var(--success); }
.profile-status.offline { color: var(--text-muted); }
.profile-id-badge { display: inline-flex; align-items: center; gap: 5px; margin-top: 10px; padding: 4px 14px; border-radius: 20px; background: var(--bg); border: 1px solid var(--border-subtle); font-size: 12px; font-weight: 700; color: var(--text-muted); }
.profile-divider { height: 1px; background: var(--border); margin: 20px 0; width: 100%; }
.bio-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; gap: 10px; width: 100%; }
.bio-label { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 1px; color: var(--text-muted); }
.bio-edit-btn { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; font-weight: 600; color: var(--text-secondary); padding: 4px 12px; border-radius: var(--radius); transition: var(--transition); cursor: pointer; background: none; border: none; }
.bio-edit-btn:hover { color: var(--accent); background: var(--accent-subtle); }
.bio-text { font-size: 14px; color: var(--text-secondary); line-height: 1.6; white-space: pre-wrap; word-break: break-word; width: 100%; }
.bio-empty { font-size: 13px; color: var(--text-muted); font-style: italic; }
.profile-joined { display: flex; align-items: center; gap: 6px; margin-top: 16px; font-size: 12px; color: var(--text-muted); width: 100%; }

.settings-avatar-row { display: flex; align-items: center; gap: 20px; margin-bottom: 20px; width: 100%; min-width: 0; }
.settings-av, .settings-av-ph { width: 72px; height: 72px; border-radius: 50%; flex-shrink: 0; }
.settings-av { object-fit: cover; border: 2px solid var(--accent); box-shadow: 0 0 16px var(--accent-glow); }
.settings-av-ph { background: linear-gradient(135deg, var(--accent), #a78bfa); display: flex; align-items: center; justify-content: center; font-size: 28px; font-weight: 800; color: white; border: 2px solid var(--accent); box-shadow: 0 0 16px var(--accent-glow); }
.settings-av-info { min-width: 0; flex: 1; }
.av-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.welcome-banner { background: linear-gradient(135deg, rgba(124,107,245,0.12), rgba(167,139,250,0.05)); border: 1px solid rgba(124,107,245,0.15); border-radius: var(--radius-lg); padding: 32px 36px; margin-bottom: 28px; display: flex; align-items: center; justify-content: space-between; gap: 20px; position: relative; overflow: hidden; width: 100%; }
.welcome-text h2 { font-size: 22px; font-weight: 800; letter-spacing: -0.3px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.welcome-text p { font-size: 14px; color: var(--text-secondary); margin-top: 4px; }
.welcome-icon { width: 56px; height: 56px; border-radius: 16px; background: var(--accent-subtle); display: flex; align-items: center; justify-content: center; color: var(--accent); flex-shrink: 0; }

.back-link { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 600; color: var(--text-secondary); margin-bottom: 20px; transition: var(--transition); }
.back-link:hover { color: var(--accent); }

.bg-glow { position: fixed; width: 400px; height: 400px; border-radius: 50%; filter: blur(140px); opacity: 0.06; pointer-events: none; z-index: -1; }
.bg-glow.one { top: -100px; left: -100px; background: var(--accent); }
.bg-glow.two { bottom: -100px; right: -100px; background: #a78bfa; }

/* ─── Chat App Layout Styles ────────────────────────────── */
.chat-container {
    width: 100%;
    max-width: 860px;
    height: calc(100vh - var(--header-height) - 80px);
    margin: 0 auto;
    background: var(--surface);
    backdrop-filter: blur(24px);
    -webkit-backdrop-filter: blur(24px);
    border: 1px solid var(--border);
    border-radius: var(--radius-xl);
    display: flex;
    flex-direction: column;
    overflow: hidden;
    box-shadow: 0 20px 60px rgba(0,0,0,0.45);
}
.chat-header {
    padding: 16px 24px;
    background: rgba(14, 14, 18, 0.7);
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-shrink: 0;
}
.chat-header h2 {
    font-size: 16px;
    font-weight: 750;
    display: flex;
    align-items: center;
    gap: 8px;
    color: var(--text);
}
.chat-messages {
    flex: 1;
    overflow-y: auto;
    padding: 24px;
    display: flex;
    flex-direction: column;
    gap: 16px;
    scroll-behavior: smooth;
}
.chat-msg-row {
    display: flex;
    gap: 12px;
    align-items: flex-start;
    max-width: 85%;
}
.chat-msg-row.mine {
    align-self: flex-end;
    flex-direction: row-reverse;
}
.chat-av, .chat-av-ph {
    width: 36px;
    height: 36px;
    border-radius: 50%;
    flex-shrink: 0;
}
.chat-av { object-fit: cover; border: 1.5px solid var(--border); }
.chat-av-ph {
    background: linear-gradient(135deg, var(--accent), #a78bfa);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 13px;
    font-weight: 700;
    color: white;
}
.chat-bubble-wrap {
    display: flex;
    flex-direction: column;
    gap: 4px;
}
.chat-msg-row.mine .chat-bubble-wrap {
    align-items: flex-end;
}
.chat-meta {
    font-size: 11.5px;
    color: var(--text-muted);
    display: flex;
    align-items: center;
    gap: 6px;
}
.chat-meta .uname {
    font-weight: 650;
    color: var(--text-secondary);
}
.chat-bubble {
    padding: 12px 16px;
    border-radius: var(--radius-lg);
    font-size: 13.5px;
    line-height: 1.5;
    background: rgba(30, 30, 38, 0.7);
    border: 1px solid var(--border);
    color: var(--text);
    word-break: break-word;
    position: relative;
}
.chat-msg-row.mine .chat-bubble {
    background: var(--accent);
    color: white;
    border-color: transparent;
    border-bottom-right-radius: 4px;
}
.chat-msg-row:not(.mine) .chat-bubble {
    border-bottom-left-radius: 4px;
}
.chat-delete-btn {
    opacity: 0;
    transition: opacity 0.2s;
    font-size: 11px;
    color: var(--error);
    background: transparent;
    cursor: pointer;
    margin-top: 2px;
}
.chat-msg-row:hover .chat-delete-btn {
    opacity: 1;
}
.chat-input-bar {
    padding: 16px 20px;
    background: rgba(14, 14, 18, 0.85);
    border-top: 1px solid var(--border-subtle);
    display: flex;
    gap: 10px;
    align-items: center;
    flex-shrink: 0;
}
.chat-input {
    flex: 1;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 10px 16px;
    font-size: 14px;
    color: var(--text);
    outline: none;
    transition: var(--transition);
}
.chat-input:focus {
    border-color: var(--accent);
    background: var(--bg-hover);
    box-shadow: 0 0 0 3px var(--accent-glow);
}
.chat-send-btn {
    width: 42px;
    height: 42px;
    border-radius: var(--radius);
    background: var(--accent);
    color: white;
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    transition: var(--transition);
    flex-shrink: 0;
}
.chat-send-btn:hover {
    background: var(--accent-hover);
    transform: translateY(-1px);
}

/* ─── Games Specific Layout Styles ───────────────────────── */
.games-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 16px; width: 100%; }
.game-card {
    background: var(--surface); backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); border: 1px solid var(--border); border-radius: var(--radius-lg); padding: 24px; display: flex; flex-direction: column; gap: 14px; transition: var(--transition); position: relative; width: 100%; min-width: 0;
}
.game-card:hover { transform: translateY(-4px); border-color: var(--border-hover); background: var(--surface-hover); box-shadow: 0 12px 30px rgba(0,0,0,0.35); }
.game-title { font-size: 17px; font-weight: 800; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.game-meta { font-size: 12px; color: var(--text-secondary); display: flex; align-items: center; gap: 4px; }
.code-textarea { font-family: 'Courier New', Courier, monospace; min-height: 260px; background: rgba(0,0,0,0.3); color: #34d399; border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; font-size: 13px; line-height: 1.5; resize: vertical; outline: none; }
.code-textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); }

.progress-container { width: 100%; height: 6px; background: rgba(255,255,255,0.05); border-radius: 3px; overflow: hidden; margin-top: 8px; display: none; }
.progress-bar { width: 0%; height: 100%; background: var(--accent); transition: width 0.2s ease; }

.theater-container {
    position: fixed; inset: 0; background: #070709; z-index: 1000; display: flex; flex-direction: column; width: 100vw; height: 100vh; overflow: hidden;
}
.theater-top-bar {
    height: 48px; background: #0c0c10; border-bottom: 1px solid rgba(255,255,255,0.05); display: flex; align-items: center; justify-content: space-between; padding: 0 24px; flex-shrink: 0;
}
.theater-container.is-fullscreen .theater-top-bar { display: none !important; }
.theater-title { font-size: 14px; font-weight: 700; color: #ececef; }
.theater-actions { display: flex; align-items: center; gap: 8px; }
.theater-btn {
    background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.08); color: #a0a0ab; border-radius: 6px; padding: 6px 14px; font-size: 12px; font-weight: 600; transition: all 0.2s ease; display: inline-flex; align-items: center; gap: 6px;
}
.theater-btn:hover { background: rgba(255,255,255,0.08); color: #fff; border-color: rgba(255,255,255,0.15); }
.theater-viewport { flex: 1; display: flex; align-items: center; justify-content: center; background: #070709; position: relative; width: 100%; height: 100%; }
.theater-frame { width: 100%; height: 100%; border: none; background: transparent; display: block; margin: 0 auto; }

.game-loading-overlay {
    position: fixed; inset: 0; background: rgba(7, 7, 9, 0.85); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px);
    z-index: 9999; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px;
    opacity: 0; pointer-events: none; transition: opacity 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}
.game-loading-overlay.active { opacity: 1; pointer-events: auto; }
.spinner {
    width: 44px; height: 44px; border: 3.5px solid rgba(124, 107, 245, 0.15); border-top-color: var(--accent); border-radius: 50%; animation: spin 0.7s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }

@media (max-width: 768px) {
    .header-brand { display: none; }
    .header-toggle-btn {
        display: inline-flex; align-items: center; gap: 8px; font-size: 15px; font-weight: 800; color: var(--text); padding: 6px 12px; border-radius: var(--radius); background: var(--surface); border: 1px solid var(--border); transition: var(--transition);
    }
    .header-toggle-btn:hover { background: var(--bg-hover); border-color: var(--border-hover); }
    .header-toggle-btn svg { color: var(--accent); }
    
    .sidebar {
        transform: translateX(-100%); top: 0; height: 100vh; z-index: 98; background: rgba(14, 14, 18, 0.96); box-shadow: 15px 0 40px rgba(0, 0, 0, 0.7); border-right: 1px solid var(--border); padding-top: calc(var(--header-height) + 20px);
    }
    body.sidebar-open .sidebar { transform: translateX(0); }
    .page, .page-auth { margin-left: 0; padding: 20px 16px 40px; min-height: calc(100vh - var(--header-height)); height: auto; width: 100%; overflow-x: hidden; }
    .chat-container { height: calc(100vh - var(--header-height) - 40px); }
    .users-grid { grid-template-columns: 1fr; }
    .profile-body { padding: 24px 20px; }
    .panel { padding: 20px 16px; }
    .games-grid { grid-template-columns: 1fr; }
}
"""

# ─── Template Layers ─────────────────────────────────────────────
LAYOUT_HEAD = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{ title }} — MyApp</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <style>""" + BASE_CSS + """</style>
</head>
<body>
<div class="sidebar-overlay" onclick="toggleSidebarDrawer(false)"></div>
<div class="bg-glow one"></div>
<div class="bg-glow two"></div>

<div class="game-loading-overlay" id="gameLauncherOverlay">
    <div class="spinner"></div>
    <div style="font-size: 15px; font-weight: 700; color: #ececef; letter-spacing: -0.2px;">Launching Game Module...</div>
</div>
"""

FLASH_HTML = """
{% with messages = get_flashed_messages(with_categories=true) %}
{% if messages %}
<div class="flash-container">
    {% for category, message in messages %}
    <div class="flash {{ category }}">
        {% if category == 'success' %}""" + ICONS["check"] + """
        {% elif category == 'error' %}""" + ICONS["x"] + """
        {% elif category == 'warning' %}""" + ICONS["alert"] + """
        {% else %}""" + ICONS["sparkle"] + """{% endif %}
        {{ message }}
    </div>
    {% endfor %}
</div>
{% endif %}
{% endwith %}
"""

HEADER_LOGGED_IN = """
<header class="header">
    <a href="{{ url_for('home') }}" class="header-brand">""" + ICONS["sparkle"] + """ MyApp</a>
    <button class="header-toggle-btn" onclick="toggleSidebarMobile(event)">
        """ + ICONS["menu"] + """ MyApp
    </button>
    <div class="header-right">
        <a href="{{ url_for('profile') }}" class="header-user">
            {% if user.avatar_url %}
                <img src="{{ user.avatar_url }}" alt="" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';">
                <div class="ph-avatar" style="display:none;">{{ user.username[0]|upper }}</div>
            {% else %}
                <div class="ph-avatar">{{ user.username[0]|upper }}</div>
            {% endif %}
            <span class="uname">{{ user.username }}</span>
        </a>
    </div>
</header>
"""

HEADER_GUEST = """
<header class="header">
    <a href="/" class="header-brand">""" + ICONS["sparkle"] + """ MyApp</a>
    <div class="header-right">
        <a href="{{ url_for('login') }}">Log in</a>
        <a href="{{ url_for('signup') }}" class="btn-nav">Sign up</a>
    </div>
</header>
"""

SIDEBAR_TPL = """
<nav class="sidebar" id="appSidebar">
    <a href="{{ url_for('home') }}" class="sidebar-item {{ 'active' if active_page == 'home' }}">
        """ + ICONS["home"] + """ Home
    </a>
    <a href="{{ url_for('chat_page') }}" class="sidebar-item {{ 'active' if active_page == 'chat' }}">
        """ + ICONS["chat"] + """ Chat
    </a>
    <a href="{{ url_for('users_page') }}" class="sidebar-item {{ 'active' if active_page == 'users' }}">
        """ + ICONS["users"] + """ Users
    </a>
    <a href="{{ url_for('games_page') }}" class="sidebar-item {{ 'active' if active_page == 'games' }}">
        """ + ICONS["terminal"] + """ Games
    </a>
    <a href="{{ url_for('settings') }}" class="sidebar-item {{ 'active' if active_page == 'settings' }}">
        """ + ICONS["settings"] + """ Settings
    </a>
    <div class="sidebar-bottom">
        <a href="{{ url_for('logout') }}" class="sidebar-item">
            """ + ICONS["logout"] + """ Log out
        </a>
    </div>
</nav>
"""

LAYOUT_END = """
<script>
function toggleSidebarDrawer(open) {
    if (open) {
        document.body.classList.add('sidebar-open');
    } else {
        document.body.classList.remove('sidebar-open');
    }
}

function toggleSidebarMobile(event) {
    event.stopPropagation();
    const isOpen = document.body.classList.contains('sidebar-open');
    toggleSidebarDrawer(!isOpen);
}

function showGameLoadingScreen() {
    const overlay = document.getElementById('gameLauncherOverlay');
    if (overlay) {
        overlay.classList.add('active');
    }
}

setTimeout(() => {
    document.querySelectorAll('.flash').forEach(el => {
        el.style.transition = 'opacity 0.4s, transform 0.4s';
        el.style.opacity = '0';
        el.style.transform = 'translateY(-8px)';
        setTimeout(() => el.remove(), 400);
    });
}, 4000);
</script>
</body>
</html>
"""

# ─── Page Templates ───────────────────────────────────────────────
SIGNUP_TEMPLATE = (
    LAYOUT_HEAD + HEADER_GUEST + FLASH_HTML + """
<div class="page-auth">
    <div class="card">
        <div class="card-header">
            <div class="card-icon">""" + ICONS["user"] + """</div>
            <h1>Create Account</h1>
            <p>Sign up to get started</p>
        </div>
        <form method="POST">
            <div class="form-group">
                <label>""" + ICONS["user"] + """ Username</label>
                <input class="form-input" type="text" name="username" placeholder="Choose a username" required
                       value="{{ request.form.get('username', '') }}">
            </div>
            <div class="form-group">
                <label>""" + ICONS["lock"] + """ Password</label>
                <input class="form-input" type="password" name="password" placeholder="At least 6 characters" required>
            </div>
            <div class="form-group">
                <label>""" + ICONS["image"] + """ Profile Picture URL <span style="color:var(--text-muted); font-weight:400;">(Optional)</span></label>
                <input class="form-input" type="url" name="avatar_url" placeholder="https://example.com/image.png"
                       value="{{ request.form.get('avatar_url', '') }}">
            </div>
            <button type="submit" class="btn btn-primary btn-full">Create Account</button>
            <div class="form-footer">Already have an account? <a href="{{ url_for('login') }}">Log in</a></div>
        </form>
    </div>
</div>
""" + LAYOUT_END
)

LOGIN_TEMPLATE = (
    LAYOUT_HEAD + HEADER_GUEST + FLASH_HTML + """
<div class="page-auth">
    <div class="card">
        <div class="card-header">
            <div class="card-icon">""" + ICONS["lock"] + """</div>
            <h1>Welcome Back</h1>
            <p>Log in to your account</p>
        </div>
        <form method="POST">
            <div class="form-group">
                <label>""" + ICONS["user"] + """ Username</label>
                <input class="form-input" type="text" name="username" placeholder="Your username" required
                       value="{{ request.form.get('username', '') }}">
            </div>
            <div class="form-group">
                <label>""" + ICONS["lock"] + """ Password</label>
                <input class="form-input" type="password" name="password" placeholder="Your password" required>
            </div>
            <button type="submit" class="btn btn-primary btn-full">Log In</button>
            <div class="form-footer">Don't have an account? <a href="{{ url_for('signup') }}">Sign up</a></div>
        </form>
    </div>
</div>
""" + LAYOUT_END
)

HOME_TEMPLATE = (
    LAYOUT_HEAD + HEADER_LOGGED_IN + SIDEBAR_TPL + FLASH_HTML + """
<div class="page">
    <div class="welcome-banner">
        <div class="welcome-text">
            <h2>Welcome back, {{ user.username }}</h2>
            <p>Here's an overview of your account and the community.</p>
        </div>
        <div class="welcome-icon">""" + ICONS["sparkle"] + """</div>
    </div>
</div>
""" + LAYOUT_END
)

CHAT_TEMPLATE = (
    LAYOUT_HEAD + HEADER_LOGGED_IN + SIDEBAR_TPL + FLASH_HTML + """
<div class="page" style="padding-bottom: 20px;">
    <div class="chat-container">
        <div class="chat-header">
            <h2>""" + ICONS["chat"] + """ Community Chat</h2>
            <span style="font-size: 12px; color: var(--text-muted);">🟢 Live Sync</span>
        </div>
        
        <div class="chat-messages" id="chatMessages">
            <div style="text-align:center; padding: 40px; color: var(--text-muted); font-size: 13px;">
                Loading live chat messages...
            </div>
        </div>

        <form class="chat-input-bar" id="chatForm" onsubmit="handleChatSubmit(event)">
            <input type="text" id="chatInput" class="chat-input" placeholder="Type a message..." maxlength="500" autocomplete="off" required>
            <button type="submit" class="chat-send-btn" id="chatSendBtn" title="Send Message">
                """ + ICONS["send"] + """
            </button>
        </form>
    </div>
</div>

<script>
const currentUserId = "{{ user.id }}";
let isFirstLoad = true;

function formatTimestamp(isoStr) {
    if (!isoStr) return "";
    try {
        const d = new Date(isoStr);
        return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch(e) {
        return "";
    }
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

async function fetchMessages() {
    try {
        const res = await fetch('/api/chat/messages');
        if (!res.ok) return;
        const messages = await res.json();
        
        const container = document.getElementById('chatMessages');
        const shouldScroll = isFirstLoad || (container.scrollHeight - container.scrollTop <= container.clientHeight + 120);
        
        if (!messages || messages.length === 0) {
            container.innerHTML = '<div style="text-align:center; padding:40px; color:var(--text-muted); font-size:13px;">No messages yet. Start the conversation!</div>';
            return;
        }

        let html = '';
        messages.forEach(msg => {
            const isMine = String(msg.sender_id) === String(currentUserId);
            const timeStr = formatTimestamp(msg.timestamp);
            
            const avatarHtml = msg.sender_avatar 
                ? `<img src="${escapeHtml(msg.sender_avatar)}" class="chat-av" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';"><div class="chat-av-ph" style="display:none;">${msg.sender_username.charAt(0).toUpperCase()}</div>`
                : `<div class="chat-av-ph">${msg.sender_username.charAt(0).toUpperCase()}</div>`;

            const deleteBtn = isMine 
                ? `<button class="chat-delete-btn" onclick="deleteMessage('${msg.id}')">Delete</button>`
                : '';

            html += `
                <div class="chat-msg-row ${isMine ? 'mine' : ''}">
                    ${avatarHtml}
                    <div class="chat-bubble-wrap">
                        <div class="chat-meta">
                            <span class="uname">@${escapeHtml(msg.sender_username)}</span>
                            <span>${timeStr}</span>
                        </div>
                        <div class="chat-bubble">
                            ${escapeHtml(msg.message)}
                        </div>
                        ${deleteBtn}
                    </div>
                </div>
            `;
        });

        container.innerHTML = html;

        if (shouldScroll) {
            container.scrollTop = container.scrollHeight;
        }
        isFirstLoad = false;
    } catch (e) {
        console.error("Chat sync error", e);
    }
}

async function handleChatSubmit(e) {
    e.preventDefault();
    const input = document.getElementById('chatInput');
    const btn = document.getElementById('chatSendBtn');
    const msg = input.value.trim();
    if (!msg) return;

    input.disabled = true;
    btn.disabled = true;

    try {
        const res = await fetch('/api/chat/send', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ message: msg })
        });
        if (res.ok) {
            input.value = '';
            await fetchMessages();
            const container = document.getElementById('chatMessages');
            container.scrollTop = container.scrollHeight;
        }
    } catch(err) {
        alert("Failed to send message.");
    } finally {
        input.disabled = false;
        btn.disabled = false;
        input.focus();
    }
}

async function deleteMessage(msgId) {
    if (!confirm("Delete this message?")) return;
    try {
        const res = await fetch(`/api/chat/delete/${msgId}`, { method: 'POST' });
        if (res.ok) {
            fetchMessages();
        }
    } catch(e) {
        alert("Error deleting message");
    }
}

fetchMessages();
setInterval(fetchMessages, 3000);
</script>
""" + LAYOUT_END
)

PROFILE_TEMPLATE = (
    LAYOUT_HEAD + HEADER_LOGGED_IN + SIDEBAR_TPL + FLASH_HTML + """
<div class="page">
    <div class="page-header">
        <h1 style="font-size: 24px; font-weight: 800;">""" + ICONS["user"] + """ Profile</h1>
    </div>
    <div class="profile-card-wrapper">
        <div class="profile-card">
            <div class="profile-body">
                <div class="profile-avatar-wrap">
                    {% if user.avatar_url %}
                        <img src="{{ user.avatar_url }}" class="profile-avatar" alt="" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';">
                        <div class="profile-avatar-ph" style="display:none;">{{ user.username[0]|upper }}</div>
                    {% else %}
                        <div class="profile-avatar-ph">{{ user.username[0]|upper }}</div>
                    {% endif %}
                </div>
                <div class="profile-name-row">
                    <span class="profile-name">{{ user.username }}</span>
                    <span class="profile-id-badge" style="margin-top: 0; margin-left: 8px; padding: 2px 10px;">""" + ICONS["hash"] + """ ID #{{ user.id }}</span>
                </div>
                <div class="profile-username">""" + ICONS["at-sign"] + """ {{ user.username }}</div>
                {% if is_online(user.last_active) %}
                    <div class="profile-status online">""" + ICONS["circle-dot"] + """ Online</div>
                {% else %}
                    <div class="profile-status offline">""" + ICONS["circle-dot"] + """ Offline</div>
                {% endif %}
                <div class="profile-divider"></div>
                <div class="bio-header">
                    <span class="bio-label">About Me</span>
                    <button type="button" class="bio-edit-btn" onclick="toggleBioEdit()">""" + ICONS["edit"] + """ Edit</button>
                </div>
                <div id="bio-display-mode">
                    {% if user.bio %}
                        <div class="bio-text">{{ user.bio }}</div>
                    {% else %}
                        <div class="bio-empty">No bio yet. Click edit to add one.</div>
                    {% endif %}
                </div>
                <div id="bio-edit-mode" style="display: none;">
                    <form method="POST" action="{{ url_for('update_bio') }}">
                        <div class="form-group" style="margin-bottom: 10px;">
                            <textarea class="form-textarea" name="bio" placeholder="Tell people about yourself..." maxlength="300" style="min-height: 80px;">{{ user.bio or '' }}</textarea>
                        </div>
                        <div class="btn-group" style="margin-top: 0;">
                            <button type="submit" class="btn btn-primary" style="height: 36px; padding: 0 18px; font-size: 13px;">Save</button>
                            <button type="button" class="btn btn-secondary" onclick="toggleBioEdit()" style="height: 36px; padding: 0 18px; font-size: 13px;">Cancel</button>
                        </div>
                    </form>
                </div>
                <div class="profile-joined">""" + ICONS["calendar"] + """ Joined {{ user.created_at[:10] if user.created_at else 'N/A' }}</div>
            </div>
        </div>
    </div>
</div>
<script>
function toggleBioEdit() {
    const displayMode = document.getElementById('bio-display-mode');
    const editMode = document.getElementById('bio-edit-mode');
    if (displayMode.style.display === 'none') {
        displayMode.style.display = 'block';
        editMode.style.display = 'none';
    } else {
        displayMode.style.display = 'none';
        editMode.style.display = 'block';
        editMode.querySelector('textarea').focus();
    }
}
</script>
""" + LAYOUT_END
)

USER_PROFILE_TEMPLATE = (
    LAYOUT_HEAD + HEADER_LOGGED_IN + SIDEBAR_TPL + FLASH_HTML + """
<div class="page">
    <a href="{{ url_for('users_page') }}" class="back-link">""" + ICONS["arrow-left"] + """ Back to Users</a>
    <div class="profile-card-wrapper">
        <div class="profile-card">
            <div class="profile-body">
                <div class="profile-avatar-wrap">
                    {% if viewed_user.avatar_url %}
                        <img src="{{ viewed_user.avatar_url }}" class="profile-avatar" alt="" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';">
                        <div class="profile-avatar-ph" style="display:none;">{{ viewed_user.username[0]|upper }}</div>
                    {% else %}
                        <div class="profile-avatar-ph">{{ viewed_user.username[0]|upper }}</div>
                    {% endif %}
                </div>
                <div class="profile-name-row">
                    <span class="profile-name">{{ viewed_user.username }}</span>
                    <span class="profile-id-badge" style="margin-top: 0; margin-left: 8px; padding: 2px 10px;">""" + ICONS["hash"] + """ ID #{{ viewed_user.id }}</span>
                </div>
                <div class="profile-username">""" + ICONS["at-sign"] + """ {{ viewed_user.username }}</div>
                {% if is_online(viewed_user.last_active) %}
                    <div class="profile-status online">""" + ICONS["circle-dot"] + """ Online</div>
                {% else %}
                    <div class="profile-status offline">""" + ICONS["circle-dot"] + """ Offline</div>
                {% endif %}
                <div class="profile-divider"></div>
                <div class="bio-header">
                    <span class="bio-label">About Me</span>
                    {% if viewed_user.id == user.id %}
                        <button type="button" class="bio-edit-btn" onclick="toggleBioEdit()">""" + ICONS["edit"] + """ Edit</button>
                    {% endif %}
                </div>
                {% if viewed_user.id == user.id %}
                    <div id="bio-display-mode">
                        {% if viewed_user.bio %}
                            <div class="bio-text">{{ viewed_user.bio }}</div>
                        {% else %}
                            <div class="bio-empty">No bio yet. Click edit to add one.</div>
                        {% endif %}
                    </div>
                    <div id="bio-edit-mode" style="display: none;">
                        <form method="POST" action="{{ url_for('update_bio') }}">
                            <textarea class="form-textarea" name="bio" placeholder="Tell people about yourself..." maxlength="300" style="min-height: 80px;">{{ viewed_user.bio or '' }}</textarea>
                            <div class="btn-group" style="margin-top: 10px;">
                                <button type="submit" class="btn btn-primary" style="height: 36px;">Save</button>
                                <button type="button" class="btn btn-secondary" onclick="toggleBioEdit()" style="height: 36px;">Cancel</button>
                            </div>
                        </form>
                    </div>
                {% else %}
                    <div>
                        {% if viewed_user.bio %}
                            <div class="bio-text">{{ viewed_user.bio }}</div>
                        {% else %}
                            <div class="bio-empty">This user hasn't written a bio yet.</div>
                        {% endif %}
                    </div>
                {% endif %}
                <div class="profile-joined">""" + ICONS["calendar"] + """ Joined {{ viewed_user.created_at[:10] if viewed_user.created_at else 'N/A' }}</div>
            </div>
        </div>
    </div>
</div>
<script>
function toggleBioEdit() {
    const displayMode = document.getElementById('bio-display-mode');
    const editMode = document.getElementById('bio-edit-mode');
    if (displayMode.style.display === 'none') {
        displayMode.style.display = 'block';
        editMode.style.display = 'none';
    } else {
        displayMode.style.display = 'none';
        editMode.style.display = 'block';
        editMode.querySelector('textarea').focus();
    }
}
</script>
""" + LAYOUT_END
)

SETTINGS_TEMPLATE = (
    LAYOUT_HEAD + HEADER_LOGGED_IN + SIDEBAR_TPL + FLASH_HTML + """
<div class="page">
    <div class="page-header" style="margin-bottom: 24px;">
        <h1 style="font-size:24px; font-weight:800;">""" + ICONS["settings"] + """ Account Settings</h1>
        <p style="color:var(--text-secondary); font-size:14px;">Manage your profile image and customize your bio</p>
    </div>
    <div class="panel" style="max-width: 900px; margin: 0 auto;">
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 40px; width: 100%;">
            <div style="min-width: 0; width: 100%;">
                <div class="panel-title" style="margin-bottom: 16px;">""" + ICONS["image"] + """ Profile Picture (Image URL)</div>
                <div class="settings-avatar-row" style="margin-bottom: 24px;">
                    {% if user.avatar_url %}
                        <img src="{{ user.avatar_url }}" class="settings-av" alt="" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';">
                        <div class="settings-av-ph" style="display:none;">{{ user.username[0]|upper }}</div>
                    {% else %}
                        <div class="settings-av-ph">{{ user.username[0]|upper }}</div>
                    {% endif %}
                    <div class="settings-av-info">
                        <div class="av-name" style="font-size: 16px; font-weight: 750;">{{ user.username }}</div>
                        <div class="av-hint" style="font-size: 12px; color: var(--text-muted);">Paste any direct image link</div>
                    </div>
                </div>
                <form method="POST" action="{{ url_for('update_avatar') }}" style="margin-bottom: 32px; width: 100%;">
                    <div class="form-group" style="margin-bottom: 12px;">
                        <label style="font-size: 12.5px;">Image URL</label>
                        <input class="form-input" type="url" name="avatar_url" placeholder="https://example.com/photo.png" value="{{ user.avatar_url or '' }}" required>
                    </div>
                    <button type="submit" class="btn btn-primary btn-full" style="height: 38px;">Save Profile Image URL</button>
                </form>
            </div>
            <div style="min-width: 0; width: 100%;">
                <div class="panel-title" style="margin-bottom: 16px;">""" + ICONS["text"] + """ Profile Bio</div>
                <form method="POST" action="{{ url_for('update_bio') }}" style="margin-bottom: 36px; width: 100%;">
                    <div class="form-group" style="margin-bottom: 16px;">
                        <label style="font-size: 12.5px;">""" + ICONS["text"] + """ About Me</label>
                        <textarea class="form-textarea" name="bio" placeholder="Tell people about yourself..." maxlength="300" style="min-height: 80px; font-size: 13.5px; padding: 10px 12px;">{{ user.bio or '' }}</textarea>
                        <div class="form-hint" style="font-size: 11px;">Maximum 300 characters</div>
                    </div>
                    <button type="submit" class="btn btn-primary btn-full" style="height: 38px;">Update Bio</button>
                </form>
            </div>
        </div>
        <div style="height: 1px; background: var(--border-subtle); margin: 32px 0; width: 100%;"></div>
        <div style="display: flex; align-items: center; justify-content: space-between; gap: 20px; flex-wrap: wrap; width: 100%;">
            <div style="min-width: 0; flex: 1;">
                <div style="font-size:14px; font-weight:700; color:var(--error); display:flex; align-items:center; gap:6px;">""" + ICONS["alert"] + """ Danger Zone</div>
                <p style="font-size:12px; color:var(--text-secondary); margin-top:2px;">Permanently delete your account and profile data.</p>
            </div>
            <form method="POST" action="{{ url_for('delete_account') }}"
                  onsubmit="return confirm('Are you sure you want to delete your account? This cannot be undone.');">
                <button type="submit" class="btn btn-danger" style="height: 38px; padding: 0 16px;">""" + ICONS["trash"] + """ Delete Account</button>
            </form>
        </div>
    </div>
</div>
""" + LAYOUT_END
)

USERS_TEMPLATE = (
    LAYOUT_HEAD + HEADER_LOGGED_IN + SIDEBAR_TPL + FLASH_HTML + """
<div class="page">
    <div class="page-header" style="margin-bottom: 24px;">
        <h1 style="font-size:24px; font-weight:800;">""" + ICONS["users"] + """ Users</h1>
        <p style="color:var(--text-secondary); font-size:14px;">{{ users|length }} registered user{{ 's' if users|length != 1 }}</p>
    </div>
    {% if users %}
    <div class="users-grid">
        {% for u in users %}
        <div class="user-card" onclick="window.location.href='{{ url_for('view_user', user_id=u.id) }}'">
            <div style="position: relative; flex-shrink: 0; width: 64px; height: 64px;">
                {% if u.avatar_url %}
                    <img src="{{ u.avatar_url }}" class="avatar" style="width: 100%; height: 100%; margin: 0;" alt="" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';">
                    <div class="avatar-ph" style="display:none; width: 100%; height: 100%; margin: 0;">{{ u.username[0]|upper }}</div>
                {% else %}
                    <div class="avatar-ph" style="width: 100%; height: 100%; margin: 0;">{{ u.username[0]|upper }}</div>
                {% endif %}
                <div style="position: absolute; bottom: 0; right: 0; width: 14px; height: 14px; border-radius: 50%; border: 3px solid var(--bg-soft); background: {% if is_online(u.last_active) %}var(--success){% else %}var(--text-muted){% endif %};" title="{% if is_online(u.last_active) %}Online{% else %}Offline{% endif %}"></div>
            </div>
            <div class="user-details">
                <div class="user-name">
                    {{ u.username }}
                    {% if u.id == user.id %}<span class="you-badge" style="margin-left: 6px; font-size: 11px; padding: 2px 6px; background: var(--accent-subtle); color: var(--accent); border-radius: 4px;">You</span>{% endif %}
                </div>
                <div class="user-id">""" + ICONS["hash"] + """ ID #{{ u.id }}</div>
            </div>
            <div class="card-arrow">""" + ICONS["chevron-right"] + """</div>
        </div>
        {% endfor %}
    </div>
    {% else %}
    <div style="text-align:center; padding:60px 0;">
        <div style="width:56px;height:56px;border-radius:16px;background:rgba(255,255,255,0.04);display:flex;align-items:center;justify-content:center;margin:0 auto 14px;color:var(--text-muted);">""" + ICONS["users"] + """</div>
        <h3 style="font-size:18px;font-weight:700;color:var(--text-secondary);">No users yet</h3>
        <p style="font-size:13px;color:var(--text-muted);">Be the first to sign up!</p>
    </div>
    {% endif %}
</div>
""" + LAYOUT_END
)

GAMES_TEMPLATE = (
    LAYOUT_HEAD + HEADER_LOGGED_IN + SIDEBAR_TPL + FLASH_HTML + """
<div class="page">
    <div style="display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 24px; flex-wrap: wrap; width:100%;">
        <div class="page-header">
            <h1 style="font-size:24px; font-weight:800;">""" + ICONS["terminal"] + """ HTML Arcade</h1>
            <p style="color:var(--text-secondary); font-size:14px;">Play or deploy client-side HTML games built by the community</p>
        </div>
        <a href="{{ url_for('create_game_page') }}" class="btn btn-primary" style="height: 38px;">+ Deploy Game</a>
    </div>
    
    {% if games %}
    <div class="games-grid">
        {% for g in games %}
        <div class="game-card">
            <div style="min-width: 0; flex: 1;">
                <h3 class="game-title">{{ g.title }}</h3>
                <div class="game-meta" style="margin-top: 4px;">
                    <span>by @{{ g.creator_username }}</span>
                </div>
            </div>
            <div style="display:flex; gap:8px; margin-top: auto; width:100%; flex-wrap: wrap;">
                <a href="{{ url_for('play_game', game_id=g.id) }}" class="btn btn-secondary" onclick="showGameLoadingScreen()" style="flex:1; height:36px; font-size:12.5px;">Play Game</a>
                {% if g.creator_id|string == user.id|string %}
                    <a href="{{ url_for('edit_game_page', game_id=g.id) }}" class="btn btn-secondary" style="width:36px; height:36px; padding:0; display:flex; align-items:center; justify-content:center;">""" + ICONS["edit"] + """</a>
                    <form method="POST" action="{{ url_for('delete_game', game_id=g.id) }}" onsubmit="return confirm('Delete this game permanently?');">
                        <button type="submit" class="btn btn-danger" style="width:36px; height:36px; padding:0; display:flex; align-items:center; justify-content:center;">""" + ICONS["trash"] + """</button>
                    </form>
                {% endif %}
            </div>
        </div>
        {% endfor %}
    </div>
    {% else %}
    <div style="text-align:center; padding:60px 0; background: var(--surface); border-radius: var(--radius-lg); border: 1px solid var(--border);">
        <div style="width:56px;height:56px;border-radius:16px;background:rgba(255,255,255,0.04);display:flex;align-items:center;justify-content:center;margin:0 auto 14px;color:var(--text-muted);">""" + ICONS["terminal"] + """</div>
        <h3 style="font-size:18px;font-weight:700;color:var(--text-secondary);">Arcade is empty</h3>
        <p style="font-size:13px;color:var(--text-muted); margin-bottom: 16px;">Be the first one to create a game framework!</p>
        <a href="{{ url_for('create_game_page') }}" class="btn btn-primary" style="height: 36px; padding: 0 16px;">Create Game Framework</a>
    </div>
    {% endif %}
</div>
""" + LAYOUT_END
)

CREATE_GAME_TEMPLATE = (
    LAYOUT_HEAD + HEADER_LOGGED_IN + SIDEBAR_TPL + FLASH_HTML + """
<div class="page">
    <a href="{{ url_for('games_page') }}" class="back-link">""" + ICONS["arrow-left"] + """ Back to Arcade</a>
    <div class="page-header" style="margin-bottom: 24px;">
        <h1 style="font-size:24px; font-weight:800;">{% if is_edit %}Modify Game Details{% else %}Create New Game{% endif %}</h1>
        <p style="color:var(--text-secondary); font-size:14px;">Upload large files via chunk streaming or write source code directly</p>
    </div>
    
    <div class="panel" style="max-width: 800px; margin: 0 auto;">
        <form id="gameDeployForm" onsubmit="handleGameSubmit(event)">
            <input type="hidden" id="isEditInput" value="{{ 'true' if is_edit else 'false' }}">
            <input type="hidden" id="gameIdInput" value="{{ game.id if is_edit else '' }}">
            
            <div class="form-group">
                <label>Game Title</label>
                <input class="form-input" type="text" id="gameTitleInput" value="{{ game.title if is_edit else '' }}" placeholder="Give your custom game a name" required>
            </div>

            <div class="form-group">
                <label>Upload HTML Game File <span style="color:var(--text-muted); font-weight:400;">(Streams in 1MB chunks to bypass serverless limits)</span></label>
                <div class="file-upload" id="game-upload-area" style="padding: 24px 16px; margin-bottom: 8px; border: 2px dashed var(--border); border-radius: var(--radius); text-align: center; cursor: pointer;">
                    <input type="file" id="game-file-input" accept=".html,.htm" style="display:none;">
                    <div style="font-size: 13px; font-weight: 650;" id="uploadStatusText">Click to choose or drag an HTML file</div>
                </div>
                <div class="progress-container" id="progressContainer">
                    <div class="progress-bar" id="progressBar"></div>
                </div>
            </div>

            <div class="form-group">
                <label>HTML / JS Source Document <span style="color:var(--text-muted); font-weight:400;">(Manual text code under 2MB)</span></label>
                <textarea class="code-textarea" id="gameCodeArea" placeholder="<!-- Source text markup goes here -->">{{ game.html_code if is_edit else '' }}</textarea>
            </div>
            <button type="submit" id="submitBtn" class="btn btn-primary btn-full" style="height: 42px; margin-top: 8px;">{% if is_edit %}Save Configurations{% else %}Deploy New Instance{% endif %}</button>
        </form>
    </div>
</div>

<script>
let selectedFile = null;
const CHUNK_SIZE = 1 * 1024 * 1024; // 1MB chunks

document.addEventListener("DOMContentLoaded", function() {
    const gameFileInput = document.getElementById('game-file-input');
    const gameUploadArea = document.getElementById('game-upload-area');
    const gameTitleInput = document.getElementById('gameTitleInput');
    const uploadStatusText = document.getElementById('uploadStatusText');

    if (gameFileInput && gameUploadArea) {
        gameUploadArea.addEventListener('click', () => gameFileInput.click());
        gameFileInput.addEventListener('change', function() {
            const file = gameFileInput.files[0];
            if (!file) return;

            selectedFile = file;
            if (!gameTitleInput.value.trim()) {
                const cleanName = file.name.replace(/\.[^/.]+$/, "");
                gameTitleInput.value = cleanName.charAt(0).toUpperCase() + cleanName.slice(1);
            }
            uploadStatusText.textContent = `Selected: ${file.name} (${(file.size / (1024*1024)).toFixed(2)} MB)`;
            document.getElementById('gameCodeArea').value = '';
        });
    }
});

async function handleGameSubmit(e) {
    e.preventDefault();

    const title = document.getElementById('gameTitleInput').value.trim();
    const manualCode = document.getElementById('gameCodeArea').value.trim();
    const isEdit = document.getElementById('isEditInput').value === 'true';
    const gameId = document.getElementById('gameIdInput').value;
    const submitBtn = document.getElementById('submitBtn');
    const progressContainer = document.getElementById('progressContainer');
    const progressBar = document.getElementById('progressBar');
    const uploadStatusText = document.getElementById('uploadStatusText');

    if (!title) {
        alert("Please enter a game title.");
        return;
    }

    if (!selectedFile && !manualCode) {
        alert("Please choose an HTML file or enter source code.");
        return;
    }

    submitBtn.disabled = true;

    try {
        let uploadId = "";

        if (selectedFile) {
            progressContainer.style.display = 'block';
            uploadId = "upl_" + Date.now() + "_" + Math.random().toString(36).substring(2, 8);
            const totalChunks = Math.ceil(selectedFile.size / CHUNK_SIZE);

            for (let i = 0; i < totalChunks; i++) {
                const start = i * CHUNK_SIZE;
                const end = Math.min(selectedFile.size, start + CHUNK_SIZE);
                const blobSlice = selectedFile.slice(start, end);
                const chunkText = await blobSlice.text();

                uploadStatusText.textContent = `Uploading chunk ${i + 1} of ${totalChunks}...`;

                const chunkRes = await fetch('/api/games/upload-chunk', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        upload_id: uploadId,
                        chunk_index: i,
                        chunk_data: chunkText
                    })
                });

                if (!chunkRes.ok) {
                    alert("Chunk streaming error. Please try again.");
                    submitBtn.disabled = false;
                    progressContainer.style.display = 'none';
                    return;
                }

                const pct = Math.round(((i + 1) / totalChunks) * 100);
                progressBar.style.width = pct + '%';
            }
        }

        uploadStatusText.textContent = 'Finalizing deployment...';

        const deployEndpoint = isEdit ? `/api/games/edit/${gameId}` : '/api/games/create';
        const finalRes = await fetch(deployEndpoint, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                title: title,
                upload_id: uploadId,
                html_code: manualCode
            })
        });

        const data = await finalRes.json();
        if (finalRes.ok && data.status === 'success') {
            window.location.href = '/games';
        } else {
            alert(data.error || "Failed to deploy game.");
            submitBtn.disabled = false;
        }
    } catch(err) {
        console.error(err);
        alert("An error occurred while deploying the game.");
        submitBtn.disabled = false;
    }
}
</script>
""" + LAYOUT_END
)

PLAY_GAME_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{ game.title }} — Arcade Playroom</title>
    <style>""" + BASE_CSS + """</style>
</head>
<body style="background: #070709;">

<div class="theater-container" id="theaterContainer">
    <div class="theater-top-bar" id="theaterTopBar">
        <div class="theater-title">{{ game.title }}</div>
        <div class="theater-actions">
            <button class="theater-btn" onclick="toggleTheaterFullscreen()">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"/></svg>
                Fullscreen
            </button>
            <a href="javascript:void(0);" onclick="exitTheater()" class="theater-btn" style="color: #ececef; font-weight: 700;">
                ← Exit View
            </a>
        </div>
    </div>
    <div class="theater-viewport">
        <iframe class="theater-frame" id="arcadeFrame" sandbox="allow-scripts allow-same-origin allow-pointer-lock" allow="fullscreen; pointer-lock; autoplay"></iframe>
    </div>
</div>

<script>
document.addEventListener("DOMContentLoaded", async function() {
    try {
        const res = await fetch("/api/games/code/{{ game.id }}");
        if (res.ok) {
            const data = await res.json();
            const frame = document.getElementById("arcadeFrame");
            frame.srcdoc = data.html_code || "";
        }
    } catch(e) {
        console.error("Failed to load game markup", e);
    }
});

function toggleTheaterFullscreen() {
    const container = document.getElementById('theaterContainer');
    if (!document.fullscreenElement) {
        if (container.requestFullscreen) {
            container.requestFullscreen();
        }
    } else {
        if (document.exitFullscreen) {
            document.exitFullscreen();
        }
    }
}
function exitTheater() {
    if (document.fullscreenElement) {
        document.exitFullscreen();
    }
    window.location.href = "{{ url_for('games_page') }}";
}
</script>
</body>
</html>
"""

# ─── Routes ──────────────────────────────────────────────────────
@app.route("/")
def index():
    if get_current_user():
        return redirect(url_for("home"))
    return redirect(url_for("login"))

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if get_current_user():
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        avatar_url = request.form.get("avatar_url", "").strip()

        if not username or not password:
            flash("Username and password are required.", "error")
            return render_template_string(SIGNUP_TEMPLATE, title="Sign Up")

        if len(username) < 3 or len(username) > 20:
            flash("Username must be 3–20 characters.", "error")
            return render_template_string(SIGNUP_TEMPLATE, title="Sign Up")

        if len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
            return render_template_string(SIGNUP_TEMPLATE, title="Sign Up")

        if get_user_by_username(username):
            flash("Username already taken.", "error")
            return render_template_string(SIGNUP_TEMPLATE, title="Sign Up")

        new_user = create_user(username, hash_password(password), avatar_url, "")
        if new_user:
            session["user_id"] = new_user["id"]
            flash("Account created successfully!", "success")
            return redirect(url_for("home"))
        else:
            flash("Database error creating user.", "error")

    return render_template_string(SIGNUP_TEMPLATE, title="Sign Up")

@app.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user():
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)
        if user and verify_password(user.get("password_hash", ""), password):
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("home"))
        else:
            flash("Invalid username or password.", "error")

    return render_template_string(LOGIN_TEMPLATE, title="Log In")

@app.route("/logout")
def logout():
    session.clear()
    flash("You've been logged out.", "info")
    return redirect(url_for("login"))

@app.route("/home")
@login_required
def home():
    user = get_current_user()
    return render_template_string(HOME_TEMPLATE, title="Home", user=user, active_page="home")

# ─── Chat App Routes ──────────────────────────────────────────────
@app.route("/chat")
@login_required
def chat_page():
    user = get_current_user()
    return render_template_string(CHAT_TEMPLATE, title="Chat", user=user, active_page="chat")

@app.route("/api/chat/messages")
@login_required
def api_chat_messages():
    messages = get_recent_chat_messages(100)
    return jsonify(messages)

@app.route("/api/chat/send", methods=["POST"])
@login_required
def api_chat_send():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    message = data.get("message", "").strip()

    if not message:
        return jsonify({"error": "Message cannot be empty."}), 400

    if len(message) > 500:
        message = message[:500]

    msg = send_chat_message(
        sender_id=user["id"],
        sender_username=user["username"],
        sender_avatar=user.get("avatar_url", ""),
        message=message
    )
    if msg:
        return jsonify({"status": "success", "message": msg})
    return jsonify({"error": "Failed to send message."}), 500

@app.route("/api/chat/delete/<message_id>", methods=["POST"])
@login_required
def api_chat_delete(message_id):
    user = get_current_user()
    raw = db.reference(f"chat_messages/{message_id}").get()
    if not raw or not isinstance(raw, dict):
        return jsonify({"error": "Message not found"}), 404

    if str(raw.get("sender_id")) != str(user["id"]):
        return jsonify({"error": "Unauthorized"}), 403

    delete_chat_message_by_id(message_id)
    return jsonify({"status": "success"})

# ─── Profile & User Routes ────────────────────────────────────────
@app.route("/profile")
@login_required
def profile():
    user = get_current_user()
    return render_template_string(PROFILE_TEMPLATE, title="Profile", user=user, active_page="profile")

@app.route("/user/<user_id>")
@login_required
def view_user(user_id):
    user = get_current_user()
    viewed_user = get_user_by_id(user_id)
    if not viewed_user:
        flash("User not found.", "error")
        return redirect(url_for("users_page"))
    return render_template_string(USER_PROFILE_TEMPLATE, title=viewed_user["username"], user=user, viewed_user=viewed_user, active_page="users")

@app.route("/users")
@login_required
def users_page():
    user = get_current_user()
    users = get_all_users()
    return render_template_string(USERS_TEMPLATE, title="Users", user=user, active_page="users", users=users)

@app.route("/settings")
@login_required
def settings():
    user = get_current_user()
    return render_template_string(SETTINGS_TEMPLATE, title="Settings", user=user, active_page="settings")

@app.route("/update-avatar", methods=["POST"])
@login_required
def update_avatar():
    avatar_url = request.form.get("avatar_url", "").strip()
    update_user_field(session["user_id"], "avatar_url", avatar_url)
    flash("Profile picture URL updated!", "success")
    return redirect(url_for("settings"))

@app.route("/update-bio", methods=["POST"])
@login_required
def update_bio():
    bio = request.form.get("bio", "").strip()
    if len(bio) > 300:
        bio = bio[:300]
    update_user_field(session["user_id"], "bio", bio)
    flash("Bio updated!", "success")
    return redirect(request.referrer or url_for("settings"))

@app.route("/delete-account", methods=["POST"])
@login_required
def delete_account():
    delete_user_by_id(session["user_id"])
    session.clear()
    flash("Account deleted.", "info")
    return redirect(url_for("login"))

# ─── Games Active Routes ──────────────────────────────────────────
@app.route("/games")
@login_required
def games_page():
    user = get_current_user()
    games = get_all_games()
    return render_template_string(GAMES_TEMPLATE, title="Arcade", user=user, games=games, active_page="games")

@app.route("/api/games/upload-chunk", methods=["POST"])
@login_required
def upload_game_chunk():
    data = request.get_json(silent=True) or {}
    upload_id = data.get("upload_id")
    chunk_index = data.get("chunk_index")
    chunk_data = data.get("chunk_data", "")

    if not upload_id or chunk_index is None:
        return jsonify({"error": "Invalid chunk headers"}), 400

    try:
        db.reference(f"upload_chunks/{upload_id}/{chunk_index}").set(chunk_data)
        return jsonify({"status": "success", "chunk_index": chunk_index})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/games/code/<game_id>")
@login_required
def api_get_game_code(game_id):
    game = get_game_by_id(game_id)
    if not game:
        return jsonify({"error": "Game not found"}), 404
    return jsonify({"title": game.get("title"), "html_code": game.get("html_code", "")})

@app.route("/api/games/create", methods=["POST"])
@login_required
def api_create_game():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    title = data.get("title", "").strip()
    upload_id = data.get("upload_id", "").strip()
    html_code = data.get("html_code", "").strip()

    if upload_id:
        chunks_ref = db.reference(f"upload_chunks/{upload_id}")
        chunks_raw = chunks_ref.get()
        if chunks_raw:
            if isinstance(chunks_raw, list):
                html_code = "".join([c for c in chunks_raw if c is not None])
            elif isinstance(chunks_raw, dict):
                sorted_indices = sorted(chunks_raw.keys(), key=lambda x: int(x))
                html_code = "".join([chunks_raw[k] for k in sorted_indices])
            chunks_ref.delete()

    if not title or not html_code:
        return jsonify({"error": "Title and HTML source code cannot be empty."}), 400

    new_game = create_game(title, html_code, user["id"], user["username"])
    if new_game:
        return jsonify({"status": "success", "game_id": new_game["id"]})
    return jsonify({"error": "Failed to create game."}), 500

@app.route("/api/games/edit/<game_id>", methods=["POST"])
@login_required
def api_edit_game(game_id):
    user = get_current_user()
    game = get_game_by_id(game_id)
    if not game:
        return jsonify({"error": "Game not found"}), 404

    if str(game.get("creator_id")) != str(user["id"]):
        return jsonify({"error": "Unauthorized"}), 403

    data = request.get_json(silent=True) or {}
    title = data.get("title", "").strip()
    upload_id = data.get("upload_id", "").strip()
    html_code = data.get("html_code", "").strip()

    if upload_id:
        chunks_ref = db.reference(f"upload_chunks/{upload_id}")
        chunks_raw = chunks_ref.get()
        if chunks_raw:
            if isinstance(chunks_raw, list):
                html_code = "".join([c for c in chunks_raw if c is not None])
            elif isinstance(chunks_raw, dict):
                sorted_indices = sorted(chunks_raw.keys(), key=lambda x: int(x))
                html_code = "".join([chunks_raw[k] for k in sorted_indices])
            chunks_ref.delete()

    if not title or not html_code:
        return jsonify({"error": "Title and HTML source code cannot be empty."}), 400

    updated = update_game_fields(game_id, {"title": title, "html_code": html_code})
    if updated:
        return jsonify({"status": "success"})
    return jsonify({"error": "Failed to update game."}), 500

@app.route("/games/new")
@login_required
def create_game_page():
    user = get_current_user()
    return render_template_string(CREATE_GAME_TEMPLATE, title="Deploy Game", user=user, is_edit=False, active_page="games")

@app.route("/games/edit/<game_id>")
@login_required
def edit_game_page(game_id):
    user = get_current_user()
    game = get_game_by_id(game_id)
    if not game:
        flash("Game configuration row not found.", "error")
        return redirect(url_for("games_page"))

    if str(game.get("creator_id")) != str(user["id"]):
        flash("Unauthorized code configuration access.", "error")
        return redirect(url_for("games_page"))

    return render_template_string(CREATE_GAME_TEMPLATE, title="Modify Deployment", user=user, game=game, is_edit=True, active_page="games")

@app.route("/games/play/<game_id>")
@login_required
def play_game(game_id):
    user = get_current_user()
    game = get_game_by_id(game_id)
    if not game:
        flash("Game configuration not found.", "error")
        return redirect(url_for("games_page"))
    return render_template_string(PLAY_GAME_TEMPLATE, title=game.get("title", "Game"), user=user, game=game, active_page="games")

@app.route("/games/delete/<game_id>", methods=["POST"])
@login_required
def delete_game(game_id):
    user = get_current_user()
    game = get_game_by_id(game_id)
    if not game:
        flash("Game not found.", "error")
        return redirect(url_for("games_page"))
        
    if str(game.get("creator_id")) != str(user["id"]):
        flash("Unauthorized deletion request.", "error")
        return redirect(url_for("games_page"))
        
    delete_game_by_id(game_id)
    flash("Game removed from arcade database.", "info")
    return redirect(url_for("games_page"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
