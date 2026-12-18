#!/usr/bin/env python3
"""Public read-only monitor service: user UI, cached public snapshot and poster proxy.

This process has no Emby credentials and no admin/settings API. It reads only the
shared internal token and fetches sanitized data from the standalone admin service.
"""
import base64
import http.client
import importlib.util
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
PUBLIC = Path(os.environ.get("PUBLIC_DIR", ROOT / "public")).resolve()
ADMIN_URL = os.environ.get("ADMIN_INTERNAL_URL", "http://127.0.0.1:8791").rstrip("/")
SEEK_URL = os.environ.get("SEEK_URL", "").rstrip("/")
SEEK_INTERNAL_PORT = int(os.environ.get("SEEK_INTERNAL_PORT", "8867"))
SEEK_APP = ROOT / "seek-panel" / "app.py"
INTERNAL_KEY_FILE = Path(os.environ.get("INTERNAL_KEY_FILE", "/bridge/internal.key")).resolve()
CACHE_SECONDS = max(0.0, float(os.environ.get("SNAPSHOT_CACHE_SECONDS", "2")))
UPSTREAM_TIMEOUT = 6
MODULE_IDS = ("live", "users", "library", "insights", "architecture", "seek")

mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("application/manifest+json", ".webmanifest")
_lock = threading.Lock()
_empty_snapshot = {"configured": False, "stale": False, "asOf": None, "server": "", "sessions": [], "modules": list(MODULE_IDS), "brand": {"name": "EMBY LIVE", "subtitle": "CONTROL ROOM", "has_logo": False, "logo_version": 0}, "library": {"available": False, "stale": False, "movies": 0, "series": 0, "episodes": 0, "total": 0, "asOf": None}}
_snapshot = dict(_empty_snapshot)
_snapshot_at = 0.0
_admin_entry = "admin"
USER_COOKIE = "emby_user_session"
USER_SESSION_TTL = 7 * 24 * 60 * 60
_user_sessions = {}
_user_lock = threading.Lock()
_user_failures = {}


def _internal_token():
    return INTERNAL_KEY_FILE.read_text(encoding="ascii").strip()


def _get_admin_path():
    global _admin_entry
    try:
        with _admin_get("/internal/admin-path", timeout=3) as response:
            value = str(json.loads(response.read(4096).decode("utf-8")).get("admin_path", "")).strip()
        if re.fullmatch(r"[a-z0-9][a-z0-9_-]{3,47}", value):
            _admin_entry = value
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        pass
    return _admin_entry


def _admin_get(path, timeout=UPSTREAM_TIMEOUT):
    req = Request(ADMIN_URL + path, headers={"X-Internal-Token": _internal_token(), "Accept": "application/json, image/*"})
    return urlopen(req, timeout=timeout)


def _safe_count(value):
    try:
        return max(0, min(int(value or 0), 1_000_000_000))
    except (TypeError, ValueError):
        return 0


def _as_public_snapshot(value):
    if not isinstance(value, dict):
        raise ValueError("bad snapshot")
    sessions = value.get("sessions", [])
    if not isinstance(sessions, list):
        raise ValueError("bad session list")
    library = value.get("library") if isinstance(value.get("library"), dict) else {}
    movies = _safe_count(library.get("movies"))
    series = _safe_count(library.get("series"))
    episodes = _safe_count(library.get("episodes"))
    modules = []
    raw_modules = value.get("modules")
    if isinstance(raw_modules, list):
        for item in raw_modules:
            if item in MODULE_IDS and item not in modules:
                modules.append(item)
    if not modules:
        modules = list(MODULE_IDS)
    raw_brand = value.get("brand") if isinstance(value.get("brand"), dict) else {}
    try:
        logo_version = max(0, min(int(raw_brand.get("logo_version") or 0), 10**13))
    except (TypeError, ValueError):
        logo_version = 0
    brand = {
        "name": str(raw_brand.get("name") or "EMBY LIVE")[:60] or "EMBY LIVE",
        "subtitle": str(raw_brand.get("subtitle") if raw_brand.get("subtitle") is not None else "CONTROL ROOM")[:80],
        "has_logo": bool(raw_brand.get("has_logo")),
        "logo_version": logo_version,
    }
    return {
        "configured": bool(value.get("configured")),
        "stale": bool(value.get("stale")),
        "asOf": value.get("asOf") if isinstance(value.get("asOf"), str) else None,
        "pollIntervalMs": value.get("pollIntervalMs") if isinstance(value.get("pollIntervalMs"), (int, float)) else None,
        "server": str(value.get("server", ""))[:120],
        "sessions": [s for s in sessions if isinstance(s, dict)],
        "modules": modules,
        "brand": brand,
        "library": {
            "available": bool(library.get("available")),
            "stale": bool(library.get("stale")),
            "movies": movies,
            "series": series,
            "episodes": episodes,
            "total": movies + series,
            "asOf": library.get("asOf") if isinstance(library.get("asOf"), str) else None,
        },
    }


def _get_snapshot(force=False):
    global _snapshot, _snapshot_at
    now = time.monotonic()
    with _lock:
        cached = dict(_snapshot)
        if not force and _snapshot_at and now - _snapshot_at < CACHE_SECONDS:
            return cached
    try:
        with _admin_get("/internal/snapshot") as response:
            fresh = _as_public_snapshot(json.loads(response.read(4_000_000).decode("utf-8")))
        with _lock:
            _snapshot = fresh
            _snapshot_at = time.monotonic()
        return fresh
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        stale = dict(cached)
        if not stale.get("configured") and not stale.get("sessions"):
            stale = dict(_empty_snapshot)
        stale["stale"] = True
        return stale


class Handler(BaseHTTPRequestHandler):
    server_version = "EmbyLiveMonitor/1"

    def log_message(self, fmt, *args):
        print("%s %s" % (self.client_address[0], fmt % args), flush=True)

    def _headers(self, status, content_type="application/json; charset=utf-8", length=None, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        # User UI renders no external scripts; its skin images are same-origin.
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob: data: https://image.tmdb.org; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cache-Control", cache)
        if length is not None:
            self.send_header("Content-Length", str(length))

    def _json(self, status, value, extra=None):
        body = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        self._headers(status, length=len(body))
        for key, val in (extra or {}).items():
            self.send_header(key, val)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _portal_admin_ok(self):
        cookie = self.headers.get("Cookie", "")
        if not cookie:
            return False
        try:
            req = Request(ADMIN_URL + "/internal/admin-check", headers={"X-Internal-Token": _internal_token(), "Cookie": cookie, "Accept": "application/json"})
            with urlopen(req, timeout=min(UPSTREAM_TIMEOUT, 4)) as response:
                return bool(json.loads(response.read(8192).decode("utf-8")).get("authenticated"))
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            return False

    def _proxy_seek(self):
        """Reverse-proxy the integrated seek-panel app under /seek/ (prefix stripped).

        seek-panel keeps its root-relative Flask routes; the browser-side files were
        adjusted to request /seek assets/APIs. Admin routes use the portal admin
        session (SSO):/seek/admin redirects to the portal login when needed.
        """
        if not SEEK_URL:
            return False
        path = urlsplit(self.path).path
        if path == "/seek":
            self._headers(302, "text/html; charset=utf-8", length=0)
            self.send_header("Location", "/seek/")
            self.end_headers()
            return True
        if not path.startswith("/seek/"):
            return False
        if self.command not in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
            return False
        seek_admin_page = path in ("/seek/admin", "/seek/admin/")
        seek_admin_api = path.startswith("/seek/api/admin/")
        portal_admin = False
        if seek_admin_page or seek_admin_api:
            portal_admin = self._portal_admin_ok()
            if not portal_admin:
                if seek_admin_api:
                    self._json(401, {"error": "admin_login_required"})
                else:
                    entry = "/" + _get_admin_path()
                    self._headers(302, "text/html; charset=utf-8", length=0, cache="no-store")
                    self.send_header("Location", entry + "?next=/seek/admin")
                    self.end_headers()
                return True
        elif path.startswith("/seek/api/") and not path.startswith("/seek/api/img/"):
            portal_admin = self._portal_admin_ok()
        portal_user = None
        if path.startswith("/seek/api/") and not path.startswith("/seek/api/img/"):
            user_session = self._user_session()
            if user_session:
                portal_user = user_session.get("user")
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            self._json(400, {"error": "invalid_content_length"})
            return True
        if length < 0 or length > 4_000_000:
            self._json(413, {"error": "request_too_large"})
            return True
        body = self.rfile.read(length) if length else None
        upstream = urlsplit(SEEK_URL)
        headers = {}
        for name in ("Content-Type", "Cookie", "Authorization", "Accept"):
            if self.headers.get(name):
                headers[name] = self.headers[name]
        if portal_admin:
            if seek_admin_page or seek_admin_api or self.command in ("POST", "PATCH", "DELETE"):
                headers["X-Seek-Admin"] = "1"
            headers["X-Seek-Portal-Admin"] = "1"
        if portal_user:
            try:
                encoded = base64.urlsafe_b64encode(json.dumps(portal_user, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).decode("ascii")
                headers["X-Seek-Portal-User"] = encoded
            except Exception:
                pass
        try:
            conn = http.client.HTTPConnection(upstream.hostname, upstream.port or 80, timeout=70)
            conn.request(self.command, self.path[len("/seek"):] or "/", body=body, headers=headers)
            response = conn.getresponse()
            data = response.read(8_000_001)
            response_headers = response.getheaders()
            status = response.status
            conn.close()
        except (OSError, http.client.HTTPException):
            self._json(502, {"error": "seek_service_unavailable"})
            return True
        if len(data) > 8_000_000:
            self._json(502, {"error": "seek_response_too_large"})
            return True
        hop = {"transfer-encoding", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "upgrade", "content-length", "server", "date"}
        self.send_response(status)
        for key, value in response_headers:
            lower = key.lower()
            if lower in hop or lower in ("x-frame-options", "content-security-policy"):
                continue
            self.send_header(key, value)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob: https://image.tmdb.org https://*.tmdb.org; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; script-src 'self' 'unsafe-inline'; connect-src 'self'; worker-src 'self'; frame-ancestors 'self'; base-uri 'self'; form-action 'self'")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)
        return True

    def _proxy_admin(self):
        """Forward only admin UI/API paths to the standalone admin service.

        The monitor process stays credential-free: no Emby key, no admin state, no
        internal-token endpoint. Admin auth, CSRF and config live in admin_server.
        """
        path = urlsplit(self.path).path
        allowed = path in ("/admin.css", "/admin.js") or path.startswith("/api/admin/")
        if not allowed and re.fullmatch(r"/[A-Za-z0-9_-]{4,48}/?", path):
            allowed = path.strip("/").lower() == _get_admin_path()
        if not allowed or self.command not in ("GET", "HEAD", "POST", "PUT", "DELETE"):
            return False
        length = 0
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            self._json(400, {"error": "invalid_content_length"})
            return True
        max_body = 2_500_000 if path == "/api/admin/brand" else 32_768
        if length < 0 or length > max_body:
            self._json(413, {"error": "request_too_large"})
            return True
        body = self.rfile.read(length) if length else None
        upstream = urlsplit(ADMIN_URL)
        headers = {"X-Live-Client-IP": self.client_address[0]}
        for name in ("Content-Type", "Cookie", "X-CSRF-Token", "Accept", "X-Forwarded-Proto", "CF-Visitor"):
            if self.headers.get(name):
                headers[name] = self.headers[name]
        try:
            conn = http.client.HTTPConnection(upstream.hostname, upstream.port or 80, timeout=12)
            conn.request(self.command, self.path, body=body, headers=headers)
            response = conn.getresponse()
            data = response.read(1_500_001)
            content_type = response.getheader("Content-Type") or "application/json; charset=utf-8"
            cookies = response.headers.get_all("Set-Cookie") or []
            location = response.getheader("Location")
            cache = response.getheader("Cache-Control") or "no-store"
            conn.close()
        except (OSError, http.client.HTTPException):
            self._json(502, {"error": "admin_service_unavailable"})
            return True
        if len(data) > 1_500_000:
            self._json(502, {"error": "admin_response_too_large"})
            return True
        self._headers(response.status, content_type=content_type, length=len(data), cache=cache)
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        if location:
            self.send_header("Location", location)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)
        return True

    def _user_session(self):
        token = ""
        for part in (self.headers.get("Cookie") or "").split(";"):
            key, sep, val = part.strip().partition("=")
            if sep and key == USER_COOKIE:
                token = val
                break
        if not token:
            return None
        now = time.time()
        with _user_lock:
            entry = _user_sessions.get(token)
            if not entry:
                return None
            if entry["expires"] <= now:
                _user_sessions.pop(token, None)
                return None
            return {"token": token, "user": dict(entry["user"])}

    def _secure_cookie_suffix(self):
        forwarded = self.headers.get("X-Forwarded-Proto", "").lower()
        cf = self.headers.get("CF-Visitor", "").replace(" ", "")
        return "; Secure" if forwarded == "https" or '"scheme":"https"' in cf else ""

    def _user_me(self):
        session = self._user_session()
        brand = _get_snapshot().get("brand") or _empty_snapshot["brand"]
        self._json(200, {"authenticated": bool(session), "user": session["user"] if session else None, "brand": brand})

    def _user_login(self):
        ip = self.client_address[0]
        now = time.time()
        count, until = _user_failures.get(ip, (0, 0))
        if until > now:
            self._json(429, {"error": "too_many_attempts", "message": "尝试次数太多，请稍后再试"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            self._json(400, {"error": "invalid_request"})
            return
        if length <= 0 or length > 4096:
            self._json(400, {"error": "invalid_request"})
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            username = str(body.get("username", "")).strip()[:100]
            password = str(body.get("password", ""))
        except (ValueError, UnicodeDecodeError, AttributeError):
            self._json(400, {"error": "invalid_request"})
            return
        if not username or not password:
            self._json(400, {"error": "missing_credentials", "message": "请输入 Emby 用户名和密码"})
            return
        payload = json.dumps({"username": username, "password": password}).encode("utf-8")
        req = Request(ADMIN_URL + "/internal/emby-login", data=payload, method="POST", headers={
            "X-Internal-Token": _internal_token(), "Content-Type": "application/json", "Accept": "application/json"
        })
        try:
            with urlopen(req, timeout=12) as response:
                result = json.loads(response.read(65536).decode("utf-8"))
        except HTTPError as exc:
            if exc.code == 401:
                count += 1
                _user_failures[ip] = (0, now + 300) if count >= 10 else (count, 0)
                self._json(401, {"error": "invalid_credentials", "message": "Emby 账号或密码不正确"})
            elif exc.code == 400:
                self._json(400, {"error": "emby_not_configured", "message": "管理员尚未配置 Emby 服务器"})
            else:
                self._json(502, {"error": "emby_unreachable", "message": "连接 Emby 服务器失败，请稍后重试"})
            return
        except (URLError, TimeoutError, OSError, ValueError):
            self._json(502, {"error": "emby_unreachable", "message": "连接 Emby 服务器失败，请稍后重试"})
            return
        user = result.get("user") if isinstance(result, dict) else None
        if not result.get("ok") or not isinstance(user, dict) or not user.get("id") or not user.get("name"):
            self._json(502, {"error": "emby_auth_failed", "message": "Emby 登录失败，请稍后重试"})
            return
        clean = {"id": str(user["id"])[:128], "name": str(user["name"])[:128]}
        token = secrets.token_urlsafe(32)
        with _user_lock:
            for key in [k for k, v in _user_sessions.items() if v["expires"] <= now]:
                _user_sessions.pop(key, None)
            _user_sessions[token] = {"user": clean, "expires": now + USER_SESSION_TTL}
        _user_failures.pop(ip, None)
        cookie = f"{USER_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={USER_SESSION_TTL}{self._secure_cookie_suffix()}"
        self._json(200, {"authenticated": True, "user": clean}, {"Set-Cookie": cookie})

    def _user_logout(self):
        session = self._user_session()
        if session:
            with _user_lock:
                _user_sessions.pop(session["token"], None)
        self._json(200, {"ok": True}, {"Set-Cookie": f"{USER_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{self._secure_cookie_suffix()}"})

    def do_GET(self):
        path = urlsplit(self.path).path
        if self._proxy_seek():
            return
        if self._proxy_admin():
            return
        if path == "/manifest.webmanifest":
            self._manifest()
            return
        if path == "/api/live/auth/me":
            self._user_me()
            return
        if path == "/api/live/sessions":
            if not self._user_session():
                self._json(401, {"error": "login_required", "message": "请先使用 Emby 账号登录"})
                return
            self._json(200, _get_snapshot())
            return
        if path == "/api/live/brand-logo":
            self._brand_logo()
            return
        if path.startswith("/api/live/images/"):
            if not self._user_session():
                self._json(401, {"error": "login_required"})
                return
            self._image(path)
            return
        self._static(path)

    def do_HEAD(self):
        path = urlsplit(self.path).path
        if self._proxy_seek():
            return
        if self._proxy_admin():
            return
        if path == "/manifest.webmanifest":
            self._manifest()
            return
        if path == "/api/live/sessions":
            if not self._user_session():
                self._json(401, {"error": "login_required"})
                return
            self._json(200, _get_snapshot())
            return
        if path == "/api/live/brand-logo":
            self._brand_logo()
            return
        self._static(path)

    def _manifest(self):
        brand = _get_snapshot().get("brand") or {}
        name = str(brand.get("name") or "Emby Live").strip()[:60] or "Emby Live"
        subtitle = str(brand.get("subtitle") or "").strip()[:80]
        full_name = f"{name} · {subtitle}" if subtitle else name
        manifest = {
            "id": "/",
            "name": full_name,
            "short_name": name[:16],
            "description": "Emby 实时在线观看监控台",
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "orientation": "any",
            "background_color": "#080b12",
            "theme_color": "#080b12",
            "lang": "zh-CN",
            "icons": [
                {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                {"src": "/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}
            ]
        }
        body = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._headers(200, "application/manifest+json; charset=utf-8", length=len(body), cache="no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _brand_logo(self):
        try:
            with _admin_get("/internal/brand-logo", timeout=UPSTREAM_TIMEOUT) as response:
                body = response.read(1_600_001)
                if len(body) > 1_500_000:
                    raise ValueError("logo too large")
                content_type = response.headers.get("Content-Type", "image/png")
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            self._json(404, {"error": "no_logo"})
            return
        if content_type not in ("image/png", "image/jpeg", "image/webp"):
            content_type = "image/png"
        self._headers(200, content_type=content_type, length=len(body), cache="public, max-age=300")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _image(self, path):
        item_id = unquote(path.removeprefix("/api/live/images/"))
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", item_id):
            self._json(404, {"error": "not_found"})
            return
        snap = _get_snapshot()
        allowed = {str((s.get("NowPlayingItem") or {}).get("Id", "")) for s in snap.get("sessions", []) if isinstance(s, dict)}
        if item_id not in allowed:
            self._json(404, {"error": "not_found"})
            return
        try:
            with _admin_get("/internal/images/" + quote(item_id), timeout=8) as response:
                body = response.read(1_500_001)
                if len(body) > 1_500_000:
                    raise ValueError("image too large")
                content_type = response.headers.get("Content-Type", "application/octet-stream")
            self._headers(200, content_type=content_type, length=len(body), cache="public, max-age=300")
            self.end_headers()
            self.wfile.write(body)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            self._json(404, {"error": "image_unavailable"})

    def _static(self, path):
        rel = unquote(path).lstrip("/") or "index.html"
        if ".." in Path(rel).parts or "\\" in rel:
            self._json(404, {"error": "not_found"})
            return
        target = (PUBLIC / rel).resolve()
        allowed_ext = {".html", ".css", ".js", ".webp", ".svg", ".png", ".jpg", ".jpeg", ".ico", ".woff", ".woff2", ".webmanifest"}
        if PUBLIC not in target.parents or target.suffix.lower() not in allowed_ext or not target.is_file():
            self._json(404, {"error": "not_found"})
            return
        body = target.read_bytes()
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        cache = "no-store" if target.suffix.lower() in {".html", ".css", ".js"} else "public, max-age=86400"
        self._headers(200, content_type=content_type, length=len(body), cache=cache)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/live/auth/login":
            self._user_login()
            return
        if path == "/api/live/auth/logout":
            self._user_logout()
            return
        if self._proxy_seek():
            return
        if self._proxy_admin():
            return
        self._json(404, {"error": "not_found"})

    def do_PUT(self):
        if self._proxy_seek():
            return
        if self._proxy_admin():
            return
        self._json(404, {"error": "not_found"})

    def do_DELETE(self):
        if self._proxy_seek():
            return
        if self._proxy_admin():
            return
        self._json(404, {"error": "not_found"})

    def do_PATCH(self):
        if self._proxy_seek():
            return
        self._json(404, {"error": "not_found"})


def start_embedded_seek():
    """Run the seek-panel Flask app in this process (same container/service).

    The portal still fronts it on 127.0.0.1 so the existing /seek gateway, cookie
    forwarding and CSP can be reused; no separate seek container or public port.
    """
    global SEEK_URL
    if not SEEK_APP.is_file():
        return False
    try:
        spec = importlib.util.spec_from_file_location("emby_live_seek_app", SEEK_APP)
        module = importlib.util.module_from_spec(spec)
        sys.modules["emby_live_seek_app"] = module
        spec.loader.exec_module(module)
        module.init_db()
        from werkzeug.serving import make_server
        httpd = make_server("127.0.0.1", SEEK_INTERNAL_PORT, module.app, threaded=True)
        threading.Thread(target=httpd.serve_forever, name="seek-inprocess", daemon=True).start()
        try:
            module.start_tg_bot()
        except Exception:
            pass
        if not SEEK_URL:
            SEEK_URL = f"http://127.0.0.1:{SEEK_INTERNAL_PORT}"
        print(f"Seek panel embedded on 127.0.0.1:{SEEK_INTERNAL_PORT}", flush=True)
        return True
    except Exception as e:
        print(f"Seek panel embedded startup skipped: {type(e).__name__}: {e}", flush=True)
        return False


start_embedded_seek()
server = ThreadingHTTPServer((os.environ.get("BIND", "0.0.0.0"), int(os.environ.get("PORT", "8790"))), Handler)
server.daemon_threads = True
print(f"Emby Live public monitor on {server.server_address[0]}:{server.server_address[1]} -> admin {ADMIN_URL}", flush=True)
server.serve_forever()
