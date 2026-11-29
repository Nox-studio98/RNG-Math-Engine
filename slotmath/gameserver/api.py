"""JSON HTTP API + static frontend, on the standard library (no web framework).

Endpoints
---------
GET  /api/products                       products (game x jurisdiction) available
POST /api/session      {player_id, product_id, age?, client_seed?}
GET  /api/session/<id>                   state, settings, unfinished round (recovery)
POST /api/spin         {session_id, line_bet, request_id}
POST /api/ack          {session_id, round_id}       presentation finished
POST /api/decide       {session_id, round_id, choice}  answer an engine round's decision (pick, gamble, ...)
GET  /api/history?session_id=&limit=     last-game recall
POST /api/seed/rotate  {session_id, client_seed?}   provably fair: reveal + new commitment
GET  /api/seeds?session_id=              revealed seeds
POST /api/demo/deposit {session_id, amount}         demo mode only
GET  /api/default-product                 product served at "/" in single-product mode
GET  /api/par?product=&format=            PAR sheet download (xlsx | csv | json | html | md)

Static
------
GET  /                    built-in lobby (or, in single-product mode, that product's frontend)
GET  /play/<product>/...  the product's own frontend build (built-in UI if it has none)
GET  /sdk/slotmath.js     JavaScript SDK for custom frontends

Production note: put this behind the operator's gateway (TLS, auth tokens,
rate limiting). The session id is a bearer secret.
"""

from __future__ import annotations

import json
import mimetypes
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .service import GameService, ServiceError

FRONTEND = Path(__file__).resolve().parent.parent.parent / "frontend"
MAX_BODY = 64 * 1024


SDK_FILES = ("pf-verify.js", "sdk.js")


def make_handler(service: GameService, frontend: Path = FRONTEND, root_product: str | None = None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "slotmath"
        sys_version = ""

        def log_message(self, fmt, *args):  # quieter default logging
            if getattr(self.server, "verbose", False):
                super().log_message(fmt, *args)

        # -------------------------------------------------------- helpers
        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, obj) -> None:
            self._send(status, json.dumps(obj).encode(), "application/json")

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ServiceError("request too large")
            raw = self.rfile.read(n) if n else b"{}"
            try:
                data = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                raise ServiceError("invalid JSON")
            if not isinstance(data, dict):
                raise ServiceError("JSON object expected")
            return data

        def _handle(self, fn) -> None:
            try:
                status, obj = fn()
                self._json(status, obj)
            except ServiceError as e:
                self._json(e.status, {"error": e.message, "code": e.code})
            except Exception:
                traceback.print_exc()
                self._json(500, {"error": "internal error", "code": "internal"})

        # ---------------------------------------------------------- routes
        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            parts = [p for p in url.path.split("/") if p]
            if parts == ["api", "par"]:
                try:
                    body, ctype, name = service.par(q.get("product", ""), q.get("format", "xlsx"))
                except (ServiceError, ValueError) as e:
                    return self._json(400, {"error": str(e), "code": "bad_request"})
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.end_headers()
                self.wfile.write(body)
                return
            if parts[:1] == ["api"]:
                def route():
                    if parts == ["api", "products"]:
                        return 200, service.list_products()
                    if parts == ["api", "default-product"]:
                        return 200, {"product": root_product}
                    if len(parts) == 3 and parts[1] == "session":
                        return 200, service.session_state(parts[2])
                    if parts == ["api", "history"]:
                        return 200, service.history(q.get("session_id", ""), int(q.get("limit", 20)))
                    if parts == ["api", "seeds"]:
                        return 200, service.revealed_seeds(q.get("session_id", ""))
                    return 404, {"error": "no such endpoint", "code": "not_found"}
                return self._handle(route)
            if parts[:1] == ["sdk"] and parts[1:] == ["slotmath.js"]:
                body = b"\n".join((frontend / f).read_bytes() for f in SDK_FILES)
                return self._send(200, body, "text/javascript")
            if parts[:1] == ["play"] and len(parts) >= 2:
                pid = parts[1]
                if pid not in service.products:
                    return self._send(404, b"unknown product", "text/plain")
                if len(parts) == 2 and not url.path.endswith("/"):
                    self.send_response(301)
                    self.send_header("Location", f"/play/{pid}/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                return self._static(service.frontend_dir(pid) or frontend, "/".join(parts[2:]))
            if root_product and service.frontend_dir(root_product):
                # single-product mode: the custom build owns "/" (absolute asset paths work);
                # anything it does not have falls back to the built-in files
                custom = service.frontend_dir(root_product)
                rel = url.path.lstrip("/")
                if self._file(custom, rel) or not self._file(frontend, rel):
                    return self._static(custom, rel)
            self._static(frontend, url.path.lstrip("/"))

        def do_POST(self):
            parts = [p for p in urlparse(self.path).path.split("/") if p]

            def route():
                b = self._body()
                if parts == ["api", "session"]:
                    age = b.get("age")
                    return 200, service.open_session(str(b.get("player_id", "")), str(b.get("product_id", "")),
                                                     int(age) if age is not None else None, b.get("client_seed"))
                if parts == ["api", "spin"]:
                    return 200, service.spin(str(b.get("session_id", "")), b.get("line_bet"), b.get("request_id"),
                                             str(b.get("mode") or "base"))
                if parts == ["api", "decide"]:
                    return 200, service.decide(str(b.get("session_id", "")), str(b.get("round_id", "")), b.get("choice"))
                if parts == ["api", "ack"]:
                    service.ack(str(b.get("session_id", "")), str(b.get("round_id", "")))
                    return 200, {"ok": True}
                if parts == ["api", "seed", "rotate"]:
                    return 200, service.rotate_seed(str(b.get("session_id", "")), b.get("client_seed"))
                if parts == ["api", "demo", "deposit"]:
                    return 200, {"balance": service.demo_deposit(str(b.get("session_id", "")), b.get("amount"))}
                return 404, {"error": "no such endpoint", "code": "not_found"}

            self._handle(route)

        @staticmethod
        def _file(base: Path, rel: str) -> Path | None:
            rel = rel or "index.html"
            target = (base / rel).resolve()
            if base.resolve() not in target.parents or not target.is_file():  # blocks ../ traversal
                return None
            return target

        def _static(self, base: Path, rel: str) -> None:
            target = self._file(base, rel)
            if target is None and "." not in rel.rsplit("/", 1)[-1]:
                target = self._file(base, "index.html")  # SPA routes
            if target is None:
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            self._send(200, target.read_bytes(), ctype)

    return Handler


def serve(service: GameService, host: str = "127.0.0.1", port: int = 8000, verbose: bool = False,
          root_product: str | None = None) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), make_handler(service, root_product=root_product))
    httpd.verbose = verbose  # type: ignore[attr-defined]
    return httpd
