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
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "mgst_retail_glassmorphism_secret_key_2026")[span_0](start_span)[span_0](end_span)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))[span_1](start_span)[span_1](end_span)

FIREBASE_DATABASE_URL = os.environ.get(
    "FIREBASE_DATABASE_URL",
    "https://device-streaming-272daf52-default-rtdb.europe-west1.firebasedatabase.app/"
)[span_2](start_span)[span_2](end_span)
FIREBASE_RAW_JSON = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON")[span_3](start_span)[span_3](end_span)
FIREBASE_CRED_PATH = os.environ.get("FIREBASE_CREDENTIALS_PATH", "serviceAccountKey.json")[span_4](start_span)[span_4](end_span)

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
    print(f"CRITICAL: Failed to initialize Firebase Admin SDK: {e}", file=sys.stderr)[span_5](start_span)[span_5](end_span)

# Global Configuration
PARCEL_API_URL = os.environ.get("PARCEL_API_URL", "https://whitelist.parcelroblox.com/v1/check")[span_6](start_span)[span_6](end_span)
HARDCODED_PARCEL_HUB_ID = os.environ.get("PARCEL_HUB_ID", "6a78c41a95c5255d426aec2b")[span_7](start_span)[span_7](end_span)

DISCORD_INVITE_URL = "https://discord.gg/NghYfG7TjU"
CONTACT_EMAIL = "mega@mgst.megamonster8312.win"

# Staff Headshot URLs
MEGA_AVATAR_URL = "https://tr.rbxcdn.com/30DAY-AvatarHeadshot-905C900F9D63CEB672F156670DE6A7BD-Png/150/150/AvatarHeadshot/Png/noFilter[span_8](start_span)"[span_8](end_span)
STEFAN_AVATAR_URL = "https://tr.rbxcdn.com/30DAY-AvatarHeadshot-289E0F985F5C66DCDD60E16D3B38D311-Png-Background/150/150/AvatarHeadshot/Webp/noFilter[span_9](start_span)"[span_9](end_span)

WORDS = [
    "apple", "banana", "robot", "dragon", "galaxy", "rocket", "forest",
    "ocean", "planet", "thunder", "shadow", "castle", "bridge", "silver",
    "golden", "wizard", "falcon", "comet", "island", "crystal", "ember"
][span_10](start_span)[span_10](end_span)

session_http = requests.Session()[span_11](start_span)[span_11](end_span)
session_http.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
})[span_12](start_span)[span_12](end_span)

# ─── Firebase Database Layer ──────────────────────────────────────
def load_data():
    try:
        ref = db.reference("retail_data")
        data = ref.get()
        if data and isinstance(data, dict):
            return data
    except Exception as e:
        print(f"[Firebase read error] {e}", file=sys.stderr)[span_13](start_span)[span_13](end_span)

    # Fallback to local data.json if available in repository
    local_data_file = os.path.join(BASE_DIR, "data.json")[span_14](start_span)[span_14](end_span)
    if os.path.exists(local_data_file):[span_15](start_span)[span_15](end_span)
        try:
            with open(local_data_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as err:
            print(f"[Local data.json read error] {err}", file=sys.stderr)[span_16](start_span)[span_16](end_span)
    return {}[span_17](start_span)[span_17](end_span)

def load_products():
    data = load_data()[span_18](start_span)[span_18](end_span)
    return data.get("products", {})[span_19](start_span)[span_19](end_span)

def check_blacklist(user_id: int, username: str) -> tuple[bool, str]:
    data = load_data()[span_20](start_span)[span_20](end_span)
    blacklist = data.get("blacklist", {})[span_21](start_span)[span_21](end_span)

    blacklisted_users = blacklist.get("users", [])[span_22](start_span)[span_22](end_span)
    for entry in blacklisted_users:[span_23](start_span)[span_23](end_span)
        if str(entry).lower() in (str(user_id).lower(), username.lower()):[span_24](start_span)[span_24](end_span)
            return True, f"Access Denied: Your account (@{username}) is blacklisted.[span_25](start_span)"[span_25](end_span)

    blacklisted_groups = blacklist.get("groups", [])[span_26](start_span)[span_26](end_span)
    if blacklisted_groups:[span_27](start_span)[span_27](end_span)
        try:
            url = f"https://groups.roblox.com/v2/users/{user_id}/groups/roles[span_28](start_span)"[span_28](end_span)
            res = session_http.get(url, timeout=(4, 4))[span_29](start_span)[span_29](end_span)
            if res.status_code == 200:[span_30](start_span)[span_30](end_span)
                user_groups = res.json().get("data", [])[span_31](start_span)[span_31](end_span)
                user_group_map = {
                    g["group"]["id"]: g["group"]["name"]
                    for g in user_groups
                    if "group" in g
                }[span_32](start_span)[span_32](end_span)

                for bg in blacklisted_groups:[span_33](start_span)[span_33](end_span)
                    bg_id = bg.get("group_id")[span_34](start_span)[span_34](end_span)
                    if bg_id in user_group_map:[span_35](start_span)[span_35](end_span)
                        excluded = [
                            str(e).lower() for e in bg.get("excluded_users", [])
                        ][span_36](start_span)[span_36](end_span)
                        if (
                            str(user_id).lower() not in excluded
                            and username.lower() not in excluded
                        ):[span_37](start_span)[span_37](end_span)
                            group_name = user_group_map[bg_id][span_38](start_span)[span_38](end_span)
                            return (
                                True,
                                f"Access Denied: You are blacklisted due to membership in group '{group_name}'.",
                            )[span_39](start_span)[span_39](end_span)
        except Exception as e:
            print(f"[Error checking group blacklist] {e}", file=sys.stderr)[span_40](start_span)[span_40](end_span)

    return False, "[span_41](start_span)"[span_41](end_span)

def check_parcel_whitelist(product_id: str, user_id: int) -> bool:
    if not product_id:[span_42](start_span)[span_42](end_span)
        return False[span_43](start_span)[span_43](end_span)
    params = {
        "hubID": HARDCODED_PARCEL_HUB_ID,
        "productID": product_id,
        "robloxID": user_id,
    }[span_44](start_span)[span_44](end_span)
    try:
        res = session_http.get(PARCEL_API_URL, params=params, timeout=(4, 4))[span_45](start_span)[span_45](end_span)
        if res.status_code == 200:[span_46](start_span)[span_46](end_span)
            data = res.json()[span_47](start_span)[span_47](end_span)
            return bool(data.get("details", {}).get("owned", False))[span_48](start_span)[span_48](end_span)
        print(f"[Parcel API] HTTP {res.status_code}", file=sys.stderr)[span_49](start_span)[span_49](end_span)
    except Exception as e:
        print(f"[Parcel API Error] {e}", file=sys.stderr)[span_50](start_span)[span_50](end_span)
    return False[span_51](start_span)[span_51](end_span)

def generate_phrase(word_count: int = 6) -> str:
    return " ".join(random.sample(WORDS, word_count))[span_52](start_span)[span_52](end_span)

def get_roblox_user(username: str) -> dict | None:
    url = "https://users.roblox.com/v1/usernames/users[span_53](start_span)"[span_53](end_span)
    payload = {"usernames": [username], "excludeBannedUsers": False}[span_54](start_span)[span_54](end_span)
    try:
        res = session_http.post(url, json=payload, timeout=(4, 4))[span_55](start_span)[span_55](end_span)
        if res.status_code == 200:[span_56](start_span)[span_56](end_span)
            data = res.json().get("data", [])[span_57](start_span)[span_57](end_span)
            if data:[span_58](start_span)[span_58](end_span)
                return {"id": data[0]["id"], "name": data[0]["name"]}[span_59](start_span)[span_59](end_span)
    except Exception as e:
        print(f"[Error fetching Roblox user] {e}", file=sys.stderr)[span_60](start_span)[span_60](end_span)
    return None[span_61](start_span)[span_61](end_span)

def get_roblox_bio(user_id: int) -> str | None:
    url = f"https://users.roblox.com/v1/users/{user_id}[span_62](start_span)"[span_62](end_span)
    try:
        res = session_http.get(url, timeout=(4, 4))[span_63](start_span)[span_63](end_span)
        if res.status_code == 200:[span_64](start_span)[span_64](end_span)
            return res.json().get("description", "")[span_65](start_span)[span_65](end_span)
    except Exception as e:
        print(f"[Error fetching Roblox bio] {e}", file=sys.stderr)[span_66](start_span)[span_66](end_span)
    return None[span_67](start_span)[span_67](end_span)

def get_roblox_avatar(user_id: int) -> str:
    url = f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={user_id}&size=150x150&format=Png&isCircular=true[span_68](start_span)"[span_68](end_span)
    try:
        res = session_http.get(url, timeout=(4, 4))[span_69](start_span)[span_69](end_span)
        if res.status_code == 200:[span_70](start_span)[span_70](end_span)
            data = res.json().get("data", [])[span_71](start_span)[span_71](end_span)
            if data and "imageUrl" in data[0]:[span_72](start_span)[span_72](end_span)
                return data[0]["imageUrl"][span_73](start_span)[span_73](end_span)
    except Exception as e:
        print(f"[Error fetching avatar] {e}", file=sys.stderr)[span_74](start_span)[span_74](end_span)
    return "https://www.roblox.com/headshot-thumbnail/image?userId=1&width=150&height=150&format=png[span_75](start_span)"[span_75](end_span)

def get_file_payload_base64(file_name: str):
    possible_paths = [
        os.path.join(BASE_DIR, file_name),
        os.path.join(BASE_DIR, "static", file_name),
        os.path.join(BASE_DIR, "assets", file_name)
    ][span_76](start_span)[span_76](end_span)
    for path in possible_paths:[span_77](start_span)[span_77](end_span)
        if os.path.exists(path):[span_78](start_span)[span_78](end_span)
            with open(path, "rb") as f:[span_79](start_span)[span_79](end_span)
                return base64.b64encode(f.read()).decode("utf-8")[span_80](start_span)[span_80](end_span)
    return None[span_81](start_span)[span_81](end_span)

# ─── Template Layers (Completely Redesigned UI) ─────────────────
BASE_LAYOUT = f"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{{{{ title or "MGST Retail" }}}}</title>

<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png">
<link rel="icon" type="image/png" sizes="16x16" href="/favicon-16x16.png">
<link rel="manifest" href="/site.webmanifest">

<link rel="stylesheet" href="https://fastly.jsdelivr.net/npm/simple-icons-font@v16/font/simple-icons.min.css">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root {{
  --bg-main: #050507;
  --panel-bg: rgba(16, 16, 22, 0.72);
  --panel-border: rgba(255, 255, 255, 0.08);
  --panel-border-hover: rgba(255, 255, 255, 0.18);
  --panel-subtle: rgba(255, 255, 255, 0.03);
  --text-main: #f3f4f6;
  --text-muted: #94a3b8;
  --text-dim: #64748b;
  --accent-cyan: #38bdf8;
  --accent-indigo: #6366f1;
  --accent-emerald: #10b981;
  --accent-rose: #f43f5e;
  --glow-cyan: rgba(56, 189, 248, 0.15);
}}

* {{
  box-sizing: border-box;
  margin: 0;
  padding: 0;
  -webkit-font-smoothing: antialiased;
}}

body {{
  background-color: var(--bg-main);
  background-image: 
    radial-gradient(ellipse 80% 50% at 50% -20%, rgba(99, 102, 241, 0.22), transparent 70%),
    radial-gradient(circle at 10% 90%, rgba(56, 189, 248, 0.08), transparent 45%),
    radial-gradient(circle at 90% 80%, rgba(168, 85, 247, 0.08), transparent 45%);
  background-attachment: fixed;
  color: var(--text-main);
  font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding-top: 100px;
  padding-bottom: 70px;
  position: relative;
  overflow-x: hidden;
}}

/* Top Navbar */
.navbar {{
  position: fixed;
  top: 16px;
  left: 50%;
  transform: translateX(-50%);
  width: calc(100% - 32px);
  max-width: 960px;
  height: 60px;
  background: rgba(10, 10, 15, 0.75);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  border: 1px solid var(--panel-border);
  border-radius: 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  z-index: 1000;
  box-shadow: 0 10px 30px -10px rgba(0, 0, 0, 0.6);
}}

.nav-brand {{
  display: flex;
  align-items: center;
  gap: 10px;
  text-decoration: none;
  color: #ffffff;
  font-weight: 700;
  font-size: 16px;
  letter-spacing: -0.4px;
}}
.nav-brand-badge {{
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: linear-gradient(135deg, var(--accent-cyan), var(--accent-indigo));
  box-shadow: 0 0 12px var(--accent-cyan);
}}

.nav-links {{
  display: flex;
  align-items: center;
  gap: 8px;
}}

.nav-item {{
  font-size: 13px;
  font-weight: 600;
  color: var(--text-muted);
  text-decoration: none;
  padding: 8px 14px;
  border-radius: 12px;
  background: transparent;
  border: 1px solid transparent;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
}}
.nav-item:hover {{
  color: #ffffff;
  background: var(--panel-subtle);
  border-color: var(--panel-border);
}}
.nav-item.highlight {{
  background: rgba(255, 255, 255, 0.08);
  border-color: rgba(255, 255, 255, 0.14);
  color: #ffffff;
}}
.nav-item.highlight:hover {{
  background: rgba(255, 255, 255, 0.14);
}}

.nav-user-pill {{
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 30px;
  padding: 4px 12px 4px 5px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  font-weight: 600;
  color: #fff;
  text-decoration: none;
  transition: all 0.2s ease;
}}
.nav-user-pill:hover {{
  border-color: var(--panel-border-hover);
  background: rgba(255, 255, 255, 0.1);
}}
.nav-user-pill img {{
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, 0.2);
}}

/* Main Card Shell */
.app-container {{
  width: calc(100% - 32px);
  max-width: 580px;
  background: var(--panel-bg);
  backdrop-filter: blur(24px);
  -webkit-backdrop-filter: blur(24px);
  border: 1px solid var(--panel-border);
  border-radius: 24px;
  padding: 36px 32px;
  box-shadow: 0 20px 50px -15px rgba(0, 0, 0, 0.8),
              inset 0 1px 0 0 rgba(255, 255, 255, 0.08);
  position: relative;
  z-index: 10;
}}

.app-container::before {{
  content: '';
  position: absolute;
  top: 0;
  left: 25%;
  right: 25%;
  height: 1px;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.35), transparent);
}}

h1.hero-title {{
  font-size: 26px;
  font-weight: 800;
  letter-spacing: -0.6px;
  color: #ffffff;
  margin-bottom: 6px;
  text-align: center;
  background: linear-gradient(135deg, #ffffff 40%, #94a3b8);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
}}

p.hero-subtitle {{
  font-size: 14px;
  color: var(--text-muted);
  text-align: center;
  margin-bottom: 28px;
  line-height: 1.5;
}}

.section-tag {{
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 1.2px;
  color: var(--text-dim);
  margin-bottom: 12px;
  display: flex;
  align-items: center;
  gap: 6px;
}}
.section-tag::after {{
  content: '';
  flex: 1;
  height: 1px;
  background: var(--panel-border);
}}

/* Form Controls */
.input-wrapper {{
  margin-bottom: 20px;
}}
.input-label {{
  display: block;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-muted);
  margin-bottom: 8px;
}}
.custom-input {{
  width: 100%;
  padding: 14px 16px;
  background: rgba(0, 0, 0, 0.4);
  border: 1px solid var(--panel-border);
  border-radius: 14px;
  color: #ffffff;
  font-size: 14.5px;
  font-family: inherit;
  outline: none;
  transition: all 0.2s ease;
}}
.custom-input:focus {{
  border-color: var(--accent-cyan);
  box-shadow: 0 0 0 3px var(--glow-cyan);
  background: rgba(0, 0, 0, 0.6);
}}

/* Buttons */
.btn-primary {{
  width: 100%;
  padding: 14px 20px;
  background: #ffffff;
  color: #050507;
  border: 1px solid #ffffff;
  border-radius: 14px;
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.2s ease;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  text-decoration: none;
  font-family: inherit;
}}
.btn-primary:hover {{
  background: #e2e8f0;
  transform: translateY(-1px);
  box-shadow: 0 8px 20px -6px rgba(255, 255, 255, 0.3);
}}
.btn-primary:disabled {{
  background: rgba(255, 255, 255, 0.08);
  border-color: transparent;
  color: var(--text-dim);
  cursor: not-allowed;
  transform: none;
  box-shadow: none;
}}

.btn-ghost {{
  width: 100%;
  padding: 12px 18px;
  background: var(--panel-subtle);
  color: var(--text-muted);
  border: 1px solid var(--panel-border);
  border-radius: 14px;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s ease;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  text-decoration: none;
  margin-top: 10px;
  font-family: inherit;
}}
.btn-ghost:hover {{
  background: rgba(255, 255, 255, 0.07);
  color: #ffffff;
  border-color: var(--panel-border-hover);
}}

/* Interactive Code Box */
.interactive-code {{
  background: #020204;
  border: 1px dashed rgba(56, 189, 248, 0.3);
  border-radius: 14px;
  padding: 16px;
  margin: 18px 0;
  text-align: center;
  font-family: 'JetBrains Mono', monospace;
  font-size: 15px;
  font-weight: 600;
  color: var(--accent-cyan);
  cursor: pointer;
  user-select: all;
  transition: all 0.2s ease;
  position: relative;
}}
.interactive-code:hover {{
  border-color: var(--accent-cyan);
  background: rgba(56, 189, 248, 0.03);
}}

/* Instructions */
.guide-box {{
  background: rgba(255, 255, 255, 0.02);
  border: 1px solid var(--panel-border);
  border-radius: 14px;
  padding: 16px 20px;
  font-size: 13px;
  color: var(--text-muted);
  line-height: 1.6;
  margin-bottom: 20px;
}}
.guide-box ol {{
  padding-left: 18px;
}}
.guide-box li {{
  margin-bottom: 6px;
}}
.guide-box b {{
  color: #fff;
}}

/* Status Toasts */
.status-pill {{
  margin-top: 16px;
  padding: 12px 16px;
  border-radius: 12px;
  font-size: 13px;
  font-weight: 500;
  text-align: center;
  display: none;
  line-height: 1.4;
}}
.status-pill.error {{
  display: block;
  background: rgba(244, 63, 94, 0.1);
  color: #fda4af;
  border: 1px solid rgba(244, 63, 94, 0.3);
}}
.status-pill.success {{
  display: block;
  background: rgba(16, 185, 129, 0.1);
  color: #6ee7b7;
  border: 1px solid rgba(16, 185, 129, 0.3);
}}

/* Footer Watermark */
.site-footer {{
  position: fixed;
  bottom: 16px;
  left: 50%;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 12px;
  background: rgba(10, 10, 15, 0.75);
  backdrop-filter: blur(12px);
  border: 1px solid var(--panel-border);
  border-radius: 30px;
  padding: 6px 16px;
  font-size: 12px;
  color: var(--text-dim);
  z-index: 999;
  pointer-events: auto;
}}
.site-footer a {{
  color: var(--text-muted);
  text-decoration: none;
  transition: color 0.15s ease;
}}
.site-footer a:hover {{
  color: var(--accent-cyan);
}}

@media (max-width: 640px) {{
  .navbar {{
    width: calc(100% - 24px);
    padding: 0 12px;
  }}
  .app-container {{
    width: calc(100% - 24px);
    padding: 24px 20px;
  }}
  .nav-item span.label-text {{
    display: none;
  }}
}}
</style>
</head>
<body>

<nav class="navbar">
  <a href="/" class="nav-brand">
    <div class="nav-brand-badge"></div>
    <span>MGST Retail</span>
  </a>
  <div class="nav-links">
    <a href="/" class="nav-item"><i class="si si-home"></i> <span class="label-text">Home</span></a>
    <a href="/products" class="nav-item"><i class="si si-cube"></i> <span class="label-text">Products</span></a>
    <a href="{DISCORD_INVITE_URL}" target="_blank" class="nav-item" style="color: #818cf8;"><i class="si si-discord"></i> <span class="label-text">Discord</span></a>
    <a href="mailto:{CONTACT_EMAIL}" class="nav-item" style="color: var(--accent-cyan);"><i class="si si-gmail"></i> <span class="label-text">Support</span></a>
    {{% if session.get('user') %}}
      <a href="/products" class="nav-user-pill">
        <img src="{{{{ session.get('user').avatar_url }}}}" alt="Avatar">
        <span>@{{{{ session.get('user').name }}}}</span>
      </a>
    {{% else %}}
      <a href="/products" class="nav-item highlight">Login</a>
    {{% endif %}}
  </div>
</nav>

<div class="site-footer">
  <span>vibecoded with care</span>
  <span>&bull;</span>
  <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>
</div>
"""

LANDING_HTML = BASE_LAYOUT + f"""
<style>
.staff-grid {{
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 24px;
}}
.staff-tile {{
  display: flex;
  align-items: center;
  gap: 14px;
  background: var(--panel-subtle);
  border: 1px solid var(--panel-border);
  border-radius: 16px;
  padding: 12px 16px;
  transition: all 0.2s ease;
}}
.staff-tile:hover {{
  border-color: var(--panel-border-hover);
  background: rgba(255, 255, 255, 0.05);
}}
.staff-avatar {{
  width: 46px;
  height: 46px;
  border-radius: 50%;
  border: 2px solid rgba(255, 255, 255, 0.12);
  background: #000;
  object-fit: cover;
}}
.staff-details h4 {{
  font-size: 14.5px;
  font-weight: 700;
  color: #ffffff;
}}
.staff-details p {{
  font-size: 12.5px;
  color: var(--text-dim);
}}

.contact-card {{
  background: linear-gradient(135deg, rgba(56, 189, 248, 0.08), rgba(99, 102, 241, 0.04));
  border: 1px solid rgba(56, 189, 248, 0.2);
  border-radius: 16px;
  padding: 16px;
  margin-bottom: 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}}
.contact-meta p {{
  font-size: 12px;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.8px;
  font-weight: 600;
}}
.contact-meta a {{
  font-size: 13.5px;
  color: var(--accent-cyan);
  text-decoration: none;
  font-weight: 600;
}}
.contact-meta a:hover {{
  text-decoration: underline;
}}
</style>

<div class="app-container">
  <h1 class="hero-title">MGST Retail</h1>
  <p class="hero-subtitle">High-fidelity Point of Sale (POS) and retail management systems crafted for Roblox experiences.</p>

  <div class="section-tag">Direct Inquiries</div>
  <div class="contact-card">
    <div class="contact-meta">
      <p>Official Contact</p>
      <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>
    </div>
    <a href="{DISCORD_INVITE_URL}" target="_blank" class="nav-item" style="background: rgba(99, 102, 241, 0.2); color: #fff; border: 1px solid rgba(99, 102, 241, 0.4);">
      <i class="si si-discord"></i> Join Discord
    </a>
  </div>

  <div class="section-tag">Leadership</div>
  <div class="staff-grid">
    <div class="staff-tile">
      <img src="{{{{ mega_avatar }}}}" alt="Mega" class="staff-avatar">
      <div class="staff-details">
        <h4>Mega (Megamonster8312)</h4>
        <p>Founder & Lead Developer</p>
      </div>
    </div>
    <div class="staff-tile">
      <img src="{{{{ stefan_avatar }}}}" alt="stefan" class="staff-avatar">
      <div class="staff-details">
        <h4>stefan (stefan_2562)</h4>
        <p>Co-Owner & Operations</p>
      </div>
    </div>
  </div>

  <a href="/products" class="btn-primary">
    <span>Access Products Portal</span>
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
  </a>
</div>
</body>
</html>
"""

PRODUCTS_DASHBOARD_HTML = BASE_LAYOUT + """
<style>
.user-profile-strip {
  display: flex;
  justify-content: space-between;
  align-items: center;
  background: var(--panel-subtle);
  border: 1px solid var(--panel-border);
  border-radius: 16px;
  padding: 12px 18px;
  margin-bottom: 24px;
}
.user-info-side {
  display: flex;
  align-items: center;
  gap: 12px;
}
.user-avatar-big {
  width: 48px;
  height: 48px;
  border-radius: 50%;
  border: 2px solid rgba(255, 255, 255, 0.15);
  background: #000;
}
.user-details h3 {
  font-size: 15px;
  font-weight: 700;
  color: #fff;
}
.user-details p {
  font-size: 12px;
  color: var(--text-dim);
}

.product-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  background: var(--panel-subtle);
  border: 1px solid var(--panel-border);
  border-radius: 16px;
  padding: 16px 20px;
  margin-bottom: 12px;
  transition: all 0.2s ease;
  gap: 12px;
  flex-wrap: wrap;
}
.product-row:hover {
  border-color: var(--panel-border-hover);
  background: rgba(255, 255, 255, 0.05);
}
.product-meta h4 {
  font-size: 15px;
  font-weight: 700;
  color: #fff;
  margin-bottom: 3px;
}
.product-meta p {
  font-size: 12px;
  color: var(--text-dim);
  font-family: 'JetBrains Mono', monospace;
}

.pill-badge {
  padding: 5px 12px;
  border-radius: 30px;
  font-size: 11.5px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
.pill-owned {
  background: rgba(16, 185, 129, 0.15);
  color: #34d399;
  border: 1px solid rgba(16, 185, 129, 0.35);
}
.pill-unowned {
  background: rgba(244, 63, 94, 0.12);
  color: #fb7185;
  border: 1px solid rgba(244, 63, 94, 0.3);
}

.btn-download {
  padding: 7px 16px;
  border-radius: 10px;
  background: #ffffff;
  color: #000;
  font-size: 13px;
  font-weight: 700;
  border: none;
  cursor: pointer;
  transition: opacity 0.2s ease;
}
.btn-download:hover {
  opacity: 0.9;
}
</style>

<div class="app-container" style="max-width: 640px;">
  <div class="user-profile-strip">
    <div class="user-info-side">
      <img src="{{ user.avatar_url }}" alt="Avatar" class="user-avatar-big">
      <div class="user-details">
        <h3>@{{ user.name }}</h3>
        <p>Roblox ID &bull; {{ user.id }}</p>
      </div>
    </div>
    <a href="/logout" class="nav-item" style="color: #f87171; border-color: rgba(244, 63, 94, 0.2); background: rgba(244, 63, 94, 0.05);">
      Log Out
    </a>
  </div>

  <div class="section-tag">Authorized Deliverables</div>

  <div class="products-container">
    {% for p in products %}
      <div class="product-row">
        <div class="product-meta">
          <h4>{{ p.name }}</h4>
          <p>/files/{{ p.slug }}</p>
        </div>
        <div style="display: flex; align-items: center; gap: 10px;">
          {% if p.owned %}
            <span class="pill-badge pill-owned">Owned</span>
            <button class="btn-download" onclick="downloadProduct('{{ p.slug }}')">Download</button>
          {% else %}
            <span class="pill-badge pill-unowned">Locked</span>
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
        alert(data.error || "Failed to download asset.");
      }
    } catch(err) {
      alert("Network exception occurred while requesting payload.");
    }
  }
</script>
</body>
</html>
"""

VERIFY_GATE_HTML = BASE_LAYOUT + """
<div class="app-container">
  <div id="step-1" class="step active">
    <h1 class="hero-title">Account Login</h1>
    <p class="hero-subtitle">Verify your Roblox account to validate whitelist permissions and retrieve downloads.</p>
    
    <div class="input-wrapper">
      <label class="input-label" for="username">Roblox Username</label>
      <input type="text" id="username" class="custom-input" placeholder="e.g. builderman" autocomplete="off" />
    </div>

    <button id="start-btn" class="btn-primary" onclick="startVerification()">Generate Verification Token</button>
    <a href="/" class="btn-ghost">Back to Overview</a>
    <div id="step1-status" class="status-pill"></div>
  </div>

  <div id="step-2" class="step" style="display: none;">
    <h1 class="hero-title">Confirm Profile</h1>
    <p class="hero-subtitle" id="target-account-label">Target Account</p>
    
    <div class="guide-box">
      <ol>
        <li>Click the code phrase below to copy it.</li>
        <li>Paste it anywhere in your Roblox <b>About Me / Bio</b>.</li>
        <li>Save changes on Roblox, then click verify.</li>
      </ol>
    </div>

    <div class="interactive-code" id="phrase-display" title="Click to copy" onclick="copyPhrase()">...</div>

    <button id="verify-btn" class="btn-primary" onclick="checkVerification()">Verify Bio &amp; Sign In</button>
    <button class="btn-ghost" onclick="resetForm()">Cancel</button>
    <div id="step2-status" class="status-pill"></div>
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
      showStatus(statusBox, 'Please provide a valid Roblox username.', 'error');
      return;
    }

    startBtn.disabled = true;
    startBtn.innerText = "Querying Roblox...";
    statusBox.style.display = 'none';

    try {
      const response = await fetch('/api/auth/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username })
      });

      const data = await response.json();

      if (!response.ok) {
        showStatus(statusBox, data.error || 'Failed to locate Roblox account.', 'error');
        return;
      }

      currentUserId = data.user_id;
      currentPhrase = data.phrase;

      document.getElementById('target-account-label').innerText = `Target Account: @${data.username} (ID: ${data.user_id})`;
      document.getElementById('phrase-display').innerText = currentPhrase;

      document.getElementById('step-1').style.display = 'none';
      document.getElementById('step-2').style.display = 'block';
    } catch (err) {
      showStatus(statusBox, 'Connection timed out or network error.', 'error');
    } finally {
      startBtn.disabled = false;
      startBtn.innerText = "Generate Verification Token";
    }
  }

  async function checkVerification() {
    const statusBox = document.getElementById('step2-status');
    const verifyBtn = document.getElementById('verify-btn');

    verifyBtn.disabled = true;
    verifyBtn.innerText = "Verifying Roblox Profile...";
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
        showStatus(statusBox, data.message || 'Verification token not found in bio yet.', 'error');
      }
    } catch (err) {
      showStatus(statusBox, 'Failed to connect to verification services.', 'error');
    } finally {
      verifyBtn.disabled = false;
      verifyBtn.innerText = "Verify Bio & Sign In";
    }
  }

  function copyPhrase() {
    navigator.clipboard.writeText(currentPhrase);
    const box = document.getElementById('phrase-display');
    const original = box.innerText;
    box.innerText = "Copied to Clipboard!";
    setTimeout(() => { box.innerText = original; }, 1200);
  }

  function showStatus(element, message, type) {
    element.className = `status-pill ${type}`;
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
.user-profile-strip {
  display: flex;
  justify-content: space-between;
  align-items: center;
  background: var(--panel-subtle);
  border: 1px solid var(--panel-border);
  border-radius: 16px;
  padding: 12px 18px;
  margin-bottom: 24px;
}
.user-info-side {
  display: flex;
  align-items: center;
  gap: 12px;
}
.user-avatar-big {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  border: 2px solid rgba(255, 255, 255, 0.15);
  background: #000;
}
.user-details h3 {
  font-size: 14.5px;
  font-weight: 700;
  color: #fff;
}
.user-details p {
  font-size: 12px;
  color: var(--text-dim);
}

.status-card {
  background: var(--panel-subtle);
  border: 1px solid var(--panel-border);
  border-radius: 18px;
  padding: 24px;
  margin-bottom: 20px;
  text-align: center;
}
</style>

<div class="app-container">
  {% if user %}
    <div class="user-profile-strip">
      <div class="user-info-side">
        <img src="{{ user.avatar_url }}" alt="Avatar" class="user-avatar-big">
        <div class="user-details">
          <h3>@{{ user.name }}</h3>
          <p>ID: {{ user.id }}</p>
        </div>
      </div>
      <a href="/logout?next={{ request.path }}" class="nav-item" style="color: #f87171; border-color: rgba(244, 63, 94, 0.2); background: rgba(244, 63, 94, 0.05);">
        Log Out
      </a>
    </div>

    <h1 class="hero-title">{{ product.name }}</h1>
    <p class="hero-subtitle">Asset Distribution Hub</p>

    {% if is_owned %}
      <div class="status-card" style="border-color: rgba(16, 185, 129, 0.3); background: rgba(16, 185, 129, 0.05);">
        <p style="color: #34d399; font-weight: 700; font-size: 15px; margin-bottom: 6px;">Whitelist Confirmed</p>
        <p style="font-size: 13px; color: var(--text-muted); margin-bottom: 18px;">Your account holds an active Parcel license for this item.</p>
        <button onclick="downloadDirectly()" class="btn-primary">Download {{ product.file_name }}</button>
      </div>
    {% else %}
      <div class="status-card" style="border-color: rgba(244, 63, 94, 0.3); background: rgba(244, 63, 94, 0.05);">
        <p style="color: #fb7185; font-weight: 700; font-size: 15px; margin-bottom: 6px;">No License Detected</p>
        <p style="font-size: 13px; color: var(--text-muted);">Account @{{ user.name }} does not currently hold ownership of this item on Parcel.</p>
      </div>
    {% endif %}

    <a href="/products" class="btn-ghost">View All Products</a>

  {% else %}
    <div id="step-1">
      <h1 class="hero-title">{{ product.name }}</h1>
      <p class="hero-subtitle">Input your Roblox username to verify ownership and receive your file.</p>
      <div class="input-wrapper">
        <label class="input-label" for="username">Roblox Username</label>
        <input type="text" id="username" class="custom-input" placeholder="e.g. builderman" autocomplete="off" />
      </div>
      <button id="start-btn" class="btn-primary" onclick="startVerification()">Begin Verification</button>
      <a href="/products" class="btn-ghost">Browse All Products</a>
      <div id="step1-status" class="status-pill"></div>
    </div>

    <div id="step-2" style="display: none;">
      <h1 class="hero-title">Verify Ownership</h1>
      <p class="hero-subtitle" id="target-account-label">Target Account</p>
      <div class="guide-box">
        <ol>
          <li>Click phrase to copy to clipboard.</li>
          <li>Paste into your Roblox Profile <b>About Me / Bio</b>.</li>
          <li>Save changes and press verify.</li>
        </ol>
      </div>
      <div class="interactive-code" id="phrase-display" title="Click to copy" onclick="copyPhrase()">...</div>
      <button id="verify-btn" class="btn-primary" onclick="checkVerification()">Verify Bio &amp; Download</button>
      <button class="btn-ghost" onclick="resetForm()">Cancel</button>
      <div id="step2-status" class="status-pill"></div>
    </div>

    <div id="step-3" style="display: none;">
      <h1 class="hero-title">Verified!</h1>
      <p class="hero-subtitle">License confirmed. Your asset download has commenced.</p>
      <a href="/products" class="btn-ghost">Go to Products Dashboard</a>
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
        alert(data.error || "Download encountered an error.");
      }
    } catch(err) {
      alert("Error contacting file servers.");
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
    startBtn.innerText = "Checking Parcel Whitelist...";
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
        showStatus(statusBox, data.error || 'Failed to authenticate account.', 'error');
        return;
      }

      currentUserId = data.user_id;
      currentPhrase = data.phrase;

      document.getElementById('target-account-label').innerText = `Target Account: @${data.username} (ID: ${data.user_id})`;
      document.getElementById('phrase-display').innerText = currentPhrase;

      document.getElementById('step-1').style.display = 'none';
      document.getElementById('step-2').style.display = 'block';
    } catch (err) {
      showStatus(statusBox, 'Connection timed out or network error.', 'error');
    } finally {
      startBtn.disabled = false;
      startBtn.innerText = "Begin Verification";
    }
  }

  async function checkVerification() {
    const statusBox = document.getElementById('step2-status');
    const verifyBtn = document.getElementById('verify-btn');

    verifyBtn.disabled = true;
    verifyBtn.innerText = "Inspecting Profile Bio...";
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
        setTimeout(() => { window.location.reload(); }, 1400);
      } else {
        showStatus(statusBox, data.message || 'Token not discovered in profile bio yet.', 'error');
      }
    } catch (err) {
      showStatus(statusBox, 'Connection timed out while checking bio.', 'error');
    } finally {
      verifyBtn.disabled = false;
      verifyBtn.innerText = "Verify Bio & Download";
    }
  }

  function copyPhrase() {
    navigator.clipboard.writeText(currentPhrase);
    const box = document.getElementById('phrase-display');
    const original = box.innerText;
    box.innerText = "Copied!";
    setTimeout(() => { box.innerText = original; }, 1000);
  }

  function showStatus(element, message, type) {
    element.className = `status-pill ${type}`;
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
        title="MGST Retail - Home",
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

# ─── Vercel & Local Execution Entry Point ─────────────────────────
if __name__ == "__main__":
    port = int(os.environ.get("SERVER_PORT", os.environ.get("PORT", 9021)))[span_82](start_span)[span_82](end_span)
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)[span_83](start_span)[span_83](end_span)
