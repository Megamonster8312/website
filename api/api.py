import os
from flask import Flask, render_template_string, request, redirect, url_for, flash

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "fallback_dev_key_change_me")

def validate_signup_data(username, password):
    """Validate signup data."""
    errors = []
    
    if not username or not password:
        errors.append("Username and password are required.")
    
    if username and len(password) < 3:
        errors.append("Password must be at least 3 characters long.")
    
    # Simulate username uniqueness check (would normally query database)
    if username and username.lower() in ['admin', 'root', 'test']:  # Example reserved names
        errors.append("Username not allowed.")
    
    return errors

@app.route('/', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        
        errors = validate_signup_data(username, password)
        
        if errors:
            for error in errors:
                flash(error, 'error')
            return redirect(url_for('signup'))
        
        # Simulate successful signup without saving
        flash("Signup successful! (Data not saved in demo mode)", 'success')
        return redirect(url_for('signup'))
    
    # GET request - show the signup form
    return '''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Signup Demo</title>
        <style>
            body { 
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; 
                background: linear-gradient(to bottom right, #f0f4f8, #e2e8f0); 
                display: flex; 
                justify-content: center; 
                align-items: center; 
                height: 100vh; 
                margin: 0; 
            }
            .form-container { 
                background-color: white; 
                padding: 30px; 
                border-radius: 12px; 
                box-shadow: 0 4px 15px rgba(0,0,0,0.08); 
                width: 350px; 
                max-width: 90vw;
            }
            h2 { 
                text-align: center; 
                margin-bottom: 20px; 
                color: #2d3748;
            }
            .input-group {
                margin-bottom: 15px;
            }
            label { 
                display: block; 
                margin-bottom: 5px; 
                font-weight: 500; 
                color: #4a5568;
            }
            input[type="text"], input[type="password"] { 
                width: 100%; 
                padding: 12px 15px; 
                border: 1px solid #e2e8f0; 
                border-radius: 8px; 
                box-sizing: border-box; 
                font-size: 16px;
                transition: border-color 0.2s;
            }
            input[type="text"]:focus, input[type="password"]:focus { 
                outline: none;
                border-color: #3182ce;
                box-shadow: 0 0 0 3px rgba(49, 130, 206, 0.1);
            }
            button { 
                width: 100%; 
                padding: 12px 15px; 
                background-color: #3182ce; 
                color: white; 
                border: none; 
                border-radius: 8px; 
                cursor: pointer; 
                font-size: 16px; 
                font-weight: 600;
                transition: background-color 0.2s;
            }
            button:hover { 
                background-color: #2c5282; 
            }
            .flash-messages { 
                margin-bottom: 15px; 
            }
            .flash-error { 
                color: #e53e3e; 
                padding: 10px;
                background-color: #fed7d7;
                border-radius: 4px;
                margin-bottom: 10px;
            }
            .flash-success { 
                color: #38a169; 
                padding: 10px;
                background-color: #c6f6d5;
                border-radius: 4px;
                margin-bottom: 10px;
            }
            .note {
                font-size: 0.85em;
                color: #718096;
                text-align: center;
                margin-top: 15px;
            }
        </style>
    </head>
    <body>
        <div class="form-container">
            <h2>Create Account</h2>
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
                <div class="input-group">
                    <label for="username">Username</label>
                    <input type="text" id="username" name="username" placeholder="Enter your username" required>
                </div>
                <div class="input-group">
                    <label for="password">Password</label>
                    <input type="password" id="password" name="password" placeholder="Enter your password" required>
                </div>
                <button type="submit">Sign Up</button>
            </form>
            <p class="note">Note: This demo does not save your information.</p>
        </div>
    </body>
    </html>
    '''

# Expose the Flask app for Vercel
application = app
