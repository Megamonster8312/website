import base64
import datetime
from functools import wraps
import json
import os
import random
import secrets
import sys
import firebase_admin
from firebase_admin import credentials, db
from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template_string,
    request,
    send_from_directory,
    session,
    url_for,
)
import requests

# ─── Config & Initialization ─────────────────────────────────────
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "mgst_retail_glassmorphism_secret_key_2026")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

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

# Global Configuration
PARCEL_API_URL = os.environ.get("PARCEL_API_URL", "https://whitelist.parcelroblox.com/v1/check")
HARDCODED_PARCEL_HUB_ID = os.environ.get("PARCEL_HUB_ID", "6a78c41a95c5255d426aec2b")

# Staff Headshot URLs
MEGA_AVATAR_URL = "https://tr.rbxcdn.com/30DAY-AvatarHeadshot-905C900F9D63CEB672F156670DE6A7BD-Png/150/150/AvatarHeadshot/Png/noFilter"
STEFAN_AVATAR_URL = "https://tr.rbxcdn.com/30DAY-AvatarHeadshot-289E0F985F5C66DCDD60E16D3B38D311-Png-Background/150/150/AvatarHeadshot/Webp/noFilter"

WORDS = [
    "apple", "banana", "robot", "dragon", "galaxy", "rocket", "forest",
    "ocean", "planet", "thunder", "shadow", "castle", "bridge", "silver",
    "golden", "wizard", "falcon", "comet", "island", "crystal", "ember"
]

session_http = requests.Session()
session_http.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
})

# ─── Firebase Database Layer ──────────────────────────────────────
def load_data():
    try:
        ref = db.reference("retail_data")
        data = ref.get()
        if data and isinstance(data, dict):
            return data
    except Exception as e:
        print(f"[Firebase read error] {e}", file=sys.stderr)

    local_data_file = os.path.join(BASE_DIR, "data.json")
    if os.path.exists(local_data_file):
        try:
            with open(local_data_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as err:
            print(f"[Local data.json read error] {err}", file=sys.stderr)
    return {}

def load_products():
    data = load_data()
    return data.get("products", {})

def check_blacklist(user_id: int, username: str) -> tuple[bool, str]:
    data = load_data()
    blacklist = data.get("blacklist", {})

    blacklisted_users = blacklist.get("users", [])
    for entry in blacklisted_users:
        if str(entry).lower() in (str(user_id).lower(), username.lower()):
            return True, f"Access Denied: Your account (@{username}) is blacklisted."

    blacklisted_groups = blacklist.get("groups", [])
    if blacklisted_groups:
        try:
            url = f"https://groups.roblox.com/v2/users/{user_id}/groups/roles"
            res = session_http.get(url, timeout=(4, 4))
            if res.status_code == 200:
                user_groups = res.json().get("data", [])
                user_group_map = {
                    g["group"]["id"]: g["group"]["name"]
                    for g in user_groups
                    if "group" in g
                }

                for bg in blacklisted_groups:
                    bg_id = bg.get("group_id")
                    if bg_id in user_group_map:
                        excluded = [
                            str(e).lower() for e in bg.get("excluded_users", [])
                        ]
                        if (
                            str(user_id).lower() not in excluded
                            and username.lower() not in excluded
                        ):
                            group_name = user_group_map[bg_id]
                            return (
                                True,
                                f"Access Denied: You are blacklisted due to membership in group '{group_name}'.",
                            )
        except Exception as e:
            print(f"[Error checking group blacklist] {e}", file=sys.stderr)

    return False, ""

def check_parcel_whitelist(product_id: str, user_id: int) -> bool:
    if not product_id:
        return False
    params = {
        "hubID": HARDCODED_PARCEL_HUB_ID,
        "productID": product_id,
        "robloxID": user_id,
    }
    try:
        res = session_http.get(PARCEL_API_URL, params=params, timeout=(4, 4))
        if res.status_code == 200:
            data = res.json()
            return bool(data.get("details", {}).get("owned", False))
        print(f"[Parcel API] HTTP {res.status_code}", file=sys.stderr)
    except Exception as e:
        print(f"[Parcel API Error] {e}", file=sys.stderr)
    return False

def generate_phrase(word_count: int = 6) -> str:
    return " ".join(random.sample(WORDS, word_count))

def get_roblox_user(username: str) -> dict | None:
    url = "https://users.roblox.com/v1/usernames/users"
    payload = {"usernames": [username], "excludeBannedUsers": False}
    try:
        res = session_http.post(url, json=payload, timeout=(4, 4))
        if res.status_code == 200:
            data = res.json().get("data", [])
            if data:
                return {"id": data[0]["id"], "name": data[0]["name"]}
    except Exception as e:
        print(f"[Error fetching Roblox user] {e}", file=sys.stderr)
    return None

def get_roblox_bio(user_id: int) -> str | None:
    url = f"https://users.roblox.com/v1/users/{user_id}"
    try:
        res = session_http.get(url, timeout=(4, 4))
        if res.status_code == 200:
            return res.json().get("description", "")
    except Exception as e:
        print(f"[Error fetching Roblox bio] {e}", file=sys.stderr)
    return None

def get_roblox_avatar(user_id: int) -> str:
    url = f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={user_id}&size=150x150&format=Png&isCircular=true"
    try:
        res = session_http.get(url, timeout=(4, 4))
        if res.status_code == 200:
            data = res.json().get("data", [])
            if data and "imageUrl" in data[0]:
                return data[0]["imageUrl"]
    except Exception as e:
        print(f"[Error fetching avatar] {e}", file=sys.stderr)
    return "https://www.roblox.com/headshot-thumbnail/image?userId=1&width=150&height=150&format=png"

def get_file_payload_base64(file_name: str):
    possible_paths = [
        os.path.join(BASE_DIR, file_name),
        os.path.join(BASE_DIR, "static", file_name),
        os.path.join(BASE_DIR, "assets", file_name)
    ]
    for path in possible_paths:
        if os.path.exists(path):
            with open(path, "rb") as f:
                return base64.b64encode(f.read()).decode("utf-8")
    return None

# ─── Template Layers ─────────────────────────────────────────────
BASE_LAYOUT = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{{ title or "MGST Retail" }}</title>

<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png">
<link rel="icon" type="image/png" sizes="16x16" href="/favicon-16x16.png">
<link rel="manifest" href="/site.webmanifest">

<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;700&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@500;600&display=swap" rel="stylesheet">

<style>
:root {
  --bg-dark: #07090e;
  --panel-bg: rgba(13, 17, 24, 0.72);
  --panel-border: rgba(255, 255, 255, 0.08);
  --card-bg: rgba(18, 24, 38, 0.55);
  --card-border: rgba(255, 255, 255, 0.06);
  --accent-cyan: #06b6d4;
  --accent-blue: #3b82f6;
  --accent-glow: rgba(6, 182, 212, 0.25);
  --text-main: #f3f4f6;
  --text-muted: #9ca3af;
  --text-dim: #6b7280;
  --radius-lg: 18px;
  --radius-md: 12px;
  --radius-sm: 8px;
}

* { box-sizing: border-box; margin: 0; padding: 0; }

body {
  background-color: var(--bg-dark);
  color: var(--text-main);
  font-family: 'Inter', -apple-system, sans-serif;
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  position: relative;
  overflow-x: hidden;
  padding: 100px 20px 40px;
}

/* Ambient Background Glow */
.bg-glow-1 {
  position: fixed;
  top: -120px;
  left: 50%;
  transform: translateX(-50%);
  width: 700px;
  height: 380px;
  background: radial-gradient(circle, rgba(59, 130, 246, 0.15) 0%, rgba(6, 182, 212, 0.08) 45%, transparent 70%);
  filter: blur(80px);
  z-index: 0;
  pointer-events: none;
}
.bg-glow-2 {
  position: fixed;
  bottom: 0;
  right: 10%;
  width: 450px;
  height: 300px;
  background: radial-gradient(circle, rgba(99, 102, 241, 0.1) 0%, transparent 70%);
  filter: blur(90px);
  z-index: 0;
  pointer-events: none;
}

/* Navigation Bar */
.topbar {
  position: fixed;
  top: 14px;
  left: 50%;
  transform: translateX(-50%);
  width: calc(100% - 32px);
  max-width: 900px;
  height: 56px;
  background: rgba(13, 17, 24, 0.8);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border: 1px solid var(--panel-border);
  border-radius: 999px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 16px;
  z-index: 1000;
  box-shadow: 0 10px 30px -10px rgba(0, 0, 0, 0.5);
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  text-decoration: none;
  color: #fff;
  font-family: 'Space Grotesk', sans-serif;
  font-weight: 700;
  font-size: 16px;
  letter-spacing: -0.3px;
}
.brand-badge {
  background: linear-gradient(135deg, var(--accent-cyan), var(--accent-blue));
  width: 24px;
  height: 24px;
  border-radius: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 700;
  color: #050811;
}

.nav-links {
  display: flex;
  align-items: center;
  gap: 6px;
}
.nav-btn {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-muted);
  text-decoration: none;
  padding: 7px 13px;
  border-radius: 999px;
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.nav-btn:hover {
  color: #ffffff;
  background: rgba(255, 255, 255, 0.05);
}
.nav-btn.primary {
  background: linear-gradient(135deg, #ffffff, #e5e7eb);
  color: #0a0e17;
  font-weight: 600;
  box-shadow: 0 4px 12px rgba(255, 255, 255, 0.15);
}
.nav-btn.primary:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(255, 255, 255, 0.25);
  color: #000;
}
.nav-btn.user-pill {
  padding: 4px 12px 4px 5px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--panel-border);
}
.nav-btn.user-pill img {
  width: 24px;
  height: 24px;
  border-radius: 50%;
}

/* Base Wrapper */
.wrapper {
  position: relative;
  z-index: 1;
  width: 100%;
  max-width: 580px;
  background: var(--panel-bg);
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  border: 1px solid var(--panel-border);
  border-radius: var(--radius-lg);
  padding: 36px 32px;
  box-shadow: 0 20px 50px -15px rgba(0, 0, 0, 0.6), inset 0 1px 0 rgba(255, 255, 255, 0.08);
  animation: fadeIn 0.35s ease-out;
}
@keyframes fadeIn {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

h1.page-title {
  font-family: 'Space Grotesk', sans-serif;
  font-size: 26px;
  font-weight: 700;
  text-align: center;
  color: #ffffff;
  margin-bottom: 6px;
  letter-spacing: -0.5px;
}
.page-subtitle {
  text-align: center;
  font-size: 13.5px;
  color: var(--text-muted);
  margin-bottom: 26px;
}

h2.section-header {
  font-family: 'Space Grotesk', sans-serif;
  font-size: 13px;
  font-weight: 700;
  color: var(--text-dim);
  margin: 24px 0 12px;
  text-transform: uppercase;
  letter-spacing: 0.8px;
  display: flex;
  align-items: center;
  gap: 8px;
}
h2.section-header::after {
  content: "";
  flex: 1;
  height: 1px;
  background: var(--panel-border);
}

p.description {
  color: var(--text-muted);
  font-size: 14px;
  line-height: 1.6;
}

/* Forms & Inputs */
.form-group { margin-bottom: 18px; }
label {
  display: block;
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-muted);
}
input[type="text"] {
  width: 100%;
  padding: 13px 16px;
  background: rgba(8, 11, 17, 0.8);
  border: 1px solid var(--panel-border);
  border-radius: var(--radius-md);
  color: #ffffff;
  font-size: 14.5px;
  font-family: inherit;
  outline: none;
  transition: all 0.2s ease;
}
input[type="text"]:focus {
  border-color: var(--accent-cyan);
  box-shadow: 0 0 0 3px rgba(6, 182, 212, 0.15);
  background: rgba(10, 14, 22, 0.95);
}

/* Buttons */
button, .btn-action {
  width: 100%;
  padding: 13px 18px;
  background: linear-gradient(135deg, var(--accent-cyan), var(--accent-blue));
  color: #ffffff;
  border: none;
  border-radius: var(--radius-md);
  font-size: 14px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
  text-decoration: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  box-shadow: 0 8px 20px -4px var(--accent-glow);
}
button:hover, .btn-action:hover {
  transform: translateY(-1px);
  filter: brightness(1.1);
  box-shadow: 0 10px 24px -2px var(--accent-glow);
}
button:active, .btn-action:active {
  transform: translateY(0);
}
button:disabled {
  background: rgba(255, 255, 255, 0.05);
  color: var(--text-dim);
  cursor: not-allowed;
  transform: none;
  box-shadow: none;
  filter: none;
  border: 1px solid var(--panel-border);
}
.btn-secondary {
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid var(--panel-border);
  color: var(--text-muted);
  box-shadow: none;
  margin-top: 10px;
}
.btn-secondary:hover {
  background: rgba(255, 255, 255, 0.06);
  color: #ffffff;
  box-shadow: none;
  filter: none;
}

/* Verification Code Block */
.code-box {
  position: relative;
  background: rgba(6, 9, 14, 0.9);
  border: 1px solid rgba(6, 182, 212, 0.3);
  border-radius: var(--radius-md);
  padding: 16px;
  margin: 18px 0;
  text-align: center;
  font-weight: 600;
  color: var(--accent-cyan);
  font-family: 'JetBrains Mono', monospace;
  font-size: 15px;
  user-select: all;
  cursor: pointer;
  transition: all 0.2s ease;
  box-shadow: inset 0 2px 6px rgba(0,0,0,0.6);
}
.code-box:hover {
  border-color: var(--accent-cyan);
  background: rgba(8, 13, 22, 0.95);
}

.instructions {
  background: rgba(255, 255, 255, 0.02);
  border: 1px solid var(--card-border);
  border-radius: var(--radius-md);
  padding: 16px;
  font-size: 13px;
  color: var(--text-muted);
  margin-bottom: 18px;
  line-height: 1.6;
}
.instructions ol { padding-left: 18px; }
.instructions li { margin-bottom: 6px; }
.instructions li:last-child { margin-bottom: 0; }
.instructions b { color: var(--text-main); font-weight: 600; }

.status-badge {
  margin-top: 16px;
  padding: 12px 16px;
  border-radius: var(--radius-md);
  font-size: 13px;
  text-align: center;
  display: none;
  font-weight: 500;
  animation: fadeIn 0.2s ease;
}
.status-badge.error {
  display: block;
  background: rgba(239, 68, 68, 0.1);
  color: #f87171;
  border: 1px solid rgba(239, 68, 68, 0.25);
}
.status-badge.success {
  display: block;
  background: rgba(16, 185, 129, 0.1);
  color: #34d399;
  border: 1px solid rgba(16, 185, 129, 0.25);
}

.watermark {
  position: fixed;
  bottom: 18px;
  left: 20px;
  font-size: 11.5px;
  font-weight: 500;
  color: var(--text-dim);
  background: rgba(13, 17, 24, 0.7);
  backdrop-filter: blur(10px);
  border: 1px solid var(--panel-border);
  padding: 6px 12px;
  border-radius: 999px;
  pointer-events: none;
  z-index: 1000;
  user-select: none;
  display: flex;
  align-items: center;
  gap: 6px;
}
.watermark span {
  width: 6px;
  height: 6px;
  background: #10b981;
  border-radius: 50%;
  display: inline-block;
}
</style>
</head>
<body>

<div class="bg-glow-1"></div>
<div class="bg-glow-2"></div>

<div class="topbar">
  <a href="/" class="brand">
    <div class="brand-badge">M</div>
    MGST Retail
  </a>
  <div class="nav-links">
    <a href="/" class="nav-btn"><i class="fa-solid fa-house"></i> Home</a>
    <a href="/products" class="nav-btn"><i class="fa-solid fa-box-archive"></i> Products</a>
    <a href="https://discord.gg/NghYfG7TjU" target="_blank" class="nav-btn" style="color: #818cf8;"><i class="fa-brands fa-discord"></i> Discord</a>
    <a href="mailto:mega@mgst.megamonster8312.win" class="nav-btn"><i class="fa-regular fa-envelope"></i> Email</a>
    {% if session.get('user') %}
      <a href="/products" class="nav-btn user-pill">
        <img src="{{ session.get('user').avatar_url }}" alt="avatar">
        <span>@{{ session.get('user').name }}</span>
      </a>
    {% else %}
      <a href="/products" class="nav-btn primary">Login</a>
    {% endif %}
  </div>
</div>

<div class="watermark"><span></span> Systems Nominal</div>
"""

LANDING_HTML = BASE_LAYOUT + """
<style>
.staff-grid {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 8px;
}
.staff-card {
  display: flex;
  align-items: center;
  gap: 14px;
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: var(--radius-md);
  padding: 12px 16px;
  transition: all 0.2s ease;
}
.staff-card:hover {
  background: rgba(25, 33, 50, 0.6);
  border-color: rgba(255, 255, 255, 0.1);
  transform: translateX(2px);
}
.staff-card img {
  width: 46px;
  height: 46px;
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: #000;
}
.staff-meta h4 {
  font-size: 14.5px;
  font-weight: 600;
  color: var(--text-main);
}
.staff-meta p {
  font-size: 12px;
  color: var(--text-dim);
  margin-top: 2px;
}

.contact-card {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-bottom: 26px;
}
.contact-item {
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: var(--radius-md);
  padding: 14px;
  text-decoration: none;
  color: inherit;
  display: flex;
  flex-direction: column;
  gap: 4px;
  transition: all 0.2s ease;
}
.contact-item:hover {
  border-color: var(--accent-cyan);
  background: rgba(25, 33, 50, 0.6);
}
.contact-item i {
  font-size: 18px;
  margin-bottom: 4px;
}
.contact-item .label {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.5px;
  color: var(--text-dim);
}
.contact-item .value {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-main);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>

<div class="wrapper">
  <h1 class="page-title">MGST Retail</h1>
  <p class="page-subtitle">Next-generation retail solutions and systems for Roblox.</p>

  <h2 class="section-header">About</h2>
  <p class="description">We engineer modern, secure, and reliable Retail Point-of-Sale architecture and tooling for Roblox developers.</p>

  <h2 class="section-header">Staff Team</h2>
  <div class="staff-grid">
    <div class="staff-card">
      <img src="{{ mega_avatar }}" alt="Mega">
      <div class="staff-meta">
        <h4>Mega (Megamonster8312)</h4>
        <p>Founder &amp; Lead Architect</p>
      </div>
    </div>
    <div class="staff-card">
      <img src="{{ stefan_avatar }}" alt="Stefan">
      <div class="staff-meta">
        <h4>stefan (stefan_2562)</h4>
        <p>Co-Owner &amp; Developer</p>
      </div>
    </div>
  </div>

  <h2 class="section-header">Support &amp; Inquiries</h2>
  <div class="contact-card">
    <a href="mailto:mega@mgst.megamonster8312.win" class="contact-item">
      <i class="fa-regular fa-envelope" style="color: var(--accent-cyan);"></i>
      <span class="label">Direct Email</span>
      <span class="value">mega@mgst.megamonster8312.win</span>
    </a>
    <a href="https://discord.gg/NghYfG7TjU" target="_blank" class="contact-item">
      <i class="fa-brands fa-discord" style="color: #818cf8;"></i>
      <span class="label">Community Hub</span>
      <span class="value">discord.gg/NghYfG7TjU</span>
    </a>
  </div>

  <a href="/products" class="btn-action">Browse Products <i class="fa-solid fa-arrow-right"></i></a>
</div>
</body>
</html>
"""

PRODUCTS_DASHBOARD_HTML = BASE_LAYOUT + """
<style>
.header-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24px;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--panel-border);
}
.user-card {
  display: flex;
  align-items: center;
  gap: 12px;
}
.avatar-img {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: #000;
}
.user-meta h3 {
  font-size: 14.5px;
  font-weight: 600;
  color: #fff;
}
.user-meta p {
  font-size: 12px;
  color: var(--text-dim);
}

.product-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-top: 14px;
}
.product-card {
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: var(--radius-md);
  padding: 18px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 14px;
  transition: all 0.2s ease;
}
.product-card:hover {
  border-color: rgba(255, 255, 255, 0.12);
  background: rgba(22, 30, 48, 0.6);
}
.product-info h4 {
  font-size: 15px;
  font-weight: 600;
  color: #ffffff;
  margin-bottom: 4px;
}
.product-info p {
  font-size: 12.5px;
  color: var(--text-dim);
  font-family: 'JetBrains Mono', monospace;
}
.product-status {
  display: flex;
  align-items: center;
  gap: 12px;
}
.badge {
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.badge-owned {
  background: rgba(16, 185, 129, 0.12);
  color: #34d399;
  border: 1px solid rgba(16, 185, 129, 0.25);
}
.badge-unowned {
  background: rgba(239, 68, 68, 0.12);
  color: #f87171;
  border: 1px solid rgba(239, 68, 68, 0.25);
}
.btn-download-sm {
  padding: 8px 16px;
  background: linear-gradient(135deg, var(--accent-cyan), var(--accent-blue));
  border: none;
  color: #ffffff;
  border-radius: var(--radius-sm);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  font-family: inherit;
  transition: all 0.15s ease;
}
.btn-download-sm:hover {
  filter: brightness(1.1);
  transform: translateY(-1px);
}
.btn-logout {
  font-size: 12px;
  padding: 6px 12px;
  background: rgba(239, 68, 68, 0.08);
  border: 1px solid rgba(239, 68, 68, 0.2);
  color: #f87171;
  border-radius: 999px;
  text-decoration: none;
  transition: all 0.2s ease;
}
.btn-logout:hover {
  background: rgba(239, 68, 68, 0.15);
}
</style>

<div class="wrapper" style="max-width: 640px;">
  <div class="header-row">
    <div class="user-card">
      <img src="{{ user.avatar_url }}" alt="Roblox Avatar" class="avatar-img">
      <div class="user-meta">
        <h3>@{{ user.name }}</h3>
        <p>Roblox ID: {{ user.id }}</p>
      </div>
    </div>
    <a href="/logout" class="btn-logout"><i class="fa-solid fa-arrow-right-from-bracket"></i> Sign Out</a>
  </div>

  <h2 class="section-header">Accessible Assets</h2>

  <div class="product-list">
    {% for p in products %}
      <div class="product-card">
        <div class="product-info">
          <h4>{{ p.name }}</h4>
          <p>/files/{{ p.slug }}</p>
        </div>
        <div class="product-status">
          {% if p.owned %}
            <span class="badge badge-owned"><i class="fa-solid fa-circle-check"></i> Owned</span>
            <button class="btn-download-sm" onclick="downloadProduct('{{ p.slug }}')"><i class="fa-solid fa-download"></i> Get</button>
          {% else %}
            <span class="badge badge-unowned"><i class="fa-solid fa-lock"></i> Locked</span>
          {% endif %}
        </div>
      </div>
    {% endfor %}
  </div>
</div>

<script>
  async function downloadProduct(slug) {
    try {
      const res = await fetch(`/api/user/download/${slug}`);
      const data = await res.json();
      if (data.file_data) {
        const byteCharacters = atob(data.file_data);
        const byteNumbers = new Array(byteCharacters.length);
        for (let i = 0; i < byteCharacters.length; i++) {
          byteNumbers[i] = byteCharacters.charCodeAt(i);
        }
        const byteArray = new Uint8Array(byteNumbers);
        const blob = new Blob([byteArray], { type: "application/octet-stream" });
        const blobUrl = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = blobUrl;
        link.download = data.filename || `${slug}.rbxm`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
      } else {
        alert(data.error || "Failed to download file.");
      }
    } catch(err) {
      alert("Error downloading file from server.");
    }
  }
</script>
</body>
</html>
"""

VERIFY_GATE_HTML = BASE_LAYOUT + """
<div class="wrapper">
  <div id="step-1" class="step">
    <h1 class="page-title">Roblox Authentication</h1>
    <p class="page-subtitle">Verify your Roblox account to validate Parcel licenses.</p>
    
    <div class="form-group">
      <label for="username">Roblox Username</label>
      <input type="text" id="username" placeholder="e.g. Megamonster8312" autocomplete="off" />
    </div>
    <button id="start-btn" onclick="startVerification()">Generate Verification Key</button>
    <a href="/" class="btn-action btn-secondary"><i class="fa-solid fa-arrow-left"></i> Return Home</a>
    <div id="step1-status" class="status-badge"></div>
  </div>

  <div id="step-2" class="step" style="display: none;">
    <h1 class="page-title">Profile Confirmation</h1>
    <p class="page-subtitle" id="target-account-label">Target Account</p>
    
    <div class="instructions">
      <ol>
        <li>Click the code box below to copy the unique phrase.</li>
        <li>Paste it into your Roblox <b>Settings &rarr; About &rarr; About Me</b>.</li>
        <li>Save changes and return here to complete verification.</li>
      </ol>
    </div>
    
    <div class="code-box" id="phrase-display" title="Click to copy" onclick="copyPhrase()">...</div>
    <button id="verify-btn" onclick="checkVerification()">Verify Bio &amp; Continue</button>
    <button class="btn-secondary" onclick="resetForm()">Cancel &amp; Reset</button>
    <div id="step2-status" class="status-badge"></div>
  </div>
</div>

<script>
  let currentPhrase = "";
  let currentUserId = null;

  async function startVerification() {
    const username = document.getElementById('username').value.trim();
    const statusBox = document.getElementById('step1-status');
    const startBtn = document.getElementById('start-btn');
    
    if (!username) {
      showStatus(statusBox, 'Please enter your Roblox username.', 'error');
      return;
    }

    startBtn.disabled = true;
    startBtn.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Checking Account...';
    statusBox.style.display = 'none';

    try {
      const response = await fetch('/api/auth/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username })
      });

      const data = await response.json();

      if (!response.ok) {
        showStatus(statusBox, data.error || 'Failed to locate user.', 'error');
        return;
      }

      currentUserId = data.user_id;
      currentPhrase = data.phrase;

      document.getElementById('target-account-label').innerText = `@${data.username} (ID: ${data.user_id})`;
      document.getElementById('phrase-display').innerText = currentPhrase;

      document.getElementById('step-1').style.display = 'none';
      document.getElementById('step-2').style.display = 'block';
    } catch (err) {
      showStatus(statusBox, 'Connection timed out or network error.', 'error');
    } finally {
      startBtn.disabled = false;
      startBtn.innerText = "Generate Verification Key";
    }
  }

  async function checkVerification() {
    const statusBox = document.getElementById('step2-status');
    const verifyBtn = document.getElementById('verify-btn');

    verifyBtn.disabled = true;
    verifyBtn.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Inspecting Profile...';
    statusBox.style.display = 'none';

    try {
      const response = await fetch('/api/auth/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_id: currentUserId,
          phrase: currentPhrase
        })
      });

      const data = await response.json();

      if (data.verified) {
        window.location.href = '/products';
      } else {
        showStatus(statusBox, data.message || 'Key not found in bio. Please save and retry.', 'error');
      }
    } catch (err) {
      showStatus(statusBox, 'Connection error while checking bio.', 'error');
    } finally {
      verifyBtn.disabled = false;
      verifyBtn.innerText = "Verify Bio & Continue";
    }
  }

  function copyPhrase() {
    navigator.clipboard.writeText(currentPhrase);
    const box = document.getElementById('phrase-display');
    const original = box.innerText;
    box.innerText = "COPIED TO CLIPBOARD!";
    setTimeout(() => { box.innerText = original; }, 1200);
  }

  function showStatus(element, message, type) {
    element.className = `status-badge ${type}`;
    element.innerText = message;
    element.style.display = 'block';
  }

  function resetForm() {
    currentPhrase = "";
    currentUserId = null;
    document.getElementById('username').value = "";
    document.getElementById('step1-status').style.display = 'none';
    document.getElementById('step2-status').style.display = 'none';
    document.getElementById('step-2').style.display = 'none';
    document.getElementById('step-1').style.display = 'block';
  }
</script>
</body>
</html>
"""

DYNAMIC_PRODUCT_HTML = BASE_LAYOUT + """
<style>
.header-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--panel-border);
}
.user-card {
  display: flex;
  align-items: center;
  gap: 12px;
}
.avatar-img {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: #000;
}
.user-meta h3 {
  font-size: 14.5px;
  font-weight: 600;
  color: #fff;
}
.user-meta p {
  font-size: 12px;
  color: var(--text-dim);
}
.panel-box {
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: var(--radius-md);
  padding: 24px;
  margin-bottom: 18px;
  text-align: center;
}
</style>

<div class="wrapper">
  {% if user %}
    <div class="header-row">
      <div class="user-card">
        <img src="{{ user.avatar_url }}" alt="Avatar" class="avatar-img">
        <div class="user-meta">
          <h3>@{{ user.name }}</h3>
          <p>Roblox ID: {{ user.id }}</p>
        </div>
      </div>
      <a href="/logout?next={{ request.path }}" class="btn-secondary" style="margin: 0; padding: 6px 12px; font-size: 12px;">Sign Out</a>
    </div>

    <h1 class="page-title">{{ product.name }}</h1>
    <p class="page-subtitle">License Status &amp; Package Distribution</p>

    {% if is_owned %}
      <div class="panel-box">
        <div style="font-size: 32px; color: #34d399; margin-bottom: 12px;"><i class="fa-solid fa-circle-check"></i></div>
        <p style="color: #34d399; font-weight: 600; font-size: 15px; margin-bottom: 4px;">Whitelist Active</p>
        <p style="font-size: 13px; color: var(--text-muted); margin-bottom: 20px;">You hold an authorized Parcel license for this module.</p>
        <button onclick="downloadDirectly()" class="btn-action"><i class="fa-solid fa-download"></i> Download {{ product.file_name }}</button>
      </div>
    {% else %}
      <div class="panel-box">
        <div style="font-size: 32px; color: #f87171; margin-bottom: 12px;"><i class="fa-solid fa-circle-xmark"></i></div>
        <p style="color: #f87171; font-weight: 600; font-size: 15px; margin-bottom: 4px;">License Not Found</p>
        <p style="font-size: 13px; color: var(--text-muted);">Account @{{ user.name }} does not own this asset on Parcel.</p>
      </div>
    {% endif %}

    <a href="/products" class="btn-action btn-secondary"><i class="fa-solid fa-boxes-stacked"></i> All Products</a>

  {% else %}
    <div id="step-1" class="step">
      <h1 class="page-title">{{ product.name }}</h1>
      <p class="page-subtitle">Verify your Roblox account to download this product.</p>
      
      <div class="form-group">
        <label for="username">Roblox Username</label>
        <input type="text" id="username" placeholder="e.g. Megamonster8312" autocomplete="off" />
      </div>
      <button id="start-btn" onclick="startVerification()">Verify Ownership</button>
      <a href="/products" class="btn-action btn-secondary"><i class="fa-solid fa-arrow-left"></i> All Products</a>
      <div id="step1-status" class="status-badge"></div>
    </div>

    <div id="step-2" class="step" style="display: none;">
      <h1 class="page-title">Profile Confirmation</h1>
      <p class="page-subtitle" id="target-account-label">Target Account</p>
      
      <div class="instructions">
        <ol>
          <li>Click the box below to copy your temporary token.</li>
          <li>Paste it into Roblox Profile <b>Settings &rarr; About Me</b>.</li>
          <li>Save changes on Roblox and press verify below.</li>
        </ol>
      </div>
      
      <div class="code-box" id="phrase-display" title="Click to copy" onclick="copyPhrase()">...</div>
      <button id="verify-btn" onclick="checkVerification()">Verify Bio &amp; Fetch File</button>
      <button class="btn-secondary" onclick="resetForm()">Cancel</button>
      <div id="step2-status" class="status-badge"></div>
    </div>

    <div id="step-3" class="step" style="display: none; text-align: center;">
      <div style="font-size: 40px; color: #34d399; margin-bottom: 14px;"><i class="fa-solid fa-circle-check"></i></div>
      <h1 class="page-title">Verified!</h1>
      <p class="page-subtitle">License confirmed. Starting your download automatically...</p>
      <a href="/products" class="btn-action btn-secondary" style="margin-top: 20px;">Return to Dashboard</a>
    </div>
  {% endif %}
</div>

<script>
  const productSlug = "{{ slug }}";
  const expectedFileName = "{{ product.file_name }}";

  function triggerBlobDownload(base64Data, filename) {
    const byteCharacters = atob(base64Data);
    const byteNumbers = new Array(byteCharacters.length);
    for (let i = 0; i < byteCharacters.length; i++) {
      byteNumbers[i] = byteCharacters.charCodeAt(i);
    }
    const byteArray = new Uint8Array(byteNumbers);
    const blob = new Blob([byteArray], { type: "application/octet-stream" });

    const blobUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = blobUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
  }

  async function downloadDirectly() {
    try {
      const res = await fetch(`/api/user/download/${productSlug}`);
      const data = await res.json();
      if (data.file_data) {
        triggerBlobDownload(data.file_data, data.filename || expectedFileName);
      } else {
        alert(data.error || "Download failed.");
      }
    } catch(err) {
      alert("Error contacting server.");
    }
  }

  let currentPhrase = "";
  let currentUserId = null;

  async function startVerification() {
    const username = document.getElementById('username').value.trim();
    const statusBox = document.getElementById('step1-status');
    const startBtn = document.getElementById('start-btn');
    
    if (!username) {
      showStatus(statusBox, 'Please enter a Roblox username.', 'error');
      return;
    }

    startBtn.disabled = true;
    startBtn.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Checking Whitelist...';
    statusBox.style.display = 'none';

    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 7000);

      const response = await fetch(`/files/${productSlug}/api/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      const data = await response.json();

      if (!response.ok) {
        showStatus(statusBox, data.error || 'Failed to verify account.', 'error');
        return;
      }

      currentUserId = data.user_id;
      currentPhrase = data.phrase;

      document.getElementById('target-account-label').innerText = `@${data.username} (ID: ${data.user_id})`;
      document.getElementById('phrase-display').innerText = currentPhrase;

      document.getElementById('step-1').style.display = 'none';
      document.getElementById('step-2').style.display = 'block';
    } catch (err) {
      showStatus(statusBox, 'Connection timed out or server unavailable.', 'error');
    } finally {
      startBtn.disabled = false;
      startBtn.innerText = "Verify Ownership";
    }
  }

  async function checkVerification() {
    const statusBox = document.getElementById('step2-status');
    const verifyBtn = document.getElementById('verify-btn');

    verifyBtn.disabled = true;
    verifyBtn.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Checking Bio...';
    statusBox.style.display = 'none';

    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 7000);

      const response = await fetch(`/files/${productSlug}/api/verify`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_id: currentUserId,
          phrase: currentPhrase
        }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      const data = await response.json();

      if (data.verified && data.file_data) {
        document.getElementById('step-2').style.display = 'none';
        document.getElementById('step-3').style.display = 'block';
        triggerBlobDownload(data.file_data, data.filename || expectedFileName);
        setTimeout(() => { window.location.reload(); }, 1600);
      } else {
        showStatus(statusBox, data.message || 'Code not found in bio. Please retry.', 'error');
      }
    } catch (err) {
      showStatus(statusBox, 'Connection timed out while checking bio.', 'error');
    } finally {
      verifyBtn.disabled = false;
      verifyBtn.innerText = "Verify Bio & Fetch File";
    }
  }

  function copyPhrase() {
    navigator.clipboard.writeText(currentPhrase);
    const box = document.getElementById('phrase-display');
    const original = box.innerText;
    box.innerText = "COPIED TO CLIPBOARD!";
    setTimeout(() => { box.innerText = original; }, 1200);
  }

  function showStatus(element, message, type) {
    element.className = `status-badge ${type}`;
    element.innerText = message;
    element.style.display = 'block';
  }

  function resetForm() {
    currentPhrase = "";
    currentUserId = null;
    document.getElementById('username').value = "";
    document.getElementById('step1-status').style.display = 'none';
    document.getElementById('step2-status').style.display = 'none';
    document.getElementById('step-2').style.display = 'none';
    document.getElementById('step-3').style.display = 'none';
    document.getElementById('step-1').style.display = 'block';
  }
</script>
</body>
</html>
"""

# ─── Static Asset Handlers ───────────────────────────────────────
@app.route("/apple-touch-icon.png")
@app.route("/favicon-32x32.png")
@app.route("/favicon-16x16.png")
@app.route("/favicon.ico")
@app.route("/site.webmanifest")
def serve_static_favicon_files():
    filename = request.path.lstrip("/")
    for search_dir in [BASE_DIR, os.path.join(BASE_DIR, "static")]:
        if os.path.exists(os.path.join(search_dir, filename)):
            return send_from_directory(search_dir, filename)
    abort(404)

# ─── Routes ──────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template_string(
        LANDING_HTML,
        title="MGST Retail",
        mega_avatar=MEGA_AVATAR_URL,
        stefan_avatar=STEFAN_AVATAR_URL,
    )

@app.route("/logout")
def logout():
    session.clear()
    next_url = request.args.get("next")
    if next_url and next_url.startswith("/"):
        return redirect(next_url)
    return redirect(url_for("index"))

@app.route("/products")
def products_page():
    user = session.get("user")
    if not user:
        return render_template_string(VERIFY_GATE_HTML, title="MGST Retail - Login")

    user_id = user["id"]
    products_raw = load_products()
    products_list = []

    for slug, info in products_raw.items():
        is_owned = check_parcel_whitelist(info.get("parcel_product_id"), user_id)
        products_list.append({
            "slug": slug,
            "name": info.get("name", slug),
            "file_name": info.get("file_name", ""),
            "owned": is_owned
        })

    return render_template_string(
        PRODUCTS_DASHBOARD_HTML,
        title="MGST Retail - Products",
        user=user,
        products=products_list
    )

@app.route("/api/auth/start", methods=["POST"])
def auth_start():
    data = request.get_json(silent=True) or {}
    username = data.get("username", "").strip()

    if not username:
        return jsonify({"error": "Username is required."}), 400

    user_info = get_roblox_user(username)
    if not user_info:
        return jsonify({"error": f"Roblox user '{username}' could not be reached."}), 404

    is_blacklisted, blacklist_reason = check_blacklist(user_info["id"], user_info["name"])
    if is_blacklisted:
        return jsonify({"error": blacklist_reason}), 403

    phrase = generate_phrase(6)
    return jsonify({
        "username": user_info["name"],
        "user_id": user_info["id"],
        "phrase": phrase,
    })

@app.route("/api/auth/verify", methods=["POST"])
def auth_verify():
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id")
    phrase = data.get("phrase", "").strip()

    if not user_id or not phrase:
        return jsonify({"error": "Missing parameters."}), 400

    current_bio = get_roblox_bio(user_id)
    if current_bio is None:
        return jsonify({"verified": False, "message": "Failed to read bio from Roblox. Please retry."}), 502

    if phrase.lower() in current_bio.lower():
        url = f"https://users.roblox.com/v1/users/{user_id}"
        username = "Unknown"
        try:
            res = session_http.get(url, timeout=(4, 4))
            if res.status_code == 200:
                username = res.json().get("name", "Unknown")
        except Exception:
            pass

        avatar_url = get_roblox_avatar(user_id)

        session["user"] = {
            "id": user_id,
            "name": username,
            "avatar_url": avatar_url
        }

        return jsonify({"verified": True})

    return jsonify({
        "verified": False,
        "message": "Phrase not found in your bio. Make sure to save your profile changes and try again."
    })

@app.route("/api/user/download/<slug>")
def user_download_product(slug):
    user = session.get("user")
    if not user:
        return jsonify({"error": "Unauthorized. Please verify and log in."}), 401

    products = load_products()
    if slug not in products:
        return jsonify({"error": "Product not found."}), 404

    product = products[slug]
    user_id = user["id"]

    if not check_parcel_whitelist(product.get("parcel_product_id"), user_id):
        return jsonify({"error": "Access Denied: Product is not owned on Parcel."}), 403

    file_name = product.get("file_name")
    file_payload = get_file_payload_base64(file_name)
    if not file_payload:
        return jsonify({"error": f"File '{file_name}' not found in repository root or assets directory."}), 404

    return jsonify({
        "file_data": file_payload,
        "filename": file_name
    })

@app.route("/files/<slug>")
def dynamic_product_page(slug):
    products = load_products()
    if slug not in products:
        abort(404)

    product = products[slug]
    user = session.get("user")
    is_owned = False

    if user:
        is_owned = check_parcel_whitelist(product.get("parcel_product_id"), user["id"])

    response = Response(
        render_template_string(
            DYNAMIC_PRODUCT_HTML,
            title=f"MGST Retail - {product.get('name', slug)}",
            product=product,
            slug=slug,
            user=user,
            is_owned=is_owned
        ),
        mimetype="text/html",
    )
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

@app.route("/files/<slug>/api/start", methods=["POST"])
def dynamic_product_start(slug):
    products = load_products()
    if slug not in products:
        return jsonify({"error": "Product not found."}), 404

    product = products[slug]
    data = request.get_json(silent=True) or {}
    username = data.get("username", "").strip()

    if not username:
        return jsonify({"error": "Username is required."}), 400

    user_info = get_roblox_user(username)
    if not user_info:
        return (
            jsonify({
                "error": f"Roblox user '{username}' could not be reached. Check spelling or try again."
            }),
            404,
        )

    user_id = user_info["id"]

    is_blacklisted, blacklist_reason = check_blacklist(
        user_id, user_info["name"]
    )
    if is_blacklisted:
        return jsonify({"error": blacklist_reason}), 403

    product_id = product.get("parcel_product_id")

    if not check_parcel_whitelist(product_id, user_id):
        return (
            jsonify({
                "error": f"Access Denied: Roblox user '{user_info['name']}' does not own {product.get('name', 'this product')} on Parcel."
            }),
            403,
        )

    phrase = generate_phrase(6)
    return jsonify({
        "username": user_info["name"],
        "user_id": user_id,
        "phrase": phrase,
    })

@app.route("/files/<slug>/api/verify", methods=["POST"])
def dynamic_product_verify(slug):
    products = load_products()
    if slug not in products:
        return jsonify({"error": "Product not found."}), 404

    product = products[slug]
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id")
    phrase = data.get("phrase", "").strip()

    if not user_id or not phrase:
        return jsonify({"error": "Missing parameters."}), 400

    is_blacklisted, blacklist_reason = check_blacklist(user_id, "")
    if is_blacklisted:
        return jsonify({"verified": False, "message": blacklist_reason}), 403

    product_id = product.get("parcel_product_id")

    if not check_parcel_whitelist(product_id, user_id):
        return (
            jsonify({
                "verified": False,
                "message": "Access Denied: Product ownership not found on Parcel.",
            }),
            403,
        )

    current_bio = get_roblox_bio(user_id)
    if current_bio is None:
        return (
            jsonify({
                "verified": False,
                "message": "Failed to read bio from Roblox. Please retry.",
            }),
            502,
        )

    if phrase.lower() in current_bio.lower():
        file_name = product.get("file_name")
        file_payload = get_file_payload_base64(file_name)
        if not file_payload:
            return (
                jsonify({
                    "verified": False,
                    "message": f"Verified, but '{file_name}' was not found in the root directory or static assets.",
                }),
                404,
            )

        url = f"https://users.roblox.com/v1/users/{user_id}"
        username = "Unknown"
        try:
            res = session_http.get(url, timeout=(4, 4))
            if res.status_code == 200:
                username = res.json().get("name", "Unknown")
        except Exception:
            pass

        avatar_url = get_roblox_avatar(user_id)
        session["user"] = {
            "id": user_id,
            "name": username,
            "avatar_url": avatar_url
        }

        return jsonify({
            "verified": True,
            "message": "Ownership confirmed!",
            "file_data": file_payload,
            "filename": file_name,
        })

    return jsonify({
        "verified": False,
        "message": "Phrase not found in your bio. Make sure to save your profile changes and try again.",
    })

# ─── Entry Point ──────────────────────────────────────────────────
if __name__ == "__main__":
    port = int(os.environ.get("SERVER_PORT", os.environ.get("PORT", 9021)))
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
