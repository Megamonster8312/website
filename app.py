from flask import Flask, request, session, redirect, url_for, render_template_string, jsonify, flash
from functools import wraps
import os
import hashlib
from datetime import datetime
import uuid

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

# ============== MOCK DATA (Replace with your Supabase calls) ==============
DEFAULT_PROFILE_PIC = "https://api.dicebear.com/7.x/avataaars/svg?seed=default"
DEFAULT_GAME_THUMB = "https://via.placeholder.com/400x225/1a1a2e/6366f1?text=Game"

# In-memory storage (replace with Supabase)
USERS = {
    "admin": {"password": hashlib.sha256("admin123".encode()).hexdigest(), "role": "admin", "avatar": DEFAULT_PROFILE_PIC, "bio": "Site administrator", "joined": "2024-01-01"},
    "demo": {"password": hashlib.sha256("demo123".encode()).hexdigest(), "role": "user", "avatar": DEFAULT_PROFILE_PIC, "bio": "Just a demo user", "joined": "2024-06-15"}
}

GAMES = [
    {"id": "1", "title": "Space Shooter", "description": "Blast aliens in space!", "thumb": "https://via.placeholder.com/400x225/6366f1/fff?text=Space+Shooter", "plays": 1250, "likes": 89, "author": "admin", "url": "https://example.com/game1", "category": "Action", "created": "2024-09-01"},
    {"id": "2", "title": "Puzzle Master", "description": "Solve mind-bending puzzles", "thumb": "https://via.placeholder.com/400x225/a855f7/fff?text=Puzzle+Master", "plays": 890, "likes": 67, "author": "demo", "url": "https://example.com/game2", "category": "Puzzle", "created": "2024-09-10"},
    {"id": "3", "title": "Racing Pro", "description": "High-speed racing action", "thumb": "https://via.placeholder.com/400x225/ec4899/fff?text=Racing+Pro", "plays": 2100, "likes": 145, "author": "admin", "url": "https://example.com/game3", "category": "Racing", "created": "2024-09-15"},
    {"id": "4", "title": "Adventure Quest", "description": "Epic adventure awaits", "thumb": "https://via.placeholder.com/400x225/10b981/fff?text=Adventure", "plays": 750, "likes": 52, "author": "demo", "url": "https://example.com/game4", "category": "Adventure", "created": "2024-09-20"},
]

PASTES = [
    {"id": "1", "title": "Python Tips", "content": "def hello():\n    print('Hello World')", "author": "admin", "language": "python", "created": "2024-09-25", "views": 145},
    {"id": "2", "title": "CSS Tricks", "content": ".gradient {\n  background: linear-gradient(135deg, #6366f1, #a855f7);\n}", "author": "demo", "language": "css", "created": "2024-09-26", "views": 87},
]

MESSAGES = [
    {"id": "1", "user": "admin", "content": "Welcome to GameHub chat! 👋", "timestamp": "2024-09-30 10:00", "avatar": DEFAULT_PROFILE_PIC},
    {"id": "2", "user": "demo", "content": "Hey everyone, this UI looks amazing!", "timestamp": "2024-09-30 10:05", "avatar": DEFAULT_PROFILE_PIC},
]

APPLICATIONS = []

# ============== DECORATORS ==============
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get("role") != "admin":
            return redirect(url_for("home"))
        return f(*args, **kwargs)
    return decorated

# ============== BASE TEMPLATE ==============
BASE_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{ title or 'GameHub' }} - GameHub</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; font-family: 'Inter', sans-serif; }

        :root {
            --bg-primary: #0a0a0f;
            --bg-secondary: #13131a;
            --bg-card: rgba(25, 25, 35, 0.7);
            --bg-card-hover: rgba(35, 35, 45, 0.8);
            --accent: #6366f1;
            --accent-hover: #818cf8;
            --accent-glow: rgba(99, 102, 241, 0.4);
            --purple: #a855f7;
            --pink: #ec4899;
            --text-primary: #f8fafc;
            --text-secondary: #94a3b8;
            --text-muted: #64748b;
            --border: rgba(255, 255, 255, 0.08);
            --border-hover: rgba(255, 255, 255, 0.15);
            --success: #10b981;
            --danger: #ef4444;
            --warning: #f59e0b;
        }

        body {
            background: var(--bg-primary);
            color: var(--text-primary);
            min-height: 100vh;
            overflow-x: hidden;
            line-height: 1.6;
        }

        body::before {
            content: '';
            position: fixed;
            inset: 0;
            background: 
                radial-gradient(circle at 20% 30%, rgba(99, 102, 241, 0.15) 0%, transparent 50%),
                radial-gradient(circle at 80% 70%, rgba(168, 85, 247, 0.15) 0%, transparent 50%),
                radial-gradient(circle at 50% 50%, rgba(236, 72, 153, 0.08) 0%, transparent 50%);
            z-index: -1;
            animation: bgShift 20s ease-in-out infinite;
        }

        @keyframes bgShift {
            0%, 100% { transform: scale(1) rotate(0deg); }
            50% { transform: scale(1.1) rotate(2deg); }
        }

        ::-webkit-scrollbar { width: 8px; height: 8px; }
        ::-webkit-scrollbar-track { background: var(--bg-secondary); }
        ::-webkit-scrollbar-thumb { background: var(--accent); border-radius: 4px; }
        ::-webkit-scrollbar-thumb:hover { background: var(--accent-hover); }

        /* NAVBAR */
        .navbar {
            position: sticky;
            top: 0;
            z-index: 100;
            background: rgba(10, 10, 15, 0.85);
            backdrop-filter: blur(20px);
            -webkit-backdrop-filter: blur(20px);
            border-bottom: 1px solid var(--border);
            padding: 1rem 2rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }

        .logo {
            font-size: 1.5rem;
            font-weight: 800;
            background: linear-gradient(135deg, var(--accent), var(--purple));
            -webkit-background-clip: text;
            background-clip: text;
            -webkit-text-fill-color: transparent;
            text-decoration: none;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }

        .logo i {
            -webkit-text-fill-color: var(--accent);
        }

        .nav-links {
            display: flex;
            gap: 1.5rem;
            align-items: center;
        }

        .nav-links a {
            color: var(--text-secondary);
            text-decoration: none;
            font-weight: 500;
            transition: color 0.2s;
            display: flex;
            align-items: center;
            gap: 0.5rem;
            padding: 0.5rem 0.75rem;
            border-radius: 0.5rem;
        }

        .nav-links a:hover {
            color: var(--text-primary);
            background: rgba(255,255,255,0.05);
        }

        .nav-links a.active {
            color: var(--accent);
            background: rgba(99, 102, 241, 0.1);
        }

        /* BUTTONS */
        .btn {
            padding: 0.7rem 1.4rem;
            border-radius: 0.6rem;
            border: none;
            cursor: pointer;
            font-weight: 600;
            font-size: 0.95rem;
            transition: all 0.2s;
            text-decoration: none;
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            justify-content: center;
        }

        .btn-primary {
            background: linear-gradient(135deg, var(--accent), var(--purple));
            color: white;
            box-shadow: 0 4px 20px var(--accent-glow);
        }

        .btn-primary:hover {
            transform: translateY(-2px);
            box-shadow: 0 6px 30px var(--accent-glow);
        }

        .btn-secondary {
            background: var(--bg-card);
            color: var(--text-primary);
            border: 1px solid var(--border);
        }

        .btn-secondary:hover {
            background: var(--bg-card-hover);
            border-color: var(--border-hover);
        }

        .btn-danger {
            background: var(--danger);
            color: white;
        }

        .btn-danger:hover {
            background: #dc2626;
            transform: translateY(-2px);
        }

        .btn-sm {
            padding: 0.4rem 0.8rem;
            font-size: 0.85rem;
        }

        /* CONTAINER */
        .container {
            max-width: 1400px;
            margin: 0 auto;
            padding: 2rem;
        }

        /* HERO */
        .hero {
            text-align: center;
            padding: 5rem 0 3rem;
        }

        .hero h1 {
            font-size: 4rem;
            font-weight: 900;
            margin-bottom: 1rem;
            background: linear-gradient(135deg, #fff 30%, #94a3b8);
            -webkit-background-clip: text;
            background-clip: text;
            -webkit-text-fill-color: transparent;
            line-height: 1.1;
        }

        .hero p {
            color: var(--text-secondary);
            font-size: 1.25rem;
            max-width: 600px;
            margin: 0 auto 2rem;
        }

        .hero-buttons {
            display: flex;
            gap: 1rem;
            justify-content: center;
            flex-wrap: wrap;
        }

        /* SECTIONS */
        .section-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin: 3rem 0 1.5rem;
        }

        .section-header h2 {
            font-size: 1.8rem;
            font-weight: 800;
        }

        /* GAME GRID */
        .game-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
            gap: 1.5rem;
        }

        .game-card {
            background: var(--bg-card);
            backdrop-filter: blur(10px);
            border: 1px solid var(--border);
            border-radius: 1rem;
            overflow: hidden;
            transition: all 0.3s;
            text-decoration: none;
            color: inherit;
            display: block;
        }

        .game-card:hover {
            transform: translateY(-5px);
            border-color: var(--accent);
            box-shadow: 0 10px 40px rgba(99, 102, 241, 0.2);
        }

        .game-thumb {
            width: 100%;
            height: 180px;
            object-fit: cover;
            background: var(--bg-secondary);
        }

        .game-info { padding: 1.2rem; }

        .game-title {
            font-weight: 700;
            margin-bottom: 0.5rem;
            font-size: 1.1rem;
        }

        .game-desc {
            color: var(--text-secondary);
            font-size: 0.85rem;
            margin-bottom: 1rem;
            display: -webkit-box;
            -webkit-line-clamp: 2;
            -webkit-box-orient: vertical;
            overflow: hidden;
        }

        .game-meta {
            display: flex;
            justify-content: space-between;
            color: var(--text-secondary);
            font-size: 0.85rem;
        }

        .game-meta span {
            display: flex;
            align-items: center;
            gap: 0.3rem;
        }

        .badge {
            display: inline-block;
            padding: 0.2rem 0.6rem;
            background: rgba(99, 102, 241, 0.15);
            color: var(--accent);
            border-radius: 0.4rem;
            font-size: 0.75rem;
            font-weight: 600;
            margin-bottom: 0.5rem;
        }

        /* FORMS */
        .form-card {
            max-width: 450px;
            margin: 4rem auto;
            background: var(--bg-card);
            backdrop-filter: blur(20px);
            border: 1px solid var(--border);
            border-radius: 1.2rem;
            padding: 2.5rem;
        }

        .form-card.wide {
            max-width: 700px;
        }

        .form-card h2 {
            text-align: center;
            margin-bottom: 0.5rem;
            font-size: 2rem;
            font-weight: 800;
        }

        .form-card .subtitle {
            text-align: center;
            color: var(--text-secondary);
            margin-bottom: 2rem;
        }

        .form-group { margin-bottom: 1.2rem; }

        .form-group label {
            display: block;
            margin-bottom: 0.5rem;
            color: var(--text-secondary);
            font-size: 0.9rem;
            font-weight: 500;
        }

        .form-group input,
        .form-group textarea,
        .form-group select {
            width: 100%;
            padding: 0.85rem 1rem;
            background: rgba(0,0,0,0.3);
            border: 1px solid var(--border);
            border-radius: 0.6rem;
            color: var(--text-primary);
            font-size: 1rem;
            transition: all 0.2s;
            font-family: inherit;
        }

        .form-group input:focus,
        .form-group textarea:focus,
        .form-group select:focus {
            outline: none;
            border-color: var(--accent);
            box-shadow: 0 0 0 3px var(--accent-glow);
        }

        .form-group textarea {
            min-height: 120px;
            resize: vertical;
            font-family: 'Monaco', 'Courier New', monospace;
        }

        /* AVATAR */
        .avatar {
            width: 36px;
            height: 36px;
            border-radius: 50%;
            border: 2px solid var(--accent);
            object-fit: cover;
        }

        .avatar-lg {
            width: 100px;
            height: 100px;
            border-radius: 50%;
            border: 3px solid var(--accent);
            object-fit: cover;
        }

        /* ALERTS */
        .alert {
            padding: 1rem 1.2rem;
            border-radius: 0.6rem;
            margin-bottom: 1rem;
            display: flex;
            align-items: center;
            gap: 0.75rem;
        }

        .alert-success { background: rgba(16, 185, 129, 0.15); color: var(--success); border: 1px solid rgba(16, 185, 129, 0.3); }
        .alert-danger { background: rgba(239, 68, 68, 0.15); color: var(--danger); border: 1px solid rgba(239, 68, 68, 0.3); }
        .alert-info { background: rgba(99, 102, 241, 0.15); color: var(--accent); border: 1px solid rgba(99, 102, 241, 0.3); }

        /* CHAT */
        .chat-container {
            max-width: 900px;
            margin: 2rem auto;
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 1rem;
            overflow: hidden;
            display: flex;
            flex-direction: column;
            height: 70vh;
        }

        .chat-header {
            padding: 1.5rem;
            border-bottom: 1px solid var(--border);
            background: rgba(0,0,0,0.2);
        }

        .chat-messages {
            flex: 1;
            overflow-y: auto;
            padding: 1.5rem;
            display: flex;
            flex-direction: column;
            gap: 1rem;
        }

        .message {
            display: flex;
            gap: 0.75rem;
            animation: slideIn 0.3s;
        }

        @keyframes slideIn {
            from { opacity: 0; transform: translateY(10px); }
            to { opacity: 1; transform: translateY(0); }
        }

        .message-content {
            background: rgba(0,0,0,0.3);
            padding: 0.75rem 1rem;
            border-radius: 0.8rem;
            max-width: 70%;
        }

        .message-header {
            display: flex;
            gap: 0.5rem;
            align-items: center;
            margin-bottom: 0.3rem;
            font-size: 0.85rem;
        }

        .message-user {
            font-weight: 600;
            color: var(--accent);
        }

        .message-time {
            color: var(--text-muted);
            font-size: 0.75rem;
        }

        .chat-input {
            padding: 1rem;
            border-top: 1px solid var(--border);
            display: flex;
            gap: 0.75rem;
        }

        .chat-input input {
            flex: 1;
            padding: 0.75rem 1rem;
            background: rgba(0,0,0,0.3);
            border: 1px solid var(--border);
            border-radius: 0.6rem;
            color: var(--text-primary);
            font-size: 1rem;
        }

        .chat-input input:focus {
            outline: none;
            border-color: var(--accent);
        }

        /* PASTE */
        .paste-card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 0.8rem;
            padding: 1.5rem;
            margin-bottom: 1rem;
            transition: all 0.2s;
            text-decoration: none;
            color: inherit;
            display: block;
        }

        .paste-card:hover {
            border-color: var(--accent);
            transform: translateX(5px);
        }

        .paste-header {
            display: flex;
            justify-content: space-between;
            align-items: start;
            margin-bottom: 0.75rem;
        }

        .paste-title {
            font-size: 1.2rem;
            font-weight: 700;
        }

        .paste-meta {
            color: var(--text-secondary);
            font-size: 0.85rem;
            display: flex;
            gap: 1rem;
        }

        .code-block {
            background: #0d1117;
            border: 1px solid var(--border);
            border-radius: 0.6rem;
            padding: 1rem;
            font-family: 'Monaco', 'Courier New', monospace;
            font-size: 0.9rem;
            overflow-x: auto;
            white-space: pre;
            color: #c9d1d9;
        }

        /* PROFILE */
        .profile-header {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 1rem;
            padding: 2rem;
            display: flex;
            gap: 2rem;
            align-items: center;
            margin-bottom: 2rem;
        }

        .profile-info h1 {
            font-size: 2rem;
            margin-bottom: 0.5rem;
        }

        .profile-info p {
            color: var(--text-secondary);
        }

        .role-badge {
            display: inline-block;
            padding: 0.3rem 0.8rem;
            background: linear-gradient(135deg, var(--accent), var(--purple));
            color: white;
            border-radius: 0.4rem;
            font-size: 0.75rem;
            font-weight: 700;
            text-transform: uppercase;
            margin-top: 0.5rem;
        }

        /* TABLE */
        .table-card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 1rem;
            overflow: hidden;
        }

        table {
            width: 100%;
            border-collapse: collapse;
        }

        table th {
            background: rgba(0,0,0,0.3);
            padding: 1rem;
            text-align: left;
            font-weight: 600;
            color: var(--text-secondary);
            font-size: 0.85rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }

        table td {
            padding: 1rem;
            border-top: 1px solid var(--border);
        }

        table tr:hover td { background: rgba(255,255,255,0.02); }

        /* STATS */
        .stats-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 1rem;
            margin-bottom: 2rem;
        }

        .stat-card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 1rem;
            padding: 1.5rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }

        .stat-info .label {
            color: var(--text-secondary);
            font-size: 0.85rem;
            margin-bottom: 0.3rem;
        }

        .stat-info .value {
            font-size: 2rem;
            font-weight: 800;
        }

        .stat-icon {
            width: 50px;
            height: 50px;
            background: rgba(99, 102, 241, 0.15);
            color: var(--accent);
            border-radius: 0.8rem;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 1.5rem;
        }

        /* MOBILE */
        .mobile-toggle { display: none; }

        @media (max-width: 768px) {
            .hero h1 { font-size: 2.5rem; }
            .hero p { font-size: 1rem; }
            .navbar { padding: 1rem; }
            .container { padding: 1rem; }
            .nav-links { gap: 0.5rem; }
            .nav-links a span { display: none; }
            .game-grid { grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); }
            .profile-header { flex-direction: column; text-align: center; }
            table th:nth-child(n+3), table td:nth-child(n+3) { display: none; }
        }

        /* FOOTER */
        .footer {
            text-align: center;
            padding: 3rem 1rem;
            color: var(--text-muted);
            border-top: 1px solid var(--border);
            margin-top: 4rem;
        }

        .footer a { color: var(--accent); text-decoration: none; }

        /* EMPTY STATE */
        .empty-state {
            text-align: center;
            padding: 4rem 2rem;
            color: var(--text-secondary);
        }

        .empty-state i {
            font-size: 4rem;
            margin-bottom: 1rem;
            color: var(--text-muted);
        }
    </style>
</head>
<body>
    <nav class="navbar">
        <a href="/" class="logo"><i class="fas fa-gamepad"></i> GameHub</a>
        <div class="nav-links">
            <a href="/" class="{% if active == 'home' %}active{% endif %}"><i class="fas fa-home"></i><span>Home</span></a>
            <a href="/games" class="{% if active == 'games' %}active{% endif %}"><i class="fas fa-dice"></i><span>Games</span></a>
            <a href="/pastes" class="{% if active == 'pastes' %}active{% endif %}"><i class="fas fa-paste"></i><span>Pastes</span></a>
            <a href="/chat" class="{% if active == 'chat' %}active{% endif %}"><i class="fas fa-comments"></i><span>Chat</span></a>
            {% if session.role == 'admin' %}
                <a href="/admin" class="{% if active == 'admin' %}active{% endif %}"><i class="fas fa-shield-halved"></i><span>Admin</span></a>
            {% endif %}
            {% if session.username %}
                <a href="/profile/{{ session.username }}"><img src="{{ session.avatar or default_pic }}" class="avatar" alt="{{ session.username }}"></a>
                <a href="/logout" class="btn btn-secondary btn-sm"><i class="fas fa-sign-out-alt"></i><span>Logout</span></a>
            {% else %}
                <a href="/login" class="btn btn-primary btn-sm">Sign In</a>
            {% endif %}
        </div>
    </nav>
    
    <main class="container">
        {% with messages = get_flashed_messages(with_categories=true) %}
            {% if messages %}
                {% for category, message in messages %}
                    <div class="alert alert-{{ category }}">
                        <i class="fas fa-{% if category == 'success' %}check-circle{% elif category == 'danger' %}exclamation-circle{% else %}info-circle{% endif %}"></i>
                        {{ message }}
                    </div>
                {% endfor %}
            {% endif %}
        {% endwith %}
        {{ content | safe }}
    </main>

    <footer class="footer">
        <p>&copy; 2024 GameHub. Built with <i class="fas fa-heart" style="color:var(--danger)"></i> by the community.</p>
    </footer>
</body>
</html>
"""

def render(content_template, **kwargs):
    content = render_template_string(content_template, **kwargs, session=session, default_pic=DEFAULT_PROFILE_PIC, default_thumb=DEFAULT_GAME_THUMB)
    return render_template_string(BASE_TEMPLATE, content=content, session=session, default_pic=DEFAULT_PROFILE_PIC, **kwargs)

# ============== TEMPLATES ==============
HOME_TEMPLATE = """
<div class="hero">
    <h1>Play. Create. Share.</h1>
    <p>Discover amazing games, share code snippets, and connect with creators worldwide.</p>
    <div class="hero-buttons">
        <a href="/games" class="btn btn-primary"><i class="fas fa-play"></i> Browse Games</a>
        {% if not session.username %}
        <a href="/apply" class="btn btn-secondary"><i class="fas fa-user-plus"></i> Join Now</a>
        {% else %}
        <a href="/create-game" class="btn btn-secondary"><i class="fas fa-plus"></i> Create Game</a>
        {% endif %}
    </div>
</div>

<div class="stats-grid">
    <div class="stat-card">
        <div class="stat-info">
            <div class="label">Total Games</div>
            <div class="value">{{ games|length }}</div>
        </div>
        <div class="stat-icon"><i class="fas fa-gamepad"></i></div>
    </div>
    <div class="stat-card">
        <div class="stat-info">
            <div class="label">Total Plays</div>
            <div class="value">{{ total_plays }}</div>
        </div>
        <div class="stat-icon"><i class="fas fa-play"></i></div>
    </div>
    <div class="stat-card">
        <div class="stat-info">
            <div class="label">Members</div>
            <div class="value">{{ user_count }}</div>
        </div>
        <div class="stat-icon"><i class="fas fa-users"></i></div>
    </div>
    <div class="stat-card">
        <div class="stat-info">
            <div class="label">Pastes</div>
            <div class="value">{{ paste_count }}</div>
        </div>
        <div class="stat-icon"><i class="fas fa-code"></i></div>
    </div>
</div>

<div class="section-header">
    <h2>🔥 Trending Games</h2>
    <a href="/games" class="btn btn-secondary btn-sm">View All <i class="fas fa-arrow-right"></i></a>
</div>

<div class="game-grid">
    {% for game in games %}
    <a href="/game/{{ game.id }}" class="game-card">
        <img src="{{ game.thumb }}" class="game-thumb" alt="{{ game.title }}">
        <div class="game-info">
            <span class="badge">{{ game.category }}</span>
            <div class="game-title">{{ game.title }}</div>
            <div class="game-desc">{{ game.description }}</div>
            <div class="game-meta">
                <span><i class="fas fa-play"></i> {{ game.plays }}</span>
                <span><i class="fas fa-heart"></i> {{ game.likes }}</span>
                <span><i class="fas fa-user"></i> {{ game.author }}</span>
            </div>
        </div>
    </a>
    {% endfor %}
</div>
"""

GAMES_TEMPLATE = """
<div class="section-header">
    <h2><i class="fas fa-dice"></i> All Games</h2>
    {% if session.username %}
    <a href="/create-game" class="btn btn-primary"><i class="fas fa-plus"></i> Create Game</a>
    {% endif %}
</div>

<div class="game-grid">
    {% for game in games %}
    <a href="/game/{{ game.id }}" class="game-card">
        <img src="{{ game.thumb }}" class="game-thumb" alt="{{ game.title }}">
        <div class="game-info">
            <span class="badge">{{ game.category }}</span>
            <div class="game-title">{{ game.title }}</div>
            <div class="game-desc">{{ game.description }}</div>
            <div class="game-meta">
                <span><i class="fas fa-play"></i> {{ game.plays }}</span>
                <span><i class="fas fa-heart"></i> {{ game.likes }}</span>
            </div>
        </div>
    </a>
    {% else %}
    <div class="empty-state">
        <i class="fas fa-gamepad"></i>
        <h3>No games yet</h3>
        <p>Be the first to create one!</p>
    </div>
    {% endfor %}
</div>
"""

GAME_DETAIL_TEMPLATE = """
<div style="background:var(--bg-card);border:1px solid var(--border);border-radius:1rem;overflow:hidden;">
    <img src="{{ game.thumb }}" style="width:100%;max-height:400px;object-fit:cover;">
    <div style="padding:2rem;">
        <span class="badge">{{ game.category }}</span>
        <h1 style="font-size:2.5rem;margin:0.5rem 0;">{{ game.title }}</h1>
        <div style="display:flex;gap:1.5rem;color:var(--text-secondary);margin-bottom:1.5rem;">
            <span><i class="fas fa-user"></i> {{ game.author }}</span>
            <span><i class="fas fa-play"></i> {{ game.plays }} plays</span>
            <span><i class="fas fa-heart"></i> {{ game.likes }} likes</span>
            <span><i class="fas fa-calendar"></i> {{ game.created }}</span>
        </div>
        <p style="color:var(--text-secondary);font-size:1.1rem;margin-bottom:2rem;">{{ game.description }}</p>
        <div style="display:flex;gap:1rem;">
            <a href="{{ game.url }}" target="_blank" class="btn btn-primary"><i class="fas fa-play"></i> Play Now</a>
            <form method="POST" action="/game/{{ game.id }}/like" style="display:inline;">
                <button type="submit" class="btn btn-secondary"><i class="fas fa-heart"></i> Like</button>
            </form>
            {% if session.username == game.author or session.role == 'admin' %}
            <form method="POST" action="/game/{{ game.id }}/delete" style="display:inline;" onsubmit="return confirm('Delete this game?')">
                <button type="submit" class="btn btn-danger"><i class="fas fa-trash"></i> Delete</button>
            </form>
            {% endif %}
        </div>
    </div>
</div>
"""

CREATE_GAME_TEMPLATE = """
<div class="form-card wide">
    <h2>Create New Game</h2>
    <p class="subtitle">Share your creation with the community</p>
    <form method="POST">
        <div class="form-group">
            <label>Game Title</label>
            <input type="text" name="title" required placeholder="My Awesome Game">
        </div>
        <div class="form-group">
            <label>Description</label>
            <textarea name="description" required placeholder="Describe your game..."></textarea>
        </div>
        <div class="form-group">
            <label>Category</label>
            <select name="category" required>
                <option value="Action">Action</option>
                <option value="Adventure">Adventure</option>
                <option value="Puzzle">Puzzle</option>
                <option value="Racing">Racing</option>
                <option value="RPG">RPG</option>
                <option value="Strategy">Strategy</option>
                <option value="Other">Other</option>
            </select>
        </div>
        <div class="form-group">
            <label>Thumbnail URL</label>
            <input type="url" name="thumb" placeholder="https://...">
        </div>
        <div class="form-group">
            <label>Game URL</label>
            <input type="url" name="url" required placeholder="https://...">
        </div>
        <button type="submit" class="btn btn-primary" style="width:100%"><i class="fas fa-plus"></i> Create Game</button>
    </form>
</div>
"""

PASTES_TEMPLATE = """
<div class="section-header">
    <h2><i class="fas fa-paste"></i> Pastes</h2>
    {% if session.username %}
    <a href="/create-paste" class="btn btn-primary"><i class="fas fa-plus"></i> New Paste</a>
    {% endif %}
</div>

{% for paste in pastes %}
<a href="/paste/{{ paste.id }}" class="paste-card">
    <div class="paste-header">
        <div>
            <div class="paste-title">{{ paste.title }}</div>
            <div class="paste-meta">
                <span><i class="fas fa-user"></i> {{ paste.author }}</span>
                <span><i class="fas fa-code"></i> {{ paste.language }}</span>
                <span><i class="fas fa-eye"></i> {{ paste.views }}</span>
                <span><i class="fas fa-calendar"></i> {{ paste.created }}</span>
            </div>
        </div>
    </div>
</a>
{% else %}
<div class="empty-state">
    <i class="fas fa-paste"></i>
    <h3>No pastes yet</h3>
    <p>Share your first code snippet!</p>
</div>
{% endfor %}
"""

PASTE_DETAIL_TEMPLATE = """
<div style="background:var(--bg-card);border:1px solid var(--border);border-radius:1rem;padding:2rem;">
    <div style="display:flex;justify-content:space-between;align-items:start;margin-bottom:1.5rem;">
        <div>
            <h1 style="font-size:2rem;margin-bottom:0.5rem;">{{ paste.title }}</h1>
            <div style="color:var(--text-secondary);display:flex;gap:1rem;">
                <span><i class="fas fa-user"></i> {{ paste.author }}</span>
                <span><i class="fas fa-code"></i> {{ paste.language }}</span>
                <span><i class="fas fa-eye"></i> {{ paste.views }}</span>
            </div>
        </div>
        {% if session.username == paste.author or session.role == 'admin' %}
        <form method="POST" action="/paste/{{ paste.id }}/delete" onsubmit="return confirm('Delete?')">
            <button type="submit" class="btn btn-danger btn-sm"><i class="fas fa-trash"></i> Delete</button>
        </form>
        {% endif %}
    </div>
    <pre class="code-block">{{ paste.content }}</pre>
</div>
"""

CREATE_PASTE_TEMPLATE = """
<div class="form-card wide">
    <h2>New Paste</h2>
    <p class="subtitle">Share your code with the community</p>
    <form method="POST">
        <div class="form-group">
            <label>Title</label>
            <input type="text" name="title" required placeholder="Untitled Paste">
        </div>
        <div class="form-group">
            <label>Language</label>
            <select name="language">
                <option value="python">Python</option>
                <option value="javascript">JavaScript</option>
                <option value="html">HTML</option>
                <option value="css">CSS</option>
                <option value="java">Java</option>
                <option value="cpp">C++</option>
                <option value="text">Plain Text</option>
            </select>
        </div>
        <div class="form-group">
            <label>Content</label>
            <textarea name="content" required style="min-height:300px;" placeholder="Paste your code here..."></textarea>
        </div>
        <button type="submit" class="btn btn-primary" style="width:100%"><i class="fas fa-save"></i> Save Paste</button>
    </form>
</div>
"""

CHAT_TEMPLATE = """
<div class="chat-container">
    <div class="chat-header">
        <h2><i class="fas fa-comments"></i> Community Chat</h2>
        <p style="color:var(--text-secondary);font-size:0.9rem;">Chat with other members in real time</p>
    </div>
    <div class="chat-messages" id="chatMessages">
        {% for msg in messages %}
        <div class="message">
            <img src="{{ msg.avatar or default_pic }}" class="avatar" alt="{{ msg.user }}">
            <div class="message-content">
                <div class="message-header">
                    <span class="message-user">{{ msg.user }}</span>
                    <span class="message-time">{{ msg.timestamp }}</span>
                </div>
                <div>{{ msg.content }}</div>
            </div>
        </div>
        {% endfor %}
    </div>
    {% if session.username %}
    <form class="chat-input" method="POST" action="/chat/send">
        <input type="text" name="message" placeholder="Type your message..." required autocomplete="off">
        <button type="submit" class="btn btn-primary"><i class="fas fa-paper-plane"></i></button>
    </form>
    {% else %}
    <div class="chat-input">
        <a href="/login" class="btn btn-primary" style="width:100%">Sign in to chat</a>
    </div>
    {% endif %}
</div>
<script>
    const messages = document.getElementById('chatMessages');
    if (messages) messages.scrollTop = messages.scrollHeight;
</script>
"""

LOGIN_TEMPLATE = """
<div class="form-card">
    <h2>Welcome Back</h2>
    <p class="subtitle">Sign in to your account</p>
    <form method="POST">
        <div class="form-group">
            <label>Username</label>
            <input type="text" name="username" required autofocus>
        </div>
        <div class="form-group">
            <label>Password</label>
            <input type="password" name="password" required>
        </div>
        <button type="submit" class="btn btn-primary" style="width:100%"><i class="fas fa-sign-in-alt"></i> Sign In</button>
    </form>
    <p style="text-align:center;margin-top:1.5rem;color:var(--text-secondary)">
        Don't have an account? <a href="/apply" style="color:var(--accent);text-decoration:none;font-weight:600">Apply Now</a>
    </p>
    <div style="margin-top:1.5rem;padding:1rem;background:rgba(99,102,241,0.1);border-radius:0.5rem;font-size:0.85rem;color:var(--text-secondary);">
        <strong>Demo accounts:</strong><br>
        admin / admin123<br>
        demo / demo123
    </div>
</div>
"""

APPLY_TEMPLATE = """
<div class="form-card">
    <h2>Join GameHub</h2>
    <p class="subtitle">Apply for an account</p>
    <form method="POST">
        <div class="form-group">
            <label>Desired Username</label>
            <input type="text" name="username" required>
        </div>
        <div class="form-group">
            <label>Password</label>
            <input type="password" name="password" required>
        </div>
        <div class="form-group">
            <label>Why do you want to join?</label>
            <textarea name="reason" required placeholder="Tell us about yourself..."></textarea>
        </div>
        <button type="submit" class="btn btn-primary" style="width:100%"><i class="fas fa-paper-plane"></i> Submit Application</button>
    </form>
    <p style="text-align:center;margin-top:1.5rem;color:var(--text-secondary)">
        Already have an account? <a href="/login" style="color:var(--accent);text-decoration:none;font-weight:600">Sign in</a>
    </p>
</div>
"""

PROFILE_TEMPLATE = """
<div class="profile-header">
    <img src="{{ user.avatar or default_pic }}" class="avatar-lg" alt="{{ username }}">
    <div class="profile-info">
        <h1>{{ username }}</h1>
        <p>{{ user.bio or 'No bio yet' }}</p>
        <p style="font-size:0.85rem;margin-top:0.5rem;"><i class="fas fa-calendar"></i> Joined {{ user.joined }}</p>
        <span class="role-badge">{{ user.role }}</span>
    </div>
</div>

<div class="section-header">
    <h2>Games by {{ username }}</h2>
</div>
<div class="game-grid">
    {% for game in user_games %}
    <a href="/game/{{ game.id }}" class="game-card">
        <img src="{{ game.thumb }}" class="game-thumb">
        <div class="game-info">
            <span class="badge">{{ game.category }}</span>
            <div class="game-title">{{ game.title }}</div>
            <div class="game-meta">
                <span><i class="fas fa-play"></i> {{ game.plays }}</span>
                <span><i class="fas fa-heart"></i> {{ game.likes }}</span>
            </div>
        </div>
    </a>
    {% else %}
    <div class="empty-state" style="grid-column:1/-1;">
        <i class="fas fa-gamepad"></i>
        <p>No games yet</p>
    </div>
    {% endfor %}
</div>
"""

ADMIN_TEMPLATE = """
<div class="section-header">
    <h2><i class="fas fa-shield-halved"></i> Admin Dashboard</h2>
</div>

<div class="stats-grid">
    <div class="stat-card">
        <div class="stat-info">
            <div class="label">Users</div>
            <div class="value">{{ users|length }}</div>
        </div>
        <div class="stat-icon"><i class="fas fa-users"></i></div>
    </div>
    <div class="stat-card">
        <div class="stat-info">
            <div class="label">Games</div>
            <div class="value">{{ games|length }}</div>
        </div>
        <div class="stat-icon"><i class="fas fa-gamepad"></i></div>
    </div>
    <div class="stat-card">
        <div class="stat-info">
            <div class="label">Applications</div>
            <div class="value">{{ applications|length }}</div>
        </div>
        <div class="stat-icon"><i class="fas fa-inbox"></i></div>
    </div>
    <div class="stat-card">
        <div class="stat-info">
            <div class="label">Pastes</div>
            <div class="value">{{ pastes|length }}</div>
        </div>
        <div class="stat-icon"><i class="fas fa-code"></i></div>
    </div>
</div>

<div class="section-header">
    <h2>Pending Applications</h2>
</div>
<div class="table-card">
    <table>
        <thead>
            <tr><th>Username</th><th>Reason</th><th>Date</th><th>Actions</th></tr>
        </thead>
        <tbody>
            {% for app in applications %}
            <tr>
                <td>{{ app.username }}</td>
                <td>{{ app.reason[:50] }}...</td>
                <td>{{ app.date }}</td>
                <td>
                    <form method="POST" action="/admin/approve/{{ app.id }}" style="display:inline;">
                        <button type="submit" class="btn btn-primary btn-sm"><i class="fas fa-check"></i></button>
                    </form>
                    <form method="POST" action="/admin/reject/{{ app.id }}" style="display:inline;">
                        <button type="submit" class="btn btn-danger btn-sm"><i class="fas fa-times"></i></button>
                    </form>
                </td>
            </tr>
            {% else %}
            <tr><td colspan="4" style="text-align:center;color:var(--text-secondary);">No pending applications</td></tr>
            {% endfor %}
        </tbody>
    </table>
</div>

<div class="section-header">
    <h2>All Users</h2>
</div>
<div class="table-card">
    <table>
        <thead>
            <tr><th>Username</th><th>Role</th><th>Joined</th><th>Actions</th></tr>
        </thead>
        <tbody>
            {% for username, user in users.items() %}
            <tr>
                <td><strong>{{ username }}</strong></td>
                <td><span class="role-badge">{{ user.role }}</span></td>
                <td>{{ user.joined }}</td>
                <td>
                    {% if username != session.username %}
                    <form method="POST" action="/admin/delete-user/{{ username }}" style="display:inline;" onsubmit="return confirm('Delete user?')">
                        <button type="submit" class="btn btn-danger btn-sm"><i class="fas fa-trash"></i></button>
                    </form>
                    {% endif %}
                </td>
            </tr>
            {% endfor %}
        </tbody>
    </table>
</div>
"""

# ============== ROUTES ==============
@app.route("/")
def home():
    sorted_games = sorted(GAMES, key=lambda g: g["plays"], reverse=True)[:8]
    total_plays = sum(g["plays"] for g in GAMES)
    return render(HOME_TEMPLATE, title="Home", active="home", games=sorted_games, total_plays=total_plays, user_count=len(USERS), paste_count=len(PASTES))

@app.route("/games")
def games():
    return render(GAMES_TEMPLATE, title="Games", active="games", games=GAMES)

@app.route("/game/<game_id>")
def game_detail(game_id):
    game = next((g for g in GAMES if g["id"] == game_id), None)
    if not game:
        flash("Game not found", "danger")
        return redirect(url_for("games"))
    game["plays"] += 1
    return render(GAME_DETAIL_TEMPLATE, title=game["title"], active="games", game=game)

@app.route("/game/<game_id>/like", methods=["POST"])
@login_required
def like_game(game_id):
    game = next((g for g in GAMES if g["id"] == game_id), None)
    if game:
        game["likes"] += 1
        flash("Liked!", "success")
    return redirect(url_for("game_detail", game_id=game_id))

@app.route("/game/<game_id>/delete", methods=["POST"])
@login_required
def delete_game(game_id):
    global GAMES
    game = next((g for g in GAMES if g["id"] == game_id), None)
    if game and (game["author"] == session["username"] or session.get("role") == "admin"):
        GAMES = [g for g in GAMES if g["id"] != game_id]
        flash("Game deleted", "success")
    return redirect(url_for("games"))

@app.route("/create-game", methods=["GET", "POST"])
@login_required
def create_game():
    if request.method == "POST":
        new_game = {
            "id": str(uuid.uuid4())[:8],
            "title": request.form["title"],
            "description": request.form["description"],
            "category": request.form["category"],
            "thumb": request.form.get("thumb") or DEFAULT_GAME_THUMB,
            "url": request.form["url"],
            "author": session["username"],
            "plays": 0,
            "likes": 0,
            "created": datetime.now().strftime("%Y-%m-%d")
        }
        GAMES.append(new_game)
        flash("Game created!", "success")
        return redirect(url_for("game_detail", game_id=new_game["id"]))
    return render(CREATE_GAME_TEMPLATE, title="Create Game", active="games")

@app.route("/pastes")
def pastes():
    return render(PASTES_TEMPLATE, title="Pastes", active="pastes", pastes=PASTES)

@app.route("/paste/<paste_id>")
def paste_detail(paste_id):
    paste = next((p for p in PASTES if p["id"] == paste_id), None)
    if not paste:
        flash("Paste not found", "danger")
        return redirect(url_for("pastes"))
    paste["views"] += 1
    return render(PASTE_DETAIL_TEMPLATE, title=paste["title"], active="pastes", paste=paste)

@app.route("/paste/<paste_id>/delete", methods=["POST"])
@login_required
def delete_paste(paste_id):
    global PASTES
    paste = next((p for p in PASTES if p["id"] == paste_id), None)
    if paste and (paste["author"] == session["username"] or session.get("role") == "admin"):
        PASTES = [p for p in PASTES if p["id"] != paste_id]
        flash("Paste deleted", "success")
    return redirect(url_for("pastes"))

@app.route("/create-paste", methods=["GET", "POST"])
@login_required
def create_paste():
    if request.method == "POST":
        new_paste = {
            "id": str(uuid.uuid4())[:8],
            "title": request.form["title"],
            "language": request.form["language"],
            "content": request.form["content"],
            "author": session["username"],
            "views": 0,
            "created": datetime.now().strftime("%Y-%m-%d")
        }
        PASTES.append(new_paste)
        flash("Paste created!", "success")
        return redirect(url_for("paste_detail", paste_id=new_paste["id"]))
    return render(CREATE_PASTE_TEMPLATE, title="New Paste", active="pastes")

@app.route("/chat")
def chat():
    return render(CHAT_TEMPLATE, title="Chat", active="chat", messages=MESSAGES)

@app.route("/chat/send", methods=["POST"])
@login_required
def chat_send():
    msg = {
        "id": str(uuid.uuid4())[:8],
        "user": session["username"],
        "content": request.form["message"],
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "avatar": session.get("avatar", DEFAULT_PROFILE_PIC)
    }
    MESSAGES.append(msg)
    return redirect(url_for("chat"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"]
        password = hashlib.sha256(request.form["password"].encode()).hexdigest()
        user = USERS.get(username)
        if user and user["password"] == password:
            session["username"] = username
            session["role"] = user["role"]
            session["avatar"] = user["avatar"]
            flash(f"Welcome back, {username}!", "success")
            return redirect(url_for("home"))
        flash("Invalid credentials", "danger")
    return render(LOGIN_TEMPLATE, title="Login")

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully", "success")
    return redirect(url_for("home"))

@app.route("/apply", methods=["GET", "POST"])
def apply():
    if request.method == "POST":
        username = request.form["username"]
        if username in USERS or any(a["username"] == username for a in APPLICATIONS):
            flash("Username already taken", "danger")
            return redirect(url_for("apply"))
        APPLICATIONS.append({
            "id": str(uuid.uuid4())[:8],
            "username": username,
            "password": hashlib.sha256(request.form["password"].encode()).hexdigest(),
            "reason": request.form["reason"],
            "date": datetime.now().strftime("%Y-%m-%d")
        })
        flash("Application submitted! Wait for admin approval.", "success")
        return redirect(url_for("login"))
    return render(APPLY_TEMPLATE, title="Apply")

@app.route("/profile/<username>")
def profile(username):
    user = USERS.get(username)
    if not user:
        flash("User not found", "danger")
        return redirect(url_for("home"))
    user_games = [g for g in GAMES if g["author"] == username]
    return render(PROFILE_TEMPLATE, title=username, username=username, user=user, user_games=user_games)

@app.route("/admin")
@admin_required
def admin():
    return render(ADMIN_TEMPLATE, title="Admin", active="admin", users=USERS, games=GAMES, pastes=PASTES, applications=APPLICATIONS)

@app.route("/admin/approve/<app_id>", methods=["POST"])
@admin_required
def approve(app_id):
    global APPLICATIONS
    application = next((a for a in APPLICATIONS if a["id"] == app_id), None)
    if application:
        USERS[application["username"]] = {
            "password": application["password"],
            "role": "user",
            "avatar": DEFAULT_PROFILE_PIC,
            "bio": "",
            "joined": datetime.now().strftime("%Y-%m-%d")
        }
        APPLICATIONS = [a for a in APPLICATIONS if a["id"] != app_id]
        flash(f"Approved {application['username']}", "success")
    return redirect(url_for("admin"))

@app.route("/admin/reject/<app_id>", methods=["POST"])
@admin_required
def reject(app_id):
    global APPLICATIONS
    APPLICATIONS = [a for a in APPLICATIONS if a["id"] != app_id]
    flash("Application rejected", "success")
    return redirect(url_for("admin"))

@app.route("/admin/delete-user/<username>", methods=["POST"])
@admin_required
def delete_user(username):
    if username in USERS and username != session["username"]:
        del USERS[username]
        flash(f"Deleted {username}", "success")
    return redirect(url_for("admin"))

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
