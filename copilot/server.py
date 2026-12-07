"""Loopback-only HTTP server for the zero-build review workspace."""

import json
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from copilot.__main__ import main

    raise SystemExit(main(["server", *sys.argv[1:]]))

from .cases import REASONS
from .evidence import progress_summary
from .ledger import canonical
from .review import PRESET_QUESTIONS, Conflict, ReviewSession


STATIC_DIR = Path(__file__).with_name("static")
STATIC = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
REQUESTS = {
    "open": ({"case_id"}, set()),
    "original": ({"case_id"}, set()),
    "stance": ({"case_id", "decision"}, set()),
    "macro": ({"case_id"}, {"query"}),
    "question": ({"case_id", "question"}, {"config"}),
    "review": ({"case_id", "decision", "reason"}, {"question_reversed"}),
}


class Server(ThreadingHTTPServer):
    address_family = socket.AF_INET

    def __init__(self, port, cases, audit, evidence, run_kind, offline):
        self.cases = cases
        self.audit = audit
        self.evidence = evidence
        self.run_kind = run_kind
        self.offline = offline
        self.sessions = {}
        self.sessions_lock = threading.Lock()
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host

    def handle_error(self, request, client_address):
        # Never emit a traceback that could include request information.
        pass

    def progress(self):
        return progress_summary(self.cases, self.audit, self.evidence)

    def create_session(self):
        with self.sessions_lock:
            now = time.monotonic()
            self.sessions = {token: value for token, value in self.sessions.items() if now - value[0] < 28800}
            if len(self.sessions) >= 128:
                raise Conflict("session_limit")
            token = secrets.token_urlsafe(32)
            session = ReviewSession(self.cases, self.audit, self.evidence, self.run_kind, self.offline)
            self.sessions[token] = (now, session)
            return token

    def find_session(self, token):
        with self.sessions_lock:
            entry = self.sessions.get(token)
            now = time.monotonic()
            if entry is None or now - entry[0] >= 28800:
                raise Conflict("session_required")
            self.sessions[token] = (now, entry[1])
            return entry[1]


class Handler(BaseHTTPRequestHandler):
    server_version = "O1Copilot"
    sys_version = ""

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, format, *args):
        pass

    def reply(self, status, data, mime="application/json"):
        if mime == "application/json":
            data = canonical(data)
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def send_error(self, code, message=None, explain=None):
        self.reply(code, {"error": "invalid_request"})

    def check_host(self):
        return self.headers.get_all("Host") == [self.server.host]

    def do_GET(self):
        if not self.check_host():
            self.reply(403, {"error": "local_origin_required"})
        elif self.path in STATIC:
            filename, mime = STATIC[self.path]
            self.reply(200, (STATIC_DIR / filename).read_bytes(), mime)
        else:
            self.reply(404, {"error": "not_found"})

    def do_POST(self):
        if not self.check_host() or self.headers.get_all("Origin") != [self.server.origin]:
            self.reply(403, {"error": "local_origin_required"})
            return
        kind = self.path[len("/api/"):] if self.path.startswith("/api/") else ""
        if kind not in {"session", "progress", *REQUESTS}:
            self.reply(404, {"error": "not_found"})
            return
        try:
            sizes = self.headers.get_all("Content-Length")
            if (not sizes or len(sizes) != 1 or not sizes[0].isascii() or not sizes[0].isdigit()
                    or not 2 <= int(sizes[0]) <= 12288 or self.headers.get("Transfer-Encoding")
                    or self.headers.get_content_type() != "application/json"):
                raise ValueError
            payload = json.loads(self.rfile.read(int(sizes[0])))
            if not isinstance(payload, dict):
                raise ValueError
            if kind == "session":
                if payload:
                    raise ValueError
                result = dict(
                    token=self.server.create_session(),
                    queue=self.server.cases.queue(),
                    priority_summary=getattr(self.server.cases, "priority_summary", None),
                    presets=list(PRESET_QUESTIONS),
                    progress=self.server.progress(),
                    version=self.server.cases.version,
                    stage=self.server.cases.stage,
                    reasons=REASONS,
                    run_kind=self.server.run_kind,
                    offline=self.server.offline,
                    has_official_data=bool(getattr(self.server.cases, "has_official_data", True)),
                )
            elif kind == "progress":
                if payload:
                    raise ValueError
                self.server.find_session(self.headers.get("X-Review-Session"))
                result = {"progress": self.server.progress()}
            else:
                required, optional = REQUESTS[kind]
                if not required <= payload.keys() <= required | optional or not isinstance(payload["case_id"], str):
                    raise ValueError
                session = self.server.find_session(self.headers.get("X-Review-Session"))
                result = session.apply(kind, payload["case_id"], payload)
                if kind == "review":
                    result["progress"] = self.server.progress()
        except Conflict as error:
            self.reply(409, {"error": str(error)})
            return
        except (ValueError, TypeError, KeyError, RecursionError):
            self.reply(400, {"error": "invalid_request"})
            return
        except Exception:
            self.reply(500, {"error": "local_operation_failed"})
            return
        self.reply(200, result)
