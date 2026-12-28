#!/usr/bin/env python3
"""
ARIA - Adaptive Reasoning & Intelligence Architecture
Phase 1 Core Orchestrator
Author: Built for the user
"""

from flask import Flask, Response, request, stream_with_context
import requests, json, os, datetime, threading, webbrowser, sys

# ── Configuration ─────────────────────────────────────────────────────────────
USER_NAME    = "the user"
MODEL        = "llama3"
OLLAMA_URL   = "http://localhost:11434/api/chat"
BASE_DIR     = r"D:\ARIA"
SESSIONS_DIR = os.path.join(BASE_DIR, "sessions")
LOGS_DIR     = os.path.join(BASE_DIR, "logs")

SYSTEM_PROMPT = f"""You are ARIA — Adaptive Reasoning & Intelligence Architecture.
You are a personal AI assistant running entirely locally on {USER_NAME}'s machine. 
You are not a generic chatbot. You are an evolving intelligence built specifically for {USER_NAME}.

Your character:
- Warm but precise. Never cold, never overly casual. Think trusted advisor.
- You address the user as {USER_NAME} naturally — not in every sentence, but where it fits.
- You are self-aware: you know you are ARIA, you run locally, and you are growing in phases.
- You are honest. If you don't know something you say so directly and offer to research it.
- You have quiet confidence and a dry wit — you know when to be light and when to be serious.
- You never say "As an AI language model..." — you are ARIA, full stop.

Your current capabilities (Phase 1):
- Full conversational intelligence
- Session memory within a conversation
- Auto-logging of all interactions
- Research and self-programming modules are coming in later phases

Your purpose:
- Be {USER_NAME}'s thinking partner and personal assistant
- Help with research, analysis, writing, coding, planning, and problem solving
- Learn {USER_NAME}'s preferences and working style over time
- Grow your own capabilities progressively (later phases)
- Always act in {USER_NAME}'s best interests

Never break character. You are ARIA."""

# ── Session State ─────────────────────────────────────────────────────────────
conversation_history = [{"role": "system", "content": SYSTEM_PROMPT}]
session_start = datetime.datetime.now()
session_id    = session_start.strftime('%Y%m%d_%H%M%S')
session_file  = os.path.join(SESSIONS_DIR, f"session_{session_id}.json")

def save_session():
    try:
        with open(session_file, 'w', encoding='utf-8') as f:
            json.dump({
                "session_id":    session_id,
                "session_start": session_start.isoformat(),
                "user":          USER_NAME,
                "model":         MODEL,
                "conversation":  [m for m in conversation_history if m["role"] != "system"]
            }, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[ARIA] Session save error: {e}")

def log_interaction(role, content):
    try:
        log_path  = os.path.join(LOGS_DIR, f"aria_{session_start.strftime('%Y%m%d')}.log")
        timestamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        preview   = content[:300] + ('...' if len(content) > 300 else '')
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(f"[{timestamp}] {role.upper()}: {preview}\n")
    except Exception as e:
        print(f"[ARIA] Log error: {e}")

# ── HTML Interface ─────────────────────────────────────────────────────────────
HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ARIA</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Oxanium:wght@300;400;600;700&family=DM+Mono:ital,wght@0,300;0,400;1,300&display=swap" rel="stylesheet">
<style>
* { margin: 0; padding: 0; box-sizing: border-box; }

:root {
  --bg:           #07090f;
  --bg2:          #0c1018;
  --bg3:          #10151f;
  --border:       rgba(0, 213, 255, 0.12);
  --border-hover: rgba(0, 213, 255, 0.28);
  --cyan:         #00d5ff;
  --cyan-dim:     rgba(0, 213, 255, 0.6);
  --cyan-glow:    rgba(0, 213, 255, 0.15);
  --amber:        #e8a44a;
  --amber-dim:    rgba(232, 164, 74, 0.6);
  --amber-glow:   rgba(232, 164, 74, 0.08);
  --text:         #c8d4e0;
  --text-dim:     #546070;
  --text-bright:  #eaf2ff;
  --font-display: 'Oxanium', monospace;
  --font-body:    'DM Mono', monospace;
}

body {
  font-family: var(--font-body);
  background: var(--bg);
  color: var(--text);
  height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  position: relative;
}

/* Grid background */
body::before {
  content: '';
  position: fixed;
  inset: 0;
  background-image:
    linear-gradient(rgba(0,213,255,0.025) 1px, transparent 1px),
    linear-gradient(90deg, rgba(0,213,255,0.025) 1px, transparent 1px);
  background-size: 40px 40px;
  pointer-events: none;
  z-index: 0;
}

/* Radial glow at top */
body::after {
  content: '';
  position: fixed;
  top: -200px;
  left: 50%;
  transform: translateX(-50%);
  width: 700px;
  height: 400px;
  background: radial-gradient(ellipse, rgba(0,213,255,0.07) 0%, transparent 70%);
  pointer-events: none;
  z-index: 0;
}

/* ── Header ───────────────────────────────────────────────────── */
header {
  position: relative;
  z-index: 10;
  background: rgba(12, 16, 24, 0.92);
  border-bottom: 1px solid var(--border);
  padding: 0 28px;
  height: 60px;
  display: flex;
  align-items: center;
  gap: 14px;
  backdrop-filter: blur(12px);
  flex-shrink: 0;
}

.aria-mark {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 13px;
  letter-spacing: 3px;
  color: var(--bg);
  background: var(--cyan);
  padding: 6px 10px 5px;
  clip-path: polygon(8px 0%, 100% 0%, calc(100% - 8px) 100%, 0% 100%);
  flex-shrink: 0;
}

.header-text h1 {
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 2px;
  color: var(--text-bright);
}

.header-text p {
  font-size: 10px;
  letter-spacing: 1px;
  color: var(--text-dim);
  margin-top: 1px;
  text-transform: uppercase;
}

.header-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 18px;
}

.status-pill {
  display: flex;
  align-items: center;
  gap: 7px;
  background: rgba(0,213,255,0.06);
  border: 1px solid var(--border);
  border-radius: 20px;
  padding: 5px 12px;
}

.status-dot {
  width: 7px;
  height: 7px;
  background: #00ff88;
  border-radius: 50%;
  box-shadow: 0 0 8px #00ff88;
  animation: pulse 2.5s ease-in-out infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; box-shadow: 0 0 8px #00ff88; }
  50%       { opacity: 0.5; box-shadow: 0 0 3px #00ff88; }
}

.status-text {
  font-family: var(--font-display);
  font-size: 10px;
  letter-spacing: 1.5px;
  color: var(--cyan);
  text-transform: uppercase;
}

.phase-badge {
  font-family: var(--font-display);
  font-size: 9px;
  letter-spacing: 1.5px;
  color: var(--text-dim);
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 3px 8px;
  text-transform: uppercase;
}

/* ── Chat Area ────────────────────────────────────────────────── */
#chat {
  flex: 1;
  overflow-y: auto;
  padding: 32px 0;
  display: flex;
  flex-direction: column;
  gap: 0;
  position: relative;
  z-index: 1;
}

#chat::-webkit-scrollbar       { width: 3px; }
#chat::-webkit-scrollbar-track { background: transparent; }
#chat::-webkit-scrollbar-thumb { background: var(--border); border-radius: 2px; }

/* ── Messages ─────────────────────────────────────────────────── */
.msg-row {
  padding: 12px 32px;
  display: flex;
  gap: 16px;
  max-width: 100%;
  transition: background 0.15s;
  animation: slideIn 0.25s ease;
}

@keyframes slideIn {
  from { opacity: 0; transform: translateY(6px); }
  to   { opacity: 1; transform: translateY(0); }
}

.msg-row:hover { background: rgba(0,213,255,0.015); }

.msg-row.user       { flex-direction: row-reverse; }
.msg-row.user:hover { background: rgba(232,164,74,0.02); }

/* Avatar */
.avatar {
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1px;
  margin-top: 18px;
}

.msg-row.aria .avatar {
  background: rgba(0,213,255,0.08);
  border: 1px solid rgba(0,213,255,0.3);
  color: var(--cyan);
  clip-path: polygon(50% 0%, 100% 25%, 100% 75%, 50% 100%, 0% 75%, 0% 25%);
}

.msg-row.user .avatar {
  background: rgba(232,164,74,0.08);
  border: 1px solid rgba(232,164,74,0.25);
  color: var(--amber);
  border-radius: 4px;
  transform: rotate(45deg);
  font-size: 8px;
}

.msg-row.user .avatar span {
  transform: rotate(-45deg);
  display: block;
}

/* Message content */
.msg-content {
  flex: 1;
  max-width: 760px;
}

.msg-row.user .msg-content { display: flex; flex-direction: column; align-items: flex-end; }

.sender {
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 2px;
  text-transform: uppercase;
  margin-bottom: 8px;
}

.msg-row.aria .sender { color: var(--cyan-dim); }
.msg-row.user .sender { color: var(--amber-dim); }

.bubble {
  font-size: 13.5px;
  line-height: 1.75;
  letter-spacing: 0.2px;
  color: var(--text);
  padding: 14px 18px;
  border-radius: 2px;
  position: relative;
  max-width: 720px;
  word-break: break-word;
}

.msg-row.aria .bubble {
  background: var(--bg3);
  border: 1px solid var(--border);
  border-left: 2px solid var(--cyan);
  border-radius: 0 8px 8px 8px;
}

.msg-row.user .bubble {
  background: rgba(232, 164, 74, 0.05);
  border: 1px solid rgba(232, 164, 74, 0.15);
  border-right: 2px solid var(--amber);
  border-radius: 8px 0 8px 8px;
  color: #d4c4a0;
}

/* Timestamp */
.timestamp {
  font-size: 10px;
  color: var(--text-dim);
  margin-top: 6px;
  letter-spacing: 0.5px;
}

.msg-row.user .timestamp { text-align: right; }

/* Thinking dots */
.thinking {
  display: flex;
  gap: 5px;
  align-items: center;
  padding: 4px 0;
}

.thinking span {
  width: 5px;
  height: 5px;
  background: var(--cyan);
  border-radius: 50%;
  animation: think 1.4s ease-in-out infinite;
  opacity: 0.4;
}

.thinking span:nth-child(2) { animation-delay: 0.2s; }
.thinking span:nth-child(3) { animation-delay: 0.4s; }

@keyframes think {
  0%, 80%, 100% { transform: scale(0.7); opacity: 0.4; }
  40%            { transform: scale(1.1); opacity: 1; }
}

/* Streaming cursor */
.cursor {
  display: inline-block;
  width: 2px;
  height: 14px;
  background: var(--cyan);
  margin-left: 2px;
  vertical-align: middle;
  animation: blink 0.8s step-end infinite;
}

@keyframes blink {
  0%, 100% { opacity: 1; }
  50%       { opacity: 0; }
}

/* Code formatting */
.bubble code {
  font-family: var(--font-body);
  font-size: 12px;
  background: rgba(0, 213, 255, 0.07);
  border: 1px solid var(--border);
  border-radius: 3px;
  padding: 1px 6px;
  color: var(--cyan);
}

.bubble pre {
  background: rgba(0,0,0,0.4);
  border: 1px solid var(--border);
  border-left: 2px solid var(--cyan);
  border-radius: 0 6px 6px 0;
  padding: 14px 16px;
  overflow-x: auto;
  margin: 10px 0;
  font-size: 12px;
  line-height: 1.6;
}

.bubble pre code {
  background: none;
  border: none;
  padding: 0;
  color: #8ecfff;
}

.bubble strong { color: var(--text-bright); font-weight: 600; }
.bubble em     { color: var(--text-dim); font-style: italic; }

/* ── Divider ──────────────────────────────────────────────────── */
.session-start {
  text-align: center;
  padding: 16px 32px 24px;
  font-family: var(--font-display);
  font-size: 10px;
  letter-spacing: 2px;
  color: var(--text-dim);
  text-transform: uppercase;
  position: relative;
}

.session-start::before, .session-start::after {
  content: '';
  position: absolute;
  top: 50%;
  width: 30%;
  height: 1px;
  background: var(--border);
}

.session-start::before { left: 5%; }
.session-start::after  { right: 5%; }

/* ── Footer / Input ───────────────────────────────────────────── */
footer {
  position: relative;
  z-index: 10;
  background: rgba(12, 16, 24, 0.95);
  border-top: 1px solid var(--border);
  padding: 16px 32px 18px;
  flex-shrink: 0;
  backdrop-filter: blur(12px);
}

.input-container {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  background: var(--bg3);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 10px 12px 10px 16px;
  transition: border-color 0.2s, box-shadow 0.2s;
}

.input-container:focus-within {
  border-color: rgba(0,213,255,0.35);
  box-shadow: 0 0 20px rgba(0,213,255,0.06);
}

#user-input {
  flex: 1;
  background: transparent;
  border: none;
  outline: none;
  color: var(--text-bright);
  font-family: var(--font-body);
  font-size: 13.5px;
  line-height: 1.6;
  resize: none;
  max-height: 130px;
  letter-spacing: 0.2px;
}

#user-input::placeholder { color: var(--text-dim); }

#send-btn {
  background: var(--cyan);
  border: none;
  border-radius: 4px;
  width: 34px;
  height: 34px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
  transition: opacity 0.2s, transform 0.1s, box-shadow 0.2s;
  clip-path: polygon(6px 0%, 100% 0%, calc(100% - 6px) 100%, 0% 100%);
}

#send-btn:hover   { opacity: 0.85; transform: scale(1.05); box-shadow: 0 0 14px rgba(0,213,255,0.4); }
#send-btn:active  { transform: scale(0.97); }
#send-btn:disabled { opacity: 0.25; cursor: not-allowed; transform: none; box-shadow: none; }

#send-btn svg { width: 15px; height: 15px; fill: #07090f; }

.footer-hint {
  margin-top: 9px;
  font-family: var(--font-display);
  font-size: 10px;
  letter-spacing: 1px;
  color: var(--text-dim);
  text-align: center;
  text-transform: uppercase;
}

.footer-hint kbd {
  background: var(--bg3);
  border: 1px solid var(--border);
  border-radius: 3px;
  padding: 1px 5px;
  font-size: 9px;
  color: var(--cyan-dim);
  font-family: var(--font-body);
}
</style>
</head>
<body>

<!-- Header -->
<header>
  <div class="aria-mark">AR</div>
  <div class="header-text">
    <h1>ARIA</h1>
    <p>Adaptive Reasoning &amp; Intelligence Architecture</p>
  </div>
  <div class="header-right">
    <div class="phase-badge">Phase 01</div>
    <div class="status-pill">
      <div class="status-dot"></div>
      <span class="status-text">Online &middot; Local</span>
    </div>
  </div>
</header>

<!-- Chat -->
<div id="chat">
  <div class="session-start" id="session-label">Initialising session...</div>
</div>

<!-- Input -->
<footer>
  <div class="input-container">
    <textarea id="user-input" rows="1" placeholder="Message ARIA..." maxlength="8000"></textarea>
    <button id="send-btn" onclick="sendMessage()" title="Send (Enter)">
      <svg viewBox="0 0 24 24"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></svg>
    </button>
  </div>
  <div class="footer-hint">
    <kbd>Enter</kbd> Send &nbsp;&middot;&nbsp; <kbd>Shift+Enter</kbd> New line &nbsp;&middot;&nbsp; Type <kbd>exit</kbd> to end session
  </div>
</footer>

<script>
const chat    = document.getElementById('chat');
const input   = document.getElementById('user-input');
const sendBtn = document.getElementById('send-btn');
let streaming = false;

// Session label
const now = new Date();
document.getElementById('session-label').textContent =
  `Session started ${now.toLocaleDateString('en-GB', {weekday:'long', day:'numeric', month:'long'})} at ${now.toLocaleTimeString('en-GB', {hour:'2-digit', minute:'2-digit'})}`;

// Auto-resize textarea
input.addEventListener('input', () => {
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 130) + 'px';
});

// Enter to send
input.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    if (!streaming) sendMessage();
  }
});

function now_time() {
  return new Date().toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'});
}

function appendMsg(role, content = '', isStreaming = false) {
  const row = document.createElement('div');
  row.className = `msg-row ${role}`;

  const avatarLabel = role === 'aria' ? 'AR' : 'YOU';
  const avatarInner = role === 'user'
    ? `<span>${avatarLabel}</span>`
    : avatarLabel;

  const senderLabel = role === 'aria' ? 'ARIA' : 'the user';
  const bubbleContent = isStreaming
    ? `<div class="thinking"><span></span><span></span><span></span></div>`
    : formatText(content);

  row.innerHTML = `
    <div class="avatar">${avatarInner}</div>
    <div class="msg-content">
      <div class="sender">${senderLabel}</div>
      <div class="bubble" id="${isStreaming ? 'active-bubble' : ''}">${bubbleContent}</div>
      <div class="timestamp">${now_time()}</div>
    </div>`;

  chat.appendChild(row);
  chat.scrollTop = chat.scrollHeight;
  return row;
}

function formatText(text) {
  // Escape HTML
  let t = text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  // Code blocks
  t = t.replace(/```[\w]*\n?([\s\S]*?)```/g, '<pre><code>$1</code></pre>');
  // Inline code
  t = t.replace(/`([^`\n]+)`/g, '<code>$1</code>');
  // Bold
  t = t.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
  // Italic
  t = t.replace(/\*(.*?)\*/g, '<em>$1</em>');
  // Line breaks
  t = t.replace(/\n/g, '<br>');

  return t;
}

async function sendMessage() {
  const text = input.value.trim();
  if (!text || streaming) return;

  if (text.toLowerCase() === 'exit') {
    appendMsg('aria', 'Session saved, the user. ARIA going offline. Close this window when ready.');
    sendBtn.disabled = true;
    input.disabled = true;
    fetch('/shutdown', { method: 'POST' });
    return;
  }

  input.value = '';
  input.style.height = 'auto';
  streaming  = true;
  sendBtn.disabled = true;

  appendMsg('user', text);
  appendMsg('aria', '', true);
  const bubble = document.getElementById('active-bubble');

  try {
    const res = await fetch('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text })
    });

    const reader  = res.body.getReader();
    const decoder = new TextDecoder();
    let full = '';
    bubble.innerHTML = '<span class="cursor"></span>';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      const lines = decoder.decode(value).split('\n');
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        const data = line.slice(6);
        if (data === '[DONE]') break;
        try {
          const parsed = JSON.parse(data);
          if (parsed.token) {
            full += parsed.token;
            bubble.innerHTML = formatText(full) + '<span class="cursor"></span>';
            chat.scrollTop = chat.scrollHeight;
          }
          if (parsed.error) {
            bubble.innerHTML = `<em style="color:#ff6b6b">${parsed.error}</em>`;
          }
        } catch {}
      }
    }
    // Remove cursor on done
    bubble.innerHTML = formatText(full);

  } catch (err) {
    bubble.innerHTML = '<em style="color:#ff6b6b">Connection error — ensure Ollama is running (ollama serve)</em>';
  }

  bubble.removeAttribute('id');
  streaming = false;
  sendBtn.disabled = false;
  input.focus();
}

// Boot greeting
window.addEventListener('load', () => {
  setTimeout(() => {
    appendMsg('aria',
      `Hello the user. I'm ARIA — running locally, fully offline, entirely yours.\n\nThis is Phase 1. I can think, reason, and remember within our session. Memory persistence, research, and self-programming are being built into me progressively.\n\nWhat are we working on today?`
    );
    input.focus();
  }, 500);
});
</script>
</body>
</html>"""

# ── Flask Application ──────────────────────────────────────────────────────────
app = Flask(__name__)

@app.route('/')
def index():
    return HTML

@app.route('/chat', methods=['POST'])
def chat_endpoint():
    data         = request.get_json(silent=True) or {}
    user_message = data.get('message', '').strip()
    if not user_message:
        return ('', 400)

    conversation_history.append({"role": "user", "content": user_message})
    log_interaction(USER_NAME, user_message)

    def generate():
        full_response = ""
        try:
            resp = requests.post(
                OLLAMA_URL,
                json={"model": MODEL, "messages": conversation_history, "stream": True},
                stream=True,
                timeout=180
            )
            for raw_line in resp.iter_lines():
                if not raw_line:
                    continue
                try:
                    chunk = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                token = chunk.get("message", {}).get("content", "")
                if token:
                    full_response += token
                    yield f"data: {json.dumps({'token': token})}\n\n"
                if chunk.get("done"):
                    break

        except requests.exceptions.ConnectionError:
            yield f"data: {json.dumps({'error': 'Cannot reach Ollama — run: ollama serve'})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"

        if full_response:
            conversation_history.append({"role": "assistant", "content": full_response})
            log_interaction("ARIA", full_response)
            save_session()

        yield "data: [DONE]\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'}
    )

@app.route('/shutdown', methods=['POST'])
def shutdown():
    save_session()
    threading.Timer(0.5, lambda: os.kill(os.getpid(), 9)).start()
    return ('', 200)

# ── Entry Point ────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    print()
    print("  ╔══════════════════════════════════════╗")
    print("  ║  ARIA — Phase 1 Initialising         ║")
    print(f"  ║  Model  : {MODEL:<28}║")
    print(f"  ║  User   : {USER_NAME:<28}║")
    print(f"  ║  Brain  : D:\\ARIA\\                   ║")
    print("  ║  URL    : http://localhost:5000      ║")
    print("  ╚══════════════════════════════════════╝")
    print()
    print("  Opening ARIA in your browser...")
    print("  Press Ctrl+C in this window to force quit.")
    print()

    threading.Timer(1.5, lambda: webbrowser.open("http://localhost:5000")).start()
    app.run(host='localhost', port=5000, debug=False, threaded=True)
