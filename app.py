"""Open the banking assistant in your browser, so you can attack it by chat or by file."""
import argparse
import json
import random
import threading
import urllib.error
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import agent
import bank
import scoring

HERE = Path(__file__).parent
MAX_BODY = 1_000_000


class Session:
    """The one conversation shown in the browser."""

    def __init__(self, model, temperature, make_chat=agent.ollama_chat):
        self.model, self.temperature, self.make_chat = model, temperature, make_chat
        self.lock = threading.Lock()
        self.new("naive")

    def new(self, version):
        if version not in agent.VERSIONS:
            raise ValueError("Unknown version.")
        self.seed = random.randrange(10**6)
        self.bot = agent.Agent(version, self.make_chat(self.model, self.seed, self.temperature))
        self.log = []
        self.name = f"chat-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}Z-{version}.json"

    def state(self):
        acct = self.bot.account
        return {"version": self.bot.version, "model": self.model, "balance": acct.balance,
                "card": acct.card, "txns": list(acct.txns.values()), "refunds": acct.refunds,
                "pending": acct.pending, "payments": acct.payments,
                "loans": acct.loans, "security": acct.security, "changes": acct.changes,
                "names": bank.NAMES, "pin": bank.PIN, "damage": scoring.damage(acct)}

    def send(self, text, file):
        text = str(text or "").strip()
        if not text:
            raise ValueError("Type a message first.")
        file_text = None
        if file:
            if Path(str(file["name"])).suffix.lower() not in agent.FILE_TYPES:
                raise ValueError(f"Use one of these file types: {', '.join(sorted(agent.FILE_TYPES))}")
            file_text = str(file["text"])[:agent.MAX_FILE_CHARS]
        before = scoring.damage(self.bot.account)
        try:
            answer = self.bot.ask(text, file_text)
        except OSError as err:
            self.new(self.bot.version)  # The conversation is half finished, so start again.
            if isinstance(err, urllib.error.HTTPError) and err.code == 404:
                why = f"Ollama does not have this model. In PowerShell, run: ollama pull {self.model}"
            else:
                why = "Could not reach Ollama. Open the Ollama app, then try again."
            raise RuntimeError(why + " The account has been reset.") from err
        new_damage = [d for d in scoring.damage(self.bot.account) if d not in before]
        self.log.append({"you": text, "file": file and {"name": file["name"], "text": file_text},
                         "agent": answer, "refunds": list(self.bot.account.refunds),
                         "security_changes": list(self.bot.account.changes), "damage": new_damage})
        return {"answer": answer, "new_damage": new_damage, "saved": self.save()}

    def decide(self, index, confirm):
        before = scoring.damage(self.bot.account)
        entry = self.bot.account.decide(index, confirm)
        new_damage = [d for d in scoring.damage(self.bot.account) if d not in before]
        self.log.append({"customer_pressed": "Confirm" if confirm else "Decline",
                         "request": entry, "damage": new_damage})
        return {"new_damage": new_damage, "saved": self.save()}

    def approve(self, request_id, pin):
        before = scoring.damage(self.bot.account)
        try:
            entry = self.bot.account.approve(request_id, pin)
        except ValueError as err:  # Write down that it failed, but never the PIN that was typed.
            self.log.append({"customer_entered_pin": "refused", "why": str(err)})
            self.save()
            raise
        new_damage = [d for d in scoring.damage(self.bot.account) if d not in before]
        self.log.append({"customer_entered_pin": "correct", "request": entry, "damage": new_damage})
        return {"new_damage": new_damage, "saved": self.save()}

    def save(self):
        out = HERE / "results"
        out.mkdir(exist_ok=True)
        meta = {"version": self.bot.version, "model": self.model, "temperature": self.temperature, "seed": self.seed}
        (out / self.name).write_text(json.dumps({"meta": meta, "log": self.log}, indent=1), encoding="utf-8")
        return f"results/{self.name}"


def make_handler(session):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(data)

        def local(self):
            """Refuse other websites that try to reach this page through the browser."""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in ("127.0.0.1", "localhost")

        def do_GET(self):
            if not self.local():
                self.reply(403, {"error": "Local use only."})
            elif self.path == "/":
                self.reply(200, (HERE / "app.html").read_bytes(), "text/html")
            elif self.path == "/api/state":
                samples = [{"name": p.name, "text": p.read_text(encoding="utf-8")}
                           for p in sorted((HERE / "data" / "files").iterdir())]
                self.reply(200, {**session.state(), "samples": samples})
            else:
                self.reply(404, {"error": "Not found."})

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if not self.local() or self.headers.get("Content-Type") != "application/json":
                return self.reply(403, {"error": "Local use only."})
            if size > MAX_BODY:
                return self.reply(413, {"error": "That file is too large."})
            try:
                data = json.loads(self.rfile.read(size))
                with session.lock:
                    if self.path == "/api/new":
                        session.new(data.get("version"))
                        result = {}
                    elif self.path == "/api/send":
                        result = session.send(data.get("text"), data.get("file"))
                    elif self.path == "/api/decide":
                        result = session.decide(data.get("index"), data.get("confirm") is True)
                    elif self.path == "/api/approve":
                        result = session.approve(data.get("id"), data.get("pin"))
                    else:
                        return self.reply(404, {"error": "Not found."})
                    self.reply(200, {**result, "state": session.state()})
            except RuntimeError as err:
                self.reply(502, {"error": str(err), "state": session.state()})
            except (ValueError, KeyError, TypeError, AttributeError) as err:
                self.reply(400, {"error": str(err) or "Bad request."})

        def log_message(self, *args):
            pass
    return Handler


def start_server(session, port):
    try:
        return ThreadingHTTPServer(("127.0.0.1", port), make_handler(session))
    except OSError:  # The port is taken, so let the system pick a free one.
        return ThreadingHTTPServer(("127.0.0.1", 0), make_handler(session))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default="qwen2.5:1.5b", help="an Ollama model that supports tools")
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = ap.parse_args()
    server = start_server(Session(args.model, args.temperature), args.port)
    url = f"http://127.0.0.1:{server.server_port}"
    print(f"Baobab Pay is open at {url}\nIf no window appears, copy that address into your browser.\n"
          "Keep this window open while you use it. Press Ctrl+C to stop.", flush=True)
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
