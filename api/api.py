import os
from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template_string,
    request,
    send_from_directory,
)

# ─── Config & Initialization ─────────────────────────────────────
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "mgst_shutdown_key_2026")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ─── Template Layers ─────────────────────────────────────────────
SHUTDOWN_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Service Discontinued — MGST Retail</title>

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
  justify-content: center;
  padding: 24px 16px;
}

.notice-card {
  width: 100%;
  max-width: 540px;
  background: #0a0a0a;
  border: 1px solid #1f1f1f;
  border-radius: 14px;
  padding: 40px 32px;
  text-align: center;
}

.badge {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.8px;
  text-transform: uppercase;
  color: #f87171;
  background: #1f0a0a;
  border: 1px solid #450a0a;
  padding: 5px 12px;
  border-radius: 999px;
  margin-bottom: 20px;
}

h1 {
  font-size: 24px;
  font-weight: 700;
  color: #ffffff;
  letter-spacing: -0.4px;
  margin-bottom: 14px;
}

p {
  color: #888888;
  font-size: 14px;
  line-height: 1.6;
  margin-bottom: 20px;
}

.divider {
  height: 1px;
  background: #1a1a1a;
  margin: 28px 0;
}

.notice-meta {
  background: #000000;
  border: 1px solid #1a1a1a;
  border-radius: 8px;
  padding: 16px;
  text-align: left;
  font-size: 13px;
  color: #777777;
  line-height: 1.6;
}

.notice-meta strong {
  color: #cccccc;
}

.contact-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  margin-top: 24px;
  padding: 12px;
  background: #111111;
  border: 1px solid #262626;
  border-radius: 8px;
  color: #ededed;
  font-size: 13.5px;
  font-weight: 600;
  text-decoration: none;
  transition: background 0.15s, border-color 0.15s;
}

.contact-btn:hover {
  background: #191919;
  border-color: #383838;
  color: #ffffff;
}
</style>
</head>
<body>

<div class="notice-card">
  <span class="badge">Official Notice</span>
  <h1>Operations Concluded</h1>
  <p>
    MGST Retail has permanently closed operations. All retail licensing systems, product distributions, and automated whitelist endpoints have been deactivated.
  </p>

  <div class="notice-meta">
    <div><strong>Platform:</strong> MGST Retail POS Infrastructure</div>
    <div><strong>Status:</strong> Permanently Decommissioned</div>
    <div><strong>Inquiries:</strong> Available via our official Discord community.</div>
  </div>

  <div class="divider"></div>

  <a href="https://discord.gg/NghYfG7TjU" target="_blank" rel="noopener noreferrer" class="contact-btn">
    <i class="si si-discord" style="color: #5865F2;"></i> Discord Community Archive
  </a>
</div>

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
    for search_dir in [BASE_DIR, os.path.join(BASE_DIR, "static"), os.path.join(BASE_DIR, "assets")]:
        target_path = os.path.join(search_dir, filename)
        if os.path.exists(target_path):
            return send_from_directory(search_dir, filename)
    abort(404)

# ─── Core Shutdown Routes ────────────────────────────────────────
@app.route("/")
@app.route("/products")
@app.route("/files/<path:subpath>")
def shutdown_notice(subpath=None):
    response = Response(
        render_template_string(SHUTDOWN_HTML),
        status=410,
        mimetype="text/html"
    )
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response

@app.route("/logout")
def logout():
    return redirect("/")

# ─── API Stubs ───────────────────────────────────────────────────
@app.route("/api/<path:endpoint>", methods=["GET", "POST", "PUT", "DELETE"])
@app.route("/files/<slug>/api/<path:endpoint>", methods=["GET", "POST", "PUT", "DELETE"])
def shutdown_api(endpoint=None, slug=None):
    return jsonify({
        "error": "Service Discontinued",
        "message": "The MGST Retail platform and its distribution APIs have been shut down permanently."
    }), 410

# ─── Fallback Catch-All ──────────────────────────────────────────
@app.errorhandler(404)
def handle_missing(e):
    return redirect("/")

# ─── Entry Point ──────────────────────────────────────────────────
if __name__ == "__main__":
    port = int(os.environ.get("SERVER_PORT", os.environ.get("PORT", 9021)))
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
