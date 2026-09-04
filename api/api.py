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

    # Fallback to local data.json if available in repository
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
    # Checks repository root and static assets directory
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

<link rel="stylesheet" href="https://fastly.jsdelivr.net/npm/simple-icons-font@v16/font/simple-icons.min.css">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  background: #000000;
  color: #ededed;
  font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding-top: 80px;
  padding-bottom: 40px;
}

.topbar {
  position: fixed;
  top: 0;
  left: 0;
  width: 100%;
  height: 60px;
  background: #000000;
  border-bottom: 1px solid #1a1a1a;
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  padding: 0 20px;
}
.topbar-content {
  width: 100%;
  max-width: 860px;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.brand {
  font-size: 16px;
  font-weight: 700;
  color: #ffffff;
  text-decoration: none;
  letter-spacing: -0.3px;
}
.nav-links {
  display: flex;
  align-items: center;
  gap: 10px;
}
.nav-btn {
  font-size: 13px;
  font-weight: 500;
  color: #a1a1a1;
  text-decoration: none;
  padding: 6px 12px;
  border-radius: 6px;
  border: 1px solid #222222;
  background: #0a0a0a;
  transition: all 0.15s ease;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.nav-btn:hover {
  background: #141414;
  color: #ffffff;
  border-color: #333333;
}
.nav-btn.primary {
  background: #ffffff;
  color: #000000;
  border-color: #ffffff;
  font-weight: 600;
}
.nav-btn.primary:hover {
  background: #e5e5e5;
}

.wrapper {
  width: calc(100% - 32px);
  max-width: 540px;
  background: #0a0a0a;
  border: 1px solid #1a1a1a;
  border-radius: 14px;
  padding: 32px 28px;
  margin-top: 20px;
}

h1.page-title {
  font-size: 24px;
  font-weight: 700;
  text-align: center;
  color: #ffffff;
  margin-bottom: 20px;
  letter-spacing: -0.4px;
}

h2.section-header {
  font-size: 15px;
  font-weight: 600;
  color: #a1a1a1;
  margin-bottom: 12px;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

p.description {
  color: #888888;
  font-size: 14px;
  line-height: 1.5;
  margin-bottom: 24px;
}

.form-group { margin-bottom: 16px; }
label { display: block; margin-bottom: 6px; font-size: 13px; font-weight: 500; color: #a1a1a1; }
input[type="text"] {
  width: 100%;
  padding: 12px 14px;
  background: #000000;
  border: 1px solid #222222;
  border-radius: 8px;
  color: #ffffff;
  font-size: 14px;
  font-family: inherit;
  outline: none;
  transition: border-color 0.15s;
}
input[type="text"]:focus {
  border-color: #555555;
}

button, .btn-action {
  width: 100%;
  padding: 12px;
  background: #ffffff;
  color: #000000;
  border: 1px solid #ffffff;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: opacity 0.15s;
  text-decoration: none;
  display: inline-block;
  text-align: center;
}
button:hover, .btn-action:hover {
  opacity: 0.9;
}
button:disabled {
  background: #1a1a1a;
  border-color: #1a1a1a;
  color: #555555;
  cursor: not-allowed;
  opacity: 1;
}
.btn-secondary {
  background: transparent;
  border: 1px solid #222222;
  color: #888888;
  margin-top: 8px;
}
.btn-secondary:hover {
  background: #141414;
  color: #ffffff;
}

.step { display: none; }
.step.active { display: block; }
.code-box {
  background: #000000;
  border: 1px dashed #333333;
  border-radius: 8px;
  padding: 14px;
  margin: 16px 0;
  text-align: center;
  font-weight: 600;
  color: #ffffff;
  font-family: monospace;
  font-size: 14px;
  user-select: all;
  cursor: pointer;
}
.code-box:hover {
  border-color: #666666;
}
.instructions {
  background: #000000;
  border: 1px solid #1a1a1a;
  border-radius: 8px;
  padding: 14px 16px;
  font-size: 13px;
  color: #888888;
  margin-bottom: 16px;
  line-height: 1.5;
}
.instructions ol { padding-left: 18px; }
.instructions li { margin-bottom: 4px; }

.status-badge {
  margin-top: 14px;
  padding: 10px 14px;
  border-radius: 6px;
  font-size: 13px;
  text-align: center;
  display: none;
}
.status-badge.error {
  display: block;
  background: #1f0a0a;
  color: #f87171;
  border: 1px solid #450a0a;
}
.status-badge.success {
  display: block;
  background: #0a1f0f;
  color: #4ade80;
  border: 1px solid #064e3b;
}

.watermark {
  position: fixed;
  bottom: 16px;
  left: 16px;
  font-size: 11.5px;
  font-weight: 500;
  color: #555555;
  background: rgba(10, 10, 10, 0.85);
  border: 1px solid #1a1a1a;
  padding: 6px 12px;
  border-radius: 6px;
  pointer-events: none;
  z-index: 1000;
  letter-spacing: 0.2px;
  user-select: none;
}
</style>
</head>
<body>
<div class="topbar">
  <div class="topbar-content">
    <a href="/" class="brand">MGST Retail</a>
    <div class="nav-links">
      <a href="/" class="nav-btn">Home</a>
      <a href="/products" class="nav-btn">Products</a>
      <a href="https://discord.gg/NghYfG7TjU" target="_blank" class="nav-btn"><i class="si si-discord" style="color: #5865F2;"></i> Discord</a>
      <a href="mailto:mega@mgst.megamonster8312.win" class="nav-btn"><i class="si si-minutemailer"></i> Email</a>
      {% if session.get('user') %}
        <a href="/products" class="nav-btn primary" style="padding: 4px 10px;">
          <img src="{{ session.get('user').avatar_url }}" style="width: 20px; height: 20px; border-radius: 50%;">
          @{{ session.get('user').name }}
        </a>
      {% else %}
        <a href="/products" class="nav-btn primary">Login</a>
      {% endif %}
    </div>
  </div>
</div>

<div class="watermark">This site is vibecoded</div>
"""

LANDING_HTML = BASE_LAYOUT + """
<style>
.staff-card {
  display: flex;
  align-items: center;
  gap: 12px;
  background: #000000;
  border: 1px solid #1a1a1a;
  border-radius: 8px;
  padding: 10px 14px;
  margin-bottom: 8px;
}
.staff-card img {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  border: 1px solid #222222;
  background: #050505;
}
.staff-meta h4 {
  font-size: 14px;
  font-weight: 600;
  color: #ededed;
}
.staff-meta p {
  font-size: 12px;
  color: #777777;
}
.contact-link {
  color: #ffffff;
  text-decoration: underline;
}
.contact-link:hover {
  color: #cccccc;
}
</style>

<div class="wrapper">
  <h1 class="page-title">MGST Retail</h1>

  <h2 class="section-header">About</h2>
  <p class="description">We provide affordable Retail POS Systems for Roblox.</p>

  <h2 class="section-header">Staff</h2>
  <div class="staff-card">
    <img src="{{ mega_avatar }}" alt="Mega">
    <div class="staff-meta">
      <h4>Mega (Megamonster8312)</h4>
      <p>Owner</p>
    </div>
  </div>
  <div class="staff-card" style="margin-bottom: 16px;">
    <img src="{{ stefan_avatar }}" alt="stefan">
    <div class="staff-meta">
      <h4>stefan (stefan_2562)</h4>
      <p>Co-owner</p>
    </div>
  </div>

  <h2 class="section-header">Contact</h2>
  <p class="description" style="margin-bottom: 24px;">
    Email: <a href="mailto:mega@mgst.megamonster8312.win" class="contact-link">mega@mgst.megamonster8312.win</a><br>
    Discord: <a href="https://discord.gg/NghYfG7TjU" target="_blank" class="contact-link">discord.gg/NghYfG7TjU</a>
  </p>

  <a href="/products" class="btn-action">View Products &rarr;</a>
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
  margin-bottom: 20px;
  padding-bottom: 16px;
  border-bottom: 1px solid #1a1a1a;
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
  border: 1px solid #222222;
  background: #000000;
}
.user-meta h3 {
  font-size: 14px;
  font-weight: 600;
  color: #ededed;
}
.user-meta p {
  font-size: 12px;
  color: #777777;
}
.product-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 12px;
}
.product-card {
  background: #000000;
  border: 1px solid #1a1a1a;
  border-radius: 8px;
  padding: 16px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.product-info h4 {
  font-size: 14.5px;
  font-weight: 600;
  color: #ffffff;
  margin-bottom: 2px;
}
.product-info p {
  font-size: 12px;
  color: #666666;
}
.product-status {
  display: flex;
  align-items: center;
  gap: 10px;
}
.badge {
  padding: 4px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
}
.badge-owned {
  background: #0a1f0f;
  color: #4ade80;
  border: 1px solid #064e3b;
}
.badge-unowned {
  background: #1f0a0a;
  color: #f87171;
  border: 1px solid #450a0a;
}
.btn-download-sm {
  padding: 6px 14px;
  background: #ffffff;
  border: 1px solid #ffffff;
  color: #000000;
  border-radius: 6px;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  font-family: inherit;
}
.btn-download-sm:hover {
  opacity: 0.9;
}
</style>

<div class="wrapper" style="max-width: 600px;">
  <div class="header-row">
    <div class="user-card">
      <img src="{{ user.avatar_url }}" alt="Roblox Avatar" class="avatar-img">
      <div class="user-meta">
        <h3>@{{ user.name }}</h3>
        <p>ID: {{ user.id }}</p>
      </div>
    </div>
    <div>
      <a href="/logout" class="nav-btn" style="border-color: #450a0a; color: #f87171;">Log Out</a>
    </div>
  </div>

  <h2 class="section-header">Products Dashboard</h2>

  <div class="product-list">
    {% for p in products %}
      <div class="product-card">
        <div class="product-info">
          <h4>{{ p.name }}</h4>
          <p>/files/{{ p.slug }}</p>
        </div>
        <div class="product-status">
          {% if p.owned %}
            <span class="badge badge-owned">Owned</span>
            <button class="btn-download-sm" onclick="downloadProduct('{{ p.slug }}')">Download</button>
          {% else %}
            <span class="badge badge-unowned">Not Owned</span>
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
  <div id="step-1" class="step active">
    <h1 class="page-title">Account Login</h1>
    <p class="description">Enter your Roblox username to verify ownership and access downloads.</p>
    <div class="form-group">
      <label for="username">Roblox Username</label>
      <input type="text" id="username" placeholder="" autocomplete="off" />
    </div>
    <button id="start-btn" onclick="startVerification()">Generate Code</button>
    <a href="/" class="btn-action btn-secondary">Back to Home</a>
    <div id="step1-status" class="status-badge"></div>
  </div>

  <div id="step-2" class="step">
    <h1 class="page-title">Verify Ownership</h1>
    <p class="description" id="target-account-label">Target Account</p>
    <div class="instructions">
      <ol>
        <li>Click code box to copy phrase.</li>
        <li>Paste into Roblox Profile <b>Settings &rarr; About Me</b>.</li>
        <li>Save changes and return here.</li>
      </ol>
    </div>
    <div class="code-box" id="phrase-display" title="Click to copy" onclick="copyPhrase()">...</div>
    <button id="verify-btn" onclick="checkVerification()">Verify &amp; Login</button>
    <button class="btn-secondary" onclick="resetForm()">Cancel</button>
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
      showStatus(statusBox, 'Please enter a Roblox username.', 'error');
      return;
    }

    startBtn.disabled = true;
    startBtn.innerText = "Finding Account...";
    statusBox.style.display = 'none';

    try {
      const response = await fetch('/api/auth/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username })
      });

      const data = await response.json();

      if (!response.ok) {
        showStatus(statusBox, data.error || 'Failed to find account.', 'error');
        return;
      }

      currentUserId = data.user_id;
      currentPhrase = data.phrase;

      document.getElementById('target-account-label').innerText = `Target Account: @${data.username} (ID: ${data.user_id})`;
      document.getElementById('phrase-display').innerText = currentPhrase;

      switchStep(2);
    } catch (err) {
      showStatus(statusBox, 'Connection timed out or server unavailable.', 'error');
    } finally {
      startBtn.disabled = false;
      startBtn.innerText = "Generate Code";
    }
  }

  async function checkVerification() {
    const statusBox = document.getElementById('step2-status');
    const verifyBtn = document.getElementById('verify-btn');

    verifyBtn.disabled = true;
    verifyBtn.innerText = "Checking Bio...";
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
        showStatus(statusBox, data.message || 'Code not found in bio. Please retry.', 'error');
      }
    } catch (err) {
      showStatus(statusBox, 'Connection error while checking bio.', 'error');
    } finally {
      verifyBtn.disabled = false;
      verifyBtn.innerText = "Verify & Login";
    }
  }

  function copyPhrase() {
    navigator.clipboard.writeText(currentPhrase);
    const box = document.getElementById('phrase-display');
    const original = box.innerText;
    box.innerText = "Copied!";
    setTimeout(() => { box.innerText = original; }, 1000);
  }

  function switchStep(stepNumber) {
    document.querySelectorAll('.step').forEach(el => el.classList.remove('active'));
    document.getElementById(`step-${stepNumber}`).classList.add('active');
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
    switchStep(1);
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
  border-bottom: 1px solid #1a1a1a;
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
  border: 1px solid #222222;
  background: #000000;
}
.user-meta h3 {
  font-size: 14px;
  font-weight: 600;
  color: #ededed;
}
.user-meta p {
  font-size: 12px;
  color: #777777;
}
.panel-box {
  background: #000000;
  border: 1px solid #1a1a1a;
  border-radius: 8px;
  padding: 20px;
  margin-bottom: 16px;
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
          <p>ID: {{ user.id }}</p>
        </div>
      </div>
      <div>
        <a href="/logout?next={{ request.path }}" class="nav-btn" style="border-color: #450a0a; color: #f87171;">Log Out</a>
      </div>
    </div>

    <h1 class="page-title">{{ product.name }}</h1>

    {% if is_owned %}
      <div class="panel-box">
        <p style="color: #4ade80; font-weight: 600; font-size: 14px; margin-bottom: 6px;">Whitelist Verified</p>
        <p style="font-size: 13px; color: #777777; margin-bottom: 16px;">You own this product on Parcel.</p>
        <button onclick="downloadDirectly()" class="btn-action">Download {{ product.file_name }}</button>
      </div>
    {% else %}
      <div class="panel-box">
        <p style="color: #f87171; font-weight: 600; font-size: 14px; margin-bottom: 6px;">Not Owned</p>
        <p style="font-size: 13px; color: #777777;">Account @{{ user.name }} does not own this item.</p>
      </div>
    {% endif %}

    <a href="/products" class="btn-action btn-secondary">All Products</a>

  {% else %}
    <div id="step-1" class="step active">
      <h1 class="page-title">{{ product.name }}</h1>
      <p class="description">Enter your Roblox username to verify ownership.</p>
      <div class="form-group">
        <label for="username">Roblox Username</label>
        <input type="text" id="username" placeholder="" autocomplete="off" />
      </div>
      <button id="start-btn" onclick="startVerification()">Generate Code</button>
      <a href="/products" class="btn-action btn-secondary">All Products</a>
      <div id="step1-status" class="status-badge"></div>
    </div>

    <div id="step-2" class="step">
      <h1 class="page-title">Verify Ownership</h1>
      <p class="description" id="target-account-label">Target Account</p>
      <div class="instructions">
        <ol>
          <li>Click code box to copy phrase.</li>
          <li>Paste into Roblox Profile <b>Settings &rarr; About Me</b>.</li>
          <li>Save changes and return here.</li>
        </ol>
      </div>
      <div class="code-box" id="phrase-display" title="Click to copy" onclick="copyPhrase()">...</div>
      <button id="verify-btn" onclick="checkVerification()">Verify Bio</button>
      <button class="btn-secondary" onclick="resetForm()">Cancel</button>
      <div id="step2-status" class="status-badge"></div>
    </div>

    <div id="step-3" class="step">
      <h1 class="page-title">Verified</h1>
      <p class="description">Ownership confirmed. Download starting...</p>
      <a href="/products" class="btn-action btn-secondary">Go to Products Dashboard</a>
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
    startBtn.innerText = "Checking Whitelist...";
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

      document.getElementById('target-account-label').innerText = `Target Account: @${data.username} (ID: ${data.user_id})`;
      document.getElementById('phrase-display').innerText = currentPhrase;

      switchStep(2);
    } catch (err) {
      showStatus(statusBox, 'Connection timed out or server unavailable.', 'error');
    } finally {
      startBtn.disabled = false;
      startBtn.innerText = "Generate Code";
    }
  }

  async function checkVerification() {
    const statusBox = document.getElementById('step2-status');
    const verifyBtn = document.getElementById('verify-btn');

    verifyBtn.disabled = true;
    verifyBtn.innerText = "Checking Bio...";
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
        switchStep(3);
        triggerBlobDownload(data.file_data, data.filename || expectedFileName);
        setTimeout(() => { window.location.reload(); }, 1200);
      } else {
        showStatus(statusBox, data.message || 'Code not found in bio. Please retry.', 'error');
      }
    } catch (err) {
      showStatus(statusBox, 'Connection timed out while checking bio.', 'error');
    } finally {
      verifyBtn.disabled = false;
      verifyBtn.innerText = "Verify Bio";
    }
  }

  function copyPhrase() {
    navigator.clipboard.writeText(currentPhrase);
    const box = document.getElementById('phrase-display');
    const original = box.innerText;
    box.innerText = "Copied!";
    setTimeout(() => { box.innerText = original; }, 1000);
  }

  function switchStep(stepNumber) {
    document.querySelectorAll('.step').forEach(el => el.classList.remove('active'));
    document.getElementById(`step-${stepNumber}`).classList.add('active');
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
    switchStep(1);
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
