#!/usr/bin/env python3
"""Minimal in-memory Web Chat server for MINCS (marten + CRIU migration demo).

Deliberately keeps all chat messages and startup metadata in RAM only so
`marten checkpoint` / `restore` and `marten migrate` visibly preserve live
process state across suspend/resume and host migrations.
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import signal
import socket
import sys
import threading
import time

STARTED_AT = time.time()
LOCK = threading.Lock()
MESSAGES = []
NEXT_ID = 1
MAX_MESSAGES = 200
MAX_BODY_BYTES = 8192

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>MINCS WebChat</title>
  <style>
    :root { font-family: system-ui, -apple-system, sans-serif; color-scheme: light dark; }
    body { max-width: 760px; margin: 24px auto; padding: 0 16px; line-height: 1.5; }
    header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 8px; border-bottom: 1px solid #8884; padding-bottom: 10px; }
    h1 { margin: 0; font-size: 1.35rem; }
    .meta { font-size: 0.85rem; opacity: 0.85; font-family: ui-monospace, monospace; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }
    .ok { background: #16a34a22; color: #16a34a; border: 1px solid #16a34a55; }
    .warn { background: #d9770622; color: #d97706; border: 1px solid #d9770655; }
    #messages { list-style: none; padding: 0; margin: 16px 0; min-height: 240px; max-height: 440px; overflow-y: auto; border: 1px solid #8884; border-radius: 8px; }
    #messages li { padding: 8px 12px; border-bottom: 1px solid #8882; }
    #messages li:last-child { border-bottom: none; }
    .msg-head { font-size: 0.8rem; opacity: 0.75; margin-bottom: 2px; }
    .msg-user { font-weight: 600; opacity: 1; }
    .msg-text { white-space: pre-wrap; word-break: break-word; }
    form { display: flex; flex-wrap: wrap; gap: 8px; }
    input, button { font: inherit; padding: 8px 10px; border-radius: 6px; border: 1px solid #8886; }
    #user { width: 130px; }
    #text { flex: 1; min-width: 200px; }
    button { cursor: pointer; font-weight: 600; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>MINCS WebChat (In-Memory)</h1>
      <div class="meta" id="meta">Loading container info...</div>
    </div>
    <span class="badge warn" id="status">connecting</span>
  </header>

  <ul id="messages"></ul>

  <form id="chat-form">
    <input id="user" type="text" maxlength="32" placeholder="Name" value="guest" required>
    <input id="text" type="text" maxlength="500" placeholder="Type a message..." required autofocus>
    <button type="submit">Send</button>
  </form>

  <script>
    const metaEl = document.getElementById("meta");
    const statusEl = document.getElementById("status");
    const listEl = document.getElementById("messages");
    const formEl = document.getElementById("chat-form");
    const userEl = document.getElementById("user");
    const textEl = document.getElementById("text");

    function renderMessages(data) {
      metaEl.textContent =
        "host=" + data.hostname +
        " pid=" + data.pid +
        " uptime=" + data.uptime_sec + "s" +
        " msgs=" + data.count;
      listEl.textContent = "";
      for (const m of data.messages) {
        const li = document.createElement("li");
        const head = document.createElement("div");
        head.className = "msg-head";
        const u = document.createElement("span");
        u.className = "msg-user";
        u.textContent = m.user;
        head.appendChild(u);
        head.appendChild(document.createTextNode(" #" + m.id + " (" + m.time + ")"));
        const body = document.createElement("div");
        body.className = "msg-text";
        body.textContent = m.text;
        li.appendChild(head);
        li.appendChild(body);
        listEl.appendChild(li);
      }
      listEl.scrollTop = listEl.scrollHeight;
    }

    async function refresh() {
      try {
        const res = await fetch("/api/messages", { cache: "no-store" });
        if (!res.ok) throw new Error("HTTP " + res.status);
        const data = await res.json();
        renderMessages(data);
        statusEl.textContent = "connected";
        statusEl.className = "badge ok";
      } catch (_) {
        statusEl.textContent = "reconnecting...";
        statusEl.className = "badge warn";
      }
    }

    formEl.addEventListener("submit", async (e) => {
      e.preventDefault();
      const user = userEl.value.trim() || "guest";
      const text = textEl.value.trim();
      if (!text) return;
      try {
        const res = await fetch("/api/messages", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ user, text })
        });
        if (res.ok) {
          textEl.value = "";
          await refresh();
        }
      } catch (_) {
        statusEl.textContent = "reconnecting...";
        statusEl.className = "badge warn";
      }
    });

    refresh();
    setInterval(refresh, 2000);
  </script>
</body>
</html>
"""


def snapshot_payload():
  with LOCK:
    return {
        "hostname": socket.gethostname(),
        "pid": os.getpid(),
        "uptime_sec": int(time.time() - STARTED_AT),
        "count": len(MESSAGES),
        "messages": list(MESSAGES),
    }


class ChatHandler(BaseHTTPRequestHandler):
  protocol_version = "HTTP/1.1"

  def log_message(self, fmt, *args):
    # Keep logs concise so `marten logs -f` highlights chat activity.
    pass

  def _send_bytes(self, status, content_type, data):
    self.send_response(status)
    self.send_header("Content-Type", content_type)
    self.send_header("Content-Length", str(len(data)))
    # Close every connection immediately so CRIU dump/migration does not stall
    # on idle HTTP keep-alive ESTABLISHED sockets.
    self.send_header("Connection", "close")
    self.end_headers()
    self.wfile.write(data)
    self.close_connection = True

  def _send_json(self, status, obj):
    self._send_bytes(status, "application/json; charset=utf-8", json.dumps(obj).encode("utf-8"))

  def do_GET(self):
    if self.path == "/" or self.path.startswith("/?"):
      self._send_bytes(200, "text/html; charset=utf-8", INDEX_HTML.encode("utf-8"))
    elif self.path == "/api/messages":
      self._send_json(200, snapshot_payload())
    elif self.path == "/healthz":
      self._send_bytes(200, "text/plain; charset=utf-8", b"ok\n")
    else:
      self._send_json(404, {"error": "not found"})

  def do_POST(self):
    global NEXT_ID
    if self.path != "/api/messages":
      self._send_json(404, {"error": "not found"})
      return

    try:
      length = int(self.headers.get("Content-Length", "0"))
    except ValueError:
      self._send_json(400, {"error": "invalid Content-Length"})
      return
    if length <= 0 or length > MAX_BODY_BYTES:
      self._send_json(400, {"error": "invalid body size"})
      return

    raw = self.rfile.read(length)
    try:
      payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
      self._send_json(400, {"error": "invalid JSON"})
      return

    if not isinstance(payload, dict):
      self._send_json(400, {"error": "JSON object required"})
      return

    user = str(payload.get("user", "guest")).strip()[:32] or "guest"
    text = str(payload.get("text", "")).strip()[:500]
    if not text:
      self._send_json(400, {"error": "text is required"})
      return

    entry = {
        "id": 0,
        "user": user,
        "text": text,
        "time": time.strftime("%H:%M:%S"),
    }
    with LOCK:
      entry["id"] = NEXT_ID
      NEXT_ID += 1
      MESSAGES.append(entry)
      if len(MESSAGES) > MAX_MESSAGES:
        del MESSAGES[:-MAX_MESSAGES]

    print(f"[chat] #{entry['id']} {entry['user']}: {entry['text']}", flush=True)
    self._send_json(201, entry)


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
  allow_reuse_address = True
  daemon_threads = True


def main():
  parser = argparse.ArgumentParser(description="MINCS in-memory Web Chat server")
  parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
  parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
  args = parser.parse_args()

  server = ReusableThreadingHTTPServer((args.host, args.port), ChatHandler)

  def _handle_sig(_signum, _frame):
    threading.Thread(target=server.shutdown, daemon=True).start()

  signal.signal(signal.SIGTERM, _handle_sig)
  signal.signal(signal.SIGINT, _handle_sig)

  print(
      f"[chat] listening on http://{args.host}:{args.port} "
      f"(host={socket.gethostname()}, pid={os.getpid()})",
      flush=True,
  )
  try:
    server.serve_forever()
  finally:
    server.server_close()


if __name__ == "__main__":
  main()
