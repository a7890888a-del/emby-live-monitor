import http.cookiejar
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

ROOT = Path(__file__).resolve().parents[1]
API_KEY = "TEST_SERVER_SIDE_API_KEY"
PNG = b"not-a-real-png-but-a-proxy-payload"


class EmbyMock(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.seen_key = self.headers.get("X-Emby-Token", "")
        if self.path == "/Sessions":
            row = {
                "Id": "session-1", "UserName": "Viewer", "UserId": "private-user-id",
                "DeviceId": "private-device-id", "DeviceName": "Living Room", "Client": "Emby Web",
                "Platform": "Web", "AccessToken": "private-access-token",
                "NowPlayingItem": {"Id": "movie-1", "Name": "Example Movie", "Type": "Movie", "RunTimeTicks": 1000000000, "PrivatePath": "/secret"},
                "PlayState": {"PositionTicks": 500000000, "IsPaused": False},
                "TranscodingInfo": {"Bitrate": 5000000, "PrivateKey": "never-public"},
            }
            body = json.dumps([row]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/Items/Counts":
            body = json.dumps({"MovieCount": 123, "SeriesCount": 45, "EpisodeCount": 900, "ArtistCount": 3}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/Items/movie-1/Images/Primary"):
            self.server.seen_image_key = self.headers.get("X-Emby-Token", "")
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(PNG)))
            self.end_headers()
            self.wfile.write(PNG)
        else:
            self.send_error(404)


    def do_POST(self):
        if self.path == "/Users/AuthenticateByName":
            length = int(self.headers.get("Content-Length", "0") or 0)
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                body = {}
            if body.get("Username") == "alice" and body.get("Pw") == "secret":
                payload = {"User": {"Id": "emby-user-1", "Name": "Alice"}, "AccessToken": "emby-user-token"}
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()
        else:
            self.send_error(404)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class BackendSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        cls.public = tmp / "public"
        shutil.copytree(ROOT / "public", cls.public)
        for name in ("index.html", "app.css", "skins.css", "app.js"):
            shutil.copy2(ROOT / name, cls.public / name)
        shutil.copytree(ROOT / "skins", cls.public / "skins", dirs_exist_ok=True)
        cls.admin_static = tmp / "admin-static"
        shutil.copytree(ROOT / "admin-static", cls.admin_static)
        cls.emby = ThreadingHTTPServer(("127.0.0.1", 0), EmbyMock)
        cls.emby.seen_key = ""
        cls.emby.seen_image_key = ""
        threading.Thread(target=cls.emby.serve_forever, daemon=True).start()
        cls.admin_port, cls.monitor_port = free_port(), free_port()
        bridge = tmp / "bridge"
        cls.data = tmp / "data"
        admin_env = {
            **os.environ, "ADMIN_STATIC_DIR": str(cls.admin_static), "ADMIN_DATA_DIR": str(cls.data),
            "INTERNAL_KEY_FILE": str(bridge / "internal.key"), "PORT": str(cls.admin_port),
            "BIND": "127.0.0.1", "POLL_SECONDS": "3",
        }
        cls.admin_proc = subprocess.Popen([sys.executable, str(ROOT / "admin_server.py")], env=admin_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        monitor_env = {
            **os.environ, "PUBLIC_DIR": str(cls.public), "PORT": str(cls.monitor_port),
            "BIND": "127.0.0.1", "ADMIN_INTERNAL_URL": f"http://127.0.0.1:{cls.admin_port}",
            "INTERNAL_KEY_FILE": str(bridge / "internal.key"), "SNAPSHOT_CACHE_SECONDS": "0",
        }
        cls.monitor_proc = subprocess.Popen([sys.executable, str(ROOT / "monitor_server.py")], env=monitor_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.admin_base = f"http://127.0.0.1:{cls.admin_port}"
        cls.monitor_base = f"http://127.0.0.1:{cls.monitor_port}"
        cls.jar = http.cookiejar.CookieJar()
        cls.opener = build_opener(HTTPCookieProcessor(cls.jar))
        for _ in range(70):
            try:
                cls.admin_get("/admin")
                cls.monitor_get("/api/live/auth/me")
                break
            except Exception:
                time.sleep(.1)
        else:
            raise RuntimeError("services did not start")

    @classmethod
    def tearDownClass(cls):
        for proc in (cls.monitor_proc, cls.admin_proc):
            proc.terminate()
            proc.wait(timeout=5)
        cls.emby.shutdown()
        cls.tmp.cleanup()

    @classmethod
    def _request(cls, base, path, method="GET", body=None, headers=None, opener=None):
        data = None if body is None else json.dumps(body).encode()
        req = Request(base + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
        return (opener or cls.opener).open(req, timeout=20)

    @classmethod
    def admin_request(cls, path, method="GET", body=None, headers=None, opener=None):
        return cls._request(cls.admin_base, path, method, body, headers, opener)

    @classmethod
    def monitor_request(cls, path, method="GET", body=None, headers=None, opener=None):
        return cls._request(cls.monitor_base, path, method, body, headers, opener)

    @classmethod
    def admin_get(cls, path, opener=None):
        return cls.admin_request(path, opener=opener)

    @classmethod
    def monitor_get(cls, path, opener=None):
        return cls.monitor_request(path, opener=opener)

    def test_00_admin_and_monitor_are_separate(self):
        user = build_opener()
        # Public page itself still has no admin settings controls or credential form.
        html = self.monitor_get("/", opener=user).read().decode()
        self.assertNotIn("emby-key", html)
        self.assertNotIn("settings-form", html)
        self.assertNotIn('href="./admin"', html)
        # 8790 is a thin gateway for /admin + /api/admin/*; backend remains the 8791 service.
        admin_page = self.monitor_get("/admin", opener=user)
        self.assertEqual(admin_page.status, 200)
        self.assertIn("管理员入口", admin_page.read().decode())
        self.assertEqual(self.monitor_get("/admin.js", opener=user).status, 200)
        status = json.loads(self.monitor_get("/api/admin/status", opener=user).read())
        self.assertIn("initialized", status)
        with self.assertRaises(HTTPError) as cm:
            self.monitor_get("/api/admin/config", opener=user)
        self.assertEqual(cm.exception.code, 401)
        with self.assertRaises(HTTPError) as cm:
            self.monitor_get("/internal/snapshot", opener=user)
        self.assertEqual(cm.exception.code, 404)
        with self.assertRaises(HTTPError) as cm:
            self.monitor_request("/internal/snapshot", "PUT", {}, opener=user)
        self.assertEqual(cm.exception.code, 404)
        # Direct admin service is separate and serves no public dashboard assets.
        self.assertIn("管理员入口", self.admin_get("/admin", opener=user).read().decode())
        self.assertEqual(self.admin_get("/admin.js", opener=user).status, 200)
        with self.assertRaises(HTTPError) as cm:
            self.admin_get("/app.js", opener=user)
        self.assertEqual(cm.exception.code, 404)
        with self.assertRaises(HTTPError) as cm:
            self.admin_get("/api/admin/config", opener=user)
        self.assertEqual(cm.exception.code, 401)
        status = json.loads(self.admin_get("/api/admin/status", opener=user).read())
        self.assertIn("initialized", status)
        with self.assertRaises(HTTPError) as cm:
            self.monitor_get("/api/live/sessions", opener=user)
        self.assertEqual(cm.exception.code, 401)
        me = json.loads(self.monitor_get("/api/live/auth/me", opener=user).read())
        self.assertFalse(me["authenticated"])
        # Internal snapshot is loopback + token protected.
        with self.assertRaises(HTTPError) as cm:
            self.admin_get("/internal/snapshot", opener=user)
        self.assertEqual(cm.exception.code, 403)
        token = (self.data.parent / "bridge" / "internal.key").read_text()
        internal = json.loads(self.admin_request("/internal/snapshot", headers={"X-Internal-Token": token}).read())
        self.assertFalse(internal["configured"])
        bridge_mode = (self.data.parent / "bridge" / "internal.key").stat().st_mode & 0o777
        self.assertEqual(bridge_mode, 0o600)

    def test_01_admin_login_config_image_proxy_and_logout(self):
        initial = (self.data / "initial-admin-password.txt").read_text().strip()
        with self.assertRaises(HTTPError) as cm:
            self.admin_request("/api/admin/login", "POST", {"password": "bad"})
        self.assertEqual(cm.exception.code, 401)
        login = self.admin_request("/api/admin/login", "POST", {"password": initial})
        payload = json.loads(login.read())
        csrf = payload["csrf"]
        self.assertIn("HttpOnly", login.headers["Set-Cookie"])
        self.assertTrue((self.data / "initial-admin-password.txt").exists())
        status = json.loads(self.admin_get("/api/admin/status").read())
        self.assertTrue(status["authenticated"])
        self.assertEqual(status["csrf"], csrf)
        with self.assertRaises(HTTPError) as cm:
            self.admin_request("/api/admin/config", "PUT", {"url": "x", "api_key": "x"})
        self.assertEqual(cm.exception.code, 403)
        self.admin_request("/api/admin/password", "POST", {"old_password": initial, "new_password": "NewStrongAdminPassword-2026"}, {"X-CSRF-Token": csrf})
        self.assertFalse((self.data / "initial-admin-password.txt").exists())
        out = json.loads(self.admin_request("/api/admin/config", "PUT", {"url": f"http://127.0.0.1:{self.emby.server_port}", "api_key": API_KEY}, {"X-CSRF-Token": csrf}).read())
        self.assertTrue(out["ok"])
        self.assertEqual(out["session_count"], 1)
        self.assertEqual(self.emby.seen_key, API_KEY)
        cfgbody = self.admin_get("/api/admin/config").read().decode()
        self.assertNotIn(API_KEY, cfgbody)
        self.assertTrue(json.loads(cfgbody)["key_set"])
        self.assertEqual(json.loads(cfgbody)["modules"], ["live", "users", "library", "insights", "architecture", "seek"])
        # Admin can configure and reorder user-page modules; the public snapshot whitelists them.
        with self.assertRaises(HTTPError) as cm:
            self.admin_request("/api/admin/modules", "PUT", {"modules": ["live"]})
        self.assertEqual(cm.exception.code, 403)
        with self.assertRaises(HTTPError) as cm:
            self.admin_request("/api/admin/modules", "PUT", {"modules": []}, {"X-CSRF-Token": csrf})
        self.assertEqual(cm.exception.code, 400)
        with self.assertRaises(HTTPError) as cm:
            self.admin_request("/api/admin/modules", "PUT", {"modules": ["live", "unknown"]}, {"X-CSRF-Token": csrf})
        self.assertEqual(cm.exception.code, 400)
        mod_out = json.loads(self.admin_request("/api/admin/modules", "PUT", {"modules": ["library", "live"]}, {"X-CSRF-Token": csrf}).read())
        self.assertEqual(mod_out["modules"], ["library", "live"])
        # Admin can change the admin entry path; old path stops working on both services.
        anonymous = build_opener()
        with self.assertRaises(HTTPError) as cm:
            self.admin_request("/api/admin/path", "PUT", {"admin_path": "secret-ops-8472"}, opener=anonymous)
        self.assertEqual(cm.exception.code, 401)
        with self.assertRaises(HTTPError) as cm:
            self.admin_request("/api/admin/path", "PUT", {"admin_path": "secret-ops-8472"})
        self.assertEqual(cm.exception.code, 403)
        with self.assertRaises(HTTPError) as cm:
            self.admin_request("/api/admin/path", "PUT", {"admin_path": "short"}, {"X-CSRF-Token": csrf})
        self.assertEqual(cm.exception.code, 400)
        path_out = json.loads(self.admin_request("/api/admin/path", "PUT", {"admin_path": "secret-ops-8472"}, {"X-CSRF-Token": csrf}).read())
        self.assertEqual(path_out["admin_path"], "secret-ops-8472")
        self.assertEqual(self.admin_get("/api/admin/config").read().decode().count("secret-ops-8472"), 1)
        for base_get in (lambda p: self.admin_get(p, opener=anonymous), lambda p: self.monitor_get(p, opener=anonymous)):
            with self.assertRaises(HTTPError) as cm:
                base_get("/admin")
            self.assertEqual(cm.exception.code, 404)
            self.assertEqual(base_get("/secret-ops-8472").status, 200)
        with self.assertRaises(HTTPError) as cm:
            self.admin_get("/internal/admin-path", opener=anonymous)
        self.assertEqual(cm.exception.code, 403)
        # Users must authenticate with Emby credentials before reading sessions.
        with self.assertRaises(HTTPError) as cm:
            self.monitor_get("/api/live/sessions")
        self.assertEqual(cm.exception.code, 401)
        with self.assertRaises(HTTPError) as cm:
            self.monitor_request("/api/live/auth/login", "POST", {"username": "alice", "password": "wrong"})
        self.assertEqual(cm.exception.code, 401)
        login = self.monitor_request("/api/live/auth/login", "POST", {"username": "alice", "password": "secret"})
        login_body = json.loads(login.read())
        self.assertTrue(login_body["authenticated"])
        self.assertEqual(login_body["user"], {"id": "emby-user-1", "name": "Alice"})
        self.assertIn("HttpOnly", login.headers["Set-Cookie"])
        me = json.loads(self.monitor_get("/api/live/auth/me").read())
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["user"]["name"], "Alice")
        # Monitor only receives sanitized snapshot from the internal admin endpoint.
        snap = json.loads(self.monitor_get("/api/live/sessions").read())
        self.assertEqual(snap["modules"], ["library", "live"])
        row = snap["sessions"][0]
        public = json.dumps(row)
        for secret in ("UserId", "private-user-id", "private-device-id", "private-access-token", "PrivatePath", "never-public"):
            self.assertNotIn(secret, public)
        self.assertEqual(row["UserName"], "Viewer")
        library = snap["library"]
        self.assertTrue(library["available"])
        self.assertEqual((library["movies"], library["series"], library["total"], library["episodes"]), (123, 45, 168, 900))
        self.assertNotIn(API_KEY, json.dumps(snap))
        image = self.monitor_get("/api/live/images/movie-1")
        self.assertEqual(image.read(), PNG)
        self.assertEqual(self.emby.seen_image_key, API_KEY)
        with self.assertRaises(HTTPError) as cm:
            self.monitor_get("/api/live/images/other-item")
        self.assertEqual(cm.exception.code, 404)
        mode = (self.data / "config.json").stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)
        # Monitor's public tree does not expose the admin state or config files.
        for path in ("/config.json", "/state/config.json", "/server.py", "/monitor_server.py"):
            with self.assertRaises(HTTPError) as cm:
                self.monitor_get(path)
            self.assertEqual(cm.exception.code, 404)
        self.admin_request("/api/admin/logout", "POST", {}, {"X-CSRF-Token": csrf})
        with self.assertRaises(HTTPError) as cm:
            self.admin_get("/api/admin/config")
        self.assertEqual(cm.exception.code, 401)

    def test_02_admin_flow_through_monitor_gateway(self):
        jar = http.cookiejar.CookieJar()
        opener = build_opener(HTTPCookieProcessor(jar))
        login = self.monitor_request("/api/admin/login", "POST", {"password": "NewStrongAdminPassword-2026"}, opener=opener)
        payload = json.loads(login.read())
        csrf = payload["csrf"]
        self.assertIn("HttpOnly", login.headers["Set-Cookie"])
        status = json.loads(self.monitor_get("/api/admin/status", opener=opener).read())
        self.assertTrue(status["authenticated"])
        cfg_resp = self.monitor_get("/api/admin/config", opener=opener)
        cfg_body = cfg_resp.read().decode()
        self.assertTrue(json.loads(cfg_body)["key_set"])
        self.assertNotIn(API_KEY, cfg_body)
        with self.assertRaises(HTTPError) as cm:
            self.monitor_request("/api/admin/config", "PUT", {"url": "x", "api_key": "x"}, opener=opener)
        self.assertEqual(cm.exception.code, 403)
        logout = self.monitor_request("/api/admin/logout", "POST", {}, {"X-CSRF-Token": csrf}, opener=opener)
        self.assertEqual(logout.status, 200)
        with self.assertRaises(HTTPError) as cm:
            self.monitor_get("/api/admin/config", opener=opener)
        self.assertEqual(cm.exception.code, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
