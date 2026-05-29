import os
import re
import json
from flask import Flask, render_template_string, request, redirect, url_for, jsonify
import requests

app = Flask(__name__)

# In-memory storage for the active stream video ID
current_stream = {"video_id": "jfKfPfyJRdk"}

def extract_video_id(url: str) -> str:
    """Extracts the 11-character YouTube video ID."""
    patterns = [
        r'(?:v=|\/v\/|youtu\.be\/|\/embed\/|\/live\/)([a-zA-Z0-9_-]{11})',
        r'youtube\.com\/watch\?.*v=([a-zA-Z0-9_-]{11})'
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return ""

def scrape_youtube_chat(video_id: str):
    """Scrapes live chat data directly via background HTTP requests."""
    url = f"https://www.youtube.com/live_chat?v={video_id}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    try:
        response = requests.get(url, headers=headers, timeout=4)
        html = response.text
        regex = r'window\["ytInitialData"\]\s*=\s*({.+?});\s*<\/script>'
        match = re.search(regex, html)
        if not match:
            regex = r'var\s+ytInitialData\s*=\s*({.+?});'
            match = re.search(regex, html)
            
        if match:
            data = json.loads(match.group(1))
            messages = []
            try:
                actions = data['contents']['liveChatRenderer']['actions']
                for action in actions:
                    if 'addChatItemAction' in action:
                        item = action['addChatItemAction']['item']
                        if 'liveChatTextMessageRenderer' in item:
                            renderer = item['liveChatTextMessageRenderer']
                            author = renderer['authorName']['simpleText']
                            message_text = ""
                            if 'runs' in renderer['message']:
                                for run in renderer['message']['runs']:
                                    if 'text' in run:
                                        message_text += run['text']
                            avatar = renderer['authorPhoto']['thumbnails'][0]['url']
                            messages.append({
                                "author": author,
                                "message": message_text,
                                "avatar": avatar
                            })
                return messages
            except KeyError:
                return []
    except Exception:
        return []
    return []


# --- TEMPLATE 1: DASHBOARD ( /dashboard ) ---
DASHBOARD_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Stream Theater - Dashboard</title>
    <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-zinc-950 text-zinc-100 min-h-screen flex flex-col justify-center items-center font-sans p-4 m-0">

    <div class="w-full max-w-lg bg-zinc-900 border border-zinc-800 rounded-2xl p-8 shadow-2xl space-y-6">
        <div class="space-y-1">
            <div class="flex items-center space-x-2">
                <span class="w-2.5 h-2.5 rounded-full bg-slate-500 animate-pulse"></span>
                <h1 class="text-xl font-bold tracking-tight text-zinc-200">Stream Control Panel</h1>
            </div>
            <p class="text-xs text-zinc-400">Configure target YouTube streams to feed the custom chat interface.</p>
        </div>

        <form action="{{ url_for('set_stream') }}" method="POST" class="space-y-4">
            <div class="space-y-2">
                <label class="block text-[11px] font-semibold uppercase tracking-wider text-zinc-400">Livestream Address</label>
                <input 
                    type="url" 
                    name="url" 
                    placeholder="https://www.youtube.com/watch?v=..." 
                    required
                    class="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-4 py-3.5 text-sm text-zinc-200 placeholder-zinc-600 focus:outline-none focus:border-slate-500 focus:ring-1 focus:ring-slate-500 transition-all"
                >
            </div>
            <button type="submit" class="w-full bg-slate-700 hover:bg-slate-600 text-white font-medium text-sm py-3.5 rounded-xl transition-all shadow-lg active:scale-[0.99]">
                Sync Stream Target
            </button>
        </form>

        <div class="pt-5 border-t border-zinc-800 flex items-center justify-between gap-4">
            <div class="flex items-center space-x-2 text-xs text-zinc-400">
                <span class="w-2 h-2 rounded-full {% if video_id %}bg-emerald-500{% else %}bg-zinc-700{% endif %}"></span>
                <span class="truncate max-w-[180px]">Active ID: <strong class="font-mono text-zinc-300">{{ video_id or "None Loaded" }}</strong></span>
            </div>
            <a href="{{ url_for('chat_page') }}" class="text-xs font-medium bg-zinc-800 hover:bg-zinc-700 text-zinc-200 px-4 py-2.5 rounded-xl border border-zinc-700 transition-all flex items-center gap-1.5">
                View Chat Zone 
                <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M14 5l7 7m0 0l-7 7m7-7H3"/></svg>
            </a>
        </div>
    </div>
</body>
</html>
"""


# --- TEMPLATE 2: 100% BACKGROUNDLESS CHAT ( /chat ) ---
CHAT_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Live Chat Overlay</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <style>
        html, body { 
            background: transparent !important; 
            background-color: transparent !important;
            -ms-overflow-style: none; 
            scrollbar-width: none; 
            margin: 0; 
            padding: 0;
            overflow: hidden;
        }
        ::-webkit-scrollbar { display: none; }
        
        @keyframes fadeIn {
            from { opacity: 0; transform: translateY(6px); }
            to { opacity: 1; transform: translateY(0); }
        }
        .chat-msg { animation: fadeIn 0.2s ease-out forwards; }
    </style>
</head>
<body class="w-full min-h-screen font-sans text-zinc-100">

    <div id="custom-chat-feed" class="w-screen h-screen overflow-y-auto px-4 py-4 space-y-3 flex flex-col justify-end bg-transparent">
        
        <div class="chat-msg flex items-start space-x-3 text-sm w-full max-w-full drop-shadow-md mb-2">
            <div class="w-7 h-7 rounded-full bg-slate-900/90 border border-slate-700/50 flex items-center justify-center shrink-0 mt-0.5 shadow-sm">
                <svg class="w-3.5 h-3.5 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z"/>
                </svg>
            </div>
            <div class="flex-1 bg-zinc-950/70 backdrop-blur-md rounded-2xl px-3.5 py-2 border border-slate-800/60">
                <p class="text-zinc-300 leading-relaxed text-[12.5px] font-medium">Live chat connected</p>
            </div>
        </div>

        {% if not video_id %}
            <div class="w-full text-center my-auto">
                <p class="text-zinc-500 font-mono text-xs bg-zinc-950/80 inline-block px-4 py-2 rounded-xl border border-zinc-800/40">Awaiting active stream initialization...</p>
            </div>
        {% endif %}
    </div>

    <script>
        const videoId = "{{ video_id }}";
        const chatFeed = document.getElementById('custom-chat-feed');
        
        let processedMessages = new Set();
        let messageQueue = []; // Holds messages parsed from the proxy endpoint

        // High-frequency per-frame render loop execution 
        function renderLoop() {
            if (messageQueue.length > 0) {
                // Pull out the oldest message in the queue buffer
                const msg = messageQueue.shift();
                
                const msgRow = document.createElement('div');
                msgRow.className = "chat-msg flex items-start space-x-3 text-sm w-full max-w-full drop-shadow-md";
                msgRow.innerHTML = `
                    <img src="${msg.avatar}" alt="" class="w-7 h-7 rounded-full border border-zinc-900/60 bg-zinc-900 mt-0.5 shrink-0 shadow-sm">
                    <div class="flex-1 bg-zinc-950/60 backdrop-blur-sm rounded-2xl px-3.5 py-2 border border-zinc-900/40">
                        <p class="font-bold text-slate-400 text-xs mb-0.5">${escapeHTML(msg.author)}</p>
                        <p class="text-zinc-100 leading-relaxed text-[13px] break-all font-medium">${escapeHTML(msg.message)}</p>
                    </div>
                `;
                chatFeed.appendChild(msgRow);
                chatFeed.scrollTop = chatFeed.scrollHeight;
            }
            // Request the next frame callback from the browser engine (approx 60-144hz)
            requestAnimationFrame(renderLoop);
        }

        // Asynchronous background server synchronization loop
        async function fetchCustomChat() {
            if (!videoId || !chatFeed) return;
            try {
                const response = await fetch(`/api/chat?video_id=${videoId}`);
                const data = await response.json();
                
                if (data.success && data.messages.length > 0) {
                    data.messages.forEach(msg => {
                        const msgKey = `${msg.author}:${msg.message}`;
                        if (!processedMessages.has(msgKey)) {
                            processedMessages.add(msgKey);
                            // Queue up new messages to be smoothly animated by the frame loop
                            messageQueue.push(msg);
                        }
                    });
                }
            } catch (err) {
                console.error("Sync interface drop:", err);
            }
        }

        function escapeHTML(str) {
            return str.replace(/[&<>'"]/g, tag => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[tag] || tag));
        }

        if (videoId) {
            // Kick off frame render loop immediately
            requestAnimationFrame(renderLoop);
            
            // Synchronize message updates against background proxy
            fetchCustomChat();
            setInterval(fetchCustomChat, 3500);
        }
    </script>
</body>
</html>
"""


# --- ROUTING RULES ---

@app.route("/")
def root_redirect():
    return redirect(url_for('dashboard_page'))

@app.route("/dashboard")
def dashboard_page():
    return render_template_string(DASHBOARD_TEMPLATE, video_id=current_stream["video_id"])

@app.route("/chat")
def chat_page():
    return render_template_string(CHAT_TEMPLATE, video_id=current_stream["video_id"])

@app.route("/set-stream", methods=["POST"])
def set_stream():
    url = request.form.get("url", "")
    video_id = extract_video_id(url)
    if video_id:
        current_stream["video_id"] = video_id
    return redirect(url_for("chat_page"))

@app.route("/api/chat")
def api_chat():
    video_id = request.args.get("video_id", "")
    if not video_id:
        return jsonify({"success": False, "messages": []}), 400
    scraped_data = scrape_youtube_chat(video_id)
    return jsonify({"success": True, "messages": scraped_data})


if __name__ == "__main__":
    wisp_port = int(os.environ.get("SERVER_PORT", 12759))
    print(f"Launching clean chat environment on container port: {wisp_port}")
    app.run(host="0.0.0.0", port=wisp_port, debug=False)
