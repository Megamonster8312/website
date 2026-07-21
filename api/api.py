import os
import uuid
import hashlib
import datetime
import sys
from functools import wraps
from flask import (
    Flask, render_template_string, request, redirect,
    url_for, session, flash, jsonify, g
)
from werkzeug.utils import secure_filename
from supabase import create_client, Client

# ─── Config & Initialization ─────────────────────────────────────
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "premium_purple_glassmorphism_secret_key_2026")

ALLOWED_AVATAR_EXTENSIONS = {"png"}
ALLOWED_GAME_EXTENSIONS = {"html", "htm"}

# Connect to Supabase
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")

supabase: Client = None
if SUPABASE_URL and SUPABASE_KEY:
    try:
        supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
    except Exception as e:
        print(f"CRITICAL: Failed to initialize Supabase client: {e}", file=sys.stderr)
        supabase = None

# In-memory session store for game upload chunk streams
GAME_UPLOAD_BUFFERS = {}

# ─── Helpers & High-Performance Data Layer ──────────────────────
def hash_password(password):
    salt = "flaskapp_salt_2024"
    return hashlib.sha256((salt + password).encode()).hexdigest()

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_AVATAR_EXTENSIONS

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
    """Memoized per-request user lookup to avoid redundant database roundtrips."""
    if "user_id" not in session or not supabase:
        return None
    if not hasattr(g, "current_user"):
        try:
            uid = str(session["user_id"])
            res = supabase.table("users").select("*").eq("id", uid).execute()
            g.current_user = res.data[0] if res.data else None
        except Exception as e:
            print(f"Error fetching current user: {e}", file=sys.stderr)
            g.current_user = None
    return g.current_user

def get_user_by_id(user_id):
    if supabase:
        try:
            res = supabase.table("users").select("*").eq("id", str(user_id)).execute()
            return res.data[0] if res.data else None
        except Exception as e:
            print(f"Error fetching user by ID: {e}", file=sys.stderr)
            return None
    return None

def update_user_field(user_id, field, value):
    if supabase:
        try:
            supabase.table("users").update({field: value}).eq("id", str(user_id)).execute()
            return True
        except Exception as e:
            print(f"Error updating user field: {e}", file=sys.stderr)
            return False
    return False

def delete_user_by_id(user_id):
    if supabase:
        try:
            supabase.table("users").delete().eq("id", str(user_id)).execute()
        except Exception as e:
            print(f"Error deleting user: {e}", file=sys.stderr)

def create_user(username, password_hash, avatar_filename=None, bio=""):
    if supabase:
        try:
            user_data = {
                "username": username,
                "password_hash": password_hash,
                "avatar_filename": avatar_filename,
                "bio": bio
            }
            res = supabase.table("users").insert(user_data).execute()
            return res.data[0] if res.data else None
        except Exception as e:
            print(f"Error creating user row: {e}", file=sys.stderr)
            return None
    return None

def get_all_users():
    if supabase:
        try:
            res = supabase.table("users").select("id, username, avatar_filename, last_active, bio, created_at").order("id").execute()
            return res.data if res.data else []
        except Exception as e:
            print(f"Error fetching all users: {e}", file=sys.stderr)
            return []
    return []

def get_user_by_username(username):
    if supabase:
        try:
            res = supabase.table("users").select("*").eq("username", username).execute()
            return res.data[0] if res.data else None
        except Exception as e:
            print(f"Error fetching username: {e}", file=sys.stderr)
            return None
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

def get_avatar_url(filename):
    if filename and supabase:
        try:
            return supabase.storage.from_("avatars").get_public_url(filename)
        except Exception as e:
            print(f"Error fetching storage avatar URL: {e}", file=sys.stderr)
            return None
    return None

# ─── Optimized Games Data Layer Handling ──────────────────────
def create_game(title, html_code, creator_id, creator_username):
    if supabase:
        try:
            game_data = {
                "title": title,
                "html_code": html_code,
                "creator_id": str(creator_id),
                "creator_username": creator_username
            }
            res = supabase.table("games").insert(game_data).execute()
            return res.data[0] if res.data else None
        except Exception as e:
            print(f"DATABASE INSERTION CRASH: {e}", file=sys.stderr)
            return None
    return None

def get_all_games():
    """Fetches list of games excluding high-payload HTML code to maximize page loading speed."""
    if supabase:
        try:
            res = supabase.table("games").select("id, title, creator_id, creator_username, created_at").order("created_at", desc=True).execute()
            return res.data if res.data else []
        except Exception as e:
            print(f"Error pulling arcade database rows: {e}", file=sys.stderr)
            return []
    return []

def get_game_by_id(game_id):
    if supabase:
        try:
            res = supabase.table("games").select("*").eq("id", game_id).execute()
            return res.data[0] if res.data else None
        except Exception as e:
            print(f"Error loading single game details: {e}", file=sys.stderr)
            return None
    return None

def update_game_fields(game_id, update_data):
    if supabase:
        try:
            res = supabase.table("games").update(update_data).eq("id", game_id).execute()
            return res.data[0] if res.data else None
        except Exception as e:
            print(f"Error updating game payload: {e}", file=sys.stderr)
            return None
    return None

def delete_game_by_id(game_id):
    if supabase:
        try:
            supabase.table("games").delete().eq("id", game_id).execute()
        except Exception as e:
            print(f"Error deleting arcade game row: {e}", file=sys.stderr)
            pass

@app.before_request
def update_last_active():
    if "user_id" in session:
        now = datetime.datetime.utcnow().isoformat()
        update_user_field(session["user_id"], "last_active", now)

@app.context_processor
def utility_processor():
    return dict(is_online=is_online, get_avatar_url=get_avatar_url)

# ─── SVG Icons ───────────────────────────────────────────────────
ICONS = {
    "home": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
    "users": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    "user": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>',
    "settings": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/></svg>',
    "logout": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>',
    "lock": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>',
    "key": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2.586 17.414A2 2 0 0 0 2 18.828V21a1 1 0 0 0 1 1h3a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h1a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h.172a2 2 0 0 0 1.414-.586l.814-.814a6.5 6.5 0 1 0-4-4z"/><circle cx="16.5" cy="7.5" r=".5" fill="currentColor"/></svg>',
    "camera": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/></svg>',
    "upload": '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>',
    "edit": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/></svg>',
    "trash": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>',
    "calendar": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/></svg>',
    "hash": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="9" x2="20" y2="9"/><line x1="4" y1="15" x2="20" y2="15"/><line x1="10" y1="3" x2="8" y2="21"/><line x1="16" y1="3" x2="14" y2="21"/></svg>',
    "shield": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/></svg>',
    "alert": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    "x": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
    "check": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>',
    "arrow-left": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>',
    "chevron-right": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"/></svg>',
    "sparkle": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/></svg>',
    "bar-chart": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="20" x2="12" y2="10"/><line x1="18" y1="20" x2="18" y2="4"/><line x1="6" y1="20" x2="6" y2="16"/></svg>',
    "image": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/></svg>',
    "at-sign": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-4 8"/></svg>',
    "text": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 6.1H3"/><path d="M21 12.1H3"/><path d="M15.1 18H3"/></svg>',
    "circle-dot": '<svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor" stroke="none"><circle cx="12" cy="12" r="12"/></svg>',
    "menu": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="6" x2="20" y2="6"/><line x1="4" y1="18" x2="20" y2="18"/></svg>',
    "terminal": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>'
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
    --success-subtle: rgba(52, 211, 153, 0.12);
    --error: #f87171;
    --error-subtle: rgba(248, 113, 113, 0.12);
    --warning: #fbbf24;
    --warning-subtle: rgba(251, 191, 36, 0.12);
    --info: #60a5fa;
    --info-subtle: rgba(96, 165, 250, 0.12);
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
.form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; width: 100%; }
.form-footer { text-align: center; margin-top: 24px; font-size: 13.5px; color: var(--text-secondary); }
.form-footer a { color: var(--accent); font-weight: 600; }
.form-footer a:hover { text-decoration: underline; color: var(--accent-hover); }

.file-upload { position: relative; border: 2px dashed var(--border); border-radius: var(--radius); padding: 32px; text-align: center; cursor: pointer; background: var(--bg-input); transition: var(--transition); width: 100%; overflow: hidden; }
.file-upload:hover { border-color: var(--accent); background: rgba(124,107,245,0.04); }
.file-upload.dragover { border-style: solid; border-color: var(--accent); background: rgba(124,107,245,0.08); }
.file-upload input[type="file"] { position: absolute; inset: 0; opacity: 0; cursor: pointer; width: 100%; }
.upload-icon-wrap { width: 44px; height: 44px; border-radius: 10px; background: var(--accent-subtle); display: flex; align-items: center; justify-content: center; margin: 0 auto 12px; color: var(--accent); }
.upload-text { font-size: 13px; font-weight: 650; }
.upload-hint { font-size: 11px; color: var(--text-muted); margin-top: 4px; }
.file-preview { display: none; align-items: center; gap: 12px; margin-top: 12px; padding: 10px 12px; background: var(--bg-hover); border: 1px solid var(--border); border-radius: var(--radius); width: 100%; }
.file-preview img { width: 44px; height: 44px; border-radius: var(--radius); object-fit: cover; }
.file-preview .file-name { font-size: 13px; font-weight: 500; flex: 1; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.remove-file { width: 28px; height: 28px; border-radius: 50%; background: rgba(248,113,113,0.12); color: var(--error); display: flex; align-items: center; justify-content: center; transition: var(--transition); }
.remove-file:hover { background: var(--error); color: white; }

.btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; height: 42px; padding: 0 22px; border-radius: var(--radius); font-size: 13.5px; font-weight: 650; transition: all var(--transition); white-space: nowrap; max-width: 100%; }
.btn-full { width: 100%; }
.btn-primary { background: var(--accent); color: white; box-shadow: 0 4px 12px var(--accent-glow); }
.btn-primary:hover { background: var(--accent-hover); transform: translateY(-1px); }
.btn-danger { background: rgba(248,113,113,0.1); color: var(--error); border: 1px solid rgba(248,113,113,0.15); }
.btn-danger:hover { background: rgba(248,113,113,0.22); }
.btn-secondary { background: var(--bg-input); color: var(--text-secondary); border: 1px solid var(--border); }
.btn-secondary:hover { background: var(--bg-hover); color: var(--text); border-color: var(--border-hover); }
.btn-group { display: flex; gap: 10px; margin-top: 8px; flex-wrap: wrap; }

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
.profile-card { width: 100%; max-width: 580px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-xl); overflow: hidden; box-shadow: 0 16px 64px rgba(0,0,0,0.35), 0 0 0 1px rgba(255,255,255,0.02) inset; }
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
.profile-status.online svg { fill: var(--success); }
.profile-status.offline { color: var(--text-muted); }
.profile-status.offline svg { fill: var(--text-muted); }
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
.welcome-banner::before { content: ''; position: absolute; top: -40%; right: -5%; width: 250px; height: 250px; background: radial-gradient(circle, rgba(124,107,245,0.12), transparent 70%); border-radius: 50%; pointer-events: none; }
.welcome-text { position: relative; z-index: 1; min-width: 0; }
.welcome-text h2 { font-size: 22px; font-weight: 800; letter-spacing: -0.3px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.welcome-text p { font-size: 14px; color: var(--text-secondary); margin-top: 4px; }
.welcome-icon { width: 56px; height: 56px; border-radius: 16px; background: var(--accent-subtle); display: flex; align-items: center; justify-content: center; color: var(--accent); flex-shrink: 0; position: relative; z-index: 1; }

.back-link { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 600; color: var(--text-secondary); margin-bottom: 20px; transition: var(--transition); }
.back-link:hover { color: var(--accent); }

.bg-glow { position: fixed; width: 400px; height: 400px; border-radius: 50%; filter: blur(140px); opacity: 0.06; pointer-events: none; z-index: -1; }
.bg-glow.one { top: -100px; left: -100px; background: var(--accent); }
.bg-glow.two { bottom: -100px; right: -100px; background: #a78bfa; }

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

/* Progress Bar for Chunk Uploading */
.progress-container { width: 100%; height: 6px; background: rgba(255,255,255,0.05); border-radius: 3px; overflow: hidden; margin-top: 8px; display: none; }
.progress-bar { width: 0%; height: 100%; background: var(--accent); transition: width 0.2s ease; }

/* Immersive Play Layout Architecture */
.theater-container {
    position: fixed; inset: 0; background: #070709; z-index: 1000; display: flex; flex-direction: column; width: 100vw; height: 100vh; overflow: hidden;
}
.theater-top-bar {
    height: 48px; background: #0c0c10; border-bottom: 1px solid rgba(255,255,255,0.05); display: flex; align-items: center; justify-content: space-between; padding: 0 24px; flex-shrink: 0; transition: all 0.2s ease;
}
.theater-container.is-fullscreen .theater-top-bar {
    display: none !important;
}
.theater-title { font-size: 14px; font-weight: 700; color: #ececef; letter-spacing: -0.1px; }
.theater-actions { display: flex; align-items: center; gap: 8px; }
.theater-btn {
    background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.08); color: #a0a0ab; border-radius: 6px; padding: 6px 14px; font-size: 12px; font-weight: 600; transition: all 0.2s ease; display: inline-flex; align-items: center; gap: 6px;
}
.theater-btn:hover { background: rgba(255,255,255,0.08); color: #fff; border-color: rgba(255,255,255,0.15); }
.theater-viewport {
    flex: 1; display: flex; align-items: center; justify-content: center; padding: 0; background: #070709; position: relative; width: 100%; height: 100%;
}
.theater-frame {
    width: 100%; height: 100%; border: none; background: transparent; display: block; margin: 0 auto;
}

/* Glassmorphism Global Game Launcher Overlay */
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

/* ─── Responsive & Height Correction ──────── */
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
    .form-row { grid-template-columns: 1fr; }
    .welcome-banner { flex-direction: column; text-align: center; padding: 24px 20px; }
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

<!-- Instant Launch Loader Overlay -->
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
            {% if user.avatar_filename %}
                <img src="{{ get_avatar_url(user.avatar_filename) }}" alt="" loading="eager">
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

FILE_UPLOAD_JS = """
<script>
const fileInput = document.getElementById('avatar-input');
const uploadArea = document.getElementById('file-upload-area');
const preview = document.getElementById('file-preview');
const previewImg = document.getElementById('preview-img');
const fileName = document.getElementById('file-name');
const removeBtn = document.getElementById('remove-file');
if (fileInput) {
    fileInput.addEventListener('change', handleFile);
    ['dragenter','dragover'].forEach(e =>
        uploadArea.addEventListener(e, ev => { ev.preventDefault(); uploadArea.classList.add('dragover'); }));
    ['dragleave','drop'].forEach(e =>
        uploadArea.addEventListener(e, ev => { ev.preventDefault(); uploadArea.classList.remove('dragover'); }));
}
function handleFile() {
    const file = fileInput.files[0];
    if (file) {
        if (!file.name.toLowerCase().endsWith('.png')) { alert('Only PNG files are allowed.'); fileInput.value=''; return; }
        const reader = new FileReader();
        reader.onload = e => { previewImg.src=e.target.result; fileName.textContent=file.name; preview.style.display='flex'; uploadArea.style.display='none'; };
        reader.readAsDataURL(file);
    }
}
if (removeBtn) removeBtn.addEventListener('click', () => { fileInput.value=''; preview.style.display='none'; uploadArea.style.display='block'; });
</script>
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
        <form method="POST" enctype="multipart/form-data">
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
                <label>""" + ICONS["camera"] + """ Profile Picture <span style="color:var(--text-muted); font-weight:400;">(PNG, max 5 MB)</span></label>
                <div class="file-upload" id="file-upload-area">
                    <input type="file" name="avatar" id="avatar-input" accept=".png,image/png">
                    <div class="upload-icon-wrap">""" + ICONS["upload"] + """</div>
                    <div class="upload-text">Click or drag to upload</div>
                    <div class="upload-hint">Optional — you can add one later</div>
                </div>
                <div class="file-preview" id="file-preview">
                    <img id="preview-img" src="" alt="">
                    <span class="file-name" id="file-name"></span>
                    <button type="button" class="remove-file" id="remove-file">""" + ICONS["x"] + """</button>
                </div>
            </div>
            <button type="submit" class="btn btn-primary btn-full">Create Account</button>
            <div class="form-footer">Already have an account? <a href="{{ url_for('login') }}">Log in</a></div>
        </form>
    </div>
</div>
""" + FILE_UPLOAD_JS + LAYOUT_END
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
                    {% if user.avatar_filename %}
                        <img src="{{ get_avatar_url(user.avatar_filename) }}" class="profile-avatar" alt="">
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
                <div class="sidebar-item" class="bio-header">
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
                    {% if viewed_user.avatar_filename %}
                        <img src="{{ get_avatar_url(viewed_user.avatar_filename) }}" class="profile-avatar" alt="">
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
        <p style="color:var(--text-secondary); font-size:14px;">Manage your account details and profile</p>
    </div>
    <div class="panel" style="max-width: 900px; margin: 0 auto;">
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 40px; width: 100%;">
            <div style="min-width: 0; width: 100%;">
                <div class="panel-title" style="margin-bottom: 16px;">""" + ICONS["camera"] + """ Profile Picture</div>
                <div class="settings-avatar-row" style="margin-bottom: 24px;">
                    {% if user.avatar_filename %}
                        <img src="{{ get_avatar_url(user.avatar_filename) }}" class="settings-av" alt="">
                    {% else %}
                        <div class="settings-av-ph">{{ user.username[0]|upper }}</div>
                    {% endif %}
                    <div class="settings-av-info">
                        <div class="av-name" style="font-size: 16px; font-weight: 750;">{{ user.username }}</div>
                        <div class="av-hint" style="font-size: 12px; color: var(--text-muted);">PNG format, max 5 MB</div>
                    </div>
                </div>
                <form method="POST" action="{{ url_for('update_avatar') }}" enctype="multipart/form-data" style="margin-bottom: 32px; width: 100%;">
                    <div class="file-upload" id="file-upload-area" style="padding: 24px 16px;">
                        <input type="file" name="avatar" id="avatar-input" accept=".png,image/png" required>
                        <div class="upload-icon-wrap" style="width: 38px; height: 38px; margin-bottom: 8px;">""" + ICONS["upload"] + """</div>
                        <div class="upload-text" style="font-size: 12.5px;">Upload new photo</div>
                        <div class="upload-hint" style="font-size: 10.5px;">Click or drag PNG file</div>
                    </div>
                    <div class="file-preview" id="file-preview" style="margin-top: 10px; padding: 8px 12px;">
                        <img id="preview-img" src="" alt="" style="width: 36px; height: 36px;">
                        <span class="file-name" id="file-name" style="font-size: 12px;"></span>
                        <button type="button" class="remove-file" id="remove-file" style="width: 24px; height: 24px;">""" + ICONS["x"] + """</button>
                    </div>
                    <button type="submit" class="btn btn-primary btn-full" style="margin-top:12px; height: 38px;">Save Profile Picture</button>
                </form>
                <div class="panel-title" style="margin-top: 32px; margin-bottom: 16px;">""" + ICONS["edit"] + """ Account Details</div>
                <form method="POST" action="{{ url_for('update_account') }}" style="width: 100%;">
                    <div class="form-group" style="margin-bottom: 16px;">
                        <label style="font-size: 12.5px;">""" + ICONS["hash"] + """ User ID</label>
                        <input class="form-input" type="text" value="#{{ user.id }}" disabled style="height: 38px; font-size: 13.5px;">
                    </div>
                    <div class="form-group" style="margin-bottom: 20px;">
                        <label style="font-size: 12.5px;">""" + ICONS["user"] + """ Username</label>
                        <input class="form-input" type="text" name="username" value="{{ user.username }}" required style="height: 38px; font-size: 13.5px;">
                    </div>
                    <button type="submit" class="btn btn-primary btn-full" style="height: 38px;">Save Username</button>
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
                <div class="panel-title" style="margin-bottom: 16px;">""" + ICONS["key"] + """ Change Password</div>
                <form method="POST" action="{{ url_for('change_password') }}" style="width: 100%;">
                    <div class="form-group" style="margin-bottom: 14px;">
                        <label style="font-size: 12.5px;">""" + ICONS["lock"] + """ Current Password</label>
                        <input class="form-input" type="password" name="current_password" placeholder="Enter current password" required style="height: 38px; font-size: 13.5px;">
                    </div>
                    <div class="form-row" style="gap: 12px; margin-bottom: 20px; width: 100%;">
                        <div class="form-group" style="margin-bottom: 0;">
                            <label style="font-size: 12.5px;">""" + ICONS["lock"] + """ New Password</label>
                            <input class="form-input" type="password" name="new_password" placeholder="Min 6 chars" required style="height: 38px; font-size: 13.5px;">
                        </div>
                        <div class="form-group" style="margin-bottom: 0;">
                            <label style="font-size: 12.5px;">""" + ICONS["shield"] + """ Confirm</label>
                            <input class="form-input" type="password" name="confirm_password" placeholder="Repeat" required style="height: 38px; font-size: 13.5px;">
                        </div>
                    </div>
                    <button type="submit" class="btn btn-primary btn-full" style="height: 38px;">Change Password</button>
                </form>
            </div>
        </div>
        <div style="height: 1px; background: var(--border-subtle); margin: 32px 0; width: 100%;"></div>
        <div style="display: flex; align-items: center; justify-content: space-between; gap: 20px; flex-wrap: wrap; width: 100%;">
            <div style="min-width: 0; flex: 1;">
                <div style="font-size:14px; font-weight:700; color:var(--error); display:flex; align-items:center; gap:6px;">""" + ICONS["alert"] + """ Danger Zone</div>
                <p style="font-size:12px; color:var(--text-secondary); margin-top:2px;">Permanently delete your account and all associated uploads.</p>
            </div>
            <form method="POST" action="{{ url_for('delete_account') }}"
                  onsubmit="return confirm('Are you sure you want to delete your account? This cannot be undone.');">
                <button type="submit" class="btn btn-danger" style="height: 38px; padding: 0 16px;">""" + ICONS["trash"] + """ Delete Account</button>
            </form>
        </div>
    </div>
</div>
""" + FILE_UPLOAD_JS + LAYOUT_END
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
        <div class="user-card {% if u.id == user.id %}user-card-you{% endif %}" onclick="window.location.href='{{ url_for('view_user', user_id=u.id) }}'">
            <div style="position: relative; flex-shrink: 0; width: 64px; height: 64px;">
                {% if u.avatar_filename %}
                    <img src="{{ get_avatar_url(u.avatar_filename) }}" class="avatar" style="width: 100%; height: 100%; margin: 0;" alt="" loading="lazy">
                {% else %}
                    <div class="avatar-ph" style="width: 100%; height: 100%; margin: 0;">{{ u.username[0]|upper }}</div>
                {% endif %}
                <div style="position: absolute; bottom: 0; right: 0; width: 14px; height: 14px; border-radius: 50%; border: 3px solid var(--bg-soft); background: {% if is_online(u.last_active) %}var(--success){% else %}var(--text-muted){% endif %};" title="{% if is_online(u.last_active) %}Online{% else %}Offline{% endif %}"></div>
            </div>
            <div class="user-details">
                <div class="user-name">
                    {{ u.username }}
                    {% if u.id == user.id %}<span class="you-badge" style="margin-left: 6px;">You</span>{% endif %}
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

# ─── Games Templates ──────────────────────────────────────────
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
                    <form method="POST" action="{{ url_for('delete_game', game_id=g.id) }}" onsubmit="return confirm('Delete this game permanent?');">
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
        <p style="color:var(--text-secondary); font-size:14px;">Upload an HTML file or write custom code directly inside the terminal panel</p>
    </div>
    
    <div class="panel" style="max-width: 800px; margin: 0 auto;">
        <form method="POST" id="gameDeployForm">
            <input type="hidden" name="upload_id" id="uploadIdInput">
            <div class="form-group">
                <label>Game Title</label>
                <input class="form-input" type="text" name="title" id="gameTitleInput" value="{{ game.title if is_edit else '' }}" placeholder="Give your custom game a name" required>
            </div>

            <div class="form-group">
                <label>Upload HTML Game File <span style="color:var(--text-muted); font-weight:400;">(Increments/Chunk Streaming mode active)</span></label>
                <div class="file-upload" id="game-upload-area" style="padding: 24px 16px; margin-bottom: 8px;">
                    <input type="file" id="game-file-input" accept=".html,.htm">
                    <div class="upload-icon-wrap" style="width: 38px; height: 38px; margin-bottom: 8px;">""" + ICONS["upload"] + """</div>
                    <div class="upload-text" style="font-size: 12.5px;" id="uploadStatusText">Choose or drag an HTML file</div>
                    <div class="upload-hint" style="font-size: 10.5px;">Splits file into chunks to bypass serverless limits</div>
                </div>
                <div class="progress-container" id="progressContainer">
                    <div class="progress-bar" id="progressBar"></div>
                </div>
            </div>

            <div class="form-group">
                <label>HTML / JS Source Document <span style="color:var(--text-muted); font-weight:400;">(Manual code entry under 2MB)</span></label>
                <textarea class="code-textarea" name="html_code" id="gameCodeArea" placeholder="<!-- Source text markup goes here -->">{{ game.html_code if is_edit else '' }}</textarea>
                <div class="form-hint">Make sure all style setups, layout dimensions, and internal scripting triggers run entirely client-side.</div>
            </div>
            <button type="submit" id="submitBtn" class="btn btn-primary btn-full" style="height: 42px; margin-top: 8px;">{% if is_edit %}Save Configurations{% else %}Deploy New Instance{% endif %}</button>
        </form>
    </div>
</div>

<script>
document.addEventListener("DOMContentLoaded", function() {
    const gameFileInput = document.getElementById('game-file-input');
    const gameUploadArea = document.getElementById('game-upload-area');
    const gameCodeArea = document.getElementById('gameCodeArea');
    const gameTitleInput = document.getElementById('gameTitleInput');
    const uploadIdInput = document.getElementById('uploadIdInput');
    const uploadStatusText = document.getElementById('uploadStatusText');
    const progressContainer = document.getElementById('progressContainer');
    const progressBar = document.getElementById('progressBar');
    const submitBtn = document.getElementById('submitBtn');

    const CHUNK_SIZE = 1.5 * 1024 * 1024; // 1.5MB chunks

    if (gameFileInput && gameUploadArea) {
        ['dragenter','dragover'].forEach(e =>
            gameUploadArea.addEventListener(e, ev => { ev.preventDefault(); gameUploadArea.classList.add('dragover'); }));
        ['dragleave','drop'].forEach(e =>
            gameUploadArea.addEventListener(e, ev => { ev.preventDefault(); gameUploadArea.classList.remove('dragover'); }));

        gameFileInput.addEventListener('change', async function() {
            const file = gameFileInput.files[0];
            if (!file) return;

            const ext = file.name.split('.').pop().toLowerCase();
            if (ext !== 'html' && ext !== 'htm') {
                alert('Only standalone HTML files are valid.');
                gameFileInput.value = '';
                return;
            }

            if (!gameTitleInput.value.trim()) {
                const cleanName = file.name.replace(/\.[^/.]+$/, "");
                gameTitleInput.value = cleanName.charAt(0).toUpperCase() + cleanName.slice(1);
            }

            const uploadId = "upload_" + Date.now() + "_" + Math.random().toString(36).substring(2, 9);
            uploadIdInput.value = uploadId;

            const totalChunks = Math.ceil(file.size / CHUNK_SIZE);
            uploadStatusText.textContent = `Streaming file in ${totalChunks} chunks...`;
            progressContainer.style.display = 'block';
            submitBtn.disabled = true;

            for (let i = 0; i < totalChunks; i++) {
                const start = i * CHUNK_SIZE;
                const end = Math.min(file.size, start + CHUNK_SIZE);
                const blobSlice = file.slice(start, end);
                const chunkText = await blobSlice.text();

                const response = await fetch('/games/upload-chunk', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        upload_id: uploadId,
                        chunk_index: i,
                        total_chunks: totalChunks,
                        chunk_data: chunkText
                    })
                });

                if (!response.ok) {
                    alert('Chunk streaming failed. Please try again.');
                    submitBtn.disabled = false;
                    progressContainer.style.display = 'none';
                    return;
                }

                const pct = Math.round(((i + 1) / totalChunks) * 100);
                progressBar.style.width = pct + '%';
            }

            uploadStatusText.textContent = `Upload complete! Ready to deploy.`;
            submitBtn.disabled = false;
            gameCodeArea.value = ''; 
        });
    }
});
</script>
""" + LAYOUT_END
)

# ─── Immersive Full-Screen Play Template ──────────────────────────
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
        <iframe class="theater-frame" id="arcadeFrame" sandbox="allow-scripts allow-same-origin allow-pointer-lock" allow="fullscreen; pointer-lock; autoplay" srcdoc="{{ game.html_code | e }}"></iframe>
    </div>
</div>

<script>
function toggleTheaterFullscreen() {
    const container = document.getElementById('theaterContainer');
    if (!document.fullscreenElement) {
        if (container.requestFullscreen) {
            container.requestFullscreen();
        } else if (container.webkitRequestFullscreen) {
            container.webkitRequestFullscreen();
        }
    } else {
        if (document.exitFullscreen) {
            document.exitFullscreen();
        }
    }
}

document.addEventListener('fullscreenchange', handleFullscreenChange);
document.addEventListener('webkitfullscreenchange', handleFullscreenChange);

function handleFullscreenChange() {
    const container = document.getElementById('theaterContainer');
    if (document.fullscreenElement || document.webkitFullscreenElement) {
        container.classList.add('is-fullscreen');
    } else {
        container.classList.remove('is-fullscreen');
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

        if not username or not password:
            flash("All fields are required.", "error")
            return render_template_string(SIGNUP_TEMPLATE, title="Sign Up", user=None)

        if len(username) < 3 or len(username) > 20:
            flash("Username must be 3–20 characters.", "error")
            return render_template_string(SIGNUP_TEMPLATE, title="Sign Up", user=None)

        if len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
            return render_template_string(SIGNUP_TEMPLATE, title="Sign Up", user=None)

        if get_user_by_username(username):
            flash("Username already taken.", "error")
            return render_template_string(SIGNUP_TEMPLATE, title="Sign Up", user=None)

        avatar_filename = None
        avatar = request.files.get("avatar")
        if avatar and avatar.filename:
            if not allowed_file(avatar.filename):
                flash("Only PNG files are allowed.", "error")
                return render_template_string(SIGNUP_TEMPLATE, title="Sign Up", user=None)
            ext = avatar.filename.rsplit(".", 1)[1].lower()
            avatar_filename = f"{uuid.uuid4().hex}.{ext}"
            
            if supabase:
                try:
                    supabase.storage.from_("avatars").upload(
                        path=avatar_filename,
                        file=avatar.read(),
                        file_options={"content-type": "image/png"}
                    )
                except Exception:
                    pass

        new_user = create_user(username, hash_password(password), avatar_filename, "")
        if new_user:
            session["user_id"] = new_user["id"]
            flash("Account created successfully!", "success")
            return redirect(url_for("home"))
        else:
            flash("Database collection error.", "error")

    return render_template_string(SIGNUP_TEMPLATE, title="Sign Up", user=None)

@app.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user():
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)
        if user and user["password_hash"] == hash_password(password):
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("home"))
        else:
            flash("Invalid username or password.", "error")

    return render_template_string(LOGIN_TEMPLATE, title="Log In", user=None)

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

@app.route("/profile")
@login_required
def profile():
    user = get_current_user()
    return render_template_string(PROFILE_TEMPLATE, title="Profile", user=user, active_page="profile")

@app.route("/user/<int:user_id>")
@login_required
def view_user(user_id):
    user = get_current_user()
    viewed_user = get_user_by_id(user_id)
    if not viewed_user:
        flash("User not found.", "error")
        return redirect(url_for("users_page"))
    return render_template_string(USER_PROFILE_TEMPLATE, title=viewed_user["username"], user=user, viewed_user=viewed_user, active_page="users")

# ─── Chunked Upload Stream Handler ──────────────────────────────
@app.route("/games/upload-chunk", methods=["POST"])
@login_required
def upload_game_chunk():
    data = request.get_json()
    upload_id = data.get("upload_id")
    chunk_index = data.get("chunk_index")
    total_chunks = data.get("total_chunks")
    chunk_data = data.get("chunk_data", "")

    if not upload_id or chunk_index is None or not total_chunks:
        return jsonify({"status": "error", "message": "Invalid chunk headers"}), 400

    if upload_id not in GAME_UPLOAD_BUFFERS:
        GAME_UPLOAD_BUFFERS[upload_id] = [None] * total_chunks

    GAME_UPLOAD_BUFFERS[upload_id][chunk_index] = chunk_data
    return jsonify({"status": "success", "chunk_index": chunk_index})

# ─── Games Active Routes ──────────────────────────────────────────
@app.route("/games")
@login_required
def games_page():
    user = get_current_user()
    games = get_all_games()
    return render_template_string(GAMES_TEMPLATE, title="Arcade", user=user, games=games, active_page="games")

@app.route("/games/new", methods=["GET", "POST"])
@login_required
def create_game_page():
    user = get_current_user()
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        upload_id = request.form.get("upload_id", "").strip()
        html_code = request.form.get("html_code", "").strip()

        if upload_id and upload_id in GAME_UPLOAD_BUFFERS:
            chunks = GAME_UPLOAD_BUFFERS.pop(upload_id)
            if all(c is not None for c in chunks):
                html_code = "".join(chunks)
        
        if not title or not html_code:
            flash("Title and HTML source code can't be empty.", "error")
            return redirect(url_for("create_game_page"))
            
        new_game = create_game(title, html_code, user["id"], user["username"])
        if new_game:
            flash("Game deployed successfully!", "success")
            return redirect(url_for("games_page"))
        else:
            flash("Failed to deploy game. Check server logs.", "error")
            
    return render_template_string(CREATE_GAME_TEMPLATE, title="Deploy Game", user=user, is_edit=False, active_page="games")

@app.route("/games/edit/<int:game_id>", methods=["GET", "POST"])
@login_required
def edit_game_page(game_id):
    user = get_current_user()
    game = get_game_by_id(game_id)
    if not game:
        flash("Game configuration row not found.", "error")
        return redirect(url_for("games_page"))

    if str(game["creator_id"]) != str(user["id"]):
        flash("Unauthorized code configuration access.", "error")
        return redirect(url_for("games_page"))

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        upload_id = request.form.get("upload_id", "").strip()
        html_code = request.form.get("html_code", "").strip()

        if upload_id and upload_id in GAME_UPLOAD_BUFFERS:
            chunks = GAME_UPLOAD_BUFFERS.pop(upload_id)
            if all(c is not None for c in chunks):
                html_code = "".join(chunks)

        if not title or not html_code:
            flash("Title and source data can't be empty.", "error")
            return redirect(url_for('edit_game_page', game_id=game_id))

        updated_game = update_game_fields(game_id, {"title": title, "html_code": html_code})
        if updated_game:
            flash("Source updates committed successfully!", "success")
            return redirect(url_for("games_page"))
        else:
            flash("Failed to push variations to client database.", "error")

    return render_template_string(CREATE_GAME_TEMPLATE, title="Modify Deployment", user=user, game=game, is_edit=True, active_page="games")

@app.route("/games/play/<int:game_id>")
@login_required
def play_game(game_id):
    user = get_current_user()
    game = get_game_by_id(game_id)
    if not game:
        flash("Game configuration not found.", "error")
        return redirect(url_for("games_page"))
    return render_template_string(PLAY_GAME_TEMPLATE, title=game["title"], user=user, game=game, active_page="games")

@app.route("/games/delete/<int:game_id>", methods=["POST"])
@login_required
def delete_game(game_id):
    user = get_current_user()
    game = get_game_by_id(game_id)
    if not game:
        flash("Game not found.", "error")
        return redirect(url_for("games_page"))
        
    if str(game["creator_id"]) != str(user["id"]):
        flash("Unauthorized deletion request.", "error")
        return redirect(url_for("games_page"))
        
    delete_game_by_id(game_id)
    flash("Game removed from arcade database.", "info")
    return redirect(url_for("games_page"))

@app.route("/settings")
@login_required
def settings():
    user = get_current_user()
    return render_template_string(SETTINGS_TEMPLATE, title="Settings", user=user, active_page="settings")

@app.route("/update-avatar", methods=["POST"])
@login_required
def update_avatar():
    avatar = request.files.get("avatar")
    if not avatar or not avatar.filename:
        flash("No file selected.", "warning")
        return redirect(url_for("settings"))

    if not allowed_file(avatar.filename):
        flash("Only PNG files are allowed.", "error")
        return redirect(url_for("settings"))

    user = get_current_user()
    if user["avatar_filename"] and supabase:
        try:
            supabase.storage.from_("avatars").remove([user["avatar_filename"]])
        except Exception:
            pass

    ext = avatar.filename.rsplit(".", 1)[1].lower()
    new_fn = f"{uuid.uuid4().hex}.{ext}"
    
    if supabase:
        try:
            supabase.storage.from_("avatars").upload(
                path=new_fn,
                file=avatar.read(),
                file_options={"content-type": "image/png"}
            )
            update_user_field(session["user_id"], "avatar_filename", new_fn)
            flash("Profile picture updated!", "success")
        except Exception:
            flash("Failed to upload file asset.", "error")
            
    return redirect(url_for("settings"))

@app.route("/update-account", methods=["POST"])
@login_required
def update_account():
    username = request.form.get("username", "").strip()
    if not username:
        flash("Username is required.", "error")
        return redirect(url_for("settings"))

    if len(username) < 3 or len(username) > 20:
        flash("Username must be 3–20 characters.", "error")
        return redirect(url_for("settings"))

    user = get_current_user()
    existing = get_user_by_username(username)
    if existing and str(existing["id"]) != str(user["id"]):
        flash("Username already taken.", "error")
        return redirect(url_for("settings"))

    update_user_field(session["user_id"], "username", username)
    flash("Username updated!", "success")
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

@app.route("/change-password", methods=["POST"])
@login_required
def change_password():
    current = request.form.get("current_password", "")
    new_pw = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    user = get_current_user()

    if hash_password(current) != user["password_hash"]:
        flash("Current password is incorrect.", "error")
        return redirect(url_for("settings"))

    if len(new_pw) < 6:
        flash("New password must be at least 6 characters.", "error")
        return redirect(url_for("settings"))

    if new_pw != confirm:
        flash("New passwords don't match.", "error")
        return redirect(url_for("settings"))

    update_user_field(session["user_id"], "password_hash", hash_password(new_pw))
    flash("Password updated!", "success")
    return redirect(url_for("settings"))

@app.route("/delete-account", methods=["POST"])
@login_required
def delete_account():
    user = get_current_user()
    if user["avatar_filename"] and supabase:
        try:
            supabase.storage.from_("avatars").remove([user["avatar_filename"]])
        except Exception:
            pass

    delete_user_by_id(user["id"])
    session.clear()
    flash("Account deleted.", "info")
    return redirect(url_for("login"))

@app.route("/users")
@login_required
def users_page():
    user = get_current_user()
    users = get_all_users()
    return render_template_string(USERS_TEMPLATE, title="Users", user=user, active_page="users", users=users)
