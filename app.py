from flask import Flask, render_template_string

app = Flask(__name__)

# Optimized HTML/CSS with critical CSS inlined, system fonts, and no external dependencies
HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Migrating to VPS</title>
    <style>
        /* Critical CSS inlined for fastest load */
        :root {
            --bg-dark: #0f172a;
            --card-bg: #1e293b;
            --accent: #38bdf8;
            --text-secondary: #94a3b8;
            --text-muted: #64748b;
        }
        
        body {
            background: var(--bg-dark);
            min-height: 100vh;
            display: grid;
            place-items: center;
            font-family: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            color: #f8fafc;
            margin: 0;
            padding: 0;
            transition: background 0.3s ease;
        }
        
        .container {
            text-align: center;
            background: rgba(30, 41, 59, 0.8);
            padding: 2.5rem;
            border-radius: 1.5rem;
            backdrop-filter: blur(12px);
            border: 1px solid rgba(30, 58, 89, 0.5);
            max-width: 500px;
            width: 90%;
            box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.3), 
                        0 10px 10px -5px rgba(0, 0, 0, 0.2);
            transition: all 0.3s ease;
        }
        
        .status-badge {
            display: inline-block;
            background: rgba(56, 189, 248, 0.15);
            color: var(--accent);
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 1px;
            font-size: 0.75rem;
            padding: 0.4rem 1rem;
            border-radius: 2rem;
            margin-bottom: 1.5rem;
            border: 1px solid rgba(56, 189, 248, 0.2);
        }
        
        h1 {
            font-size: 2.2rem;
            font-weight: 800;
            line-height: 1.2;
            margin: 0 0 1.25rem;
            color: white;
        }
        
        h1 span {
            background: linear-gradient(90deg, var(--accent), #818cf8);
            -webkit-background-clip: text;
            background-clip: text;
            color: transparent;
            text-shadow: 0 2px 10px rgba(56, 189, 248, 0.2);
        }
        
        .description {
            color: var(--text-secondary);
            font-size: 1.125rem;
            line-height: 1.6;
            margin-bottom: 1.75rem;
            max-width: 400px;
            margin-left: auto;
            margin-right: auto;
        }
        
        .loader {
            width: 50px;
            height: 50px;
            border: 4px solid rgba(56, 189, 248, 0.1);
            border-top: 4px solid var(--accent);
            border-radius: 50%;
            animation: spin 0.8s linear infinite;
            margin: 0 auto 1.5rem;
            box-shadow: 0 0 20px rgba(56, 189, 248, 0.15);
        }
        
        .downtime {
            color: var(--text-muted);
            font-size: 0.9rem;
            margin-top: 0.5rem;
            font-weight: 500;
        }
        
        @keyframes spin {
            0% { transform: rotate(0deg); }
            100% { transform: rotate(360deg); }
        }
        
        /* Optimized for mobile */
        @media (max-width: 480px) {
            .container {
                padding: 2rem 1.5rem;
            }
            
            h1 {
                font-size: 1.8rem;
            }
            
            .description {
                font-size: 1rem;
            }
        }
    </style>
    <noscript>
        <style>
            .container {
                backdrop-filter: none;
                background: var(--card-bg);
            }
        </style>
    </noscript>
</head>
<body>
    <div class="container">
        <span class="status-badge">System Upgrade</span>
        <h1>Moving to a <span>VPS</span></h1>
        <p class="description">We're migrating to a dedicated server for faster performance and better reliability</p>
        <div class="loader" aria-label="Loading indicator"></div>
        <p class="downtime">Estimated downtime: 1-2 hours</p>
    </div>
</body>
</html>"""

@app.route('/')
@app.route('/<path:path>')
def home(path=None):
    return render_template_string(HTML_TEMPLATE)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, threaded=True)
