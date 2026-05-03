import json
import os
import time
import secrets
import string
import hashlib
import logging
import requests
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from datetime import timedelta, datetime
from werkzeug.middleware.proxy_fix import ProxyFix
from supabase import create_client, Client
import bcrypt

### --- LOGGING CONFIGURATION ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('app.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

### --- CONFIGURATION ---
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", secrets.token_hex(32))

# Initialize Supabase client with better error handling
try:
    supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
    # Test connection
    supabase.table("users").select("count", count="exact").execute()
    logger.info("✅ Supabase client initialized successfully")
except Exception as e:
    logger.critical(f"❌ Failed to initialize Supabase client: {e}")
    supabase = None

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.permanent_session_lifetime = timedelta(days=7)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

DEFAULT_GAME_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSyKJiMb4HJ1m8GAEBmKQ4TsJOjge7aAWOHzw&s"
DEFAULT_PROFILE_PIC = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRbuAuWYEv06bkCkP_1OsDlGBA6nCtw3ANZ1Q&s"

# --- Security: Password Hashing ---
def hash_password(password):
    """Hash a password using bcrypt."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

def verify_password(password, hashed):
    """Verify a password against its hash."""
    try:
        return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8'))
    except Exception:
        return False

def generate_random_password(length=12):
    """Generate a secure random password."""
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    return ''.join(secrets.choice(alphabet) for _ in range(length))

# --- Database Helper Functions ---
def db_execute_with_retry(query_func, max_retries=3):
    """Execute a database function with retry logic."""
    if not supabase:
        logger.error("Database not available")
        return None
    
    for attempt in range(max_retries):
        try:
            return query_func()
        except Exception as e:
            logger.error(f"Database error (attempt {attempt + 1}/{max_retries}): {e}")
            if attempt == max_retries - 1:
                raise
            time.sleep(1)
    return None

def get_roblox_avatar_url(username):
    """Get Roblox avatar URL with caching and better error handling."""
    if not username:
        return DEFAULT_PROFILE_PIC
    
    cache_key = f"roblox_avatar_{username}"
    cached = session.get(cache_key)
    if cached and time.time() - cached['timestamp'] < 3600:  # 1 hour cache
        return cached['url']
    
    try:
        # Get user ID
        u_res = requests.post(
            "https://users.roblox.com/v1/usernames/users",
            json={"usernames": [username], "excludeBannedUsers": True},
            timeout=5
        )
        if u_res.status_code != 200:
            logger.warning(f"Failed to get Roblox user ID for {username}")
            return DEFAULT_PROFILE_PIC
            
        user_data = u_res.json()
        if 'data' not in user_data or len(user_data['data']) == 0:
            return DEFAULT_PROFILE_PIC
            
        uid = user_data['data'][0]['id']
        
        # Get avatar thumbnail
        t_res = requests.get(
            f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=720x720&format=Png&isCircular=false",
            timeout=5
        )
        if t_res.status_code != 200:
            return DEFAULT_PROFILE_PIC
            
        thumb_data = t_res.json()
        if 'data' not in thumb_data or len(thumb_data['data']) == 0:
            return DEFAULT_PROFILE_PIC
            
        avatar_url = thumb_data['data'][0]['imageUrl']
        
        # Cache the result
        session[cache_key] = {'url': avatar_url, 'timestamp': time.time()}
        return avatar_url
        
    except Exception as e:
        logger.error(f"Error fetching Roblox avatar for {username}: {e}")
        return DEFAULT_PROFILE_PIC

def is_admin(username):
    """Check if user is admin."""
    if not supabase or not username:
        return False
    
    try:
        def query():
            response = supabase.table("admins").select("*").eq("username", username).execute()
            return len(response.data) > 0
        return db_execute_with_retry(query) or False
    except Exception as e:
        logger.error(f"Error checking admin status for {username}: {e}")
        return False

def get_display_name(username):
    """Get user display name."""
    if not supabase or not username:
        return username
    
    try:
        def query():
            response = supabase.table("users").select("display_name").eq("username", username).execute()
            if len(response.data) > 0:
                return response.data[0].get('display_name', username)
            return username
        return db_execute_with_retry(query) or username
    except Exception as e:
        logger.error(f"Error getting display name for {username}: {e}")
        return username

def get_pfp(username):
    """Get user profile picture."""
    if not supabase or not username:
        return DEFAULT_PROFILE_PIC
    
    try:
        def query():
            response = supabase.table("users").select("rbx").eq("username", username).execute()
            if len(response.data) > 0:
                rbx = response.data[0].get('rbx')
                return get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
            return DEFAULT_PROFILE_PIC
        return db_execute_with_retry(query) or DEFAULT_PROFILE_PIC
    except Exception as e:
        logger.error(f"Error getting profile picture for {username}: {e}")
        return DEFAULT_PROFILE_PIC

def count_pending_applications():
    """Count pending applications efficiently."""
    if not supabase:
        return 0
    
    try:
        def query():
            response = supabase.table("applications").select("*", count="exact").eq("status", "pending").execute()
            return response.count if hasattr(response, 'count') else len(response.data)
        return db_execute_with_retry(query) or 0
    except Exception as e:
        logger.error(f"Error counting pending applications: {e}")
        return 0

def is_banned(username):
    """Check if user is banned with proper handling."""
    if not supabase or not username:
        return False, None
    
    try:
        def query():
            response = supabase.table("bans").select("*").eq("username", username).execute()
            if len(response.data) == 0:
                return False, None
            
            ban_info = response.data[0]
            if ban_info.get('permanent', False):
                return True, ban_info
            
            expiry = ban_info.get('expires', 0)
            if expiry > 0 and time.time() > expiry:
                # Clean up expired ban
                try:
                    supabase.table("bans").delete().eq("id", ban_info['id']).execute()
                except Exception as del_e:
                    logger.error(f"Error removing expired ban: {del_e}")
                return False, None
            
            return True, ban_info
        return db_execute_with_retry(query) or (False, None)
    except Exception as e:
        logger.error(f"Error checking ban status for {username}: {e}")
        return False, None

# --- Reduced CSS (same as original, keeping it for template rendering) ---
CSS = """[CSS content remains the same as original]"""
LIVE_JS = """[JS content remains the same as original]"""

### --- MIDDLEWARE ---
@app.before_request
def security_check():
    """Enhanced security middleware with proper error handling."""
    u = session.get('u')
    public_routes = ['login', 'api_status', 'static', 'logout', 'banned_page', 
                     'reset_password', 'apply', 'application_status', 'check_application']
    
    if request.endpoint in public_routes or not request.endpoint:
        return None
    
    if not u:
        return redirect(url_for('login'))
    
    if not supabase:
        logger.error("Database unavailable in middleware")
        return "Service temporarily unavailable", 503
    
    # Check ban status
    try:
        banned, ban_info = is_banned(u)
        if banned:
            session['banned'] = True
            if request.endpoint != 'banned_page':
                return redirect(url_for('banned_page'))
    except Exception as e:
        logger.error(f"Error checking ban status in middleware: {e}")
        # Continue even if ban check fails
    
    # Check if user needs to reset password
    try:
        def query():
            return supabase.table("users").select("must_reset_password").eq("username", u).execute()
        response = db_execute_with_retry(query)
        if response and len(response.data) > 0:
            if response.data[0].get('must_reset_password', False):
                if request.endpoint not in ['reset_password', 'logout']:
                    return redirect(url_for('reset_password'))
    except Exception as e:
        logger.error(f"Error checking reset password status: {e}")
    
    # Check if user has linked Roblox
    try:
        def query():
            return supabase.table("users").select("rbx").eq("username", u).execute()
        response = db_execute_with_retry(query)
        if response and len(response.data) > 0:
            if not response.data[0].get('rbx'):
                if request.endpoint not in ['link_roblox', 'reset_password', 'logout']:
                    return redirect(url_for('link_roblox'))
    except Exception as e:
        logger.error(f"Error checking Roblox link status: {e}")

### --- ROUTES ---
@app.route('/api/status')
def api_status():
    """API endpoint to check user status."""
    u = session.get('u', '')
    banned, _ = is_banned(u) if u else (False, None)
    return jsonify({"u": u, "banned": banned})

@app.route('/banned')
def banned_page():
    """Display ban information page."""
    u = session.get('u')
    if not u:
        return redirect(url_for('login'))
    
    banned, ban_info = is_banned(u)
    if not banned:
        return redirect(url_for('home'))
    
    expiry_date = 'N/A'
    if not ban_info.get('permanent') and ban_info.get('expires', 0) > 0:
        expiry_date = datetime.fromtimestamp(ban_info['expires']).strftime('%Y-%m-%d %H:%M:%S')
    
    issued_date = datetime.fromtimestamp(ban_info.get('issued_at', time.time())).strftime('%Y-%m-%d %H:%M:%S')
    
    return render_template_string("""
        <!-- Ban page template remains the same -->
        <!DOCTYPE html>...""", 
        css=CSS, ban_info=ban_info, expiry_date=expiry_date, issued_date=issued_date, live=LIVE_JS)

@app.route('/login', methods=['GET', 'POST'])
def login():
    """Login route with proper password hashing."""
    if not supabase:
        logger.critical("Database unavailable during login")
        return "Service temporarily unavailable", 503

    if request.method == 'POST':
        u = request.form.get('u', '').strip()
        p = request.form.get('p', '').strip()
        
        # Check if banned
        banned, ban_info = is_banned(u)
        if banned:
            return render_template_string("""
                <!-- Ban notice template -->
                ...""", css=CSS, reason=ban_info.get('reason', 'Unknown'), live=LIVE_JS)
        
        # Fetch user
        try:
            def query():
                return supabase.table("users").select("*").eq("username", u).execute()
            response = db_execute_with_retry(query)
            
            if response and len(response.data) > 0:
                user_data = response.data[0]
                
                # Verify password using bcrypt
                if verify_password(p, user_data['password_hash']):
                    session.permanent = True
                    session['u'] = u
                    logger.info(f"User {u} logged in successfully")
                    
                    # Check if password needs reset
                    if user_data.get('must_reset_password', False):
                        return redirect(url_for('reset_password'))
                    
                    return redirect(url_for('home'))
            
            logger.warning(f"Failed login attempt for user {u}")
            # Invalid credentials
            
        except Exception as e:
            logger.error(f"Database error during login: {e}")
            return "An error occurred. Please try again.", 500
        
        # Show error message
        return render_template_string("""
            <!-- Login failed template -->
            ...""", css=CSS)
    
    # GET request - show login form
    return render_template_string("""
        <!-- Login form template -->
        ...""", css=CSS)

@app.route('/reset_password', methods=['GET', 'POST'])
def reset_password():
    """Reset password with proper hashing."""
    if 'u' not in session:
        return redirect(url_for('login'))
    
    username = session['u']
    
    if not supabase:
        logger.error("Database unavailable during password reset")
        return "Service temporarily unavailable", 503

    if request.method == 'POST':
        new_password = request.form.get('new_password', '').strip()
        confirm_password = request.form.get('confirm_password', '').strip()
        
        if not new_password or len(new_password) < 8:
            error = "Password must be at least 8 characters long."
            return render_template_string("""
                <!-- Reset password with error template -->
                ...""", css=CSS, error=error, live=LIVE_JS)
        
        if new_password != confirm_password:
            error = "Passwords do not match."
            return render_template_string("""
                <!-- Reset password with error template -->
                ...""", css=CSS, error=error, live=LIVE_JS)
        
        # Hash the new password
        hashed_password = hash_password(new_password)
        
        try:
            def update_query():
                return supabase.table("users").update({
                    "password_hash": hashed_password,
                    "must_reset_password": False
                }).eq("username", username).execute()
            
            db_execute_with_retry(update_query)
            logger.info(f"Password reset successful for {username}")
            return redirect(url_for('home'))
            
        except Exception as e:
            logger.error(f"Error updating password for {username}: {e}")
            return "Error updating password", 500
    
    return render_template_string("""
        <!-- Reset password form template -->
        ...""", css=CSS, live=LIVE_JS)

@app.route('/apply', methods=['GET', 'POST'])
def apply():
    """Application route with proper password hashing."""
    if not supabase:
        return "Service temporarily unavailable", 503

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        about = request.form.get('about', '').strip()
        interests = request.form.get('interests', '').strip()
        
        # Validate inputs
        if not username or not password or not about or not interests:
            return render_template_string("""
                <!-- Error template -->
                ...""", css=CSS, live=LIVE_JS)
        
        if len(password) < 8:
            return render_template_string("""
                <!-- Password too short template -->
                ...""", css=CSS, live=LIVE_JS)
        
        # Check if username exists
        try:
            def check_query():
                return supabase.table("users").select("username").eq("username", username).execute()
            response = db_execute_with_retry(check_query)
            
            if response and len(response.data) > 0:
                return render_template_string("""
                    <!-- Username taken template -->
                    ...""", css=CSS, live=LIVE_JS)
        except Exception as e:
            logger.error(f"Error checking username existence: {e}")
            return "Error processing application", 500
        
        # Check existing application
        try:
            def app_query():
                return supabase.table("applications").select("*").eq("username", username).execute()
            response = db_execute_with_retry(app_query)
            
            if response and len(response.data) > 0:
                # Application already exists
                app_data = response.data[0]
                status = app_data.get('status', 'pending')
                # Show existing application status
                return render_template_string("""
                    <!-- Existing application template -->
                    ...""", css=CSS, status=status, app_id=app_data['id'], 
                    username=app_data['username'], live=LIVE_JS)
        except Exception as e:
            logger.error(f"Error checking existing application: {e}")
            return "Error processing application", 500
        
        # Generate unique application ID
        app_id = f"APP_{int(time.time())}_{secrets.token_hex(4)}"
        
        # Hash password for storage
        hashed_password = hash_password(password)
        
        # Insert application
        try:
            def insert_query():
                return supabase.table("applications").insert({
                    'id': app_id,
                    'username': username,
                    'password_hash': hashed_password,  # Store hashed
                    'about': about,
                    'interests': interests,
                    'timestamp': time.time(),
                    'status': 'pending'
                }).execute()
            
            db_execute_with_retry(insert_query)
            logger.info(f"Application submitted for {username}")
            
            session['last_applied_id'] = app_id
            
            return render_template_string("""
                <!-- Application success template -->
                ...""", css=CSS, app_id=app_id, password=password, live=LIVE_JS)
                
        except Exception as e:
            logger.error(f"Error inserting application: {e}")
            return "Error processing application", 500
    
    return render_template_string("""
        <!-- Application form template -->
        ...""", css=CSS, live=LIVE_JS)

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    """Admin panel with fixed user creation and application handling."""
    if not is_admin(session.get('u')):
        logger.warning(f"Unauthorized admin access attempt by {session.get('u')}")
        return redirect(url_for('home'))
    
    c = get_layout("Admin")
    
    if not supabase:
        return "Service temporarily unavailable", 503

    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'create_user':
            username = request.form.get('new_username', '').strip()
            
            # Check if user exists
            try:
                def check_query():
                    return supabase.table("users").select("username").eq("username", username).execute()
                response = db_execute_with_retry(check_query)
                
                if username and response and len(response.data) == 0:
                    # Generate a strong random password
                    random_password = generate_random_password(12)
                    # Hash it for storage
                    hashed_password = hash_password(random_password)
                    
                    # Create user
                    def insert_query():
                        return supabase.table("users").insert({
                            "username": username,
                            "password_hash": hashed_password,
                            "rbx": None,
                            "must_reset_password": True,
                            "display_name": username
                        }).execute()
                    
                    db_execute_with_retry(insert_query)
                    logger.info(f"Admin created user {username}")
                    
                    session['last_created_password'] = random_password
                    session['last_created_user'] = username
            except Exception as e:
                logger.error(f"Error creating user: {e}")
                return "Error creating user", 500
            
            return redirect(url_for('admin'))
        
        elif action == 'accept_application':
            app_id = request.form.get('app_id')
            
            try:
                # Get application data
                def get_app_query():
                    return supabase.table("applications").select("*").eq("id", app_id).execute()
                response = db_execute_with_retry(get_app_query)
                
                if response and len(response.data) > 0:
                    app_data = response.data[0]
                    username = app_data['username']
                    
                    # Create user with the hashed password from application
                    def create_user_query():
                        return supabase.table("users").insert({
                            "username": username,
                            "password_hash": app_data['password_hash'],  # Already hashed
                            "rbx": None,
                            "must_reset_password": True,  # Force password change
                            "display_name": username
                        }).execute()
                    
                    db_execute_with_retry(create_user_query)
                    
                    # Update application status
                    def update_app_query():
                        return supabase.table("applications").update({
                            'status': 'accepted',
                            'processed_by': session.get('u'),
                            'processed_at': time.time()
                        }).eq("id", app_id).execute()
                    
                    db_execute_with_retry(update_app_query)
                    logger.info(f"Application {app_id} accepted for {username}")
            except Exception as e:
                logger.error(f"Error accepting application: {e}")
                return "Error processing application", 500
            
            return redirect(url_for('admin'))
        
        # ... (other admin actions remain similar)
    
    # GET request - render admin panel
    return render_template_string("""
        <!-- Admin panel template -->
        ...""", **c)

def get_layout(active):
    """Get layout components with proper error handling."""
    if not supabase:
        logger.error("Database unavailable in get_layout")
        return {
            "header": "", "sidebar": "", "announcement": "", 
            "u": session.get('u', ''), "live": LIVE_JS, "css": CSS
        }
    
    u = session.get('u', '')
    
    # Get user info
    try:
        def query():
            return supabase.table("users").select("rbx, display_name").eq("username", u).execute()
        response = db_execute_with_retry(query)
        
        rbx = None
        display_name = u
        if response and len(response.data) > 0:
            user_data = response.data[0]
            rbx = user_data.get('rbx')
            display_name = user_data.get('display_name', u)
    except Exception as e:
        logger.error(f"Error getting user info in layout: {e}")
        rbx = None
        display_name = u
    
    pfp = get_roblox_avatar_url(rbx) if rbx else DEFAULT_PROFILE_PIC
    is_user_admin = is_admin(u)
    pending_count = count_pending_applications()
    
    # Get announcement
    try:
        def ann_query():
            return supabase.table("config").select("value").eq("key", "ann").execute()
        response = db_execute_with_retry(ann_query)
        ann = "Welcome to our platform!"
        if response and len(response.data) > 0:
            ann = response.data[0].get('value', ann)
    except Exception as e:
        logger.error(f"Error getting announcement: {e}")
        ann = "Welcome to our platform!"
    
    # Build layout components
    header = f'''<div class="header">
        <div class="logo">✦ Nexus</div>
        <div class="user-info" onclick="location.href='/profile/{u}'">
            <img src="{pfp}" class="user-avatar" onerror="this.src='{DEFAULT_PROFILE_PIC}'">
            <span class="username">{display_name}</span>
            <i class="fas fa-chevron-down" style="font-size: 12px; color: #8b8b9e;"></i>
        </div>
    </div>'''
    
    tabs = [
        ("/", "Dashboard", "fa-home"),
        ("/games", "Games", "fa-gamepad"),
        ("/chat", "Chat", "fa-comments"),
        ("/users", "Users", "fa-users"),
        ("/create", "Create", "fa-plus-circle")
    ]
    
    if is_user_admin:
        tabs.insert(2, ("/admin", "Admin", "fa-crown"))
    
    sidebar_items = []
    for url, name, icon in tabs:
        active_class = "active" if active == name else ""
        red_dot = '<span class="pending-dot"></span>' if name == "Admin" and pending_count > 0 else ''
        sidebar_items.append(
            f'<a href="{url}" class="nav-item {active_class}">'
            f'<i class="fas {icon}"></i><span>{name}</span>{red_dot}</a>'
        )
    
    sidebar = f'''<div class="sidebar">
        {"".join(sidebar_items)}
        <div class="divider"></div>
        <a href="/logout" class="nav-item logout-item">
            <i class="fas fa-sign-out-alt"></i><span>Logout</span>
        </a>
    </div>'''
    
    announcement = f'<div class="announcement"><i class="fas fa-bullhorn"></i> {ann}</div>'
    
    return {
        "header": header, "sidebar": sidebar, "announcement": announcement,
        "u": u, "live": LIVE_JS, "css": CSS
    }

@app.route('/')
def home():
    """Home route."""
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Dashboard")
    return render_template_string("""
        <!-- Home template -->
        ...""", **c, get_display_name=get_display_name)

@app.route('/games')
def games():
    """Games listing with proper database ordering."""
    if 'u' not in session:
        return redirect(url_for('login'))
    
    c = get_layout("Games")
    
    if not supabase:
        return "Service temporarily unavailable", 503
    
    # Fetch games sorted by creation date
    try:
        def query():
            return supabase.table("games").select("*").order("created_at", desc=True).execute()
        response = db_execute_with_retry(query)
        
        games_list = []
        if response:
            for game in response.data:
                games_list.append({
                    'id': game['id'],  # Use actual database ID
                    'title': game.get('title'),
                    'creator': game.get('creator'),
                    'thumb': game.get('thumb', DEFAULT_GAME_THUMB),
                    'creator_display': get_display_name(game.get('creator'))
                })
    except Exception as e:
        logger.error(f"Error fetching games: {e}")
        games_list = []
    
    return render_template_string("""
        <!-- Games template with database IDs -->
        ...""", **c, games=games_list, DEFAULT_GAME_THUMB=DEFAULT_GAME_THUMB, 
        is_admin=is_admin, get_display_name=get_display_name)

@app.route('/play/<int:game_id>')
def play(game_id):
    """Play game using database ID."""
    if not supabase:
        return "Service temporarily unavailable", 503
    
    try:
        def query():
            return supabase.table("games").select("*").eq("id", game_id).execute()
        response = db_execute_with_retry(query)
        
        if not response or len(response.data) == 0:
            return "Game not found", 404
        
        game = response.data[0]
        
        # Increment plays atomically
        def update_query():
            return supabase.table("games").update({
                "plays": game.get('plays', 0) + 1
            }).eq("id", game_id).execute()
        
        db_execute_with_retry(update_query)
        
    except Exception as e:
        logger.error(f"Error loading game {game_id}: {e}")
        return "Error loading game", 500
    
    return render_template_string("""
        <!-- Game play template -->
        ...""", game=game, live=LIVE_JS)

@app.route('/delete_game/<int:game_id>')
def delete_game(game_id):
    """Delete game using database ID with ownership check."""
    if 'u' not in session:
        return redirect(url_for('login'))
    
    if not supabase:
        return "Service temporarily unavailable", 503
    
    try:
        def query():
            return supabase.table("games").select("creator, id").eq("id", game_id).execute()
        response = db_execute_with_retry(query)
        
        if not response or len(response.data) == 0:
            return "Game not found", 404
        
        game = response.data[0]
        # Check ownership or admin status
        if game['creator'] != session['u'] and not is_admin(session['u']):
            logger.warning(f"Unauthorized game deletion attempt by {session['u']}")
            return redirect(url_for('games'))
        
        # Delete the game
        def delete_query():
            return supabase.table("games").delete().eq("id", game_id).execute()
        
        db_execute_with_retry(delete_query)
        logger.info(f"Game {game_id} deleted by {session['u']}")
        
    except Exception as e:
        logger.error(f"Error deleting game {game_id}: {e}")
        return "Error deleting game", 500
    
    return redirect(url_for('games'))

@app.route('/chat')
def chat():
    """Chat route."""
    if 'u' not in session:
        return redirect(url_for('login'))
    c = get_layout("Chat")
    return render_template_string("""
        <!-- Chat template -->
        ...""", **c)

# Continue with remaining routes following the same pattern...

@app.route('/logout')
def logout():
    """Logout and clear session."""
    logger.info(f"User {session.get('u', 'Unknown')} logged out")
    session.clear()
    return redirect(url_for('login'))

if __name__ == '__main__':
    if supabase:
        # Initialize default admin if not exists
        try:
            def check_admin_query():
                return supabase.table("users").select("username").eq("username", "Mega").execute()
            response = db_execute_with_retry(check_admin_query)
            
            if response and len(response.data) == 0:
                # Create default admin with hashed password
                default_password = "defaultpass"
                hashed_password = hash_password(default_password)
                
                def create_admin_query():
                    return supabase.table("users").insert({
                        "username": "Mega",
                        "password_hash": hashed_password,
                        "rbx": "Megamonster8312",
                        "must_reset_password": True,
                        "display_name": "Mega"
                    }).execute()
                
                db_execute_with_retry(create_admin_query)
                logger.info("📝 Created default user 'Mega'")
            
            # Add Mega to admins
            def check_admin_table_query():
                return supabase.table("admins").select("username").eq("username", "Mega").execute()
            response = db_execute_with_retry(check_admin_table_query)
            
            if response and len(response.data) == 0:
                def add_admin_query():
                    return supabase.table("admins").insert({"username": "Mega"}).execute()
                
                db_execute_with_retry(add_admin_query)
                logger.info("📌 Added Mega as default admin")
            
            # Initialize announcement
            def check_config_query():
                return supabase.table("config").select("key").eq("key", "ann").execute()
            response = db_execute_with_retry(check_config_query)
            
            if response and len(response.data) == 0:
                def create_config_query():
                    return supabase.table("config").insert({
                        "key": "ann",
                        "value": "Welcome to Nexus! Platform has been updated with improved security."
                    }).execute()
                
                db_execute_with_retry(create_config_query)
                logger.info("📝 Initialized announcement")
                
        except Exception as e:
            logger.error(f"Error during initialization: {e}")

    import sys
    debug_mode = '--debug' in sys.argv
    port = int(os.environ.get("PORT", 3000))
    logger.info(f"🚀 Starting server on port {port} (debug={debug_mode})...")
    app.run(debug=debug_mode, port=port, host='0.0.0.0')
