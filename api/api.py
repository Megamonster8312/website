import os
import time
import secrets
import hashlib
from datetime import timedelta
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
from psycopg2.extras import RealDictCursor

### --- CONFIGURATION ---
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "DEVELOPMENT_KEY")

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

### --- DATABASE HELPERS ---
def get_db():
    return psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def get_user(username):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM users WHERE username = %s;", (username,))
        user = cur.fetchone()
        return dict(user) if user else None
    except Exception as e:
        print(f"Database Error: {e}")
        return None
    finally:
        cur.close()
        conn.close()

### --- UI DESIGN (Glassmorphism & Dark) ---
CSS = """
:root {
    --bg: #05070a;
    --glass: rgba(255, 255, 255, 0.03);
    --glass-border: rgba(255, 255, 255, 0.08);
    --accent: #2dd4bf;
    --text: #f1f5f9;
    --text-dim: #94a3b8;
}
body { margin: 0; font-family: 'Inter', sans-serif; background: var(--bg); color: var(--text); display: flex; justify-content: center; align-items: center; min-height: 100vh; }
.glass-card { background: var(--glass); backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); border: 1px solid var(--glass-border); border-radius: 24px; padding: 40px; width: 100%; max-width: 400px; }
h2 { margin-bottom: 24px; font-weight: 600; }
.form-group { margin-bottom: 20px; }
label { display: block; margin-bottom: 8px; color: var(--text-dim); font-size: 14px; }
input { width: 100%; padding: 12px 16px; background: rgba(0, 0, 0, 0.2); border: 1px solid var(--glass-border); border-radius: 12px; color: white; }
.btn { width: 100%; padding: 14px; border: none; border-radius: 12px; background: var(--accent); color: #000; font-weight: 600; cursor: pointer; }
a { color: var(--accent); text-decoration: none; font-size: 14px; }
"""

### --- ROUTES ---

@app.route('/')
def home():
    if 'u' not in session:
        return redirect(url_for('login'))
    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body><div class="glass-card"><h2>Welcome, {{user}}</h2><p>Your account is now active.</p><br><a href="/logout" class="btn" style="display:block; text-align:center;">Logout</a></div></body></html>
    """, css=CSS, user=session['u'])

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    if request.method == 'POST':
        username = request.form.get('u', '').strip()
        password = request.form.get('p', '').strip()

        if not username or not password:
            return "Fields required", 400
        
        if get_user(username):
            return "Username taken", 400

        conn = get_db()
        cur = conn.cursor()
        try:
            # We add null/default values for all common columns to prevent 500 errors
            # if your database table requires these fields.
            cur.execute("""
                INSERT INTO users (username, p, is_admin, must_reset_password, display_name, rbx, avatar_file)
                VALUES (%s, %s, %s, %s, %s, %s, %s);
            """, (username, hash_password(password), False, False, username, None, None))
            
            # Application log
            cur.execute("""
                INSERT INTO applications (app_id, username, password_hash, about, interests, timestamp, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s);
            """, (f"AUTO_{int(time.time())}", username, hash_password(password), "Auto-accepted", "Auto-accepted", time.time(), 'accepted'))
            
            conn.commit()
            session.permanent = True
            session['u'] = username
            return redirect(url_for('home'))
        except Exception as e:
            conn.rollback()
            return f"Database Error: {str(e)}", 500
        finally:
            cur.close()
            conn.close()

    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body><div class="glass-card"><h2>Sign Up</h2><form method="post">
    <div class="form-group"><label>Username</label><input name="u" required></div>
    <div class="form-group"><label>Password</label><input type="password" name="p" required></div>
    <button type="submit" class="btn">Create Account</button></form>
    <p style="text-align:center; margin-top:15px;"><a href="/login">Back to Login</a></p></div></body></html>
    """, css=CSS)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u = request.form.get('u', '').strip()
        p = request.form.get('p', '').strip()
        user_data = get_user(u)

        if user_data:
            if user_data['p'] == hash_password(p) or user_data['p'] == p:
                session.permanent = True
                session['u'] = u
                return redirect(url_for('home'))
        return "Invalid credentials", 401

    return render_template_string("""
    <!DOCTYPE html><html><head><style>{{css}}</style></head>
    <body><div class="glass-card"><h2>Login</h2><form method="post">
    <div class="form-group"><label>Username</label><input name="u" required></div>
    <div class="form-group"><label>Password</label><input type="password" name="p" required></div>
    <button type="submit" class="btn">Login</button></form>
    <p style="text-align:center; margin-top:15px;"><a href="/apply">No account? Sign up</a></p></div></body></html>
    """, css=CSS)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

application = app
