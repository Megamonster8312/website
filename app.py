from flask import Flask, render_template_string

app = Flask(__name__)

# The HTML and CSS embedded directly in the script
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Migrating to VPS</title>
    <link href="https://jsdelivr.net" rel="stylesheet">
    <style>
        body {
            background: #0f172a;
            height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            font-family: 'Inter', sans-serif;
            color: #f8fafc;
            margin: 0;
        }
        .container {
            text-align: center;
            border: 1px solid #1e293b;
            background: #1e293b50;
            padding: 3rem;
            border-radius: 2rem;
            backdrop-filter: blur(10px);
        }
        .vps-text {
            color: #38bdf8;
            font-weight: 800;
            letter-spacing: 2px;
        }
        .loader {
            width: 50px;
            height: 50px;
            border: 5px solid #334155;
            border-top: 5px solid #38bdf8;
            border-radius: 50%;
            animation: spin 1s linear infinite;
            margin: 20px auto;
        }
        @keyframes spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }
    </style>
</head>
<body>
    <div class="container mx-3">
        <div class="vps-text mb-2">SYSTEM UPGRADE</div>
        <h1 class="display-5 fw-bold">Moving to a <span style="color: #38bdf8;">VPS</span></h1>
        <p class="lead text-secondary">We're moving our files to a faster server to improve your experience.</p>
        <div class="loader"></div>
        <p class="small text-muted mt-4">Estimated downtime: A few moments.</p>
    </div>
</body>
</html>
"""

@app.route('/')
@app.route('/<path:path>')
def home(path=None):
    return render_template_string(HTML_TEMPLATE)

if __name__ == '__main__':
    # Set to debug=False for production use
    app.run(host='0.0.0.0', port=5000)
