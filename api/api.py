import os
import secrets
import hashlib
from flask import Flask, render_template_string, request, redirect, url_for, flash
from supabase import create_client, Client

# --- Configuration ---
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "CHANGE_ME_TO_A_RANDOM_STRING")

if not SUPABASE_URL:
    raise RuntimeError("Missing required environment variable: SUPABASE_URL")
if not SUPABASE_KEY:
    raise RuntimeError("Missing required environment variable: SUPABASE_KEY")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

app = Flask(__name__)
app.secret_key = SECRET_KEY

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

@app.route('/', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form.get('username').strip()
        password = request.form.get('password')
        
        # Basic validation
        if not username or not password:
            flash("Username and password are required.")
            return redirect(url_for('signup'))
        
        if len(password) < 3:
            flash("Password must be at least 3 characters long.")
            return redirect(url_for('signup'))
        
        # Check if user already exists
        existing_user = supabase.table("users").select("*").eq("username", username).execute()
        if existing_user.data:
            flash("Username already taken.")
            return redirect(url_for('signup'))
        
        # Hash the password
        hashed_password = hash_password(password)
        
        # Insert new user into Supabase
        try:
            supabase.table("users").insert({
                "username": username,
                "p": hashed_password,
                "display_name": username,  # Default display name
                "must_reset_password": False  # User doesn't need to reset
            }).execute()
            
            flash("Signup successful! You can now log in.")
            return redirect(url_for('signup'))  # Redirect back to form
            
        except Exception as e:
            flash(f"An error occurred during signup: {str(e)}")
            return redirect(url_for('signup'))
    
    # GET request - show the signup form
    return '''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Signup</title>
        <style>
            body { font-family: Arial, sans-serif; background-color: #f0f2f5; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }
            .form-container { background-color: white; padding: 30px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); width: 300px; }
            h2 { text-align: center; margin-bottom: 20px; }
            input[type="text"], input[type="password"] { width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ddd; border-radius: 4px; box-sizing: border-box; }
            button { width: 100%; padding: 10px; background-color: #007bff; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 16px; }
            button:hover { background-color: #0056b3; }
            .flash-messages { margin-bottom: 15px; }
            .flash-error { color: #dc3545; }
            .flash-success { color: #28a745; }
        </style>
    </head>
    <body>
        <div class="form-container">
            <h2>Sign Up</h2>
            <div class="flash-messages">
                {% with messages = get_flashed_messages(with_categories=true) %}
                  {% if messages %}
                    {% for category, message in messages %}
                      <div class="flash-{{ category }}">{{ message }}</div>
                    {% endfor %}
                  {% endif %}
                {% endwith %}
            </div>
            <form method="POST">
                <input type="text" name="username" placeholder="Username" required>
                <input type="password" name="password" placeholder="Password" required>
                <button type="submit">Sign Up</button>
            </form>
        </div>
    </body>
    </html>
    '''

# Expose the Flask app for Vercel
application = app
