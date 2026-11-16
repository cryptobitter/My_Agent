"""Zero-dependency Web UI for my-agent.

Provides a modern, ChatGPT-like browser interface:
- Real-time chat bubbles and formatted code rendering
- Sidebar session history, '+ New Chat', and session switching (SQLite)
- Built-in Workspace file browser with live inspection and 1-click downloads
- Model provider selector (Groq, Ollama, Gemini)
- One-click Google Drive Cloud Sync button
- Zero extra dependencies (built using Python's standard library http.server)
"""

from datetime import datetime
import json
import logging
from pathlib import Path
import sys
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
import webbrowser

from agent.cloud_sync import sync_all
from agent.config import (
    BASE_DIR,
    GEMINI_API_KEY,
    GROQ_API_KEY,
    LLM_PROVIDER,
    OLLAMA_MODEL,
    WORKSPACE_DIR,
)
from agent.loop import run_agent
from agent.memory import clear_session, get_history, list_sessions

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("web_ui")

PORT = 5000


HTML_CONTENT = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>my-agent | Autonomous AI Workspace</title>
  <style>
    :root {
      --bg: #0f172a;
      --sidebar-bg: #1e293b;
      --card-bg: #334155;
      --text: #f8fafc;
      --text-muted: #94a3b8;
      --primary: #3b82f6;
      --primary-hover: #2563eb;
      --user-msg: #1e3a8a;
      --agent-msg: #1e293b;
      --border: #475569;
      --accent-green: #10b981;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { display: flex; height: 100vh; background: var(--bg); color: var(--text); overflow: hidden; }

    /* SIDEBAR */
    #sidebar {
      width: 320px;
      background: var(--sidebar-bg);
      border-right: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      padding: 16px;
      gap: 16px;
    }
    .brand { font-size: 1.15rem; font-weight: 700; display: flex; align-items: center; gap: 8px; color: #60a5fa; }
    .btn {
      background: var(--primary);
      color: white;
      border: none;
      padding: 10px 14px;
      border-radius: 8px;
      cursor: pointer;
      font-weight: 600;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      transition: background 0.15s;
    }
    .btn:hover { background: var(--primary-hover); }
    .btn-secondary { background: var(--card-bg); color: var(--text); border: 1px solid var(--border); }
    .btn-secondary:hover { background: var(--border); }
    .btn-success { background: #059669; }
    .btn-success:hover { background: #047857; }

    .sidebar-section { display: flex; flex-direction: column; gap: 8px; }
    .section-title { font-size: 0.75rem; text-transform: uppercase; color: var(--text-muted); font-weight: 700; letter-spacing: 0.5px; }

    .select-box {
      width: 100%;
      background: var(--card-bg);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 8px 10px;
      border-radius: 6px;
      outline: none;
    }

    .scroll-list {
      overflow-y: auto;
      max-height: 180px;
      display: flex;
      flex-direction: column;
      gap: 4px;
      padding-right: 4px;
    }
    .list-item {
      padding: 8px 10px;
      border-radius: 6px;
      background: rgba(255,255,255,0.03);
      border: 1px solid transparent;
      cursor: pointer;
      font-size: 0.85rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .list-item:hover { background: rgba(255,255,255,0.08); border-color: var(--border); }
    .list-item.active { background: #1e3a8a; border-color: #3b82f6; }

    /* CHAT MAIN AREA */
    #main {
      flex: 1;
      display: flex;
      flex-direction: column;
      height: 100vh;
      position: relative;
    }
    #topbar {
      height: 56px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 24px;
      background: var(--sidebar-bg);
    }
    .badge {
      font-size: 0.75rem;
      padding: 4px 10px;
      border-radius: 12px;
      background: #1e3a8a;
      color: #93c5fd;
      border: 1px solid #3b82f6;
    }

    #messages {
      flex: 1;
      overflow-y: auto;
      padding: 24px;
      display: flex;
      flex-direction: column;
      gap: 18px;
    }
    .msg-wrap { display: flex; flex-direction: column; gap: 4px; max-width: 80%; }
    .msg-wrap.user { align-self: flex-end; }
    .msg-wrap.assistant { align-self: flex-start; }
    .msg-meta { font-size: 0.7rem; color: var(--text-muted); }
    .msg-bubble {
      padding: 14px 18px;
      border-radius: 12px;
      line-height: 1.55;
      font-size: 0.95rem;
      white-space: pre-wrap;
      word-break: break-word;
      border: 1px solid var(--border);
    }
    .user .msg-bubble { background: var(--user-msg); border-color: #3b82f6; }
    .assistant .msg-bubble { background: var(--agent-msg); }

    /* CODE BLOCKS */
    pre {
      background: #090d16;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px;
      overflow-x: auto;
      margin: 8px 0;
      font-family: Consolas, "Courier New", monospace;
      font-size: 0.88rem;
      color: #38bdf8;
    }

    /* INPUT BAR */
    #input-bar {
      padding: 16px 24px;
      border-top: 1px solid var(--border);
      background: var(--sidebar-bg);
      display: flex;
      gap: 12px;
    }
    #prompt-input {
      flex: 1;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px 16px;
      color: var(--text);
      font-size: 0.95rem;
      outline: none;
      resize: none;
      height: 48px;
    }
    #prompt-input:focus { border-color: var(--primary); }

    /* TOAST */
    #toast {
      position: fixed;
      bottom: 80px;
      right: 24px;
      background: #059669;
      color: white;
      padding: 12px 18px;
      border-radius: 8px;
      display: none;
      font-size: 0.9rem;
      font-weight: 600;
      box-shadow: 0 4px 12px rgba(0,0,0,0.3);
    }
  </style>
</head>
<body>

  <!-- SIDEBAR -->
  <div id="sidebar">
    <div class="brand">
      <span>🤖</span> my-agent Workspace
    </div>

    <button class="btn" onclick="startNewSession()">+ New Chat</button>

    <!-- MODEL SELECTOR -->
    <div class="sidebar-section">
      <div class="section-title">Active AI Model</div>
      <select id="model-select" class="select-box" onchange="changeModel()">
        <option value="groq">Groq (Ultra-fast gpt-oss-120b)</option>
        <option value="ollama">Ollama (100% Offline qwen2.5-coder)</option>
        <option value="gemini">Gemini (gemini-3.5-flash)</option>
      </select>
    </div>

    <!-- SESSIONS LIST -->
    <div class="sidebar-section" style="flex: 1;">
      <div class="section-title">Chat Sessions (SQLite)</div>
      <div id="sessions-list" class="scroll-list"></div>
    </div>

    <!-- WORKSPACE FILES -->
    <div class="sidebar-section">
      <div class="section-title">Workspace Files</div>
      <div id="files-list" class="scroll-list" style="max-height: 120px;"></div>
    </div>

    <!-- CLOUD SYNC -->
    <button class="btn btn-secondary btn-success" onclick="syncCloud()">
      ☁️ Backup to Google Drive
    </button>
  </div>

  <!-- MAIN CHAT -->
  <div id="main">
    <div id="topbar">
      <div id="session-title" style="font-weight: 600;">Active Session: default</div>
      <div class="badge" id="provider-badge">Provider: Groq</div>
    </div>

    <div id="messages"></div>

    <div id="input-bar">
      <textarea id="prompt-input" placeholder="Type a task, goal, or question... (Enter to send, Shift+Enter for new line)" onkeydown="handleKey(event)"></textarea>
      <button class="btn" id="send-btn" onclick="sendMessage()">Send</button>
    </div>
  </div>

  <div id="toast"></div>

  <script>
    let currentSession = "default";

    async function init() {
      await loadSessions();
      await loadHistory();
      await loadFiles();
    }

    function showToast(msg) {
      const t = document.getElementById("toast");
      t.innerText = msg;
      t.style.display = "block";
      setTimeout(() => { t.style.display = "none"; }, 3500);
    }

    async function loadSessions() {
      const res = await fetch("/api/sessions");
      const sessions = await res.json();
      const container = document.getElementById("sessions-list");
      container.innerHTML = "";

      sessions.forEach(s => {
        const item = document.createElement("div");
        item.className = "list-item" + (s.session_id === currentSession ? " active" : "");
        item.innerHTML = `<span>💬 ${s.session_id}</span><span style="font-size:0.7rem; color:var(--text-muted);">${s.message_count} msgs</span>`;
        item.onclick = () => switchSession(s.session_id);
        container.appendChild(item);
      });
    }

    async function switchSession(sid) {
      currentSession = sid;
      document.getElementById("session-title").innerText = "Active Session: " + sid;
      await loadSessions();
      await loadHistory();
    }

    function startNewSession() {
      const sid = "session_" + Math.random().toString(36).substring(2, 8);
      switchSession(sid);
    }

    async function loadHistory() {
      const res = await fetch("/api/history?session_id=" + encodeURIComponent(currentSession));
      const history = await res.json();
      const container = document.getElementById("messages");
      container.innerHTML = "";

      if (history.length === 0) {
        container.innerHTML = '<div style="color:var(--text-muted); text-align:center; margin-top:80px;">✨ How can I help you today? Ask me to write code, inspect files, or execute tasks.</div>';
        return;
      }

      history.forEach(h => {
        appendMessage(h.role, h.content || JSON.stringify(h.tool_calls || []));
      });
      container.scrollTop = container.scrollHeight;
    }

    function appendMessage(role, text) {
      const container = document.getElementById("messages");
      const wrap = document.createElement("div");
      wrap.className = "msg-wrap " + (role === "user" ? "user" : "assistant");

      const meta = document.createElement("div");
      meta.className = "msg-meta";
      meta.innerText = role === "user" ? "You" : "Agent";

      const bubble = document.createElement("div");
      bubble.className = "msg-bubble";

      // Basic formatting for code fences
      if (text.includes("```")) {
        bubble.innerHTML = formatMarkdown(text);
      } else {
        bubble.innerText = text;
      }

      wrap.appendChild(meta);
      wrap.appendChild(bubble);
      container.appendChild(wrap);
      container.scrollTop = container.scrollHeight;
    }

    function formatMarkdown(text) {
      const parts = text.split(/(```[\\s\\S]*?```)/g);
      return parts.map(part => {
        if (part.startsWith("```") && part.endsWith("```")) {
          const lines = part.slice(3, -3).trim();
          const firstLine = lines.split("\\n")[0];
          const code = lines.substring(firstLine.length).trim();
          return `<pre><code>${escapeHtml(code || lines)}</code></pre>`;
        }
        return escapeHtml(part);
      }).join("");
    }

    function escapeHtml(str) {
      return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }

    async function sendMessage() {
      const input = document.getElementById("prompt-input");
      const text = input.value.trim();
      if (!text) return;

      input.value = "";
      appendMessage("user", text);

      const sendBtn = document.getElementById("send-btn");
      sendBtn.disabled = true;
      sendBtn.innerText = "Thinking...";

      try {
        const provider = document.getElementById("model-select").value;
        const res = await fetch("/api/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ goal: text, session_id: currentSession, provider: provider })
        });
        const data = await res.json();
        appendMessage("assistant", data.reply);
        await loadFiles();
        await loadSessions();
      } catch (err) {
        appendMessage("assistant", "⚠️ Error: " + err.message);
      } finally {
        sendBtn.disabled = false;
        sendBtn.innerText = "Send";
      }
    }

    function handleKey(e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
      }
    }

    async function loadFiles() {
      const res = await fetch("/api/files");
      const files = await res.json();
      const container = document.getElementById("files-list");
      container.innerHTML = "";

      if (files.length === 0) {
        container.innerHTML = '<div style="color:var(--text-muted); font-size:0.8rem;">Workspace empty</div>';
        return;
      }

      files.forEach(f => {
        const item = document.createElement("div");
        item.className = "list-item";
        item.innerHTML = `<span>📄 ${f.name}</span><a href="/api/download?file=${encodeURIComponent(f.name)}" download style="color:#60a5fa; text-decoration:none;">⬇️</a>`;
        container.appendChild(item);
      });
    }

    async function syncCloud() {
      showToast("🔄 Syncing to Google Drive...");
      const res = await fetch("/api/sync", { method: "POST" });
      const data = await res.json();
      if (data.status === "success") {
        showToast("✅ Synced " + data.synced_files.length + " files to Google Drive!");
      } else {
        showToast("⚠️ Cloud folder not reachable");
      }
    }

    function changeModel() {
      const model = document.getElementById("model-select").value.toUpperCase();
      document.getElementById("provider-badge").innerText = "Provider: " + model;
    }

    window.onload = init;
  </script>
</body>
</html>
"""


class AgentHTTPHandler(BaseHTTPRequestHandler):
    """Custom HTTP handler serving the Web UI and JSON API endpoints."""

    def _send_json(self, status: int, data: Any) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_CONTENT.encode("utf-8"))
            return

        if parsed.path == "/api/sessions":
            sessions = list_sessions()
            self._send_json(200, sessions)
            return

        if parsed.path == "/api/history":
            params = urllib.parse.parse_qs(parsed.query)
            session_id = params.get("session_id", ["default"])[0]
            history = get_history(session_id, limit=20)
            self._send_json(200, history)
            return

        if parsed.path == "/api/files":
            files = [
                {"name": f.name, "size": f.stat().st_size}
                for f in WORKSPACE_DIR.iterdir()
                if f.is_file() and f.name != ".gitkeep"
            ]
            self._send_json(200, sorted(files, key=lambda x: x["name"]))
            return

        if parsed.path == "/api/download":
            params = urllib.parse.parse_qs(parsed.query)
            filename = params.get("file", [""])[0]
            target = (WORKSPACE_DIR / filename).resolve()

            if target.is_relative_to(WORKSPACE_DIR.resolve()) and target.is_file():
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
                self.end_headers()
                self.wfile.write(target.read_bytes())
                return

            self._send_json(404, {"error": "File not found"})
            return

        self._send_json(404, {"error": "Endpoint not found"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)

        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            payload = {}

        if parsed.path == "/api/chat":
            goal = payload.get("goal", "").strip()
            session_id = payload.get("session_id", "default")
            provider = payload.get("provider", "groq")

            # Temporarily configure provider if specified
            import agent.config
            prev_provider = agent.config.LLM_PROVIDER
            agent.config.LLM_PROVIDER = provider

            try:
                reply = run_agent(goal=goal, session_id=session_id)
                self._send_json(200, {"reply": reply})
            except Exception as exc:
                logger.exception("Error executing agent via Web UI")
                self._send_json(500, {"error": str(exc)})
            finally:
                agent.config.LLM_PROVIDER = prev_provider
            return

        if parsed.path == "/api/sync":
            res = sync_all()
            self._send_json(200, res)
            return

        if parsed.path == "/api/clear":
            session_id = payload.get("session_id", "default")
            clear_session(session_id)
            self._send_json(200, {"status": "cleared", "session_id": session_id})
            return

        self._send_json(404, {"error": "Endpoint not found"})


def run_server() -> None:
    """Start the web server and open the browser automatically."""
    server_address = ("127.0.0.1", PORT)
    httpd = HTTPServer(server_address, AgentHTTPHandler)

    url = f"http://localhost:{PORT}"
    print("=" * 64)
    print(f" 🚀 my-agent Web UI is running at: {url}")
    print(" Press Ctrl+C in this terminal to stop.")
    print("=" * 64)

    # Automatically launch user's browser
    try:
        webbrowser.open(url)
    except Exception:
        pass

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down web server. Goodbye!")
        httpd.server_close()


if __name__ == "__main__":
    run_server()
