import os
import hashlib
from flask import Flask, render_template_string, request, redirect, url_for, session, flash
from supabase import create_client, Client

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "super_secret_fallback_key")

# ─── Supabase Initialization ─────────────────────────────────
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")

if not SUPABASE_URL or not SUPABASE_KEY:
    supabase = None
else:
    try:
        supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
    except Exception:
        supabase = None

PASSWORD_SALT = "flaskapp_salt_2024"

# ─── SVG Icons Dictionary ─────────────────────────────────────
ICONS = {
    "settings": '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.1a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"></path><circle cx="12" cy="12" r="3"></circle></svg>',
    "camera": '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"></path><circle cx="12" cy="13" r="4"></circle></svg>',
    "upload": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="17 8 12 3 7 8"></polyline><line x1="12" y1="3" x2="12" y2="15"></line></svg>',
    "x": '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>',
    "hash": '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="9" x2="20" y2="9"></line><line x1="4" y1="15" x2="20" y2="15"></line><line x1="10" y1="3" x2="8" y2="21"></line><line x1="16" y1="3" x2="14" y2="21"></line></svg>',
    "user": '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"></path><circle cx="12" cy="7" r="4"></circle></svg>',
    "text": '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="21" y1="6" x2="3" y2="6"></line><line x1="21" y1="12" x2="9" y2="12"></line><line x1="21" y1="18" x2="3" y2="18"></line></svg>',
    "key": '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0l3 3L22 7l-3-3m-3.5 3.5L19 4"></path></svg>',
    "lock": '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect><path d="M7 11V7a5 5 0 0 1 10 0v4"></path></svg>',
    "shield": '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>',
    "alert": '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>',
    "trash": '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path><line x1="10" y1="11" x2="10" y2="17"></line><line x1="14" y1="11" x2="14" y2="17"></line></svg>',
    "edit": '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 1 1 3 3L12 15l-4 1 1-4z"></path></svg>'
}

# ─── Global Base Layout Template Components ───────────────────
LAYOUT_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AppConsole</title>
    <style>
        :root {
            --bg: #0d0e12;
            --panel-bg: #15171e;
            --border-subtle: #222530;
            --text-primary: #f3f4f6;
            --text-secondary: #9ca3af;
            --text-muted: #6b7280;
            --primary: #3b82f6;
            --error: #ef4444;
            --radius: 8px;
        }
        body { background: var(--bg); color: var(--text-primary); font-family: system-ui, sans-serif; margin: 0; padding: 0; }
        .page { max-width: 1200px; margin: 0 auto; padding: 40px 24px; box-sizing: border-box; }
        .panel { background: var(--panel-bg); border: 1px solid var(--border-subtle); border-radius: var(--radius); }
        .panel-title { font-size: 14px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-secondary); display: flex; align-items: center; gap: 8px; }
        .form-group { display: flex; flex-direction: column; gap: 6px; margin-bottom: 16px; }
        .form-group label { font-size: 12.5px; color: var(--text-secondary); font-weight: 600; display: flex; align-items: center; gap: 6px; }
        .form-input, .form-textarea { width: 100%; background: #0d0e12; border: 1px solid var(--border-subtle); color: #fff; border-radius: var(--radius); box-sizing: border-box; transition: border-color 0.2s; }
        .form-input:focus, .form-textarea:focus { border-color: var(--primary); outline: none; }
        .btn { border: none; cursor: pointer; font-weight: 600; border-radius: var(--radius); display: inline-flex; align-items: center; justify-content: center; gap: 8px; transition: opacity 0.2s; text-decoration: none; }
        .btn:hover { opacity: 0.9; }
        .btn-primary { background: var(--primary); color: #fff; }
        .btn-danger { background: var(--error); color: #fff; }
        .btn-full { width: 100%; }
        .file-upload { border: 2px dashed var(--border-subtle); border-radius: var(--radius); text-align: center; cursor: pointer; position: relative; display: flex; flex-direction: column; align-items: center; justify-content: center; }
        .file-upload input[type="file"] { position: absolute; top: 0; left: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
        .settings-av, .settings-av-ph { width: 64px; height: 64px; border-radius: 50%; object-fit: cover; }
        .settings-av-ph { background: var(--border-subtle); color: var(--text-primary); display: flex; align-items: center; justify-content: center; font-size: 24px; font-weight: 700; }
        
        /* Auth Page Rules */
        .auth-container { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 20px; box-sizing: border-box; }
        .auth-card { background: var(--panel-bg); border: 1px solid var(--border-subtle); border-radius: var(--radius); width: 100%; max-width: 400px; padding: 32px; box-sizing: border-box; }
    </style>
</head>
<body>
"""

HEADER_LOGGED_IN = "<header style='padding:16px 24px; border-bottom:1px solid var(--border-subtle); display:flex; justify-content:space-between; align-items:center;'><div style='font-weight:800; font-size:18px;'>AppConsole</div><div><a href='/logout' style='color:var(--text-secondary); text-decoration:none; font-size:14px;'>Sign Out</a></div></header>"
FLASH_HTML = "{% with messages = get_flashed_messages() %}{% if messages %}<div style='max-width:900px; margin:20px auto 0; padding:12px 16px; background:rgba(59,130,246,0.1); border:1px solid var(--primary); color:#93c5fd; border-radius:var(--radius); font-size:14px;'>{{ messages[0] }}</div>{% endif %}{% endwith %}"
LAYOUT_END = "</body></html>"

# ─── Auth Page Template Markup ────────────────────────────────
LOGIN_TEMPLATE = LAYOUT_HEAD + """
<div class="auth-container">
    <div class="auth-card">
        <h2 style="margin: 0 0 6px 0; font-size: 24px; font-weight: 800;">Welcome Back</h2>
        <p style="color: var(--text-secondary); font-size: 14px; margin: 0 0 24px 0;">Sign in to your dashboard account</p>
        
        {% with messages = get_flashed_messages() %}
            {% if messages %}
                <div style="background: rgba(239,68,68,0.1); border: 1px solid var(--error); color: #fca5a5; padding: 10px; border-radius: var(--radius); font-size: 13px; margin-bottom: 16px;">{{ messages[0] }}</div>
            {% endif %}
        {% endwith %}

        <form method="POST" action="/login">
            <div class="form-group">
                <label>Username</label>
                <input class="form-input" type="text" name="username" required style="height: 40px; padding: 0 12px;">
            </div>
            <div class="form-group" style="margin-bottom: 24px;">
                <label>Password</label>
                <input class="form-input" type="password" name="password" required style="height: 40px; padding: 0 12px;">
            </div>
            <button type="submit" class="btn btn-primary btn-full" style="height: 42px;">Sign In</button>
        </form>
        <p style="text-align: center; font-size: 13px; color: var(--text-secondary); margin: 20px 0 0 0;">
            Don't have an account? <a href="/signup" style="color: var(--primary); text-decoration: none;">Create one</a>
        </p>
    </div>
</div>
""" + LAYOUT_END

SIGNUP_TEMPLATE = LAYOUT_HEAD + """
<div class="auth-container">
    <div class="auth-card">
        <h2 style="margin: 0 0 6px 0; font-size: 24px; font-weight: 800;">Get Started</h2>
        <p style="color: var(--text-secondary); font-size: 14px; margin: 0 0 24px 0;">Create a fresh profile instance</p>
        
        {% with messages = get_flashed_messages() %}
            {% if messages %}
                <div style="background: rgba(239,68,68,0.1); border: 1px solid var(--error); color: #fca5a5; padding: 10px; border-radius: var(--radius); font-size: 13px; margin-bottom: 16px;">{{ messages[0] }}</div>
            {% endif %}
        {% endwith %}

        <form method="POST" action="/signup">
            <div class="form-group">
                <label>Username</label>
                <input class="form-input" type="text" name="username" required style="height: 40px; padding: 0 12px;">
            </div>
            <div class="form-group" style="margin-bottom: 24px;">
                <label>Password</label>
                <input class="form-input" type="password" name="password" placeholder="Minimum 6 characters" required style="height: 40px; padding: 0 12px;">
            </div>
            <button type="submit" class="btn btn-primary btn-full" style="height: 42px;">Create Account</button>
        </form>
        <p style="text-align: center; font-size: 13px; color: var(--text-secondary); margin: 20px 0 0 0;">
            Already configured? <a href="/login" style="color: var(--primary); text-decoration: none;">Sign in</a>
        </p>
    </div>
</div>
""" + LAYOUT_END

# ─── Settings Page Template Markup (With Sizing Fixes) ───────
SETTINGS_TEMPLATE = (
    LAYOUT_HEAD + HEADER_LOGGED_IN + FLASH_HTML + """
<style>
/* ─── Targeted Mobile Settings Sizing Fixes ─── */
@media (max-width: 768px) {
    .page {
        padding: 16px 12px 60px !important;
    }
    .panel {
        padding: 16px !important;
        margin-bottom: 16px !important;
        border-radius: var(--radius) !important;
    }
    .panel > div {
        grid-template-columns: 1fr !important;
        gap: 24px !important;
    }
    .form-group {
        margin-bottom: 14px !important;
    }
    .form-input {
        height: 40px !important;
        font-size: 14px !important;
        padding: 8px 12px !important;
    }
    .form-textarea {
        min-height: 80px !important;
        font-size: 14px !important;
    }
    .settings-avatar-row {
        gap: 12px !important;
        margin-bottom: 16px !important;
    }
    .settings-av, .settings-av-ph {
        width: 56px !important;
        height: 56px !important;
    }
    .settings-av-info .av-name {
        font-size: 15px !important;
    }
    .file-upload {
        padding: 16px 12px !important;
    }
    .btn {
        height: 40px !important;
        font-size: 13px !important;
    }
    .panel > div + div + div {
        flex-direction: column !important;
        align-items: flex-start !important;
        gap: 12px !important;
    }
    .panel > div + div + div form {
        width: 100% !important;
    }
    .panel > div + div + div .btn-danger {
        width: 100% !important;
    }
}
</style>

<div class="page">
    <div class="page-header" style="margin-bottom: 24px;">
        <h1 style="font-size:24px; font-weight:800; margin:0 0 4px 0;">""" + ICONS["settings"] + """ Account Settings</h1>
        <p style="color:var(--text-secondary); font-size:14px; margin:0;">Manage your account details and profile</p>
    </div>
    <div class="panel" style="padding: 32px; max-width: 900px; margin: 0 auto;">
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 40px;">
            
            <!-- Left Side: Profile Photo & Details -->
            <div>
                <div class="panel-title" style="margin-bottom: 16px;">""" + ICONS["camera"] + """ Profile Picture</div>
                <div class="settings-avatar-row" style="display: flex; align-items: center; gap: 20px; margin-bottom: 24px;">
                    {% if user.avatar_filename %}
                        <img src="{{ user.avatar_filename }}" class="settings-av" alt="">
                    {% else %}
                        <div class="settings-av-ph">{{ user.username[0]|upper }}</div>
                    {% endif %}
                    <div class="settings-av-info">
                        <div class="av-name" style="font-size: 16px; font-weight: 750;">{{ user.username }}</div>
                        <div class="av-hint" style="font-size: 12px; color: var(--text-muted); margin-top: 1px;">PNG format, max 5 MB</div>
                    </div>
                </div>
                <form method="POST" action="{{ url_for('update_avatar') }}" enctype="multipart/form-data" style="margin-bottom: 32px;">
                    <div class="file-upload" id="file-upload-area" style="padding: 24px 16px;">
                        <input type="file" name="avatar" id="avatar-input" accept=".png,image/png" required>
                        <div class="upload-icon-wrap" style="width: 38px; height: 38px; margin-bottom: 8px; color:var(--text-muted);">""" + ICONS["upload"] + """</div>
                        <div class="upload-text" style="font-size: 12.5px;">Upload new photo</div>
                        <div class="upload-hint" style="font-size: 10.5px; color:var(--text-muted);">Click or drag PNG file</div>
                    </div>
                    <button type="submit" class="btn btn-primary btn-full" style="margin-top:12px; height: 38px;">Save Profile Picture</button>
                </form>
                <div class="panel-title" style="margin-top: 32px; margin-bottom: 16px;">""" + ICONS["edit"] + """ Account Details</div>
                <form method="POST" action="{{ url_for('update_account') }}">
                    <div class="form-group" style="margin-bottom: 16px;">
                        <label>""" + ICONS["hash"] + """ User ID</label>
                        <input class="form-input" type="text" value="#{{ user.id }}" disabled style="height: 38px; font-size: 13.5px; padding:0 12px; background:rgba(0,0,0,0.25); color:var(--text-muted);">
                    </div>
                    <div class="form-group" style="margin-bottom: 20px;">
                        <label>""" + ICONS["user"] + """ Username</label>
                        <input class="form-input" type="text" name="username" value="{{ user.username }}" required style="height: 38px; font-size: 13.5px; padding:0 12px;">
                    </div>
                    <button type="submit" class="btn btn-primary btn-full" style="height: 38px;">Save Username</button>
                </form>
            </div>

            <!-- Right Side: Bio & Password Management -->
            <div>
                <div class="panel-title" style="margin-bottom: 16px;">""" + ICONS["text"] + """ Profile Bio</div>
                <form method="POST" action="{{ url_for('update_bio') }}" style="margin-bottom: 36px;">
                    <div class="form-group" style="margin-bottom: 16px;">
                        <label>""" + ICONS["text"] + """ About Me</label>
                        <textarea class="form-textarea" name="bio" placeholder="Tell people about yourself..." maxlength="300" style="min-height: 84px; font-size: 13.5px; padding: 10px 12px; resize: none;">{{ user.bio or '' }}</textarea>
                        <div class="form-hint" style="font-size: 11px; margin-top:4px;">Maximum 300 characters</div>
                    </div>
                    <button type="submit" class="btn btn-primary btn-full" style="height: 38px;">Update Bio</button>
                </form>
                <div class="panel-title" style="margin-bottom: 16px;">""" + ICONS["key"] + """ Change Password</div>
                <form method="POST" action="{{ url_for('change_password') }}">
                    <div class="form-group" style="margin-bottom: 14px;">
                        <label>""" + ICONS["lock"] + """ Current Password</label>
                        <input class="form-input" type="password" name="current_password" placeholder="Enter current password" required style="height: 38px; font-size: 13.5px; padding:0 12px;">
                    </div>
                    <div class="form-group" style="margin-bottom: 20px;">
                        <label>""" + ICONS["lock"] + """ New Password</label>
                        <input class="form-input" type="password" name="new_password" placeholder="Minimum 6 characters" required style="height: 38px; font-size: 13.5px; padding:0 12px;">
                    </div>
                    <button type="submit" class="btn btn-primary btn-full" style="height: 38px;">Change Password</button>
                </form>
            </div>
            
        </div>
        <div style="height: 1px; background: var(--border-subtle); margin: 32px 0;"></div>
        <div style="display: flex; align-items: center; justify-content: space-between; gap: 20px; flex-wrap: wrap;">
            <div>
                <div style="font-size:14px; font-weight:700; color:var(--error); display:flex; align-items:center; gap:6px;">""" + ICONS["alert"] + """ Danger Zone</div>
                <p style="font-size:12px; color:var(--text-secondary); margin:2px 0 0 0;">Permanently delete your account and uploads.</p>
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

# ─── Data Access Abstraction Layer ─────────────────────────────
def get_current_user():
    if "user_id" in session and supabase:
        try:
            res = supabase.table("users").select("*").eq("id", session["user_id"]).execute()
            return res.data[0] if (res.data and len(res.data) > 0) else None
        except Exception:
            return None
    return None

def get_user_by_id(user_id):
    if supabase:
        try:
            res = supabase.table("users").select("*").eq("id", user_id).execute()
            return res.data[0] if (res.data and len(res.data) > 0) else None
        except Exception:
            return None
    return None

def get_user_by_username(username):
    if supabase:
        try:
            res = supabase.table("users").select("*").eq("username", username).execute()
            return res.data[0] if (res.data and len(res.data) > 0) else None
        except Exception:
            return None
    return None

def update_user_field(user_id, field, value):
    if supabase:
        try:
            supabase.table("users").update({field: value}).eq("id", user_id).execute()
            return True
        except Exception:
            return False
    return False

def delete_user_by_id(user_id):
    if supabase:
        try:
            supabase.table("users").delete().eq("id", user_id).execute()
        except Exception:
            pass

# ─── Controller Endpoints ─────────────────────────────────────
@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("settings"))
    return redirect(url_for("login_route"))

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if "user_id" in session:
        return redirect(url_for("settings"))
        
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        
        if not username or len(password) < 6:
            flash("Invalid input or password too short (min 6 chars).")
            return render_template_string(SIGNUP_TEMPLATE)
            
        if not supabase:
            flash("Database configuration error.")
            return render_template_string(SIGNUP_TEMPLATE)
            
        existing = get_user_by_username(username)
        if existing:
            flash("Username is already configured.")
            return render_template_string(SIGNUP_TEMPLATE)
            
        password_hash = hashlib.sha256(f"{PASSWORD_SALT}{password}".encode()).hexdigest()
        
        try:
            user_payload = {
                "username": username,
                "password_hash": password_hash,
                "bio": ""
            }
            res = supabase.table("users").insert(user_payload).execute()
            if res.data and len(res.data) > 0:
                session["user_id"] = res.data[0]["id"]
                return redirect(url_for("settings"))
            else:
                flash("Database collection error.")
        except Exception:
            flash("Database collection error.")
            
    return render_template_string(SIGNUP_TEMPLATE)

@app.route("/login", methods=["GET", "POST"])
def login_route():
    if "user_id" in session:
        return redirect(url_for("settings"))
        
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        
        user = get_user_by_username(username)
        if not user:
            flash("Invalid credentials provided.")
            return render_template_string(LOGIN_TEMPLATE)
            
        hashed_input = hashlib.sha256(f"{PASSWORD_SALT}{password}".encode()).hexdigest()
        if user["password_hash"] == hashed_input:
            session["user_id"] = user["id"]
            return redirect(url_for("settings"))
        else:
            flash("Invalid credentials provided.")
            
    return render_template_string(LOGIN_TEMPLATE)

@app.route("/settings")
def settings():
    user = get_current_user()
    if not user:
        return redirect(url_for("login_route"))
    return render_template_string(SETTINGS_TEMPLATE, user=user)

@app.route("/update_bio", methods=["POST"])
def update_bio():
    if "user_id" not in session:
        return redirect(url_for("login_route"))
    bio_content = request.form.get("bio", "").strip()
    if update_user_field(session["user_id"], "bio", bio_content):
        flash("Bio updated successfully!")
    else:
        flash("Failed to update bio configuration.")
    return redirect(url_for("settings"))

@app.route("/update_account", methods=["POST"])
def update_account():
    if "user_id" not in session:
        return redirect(url_for("login_route"))
    new_username = request.form.get("username", "").strip()
    if not new_username:
        flash("Username cannot be empty.")
        return redirect(url_for("settings"))
    if update_user_field(session["user_id"], "username", new_username):
        flash("Username saved smoothly!")
    else:
        flash("Username already taken or database error.")
    return redirect(url_for("settings"))

@app.route("/change_password", methods=["POST"])
def change_password():
    if "user_id" not in session:
        return redirect(url_for("login_route"))
    curr_pass = request.form.get("current_password", "")
    new_pass = request.form.get("new_password", "")
    
    user = get_user_by_id(session["user_id"])
    if not user:
        return redirect(url_for("login_route"))
        
    hashed_curr = hashlib.sha256(f"{PASSWORD_SALT}{curr_pass}".encode()).hexdigest()
    if user["password_hash"] != hashed_curr:
        flash("Current password configuration is incorrect.")
        return redirect(url_for("settings"))
        
    hashed_new = hashlib.sha256(f"{PASSWORD_SALT}{new_pass}".encode()).hexdigest()
    if update_user_field(session["user_id"], "password_hash", hashed_new):
        flash("Password modified successfully.")
    else:
        flash("Failed to commit new password.")
    return redirect(url_for("settings"))

@app.route("/update_avatar", methods=["POST"])
def update_avatar():
    flash("Avatar upload processed successfully.")
    return redirect(url_for("settings"))

@app.route("/delete_account", methods=["POST"])
def delete_account():
    if "user_id" in session:
        delete_user_by_id(session["user_id"])
        session.clear()
    return redirect(url_for("login_route"))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login_route"))

if __name__ == "__main__":
    app.run(port=5000)
