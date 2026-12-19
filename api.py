import os
import re
import json
import time
import hmac
import base64
import hashlib
import secrets
import string
import threading
from datetime import datetime, timedelta
from bottle import Bottle, request, response, redirect, static_file, HTTPResponse
from jinja2 import Template
from werkzeug.security import generate_password_hash, check_password_hash

SECRET_KEY = "change_this_to_a_random_secret_key"

app = Bottle()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, "data.json")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "avatars")
CHAT_UPLOAD_FOLDER = os.path.join(BASE_DIR, "chat_uploads")
BANNER_UPLOAD_FOLDER = os.path.join(BASE_DIR, "banner_uploads")
MINIGAME_FILE = os.path.join(BASE_DIR, "fruit_merge.html")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(CHAT_UPLOAD_FOLDER, exist_ok=True)
os.makedirs(BANNER_UPLOAD_FOLDER, exist_ok=True)

data_lock = threading.RLock()
last_seen_cache = {}


# ---------- secure_filename (stdlib only) ----------

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]")


def secure_filename(filename):
    if not filename:
        return ""
    filename = os.path.basename(filename)
    filename = filename.replace(" ", "_")
    filename = _UNSAFE_CHARS.sub("", filename)
    if filename.startswith("."):
        filename = "_" + filename.lstrip(".")
    return filename


# ---------- Session (signed cookie) ----------

class CookieSession:
    def __init__(self, secret):
        self.secret = secret
        self._data = None
        self._loaded = False
        self._dirty = False

    def _load(self):
        if not self._loaded:
            raw = request.get_cookie("chs_session", secret=self.secret)
            if isinstance(raw, dict):
                self._data = raw
            else:
                self._data = {}
            self._loaded = True
        return self._data

    def get(self, key, default=None):
        return self._load().get(key, default)

    def __contains__(self, key):
        return key in self._load()

    def __getitem__(self, key):
        return self._load()[key]

    def __setitem__(self, key, value):
        self._load()[key] = value
        self._dirty = True

    def pop(self, key, default=None):
        d = self._load()
        if key in d:
            self._dirty = True
            return d.pop(key)
        return default

    def clear(self):
        self._data = {}
        self._loaded = True
        self._dirty = True

    def write_to(self, target):
        if self._dirty:
            target.set_cookie(
                "chs_session",
                self._data,
                secret=self.secret,
                max_age=31 * 24 * 3600,
                httponly=True,
                path="/",
            )


session = CookieSession(SECRET_KEY)


def session_plugin(callback):
    def wrapper(*args, **kwargs):
        session._loaded = False
        session._data = None
        session._dirty = False
        try:
            body = callback(*args, **kwargs)
        except HTTPResponse as e:
            session.write_to(e)
            raise
        if isinstance(body, HTTPResponse):
            session.write_to(body)
            return body
        session.write_to(response)
        return body
    return wrapper


app.install(session_plugin)


def jsonify(data, status=200):
    response.content_type = "application/json"
    response.status = status
    return json.dumps(data)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def format_last_online(last_seen_ts):
    if not last_seen_ts:
        return "Offline"
    diff = int(time.time() - last_seen_ts)
    if diff < 60:
        return "Online"
    elif diff < 3600:
        mins = max(1, diff // 60)
        return f"Last online {mins}m ago"
    elif diff < 86400:
        hours = diff // 3600
        return f"Last online {hours}h ago"
    else:
        days = diff // 86400
        return f"Last online {days}d ago"


def format_message_timestamp(dt=None):
    return (dt or datetime.now()).strftime("%Y-%m-%d %H:%M")


def message_sort_key(message):
    created_at = message.get("created_at")
    if created_at:
        return (1, created_at, int(message.get("id", 0)))
    return (0, "", int(message.get("id", 0)))


def is_user_online(last_seen_ts):
    if not last_seen_ts:
        return False
    return (time.time() - last_seen_ts) < 60


def default_banner():
    return {"text": "", "active": False, "image": None}


def init_db():
    with data_lock:
        if not os.path.exists(DATA_FILE) or os.path.getsize(DATA_FILE) == 0:
            initial_data = {
                "users": [],
                "friendships": [],
                "messages": [],
                "public_messages": [],
                "blocks": [],
                "banner": default_banner(),
            }
            temp_file = DATA_FILE + ".init.tmp"
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(initial_data, f, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_file, DATA_FILE)


def load_data():
    if not os.path.exists(DATA_FILE) or os.path.getsize(DATA_FILE) == 0:
        init_db()
    with data_lock:
        for _ in range(5):
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if not content:
                        time.sleep(0.02)
                        continue
                    data = json.loads(content)
                    data.setdefault("users", [])
                    data.setdefault("friendships", [])
                    data.setdefault("messages", [])
                    data.setdefault("public_messages", [])
                    data.setdefault("blocks", [])
                    banner = data.get("banner") or {}
                    if not isinstance(banner, dict):
                        banner = {}
                    banner.setdefault("text", "")
                    banner.setdefault("active", False)
                    banner.setdefault("image", None)
                    data["banner"] = banner

                    for u in data["users"]:
                        if u["id"] in last_seen_cache:
                            u["last_seen"] = max(u.get("last_seen", 0), last_seen_cache[u["id"]])
                    return data
            except (json.JSONDecodeError, OSError):
                time.sleep(0.02)

        initial_data = {
            "users": [],
            "friendships": [],
            "messages": [],
            "public_messages": [],
            "blocks": [],
            "banner": default_banner(),
        }
        save_data(initial_data)
        return initial_data


def save_data(data):
    with data_lock:
        data.setdefault("users", [])
        data.setdefault("friendships", [])
        data.setdefault("messages", [])
        data.setdefault("public_messages", [])
        data.setdefault("blocks", [])
        banner = data.get("banner") or {}
        if not isinstance(banner, dict):
            banner = {}
        banner.setdefault("text", "")
        banner.setdefault("active", False)
        banner.setdefault("image", None)
        data["banner"] = banner
        temp_file = f"{DATA_FILE}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_file, DATA_FILE)
        except Exception:
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except OSError:
                    pass
            raise


def delete_banner_image_file(filename):
    if not filename:
        return
    try:
        clean_name = secure_filename(filename)
        path = os.path.join(BANNER_UPLOAD_FOLDER, clean_name)
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def touch_user_activity(user_id):
    if not user_id:
        return
    now = time.time()
    last_seen_cache[user_id] = now
    prev = getattr(touch_user_activity, "_last_disk_sync", {}).get(user_id, 0)
    if (now - prev) >= 60:
        if not hasattr(touch_user_activity, "_last_disk_sync"):
            touch_user_activity._last_disk_sync = {}
        touch_user_activity._last_disk_sync[user_id] = now
        data = load_data()
        for u in data.get("users", []):
            if u["id"] == user_id:
                u["last_seen"] = now
                break
        save_data(data)


def is_blocked_by(data, blocker_id, blocked_id):
    return any(
        b["blocker_id"] == blocker_id and b["blocked_id"] == blocked_id
        for b in data.get("blocks", [])
    )


def load_minigame_html():
    try:
        with open(MINIGAME_FILE, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return (
            "<!DOCTYPE html><html><head><title>Minigame Missing</title>"
            "<link href='https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap' rel='stylesheet'>"
            "</head>"
            "<body style='font-family:Inter, -apple-system, BlinkMacSystemFont, \"Segoe UI\", Roboto, sans-serif;background:#2a2b30;color:#e2e3e6;"
            "display:flex;align-items:center;justify-content:center;height:100vh;"
            "margin:0;text-align:center;'><div>"
            "<h1>Minigame Unavailable</h1>"
            "<p><code>fruit_merge.html</code> was not found next to the app.</p>"
            "</div></body></html>"
        )
    except OSError as e:
        return (
            "<!DOCTYPE html><html><head><title>Minigame Error</title>"
            "<link href='https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap' rel='stylesheet'>"
            "</head>"
            "<body style='font-family:Inter, -apple-system, BlinkMacSystemFont, \"Segoe UI\", Roboto, sans-serif;background:#2a2b30;color:#e2e3e6;"
            "display:flex;align-items:center;justify-content:center;height:100vh;"
            "margin:0;text-align:center;'><div>"
            "<h1>Minigame Error</h1>"
            f"<p>Could not read <code>fruit_merge.html</code>: {e}</p>"
            "</div></body></html>"
        )


ICONS = {
    "logo": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"></polygon><polyline points="2 17 12 22 22 17"></polyline><polyline points="2 12 12 17 22 12"></polyline></svg>',
    "dashboard": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7"></rect><rect x="14" y="3" width="7" height="7"></rect><rect x="14" y="14" width="7" height="7"></rect><rect x="3" y="14" width="7" height="7"></rect></svg>',
    "chats": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"></path></svg>',
    "users": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>',
    "profile": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"></path><circle cx="12" cy="7" r="4"></circle></svg>',
    "admin": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>',
    "close": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>',
    "send": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg>',
    "gallery": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"></rect><circle cx="8.5" cy="8.5" r="1.5"></circle><polyline points="21 15 16 10 5 21"></polyline></svg>',
    "message": '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>',
    "globe": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="2" y1="12" x2="22" y2="12"></line><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"></path></svg>',
    "user_group": '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>',
    "logout": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"></path><polyline points="16 17 21 12 16 7"></polyline><line x1="21" y1="12" x2="9" y2="12"></line></svg>',
    "edit": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path></svg>',
    "camera": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"></path><circle cx="12" cy="13" r="4"></circle></svg>',
    "dots": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="1.5"></circle><circle cx="19" cy="12" r="1.5"></circle><circle cx="5" cy="12" r="1.5"></circle></svg>',
    "slash": '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"></line></svg>',
    "fruit": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="7" cy="17" r="4"></circle><circle cx="17" cy="17" r="4"></circle><path d="M7 13c0-4 2-7 5-8"></path><path d="M17 13c0-3-1-6-4-8"></path></svg>',
}

COMMON_STYLES = """
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover">
<meta name="color-scheme" content="dark">
<meta name="theme-color" content="#2a2b30">
<link rel="icon" type="image/x-icon" href="/favicon.ico">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png">
<link rel="icon" type="image/png" sizes="16x16" href="/favicon-16x16.png">
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
    :root {
        color-scheme: dark;

        --bg-main: #26272b;
        --card-bg: #2b2c31;
        --subcard-bg: #323339;
        --raised: #393a41;
        --raised-hover: #404148;
        --input-bg: #242529;
        --sidebar-bg: #2b2c31;
        --roblox-panel: #36373d;

        --border-color: #414249;
        --border-soft: rgba(255, 255, 255, 0.07);
        --roblox-border: #4a4b53;

        --text-color: #e2e3e6;
        --text-strong: #f3f4f6;
        --text-muted: #9a9ba4;
        --sidebar-text: #9a9ba4;

        --primary: #7ba3d6;
        --primary-hover: #94b5df;
        --on-primary: #14191f;
        --accent-soft: rgba(123, 163, 214, 0.14);
        --accent-strong: #4f77a8;

        --danger: #d9615f;
        --danger-solid: #c4504e;
        --success: #6dbb7f;
        --success-solid: #3f8b54;
        --offline: #6b6c75;

        --radius-sm: 8px;
        --radius: 10px;
        --radius-lg: 14px;
        --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.25);
        --shadow-md: 0 8px 24px rgba(0, 0, 0, 0.28);
        --shadow-lg: 0 20px 48px rgba(0, 0, 0, 0.4);
        --font: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
        --bottom-nav-height: 72px;
    }

    * {
        box-sizing: border-box;
        -webkit-tap-highlight-color: transparent;
    }

    html, body, button, input, textarea, select {
        font-family: var(--font);
    }

    html, body {
        background: var(--bg-main);
        margin: 0;
        padding: 0;
        color: var(--text-color);
        width: 100%;
        height: 100%;
        min-height: 100dvh;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        overflow: hidden;
        font-size: 15px;
        line-height: 1.5;
        -webkit-font-smoothing: antialiased;
        -moz-osx-font-smoothing: grayscale;
    }

    h1, h2, h3, h4 { letter-spacing: -0.01em; line-height: 1.25; }
    a { color: var(--primary); }
    hr { border: none; border-top: 1px solid var(--border-soft); }

    * { scrollbar-width: thin; scrollbar-color: #50515a transparent; }
    *::-webkit-scrollbar { width: 10px; height: 10px; }
    *::-webkit-scrollbar-track { background: transparent; }
    *::-webkit-scrollbar-thumb {
        background: #50515a;
        border-radius: 10px;
        border: 3px solid transparent;
        background-clip: padding-box;
    }
    *::-webkit-scrollbar-thumb:hover { background: #62636d; background-clip: padding-box; border: 3px solid transparent; }

    .app-viewport {
        width: 100%;
        height: 100dvh;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        padding: 0;
    }

    .chs-top-banner {
        width: 100%;
        background: var(--accent-soft);
        border-bottom: 1px solid rgba(123, 163, 214, 0.28);
        color: #c9daf0;
        font-weight: 500;
        font-size: 0.86rem;
        padding: 9px 18px;
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 10px;
        text-align: center;
        z-index: 100;
        flex-shrink: 0;
    }
    .chs-top-banner img.banner-image {
        height: 22px;
        width: auto;
        max-width: 80px;
        object-fit: contain;
        border-radius: 4px;
        flex-shrink: 0;
        display: block;
    }

    .card-shell {
        display: flex;
        flex-direction: column;
        width: 100%;
        height: 100dvh;
        background: var(--card-bg);
        border: none;
        border-radius: 0;
        box-shadow: none;
        overflow: hidden;
        position: relative;
    }

    .card-shell.has-banner {
        height: calc(100dvh - 41px);
    }

    .bottom-bar {
        height: var(--bottom-nav-height);
        min-height: var(--bottom-nav-height);
        max-height: var(--bottom-nav-height);
        width: 100%;
        background: var(--sidebar-bg);
        color: var(--sidebar-text);
        display: flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
        z-index: 50;
        border-top: 1px solid var(--border-soft);
        padding: 8px 10px calc(8px + env(safe-area-inset-bottom, 0px)) 10px;
        overflow: hidden !important;
    }
    .bottom-nav {
        display: flex;
        flex-direction: row;
        flex-wrap: nowrap;
        align-items: stretch;
        justify-content: space-between;
        width: 100%;
        max-width: 760px;
        height: 100%;
        gap: 4px;
        margin: 0 auto;
        overflow: hidden !important;
    }
    .bottom-link {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 3px;
        padding: 4px 2px;
        height: 100%;
        min-width: 0;
        flex: 1 1 0;
        color: var(--sidebar-text);
        text-decoration: none;
        border-radius: var(--radius);
        font-size: 0.72rem;
        font-weight: 500;
        letter-spacing: 0.01em;
        position: relative;
        white-space: nowrap;
        overflow: hidden;
        transition: background 0.15s ease, color 0.15s ease;
    }
    .bottom-link svg {
        flex-shrink: 0;
        width: 22px;
        height: 22px;
        stroke-width: 1.75;
    }
    .bottom-link span.label-text {
        line-height: 1.1;
        text-align: center;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        max-width: 100%;
    }
    .bottom-link:hover {
        background: rgba(255, 255, 255, 0.05);
        color: var(--text-strong);
    }
    .bottom-link.active {
        background: var(--accent-soft);
        color: var(--primary);
        font-weight: 600;
    }
    .bottom-link:active { background: rgba(255, 255, 255, 0.08); }
    .bottom-link.btn-logout-nav { color: #d99a98; }
    .bottom-link.btn-logout-nav:hover {
        background: rgba(217, 97, 95, 0.14);
        color: #ecb0ae;
    }

    .avatar-wrapper {
        position: relative;
        flex-shrink: 0;
    }
    .status-dot {
        position: absolute;
        bottom: 0px;
        right: 0px;
        width: 10px;
        height: 10px;
        border-radius: 50%;
        border: 2px solid var(--card-bg);
    }
    .dot-online { background: var(--success); }
    .dot-offline { background: var(--offline); }

    .main-wrapper {
        flex: 1;
        display: flex;
        flex-direction: column;
        min-height: 0;
        min-width: 0;
        position: relative;
        background: var(--bg-main);
        overflow: hidden;
    }

    .top-header {
        height: 58px;
        background: var(--card-bg);
        border-bottom: 1px solid var(--border-soft);
        display: flex;
        align-items: center;
        padding: 0 24px;
        justify-content: space-between;
        flex-shrink: 0;
    }
    .top-header-left {
        display: flex;
        align-items: center;
        gap: 12px;
        min-width: 0;
    }
    .brand-title {
        display: flex;
        align-items: center;
        gap: 8px;
        color: var(--text-strong);
        font-weight: 700;
        letter-spacing: -0.01em;
        font-size: 1rem;
    }
    .brand-title svg { color: var(--primary); }
    .top-header-right {
        display: flex;
        align-items: center;
        flex-shrink: 0;
    }
    .header-user-btn {
        display: flex;
        align-items: center;
        gap: 8px;
        text-decoration: none;
        padding: 4px 12px 4px 4px;
        border-radius: 9999px;
        background: var(--subcard-bg);
        border: 1px solid var(--border-soft);
        transition: background 0.15s ease, border-color 0.15s ease;
    }
    .header-user-btn:hover {
        background: var(--raised);
        border-color: var(--border-color);
    }
    .header-user-avatar {
        width: 28px;
        height: 28px;
        border-radius: 50%;
        background: var(--raised-hover);
        display: flex;
        align-items: center;
        justify-content: center;
        font-weight: 600;
        color: var(--text-strong);
        font-size: 0.8rem;
        object-fit: cover;
        flex-shrink: 0;
    }
    .header-user-name {
        color: var(--text-strong);
        font-size: 0.86rem;
        font-weight: 500;
        max-width: 120px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }

    .main-body {
        flex: 1;
        overflow-y: auto;
        padding: 28px;
        padding-bottom: 36px;
        -webkit-overflow-scrolling: touch;
    }

    .card {
        background: var(--subcard-bg);
        border: 1px solid var(--border-soft);
        border-radius: var(--radius-lg);
        padding: 24px;
        margin-bottom: 20px;
        box-shadow: var(--shadow-sm);
    }

    input[type=text], input[type=password], textarea {
        width: 100%;
        padding: 11px 14px;
        margin: 8px 0;
        background: var(--input-bg);
        border: 1px solid var(--border-color);
        border-radius: var(--radius);
        font-size: 0.95rem;
        color: var(--text-strong);
        transition: border-color 0.15s ease, box-shadow 0.15s ease;
    }
    input::placeholder, textarea::placeholder { color: #7d7e87; }
    textarea { resize: vertical; min-height: 80px; }
    input[type=text]:focus, input[type=password]:focus, textarea:focus {
        outline: none;
        border-color: var(--primary);
        box-shadow: 0 0 0 3px var(--accent-soft);
    }
    input[type=file] { display: none; }
    .file-upload-btn {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        background: var(--raised);
        border: 1px solid var(--border-color);
        padding: 8px 14px;
        border-radius: var(--radius);
        color: var(--text-strong);
        cursor: pointer;
        font-size: 0.85rem;
        font-weight: 500;
        margin: 8px 0 14px 0;
        transition: background 0.15s ease;
    }
    .file-upload-btn:hover { background: var(--raised-hover); }

    button, .btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
        background: var(--primary);
        color: var(--on-primary);
        border: none;
        padding: 10px 18px;
        border-radius: var(--radius);
        cursor: pointer;
        font-size: 0.92rem;
        font-weight: 600;
        text-decoration: none;
        transition: background 0.15s ease, transform 0.1s ease;
        white-space: nowrap;
    }
    button:hover, .btn:hover { background: var(--primary-hover); }
    button:active, .btn:active { transform: scale(0.98); }
    button:focus-visible, .btn:focus-visible, a:focus-visible {
        outline: 2px solid var(--primary);
        outline-offset: 2px;
    }
    .btn-danger { background: var(--danger-solid); color: #fff; }
    .btn-danger:hover { background: #d35f5d; }
    .btn-success { background: var(--success-solid); color: #fff; }
    .btn-success:hover { background: #4a9c60; }
    .btn-sm { padding: 7px 12px; font-size: 0.82rem; }
    .btn-secondary { background: var(--raised); color: var(--text-strong); border: 1px solid var(--border-soft); }
    .btn-secondary:hover { background: var(--raised-hover); }
    .alert {
        padding: 12px 14px;
        border-radius: var(--radius);
        margin-bottom: 15px;
        background: rgba(217, 97, 95, 0.12);
        border: 1px solid rgba(217, 97, 95, 0.3);
        color: #f0b3b1;
        font-size: 0.9rem;
    }
    .alert-success {
        background: rgba(109, 187, 127, 0.12);
        border: 1px solid rgba(109, 187, 127, 0.3);
        color: #b3e0bd;
    }

    .rbx-header {
        display: flex;
        align-items: center;
        gap: 24px;
        position: relative;
    }
    .rbx-avatar-container {
        position: relative;
        width: 96px;
        height: 96px;
        border-radius: 50%;
        background: var(--raised-hover);
        display: flex;
        align-items: center;
        justify-content: center;
        border: 3px solid var(--raised);
        flex-shrink: 0;
        overflow: hidden;
    }
    .rbx-avatar-img {
        width: 100%;
        height: 100%;
        object-fit: cover;
        border-radius: 50%;
    }
    .rbx-avatar-initial {
        font-size: 2.4rem;
        font-weight: 600;
        color: var(--text-strong);
    }
    .rbx-info { flex: 1; min-width: 0; }
    .rbx-display-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
    }
    .rbx-user-title-group {
        display: flex;
        align-items: center;
        gap: 10px;
        flex-wrap: wrap;
        min-width: 0;
    }
    .rbx-username { font-size: 1.5rem; font-weight: 700; color: var(--text-strong); margin: 0; }
    .rbx-handle { color: var(--text-muted); font-size: 0.9rem; margin-top: 3px; }

    .dots-menu-container {
        position: relative;
        display: inline-block;
        flex-shrink: 0;
    }
    .dots-btn {
        background: var(--raised);
        border: 1px solid var(--border-soft);
        color: var(--text-muted);
        padding: 7px 10px;
        border-radius: var(--radius);
        cursor: pointer;
        display: flex;
        align-items: center;
        justify-content: center;
    }
    .dots-btn:hover {
        background: var(--raised-hover);
        color: var(--text-strong);
    }
    .dots-dropdown {
        display: none;
        position: absolute;
        right: 0;
        top: 100%;
        margin-top: 6px;
        background: var(--roblox-panel);
        border: 1px solid var(--roblox-border);
        border-radius: var(--radius);
        box-shadow: var(--shadow-md);
        min-width: 160px;
        z-index: 50;
        overflow: hidden;
        padding: 4px;
    }
    .dots-dropdown.show { display: block; }
    .dots-dropdown-item {
        width: 100%;
        padding: 9px 12px;
        background: none;
        border: none;
        border-radius: var(--radius-sm);
        color: var(--text-color);
        font-size: 0.86rem;
        font-weight: 500;
        display: flex;
        align-items: center;
        gap: 8px;
        cursor: pointer;
        text-align: left;
    }
    .dots-dropdown-item:hover {
        background: rgba(255, 255, 255, 0.07);
        color: var(--text-strong);
    }
    .dots-dropdown-item.danger { color: #e48583; }
    .dots-dropdown-item.danger:hover { background: rgba(217, 97, 95, 0.14); }

    .online-indicator-text {
        font-size: 0.85rem;
        font-weight: 500;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        margin-top: 5px;
    }
    .online-indicator-text.is-online { color: var(--success); }
    .online-indicator-text.is-offline { color: var(--text-muted); }
    .rbx-status-bubble {
        display: inline-block;
        background: var(--raised);
        border: 1px solid var(--border-soft);
        padding: 8px 14px;
        border-radius: var(--radius-lg);
        font-size: 0.88rem;
        color: var(--text-color);
        margin-top: 10px;
        max-width: 100%;
        word-break: break-word;
    }
    .rbx-stats-bar {
        display: flex;
        gap: 36px;
        padding: 18px 0 0 0;
        margin-top: 18px;
        border-top: 1px solid var(--border-soft);
    }
    .rbx-stat-item { display: flex; flex-direction: column; }
    .rbx-stat-val { font-weight: 700; font-size: 1.2rem; color: var(--text-strong); }
    .rbx-stat-lbl { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-muted); font-weight: 500; }

    .roblox-modal {
        display: none;
        position: absolute;
        inset: 0;
        background: rgba(20, 20, 23, 0.6);
        backdrop-filter: blur(3px);
        -webkit-backdrop-filter: blur(3px);
        z-index: 70;
        align-items: center;
        justify-content: center;
        padding: 16px;
    }
    .roblox-modal.open { display: flex; }
    .roblox-modal-dialog {
        background: var(--roblox-panel);
        border: 1px solid var(--roblox-border);
        border-radius: var(--radius-lg);
        width: 100%;
        max-width: 440px;
        box-shadow: var(--shadow-lg);
        overflow: hidden;
    }
    .roblox-modal-header {
        padding: 14px 18px;
        border-bottom: 1px solid var(--border-soft);
        display: flex;
        justify-content: space-between;
        align-items: center;
        font-weight: 600;
        color: var(--text-strong);
    }
    .roblox-modal-header span[onclick] { color: var(--text-muted); transition: color 0.15s ease; }
    .roblox-modal-header span[onclick]:hover { color: var(--text-strong); }
    .roblox-modal-body { padding: 18px; }
    .roblox-char-count { font-size: 0.75rem; color: var(--text-muted); text-align: right; margin-top: -4px; margin-bottom: 8px; }

    .list-avatar {
        width: 44px;
        height: 44px;
        border-radius: 50%;
        background: var(--raised-hover);
        display: flex;
        align-items: center;
        justify-content: center;
        font-weight: 600;
        color: var(--text-strong);
        border: 1px solid var(--border-soft);
        object-fit: cover;
        flex-shrink: 0;
    }

    .user-cards-grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
        gap: 16px;
    }
    .big-user-card {
        background: var(--raised);
        border: 1px solid var(--border-soft);
        border-radius: var(--radius-lg);
        padding: 24px 18px 18px 18px;
        display: flex;
        flex-direction: column;
        align-items: center;
        text-align: center;
        width: 100%;
        min-width: 0;
        transition: background 0.15s ease, border-color 0.15s ease;
    }
    .big-user-card:hover {
        background: var(--raised-hover);
        border-color: var(--border-color);
    }
    .big-card-avatar-wrapper {
        position: relative;
        margin-bottom: 14px;
        flex-shrink: 0;
    }
    .big-card-avatar {
        width: 80px;
        height: 80px;
        border-radius: 50%;
        background: var(--roblox-panel);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 2rem;
        font-weight: 600;
        color: var(--text-strong);
        border: 2px solid var(--border-color);
        object-fit: cover;
    }
    .big-card-dot {
        position: absolute;
        bottom: 2px;
        right: 2px;
        width: 15px;
        height: 15px;
        border-radius: 50%;
        border: 3px solid var(--raised);
    }
    .big-card-username {
        font-size: 1.1rem;
        font-weight: 600;
        color: var(--text-strong);
        margin: 0;
        width: 100%;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
    }
    .big-card-status {
        font-size: 0.82rem;
        color: var(--text-muted);
        margin: 6px 0 16px 0;
        min-height: 18px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        width: 100%;
    }
    .big-card-actions {
        width: 100%;
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(85px, 1fr));
        gap: 8px;
        margin-top: auto;
    }
    .big-card-actions > * {
        width: 100%;
        margin: 0;
    }

    .banner-current-image {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 10px 14px;
        background: var(--input-bg);
        border: 1px solid var(--border-color);
        border-radius: var(--radius);
        margin-bottom: 12px;
    }
    .banner-current-image img {
        height: 32px;
        width: auto;
        max-width: 100px;
        object-fit: contain;
        border-radius: 4px;
        background: rgba(0, 0, 0, 0.2);
    }

    .chat-container { display: flex; flex-direction: column; height: 100%; }
    .chat-header-bar {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding-bottom: 14px;
        border-bottom: 1px solid var(--border-soft);
        margin-bottom: 14px;
        flex-shrink: 0;
    }
    .chat-box {
        flex: 1;
        overflow-y: auto;
        padding: 18px;
        background: var(--input-bg);
        border-radius: var(--radius-lg);
        border: 1px solid var(--border-soft);
        -webkit-overflow-scrolling: touch;
    }

    .msg-wrapper { margin-bottom: 12px; clear: both; display: flex; flex-direction: column; }
    .msg-wrapper.mine { align-items: flex-end; }
    .msg-wrapper.other { align-items: flex-start; }
    .msg-sender-tag { font-size: 0.74rem; color: var(--text-muted); margin-bottom: 3px; font-weight: 500; padding: 0 4px; }

    .msg { max-width: 78%; padding: 9px 14px; border-radius: 16px; word-break: break-word; line-height: 1.45; }
    .msg-mine { background: var(--accent-strong); color: #fff; border-bottom-right-radius: 4px; }
    .msg-other { background: var(--raised); color: var(--text-color); border-bottom-left-radius: 4px; border: 1px solid var(--border-soft); }
    .msg-image { max-width: 280px; max-height: 280px; border-radius: var(--radius); display: block; margin: 4px 0; cursor: pointer; }
    .msg-time { font-size: 0.68rem; opacity: 0.65; margin-top: 3px; display: block; text-align: right; }

    .msg-input-bar { display: flex; gap: 10px; margin-top: 12px; align-items: center; flex-shrink: 0; }
    .msg-input-bar input[type=text] { margin: 0; flex: 1; }

    .btn-gallery {
        background: var(--raised);
        border: 1px solid var(--border-soft);
        color: var(--text-color);
        padding: 10px 14px;
        border-radius: var(--radius);
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        transition: background 0.15s ease;
        flex-shrink: 0;
    }
    .btn-gallery:hover {
        background: var(--raised-hover);
        color: var(--text-strong);
    }

    .minigame-frame {
        height: 100%;
        min-height: 560px;
        margin: -28px;
        overflow: hidden;
        border-radius: var(--radius);
        background: var(--bg-main);
    }
    .minigame-frame iframe {
        display: block;
        width: 100%;
        height: 100%;
        min-height: 560px;
        border: 0;
    }

    .admin-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
        gap: 16px;
    }

    @media (max-width: 768px) {
        :root {
            --bottom-nav-height: 68px;
        }
        body { padding: 0; }
        .app-viewport {
            padding: 0;
            height: 100dvh;
        }
        .chs-top-banner { border-radius: 0; font-size: 0.8rem; }
        .chs-top-banner img.banner-image { height: 20px; max-width: 64px; }
        .card-shell {
            height: 100dvh;
            max-height: none;
            max-width: 100vw;
            border-radius: 0;
            border: none;
        }
        .top-header { padding: 0 16px; height: 54px; }
        .main-body {
            padding: 16px 16px 28px 16px;
        }
        .card { padding: 18px; border-radius: var(--radius-lg); }

        .bottom-bar {
            padding: 4px 6px calc(4px + env(safe-area-inset-bottom, 0px)) 6px;
        }
        .bottom-nav {
            gap: 2px;
        }
        .bottom-link {
            gap: 3px;
            padding: 2px 1px;
            font-size: 0.66rem;
        }
        .bottom-link svg {
            width: 20px;
            height: 20px;
        }

        .user-cards-grid {
            grid-template-columns: 1fr;
        }
        .rbx-header { gap: 16px; }
        .rbx-avatar-container { width: 80px; height: 80px; }
        .rbx-username { font-size: 1.3rem; }
        .msg { max-width: 86%; }
    }

    @media (prefers-reduced-motion: reduce) {
        * { transition: none !important; }
    }
</style>
"""

AUTH_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>CHS Web - Auth</title>
    """ + COMMON_STYLES + """
    <style>
        body { display: flex; align-items: center; justify-content: center; overflow-y: auto; }
        .auth-card {
            width: 100%;
            max-width: 400px;
            padding: 30px;
            background: var(--subcard-bg);
            border: 1px solid var(--border-soft);
            border-radius: 16px;
            box-shadow: 0 20px 48px rgba(0, 0, 0, 0.35);
        }
        .auth-card form button { margin-top: 8px; }
        .auth-card h3 { margin: 0 0 6px 0; font-size: 1.05rem; font-weight: 600; color: var(--text-strong); }
    </style>
</head>
<body>
    <div class="chs-top-banner" id="globalBanner" style="border-radius: 16px 16px 0 0; margin-bottom: -1px; width: 100%; max-width: 400px; {% if not (banner and banner.active and (banner.text or banner.image)) %}display: none;{% endif %}">
        <img id="globalBannerImage" class="banner-image" alt="" {% if banner and banner.image %}src="/banner_uploads/{{ banner.image }}"{% else %}style="display: none;"{% endif %}>
        <span id="globalBannerText">{{ banner.text if banner else '' }}</span>
    </div>
    <div class="auth-card" {% if banner and banner.active and (banner.text or banner.image) %}style="border-top-left-radius: 0; border-top-right-radius: 0;"{% endif %}>
        <h2 style="margin-top:0; text-align:center; color: var(--text-strong); display: flex; align-items: center; justify-content: center; gap: 8px;">
            """ + ICONS["logo"] + """ CHS Web
        </h2>
        {% if error %}<div class="alert">{{ error }}</div>{% endif %}
        {% if success %}<div class="alert alert-success">{{ success }}</div>{% endif %}

        <h3>Sign In</h3>
        <form action="/login" method="POST">
            <input type="text" name="username" placeholder="Username" required autocomplete="username">
            <input type="password" name="password" placeholder="Password" required autocomplete="current-password">
            <button type="submit" style="width: 100%;">Log In</button>
        </form>

        <hr style="margin: 20px 0; border: none; border-top: 1px solid var(--border-color);">

        <h3>Create Account</h3>
        <form action="/register" method="POST">
            <input type="text" name="username" placeholder="Choose Username" required autocomplete="username">
            <input type="password" name="password" placeholder="Choose Password" required autocomplete="new-password">
            <button type="submit" class="btn-success" style="width: 100%;">Create Account</button>
        </form>
    </div>

    <script>
    function applyBanner(b) {
        const bannerEl = document.getElementById('globalBanner');
        const textEl = document.getElementById('globalBannerText');
        const imgEl = document.getElementById('globalBannerImage');
        const card = document.querySelector('.auth-card');
        if (!bannerEl || !textEl || !imgEl) return;
        const shouldBeVisible = !!b.active && (!!b.text || !!b.image);
        if (shouldBeVisible) {
            textEl.innerText = b.text || '';
            if (b.image) {
                imgEl.src = '/banner_uploads/' + b.image;
                imgEl.style.display = '';
            } else {
                imgEl.style.display = 'none';
                imgEl.removeAttribute('src');
            }
            bannerEl.style.display = 'flex';
            if (card) {
                card.style.borderTopLeftRadius = '0';
                card.style.borderTopRightRadius = '0';
            }
        } else {
            bannerEl.style.display = 'none';
            if (card) {
                card.style.borderTopLeftRadius = '16px';
                card.style.borderTopRightRadius = '16px';
            }
        }
    }

    function pollBanner() {
        fetch('/api/banner')
            .then(r => r.ok ? r.json() : null)
            .then(b => { if (b) applyBanner(b); })
            .catch(() => {});
    }
    setInterval(pollBanner, 10000);
    </script>
</body>
</html>
"""

MANDATORY_RESET_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Account Security - CHS Web</title>
    """ + COMMON_STYLES + """
    <style>
        body { display: flex; align-items: center; justify-content: center; }
        .reset-card {
            width: 100%;
            max-width: 420px;
            padding: 30px;
            background: var(--subcard-bg);
            border: 1px solid var(--border-soft);
            border-radius: 16px;
            box-shadow: 0 20px 48px rgba(0, 0, 0, 0.35);
        }
    </style>
</head>
<body>
    <div class="reset-card">
        <h2 style="margin-top:0; color: #fff;">Reset Password</h2>
        <p style="color: var(--text-muted); font-size: 0.9rem; line-height: 1.5;">
            An administrator has temporarily reset your account password. For your security, please create a new custom password before continuing.
        </p>
        {% if error %}<div class="alert">{{ error }}</div>{% endif %}
        <form action="/change-temporary-password" method="POST">
            <label style="font-size: 0.85rem; color: var(--text-muted);">Enter New Password</label>
            <input type="password" name="new_password" placeholder="New Password" required autofocus>
            <button type="submit" style="width: 100%; margin-top: 10px;">Update Password & Continue</button>
        </form>
    </div>
</body>
</html>
"""

BAN_NOTICE_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Account Suspended - CHS Web</title>
    """ + COMMON_STYLES + """
    <style>
        body { display: flex; align-items: center; justify-content: center; }
        .ban-card {
            width: 100%;
            max-width: 420px;
            padding: 35px 30px;
            background-color: var(--subcard-bg);
            border: 1px solid rgba(217, 97, 95, 0.45);
            border-radius: 16px;
            text-align: center;
        }
    </style>
</head>
<body>
    <div class="ban-card">
        <h2 style="margin: 0 0 10px 0; color: #fff;">Account Suspended</h2>
        <p style="color: var(--text-muted); font-size: 0.95rem; line-height: 1.6;">
            Your account has been suspended by an administrator.
        </p>
        <a href="/logout" class="btn btn-secondary" style="margin-top: 15px;">Return to Login</a>
    </div>
</body>
</html>
"""

PAGE_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>{{ page_title }} - CHS Web</title>
    """ + COMMON_STYLES + """
</head>
<body>
<div class="app-viewport">
    <div class="chs-top-banner" id="globalBanner" {% if not (banner and banner.active and (banner.text or banner.image)) %}style="display: none;"{% endif %}>
        <img id="globalBannerImage" class="banner-image" alt="" {% if banner and banner.image %}src="/banner_uploads/{{ banner.image }}"{% else %}style="display: none;"{% endif %}>
        <span id="globalBannerText">{{ banner.text if banner else '' }}</span>
    </div>

    <div class="card-shell {% if banner and banner.active and (banner.text or banner.image) %}has-banner{% endif %}" id="cardShell">

        {% if is_own_profile %}
        <div class="roblox-modal" id="robloxEditModal">
            <div class="roblox-modal-dialog">
                <div class="roblox-modal-header">
                    <span>Edit Profile</span>
                    <span style="cursor: pointer; display: flex;" onclick="closeEditModal()">""" + ICONS["close"] + """</span>
                </div>
                <form action="/profile" method="POST" enctype="multipart/form-data">
                    <div class="roblox-modal-body">
                        <label style="font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted); font-weight: 600;">Profile Picture (PNG)</label>
                        <div>
                            <label for="pfpUpload" class="file-upload-btn">
                                """ + ICONS["camera"] + """ <span id="uploadLabel">Upload new picture</span>
                            </label>
                            <input type="file" id="pfpUpload" name="avatar" accept=".png,.jpg,.jpeg,.webp,.gif" onchange="previewUpload(this)">
                        </div>

                        <label style="font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted); font-weight: 600;">Personal Status</label>
                        <input type="text" name="status" id="statusInput" maxlength="80" value="{{ view_user.status or '' }}" placeholder="What are you doing right now?">
                        <div class="roblox-char-count"><span id="statusCount">0</span>/80</div>

                        <label style="font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted); font-weight: 600; display: block; margin-top: 8px;">About</label>
                        <textarea name="bio" id="bioInput" maxlength="500" placeholder="Write something about yourself...">{{ view_user.bio or '' }}</textarea>
                        <div class="roblox-char-count"><span id="bioCount">0</span>/500</div>

                        <div style="display: flex; justify-content: flex-end; gap: 8px; margin-top: 15px;">
                            <button type="button" class="btn btn-secondary btn-sm" onclick="closeEditModal()">Cancel</button>
                            <button type="submit" class="btn btn-sm">Save</button>
                        </div>
                    </div>
                </form>
            </div>
        </div>
        {% endif %}

        <div class="roblox-modal" id="blockConfirmModal">
            <div class="roblox-modal-dialog">
                <div class="roblox-modal-header">
                    <span>Block User</span>
                    <span style="cursor: pointer; display: flex;" onclick="closeBlockModal()">""" + ICONS["close"] + """</span>
                </div>
                <div class="roblox-modal-body">
                    <p style="color: var(--text-color); margin-top: 0; font-size: 0.95rem; line-height: 1.5;">
                        Are you sure you want to block <strong id="blockModalTargetName" style="color: var(--text-strong);"></strong>?
                    </p>
                    <form id="blockModalForm" method="POST" action="">
                        <input type="hidden" name="action" value="block">
                        <div style="display: flex; justify-content: flex-end; gap: 8px; margin-top: 20px;">
                            <button type="button" class="btn btn-secondary btn-sm" onclick="closeBlockModal()">Cancel</button>
                            <button type="submit" class="btn btn-danger btn-sm">Block</button>
                        </div>
                    </form>
                </div>
            </div>
        </div>

        <div class="main-wrapper">
            <div class="top-header">
                <div class="top-header-left">
                    <a href="/dashboard" class="brand-title" style="text-decoration: none;">
                        """ + ICONS["logo"] + """ <span>CHS Web</span>
                    </a>
                    <span style="color: var(--border-color); font-size: 1.2rem;">/</span>
                    <strong style="font-size: 1.02rem; color: var(--text-strong);">{{ header_title }}</strong>
                </div>

                <div class="top-header-right">
                    <a href="/profile" class="header-user-btn" title="View Profile">
                        <div class="avatar-wrapper">
                            {% if user.avatar %}
                                <img src="/avatars/{{ user.avatar }}" class="header-user-avatar" alt="">
                            {% else %}
                                <div class="header-user-avatar">{{ user.username[0]|upper }}</div>
                            {% endif %}
                            <div class="status-dot dot-online" style="width: 8px; height: 8px; bottom: -1px; right: -1px;"></div>
                        </div>
                        <span class="header-user-name">{{ user.username }}</span>
                    </a>
                </div>
            </div>

            <main class="main-body">
                {% if active_page == 'dashboard' %}
                    <div class="card" style="text-align: center; padding: 40px 20px;">
                        <div style="display: flex; justify-content: center; margin-bottom: 15px;">
                            <a href="/profile" title="Go to Profile" style="display: inline-block; text-decoration: none;">
                                <div class="avatar-wrapper">
                                    {% if user.avatar %}
                                        <img src="/avatars/{{ user.avatar }}" class="header-user-avatar" style="width: 54px; height: 54px; border-width: 2px;" alt="">
                                    {% else %}
                                        <div class="header-user-avatar" style="width: 54px; height: 54px; font-size: 1.4rem; border-width: 2px;">{{ user.username[0]|upper }}</div>
                                    {% endif %}
                                    <div class="status-dot dot-online" style="width: 14px; height: 14px; bottom: 2px; right: 2px;"></div>
                                </div>
                            </a>
                        </div>
                        <h1 style="margin: 0 0 8px 0; font-size: 1.8rem; color: var(--text-strong);">Welcome to CHS Web, {{ user.username }}</h1>
                        <p style="color: var(--text-muted); max-width: 500px; margin: 0 auto 20px auto; font-size: 1rem;">
                            {{ user.status or '' }}
                        </p>
                        <div style="display: flex; justify-content: center; gap: 10px; flex-wrap: wrap;">
                            <a href="/chat/public" class="btn">""" + ICONS["chats"] + """ Open Public Chat</a>
                            <a href="/users" class="btn btn-secondary">""" + ICONS["users"] + """ Find Users</a>
                            {% if user.is_admin %}
                                <a href="/admin" class="btn" >""" + ICONS["admin"] + """ Admin Panel</a>
                            {% endif %}
                        </div>
                    </div>

                {% elif active_page == 'admin' %}
                    {% if admin_message %}<div class="alert alert-success">{{ admin_message }}</div>{% endif %}
                    {% if admin_error %}<div class="alert">{{ admin_error }}</div>{% endif %}

                    <div class="card">
                        <h3 style="margin-top:0; color: var(--text-strong);">Global Announcement Banner</h3>
                        <p style="font-size: 0.85rem; color: var(--text-muted); margin-top: -5px;">
                            Displays a notification bar across the top of CHS Web for all users. You can add an optional small image (shown inline with the text).
                        </p>
                        <form action="/admin/banner" method="POST" enctype="multipart/form-data" style="display: flex; flex-direction: column; gap: 10px;">
                            <input type="text" name="banner_text" value="{{ banner.text if banner else '' }}" placeholder="Type announcement text..." autocomplete="off">

                            {% if banner and banner.image %}
                                <div class="banner-current-image">
                                    <img src="/banner_uploads/{{ banner.image }}" alt="Current banner image">
                                    <div style="flex: 1; min-width: 0;">
                                        <div style="font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted); font-weight: 600;">Current Image</div>
                                        <div style="font-size: 0.85rem; color: var(--text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ banner.image }}</div>
                                    </div>
                                </div>
                            {% endif %}

                            <div>
                                <label for="bannerImageUpload" class="file-upload-btn" style="margin-bottom: 0;">
                                    """ + ICONS["camera"] + """ <span id="bannerUploadLabel">{% if banner and banner.image %}Replace image{% else %}Upload small image{% endif %}</span>
                                </label>
                                <input type="file" id="bannerImageUpload" name="banner_image" accept=".png,.jpg,.jpeg,.webp,.gif" onchange="previewBannerUpload(this)">
                            </div>

                            <div style="display: flex; gap: 10px; flex-wrap: wrap;">
                                <button type="submit" name="action" value="set" class="btn">Update Banner</button>
                                {% if banner and banner.image %}
                                    <button type="submit" name="action" value="remove_image" class="btn btn-secondary">Remove Image</button>
                                {% endif %}
                                <button type="submit" name="action" value="clear" class="btn btn-secondary">Clear / Disable Banner</button>
                            </div>
                        </form>
                    </div>

                    <div class="admin-grid">
                        <div class="card">
                            <h3 style="margin-top:0;">Reset User Password</h3>
                            <p style="font-size: 0.85rem; color: var(--text-muted); margin-top: -5px;">
                                Generates a random 4-character temporary password. The user will be required to change it on their next login.
                            </p>
                            <form action="/admin/reset-password" method="POST">
                                <input type="text" name="target_username" placeholder="Username..." required autocomplete="off">
                                <button type="submit" class="btn btn-secondary" style="width: 100%;">Generate 4-Char Password</button>
                            </form>
                        </div>

                        <div class="card">
                            <h3 style="margin-top:0;">Ban / Unban User</h3>
                            <p style="font-size: 0.85rem; color: var(--text-muted); margin-top: -5px;">
                                Manage user platform access.
                            </p>
                            <form action="/admin/toggle-ban" method="POST">
                                <input type="text" name="target_username" placeholder="Username..." required autocomplete="off">
                                <div style="display: flex; gap: 10px;">
                                    <button type="submit" name="action" value="ban" class="btn-danger" style="flex:1;">Ban User</button>
                                    <button type="submit" name="action" value="unban" class="btn-success" style="flex:1;">Unban User</button>
                                </div>
                            </form>
                        </div>

                        <div class="card">
                            <h3 style="margin-top:0;">Add Administrator</h3>
                            <p style="font-size: 0.85rem; color: var(--text-muted); margin-top: -5px;">
                                Grant full administrative privileges to a user.
                            </p>
                            <form action="/admin/add-admin" method="POST">
                                <input type="text" name="target_username" placeholder="Username..." required autocomplete="off">
                                <button type="submit" class="btn" style="width: 100%;">Grant Admin</button>
                            </form>
                        </div>
                    </div>

                {% elif active_page == 'chat_public' %}
                    <div class="chat-container">
                        <div class="chat-header-bar">
                            <div style="display: flex; align-items: center; gap: 10px;">
                                <div class="list-avatar" style="width: 36px; height: 36px; background: rgba(92, 184, 92, 0.15); color: var(--success); border-color: rgba(92, 184, 92, 0.3);">
                                    """ + ICONS["globe"] + """
                                </div>
                                <div>
                                    <strong style="color: var(--text-strong); font-size: 1.05rem;">Public Community Chat</strong>
                                    <div style="font-size: 0.75rem; color: var(--success); font-weight: 500;">
                                        Live Community Room
                                    </div>
                                </div>
                            </div>
                        </div>
                        <div class="chat-box" id="publicChatBox"></div>
                        <div class="msg-input-bar">
                            <label for="publicChatImageInput" class="btn-gallery" title="Attach Image">
                                """ + ICONS["gallery"] + """
                            </label>
                            <input type="file" id="publicChatImageInput" accept=".png,.jpg,.jpeg,.webp,.gif" onchange="uploadPublicChatImage(this)">

                            <input type="text" id="publicMsgInput" placeholder="Write a message to everyone..." autocomplete="off">
                            <button id="publicSendBtn" onclick="sendPublicMessage()">""" + ICONS["send"] + """</button>
                        </div>
                    </div>

                    <script>
                        const currentUserId = {{ user.id }};
                        let lastPublicCount = -1;
                        let isFetchingPublic = false;

                        async function fetchPublicMessages(force = false) {
                            if (isFetchingPublic && !force) return;
                            isFetchingPublic = true;

                            try {
                                const controller = new AbortController();
                                const timeoutId = setTimeout(() => controller.abort(), 2000);

                                const res = await fetch('/api/public-messages', { signal: controller.signal });
                                clearTimeout(timeoutId);

                                if (!res.ok) {
                                    isFetchingPublic = false;
                                    return;
                                }
                                const messages = await res.json();

                                if (messages.length !== lastPublicCount || force) {
                                    lastPublicCount = messages.length;
                                    const chatBox = document.getElementById('publicChatBox');
                                    chatBox.innerHTML = '';

                                    messages.forEach(m => {
                                        const isMine = m.sender_id === currentUserId;
                                        const wrapper = document.createElement('div');
                                        wrapper.className = 'msg-wrapper ' + (isMine ? 'mine' : 'other');

                                        if (!isMine) {
                                            const tag = document.createElement('div');
                                            tag.className = 'msg-sender-tag';
                                            tag.innerText = m.sender_username;
                                            wrapper.appendChild(tag);
                                        }

                                        const div = document.createElement('div');
                                        div.className = 'msg ' + (isMine ? 'msg-mine' : 'msg-other');

                                        let bodyHtml = '';
                                        if (m.image) {
                                            bodyHtml += `<a href="/chat_uploads/${m.image}" target="_blank"><img src="/chat_uploads/${m.image}" class="msg-image" alt="Image"></a>`;
                                        }
                                        if (m.content) {
                                            bodyHtml += `<div>${escapeHtml(m.content)}</div>`;
                                        }
                                        bodyHtml += `<span class="msg-time">${m.timestamp}</span>`;

                                        div.innerHTML = bodyHtml;
                                        wrapper.appendChild(div);
                                        chatBox.appendChild(wrapper);
                                    });

                                    chatBox.scrollTop = chatBox.scrollHeight;
                                }
                            } catch (e) {
                            } finally {
                                isFetchingPublic = false;
                            }
                        }

                        async function sendPublicMessage() {
                            const input = document.getElementById('publicMsgInput');
                            const content = input.value.trim();
                            if (!content) return;

                            input.value = '';
                            try {
                                await fetch('/api/public-messages', {
                                    method: 'POST',
                                    headers: {'Content-Type': 'application/json'},
                                    body: JSON.stringify({ content })
                                });
                                fetchPublicMessages(true);
                            } catch(e) {
                                console.error(e);
                            }
                        }

                        async function uploadPublicChatImage(fileInput) {
                            if (!fileInput.files || !fileInput.files[0]) return;
                            const file = fileInput.files[0];
                            const chatBox = document.getElementById('publicChatBox');

                            const tempWrapper = document.createElement('div');
                            tempWrapper.className = 'msg-wrapper mine';
                            const tempDiv = document.createElement('div');
                            tempDiv.className = 'msg msg-mine';
                            tempDiv.innerHTML = `<div style="font-style: italic; opacity: 0.8; padding: 10px;">Uploading image...</div><span class="msg-time">Just now</span>`;
                            tempWrapper.appendChild(tempDiv);
                            chatBox.appendChild(tempWrapper);
                            chatBox.scrollTop = chatBox.scrollHeight;

                            const formData = new FormData();
                            formData.append('image', file);

                            try {
                                await fetch('/api/public-messages/upload-image', {
                                    method: 'POST',
                                    body: formData
                                });
                                fileInput.value = '';
                                fetchPublicMessages(true);
                            } catch(e) {
                                console.error("Image upload failed:", e);
                                tempWrapper.remove();
                            }
                        }

                        document.getElementById('publicMsgInput').addEventListener('keydown', function(e) {
                            if (e.key === 'Enter') {
                                e.preventDefault();
                                sendPublicMessage();
                            }
                        });

                        function escapeHtml(text) {
                            const div = document.createElement('div');
                            div.innerText = text;
                            return div.innerHTML;
                        }

                        fetchPublicMessages(true);
                        setInterval(fetchPublicMessages, 2500);
                    </script>

                {% elif active_page == 'minigame' %}
                    <div class="minigame-frame">
                        <iframe src="/minigame/game" title="Fruit Merge Infinite" loading="eager"></iframe>
                    </div>

                {% elif active_page == 'users' %}
                    <div class="card">
                        <h3 style="margin-top:0;">Community Directory</h3>
                        <div class="user-cards-grid">
                        {% for u in all_users %}
                            <div class="big-user-card">
                                <div class="big-card-avatar-wrapper">
                                    {% if u.avatar %}
                                        <img src="/avatars/{{ u.avatar }}" class="big-card-avatar" alt="">
                                    {% else %}
                                        <div class="big-card-avatar">{{ u.username[0]|upper }}</div>
                                    {% endif %}
                                    <div class="big-card-dot {% if u.is_online %}dot-online{% else %}dot-offline{% endif %}"></div>
                                </div>

                                <h4 class="big-card-username">
                                    <span>{{ u.username }}</span>
                                    {% if u.is_admin %}
                                        <span style="font-size: 0.65rem; background: var(--primary); color: #111; padding: 1px 6px; border-radius: 4px; vertical-align: middle;">ADMIN</span>
                                    {% endif %}
                                    {% if u.is_banned %}
                                        <span style="font-size: 0.65rem; background: var(--danger); color: var(--text-strong); padding: 1px 6px; border-radius: 4px; vertical-align: middle;">BANNED</span>
                                    {% endif %}
                                </h4>

                                <div style="font-size: 0.78rem; color: {% if u.is_online %}var(--success){% else %}var(--text-muted){% endif %}; font-weight: 500; margin-top: 3px;">
                                    {{ u.online_label }}
                                </div>

                                <div class="big-card-status">
                                    {% if u.status %}&ldquo;{{ u.status }}&rdquo;{% endif %}
                                </div>

                                <div class="big-card-actions">
                                    <a href="/profile/{{ u.id }}" class="btn btn-sm btn-secondary">Profile</a>
                                </div>
                            </div>
                        {% endfor %}
                        </div>
                    </div>

                {% elif active_page == 'profile' %}
                    {% if message %}<div class="alert alert-success">{{ message }}</div>{% endif %}

                    <div class="card">
                        <div class="rbx-header">
                            <div class="rbx-avatar-container">
                                {% if view_user.avatar %}
                                    <img src="/avatars/{{ view_user.avatar }}" class="rbx-avatar-img" alt="">
                                {% else %}
                                    <span class="rbx-avatar-initial">{{ view_user.username[0]|upper }}</span>
                                {% endif %}
                            </div>
                            <div class="rbx-info">
                                <div class="rbx-display-row">
                                    <div class="rbx-user-title-group">
                                        <h2 class="rbx-username">{{ view_user.username }}</h2>
                                        {% if view_user.is_admin %}
                                            <span style="font-size: 0.7rem; background: var(--primary); color: #111; padding: 2px 7px; border-radius: 4px; font-weight: 700; flex-shrink: 0;">ADMIN</span>
                                        {% endif %}
                                        {% if is_own_profile %}
                                            <button class="btn btn-secondary btn-sm" onclick="openEditModal()" title="Edit Profile" style="padding: 5px 8px; flex-shrink: 0;">
                                                """ + ICONS["edit"] + """
                                            </button>
                                        {% endif %}
                                    </div>

                                    {% if not is_own_profile %}
                                        <div class="dots-menu-container">
                                            <button type="button" class="dots-btn" onclick="toggleDotsMenu(event)" title="More Actions">
                                                """ + ICONS["dots"] + """
                                            </button>
                                            <div class="dots-dropdown" id="dotsDropdownMenu">
                                                {% if is_blocked_by_viewer %}
                                                    <form action="/unblock/{{ view_user.id }}" method="POST" style="margin: 0;">
                                                        <button type="submit" class="dots-dropdown-item">
                                                            """ + ICONS["slash"] + """ Unblock User
                                                        </button>
                                                    </form>
                                                {% else %}
                                                    <button type="button" class="dots-dropdown-item danger" onclick="promptBlockUser({{ view_user.id }}, '{{ view_user.username }}')">
                                                        """ + ICONS["slash"] + """ Block User
                                                    </button>
                                                {% endif %}
                                            </div>
                                        </div>
                                    {% endif %}
                                </div>

                                <div class="rbx-handle">@{{ view_user.username }}</div>
                                <div class="online-indicator-text {% if profile_is_online %}is-online{% else %}is-offline{% endif %}">
                                    <span style="width: 8px; height: 8px; border-radius: 50%; background: currentColor; display: inline-block;"></span>
                                    {{ profile_online_label }}
                                </div>
                                {% if view_user.status %}
                                    <div>
                                        <div class="rbx-status-bubble">
                                            &ldquo;{{ view_user.status }}&rdquo;
                                        </div>
                                    </div>
                                {% endif %}
                            </div>
                        </div>

                        <div class="rbx-stats-bar">
                            <div class="rbx-stat-item">
                                <span class="rbx-stat-val">{{ view_user.joined_date or '2026' }}</span>
                                <span class="rbx-stat-lbl">Joined</span>
                            </div>
                        </div>
                    </div>

                    <div class="card">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                            <h3 style="margin: 0; font-size: 1.05rem;">About</h3>
                            {% if is_own_profile %}
                                <a href="javascript:void(0)" onclick="openEditModal()" style="font-size: 0.8rem; color: var(--primary); text-decoration: none;">Edit Bio</a>
                            {% endif %}
                        </div>
                        <p style="margin: 0; font-size: 0.95rem; line-height: 1.6; color: var(--text-color); white-space: pre-wrap;">{{ view_user.bio or 'No personal bio has been added yet.' }}</p>
                    </div>
                {% endif %}
            </main>
        </div>

        <nav class="bottom-bar" id="bottomBar">
            <div class="bottom-nav">
                <a href="/dashboard" class="bottom-link {% if active_page == 'dashboard' %}active{% endif %}">
                    """ + ICONS["dashboard"] + """
                    <span class="label-text">Dashboard</span>
                </a>

                <a href="/chat/public" class="bottom-link {% if active_page == 'chat_public' %}active{% endif %}">
                    """ + ICONS["chats"] + """
                    <span class="label-text">Chat</span>
                </a>

                <a href="/users" class="bottom-link {% if active_page == 'users' %}active{% endif %}">
                    """ + ICONS["users"] + """
                    <span class="label-text">Users</span>
                </a>

                <a href="/minigame" class="bottom-link {% if active_page == 'minigame' %}active{% endif %}">
                    """ + ICONS["fruit"] + """
                    <span class="label-text">Minigame</span>
                </a>

                {% if user.is_admin %}
                    <a href="/admin" class="bottom-link {% if active_page == 'admin' %}active{% endif %}">
                        """ + ICONS["admin"] + """
                        <span class="label-text">Admin</span>
                    </a>
                {% endif %}

                <a href="/logout" class="bottom-link btn-logout-nav" title="Sign Out">
                    """ + ICONS["logout"] + """
                    <span class="label-text">Sign Out</span>
                </a>
            </div>
        </nav>
    </div>
</div>

<script>
    function openEditModal() {
        const modal = document.getElementById('robloxEditModal');
        if (modal) {
            modal.classList.add('open');
            updateCounts();
        }
    }

    function closeEditModal() {
        const modal = document.getElementById('robloxEditModal');
        if (modal) {
            modal.classList.remove('open');
        }
    }

    function updateCounts() {
        const statusInput = document.getElementById('statusInput');
        const bioInput = document.getElementById('bioInput');
        if (statusInput) document.getElementById('statusCount').innerText = statusInput.value.length;
        if (bioInput) document.getElementById('bioCount').innerText = bioInput.value.length;
    }

    function previewUpload(input) {
        if (input.files && input.files[0]) {
            document.getElementById('uploadLabel').innerText = input.files[0].name;
        }
    }

    function previewBannerUpload(input) {
        const label = document.getElementById('bannerUploadLabel');
        if (input.files && input.files[0] && label) {
            label.innerText = input.files[0].name;
        }
    }

    function promptBlockUser(userId, username) {
        const modal = document.getElementById('blockConfirmModal');
        const form = document.getElementById('blockModalForm');
        const targetName = document.getElementById('blockModalTargetName');
        if (modal && form && targetName) {
            targetName.innerText = username;
            form.action = `/block/${userId}`;
            modal.classList.add('open');
        }
    }

    function closeBlockModal() {
        const modal = document.getElementById('blockConfirmModal');
        if (modal) modal.classList.remove('open');
    }

    function toggleDotsMenu(e) {
        e.stopPropagation();
        const menu = document.getElementById('dotsDropdownMenu');
        if (menu) menu.classList.toggle('show');
    }

    window.addEventListener('click', function(e) {
        const menu = document.getElementById('dotsDropdownMenu');
        if (menu && menu.classList.contains('show')) {
            menu.classList.remove('show');
        }
    });

    const sIn = document.getElementById('statusInput');
    const bIn = document.getElementById('bioInput');
    if (sIn) sIn.addEventListener('input', updateCounts);
    if (bIn) bIn.addEventListener('input', updateCounts);

    function sendHeartbeat() {
        fetch('/api/heartbeat', { method: 'POST' }).catch(() => {});
    }
    setInterval(sendHeartbeat, 15000);

    function applyBanner(b) {
        const bannerEl = document.getElementById('globalBanner');
        const textEl = document.getElementById('globalBannerText');
        const imgEl = document.getElementById('globalBannerImage');
        const shell = document.getElementById('cardShell');
        if (!bannerEl || !textEl || !imgEl) return;

        const currentlyVisible = bannerEl.style.display !== 'none';
        const shouldBeVisible = !!b.active && (!!b.text || !!b.image);

        if (shouldBeVisible) {
            textEl.innerText = b.text || '';
            if (b.image) {
                imgEl.src = '/banner_uploads/' + b.image;
                imgEl.style.display = '';
            } else {
                imgEl.style.display = 'none';
                imgEl.removeAttribute('src');
            }
            if (!currentlyVisible) {
                bannerEl.style.display = 'flex';
                if (shell) shell.classList.add('has-banner');
            }
        } else {
            if (currentlyVisible) {
                bannerEl.style.display = 'none';
                if (shell) shell.classList.remove('has-banner');
            }
        }
    }

    function pollBanner() {
        fetch('/api/banner')
            .then(r => r.ok ? r.json() : null)
            .then(b => { if (b) applyBanner(b); })
            .catch(() => {});
    }
    setInterval(pollBanner, 10000);
</script>
</body>
</html>
"""

CACHED_PAGE_TEMPLATE = Template(PAGE_TEMPLATE)
CACHED_AUTH_TEMPLATE = Template(AUTH_TEMPLATE)
CACHED_RESET_TEMPLATE = Template(MANDATORY_RESET_TEMPLATE)
CACHED_BAN_TEMPLATE = Template(BAN_NOTICE_TEMPLATE)


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    touch_user_activity(user_id)
    data = load_data()
    user = next((u for u in data.get("users", []) if u["id"] == user_id), None)
    if not user:
        return None
    if user.get("is_banned"):
        session.clear()
        return None
    return user


@app.route("/favicon.ico")
def serve_favicon():
    return static_file("favicon.ico", root=BASE_DIR, mimetype="image/vnd.microsoft.icon")


@app.route("/favicon-16x16.png")
def serve_favicon_16():
    return static_file("favicon-16x16.png", root=BASE_DIR, mimetype="image/png")


@app.route("/favicon-32x32.png")
def serve_favicon_32():
    return static_file("favicon-32x32.png", root=BASE_DIR, mimetype="image/png")


@app.route("/apple-touch-icon.png")
def serve_apple_touch_icon():
    return static_file("apple-touch-icon.png", root=BASE_DIR, mimetype="image/png")


@app.route("/android-chrome-192x192.png")
def serve_android_icon_192():
    return static_file("android-chrome-192x192.png", root=BASE_DIR, mimetype="image/png")


@app.route("/android-chrome-512x512.png")
def serve_android_icon_512():
    return static_file("android-chrome-512x512.png", root=BASE_DIR, mimetype="image/png")


@app.route("/site.webmanifest")
def serve_manifest():
    return static_file("site.webmanifest", root=BASE_DIR, mimetype="application/manifest+json")


LOADERIO_TOKEN = "loaderio-1048ab4f4a9798e908f008ddfe4f533c"


@app.route(f"/{LOADERIO_TOKEN}.txt")
@app.route(f"/{LOADERIO_TOKEN}.html")
@app.route(f"/{LOADERIO_TOKEN}/")
@app.route(f"/{LOADERIO_TOKEN}")
def serve_loaderio_token():
    return LOADERIO_TOKEN


@app.route("/")
def index():
    if "user_id" in session:
        redirect("/dashboard")
    data = load_data()
    return CACHED_AUTH_TEMPLATE.render(banner=data.get("banner"))


@app.route("/register", method="POST")
def register():
    username = request.forms.get("username", "").strip()
    password = request.forms.get("password", "")

    if not username or not password:
        return CACHED_AUTH_TEMPLATE.render(error="All fields are required.", banner=load_data().get("banner"))

    data = load_data()
    if any(u["username"].lower() == username.lower() for u in data["users"]):
        return CACHED_AUTH_TEMPLATE.render(error="Username is already taken.", banner=load_data().get("banner"))

    new_id = max([u["id"] for u in data["users"]], default=0) + 1
    is_first_user = len(data["users"]) == 0

    new_user = {
        "id": new_id,
        "username": username,
        "password_hash": generate_password_hash(password),
        "status": "",
        "bio": "",
        "avatar": None,
        "is_admin": is_first_user,
        "is_banned": False,
        "must_change_password": False,
        "last_seen": time.time(),
        "joined_date": datetime.now().strftime("%Y"),
    }

    data["users"].append(new_user)
    save_data(data)

    session["user_id"] = new_id
    redirect("/dashboard")


@app.route("/login", method="POST")
def login():
    username = request.forms.get("username", "").strip()
    password = request.forms.get("password", "")

    data = load_data()
    user = next((u for u in data["users"] if u["username"].lower() == username.lower()), None)

    if user is None or not check_password_hash(user["password_hash"], password):
        return CACHED_AUTH_TEMPLATE.render(error="Invalid username or password.", banner=data.get("banner"))

    if user.get("is_banned"):
        return CACHED_BAN_TEMPLATE.render()

    if user.get("must_change_password"):
        session["pending_reset_user_id"] = user["id"]
        return CACHED_RESET_TEMPLATE.render(error=None)

    touch_user_activity(user["id"])
    session["user_id"] = user["id"]
    redirect("/dashboard")


@app.route("/change-temporary-password", method="POST")
def change_temporary_password():
    user_id = session.get("pending_reset_user_id")
    if not user_id:
        redirect("/")

    new_password = request.forms.get("new_password", "").strip()
    if len(new_password) < 4:
        return CACHED_RESET_TEMPLATE.render(error="Password must be at least 4 characters long.")

    data = load_data()
    user = next((u for u in data["users"] if u["id"] == user_id), None)
    if not user:
        session.clear()
        redirect("/")

    user["password_hash"] = generate_password_hash(new_password)
    user["must_change_password"] = False
    touch_user_activity(user["id"])
    save_data(data)

    session.pop("pending_reset_user_id", None)
    session["user_id"] = user["id"]
    redirect("/dashboard")


@app.route("/logout")
def logout():
    session.clear()
    redirect("/")


@app.route("/api/heartbeat", method="POST")
def heartbeat():
    user_id = session.get("user_id")
    if user_id:
        touch_user_activity(user_id)
        return jsonify({"status": "ok"})
    return jsonify({"error": "Unauthorized"}, 401)


@app.route("/api/banner")
def api_banner():
    data = load_data()
    banner = data.get("banner", default_banner())
    return jsonify({
        "active": bool(banner.get("active")),
        "text": banner.get("text", ""),
        "image": banner.get("image"),
    })


@app.route("/avatars/<filename:path>")
def serve_avatar(filename):
    clean_name = secure_filename(filename)
    return static_file(clean_name, root=UPLOAD_FOLDER)


@app.route("/chat_uploads/<filename:path>")
def serve_chat_upload(filename):
    clean_name = secure_filename(filename)
    return static_file(clean_name, root=CHAT_UPLOAD_FOLDER)


@app.route("/banner_uploads/<filename:path>")
def serve_banner_upload(filename):
    clean_name = secure_filename(filename)
    return static_file(clean_name, root=BANNER_UPLOAD_FOLDER)


@app.route("/minigame/game")
def minigame_game():
    if "user_id" not in session:
        redirect("/")
    return load_minigame_html()


@app.route("/minigame")
def minigame():
    user = get_current_user()
    if not user:
        session.clear()
        redirect("/")
    data = load_data()
    return CACHED_PAGE_TEMPLATE.render(
        page_title="Minigame",
        header_title="Minigame",
        active_page="minigame",
        user=user,
        banner=data.get("banner"),
    )


@app.route("/api/minigame-leaderboard")
def api_minigame_leaderboard():
    if "user_id" not in session:
        return jsonify({"error": "Unauthorized"}, 401)
    data = load_data()
    current_user_id = session["user_id"]
    leaderboard = []
    for user in data.get("users", []):
        leaderboard.append({
            "username": user.get("username", "Unknown"),
            "score": int(user.get("minigame_score", 0) or 0),
            "is_current": user.get("id") == current_user_id,
        })
    leaderboard.sort(key=lambda entry: (-entry["score"], entry["username"].lower()))
    return jsonify({"leaderboard": leaderboard[:10]})


@app.route("/api/minigame-score", method=["GET", "POST"])
def api_minigame_score():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Unauthorized"}, 401)
    data = load_data()
    user = next((u for u in data.get("users", []) if u.get("id") == user_id), None)
    if not user:
        return jsonify({"error": "User not found"}, 404)
    if request.method == "POST":
        body = request.json or {}
        try:
            score = max(0, int(body.get("score", 0)))
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid score"}, 400)
        user["minigame_score"] = score
        save_data(data)
        return jsonify({"status": "ok", "score": score})
    return jsonify({"score": int(user.get("minigame_score", 0) or 0)})


@app.route("/dashboard")
def dashboard():
    user = get_current_user()
    if not user:
        session.clear()
        redirect("/")
    data = load_data()
    return CACHED_PAGE_TEMPLATE.render(
        page_title="Dashboard",
        header_title="Dashboard",
        active_page="dashboard",
        user=user,
        banner=data.get("banner"),
    )


@app.route("/chat/public")
def chat_public():
    user = get_current_user()
    if not user:
        session.clear()
        redirect("/")
    data = load_data()
    return CACHED_PAGE_TEMPLATE.render(
        page_title="Public Chat",
        header_title="Public Chat Room",
        active_page="chat_public",
        user=user,
        banner=data.get("banner"),
    )


@app.route("/api/public-messages", method=["GET", "POST"])
def api_public_messages():
    if "user_id" not in session:
        return jsonify({"error": "Unauthorized"}, 401)
    user_id = session["user_id"]
    touch_user_activity(user_id)
    data = load_data()
    user = next((u for u in data["users"] if u["id"] == user_id), None)
    if not user or user.get("is_banned"):
        return jsonify({"error": "Forbidden"}, 403)
    if request.method == "POST":
        body = request.json or {}
        content = body.get("content", "").strip()
        if content:
            new_msg_id = max([m.get("id", 0) for m in data.get("public_messages", [])], default=0) + 1
            new_message = {
                "id": new_msg_id,
                "sender_id": user_id,
                "sender_username": user["username"],
                "content": content,
                "image": None,
                "timestamp": format_message_timestamp(),
                "created_at": datetime.now().isoformat(timespec="microseconds"),
            }
            data["public_messages"].append(new_message)
            save_data(data)
            return jsonify({"status": "ok"})
        return jsonify({"error": "Empty message"}, 400)
    history = sorted(data.get("public_messages", []), key=message_sort_key)[-150:]
    return jsonify(history)


@app.route("/api/public-messages/upload-image", method="POST")
def upload_public_chat_image():
    if "user_id" not in session:
        return jsonify({"error": "Unauthorized"}, 401)
    user_id = session["user_id"]
    data = load_data()
    user = next((u for u in data["users"] if u["id"] == user_id), None)
    if not user or user.get("is_banned"):
        return jsonify({"error": "Forbidden"}, 403)
    img_file = request.files.get("image")
    if not img_file or not img_file.filename or not allowed_file(img_file.filename):
        return jsonify({"error": "Invalid image format"}, 400)
    ext = img_file.filename.rsplit(".", 1)[1].lower()
    filename = f"public_{user_id}_{int(time.time()*1000)}.{ext}"
    clean_name = secure_filename(filename)
    file_path = os.path.join(CHAT_UPLOAD_FOLDER, clean_name)
    img_file.save(file_path)
    new_msg_id = max([m.get("id", 0) for m in data.get("public_messages", [])], default=0) + 1
    new_message = {
        "id": new_msg_id,
        "sender_id": user_id,
        "sender_username": user["username"],
        "content": "",
        "image": clean_name,
        "timestamp": format_message_timestamp(),
        "created_at": datetime.now().isoformat(timespec="microseconds"),
    }
    data["public_messages"].append(new_message)
    save_data(data)
    return jsonify({"status": "ok", "filename": clean_name})


@app.route("/users")
def users_list():
    user = get_current_user()
    if not user:
        session.clear()
        redirect("/")
    data = load_data()
    all_users = []
    for u in data.get("users", []):
        last_seen = last_seen_cache.get(u["id"], u.get("last_seen", 0))
        all_users.append({
            "id": u["id"],
            "username": u["username"],
            "status": u.get("status", ""),
            "avatar": u.get("avatar"),
            "is_admin": u.get("is_admin", False),
            "is_banned": u.get("is_banned", False),
            "is_online": is_user_online(last_seen),
            "online_label": format_last_online(last_seen),
        })
    return CACHED_PAGE_TEMPLATE.render(
        page_title="All Users",
        header_title="Users Directory",
        active_page="users",
        user=user,
        all_users=all_users,
        banner=data.get("banner"),
    )


@app.route("/profile", method=["GET", "POST"])
def profile():
    user = get_current_user()
    if not user:
        session.clear()
        redirect("/")
    data = load_data()
    message = None
    if request.method == "POST":
        status = request.forms.get("status", "").strip()[:80]
        bio = request.forms.get("bio", "").strip()[:500]
        avatar_file = request.files.get("avatar")
        new_avatar_filename = user.get("avatar")
        if avatar_file and avatar_file.filename and allowed_file(avatar_file.filename):
            ext = avatar_file.filename.rsplit(".", 1)[1].lower()
            filename = f"user_{user['id']}_{int(time.time())}.{ext}"
            clean_name = secure_filename(filename)
            file_path = os.path.join(UPLOAD_FOLDER, clean_name)
            avatar_file.save(file_path)
            new_avatar_filename = clean_name
        for u in data.get("users", []):
            if u["id"] == user["id"]:
                u["status"] = status
                u["bio"] = bio
                u["avatar"] = new_avatar_filename
                user = u
                break
        save_data(data)
        message = "Profile changes saved!"
    return CACHED_PAGE_TEMPLATE.render(
        page_title="Your Profile",
        header_title="Your Profile",
        active_page="profile",
        user=user,
        is_own_profile=True,
        view_user=user,
        profile_is_online=True,
        profile_online_label="Online",
        message=message,
        banner=data.get("banner"),
    )


@app.route("/profile/<user_id:int>")
def view_profile(user_id):
    current_user = get_current_user()
    if not current_user:
        session.clear()
        redirect("/")
    if user_id == current_user["id"]:
        redirect("/profile")
    data = load_data()
    view_user = next((u for u in data.get("users", []) if u["id"] == user_id), None)
    if not view_user:
        redirect("/users")
    last_seen = last_seen_cache.get(view_user["id"], view_user.get("last_seen", 0))
    profile_is_online = is_user_online(last_seen)
    profile_online_label = format_last_online(last_seen)
    is_blocked_by_viewer = is_blocked_by(data, current_user["id"], view_user["id"])
    return CACHED_PAGE_TEMPLATE.render(
        page_title=f"{view_user['username']}'s Profile",
        header_title="User Profile",
        active_page="profile",
        user=current_user,
        is_own_profile=False,
        view_user=view_user,
        profile_is_online=profile_is_online,
        profile_online_label=profile_online_label,
        is_blocked_by_viewer=is_blocked_by_viewer,
        banner=data.get("banner"),
    )


@app.route("/admin")
def admin_panel():
    user = get_current_user()
    if not user or not user.get("is_admin"):
        redirect("/dashboard")
    data = load_data()
    admin_msg = session.pop("admin_msg", None)
    admin_err = session.pop("admin_err", None)
    return CACHED_PAGE_TEMPLATE.render(
        page_title="Admin Panel",
        header_title="Admin Controls",
        active_page="admin",
        user=user,
        admin_message=admin_msg,
        admin_error=admin_err,
        banner=data.get("banner"),
    )


@app.route("/admin/banner", method="POST")
def admin_banner():
    user = get_current_user()
    if not user or not user.get("is_admin"):
        redirect("/dashboard")
    action = request.forms.get("action")
    banner_text = request.forms.get("banner_text", "").strip()
    data = load_data()
    current_banner = data.get("banner", default_banner())
    current_image = current_banner.get("image")

    if action == "clear":
        if current_image:
            delete_banner_image_file(current_image)
        data["banner"] = default_banner()
        session["admin_msg"] = "Announcement banner cleared and disabled."
    elif action == "remove_image":
        if current_image:
            delete_banner_image_file(current_image)
        data["banner"] = {
            "text": banner_text,
            "active": bool(banner_text),
            "image": None,
        }
        session["admin_msg"] = "Banner image removed."
    else:
        new_image = current_image
        banner_image = request.files.get("banner_image")
        if banner_image and banner_image.filename:
            if not allowed_file(banner_image.filename):
                session["admin_err"] = "Invalid image format. Allowed: png, jpg, jpeg, webp, gif."
                redirect("/admin")
            if current_image:
                delete_banner_image_file(current_image)
            ext = banner_image.filename.rsplit(".", 1)[1].lower()
            filename = f"banner_{int(time.time())}.{ext}"
            clean_name = secure_filename(filename)
            banner_image.save(os.path.join(BANNER_UPLOAD_FOLDER, clean_name))
            new_image = clean_name
        data["banner"] = {
            "text": banner_text,
            "active": bool(banner_text or new_image),
            "image": new_image,
        }
        session["admin_msg"] = "Announcement banner updated successfully!"

    save_data(data)
    redirect("/admin")


@app.route("/admin/reset-password", method="POST")
def admin_reset_password():
    user = get_current_user()
    if not user or not user.get("is_admin"):
        redirect("/dashboard")
    target_username = request.forms.get("target_username", "").strip()
    data = load_data()
    target = next((u for u in data["users"] if u["username"].lower() == target_username.lower()), None)
    if not target:
        session["admin_err"] = f"User '{target_username}' not found."
        redirect("/admin")
    chars = string.ascii_uppercase + string.digits
    temp_pass = "".join(secrets.choice(chars) for _ in range(4))
    target["password_hash"] = generate_password_hash(temp_pass)
    target["must_change_password"] = True
    save_data(data)
    session["admin_msg"] = f"Password for {target['username']} has been reset to: {temp_pass} (User will be forced to change it on login)."
    redirect("/admin")


@app.route("/admin/toggle-ban", method="POST")
def admin_toggle_ban():
    user = get_current_user()
    if not user or not user.get("is_admin"):
        redirect("/dashboard")
    target_username = request.forms.get("target_username", "").strip()
    action = request.forms.get("action")
    data = load_data()
    target = next((u for u in data["users"] if u["username"].lower() == target_username.lower()), None)
    if not target:
        session["admin_err"] = f"User '{target_username}' not found."
        redirect("/admin")
    if target["id"] == user["id"]:
        session["admin_err"] = "You cannot ban yourself."
        redirect("/admin")
    if action == "ban":
        target["is_banned"] = True
        session["admin_msg"] = f"User {target['username']} has been banned."
    else:
        target["is_banned"] = False
        session["admin_msg"] = f"User {target['username']} has been unbanned."
    save_data(data)
    redirect("/admin")


@app.route("/admin/add-admin", method="POST")
def admin_add_admin():
    user = get_current_user()
    if not user or not user.get("is_admin"):
        redirect("/dashboard")
    target_username = request.forms.get("target_username", "").strip()
    data = load_data()
    target = next((u for u in data["users"] if u["username"].lower() == target_username.lower()), None)
    if not target:
        session["admin_err"] = f"User '{target_username}' not found."
        redirect("/admin")
    target["is_admin"] = True
    save_data(data)
    session["admin_msg"] = f"User {target['username']} is now an Administrator."
    redirect("/admin")


@app.route("/block/<target_id:int>", method="POST")
def block_user(target_id):
    if "user_id" not in session:
        redirect("/")
    user_id = session["user_id"]
    if user_id == target_id:
        redirect("/profile")
    data = load_data()
    if not is_blocked_by(data, user_id, target_id):
        data["blocks"].append({
            "blocker_id": user_id,
            "blocked_id": target_id,
            "timestamp": time.time(),
        })
        save_data(data)
    fallback_url = request.headers.get("Referer") or f"/profile/{target_id}"
    redirect(fallback_url)


@app.route("/unblock/<target_id:int>", method="POST")
def unblock_user(target_id):
    if "user_id" not in session:
        redirect("/")
    user_id = session["user_id"]
    data = load_data()
    initial_len = len(data.get("blocks", []))
    data["blocks"] = [
        b for b in data.get("blocks", [])
        if not (b.get("blocker_id") == user_id and b.get("blocked_id") == target_id)
    ]
    if len(data["blocks"]) != initial_len:
        save_data(data)
    fallback_url = request.headers.get("Referer") or f"/profile/{target_id}"
    redirect(fallback_url)


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=3000, reloader=False, quiet=False)
