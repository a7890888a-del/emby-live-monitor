#!/usr/bin/env python3
"""Standalone admin service: admin console, settings, Emby credentials and polling."""
import base64
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
PUBLIC = Path(os.environ.get("ADMIN_STATIC_DIR", ROOT / "admin-static")).resolve()
DATA = Path(os.environ.get("ADMIN_DATA_DIR", "/data")).resolve()
INTERNAL_KEY_FILE = Path(os.environ.get("INTERNAL_KEY_FILE", "/bridge/internal.key")).resolve()
CONFIG_FILE = DATA / "config.json"
SESSION_KEY_FILE = DATA / "session.key"
BOOTSTRAP_FILE = DATA / "initial-admin-password.txt"
POLL_SECONDS = max(3, min(int(os.environ.get("POLL_SECONDS", "5")), 60))
MODULE_IDS = ("live", "users", "library", "insights", "architecture", "seek")
RESERVED_PATHS = {"admin", "api", "admin.css", "admin.js", "internal", "app.js", "app.css", "skins.css", "skins", "assets", "index.html", "favicon.ico", "seek"}
SESSION_TTL = 8 * 60 * 60
MAX_BODY = 16_384
mimetypes.add_type("image/webp", ".webp")

DATA.mkdir(parents=True, exist_ok=True)
_lock = threading.RLock()
_snapshot = {"configured": False, "stale": False, "asOf": None, "pollIntervalMs": POLL_SECONDS * 1000, "server": "", "sessions": []}
_library = {"available": False, "stale": False, "movies": 0, "series": 0, "episodes": 0, "total": 0, "asOf": None}
_last_library_at = 0.0
LIBRARY_REFRESH_SECONDS = 60
_failures = {}


def _atomic_bytes(path, value):
    temp = path.with_name(path.name + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(value)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)
    os.chmod(path, 0o600)


def _atomic_json(path, value):
    _atomic_bytes(path, json.dumps(value, ensure_ascii=False).encode("utf-8"))


def _read_json(path, fallback):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, type(fallback)) else fallback
    except (OSError, ValueError):
        return fallback


def _read_config():
    return _read_json(CONFIG_FILE, {})


def _save_config(config):
    _atomic_json(CONFIG_FILE, config)


BRAND_LOGO_FILE = DATA / "brand-logo.bin"
BRAND_LOGO_TYPES = {"image/png", "image/jpeg", "image/webp"}
BRAND_LOGO_MAX = 1_500_000


def _brand():
    cfg = _read_config()
    name = str(cfg.get("brand_name") or "EMBY LIVE").strip()[:60] or "EMBY LIVE"
    subtitle = str(cfg.get("brand_subtitle") or "CONTROL ROOM").strip()[:80]
    mime = str(cfg.get("brand_logo_mime") or "")
    has_logo = BRAND_LOGO_FILE.is_file() and mime in BRAND_LOGO_TYPES
    try:
        version = int(cfg.get("brand_logo_version") or 0)
    except (TypeError, ValueError):
        version = 0
    return {"name": name, "subtitle": subtitle, "has_logo": has_logo, "logo_version": version}


def _valid_logo_bytes(mime, raw):
    if len(raw) > BRAND_LOGO_MAX:
        raise ValueError("图片不能超过 1.5MB")
    if mime == "image/png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in raw[-32:]
    if mime == "image/jpeg":
        return raw.startswith(b"\xff\xd8\xff") and b"\xff\xd9" in raw[-32:]
    if mime == "image/webp":
        return len(raw) > 16 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    return False


def _get_modules():
    raw = _read_config().get("modules")
    if isinstance(raw, list):
        clean = []
        for item in raw:
            if item in MODULE_IDS and item not in clean:
                clean.append(item)
        if clean:
            return clean
    return list(MODULE_IDS)


def _admin_path():
    value = str(_read_config().get("admin_path", "admin") or "admin").strip().strip("/").lower()
    if re.fullmatch(r"[a-z0-9][a-z0-9_-]{3,47}", value):
        return value
    return "admin"


def _valid_new_admin_path(value):
    value = str(value or "").strip().strip("/").lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{7,47}", value):
        raise ValueError("入口路径需 8-48 位，仅小写字母、数字、- 或 _，且以字母或数字开头")
    if value in RESERVED_PATHS:
        raise ValueError("该路径已被占用，请换一个或点击随机生成")
    return value


def _password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 220_000).hex()


def _ensure_secret(path, nbytes=32):
    try:
        data = path.read_bytes()
        if len(data) >= 24:
            return data
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    data = secrets.token_bytes(nbytes)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        return data
    except FileExistsError:
        return path.read_bytes() or secrets.token_bytes(nbytes)


def _ensure_internal_key():
    try:
        token = INTERNAL_KEY_FILE.read_text(encoding="ascii").strip()
        if len(token) >= 32:
            return token
    except (OSError, UnicodeDecodeError):
        pass
    token = secrets.token_hex(32)
    INTERNAL_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(INTERNAL_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(token)
        return token
    except OSError:
        return token


SESSION_KEY = _ensure_secret(SESSION_KEY_FILE)
_INTERNAL_KEY = _ensure_internal_key()


def _internal_key():
    return _INTERNAL_KEY


def _bootstrap():
    cfg = _read_config()
    if not cfg.get("admin_hash") or not cfg.get("admin_salt"):
        password = secrets.token_urlsafe(20)
        salt = secrets.token_hex(16)
        cfg.update({"admin_salt": salt, "admin_hash": _password_hash(password, salt), "emby_url": "", "emby_api_key": ""})
        _save_config(cfg)
        fd = os.open(BOOTSTRAP_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(password + "\n")
    return cfg


_bootstrap()


def _host_label(url):
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def _validated_base(value):
    value = str(value or "").strip().rstrip("/")
    p = urlsplit(value)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise ValueError("Emby 地址必须是有效的 http(s) URL，不能包含账号密码")
    if len(value) > 500:
        raise ValueError("Emby 地址太长")
    return value


def _emby_request(base, api_key, path, timeout=6, max_bytes=8_000_000):
    url = base.rstrip("/") + "/" + path.lstrip("/")
    req = Request(url, headers={"X-Emby-Token": api_key, "Accept": "application/json, image/*"})
    with urlopen(req, timeout=timeout) as response:
        data = response.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("Emby response exceeded size limit")
        return response.status, response.headers.get("Content-Type", "application/octet-stream"), data


def _public_sessions(sessions):
    """Explicit allowlist: never expose raw Emby sessions to the user-facing service."""
    safe = []
    item_fields = ("Id", "Name", "Type", "SeriesName", "SeasonName", "ParentIndexNumber", "IndexNumber", "RunTimeTicks", "ProductionYear", "OfficialRating", "Overview")
    for session in sessions:
        if not isinstance(session, dict):
            continue
        item = session.get("NowPlayingItem") or {}
        play = session.get("PlayState") or {}
        trans = session.get("TranscodingInfo") or {}
        safe.append({
            "Id": str(session.get("Id", ""))[:128],
            "UserName": str(session.get("UserName", ""))[:128],
            "Client": str(session.get("Client", ""))[:128],
            "DeviceName": str(session.get("DeviceName", ""))[:128],
            "Platform": str(session.get("Platform", ""))[:128],
            "NowPlayingItem": {k: item[k] for k in item_fields if k in item} if isinstance(item, dict) else {},
            "PlayState": {k: play[k] for k in ("PositionTicks", "IsPaused") if k in play} if isinstance(play, dict) else {},
            "TranscodingInfo": {"Bitrate": trans["Bitrate"]} if isinstance(trans, dict) and "Bitrate" in trans else None,
        })
    return safe


def _as_count(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _parse_library_counts(data):
    if not isinstance(data, dict):
        return None
    values = {str(k).lower(): v for k, v in data.items()}
    if "moviecount" not in values and "seriescount" not in values:
        return None
    movies = _as_count(values.get("moviecount"))
    series = _as_count(values.get("seriescount"))
    episodes = _as_count(values.get("episodecount"))
    return {"movies": movies, "series": series, "episodes": episodes, "total": movies + series}


def _fetch_library_counts(base, api_key):
    # Preferred endpoint for Emby/Jellyfin-compatible servers.
    try:
        _, _, raw = _emby_request(base, api_key, "/Items/Counts", timeout=6, max_bytes=1_000_000)
        counts = _parse_library_counts(json.loads(raw.decode("utf-8")))
        if counts is not None:
            return counts
    except Exception:
        pass
    # Some servers scope counts under a user. Resolve first user, then retry.
    _, _, raw = _emby_request(base, api_key, "/Users", timeout=6, max_bytes=1_000_000)
    users = json.loads(raw.decode("utf-8"))
    uid = ""
    if isinstance(users, list):
        for user in users:
            if isinstance(user, dict) and user.get("Id"):
                uid = str(user["Id"])
                break
    if not uid:
        raise ValueError("Emby returned no user for scoped library counts")
    try:
        _, _, raw = _emby_request(base, api_key, f"/Users/{quote(uid)}/Items/Counts", timeout=6, max_bytes=1_000_000)
        counts = _parse_library_counts(json.loads(raw.decode("utf-8")))
        if counts is not None:
            return counts
    except Exception:
        pass
    # Last-resort fallback: ask for TotalRecordCount with limit=1 per item type.
    result = {"movies": 0, "series": 0, "episodes": 0, "total": 0}
    for item_type, field in (("Movie", "movies"), ("Series", "series")):
        try:
            path = f"/Users/{quote(uid)}/Items?Recursive=true&IncludeItemTypes={item_type}&Limit=1&EnableTotalRecordCount=true"
            _, _, raw = _emby_request(base, api_key, path, timeout=8, max_bytes=1_000_000)
            payload = json.loads(raw.decode("utf-8"))
            result[field] = _as_count(payload.get("TotalRecordCount")) if isinstance(payload, dict) else 0
        except Exception:
            pass
    if not (result["movies"] or result["series"]):
        raise ValueError("Emby did not provide library counts")
    result["total"] = result["movies"] + result["series"]
    return result


def _reset_library():
    global _library, _last_library_at
    _last_library_at = 0.0
    with _lock:
        _library = {"available": False, "stale": False, "movies": 0, "series": 0, "episodes": 0, "total": 0, "asOf": None}


def _refresh_library(base, api_key):
    global _library, _last_library_at
    _last_library_at = time.monotonic()
    try:
        counts = _fetch_library_counts(base, api_key)
        with _lock:
            _library = {"available": True, "stale": False, **counts, "asOf": datetime.now(timezone.utc).isoformat()}
    except Exception:
        with _lock:
            if _library.get("available"):
                _library = {**_library, "stale": True}
            else:
                _library = {"available": False, "stale": True, "movies": 0, "series": 0, "episodes": 0, "total": 0, "asOf": None}


def _poll_loop():
    global _snapshot, _library, _last_library_at
    while True:
        cfg = _read_config()
        base, api_key = cfg.get("emby_url", ""), cfg.get("emby_api_key", "")
        if not base or not api_key:
            with _lock:
                _snapshot = {"configured": False, "stale": False, "asOf": None, "pollIntervalMs": POLL_SECONDS * 1000, "server": "", "sessions": []}
            _reset_library()
        else:
            try:
                _, _, body = _emby_request(base, api_key, "/Sessions", timeout=7, max_bytes=4_000_000)
                sessions = json.loads(body.decode("utf-8"))
                if not isinstance(sessions, list):
                    raise ValueError("Emby /Sessions response was not a list")
                safe = _public_sessions(sessions)
                with _lock:
                    _snapshot = {"configured": True, "stale": False, "asOf": datetime.now(timezone.utc).isoformat(), "pollIntervalMs": POLL_SECONDS * 1000, "server": "Emby Server", "sessions": safe}
            except Exception:
                with _lock:
                    if _snapshot.get("configured"):
                        _snapshot = {**_snapshot, "stale": True}
                    else:
                        _snapshot = {"configured": True, "stale": True, "asOf": None, "pollIntervalMs": POLL_SECONDS * 1000, "server": "Emby Server", "sessions": []}
            if time.monotonic() - _last_library_at >= LIBRARY_REFRESH_SECONDS:
                _refresh_library(base, api_key)
        time.sleep(POLL_SECONDS)


threading.Thread(target=_poll_loop, name="emby-session-poller", daemon=True).start()


def _b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _make_session():
    csrf = secrets.token_urlsafe(24)
    expires = int(time.time()) + SESSION_TTL
    payload = _b64(f"{expires}:{csrf}".encode())
    signature = _b64(hmac.new(SESSION_KEY, payload.encode(), hashlib.sha256).digest())
    return payload + "." + signature, csrf


def _get_session(cookie_header):
    token = ""
    for part in (cookie_header or "").split(";"):
        k, sep, v = part.strip().partition("=")
        if sep and k == "emby_admin":
            token = v
            break
    try:
        payload, signature = token.split(".", 1)
        expected = _b64(hmac.new(SESSION_KEY, payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            return None
        decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode()
        exp, csrf = decoded.split(":", 1)
        if int(exp) < int(time.time()):
            return None
        return {"csrf": csrf}
    except (ValueError, TypeError, UnicodeError):
        return None


class Handler(BaseHTTPRequestHandler):
    server_version = "EmbyLiveAdmin/1"

    def log_message(self, fmt, *args):
        print("%s %s" % (self.client_address[0], fmt % args), flush=True)

    def _headers(self, status, content_type="application/json; charset=utf-8", length=None, cache="no-store", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cache-Control", cache)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if length is not None:
            self.send_header("Content-Length", str(length))

    def _json(self, status, value, extra=None):
        body = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        self._headers(status, length=len(body), extra=extra)
        self.end_headers()
        self.wfile.write(body)

    def _body(self, max_bytes=MAX_BODY):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Invalid content length")
        if length < 0 or length > max_bytes:
            raise ValueError("Request body too large")
        raw = self.rfile.read(length)
        value = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(value, dict):
            raise ValueError("JSON object required")
        return value

    def _admin(self, csrf=False):
        session = _get_session(self.headers.get("Cookie"))
        if not session:
            self._json(401, {"error": "admin_login_required"})
            return None
        if csrf and not hmac.compare_digest(str(self.headers.get("X-CSRF-Token", "")), session["csrf"]):
            self._json(403, {"error": "csrf_check_failed"})
            return None
        return session

    def _internal_ok(self):
        # Internal data is loopback-only and additionally requires the shared random token.
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            self._json(403, {"error": "internal_only"})
            return False
        try:
            expected = _internal_key()
            got = self.headers.get("X-Internal-Token", "")
            if not hmac.compare_digest(got, expected):
                self._json(403, {"error": "internal_auth_failed"})
                return False
        except OSError:
            self._json(503, {"error": "internal_key_unavailable"})
            return False
        return True

    def _snapshot_copy(self):
        with _lock:
            result = json.loads(json.dumps(_snapshot))
            result["library"] = json.loads(json.dumps(_library))
        result["modules"] = _get_modules()
        result["brand"] = _brand()
        return result

    def _serve_admin_file(self, name):
        allowed = {"admin.html", "admin.css", "admin.js"}
        if name not in allowed:
            self._json(404, {"error": "not_found"})
            return
        target = (PUBLIC / name).resolve()
        if PUBLIC not in target.parents or not target.is_file():
            self._json(404, {"error": "not_found"})
            return
        body = target.read_bytes()
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._headers(200, content_type=content_type, length=len(body), cache="no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _serve_asset(self, name):
        if name in {"admin.css", "admin.js"}:
            self._serve_admin_file(name)
        else:
            self._json(404, {"error": "not_found"})

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/admin/status":
            cfg = _read_config()
            session = _get_session(self.headers.get("Cookie"))
            result = {"initialized": not BOOTSTRAP_FILE.exists(), "emby_configured": bool(cfg.get("emby_url") and cfg.get("emby_api_key")), "authenticated": bool(session)}
            if session:
                result["csrf"] = session["csrf"]
            self._json(200, result)
            return
        if path == "/api/admin/config":
            if not self._admin():
                return
            cfg = _read_config()
            self._json(200, {"configured": bool(cfg.get("emby_url") and cfg.get("emby_api_key")), "url": cfg.get("emby_url", ""), "key_set": bool(cfg.get("emby_api_key")), "modules": _get_modules(), "admin_path": _admin_path()})
            return
        if path == "/internal/snapshot":
            if not self._internal_ok():
                return
            self._json(200, self._snapshot_copy())
            return
        if path == "/internal/admin-path":
            if not self._internal_ok():
                return
            self._json(200, {"admin_path": _admin_path()})
            return
        if path == "/internal/admin-check":
            if not self._internal_ok():
                return
            self._json(200, {"authenticated": bool(_get_session(self.headers.get("Cookie")))})
            return
        if path == "/internal/brand-logo":
            if not self._internal_ok():
                return
            self._internal_brand_logo()
            return
        if path == "/api/admin/brand":
            if not self._admin():
                return
            self._json(200, _brand())
            return
        if path.startswith("/internal/images/"):
            if not self._internal_ok():
                return
            self._internal_image(path)
            return
        admin_root = "/" + _admin_path()
        if path == "/" or path in (admin_root, admin_root + "/"):
            if path == "/":
                self._headers(302, length=0, extra={"Location": admin_root})
                self.end_headers()
                return
            self._serve_admin_file("admin.html")
            return
        if path == "/admin.css" or path == "/admin.js":
            self._serve_asset(path.lstrip("/"))
            return
        self._json(404, {"error": "not_found"})

    def _internal_brand_logo(self):
        cfg = _read_config()
        mime = str(cfg.get("brand_logo_mime") or "")
        if not BRAND_LOGO_FILE.is_file() or mime not in BRAND_LOGO_TYPES:
            self._json(404, {"error": "not_found"})
            return
        try:
            body = BRAND_LOGO_FILE.read_bytes()
        except OSError:
            self._json(404, {"error": "not_found"})
            return
        self._headers(200, content_type=mime, length=len(body), cache="public, max-age=300")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _internal_image(self, path):
        item_id = unquote(path.removeprefix("/internal/images/"))
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", item_id):
            self._json(404, {"error": "not_found"})
            return
        with _lock:
            sessions = list(_snapshot.get("sessions", []))
        allowed = {str((s.get("NowPlayingItem") or {}).get("Id", "")) for s in sessions if isinstance(s, dict)}
        if item_id not in allowed:
            self._json(404, {"error": "not_found"})
            return
        cfg = _read_config()
        try:
            _, content_type, body = _emby_request(cfg["emby_url"], cfg["emby_api_key"], f"/Items/{quote(item_id)}/Images/Primary?fillWidth=120&fillHeight=160&quality=78", timeout=7, max_bytes=1_500_000)
            self._headers(200, content_type=content_type, length=len(body), cache="no-store")
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            self._json(404, {"error": "image_unavailable"})

    def do_HEAD(self):
        path = urlsplit(self.path).path
        admin_root = "/" + _admin_path()
        if path in (admin_root, admin_root + "/"):
            self._serve_admin_file("admin.html")
        elif path in ("/admin.css", "/admin.js"):
            self._serve_asset(path.lstrip("/"))
        else:
            self._headers(404, length=0)
            self.end_headers()

    def _internal_emby_login(self):
        if not self._internal_ok():
            return
        try:
            body = self._body(max_bytes=4096)
            username = str(body.get("username", "")).strip()[:100]
            password = str(body.get("password", ""))
            if not username or not password:
                self._json(400, {"ok": False, "error": "missing_credentials"})
                return
            cfg = _read_config()
            base = str(cfg.get("emby_url") or "").strip().rstrip("/")
            if not base:
                self._json(400, {"ok": False, "error": "emby_not_configured"})
                return
            payload = json.dumps({"Username": username, "Pw": password}).encode("utf-8")
            req = Request(
                base + "/Users/AuthenticateByName", data=payload, method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "X-Emby-Authorization": 'MediaBrowser Client="EmbyLive", Device="Web", DeviceId="emby-live-portal", Version="1.0.0"',
                },
            )
            try:
                with urlopen(req, timeout=8) as response:
                    raw = response.read(1_000_000)
            except HTTPError as e:
                if e.code in (400, 401, 403):
                    self._json(401, {"ok": False, "error": "invalid_credentials"})
                else:
                    self._json(502, {"ok": False, "error": "emby_auth_failed"})
                return
            data = json.loads(raw.decode("utf-8"))
            user = data.get("User") if isinstance(data, dict) else None
            if not isinstance(user, dict):
                self._json(502, {"ok": False, "error": "emby_invalid_response"})
                return
            uid = str(user.get("Id") or "")[:128]
            name = str(user.get("Name") or "")[:128]
            if not uid or not name:
                self._json(502, {"ok": False, "error": "emby_invalid_response"})
                return
            self._json(200, {"ok": True, "user": {"id": uid, "name": name}})
        except (URLError, TimeoutError, OSError):
            self._json(502, {"ok": False, "error": "emby_unreachable"})
        except ValueError:
            self._json(400, {"ok": False, "error": "invalid_request"})
        except Exception:
            self._json(502, {"ok": False, "error": "emby_auth_failed"})

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/internal/emby-login":
            self._internal_emby_login()
            return
        if path == "/api/admin/login":
            self._login()
            return
        if path == "/api/admin/logout":
            if not self._admin(csrf=True):
                return
            self._json(200, {"ok": True}, {"Set-Cookie": "emby_admin=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
            return
        if path == "/api/admin/password":
            self._change_password()
            return
        self._json(404, {"error": "not_found"})

    def _login(self):
        # Trust the TCP peer; when called through the loopback gateway, accept only
        # the peer address injected by monitor_server (never a browser-supplied header).
        ip = self.client_address[0]
        if ip in ("127.0.0.1", "::1"):
            forwarded = self.headers.get("X-Live-Client-IP", "").strip()
            try:
                ip = str(ipaddress.ip_address(forwarded))
            except ValueError:
                pass
        now = time.time()
        failures, until = _failures.get(ip, (0, 0))
        if until > now:
            self._json(429, {"error": "too_many_attempts"}, {"Retry-After": str(int(until - now) + 1)})
            return
        try:
            body = self._body()
            password = str(body.get("password", ""))
            cfg = _read_config()
            candidate = _password_hash(password, cfg["admin_salt"])
            valid = hmac.compare_digest(candidate, cfg["admin_hash"])
        except Exception:
            valid = False
        if not valid:
            failures += 1
            _failures[ip] = (0, now + 300) if failures >= 8 else (failures, 0)
            self._json(401, {"error": "invalid_credentials"})
            return
        _failures.pop(ip, None)
        token, csrf = _make_session()
        forwarded = self.headers.get("X-Forwarded-Proto", "").lower() == "https" or '"scheme":"https"' in self.headers.get("CF-Visitor", "").replace(" ", "")
        secure = "; Secure" if forwarded else ""
        cookie = f"emby_admin={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_TTL}{secure}"
        self._json(200, {"ok": True, "csrf": csrf}, {"Set-Cookie": cookie})

    def _change_password(self):
        if not self._admin(csrf=True):
            return
        try:
            body = self._body()
            old = str(body.get("old_password", ""))
            new = str(body.get("new_password", ""))
            cfg = _read_config()
            valid = hmac.compare_digest(_password_hash(old, cfg["admin_salt"]), cfg["admin_hash"])
            if not valid:
                self._json(403, {"error": "current_password_invalid"})
                return
            if len(new) < 14 or len(new) > 256:
                self._json(400, {"error": "new_password_must_be_14_chars"})
                return
            cfg["admin_salt"] = secrets.token_hex(16)
            cfg["admin_hash"] = _password_hash(new, cfg["admin_salt"])
            _save_config(cfg)
            try:
                BOOTSTRAP_FILE.unlink()
            except FileNotFoundError:
                pass
            self._json(200, {"ok": True})
        except Exception:
            self._json(400, {"error": "invalid_request"})

    def _save_modules(self):
        if not self._admin(csrf=True):
            return
        try:
            body = self._body()
            raw = body.get("modules")
            if not isinstance(raw, list) or not raw:
                raise ValueError("至少保留一个用户端模块")
            clean = []
            for item in raw:
                if item not in MODULE_IDS or item in clean:
                    continue
                clean.append(item)
            if not clean:
                raise ValueError("模块列表无效")
            if len(clean) != len(raw):
                raise ValueError("包含未知或重复模块")
            cfg = _read_config()
            cfg["modules"] = clean
            _save_config(cfg)
            self._json(200, {"ok": True, "modules": clean})
        except ValueError as e:
            self._json(400, {"error": "invalid_modules", "message": str(e)})
        except Exception:
            self._json(400, {"error": "invalid_request"})

    def _change_admin_path(self):
        if not self._admin(csrf=True):
            return
        try:
            body = self._body()
            new_path = _valid_new_admin_path(body.get("admin_path"))
            cfg = _read_config()
            cfg["admin_path"] = new_path
            _save_config(cfg)
            self._json(200, {"ok": True, "admin_path": new_path})
        except ValueError as e:
            self._json(400, {"error": "invalid_admin_path", "message": str(e)})
        except Exception:
            self._json(400, {"error": "invalid_request"})

    def _save_brand(self):
        if not self._admin(csrf=True):
            return
        try:
            body = self._body(max_bytes=2_500_000)
            cfg = _read_config()
            if "name" in body:
                name = str(body.get("name", "")).strip()
                if not name or len(name) > 60:
                    raise ValueError("项目名称需 1-60 个字符")
                cfg["brand_name"] = name
            if "subtitle" in body:
                subtitle = str(body.get("subtitle", "")).strip()
                if len(subtitle) > 80:
                    raise ValueError("副标题最多 80 个字符")
                cfg["brand_subtitle"] = subtitle
            logo_data = body.get("logo_data")
            if isinstance(logo_data, str) and logo_data.strip():
                import base64 as _base64
                m = re.match(r"^data:(image/(?:png|jpeg|webp));base64,([A-Za-z0-9+/=\s]+)$", logo_data.strip())
                if not m:
                    raise ValueError("图片仅支持 PNG / JPEG / WebP")
                mime, encoded = m.group(1), re.sub(r"\s+", "", m.group(2))
                try:
                    raw = _base64.b64decode(encoded, validate=True)
                except Exception:
                    raise ValueError("图片数据无效")
                if not _valid_logo_bytes(mime, raw):
                    raise ValueError("图片格式无效或超过 1.5MB")
                _atomic_bytes(BRAND_LOGO_FILE, raw)
                cfg["brand_logo_mime"] = mime
                cfg["brand_logo_version"] = int(time.time() * 1000)
            elif body.get("remove_logo"):
                try:
                    BRAND_LOGO_FILE.unlink()
                except OSError:
                    pass
                cfg.pop("brand_logo_mime", None)
                cfg["brand_logo_version"] = int(time.time() * 1000)
            _save_config(cfg)
            self._json(200, {"ok": True, "brand": _brand()})
        except ValueError as e:
            self._json(400, {"error": "invalid_brand", "message": str(e)})
        except Exception:
            self._json(400, {"error": "invalid_request"})

    def do_PUT(self):
        if urlsplit(self.path).path == "/api/admin/brand":
            self._save_brand()
            return
        if urlsplit(self.path).path == "/api/admin/modules":
            self._save_modules()
            return
        if urlsplit(self.path).path == "/api/admin/path":
            self._change_admin_path()
            return
        if urlsplit(self.path).path != "/api/admin/config":
            self._json(404, {"error": "not_found"})
            return
        if not self._admin(csrf=True):
            return
        try:
            body = self._body()
            base = _validated_base(body.get("url"))
            cfg = _read_config()
            api_key = str(body.get("api_key", "")).strip() or cfg.get("emby_api_key", "")
            if not api_key or len(api_key) > 512:
                raise ValueError("请输入有效的 Emby API Key")
            _, _, raw = _emby_request(base, api_key, "/Sessions", timeout=7, max_bytes=4_000_000)
            sessions = json.loads(raw.decode("utf-8"))
            if not isinstance(sessions, list):
                raise ValueError("Emby /Sessions 格式不正确")
            cfg["emby_url"], cfg["emby_api_key"] = base, api_key
            _save_config(cfg)
            with _lock:
                global _snapshot
                _snapshot = {"configured": True, "stale": False, "asOf": datetime.now(timezone.utc).isoformat(), "pollIntervalMs": POLL_SECONDS * 1000, "server": "Emby Server", "sessions": _public_sessions(sessions)}
            _reset_library()
            _refresh_library(base, api_key)
            self._json(200, {"ok": True, "configured": True, "server": _host_label(base), "session_count": len(sessions), "key_set": True})
        except HTTPError as e:
            self._json(400, {"error": f"emby_http_{e.code}", "message": "Emby 拒绝连接，请确认地址和 API Key"})
        except (URLError, TimeoutError, OSError):
            self._json(400, {"error": "emby_unreachable", "message": "无法连接 Emby，请检查服务器地址、网络和证书"})
        except ValueError as e:
            self._json(400, {"error": "invalid_config", "message": str(e)})
        except Exception:
            self._json(400, {"error": "invalid_request", "message": "设置未保存，请检查输入"})

    def do_DELETE(self):
        if urlsplit(self.path).path != "/api/admin/config":
            self._json(404, {"error": "not_found"})
            return
        if not self._admin(csrf=True):
            return
        cfg = _read_config()
        cfg["emby_url"], cfg["emby_api_key"] = "", ""
        _save_config(cfg)
        with _lock:
            global _snapshot
            _snapshot = {"configured": False, "stale": False, "asOf": None, "pollIntervalMs": POLL_SECONDS * 1000, "server": "", "sessions": []}
        _reset_library()
        self._json(200, {"ok": True, "configured": False})


server = ThreadingHTTPServer((os.environ.get("BIND", "0.0.0.0"), int(os.environ.get("PORT", "8791"))), Handler)
server.daemon_threads = True
print(f"Emby Live admin service on {server.server_address[0]}:{server.server_address[1]}", flush=True)
server.serve_forever()
