import os
import time
import secrets
import string
import hashlib
import requests
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify, Response
from datetime import timedelta, datetime
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
from psycopg2.extras import RealDictCursor

# ─────────────────────────────────────────────
#  CONFIGURATION
# ─────────────────────────────────────────────
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
SECRET_KEY        = os.environ.get("FLASK_SECRET_KEY", "CHANGE_ME_TO_A_RANDOM_STRING")

if not NEON_DATABASE_URL:
    raise RuntimeError("Missing required environment variable: NEON_DATABASE_URL")

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

DEFAULT_GAME_THUMB  = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"


# ─────────────────────────────────────────────
#  DATABASE HELPERS
# ─────────────────────────────────────────────
def get_db():
    return psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)


def db_fetchone(sql, params=()):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        cur.close(); conn.close()


def db_fetchall(sql, params=()):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close(); conn.close()


def db_execute(sql, params=()):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute(sql, params)
        conn.commit()
    finally:
        cur.close(); conn.close()


# ─────────────────────────────────────────────
#  AUTH / USER HELPERS
# ─────────────────────────────────────────────
def hash_password(pw):
    return hashlib.sha256(pw.encode()).hexdigest()


def generate_random_password(length=8):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(length))


def get_roblox_avatar_url(username):
    if not username:
        return DEFAULT_PROFILE_PIC
    try:
        r = requests.post(
            "https://users.roblox.com/v1/usernames/users",
            json={"usernames": [username], "excludeBannedUsers": True},
            timeout=5,
        )
        if r.status_code != 200:
            return DEFAULT_PROFILE_PIC
        data = r.json().get("data", [])
        if not data:
            return DEFAULT_PROFILE_PIC
        uid = data[0]["id"]
        t = requests.get(
            f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false",
            timeout=5,
        )
        if t.status_code != 200:
            return DEFAULT_PROFILE_PIC
        td = t.json().get("data", [])
        return td[0]["imageUrl"] if td else DEFAULT_PROFILE_PIC
    except Exception:
        return DEFAULT_PROFILE_PIC


def get_user(username):
    return db_fetchone("SELECT * FROM users WHERE username = %s;", (username,))


def get_all_users():
    return db_fetchall("SELECT * FROM users;")


def get_all_games(limit=None, offset=0):
    if limit is not None:
        return db_fetchall(
            "SELECT * FROM games ORDER BY position ASC LIMIT %s OFFSET %s;",
            (limit, offset),
        )
    return db_fetchall("SELECT * FROM games ORDER BY position ASC;")


def get_game(gid):
    return db_fetchone("SELECT * FROM games WHERE id = %s;", (gid,))


def get_games_count():
    row = db_fetchone("SELECT COUNT(*) AS cnt FROM games;")
    return row["cnt"] if row else 0


def get_setting(key, default=""):
    row = db_fetchone("SELECT value FROM settings WHERE key = %s;", (key,))
    return row["value"] if row else default


def set_setting(key, value):
    db_execute(
        "INSERT INTO settings (key, value) VALUES (%s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;",
        (key, value),
    )


def is_admin(username):
    u = get_user(username)
    return bool(u and u.get("is_admin"))


def get_display_name(username):
    u = get_user(username)
    return u.get("display_name", username) if u else username


def get_pfp(username):
    u = get_user(username)
    rbx = u.get("rbx") if u else None
    return get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC


def is_banned(username):
    row = db_fetchone("SELECT * FROM bans WHERE username = %s;", (username,))
    if not row:
        return False, None
    if row.get("permanent"):
        return True, row
    expiry = row.get("expires", 0)
    if expiry and expiry > 0 and time.time() > expiry:
        db_execute("DELETE FROM bans WHERE username = %s;", (username,))
        return False, None
    return True, row


def count_pending_applications():
    row = db_fetchone("SELECT COUNT(*) AS cnt FROM applications WHERE status = 'pending';")
    return row["cnt"] if row else 0


def update_last_online(username):
    db_execute("UPDATE users SET last_online = %s WHERE username = %s;", (time.time(), username))


def format_last_online(ts):
    if not ts:
        return "Never"
    diff = time.time() - float(ts)
    if diff < 60:       return "Just now"
    if diff < 3600:     m = int(diff // 60);    return f"{m}m ago"
    if diff < 86400:    h = int(diff // 3600);  return f"{h}h ago"
    if diff < 604800:   d = int(diff // 86400); return f"{d}d ago"
    return datetime.fromtimestamp(float(ts)).strftime("%b %d, %Y")


def move_game_to_position(gid, new_pos):
    games = get_all_games()
    if len(games) <= 1:
        return
    game = next((g for g in games if g["id"] == gid), None)
    if not game:
        return
    old_pos = game["position"]
    new_pos = max(0, min(new_pos, len(games) - 1))
    if old_pos == new_pos:
        return
    conn = get_db(); cur = conn.cursor()
    try:
        if new_pos > old_pos:
            cur.execute(
                "UPDATE games SET position = position - 1 WHERE position > %s AND position <= %s;",
                (old_pos, new_pos),
            )
        else:
            cur.execute(
                "UPDATE games SET position = position + 1 WHERE position >= %s AND position < %s;",
                (new_pos, old_pos),
            )
        cur.execute("UPDATE games SET position = %s WHERE id = %s;", (new_pos, gid))
        conn.commit()
    finally:
        cur.close(); conn.close()


# ─────────────────────────────────────────────
#  PASTE HELPERS
# ─────────────────────────────────────────────
def create_paste(creator, title, content, privacy, expires_at=0, password=None):
    paste_id = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
    pw = hash_password(password) if password else None
    db_execute(
        "INSERT INTO pastes (id, creator, title, content, created_at, expires_at, privacy, password, views) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0);",
        (paste_id, creator, title, content, time.time(), expires_at, privacy, pw),
    )
    return paste_id


def get_paste(paste_id):
    p = db_fetchone("SELECT * FROM pastes WHERE id = %s;", (paste_id,))
    if not p:
        return None
    if p.get("expires_at", 0) > 0 and time.time() > p["expires_at"]:
        db_execute("DELETE FROM pastes WHERE id = %s;", (paste_id,))
        return None
    return p


def update_paste(paste_id, title, content, privacy, expires_at=0, password=None):
    if password is not None:
        db_execute(
            "UPDATE pastes SET title=%s, content=%s, privacy=%s, expires_at=%s, password=%s WHERE id=%s;",
            (title, content, privacy, expires_at, hash_password(password) if password else None, paste_id),
        )
    else:
        db_execute(
            "UPDATE pastes SET title=%s, content=%s, privacy=%s, expires_at=%s WHERE id=%s;",
            (title, content, privacy, expires_at, paste_id),
        )


def delete_paste(paste_id):
    db_execute("DELETE FROM pastes WHERE id = %s;", (paste_id,))


def get_user_pastes(username):
    return db_fetchall(
        "SELECT * FROM pastes WHERE creator = %s ORDER BY created_at DESC;", (username,)
    )


def get_recent_pastes(limit=20):
    return db_fetchall(
        "SELECT * FROM pastes WHERE privacy IN ('public','unlisted') "
        "AND (expires_at = 0 OR expires_at > %s) ORDER BY created_at DESC LIMIT %s;",
        (int(time.time()), limit),
    )


# ─────────────────────────────────────────────
#  CSS
# ─────────────────────────────────────────────
CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap');

:root {
    --bg:        #0a0a0a;
    --bg2:       #111111;
    --bg3:       #161616;
    --bg4:       #1c1c1c;
    --border:    #232323;
    --border2:   #303030;
    --accent:    #f0f0f0;
    --dim:       #888;
    --muted:     #444;
    --danger:    #e05555;
    --success:   #4caf7d;
    --warn:      #d4924a;
    --info:      #5b9bd5;
    --sidebar:   220px;
    --header:    56px;
    --r:         6px;
    --r2:        10px;
    --ease:      all 0.18s ease;
    --shadow:    0 2px 12px rgba(0,0,0,.5);
    --shadow2:   0 8px 32px rgba(0,0,0,.6);
}

*, *::before, *::after { margin:0; padding:0; box-sizing:border-box; }

html { scroll-behavior: smooth; }

body {
    font-family: 'Inter', system-ui, sans-serif;
    background: var(--bg);
    color: var(--accent);
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    font-size: 13.5px;
    line-height: 1.55;
}

/* ── Scrollbar ── */
::-webkit-scrollbar { width: 5px; height: 5px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: #2a2a2a; border-radius: 99px; }
::-webkit-scrollbar-thumb:hover { background: #3a3a3a; }

/* ── Header ── */
.header {
    height: var(--header);
    background: var(--bg2);
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 20px;
    position: sticky; top: 0; z-index: 200;
    flex-shrink: 0;
}

.logo {
    display: flex;
    align-items: center;
    gap: 7px;
    text-decoration: none;
}

.logo-mark {
    display: flex;
    align-items: center;
    gap: 4px;
}

.logo-dot {
    border-radius: 50%;
    animation: breathe 3s ease-in-out infinite;
}
.logo-dot:nth-child(1) { width:9px;height:9px; background:#f0f0f0; animation-delay:0s; }
.logo-dot:nth-child(2) { width:6px;height:6px; background:#606060; animation-delay:.3s; }
.logo-dot:nth-child(3) { width:4px;height:4px; background:#303030; animation-delay:.6s; }

@keyframes breathe {
    0%,100%{ opacity:1; transform:scale(1); }
    50%{ opacity:.35; transform:scale(.7); }
}

.logo-text {
    font-size:14px;
    font-weight:700;
    color:var(--accent);
    letter-spacing:-.3px;
}

.header-right {
    display:flex; align-items:center; gap:10px;
}

.user-pill {
    display:flex; align-items:center; gap:9px;
    background: var(--bg3);
    border: 1px solid var(--border);
    border-radius: 99px;
    padding: 5px 14px 5px 6px;
    cursor: pointer;
    transition: var(--ease);
    text-decoration: none;
}
.user-pill:hover {
    background: var(--bg4);
    border-color: var(--border2);
    transform: translateY(-1px);
    box-shadow: var(--shadow);
}
.user-pill img {
    width:28px; height:28px;
    border-radius:50%; object-fit:cover;
    border:1px solid var(--border2);
}
.user-pill-name {
    font-size:13px; font-weight:600; color:var(--accent);
}

/* ── Announcement ── */
.announcement {
    background: linear-gradient(90deg, var(--bg2), var(--bg3));
    border-bottom: 1px solid var(--border);
    text-align: center;
    padding: 7px 16px;
    font-size: 12px;
    color: var(--dim);
    letter-spacing:.2px;
    flex-shrink:0;
}
.announcement::before { content:"◆  "; font-size:7px; vertical-align:middle; opacity:.5; }

/* ── Layout ── */
.layout { display:flex; flex:1; overflow:hidden; }

/* ── Sidebar ── */
.sidebar {
    width: var(--sidebar);
    background: var(--bg2);
    border-right: 1px solid var(--border);
    padding: 16px 10px 24px;
    overflow-y: auto;
    flex-shrink: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
}

.nav-label {
    font-size: 10px;
    font-weight: 700;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 1.2px;
    padding: 10px 10px 4px;
    margin-top: 6px;
}
.nav-label:first-child { margin-top: 0; }

.nav-item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 9px 10px;
    border-radius: var(--r);
    color: var(--dim);
    text-decoration: none;
    font-size: 13px;
    font-weight: 500;
    transition: var(--ease);
    position: relative;
    cursor: pointer;
}
.nav-item i { width:16px; text-align:center; font-size:13px; flex-shrink:0; }
.nav-item:hover { background: var(--bg3); color: var(--accent); }
.nav-item.active {
    background: var(--bg4);
    color: var(--accent);
    font-weight: 600;
}
.nav-item.active::before {
    content:'';
    position:absolute; left:0; top:20%; bottom:20%;
    width:2px; border-radius:99px;
    background: var(--accent);
}

.nav-divider { height:1px; background:var(--border); margin:10px 0; }

.nav-item.danger { color: var(--danger); }
.nav-item.danger:hover { background: rgba(224,85,85,.08); color: var(--danger); }

.pending-badge {
    position:absolute; right:10px; top:50%; transform:translateY(-50%);
    background:var(--danger); color:#fff;
    font-size:10px; font-weight:700;
    padding:1px 5px; border-radius:99px;
    min-width:16px; text-align:center;
    animation: pop .5s ease;
}

@keyframes pop {
    0%{ transform:translateY(-50%) scale(.5); }
    70%{ transform:translateY(-50%) scale(1.15); }
    100%{ transform:translateY(-50%) scale(1); }
}

/* ── Main ── */
.main {
    flex:1; overflow-y:auto;
    padding: 28px 28px 80px;
    background: var(--bg);
}

/* ── Cards ── */
.card {
    background: var(--bg2);
    border: 1px solid var(--border);
    border-radius: var(--r2);
    padding: 22px;
    margin-bottom: 18px;
    transition: var(--ease);
    box-shadow: var(--shadow);
}
.card:hover { border-color: var(--border2); }

.card-sm { padding: 16px; border-radius: var(--r); }

/* ── Page title ── */
.page-title {
    font-size: 18px;
    font-weight: 700;
    color: var(--accent);
    margin-bottom: 20px;
    display: flex;
    align-items: center;
    gap: 10px;
    letter-spacing: -.3px;
}
.page-title i { color: var(--muted); font-size:16px; }

/* ── Section header ── */
.section-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 20px;
    gap: 12px;
    flex-wrap: wrap;
}
.section-header .page-title { margin-bottom:0; }

/* ── Buttons ── */
.btn {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 8px 16px;
    border-radius: var(--r);
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    transition: var(--ease);
    border: 1px solid transparent;
    text-decoration: none;
    font-family: inherit;
    letter-spacing: .1px;
    white-space: nowrap;
}
.btn:hover { transform:translateY(-1px); }
.btn:active { transform:translateY(0); }

.btn-primary {
    background: var(--accent);
    color: var(--bg);
    border-color: var(--accent);
}
.btn-primary:hover { background:#d8d8d8; border-color:#d8d8d8; box-shadow:0 4px 14px rgba(255,255,255,.1); }

.btn-secondary {
    background: transparent;
    color: var(--dim);
    border-color: var(--border);
}
.btn-secondary:hover { background:var(--bg3); color:var(--accent); border-color:var(--border2); }

.btn-danger {
    background: transparent;
    color: var(--danger);
    border-color: var(--danger);
}
.btn-danger:hover { background:var(--danger); color:#fff; }

.btn-success {
    background: transparent;
    color: var(--success);
    border-color: var(--success);
}
.btn-success:hover { background:var(--success); color:#fff; }

.btn-ghost {
    background: transparent;
    color: var(--muted);
    border-color: transparent;
    padding: 6px 10px;
    font-size:12px;
}
.btn-ghost:hover { background:var(--bg3); color:var(--dim); }

.btn-sm { padding:6px 12px; font-size:12px; }
.btn-full { width:100%; justify-content:center; }

/* ── Forms ── */
.form-group { margin-bottom: 14px; }
.form-group:last-child { margin-bottom: 0; }

label {
    display:block;
    font-size:11px;
    font-weight:700;
    color:var(--dim);
    text-transform:uppercase;
    letter-spacing:.6px;
    margin-bottom:5px;
}

input[type=text], input[type=password], input[type=number],
input[type=email], input[type=url], textarea, select {
    width:100%;
    padding: 9px 13px;
    background: var(--bg3);
    border: 1px solid var(--border);
    border-radius: var(--r);
    font-size: 13px;
    color: var(--accent);
    transition: var(--ease);
    font-family: inherit;
    outline: none;
    appearance: none;
}
input:focus, textarea:focus, select:focus {
    border-color: var(--border2);
    background: var(--bg4);
    box-shadow: 0 0 0 3px rgba(255,255,255,.04);
}
textarea { resize:vertical; min-height:88px; }
select option { background:var(--bg3); }

/* ── Search bar ── */
.search-wrap { position:relative; }
.search-wrap i {
    position:absolute; left:11px; top:50%; transform:translateY(-50%);
    color:var(--muted); font-size:12px; pointer-events:none;
}
.search-wrap input { padding-left:32px; }

.result-count {
    font-size:12px; color:var(--muted);
    margin-bottom:14px; min-height:16px;
}

/* ── Grid ── */
.grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(230px,1fr)); gap:14px; }

/* ── Game / User cards ── */
.item-card {
    background: var(--bg2);
    border: 1px solid var(--border);
    border-radius: var(--r2);
    overflow:hidden;
    cursor:pointer;
    transition: var(--ease);
}
.item-card:hover {
    border-color: var(--border2);
    transform: translateY(-3px);
    box-shadow: var(--shadow2);
    background: var(--bg3);
}
.item-card-thumb {
    width:100%; height:148px; object-fit:cover;
    background: var(--bg3);
    display:block;
}
.item-card-body { padding:12px 14px; }
.item-card-title {
    font-size:14px; font-weight:600; color:var(--accent);
    margin-bottom:4px;
    white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
}
.item-card-sub {
    font-size:12px; color:var(--dim);
    display:flex; align-items:center; gap:5px;
}
.item-card-actions {
    padding:0 14px 12px;
    display:flex; gap:8px;
}
.item-card-action-link {
    font-size:11px; font-weight:600;
    text-decoration:none;
    padding:3px 8px;
    border-radius:4px;
    border:1px solid var(--border);
    color:var(--dim);
    transition:var(--ease);
}
.item-card-action-link:hover { color:var(--accent); border-color:var(--border2); }
.item-card-action-link.red { color:var(--danger); border-color:rgba(224,85,85,.3); }
.item-card-action-link.red:hover { background:var(--danger); color:#fff; border-color:var(--danger); }

/* ── Table ── */
.table-wrap { overflow-x:auto; margin-top:10px; }
table { width:100%; border-collapse:collapse; }
th {
    text-align:left; padding:9px 14px;
    border-bottom:1px solid var(--border);
    font-weight:700; color:var(--muted);
    font-size:11px; text-transform:uppercase; letter-spacing:.8px;
}
td {
    padding:11px 14px;
    border-bottom:1px solid var(--border);
    font-size:13px; color:var(--accent);
    vertical-align:middle;
}
tr:last-child td { border-bottom:none; }
tbody tr:hover td { background:rgba(255,255,255,.018); }

/* ── Badges ── */
.badge {
    display:inline-flex; align-items:center; gap:4px;
    padding:2px 8px; border-radius:4px;
    font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:.5px;
    border:1px solid transparent;
}
.badge-admin   { background:rgba(255,255,255,.06); color:var(--dim); border-color:var(--border); }
.badge-danger  { background:rgba(224,85,85,.1); color:var(--danger); border-color:rgba(224,85,85,.25); }
.badge-success { background:rgba(76,175,125,.1); color:var(--success); border-color:rgba(76,175,125,.25); }
.badge-warn    { background:rgba(212,146,74,.1); color:var(--warn); border-color:rgba(212,146,74,.25); }
.badge-info    { background:rgba(91,155,213,.1); color:var(--info); border-color:rgba(91,155,213,.25); }

/* ── Online dot ── */
.online-dot {
    display:inline-block; width:7px; height:7px;
    border-radius:50%; flex-shrink:0;
}
.online-dot.on  { background:var(--success); }
.online-dot.off { background:var(--muted); }

/* ── Code / Paste ── */
.code-area {
    font-family: 'JetBrains Mono', 'Courier New', monospace;
    width:100%; height:420px;
    padding:14px; background:var(--bg3);
    border:1px solid var(--border); border-radius:var(--r);
    resize:vertical; color:var(--accent);
    font-size:13px; line-height:1.6; outline:none;
    transition:var(--ease);
}
.code-area:focus { border-color:var(--border2); background:var(--bg4); box-shadow:0 0 0 3px rgba(255,255,255,.04); }

.paste-view {
    font-family: 'JetBrains Mono', 'Courier New', monospace;
    font-size:13px; line-height:1.65;
    color:var(--dim); background:var(--bg3);
    padding:16px; border-radius:var(--r);
    border:1px solid var(--border);
    white-space:pre-wrap; word-break:break-word;
    margin-top:14px; overflow-x:auto;
}

/* ── Profile ── */
.profile-header { display:flex; gap:24px; align-items:flex-start; flex-wrap:wrap; }
.profile-avatar {
    width:88px; height:88px;
    border-radius:50%; object-fit:cover;
    border:2px solid var(--border2);
    transition:var(--ease); flex-shrink:0;
}
.profile-avatar:hover { border-color:var(--dim); }
.profile-name { font-size:20px; font-weight:700; letter-spacing:-.3px; display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.profile-handle { font-size:12px; color:var(--dim); margin-top:2px; display:flex; align-items:center; gap:6px; }
.profile-meta { display:flex; gap:14px; margin-top:10px; flex-wrap:wrap; }
.profile-meta-item { font-size:12px; color:var(--muted); display:flex; align-items:center; gap:5px; }

.about-section { margin-top:20px; padding-top:20px; border-top:1px solid var(--border); }
.about-label { font-size:11px; font-weight:700; color:var(--muted); text-transform:uppercase; letter-spacing:.6px; margin-bottom:10px; display:flex; align-items:center; justify-content:space-between; }
.about-text { font-size:13.5px; color:var(--dim); line-height:1.75; white-space:pre-wrap; }
.about-empty { font-size:13px; color:var(--muted); font-style:italic; }

/* ── Application cards ── */
.app-card {
    background:var(--bg3); border:1px solid var(--border);
    border-radius:var(--r); padding:16px; margin-bottom:10px;
}
.app-card-header {
    display:flex; justify-content:space-between; align-items:center;
    margin-bottom:10px; padding-bottom:10px; border-bottom:1px solid var(--border);
}

/* ── Ban notice ── */
.ban-screen {
    display:flex; align-items:center; justify-content:center;
    min-height:100vh; background:var(--bg); padding:24px;
}
.ban-box {
    max-width:440px; width:100%;
    background:var(--bg2); border:1px solid var(--border);
    border-radius:var(--r2); padding:40px; text-align:center;
}
.ban-icon { font-size:44px; color:var(--danger); margin-bottom:16px; display:block; }
.ban-title { font-size:22px; font-weight:700; color:var(--danger); margin-bottom:16px; }
.ban-info p { font-size:13px; color:var(--dim); margin-bottom:6px; line-height:1.6; }
.ban-hr { border:none; border-top:1px solid var(--border); margin:20px 0; }

/* ── Empty states ── */
.empty {
    text-align:center; padding:48px 24px;
    color:var(--muted);
}
.empty i { font-size:36px; display:block; margin-bottom:12px; }
.empty h3 { font-size:15px; font-weight:600; color:var(--dim); margin-bottom:6px; }
.empty p { font-size:12.5px; }

/* ── Auth screens ── */
.auth-screen {
    display:flex; align-items:center; justify-content:center;
    min-height:100vh; background:var(--bg); padding:24px;
}
.auth-box {
    width:100%; max-width:380px;
    background:var(--bg2); border:1px solid var(--border);
    border-radius:var(--r2); padding:32px;
}
.auth-logo { display:flex; justify-content:center; gap:6px; margin-bottom:20px; }
.auth-title { font-size:20px; font-weight:700; text-align:center; margin-bottom:6px; letter-spacing:-.3px; }
.auth-sub { font-size:12.5px; color:var(--muted); text-align:center; margin-bottom:24px; text-transform:uppercase; letter-spacing:.8px; }

.alert {
    padding:10px 14px; border-radius:var(--r);
    font-size:13px; margin-bottom:16px; border:1px solid transparent;
}
.alert-danger { background:rgba(224,85,85,.08); border-color:rgba(224,85,85,.2); color:var(--danger); }
.alert-success { background:rgba(76,175,125,.08); border-color:rgba(76,175,125,.2); color:var(--success); }

/* ── Welcome card ── */
.welcome-card {
    max-width:520px; margin:40px auto;
    text-align:center; padding:48px 40px;
}
.welcome-icon { font-size:44px; color:var(--muted); margin-bottom:20px; display:inline-block; animation:float 4s ease-in-out infinite; }
@keyframes float { 0%,100%{transform:translateY(0)} 50%{transform:translateY(-8px)} }
.welcome-title { font-size:24px; font-weight:700; letter-spacing:-.4px; margin-bottom:10px; }
.welcome-sub { font-size:14px; color:var(--dim); line-height:1.7; }

/* ── Admin grid ── */
.admin-grid { display:grid; grid-template-columns:1fr 1fr; gap:16px; }

/* ── Spinner ── */
.spinner {
    display:inline-block; width:16px; height:16px;
    border:2px solid var(--border2); border-top-color:var(--dim);
    border-radius:50%; animation:spin .6s linear infinite;
}
@keyframes spin { to{ transform:rotate(360deg); } }

/* ── Load more ── */
.load-more { display:flex; justify-content:center; margin-top:20px; }

/* ── Responsive ── */
@media(max-width:768px){
    :root{ --sidebar:52px; --header:52px; }
    .sidebar{ padding:12px 6px; }
    .nav-label { display:none; }
    .nav-item { padding:11px; justify-content:center; border-radius:var(--r); }
    .nav-item i { width:auto; font-size:15px; }
    .nav-item span { display:none; }
    .nav-item.active::before { display:none; }
    .main { padding:18px 14px 80px; }
    .admin-grid { grid-template-columns:1fr; }
    .welcome-card { padding:32px 20px; }
}
"""

FA = '<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css">'

LIVE_JS = """
// Ban-check polling
setInterval(function(){
    fetch('/api/status').then(r=>r.json()).then(d=>{
        if(d.banned){ window.location.href='/banned'; }
    }).catch(()=>{});
}, 6000);
"""

BASE = (
    "<!DOCTYPE html><html lang='en'>"
    "<head><meta charset='UTF-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "{fa}"
    "<style>{css}</style>"
    "</head><body>{body}"
    "<script>{js}</script>"
    "</body></html>"
)

def render(body, extra_css=""):
    return BASE.format(fa=FA, css=CSS + extra_css, js=LIVE_JS, body=body)


# ─────────────────────────────────────────────
#  LAYOUT BUILDER
# ─────────────────────────────────────────────
def get_layout(active):
    u          = session.get("u", "")
    user_data  = get_user(u) or {}
    rbx        = user_data.get("rbx")
    pfp        = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    admin_user = is_admin(u)
    disp       = user_data.get("display_name", u)
    pending    = count_pending_applications()
    ann        = get_setting("ann", "")

    header = f"""
    <div class="header">
        <a href="/" class="logo">
            <div class="logo-mark">
                <div class="logo-dot"></div>
                <div class="logo-dot"></div>
                <div class="logo-dot"></div>
            </div>
        </a>
        <div class="header-right">
            <a href="/profile/{u}" class="user-pill">
                <img src="{pfp}" onerror="this.src='{DEFAULT_PROFILE_PIC}'" alt="">
                <span class="user-pill-name">{disp}</span>
            </a>
        </div>
    </div>"""

    ann_html = f'<div class="announcement">{ann}</div>' if ann else ""

    tabs = [
        ("/",         "Dashboard", "fa-house"),
        ("/games",    "Games",     "fa-gamepad"),
        ("/pastebin", "Pastebin",  "fa-paste"),
        ("/chat",     "Chat",      "fa-comments"),
        ("/users",    "Users",     "fa-users"),
        ("/create",   "Create",    "fa-plus"),
    ]
    if admin_user:
        tabs.insert(2, ("/admin", "Admin", "fa-crown"))

    nav_items = []
    for url, name, icon in tabs:
        cls = "active" if active == name else ""
        dot = ""
        if name == "Admin" and pending > 0:
            dot = f'<span class="pending-badge">{pending}</span>'
        nav_items.append(
            f'<a href="{url}" class="nav-item {cls}">'
            f'<i class="fas {icon}"></i><span>{name}</span>{dot}</a>'
        )

    sidebar = f"""
    <div class="sidebar">
        <div class="nav-label">Menu</div>
        {"".join(nav_items)}
        <div class="nav-divider"></div>
        <a href="/logout" class="nav-item danger"><i class="fas fa-right-from-bracket"></i><span>Logout</span></a>
    </div>"""

    return {"header": header, "sidebar": sidebar, "ann": ann_html, "u": u, "is_admin": admin_user}


def layout_page(active, content):
    c = get_layout(active)
    body = (
        f'{c["header"]}{c["ann"]}'
        f'<div class="layout">{c["sidebar"]}'
        f'<div class="main">{content}</div></div>'
    )
    return render(body)


# ─────────────────────────────────────────────
#  MIDDLEWARE
# ─────────────────────────────────────────────
@app.before_request
def security_check():
    u = session.get("u")
    public = {
        "login", "api_status", "static", "logout", "banned_page",
        "reset_password", "api_messages", "apply", "application_status",
        "api_games", "api_users",
    }
    if request.endpoint in public:
        return None
    if not u:
        return redirect(url_for("login"))

    banned, _ = is_banned(u)
    if banned and request.endpoint != "banned_page":
        return redirect(url_for("banned_page"))

    user_data = get_user(u)
    if user_data and user_data.get("must_reset_password"):
        if request.endpoint != "reset_password":
            return redirect(url_for("reset_password"))
    if user_data and not user_data.get("rbx"):
        if request.endpoint not in ("link_roblox", "reset_password"):
            return redirect(url_for("link_roblox"))
    if u:
        update_last_online(u)


@app.route("/api/status")
def api_status():
    u = session.get("u", "")
    banned, _ = is_banned(u) if u else (False, None)
    return jsonify({"u": u, "banned": banned})


# ─────────────────────────────────────────────
#  API — GAMES (paginated search)
# ─────────────────────────────────────────────
@app.route("/api/games")
def api_games():
    if "u" not in session:
        return jsonify({"error": "Not logged in"}), 401
    u      = session["u"]
    offset = request.args.get("offset", 0, type=int)
    limit  = request.args.get("limit", 8, type=int)
    q      = request.args.get("q", "").strip()

    conn = get_db(); cur = conn.cursor()
    try:
        if q:
            pat = f"%{q}%"
            cur.execute(
                "SELECT * FROM games WHERE LOWER(title) LIKE LOWER(%s) OR LOWER(creator) LIKE LOWER(%s) "
                "ORDER BY position ASC LIMIT %s OFFSET %s;",
                (pat, pat, limit, offset),
            )
            games = [dict(r) for r in cur.fetchall()]
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM games WHERE LOWER(title) LIKE LOWER(%s) OR LOWER(creator) LIKE LOWER(%s);",
                (pat, pat),
            )
        else:
            cur.execute("SELECT * FROM games ORDER BY position ASC LIMIT %s OFFSET %s;", (limit, offset))
            games = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT COUNT(*) AS cnt FROM games;")
        total = cur.fetchone()["cnt"]
    finally:
        cur.close(); conn.close()

    admin_user = is_admin(u)
    result = [
        {
            "id":             g["id"],
            "title":          g.get("title", ""),
            "thumb":          g.get("thumb") or DEFAULT_GAME_THUMB,
            "creator":        g.get("creator", ""),
            "creator_display": get_display_name(g.get("creator", "")),
            "can_edit":       g["creator"] == u or admin_user,
            "position":       g.get("position", 0),
        }
        for g in games
    ]
    return jsonify({"games": result, "total": total, "offset": offset, "limit": limit})


# ─────────────────────────────────────────────
#  API — USERS
# ─────────────────────────────────────────────
@app.route("/api/users")
def api_users():
    if "u" not in session:
        return jsonify({"error": "Not logged in"}), 401
    users = get_all_users()
    result = []
    for row in users:
        uname  = row["username"]
        banned, _ = is_banned(uname)
        rbx    = row.get("rbx")
        ts     = row.get("last_online")
        online = bool(ts and (time.time() - float(ts)) < 180)
        result.append({
            "username":     uname,
            "display_name": row.get("display_name", uname),
            "rbx":          rbx or "",
            "pfp":          get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC,
            "is_admin":     bool(row.get("is_admin")),
            "banned":       banned,
            "online":       online,
        })
    return jsonify({"users": result})


# ─────────────────────────────────────────────
#  ROUTES
# ─────────────────────────────────────────────
@app.route("/")
def home():
    if "u" not in session:
        return redirect(url_for("login"))
    disp = get_display_name(session["u"])
    content = f"""
    <div class="welcome-card card">
        <div class="welcome-icon"><i class="fas fa-terminal"></i></div>
        <div class="welcome-title">Hey, {disp}.</div>
        <p class="welcome-sub">Welcome back to your dashboard.<br>Explore games, drop pastes, and connect with the network.</p>
    </div>"""
    return layout_page("Dashboard", content)


# ── GAMES ────────────────────────────────────
@app.route("/games")
def games():
    if "u" not in session:
        return redirect(url_for("login"))

    content = f"""
    <div class="section-header">
        <div class="page-title"><i class="fas fa-gamepad"></i> Games</div>
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <div class="search-wrap">
                <i class="fas fa-magnifying-glass"></i>
                <input type="text" id="g-search" placeholder="Search games…" autocomplete="off" style="width:220px;">
            </div>
            <a href="/create" class="btn btn-primary"><i class="fas fa-plus"></i> Create</a>
        </div>
    </div>
    <div class="result-count" id="g-count"></div>
    <div class="grid" id="g-grid"></div>
    <div class="empty" id="g-empty" style="display:none;">
        <i class="fas fa-gamepad"></i>
        <h3>No games found</h3>
        <p>Try a different search, or be the first to create one.</p>
    </div>
    <div class="load-more" id="g-more" style="display:none;">
        <button class="btn btn-secondary" id="g-more-btn" onclick="loadMore()">
            <i class="fas fa-chevron-down"></i> Load more
        </button>
    </div>

    <script>
    const DEFAULT_THUMB = '{DEFAULT_GAME_THUMB}';
    const LIMIT = 8;
    let offset = 0, total = 0, query = '', loading = false;

    function esc(s){{
        return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
    }}

    function buildCard(g){{
        const actions = g.can_edit ? `
        <div class="item-card-actions">
            <a href="/edit/${{g.id}}" class="item-card-action-link" onclick="event.stopPropagation()">
                <i class="fas fa-pen"></i> Edit
            </a>
            <a href="/delete_game/${{g.id}}" class="item-card-action-link red"
               onclick="event.stopPropagation();return confirm('Delete this game?')">
                <i class="fas fa-trash"></i> Delete
            </a>
        </div>` : '';
        return `
        <div class="item-card" onclick="location.href='/play/${{g.id}}'">
            <img src="${{esc(g.thumb)}}" class="item-card-thumb" onerror="this.src='${{DEFAULT_THUMB}}'">
            <div class="item-card-body">
                <div class="item-card-title">${{esc(g.title)}}</div>
                <div class="item-card-sub"><i class="fas fa-user" style="font-size:11px;"></i> ${{esc(g.creator_display)}}</div>
            </div>
            ${{actions}}
        </div>`;
    }}

    async function fetchGames(append){{
        if(loading) return;
        loading = true;
        const btn = document.getElementById('g-more-btn');
        if(btn) btn.innerHTML = '<span class="spinner"></span>';
        try{{
            const res  = await fetch(`/api/games?offset=${{offset}}&limit=${{LIMIT}}&q=${{encodeURIComponent(query)}}`);
            const data = await res.json();
            total = data.total;
            const grid  = document.getElementById('g-grid');
            const empty = document.getElementById('g-empty');
            const more  = document.getElementById('g-more');
            const count = document.getElementById('g-count');
            if(!append) grid.innerHTML = '';
            if(data.games.length === 0 && !append){{
                empty.style.display = '';
                more.style.display  = 'none';
                count.textContent   = query ? `No results for "${{query}}"` : '';
            }} else {{
                empty.style.display = 'none';
                data.games.forEach(g => {{
                    const d = document.createElement('div');
                    d.innerHTML = buildCard(g);
                    grid.appendChild(d.firstElementChild);
                }});
                offset += data.games.length;
                const showing = Math.min(offset, total);
                count.textContent = query
                    ? `${{showing}} of ${{total}} result${{total!==1?'s':''}} for "${{query}}"`
                    : `Showing ${{showing}} of ${{total}} game${{total!==1?'s':''}}`;
                more.style.display = offset < total ? 'flex' : 'none';
            }}
        }} catch(e){{ console.error(e); }}
        finally{{
            loading = false;
            if(btn) btn.innerHTML = '<i class="fas fa-chevron-down"></i> Load more';
        }}
    }}

    function loadMore(){{ fetchGames(true); }}

    let st = null;
    document.getElementById('g-search').addEventListener('input', function(){{
        clearTimeout(st);
        st = setTimeout(()=>{{ query=this.value.trim(); offset=0; fetchGames(false); }}, 280);
    }});

    fetchGames(false);
    </script>"""
    return layout_page("Games", content)


@app.route("/delete_game/<int:gid>")
def delete_game(gid):
    if "u" not in session:
        return redirect(url_for("login"))
    g = get_game(gid)
    if not g:
        return "Not found", 404
    if g["creator"] != session["u"] and not is_admin(session["u"]):
        return redirect(url_for("games"))
    db_execute("DELETE FROM games WHERE id = %s;", (gid,))
    return redirect(url_for("games"))


# ── CREATE / EDIT GAME ───────────────────────
@app.route("/create", methods=["GET", "POST"])
@app.route("/edit/<int:gid>", methods=["GET", "POST"])
def create_edit(gid=None):
    if "u" not in session:
        return redirect(url_for("login"))
    u = session["u"]
    g = None
    if gid is not None:
        g = get_game(gid)
        if not g:
            return "Game not found", 404
        if g["creator"] != u and not is_admin(u):
            return redirect(url_for("home"))

    if request.method == "POST":
        title = request.form.get("t", "").strip() or "Untitled"
        thumb = request.form.get("i", "").strip() or DEFAULT_GAME_THUMB
        code  = request.form.get("c", "")

        conn = get_db(); cur = conn.cursor()
        try:
            if gid is not None and g:
                # Editing existing game
                cur.execute(
                    "UPDATE games SET title=%s, thumb=%s, code=%s WHERE id=%s;",
                    (title, thumb, code, gid),
                )
            else:
                # ── FIX: assign next position, let DB auto-generate id ──
                cur.execute("SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM games;")
                next_pos = cur.fetchone()["next_pos"]
                cur.execute(
                    "INSERT INTO games (title, creator, thumb, code, plays, likes, position) "
                    "VALUES (%s, %s, %s, %s, 0, 0, %s);",
                    (title, u, thumb, code, next_pos),
                )
            conn.commit()
        finally:
            cur.close(); conn.close()
        return redirect(url_for("games"))

    title_v = g["title"] if g else ""
    thumb_v = g.get("thumb", "") if g else ""
    code_v  = g.get("code", "") if g else ""
    heading = ("Edit Game", "fa-pen") if g else ("Create Game", "fa-plus")

    content = f"""
    <div class="page-title"><i class="fas {heading[1]}"></i> {heading[0]}</div>
    <div class="card">
        <form method="post">
            <div class="form-group">
                <label>Game Title</label>
                <input name="t" value="{title_v}" placeholder="Enter a title" required>
            </div>
            <div class="form-group">
                <label>Thumbnail URL <span style="font-weight:400;text-transform:none;letter-spacing:0;color:var(--muted)">(optional)</span></label>
                <input name="i" value="{thumb_v}" placeholder="https://…">
            </div>
            <div class="form-group">
                <label>Game Code (HTML / CSS / JS)</label>
                <textarea name="c" class="code-area">{code_v}</textarea>
            </div>
            <div style="display:flex;gap:10px;margin-top:6px;">
                <button type="submit" class="btn btn-primary">
                    <i class="fas fa-floppy-disk"></i> Save Game
                </button>
                <a href="/games" class="btn btn-secondary">Cancel</a>
            </div>
        </form>
    </div>"""
    return layout_page("Create", content)


# ── PLAY GAME ────────────────────────────────
@app.route("/play/<int:gid>")
def play(gid):
    g = get_game(gid)
    if not g:
        return "Game not found", 404
    db_execute("UPDATE games SET plays = plays + 1 WHERE id = %s;", (gid,))
    safe_code = g.get("code", "").replace("'", "&#39;")
    return f"""<!DOCTYPE html><html><head><meta charset="UTF-8">
<style>*{{margin:0;padding:0;box-sizing:border-box}}body{{background:#000}}
.bar{{position:fixed;top:0;left:0;right:0;background:#111;border-bottom:1px solid #222;
padding:0 20px;height:44px;display:flex;align-items:center;justify-content:space-between;z-index:100;font-family:system-ui;}}
.bar-title{{font-size:13px;font-weight:600;color:#f0f0f0}}
.bar-btn{{background:#1e1e1e;border:1px solid #2a2a2a;padding:6px 14px;border-radius:6px;
color:#f0f0f0;cursor:pointer;font-size:12px;text-decoration:none;transition:.2s;}}
.bar-btn:hover{{background:#2a2a2a}}</style></head>
<body>
<div class="bar">
  <span class="bar-title">{g.get("title","Untitled")}</span>
  <a href="/games" class="bar-btn">← Exit</a>
</div>
<iframe srcdoc='{safe_code}'
  sandbox="allow-same-origin allow-scripts allow-popups allow-forms allow-modals allow-fullscreen"
  style="width:100%;margin-top:44px;height:calc(100vh - 44px);border:none;"></iframe>
</body></html>"""


# ── PROFILE ──────────────────────────────────
@app.route("/profile/<name>", methods=["GET", "POST"])
def profile(name):
    if "u" not in session:
        return redirect(url_for("login"))
    current = session["u"]
    target  = get_user(name)
    if not target:
        return "User not found", 404

    own = current == name
    if request.method == "POST" and own:
        new_about = request.form.get("about", "").strip()
        db_execute("UPDATE users SET about = %s WHERE username = %s;", (new_about, name))
        target = get_user(name)

    rbx        = target.get("rbx")
    pfp        = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    admin_badge = '<span class="badge badge-admin"><i class="fas fa-crown"></i> Admin</span>' if target.get("is_admin") else ""
    ts         = target.get("last_online")
    online     = bool(ts and (time.time() - float(ts)) < 180)
    last_str   = format_last_online(ts)
    online_html = (
        '<span class="online-dot on"></span> <span style="color:var(--success);font-size:12px;font-weight:600;">Online</span>'
        if online else
        f'<span class="online-dot off"></span> <span style="color:var(--muted);font-size:12px;">Last seen {last_str}</span>'
    )

    import html as _html
    about_raw  = target.get("about", "") or ""
    about_safe = _html.escape(about_raw)

    if own:
        about_block = f"""
        <div class="about-section">
            <div class="about-label">
                <span>About</span>
                <button class="btn btn-ghost"
                    onclick="var e=document.getElementById('ae'),v=document.getElementById('av');
                             e.style.display=e.style.display==='none'?'block':'none';
                             v.style.display=v.style.display==='none'?'block':'none';">
                    <i class="fas fa-pen"></i> Edit
                </button>
            </div>
            <div id="av">
                {'<p class="about-text">' + about_safe + '</p>' if about_raw else '<p class="about-empty">No about yet. Click Edit to add one.</p>'}
            </div>
            <div id="ae" style="display:none;">
                <form method="post">
                    <textarea name="about" placeholder="Write something about yourself…" maxlength="500">{about_safe}</textarea>
                    <div style="display:flex;gap:8px;margin-top:8px;">
                        <button type="submit" class="btn btn-primary btn-sm">Save</button>
                        <button type="button" class="btn btn-ghost"
                            onclick="document.getElementById('ae').style.display='none';
                                     document.getElementById('av').style.display='block';">Cancel</button>
                    </div>
                </form>
            </div>
        </div>"""
    else:
        about_block = f"""
        <div class="about-section">
            <div class="about-label"><span>About</span></div>
            {'<p class="about-text">' + about_safe + '</p>' if about_raw else "<p class='about-empty'>This user hasn't written anything yet.</p>"}
        </div>"""

    content = f"""
    <div class="page-title"><i class="fas fa-user"></i> Profile</div>
    <div class="card">
        <div class="profile-header">
            <img src="{pfp}" class="profile-avatar" onerror="this.src='{DEFAULT_PROFILE_PIC}'">
            <div>
                <div class="profile-name">{target.get("display_name", name)} {admin_badge}</div>
                <div class="profile-handle"><i class="fas fa-at" style="width:14px;"></i> {name}</div>
                <div class="profile-handle"><strong>(R):</strong>&nbsp;{rbx if rbx else "Unlinked"}</div>
                <div class="profile-meta" style="margin-top:8px;">
                    <div class="profile-meta-item">{online_html}</div>
                </div>
            </div>
        </div>
        {about_block}
    </div>"""
    return layout_page("Users", content)


# ── USERS ────────────────────────────────────
@app.route("/users")
def users():
    if "u" not in session:
        return redirect(url_for("login"))

    content = f"""
    <div class="section-header">
        <div class="page-title"><i class="fas fa-users"></i> Community</div>
        <div class="search-wrap">
            <i class="fas fa-magnifying-glass"></i>
            <input type="text" id="u-search" placeholder="Search users…" autocomplete="off" style="width:220px;">
        </div>
    </div>
    <div class="result-count" id="u-count"></div>
    <div class="grid" id="u-grid"></div>
    <div class="empty" id="u-empty" style="display:none;">
        <i class="fas fa-users"></i><h3>No users found</h3><p>Try a different search term.</p>
    </div>

    <script>
    const DPFP = '{DEFAULT_PROFILE_PIC}';
    let allUsers = [];

    function esc(s){{return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}}

    function buildUser(u){{
        const adminBadge = u.is_admin
            ? '<span class="badge badge-admin" style="margin-left:5px;"><i class="fas fa-crown"></i> Admin</span>' : '';
        const banTag  = u.banned
            ? '<div style="padding:0 14px 12px;"><span class="badge badge-danger">Suspended</span></div>' : '';
        const dotCls  = u.online ? 'on' : 'off';
        return `
        <div class="item-card" onclick="location.href='/profile/${{esc(u.username)}}'">
            <img src="${{esc(u.pfp)}}" class="item-card-thumb" onerror="this.src='${{DPFP}}'">
            <div class="item-card-body">
                <div class="item-card-title">
                    <span class="online-dot ${{dotCls}}" style="margin-right:5px;"></span>
                    ${{esc(u.display_name)}} ${{adminBadge}}
                </div>
                <div class="item-card-sub"><i class="fas fa-at" style="font-size:10px;"></i> ${{esc(u.username)}}</div>
                <div class="item-card-sub" style="margin-top:2px;">
                    <strong>(R):</strong>&nbsp;${{u.rbx ? esc(u.rbx) : 'Unlinked'}}
                </div>
            </div>
            ${{banTag}}
        </div>`;
    }}

    function render(list){{
        const grid=document.getElementById('u-grid'),empty=document.getElementById('u-empty'),count=document.getElementById('u-count');
        grid.innerHTML='';
        if(!list.length){{empty.style.display='';count.textContent='';return;}}
        empty.style.display='none';
        list.forEach(u=>{{const d=document.createElement('div');d.innerHTML=buildUser(u);grid.appendChild(d.firstElementChild);}});
        const q=document.getElementById('u-search').value.trim();
        count.textContent=q?`${{list.length}} of ${{allUsers.length}} matching "${{q}}"`:`${{list.length}} member${{list.length!==1?'s':''}}`;
    }}

    function filter(q){{
        if(!q) return allUsers;
        const lq=q.toLowerCase();
        return allUsers.filter(u=>u.username.toLowerCase().includes(lq)||u.display_name.toLowerCase().includes(lq)||(u.rbx&&u.rbx.toLowerCase().includes(lq)));
    }}

    let st=null;
    document.getElementById('u-search').addEventListener('input',function(){{
        clearTimeout(st);st=setTimeout(()=>render(filter(this.value.trim())),180);
    }});

    fetch('/api/users').then(r=>r.json()).then(d=>{{allUsers=d.users;render(allUsers);}}).catch(console.error);
    </script>"""
    return layout_page("Users", content)


# ── LINK ROBLOX ──────────────────────────────
@app.route("/link_roblox", methods=["GET", "POST"])
def link_roblox():
    if "u" not in session:
        return redirect(url_for("login"))
    if request.method == "POST":
        rbx = request.form.get("rbx_user", "").strip()
        if rbx:
            db_execute("UPDATE users SET rbx = %s WHERE username = %s;", (rbx, session["u"]))
            return redirect(url_for("home"))
    body = """
    <div class="auth-screen">
      <div class="auth-box">
        <div style="text-align:center;margin-bottom:24px;">
            <i class="fab fa-roblox" style="font-size:36px;color:var(--muted);"></i>
            <div class="auth-title" style="margin-top:12px;">Link Roblox</div>
            <p style="color:var(--muted);font-size:12.5px;">Enter your Roblox username to continue.</p>
        </div>
        <form method="post">
            <div class="form-group"><label>Roblox Username</label>
                <input type="text" name="rbx_user" placeholder="YourRobloxName" required autofocus>
            </div>
            <button type="submit" class="btn btn-primary btn-full" style="margin-top:6px;">Link Account</button>
        </form>
      </div>
    </div>"""
    return render(body)


# ── LOGIN ────────────────────────────────────
@app.route("/login", methods=["GET", "POST"])
def login():
    error = ""
    if request.method == "POST":
        u = request.form.get("u", "").strip()
        p = request.form.get("p", "").strip()
        banned, ban_info = is_banned(u)
        if banned:
            error = f"Account suspended: {ban_info.get('reason', 'No reason given')}"
        else:
            user_data = get_user(u)
            if user_data:
                stored  = user_data["p"]
                matched = False
                # Support both hashed and legacy plain-text passwords
                if len(stored) == 64 and all(c in "0123456789abcdef" for c in stored):
                    matched = (stored == hash_password(p))
                else:
                    if stored == p:
                        matched = True
                        db_execute("UPDATE users SET p = %s WHERE username = %s;", (hash_password(p), u))
                if matched:
                    session.permanent = True
                    session["u"] = u
                    return redirect(url_for("reset_password") if user_data.get("must_reset_password") else url_for("home"))
                else:
                    error = "Invalid username or password."
            else:
                error = "Invalid username or password."

    err_html = f'<div class="alert alert-danger">{error}</div>' if error else ""
    body = f"""
    <div class="auth-screen">
      <div class="auth-box">
        <div class="auth-logo">
            <div class="logo-dot" style="width:10px;height:10px;background:#f0f0f0;border-radius:50%;"></div>
            <div class="logo-dot" style="width:7px;height:7px;background:#606060;border-radius:50%;"></div>
            <div class="logo-dot" style="width:5px;height:5px;background:#303030;border-radius:50%;"></div>
        </div>
        <div class="auth-title">Welcome back</div>
        <div class="auth-sub">Sign in to continue</div>
        {err_html}
        <form method="post">
            <div class="form-group"><label>Username</label>
                <input name="u" placeholder="Enter username" required autofocus>
            </div>
            <div class="form-group"><label>Password</label>
                <input type="password" name="p" placeholder="Enter password" required>
            </div>
            <button type="submit" class="btn btn-primary btn-full" style="margin-top:8px;">Sign In</button>
        </form>
        <div style="margin-top:18px;display:flex;flex-direction:column;gap:8px;">
            <a href="/apply" style="display:block;text-align:center;padding:9px;border:1px solid var(--border);
               border-radius:var(--r);color:var(--dim);text-decoration:none;font-size:13px;transition:var(--ease);"
               onmouseover="this.style.borderColor='var(--border2)';this.style.color='var(--accent)'"
               onmouseout="this.style.borderColor='var(--border)';this.style.color='var(--dim)'">
               Apply for Access
            </a>
            <a href="/application_status" style="display:block;text-align:center;padding:9px;border:1px solid var(--border);
               border-radius:var(--r);color:var(--dim);text-decoration:none;font-size:13px;transition:var(--ease);"
               onmouseover="this.style.borderColor='var(--border2)';this.style.color='var(--accent)'"
               onmouseout="this.style.borderColor='var(--border)';this.style.color='var(--dim)'">
               Check Application Status
            </a>
        </div>
      </div>
    </div>"""
    return render(body)


# ── RESET PASSWORD ───────────────────────────
@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():
    if "u" not in session:
        return redirect(url_for("login"))
    error = ""
    if request.method == "POST":
        np = request.form.get("new_password", "").strip()
        cp = request.form.get("confirm_password", "").strip()
        if not np or len(np) < 3:
            error = "Password must be at least 3 characters."
        elif np != cp:
            error = "Passwords do not match."
        else:
            db_execute(
                "UPDATE users SET p = %s, must_reset_password = FALSE WHERE username = %s;",
                (hash_password(np), session["u"]),
            )
            return redirect(url_for("home"))
    err_html = f'<div class="alert alert-danger">{error}</div>' if error else ""
    body = f"""
    <div class="auth-screen">
      <div class="auth-box">
        <div style="text-align:center;margin-bottom:24px;">
            <i class="fas fa-key" style="font-size:32px;color:var(--muted);"></i>
            <div class="auth-title" style="margin-top:12px;">Set New Password</div>
            <p style="color:var(--muted);font-size:12.5px;">Your account requires a password reset.</p>
        </div>
        {err_html}
        <form method="post">
            <div class="form-group"><label>New Password</label>
                <input type="password" name="new_password" placeholder="New password" required autofocus>
            </div>
            <div class="form-group"><label>Confirm Password</label>
                <input type="password" name="confirm_password" placeholder="Confirm password" required>
            </div>
            <button type="submit" class="btn btn-primary btn-full" style="margin-top:8px;">Update Password</button>
        </form>
      </div>
    </div>"""
    return render(body)


# ── BANNED ───────────────────────────────────
@app.route("/banned")
def banned_page():
    u = session.get("u")
    if not u:
        return redirect(url_for("login"))
    banned, ban_info = is_banned(u)
    if not banned:
        return redirect(url_for("home"))
    expiry = (
        "Permanent" if ban_info.get("permanent")
        else datetime.fromtimestamp(ban_info["expires"]).strftime("%Y-%m-%d %H:%M") if ban_info.get("expires")
        else "N/A"
    )
    body = f"""
    <div class="ban-screen">
      <div class="ban-box">
        <i class="fas fa-ban ban-icon"></i>
        <div class="ban-title">Suspended</div>
        <div class="ban-info">
            <p><strong style="color:var(--accent);">Reason:</strong> {ban_info.get("reason","No reason given")}</p>
            <p><strong style="color:var(--accent);">Duration:</strong> {expiry}</p>
            <p><strong style="color:var(--accent);">Issued by:</strong> {ban_info.get("issued_by","Admin")}</p>
        </div>
        <hr class="ban-hr">
        <p style="font-size:13px;color:var(--muted);">If you believe this is a mistake, contact support.</p>
        <a href="/logout" class="btn btn-secondary" style="margin-top:20px;">Return to Login</a>
      </div>
    </div>"""
    return render(body)


# ── APPLY ────────────────────────────────────
@app.route("/apply", methods=["GET", "POST"])
def apply():
    if request.method == "POST":
        username  = request.form.get("username", "").strip()
        password  = request.form.get("password", "").strip()
        about     = request.form.get("about", "").strip()
        interests = request.form.get("interests", "").strip()

        if not all([username, password, about, interests]):
            return render(_simple_msg("Error", "All fields are required.", "/apply", "Try Again", kind="danger"))
        if get_user(username):
            return render(_simple_msg("Username Taken", "Please choose a different username.", "/apply", "Try Again", kind="danger"))

        existing = db_fetchone("SELECT * FROM applications WHERE username = %s;", (username,))
        if existing:
            return render(_simple_msg("Already Applied", f'Status: <strong>{existing.get("status","pending").title()}</strong>', "/login", "Go to Login"))

        app_id = f"APP_{int(time.time())}_{secrets.token_hex(4)}"
        db_execute(
            "INSERT INTO applications (app_id, username, password_hash, about, interests, timestamp, status) "
            "VALUES (%s,%s,%s,%s,%s,%s,'pending');",
            (app_id, username, hash_password(password), about, interests, time.time()),
        )
        session["last_applied_id"] = app_id
        return render(f"""
        <div class="auth-screen">
          <div class="auth-box" style="text-align:center;">
            <i class="fas fa-circle-check" style="font-size:40px;color:var(--success);margin-bottom:16px;"></i>
            <div class="auth-title">Application Submitted</div>
            <p style="color:var(--dim);margin:10px 0 6px;font-size:13px;">Your application is under review.</p>
            <p style="color:var(--muted);font-size:12px;margin-bottom:20px;">
                ID: <code style="background:var(--bg3);padding:2px 7px;border-radius:4px;">{app_id}</code>
            </p>
            <div style="display:flex;gap:8px;justify-content:center;">
                <a href="/application_status" class="btn btn-secondary">Check Status</a>
                <a href="/login" class="btn btn-primary">Login</a>
            </div>
          </div>
        </div>""")

    body = """
    <div class="auth-screen" style="align-items:flex-start;padding-top:60px;">
      <div class="auth-box" style="max-width:480px;">
        <div class="auth-title">Apply for Access</div>
        <p style="color:var(--muted);font-size:12.5px;margin-bottom:22px;text-align:center;">
            Fill out the form below to request an account.
        </p>
        <form method="post">
            <div class="form-group"><label>Username</label>
                <input name="username" placeholder="Choose a username" required>
            </div>
            <div class="form-group"><label>Password</label>
                <input type="password" name="password" placeholder="Create a password" required>
            </div>
            <div class="form-group"><label>About You</label>
                <textarea name="about" placeholder="Tell us about yourself…" required></textarea>
            </div>
            <div class="form-group"><label>Interests</label>
                <textarea name="interests" placeholder="What are your interests?" required></textarea>
            </div>
            <button type="submit" class="btn btn-primary btn-full">Submit Application</button>
        </form>
        <p style="margin-top:16px;text-align:center;">
            <a href="/login" style="color:var(--muted);text-decoration:none;font-size:12.5px;">Already have an account?</a>
        </p>
      </div>
    </div>"""
    return render(body)


def _simple_msg(title, body_text, href, btn_text, kind=""):
    color = "var(--danger)" if kind == "danger" else "var(--accent)"
    return f"""
    <div class="auth-screen"><div class="auth-box" style="text-align:center;">
        <div style="font-size:18px;font-weight:700;margin-bottom:14px;color:{color};">{title}</div>
        <p style="color:var(--dim);margin-bottom:20px;font-size:13px;">{body_text}</p>
        <a href="{href}" class="btn btn-primary">{btn_text}</a>
    </div></div>"""


# ── APPLICATION STATUS ───────────────────────
@app.route("/application_status", methods=["GET", "POST"])
def application_status():
    def status_card(a):
        status = a.get("status", "pending")
        color  = {"accepted": "var(--success)", "denied": "var(--danger)"}.get(status, "var(--warn)")
        msg    = {
            "pending":  "Your application is under review.",
            "accepted": "Accepted! You can now log in.",
            "denied":   "Your application was denied.",
        }.get(status, "")
        ts = datetime.fromtimestamp(a.get("timestamp", time.time())).strftime("%Y-%m-%d %H:%M")
        return f"""
        <div class="auth-screen"><div class="auth-box" style="text-align:center;">
            <div style="font-size:18px;font-weight:700;margin-bottom:16px;">Application Status</div>
            <p style="color:{color};font-weight:700;font-size:14px;margin-bottom:8px;">{status.title()}</p>
            <p style="color:var(--dim);font-size:13px;margin-bottom:4px;">
                Username: <strong style="color:var(--accent);">{a.get("username","")}</strong>
            </p>
            <p style="color:var(--muted);font-size:12px;margin-bottom:16px;">Submitted: {ts}</p>
            <p style="color:var(--dim);font-size:13px;margin-bottom:20px;">{msg}</p>
            <a href="/application_status" class="btn btn-secondary" style="margin-right:8px;">Check Another</a>
            <a href="/login" class="btn btn-primary">Login</a>
        </div></div>"""

    if request.method == "POST":
        app_id = request.form.get("app_id", "").strip()
        row = db_fetchone("SELECT * FROM applications WHERE app_id = %s;", (app_id,))
        return render(status_card(row) if row else _simple_msg("Not Found", "No application found with that ID.", "/application_status", "Try Again", "danger"))

    last = session.get("last_applied_id")
    if last:
        row = db_fetchone("SELECT * FROM applications WHERE app_id = %s;", (last,))
        if row:
            return render(status_card(row))

    body = """
    <div class="auth-screen"><div class="auth-box">
        <div class="auth-title">Check Status</div>
        <p style="color:var(--muted);font-size:12.5px;margin-bottom:20px;text-align:center;">Enter your application ID.</p>
        <form method="post">
            <div class="form-group"><label>Application ID</label>
                <input name="app_id" placeholder="APP_…" required autofocus>
            </div>
            <button type="submit" class="btn btn-primary btn-full">Check</button>
        </form>
        <p style="margin-top:16px;text-align:center;">
            <a href="/login" style="color:var(--muted);text-decoration:none;font-size:12.5px;">Back to Login</a>
        </p>
    </div></div>"""
    return render(body)


# ── CHAT ─────────────────────────────────────
@app.route("/chat")
def chat():
    if "u" not in session:
        return redirect(url_for("login"))
    content = """
    <div class="page-title"><i class="fas fa-comments"></i> Chat</div>
    <div class="card" style="max-width:500px;margin:0 auto;">
        <div class="empty">
            <i class="fas fa-comment-slash"></i>
            <h3>Chat Disabled</h3>
            <p>Temporarily unavailable. Check back soon.</p>
        </div>
    </div>"""
    return layout_page("Chat", content)


@app.route("/api/messages")
def api_messages():
    if "u" not in session:
        return jsonify({"error": "Not logged in"}), 401
    msgs = db_fetchall("SELECT * FROM messages ORDER BY id DESC LIMIT 50;")
    return jsonify(msgs[::-1])


@app.route("/send_message", methods=["POST"])
def send_message():
    if "u" not in session:
        return redirect(url_for("chat"))
    text = request.form.get("message", "").strip()
    if text:
        db_execute(
            'INSERT INTO messages ("user", text, timestamp) VALUES (%s, %s, %s);',
            (session["u"], text, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
    return redirect(url_for("chat"))


# ── PASTEBIN ─────────────────────────────────
def _privacy_badge(p):
    m = {"public": ("badge-success", "Public"), "unlisted": ("badge-warn", "Unlisted")}
    cls, label = m.get(p, ("badge-admin", "Private"))
    return f'<span class="badge {cls}">{label}</span>'


def _expires_option(paste):
    ea = paste.get("expires_at", 0)
    if not ea or ea == 0:
        return "never"
    diff = ea - time.time()
    if diff <= 600:   return "10m"
    if diff <= 3600:  return "1h"
    if diff <= 86400: return "1d"
    return "1w"


@app.route("/pastebin")
def pastebin():
    if "u" not in session:
        return redirect(url_for("login"))
    u          = session["u"]
    my_pastes  = get_user_pastes(u)
    pub_pastes = [p for p in get_recent_pastes() if p["creator"] != u]

    def my_rows():
        rows = ""
        for p in my_pastes:
            created = datetime.fromtimestamp(p["created_at"]).strftime("%Y-%m-%d %H:%M")
            rows += f"""<tr>
                <td>{p.get("title") or "Untitled"}</td>
                <td><code style="background:var(--bg3);padding:2px 7px;border-radius:4px;font-size:11px;">{p["id"]}</code></td>
                <td style="color:var(--muted);">{created}</td>
                <td>{_privacy_badge(p["privacy"])}</td>
                <td style="color:var(--muted);">{p["views"]}</td>
                <td>
                    <a href="/paste/{p["id"]}" style="color:var(--dim);text-decoration:none;margin-right:8px;font-size:12px;" title="View"><i class="fas fa-eye"></i></a>
                    <a href="/paste/{p["id"]}/edit" style="color:var(--dim);text-decoration:none;margin-right:8px;font-size:12px;" title="Edit"><i class="fas fa-pen"></i></a>
                    <a href="/paste/{p["id"]}/delete" style="color:var(--danger);text-decoration:none;font-size:12px;" onclick="return confirm('Delete?')" title="Delete"><i class="fas fa-trash"></i></a>
                </td></tr>"""
        return rows

    def pub_rows():
        rows = ""
        for p in pub_pastes:
            created = datetime.fromtimestamp(p["created_at"]).strftime("%Y-%m-%d %H:%M")
            dn = get_display_name(p["creator"])
            rows += f"""<tr>
                <td>{p.get("title") or "Untitled"}</td>
                <td>{dn}</td>
                <td style="color:var(--muted);">{created}</td>
                <td style="color:var(--muted);">{p["views"]}</td>
                <td><a href="/paste/{p["id"]}" style="color:var(--dim);text-decoration:none;font-size:12px;"><i class="fas fa-eye"></i> View</a></td>
            </tr>"""
        return rows

    def table(heading, rows, cols):
        if not rows:
            icon = "paste" if "Your" in heading else "globe"
            return f'<div class="empty" style="padding:24px;"><i class="fas fa-{icon}"></i><h3>No pastes yet</h3></div>'
        ths = "".join(f"<th>{c}</th>" for c in cols)
        return f'<div class="table-wrap"><table><thead><tr>{ths}</tr></thead><tbody>{rows}</tbody></table></div>'

    content = f"""
    <div class="section-header">
        <div class="page-title"><i class="fas fa-paste"></i> Pastebin</div>
        <a href="/pastebin/create" class="btn btn-primary"><i class="fas fa-plus"></i> New Paste</a>
    </div>
    <div class="card">
        <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:14px;">Your Pastes</h3>
        {table("Your", my_rows(), ["Title","ID","Created","Privacy","Views","Actions"])}
    </div>
    <div class="card">
        <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:14px;">Recent Public Pastes</h3>
        {table("Public", pub_rows(), ["Title","Creator","Created","Views",""])}
    </div>"""
    return layout_page("Pastebin", content)


@app.route("/pastebin/create", methods=["GET", "POST"])
def create_paste_route():
    if "u" not in session:
        return redirect(url_for("login"))
    if request.method == "POST":
        title    = request.form.get("title", "").strip()
        text     = request.form.get("content", "")
        privacy  = request.form.get("privacy", "public")
        expires  = request.form.get("expires", "never")
        password = request.form.get("password", "").strip()
        now      = time.time()
        ea_map   = {"10m": now+600, "1h": now+3600, "1d": now+86400, "1w": now+604800}
        ea       = ea_map.get(expires, 0)
        pid      = create_paste(session["u"], title, text, privacy, ea, password if privacy == "private" else None)
        return redirect(url_for("view_paste", paste_id=pid))

    content = """
    <div class="page-title"><i class="fas fa-plus"></i> New Paste</div>
    <div class="card">
        <form method="post">
            <div class="form-group">
                <label>Title <span style="font-weight:400;text-transform:none;letter-spacing:0;color:var(--muted)">(optional)</span></label>
                <input name="title" placeholder="Untitled paste">
            </div>
            <div class="form-group">
                <label>Content</label>
                <textarea name="content" class="code-area" placeholder="Paste your code or text here…" required></textarea>
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin-bottom:16px;">
                <div class="form-group" style="margin:0;">
                    <label>Privacy</label>
                    <select name="privacy"
                        onchange="document.getElementById('pwf').style.display=this.value==='private'?'block':'none'">
                        <option value="public">Public</option>
                        <option value="unlisted">Unlisted</option>
                        <option value="private">Private</option>
                    </select>
                </div>
                <div class="form-group" style="margin:0;">
                    <label>Expiration</label>
                    <select name="expires">
                        <option value="never">Never</option>
                        <option value="10m">10 minutes</option>
                        <option value="1h">1 hour</option>
                        <option value="1d">1 day</option>
                        <option value="1w">1 week</option>
                    </select>
                </div>
                <div class="form-group" id="pwf" style="margin:0;display:none;">
                    <label>Password</label>
                    <input type="password" name="password" placeholder="Set password">
                </div>
            </div>
            <div style="display:flex;gap:10px;">
                <button type="submit" class="btn btn-primary">Create Paste</button>
                <a href="/pastebin" class="btn btn-secondary">Cancel</a>
            </div>
        </form>
    </div>"""
    return layout_page("Pastebin", content)


@app.route("/paste/<paste_id>")
def view_paste(paste_id):
    if "u" not in session:
        return redirect(url_for("login"))
    u = session["u"]
    p = get_paste(paste_id)
    if not p:
        return layout_page("Pastebin", '<div class="card"><div class="empty"><i class="fas fa-paste"></i><h3>Paste Not Found</h3><p>This paste does not exist or has expired.</p></div></div>')
    if p["privacy"] == "private" and p["creator"] != u:
        return layout_page("Pastebin", '<div class="card"><div class="empty"><i class="fas fa-lock"></i><h3>Private Paste</h3><p>You don\'t have access to this paste.</p></div></div>')
    if p["creator"] != u:
        db_execute("UPDATE pastes SET views = views + 1 WHERE id = %s;", (paste_id,))
        p["views"] += 1

    import html as _html
    created = datetime.fromtimestamp(p["created_at"]).strftime("%Y-%m-%d %H:%M:%S")
    expires = "Never"
    if p.get("expires_at", 0) > 0:
        expires = datetime.fromtimestamp(p["expires_at"]).strftime("%Y-%m-%d %H:%M")

    owner = ""
    if p["creator"] == u:
        owner = f"""
        <a href="/paste/{paste_id}/edit" class="btn btn-secondary btn-sm"><i class="fas fa-pen"></i> Edit</a>
        <a href="/paste/{paste_id}/delete" class="btn btn-danger btn-sm" onclick="return confirm('Delete this paste?')"><i class="fas fa-trash"></i> Delete</a>"""

    content = f"""
    <div class="section-header">
        <div class="page-title"><i class="fas fa-paste"></i> {p.get("title") or "Untitled"}</div>
        {_privacy_badge(p["privacy"])}
    </div>
    <div class="card">
        <div style="display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-bottom:14px;padding-bottom:14px;border-bottom:1px solid var(--border);">
            <span><i class="fas fa-clock"></i> {created}</span>
            <span><i class="fas fa-eye"></i> {p["views"]} views</span>
            <span><i class="fas fa-hourglass-end"></i> {expires}</span>
        </div>
        <div class="paste-view">{_html.escape(p.get("content",""))}</div>
        <div style="display:flex;gap:10px;margin-top:14px;">
            {owner}
            <a href="/paste/{paste_id}/raw" class="btn btn-secondary btn-sm" target="_blank"><i class="fas fa-code"></i> Raw</a>
        </div>
    </div>"""
    return layout_page("Pastebin", content)


@app.route("/paste/<paste_id>/edit", methods=["GET", "POST"])
def edit_paste(paste_id):
    if "u" not in session:
        return redirect(url_for("login"))
    u = session["u"]
    p = get_paste(paste_id)
    if not p or p["creator"] != u:
        return redirect(url_for("pastebin"))
    if request.method == "POST":
        title    = request.form.get("title", "").strip()
        text     = request.form.get("content", "")
        privacy  = request.form.get("privacy", "public")
        expires  = request.form.get("expires", "never")
        password = request.form.get("password", "").strip()
        now      = time.time()
        ea_map   = {"10m": now+600, "1h": now+3600, "1d": now+86400, "1w": now+604800}
        ea       = ea_map.get(expires, 0)
        update_paste(paste_id, title, text, privacy, ea, password if privacy == "private" else None)
        return redirect(url_for("view_paste", paste_id=paste_id))

    eo = _expires_option(p)

    def s(val, opt):
        return "selected" if val == opt else ""

    content = f"""
    <div class="page-title"><i class="fas fa-pen"></i> Edit Paste</div>
    <div class="card">
        <form method="post">
            <div class="form-group">
                <label>Title</label>
                <input name="title" value="{p.get('title') or ''}" placeholder="Untitled paste">
            </div>
            <div class="form-group">
                <label>Content</label>
                <textarea name="content" class="code-area" required>{p.get('content','')}</textarea>
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin-bottom:16px;">
                <div class="form-group" style="margin:0;">
                    <label>Privacy</label>
                    <select name="privacy"
                        onchange="document.getElementById('pwf').style.display=this.value==='private'?'block':'none'">
                        <option value="public" {s(p["privacy"],"public")}>Public</option>
                        <option value="unlisted" {s(p["privacy"],"unlisted")}>Unlisted</option>
                        <option value="private" {s(p["privacy"],"private")}>Private</option>
                    </select>
                </div>
                <div class="form-group" style="margin:0;">
                    <label>Expiration</label>
                    <select name="expires">
                        <option value="never" {s(eo,"never")}>Never</option>
                        <option value="10m" {s(eo,"10m")}>10 min</option>
                        <option value="1h" {s(eo,"1h")}>1 hour</option>
                        <option value="1d" {s(eo,"1d")}>1 day</option>
                        <option value="1w" {s(eo,"1w")}>1 week</option>
                    </select>
                </div>
                <div class="form-group" id="pwf" style="margin:0;display:{'block' if p['privacy']=='private' else 'none'};">
                    <label>New Password</label>
                    <input type="password" name="password" placeholder="Leave blank to keep">
                </div>
            </div>
            <div style="display:flex;gap:10px;">
                <button type="submit" class="btn btn-primary">Save Changes</button>
                <a href="/paste/{paste_id}" class="btn btn-secondary">Cancel</a>
            </div>
        </form>
    </div>"""
    return layout_page("Pastebin", content)


@app.route("/paste/<paste_id>/delete")
def delete_paste_route(paste_id):
    if "u" not in session:
        return redirect(url_for("login"))
    p = get_paste(paste_id)
    if p and p["creator"] == session["u"]:
        delete_paste(paste_id)
    return redirect(url_for("pastebin"))


@app.route("/paste/<paste_id>/raw")
def raw_paste(paste_id):
    if "u" not in session:
        return "Unauthorized", 401
    p = get_paste(paste_id)
    if not p:
        return "Not found", 404
    if p["privacy"] == "private" and p["creator"] != session["u"]:
        return "Unauthorized", 401
    return Response(p["content"], status=200, mimetype="text/plain")


# ── ADMIN ─────────────────────────────────────
@app.route("/admin", methods=["GET", "POST"])
def admin():
    if not is_admin(session.get("u")):
        return redirect(url_for("home"))
    u = session["u"]

    if request.method == "POST":
        action = request.form.get("action")
        conn = get_db(); cur = conn.cursor()
        try:
            if action == "move_game_to_position":
                move_game_to_position(int(request.form["gid"]), int(request.form["new_pos"]))

            elif action == "create_user":
                uname = request.form.get("new_username", "").strip()
                if uname and not get_user(uname):
                    rp = generate_random_password(8)
                    cur.execute(
                        "INSERT INTO users (username, p, rbx, must_reset_password, display_name, is_admin) "
                        "VALUES (%s,%s,NULL,TRUE,%s,FALSE);",
                        (uname, hash_password(rp), uname),
                    )
                    conn.commit()
                    session["_new_pw_user"] = uname
                    session["_new_pw_pass"] = rp

            elif action == "update_display_name":
                uname  = request.form.get("dn_user", "").strip()
                new_dn = request.form.get("new_dn", "").strip()
                if uname and new_dn:
                    cur.execute("UPDATE users SET display_name = %s WHERE username = %s;", (new_dn, uname))
                    conn.commit()
                    session["_dn_updated"] = uname

            elif action == "add_admin":
                uname = request.form.get("admin_username", "").strip()
                if uname:
                    cur.execute("UPDATE users SET is_admin = TRUE WHERE username = %s;", (uname,))
                    conn.commit()

            elif action == "remove_admin":
                uname = request.form.get("remove_admin_username", "").strip()
                if uname:
                    cur.execute("UPDATE users SET is_admin = FALSE WHERE username = %s;", (uname,))
                    conn.commit()

            elif action == "ban":
                uname    = request.form.get("ban_user")
                reason   = request.form.get("ban_reason")
                duration = request.form.get("ban_duration")
                dval     = int(request.form.get("ban_duration_value", 1))
                expires  = 0; permanent = False
                if duration == "permanent":   permanent = True
                elif duration == "hours":     expires = time.time() + dval * 3600
                elif duration == "days":      expires = time.time() + dval * 86400
                elif duration == "weeks":     expires = time.time() + dval * 604800
                cur.execute(
                    "INSERT INTO bans (username, reason, permanent, expires, issued_by, issued_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (username) DO UPDATE SET "
                    "reason=EXCLUDED.reason, permanent=EXCLUDED.permanent, expires=EXCLUDED.expires, "
                    "issued_by=EXCLUDED.issued_by, issued_at=EXCLUDED.issued_at;",
                    (uname, reason, permanent, expires, u, time.time()),
                )
                conn.commit()

            elif action == "unban":
                uname = request.form.get("unban_user")
                if uname:
                    cur.execute("DELETE FROM bans WHERE username = %s;", (uname,))
                    conn.commit()

            elif action == "accept_application":
                app_id   = request.form.get("app_id")
                cur.execute("SELECT * FROM applications WHERE app_id = %s;", (app_id,))
                app_data = cur.fetchone()
                if app_data:
                    app_data = dict(app_data)
                    cur.execute(
                        "INSERT INTO users (username, p, rbx, must_reset_password, display_name, is_admin) "
                        "VALUES (%s,%s,NULL,FALSE,%s,FALSE) ON CONFLICT DO NOTHING;",
                        (app_data["username"], app_data["password_hash"], app_data["username"]),
                    )
                    cur.execute(
                        "UPDATE applications SET status='accepted', processed_by=%s, processed_at=%s WHERE app_id=%s;",
                        (u, time.time(), app_id),
                    )
                    conn.commit()

            elif action == "deny_application":
                app_id = request.form.get("app_id")
                cur.execute(
                    "UPDATE applications SET status='denied', processed_by=%s, processed_at=%s WHERE app_id=%s;",
                    (u, time.time(), app_id),
                )
                conn.commit()

            elif "ann" in request.form:
                set_setting("ann", request.form.get("ann", ""))

        finally:
            cur.close(); conn.close()
        return redirect(url_for("admin"))

    # ── GET ──────────────────────────────────
    new_pw_user = session.pop("_new_pw_user", None)
    new_pw_pass = session.pop("_new_pw_pass", None)
    dn_updated  = session.pop("_dn_updated", None)

    all_users_list = get_all_users()
    current_admins = [r["username"] for r in all_users_list if r.get("is_admin")]

    # Applications
    all_apps       = db_fetchall("SELECT * FROM applications ORDER BY timestamp ASC;")
    pending_apps   = [a for a in all_apps if a.get("status") == "pending"]
    processed_apps = [a for a in all_apps if a.get("status") in ("accepted", "denied")]

    def app_card(a, show_actions=True):
        status = a.get("status", "pending")
        color  = {"accepted": "var(--success)", "denied": "var(--danger)"}.get(status, "var(--warn)")
        ts     = datetime.fromtimestamp(a["timestamp"]).strftime("%Y-%m-%d %H:%M")
        actions = f"""
        <div style="display:flex;gap:8px;margin-top:12px;">
            <form method="post" style="display:inline;">
                <input type="hidden" name="action" value="accept_application">
                <input type="hidden" name="app_id" value="{a['app_id']}">
                <button type="submit" class="btn btn-success btn-sm">Accept</button>
            </form>
            <form method="post" style="display:inline;">
                <input type="hidden" name="action" value="deny_application">
                <input type="hidden" name="app_id" value="{a['app_id']}">
                <button type="submit" class="btn btn-danger btn-sm" onclick="return confirm('Deny?')">Deny</button>
            </form>
        </div>""" if show_actions else ""
        return f"""
        <div class="app-card">
            <div class="app-card-header">
                <strong style="color:var(--accent);">{a["username"]}</strong>
                <span style="color:{color};font-size:11px;font-weight:700;text-transform:uppercase;">{status}</span>
            </div>
            <p style="font-size:13px;color:var(--dim);margin-bottom:4px;">
                <span style="color:var(--muted);font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;">About</span><br>
                {a["about"]}
            </p>
            <p style="font-size:13px;color:var(--dim);">
                <span style="color:var(--muted);font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;">Interests</span><br>
                {a["interests"]}
            </p>
            <p style="font-size:11px;color:var(--muted);margin-top:8px;">{ts} — {a["app_id"]}</p>
            {actions}
        </div>"""

    # Users table
    users_rows = ""
    for row in all_users_list:
        name    = row["username"]
        banned, _ = is_banned(name)
        status  = '<span class="badge badge-danger">Banned</span>' if banned else '<span class="badge badge-success">Active</span>'
        adm     = '<span class="badge badge-admin"><i class="fas fa-crown"></i> Admin</span>' if row.get("is_admin") else "—"
        pw_s    = '<span style="color:var(--warn);font-size:12px;">⚠ Reset</span>' if row.get("must_reset_password") else '<span style="color:var(--success);font-size:12px;">✓</span>'
        last    = format_last_online(row.get("last_online"))
        users_rows += f"""<tr>
            <td><a href="/profile/{name}" style="color:var(--accent);text-decoration:none;font-weight:600;">@{name}</a></td>
            <td style="color:var(--dim);">{row.get("display_name", name)}</td>
            <td>{status}</td>
            <td>{adm}</td>
            <td>{pw_s}</td>
            <td style="color:var(--muted);font-size:12px;">{last}</td>
        </tr>"""

    # Games table
    all_games   = get_all_games()
    games_rows  = ""
    for g in all_games:
        pos = g.get("position", 0)
        games_rows += f"""<tr class="grow">
            <td style="color:var(--accent);">{g.get("title","Untitled")}</td>
            <td style="color:var(--dim);">{g.get("creator","")}</td>
            <td style="color:var(--muted);">{pos}</td>
            <td>
                <form method="post" style="display:flex;gap:6px;align-items:center;">
                    <input type="hidden" name="action" value="move_game_to_position">
                    <input type="hidden" name="gid" value="{g['id']}">
                    <input type="number" name="new_pos" value="{pos}" min="0"
                           style="width:64px;padding:5px 8px;font-size:12px;">
                    <button type="submit" class="btn btn-secondary btn-sm">Move</button>
                </form>
            </td>
        </tr>"""

    # Notifications
    notif = ""
    if new_pw_user and new_pw_pass:
        notif += f'<div class="alert alert-success">Created <strong>{new_pw_user}</strong> — Temp password: <code style="background:var(--bg3);padding:2px 8px;border-radius:4px;">{new_pw_pass}</code></div>'
    if dn_updated:
        notif += f'<div class="alert alert-success">Display name updated for <strong>{dn_updated}</strong>.</div>'

    ann = get_setting("ann", "")
    admin_tags = "".join(
        f'<span style="background:var(--bg3);padding:3px 10px;border-radius:4px;font-size:12px;margin:2px;display:inline-block;">{a}</span>'
        for a in current_admins
    )

    content = f"""
    <div class="page-title"><i class="fas fa-crown"></i> Admin Panel</div>
    {notif}
    <div class="admin-grid">
        <div class="card card-sm">
            <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:12px;">Create User</h3>
            <form method="post"><input type="hidden" name="action" value="create_user">
                <div class="form-group"><input type="text" name="new_username" placeholder="Username" required></div>
                <button type="submit" class="btn btn-primary btn-full">Create Account</button>
            </form>
        </div>
        <div class="card card-sm">
            <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:12px;">Announcement</h3>
            <form method="post">
                <div class="form-group"><input type="text" name="ann" value="{ann}" placeholder="Announcement text…"></div>
                <button type="submit" class="btn btn-primary btn-full">Update</button>
            </form>
        </div>
        <div class="card card-sm">
            <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:12px;">Update Display Name</h3>
            <form method="post"><input type="hidden" name="action" value="update_display_name">
                <div class="form-group"><input type="text" name="dn_user" placeholder="Username" required></div>
                <div class="form-group"><input type="text" name="new_dn" placeholder="New display name" required></div>
                <button type="submit" class="btn btn-primary btn-full">Update</button>
            </form>
        </div>
        <div class="card card-sm">
            <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:12px;">Manage Admins</h3>
            <form method="post" style="margin-bottom:8px;"><input type="hidden" name="action" value="add_admin">
                <div style="display:flex;gap:8px;">
                    <input type="text" name="admin_username" placeholder="Username" style="flex:1;">
                    <button type="submit" class="btn btn-primary btn-sm">Add</button>
                </div>
            </form>
            <form method="post"><input type="hidden" name="action" value="remove_admin">
                <div style="display:flex;gap:8px;">
                    <input type="text" name="remove_admin_username" placeholder="Username" style="flex:1;">
                    <button type="submit" class="btn btn-danger btn-sm">Remove</button>
                </div>
            </form>
            {f'<div style="margin-top:12px;display:flex;flex-wrap:wrap;gap:4px;">{admin_tags}</div>' if current_admins else ''}
        </div>
        <div class="card card-sm">
            <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:12px;">Ban User</h3>
            <form method="post"><input type="hidden" name="action" value="ban">
                <div class="form-group"><input type="text" name="ban_user" placeholder="Username" required></div>
                <div class="form-group"><input type="text" name="ban_reason" placeholder="Reason" required></div>
                <div style="display:flex;gap:8px;margin-bottom:10px;">
                    <select name="ban_duration" style="flex:1;">
                        <option value="hours">Hours</option>
                        <option value="days">Days</option>
                        <option value="weeks">Weeks</option>
                        <option value="permanent">Permanent</option>
                    </select>
                    <input type="number" name="ban_duration_value" value="1" min="1" style="width:80px;">
                </div>
                <button type="submit" class="btn btn-danger btn-full">Ban User</button>
            </form>
        </div>
        <div class="card card-sm">
            <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:12px;">Unban User</h3>
            <form method="post"><input type="hidden" name="action" value="unban">
                <div class="form-group"><input type="text" name="unban_user" placeholder="Username" required></div>
                <button type="submit" class="btn btn-primary btn-full">Unban</button>
            </form>
        </div>
    </div>

    <div class="card">
        <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:14px;">
            Pending Applications
            {f'<span class="badge badge-danger" style="margin-left:8px;">{len(pending_apps)}</span>' if pending_apps else ''}
        </h3>
        {"".join(app_card(a) for a in pending_apps) if pending_apps else '<div class="empty" style="padding:20px;"><i class="fas fa-inbox"></i><h3>No pending applications</h3></div>'}
    </div>

    <div class="card">
        <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:14px;">Processed Applications</h3>
        {"".join(app_card(a, False) for a in processed_apps) if processed_apps else '<div class="empty" style="padding:20px;"><i class="fas fa-check"></i><h3>None yet</h3></div>'}
    </div>

    <div class="card">
        <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin-bottom:14px;">User List</h3>
        <div class="table-wrap">
            <table>
                <thead><tr><th>Username</th><th>Display Name</th><th>Status</th><th>Admin</th><th>Password</th><th>Last Online</th></tr></thead>
                <tbody>{users_rows}</tbody>
            </table>
        </div>
    </div>

    <div class="card">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;flex-wrap:wrap;gap:10px;">
            <h3 style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:var(--muted);margin:0;">Reorder Games</h3>
            <div class="search-wrap">
                <i class="fas fa-magnifying-glass"></i>
                <input type="text" id="gs" placeholder="Filter…" style="width:180px;" oninput="filterG()">
            </div>
        </div>
        <div class="table-wrap">
            <table id="gt">
                <thead><tr><th>Title</th><th>Creator</th><th>Position</th><th>Move To</th></tr></thead>
                <tbody>{games_rows}</tbody>
            </table>
        </div>
    </div>

    <script>
    function filterG(){{
        var f=document.getElementById('gs').value.toUpperCase();
        document.querySelectorAll('#gt .grow').forEach(function(r){{
            r.style.display=(r.textContent||r.innerText).toUpperCase().includes(f)?'':'none';
        }});
    }}
    </script>"""
    return layout_page("Admin", content)


# ── LOGOUT ───────────────────────────────────
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


application = app


if __name__ == "__main__":
    import sys
    debug = "--debug" in sys.argv
    port  = int(os.environ.get("PORT", 3000))
    print(f"Starting on http://0.0.0.0:{port}")
    app.run(debug=debug, port=port, host="0.0.0.0")
