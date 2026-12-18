"""
鲨鱼求片站 - Flask 后端
对接 TMDB（搜索/详情/图片代理） + 可选 MoviePilot v2（自动下载）
单文件应用，无外部依赖
"""
import os, io, json, sqlite3, logging, threading, time, hmac, secrets, html, re, base64
from functools import wraps
from flask import Flask, request, jsonify, send_file, send_from_directory, abort
import requests
from urllib.parse import urlsplit

# ---------- 配置 ----------
TMDB_API_KEY = os.getenv("TMDB_API_KEY", "")
TMDB_BASE    = "https://api.themoviedb.org/3"
TMDB_IMG     = "https://image.tmdb.org/t/p"
TMDB_LANG    = os.getenv("TMDB_LANG", "zh-CN")
PROXY        = os.getenv("PROXY", "")
BASE_DIR     = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR   = os.path.join(BASE_DIR, "static")
DB_PATH      = os.getenv("DB_PATH", "/app/data/requests.db")
MP_BASE      = os.getenv("MP_BASE", "http://127.0.0.1:13000").rstrip("/")
MP_TOKEN     = os.getenv("MP_TOKEN", "")
EMBY_BASE     = os.getenv("EMBY_BASE", "http://127.0.0.1:8096").rstrip("/")
EMBY_USERNAME = os.getenv("EMBY_USERNAME", "")
EMBY_PASSWORD = os.getenv("EMBY_PASSWORD", "")
EMBY_API_KEY = os.getenv("EMBY_API_KEY", "")
_EMBY_AUTH_TOKEN = ""
_EMBY_AUTH_AT = 0
_AUTH_SESSIONS = {}  # opaque browser session id -> Emby identity; passwords/tokens are never stored here
_AUTH_LOCK = threading.Lock()
AUTH_COOKIE = "shark_emby_session"
TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "")
TG_CHAT_IDS  = [c.strip() for c in os.getenv("TG_CHAT_IDS", "").split(",") if c.strip()]
TG_NOTIFY    = os.getenv("TG_NOTIFY", "1") == "1"
TG_POLL      = os.getenv("TG_POLL", "1") == "1"
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_TOKEN  = os.getenv("ADMIN_TOKEN", "")
_ADMIN_USERNAME_OVERRIDE = ""
_ADMIN_OVERRIDE = ""
_SETTINGS_LOCK = threading.Lock()
SITE_NAME    = os.getenv("SITE_NAME", "鲨鱼求片站")
SITE_NOTICE  = os.getenv("SITE_NOTICE", "本服务仅供自用，请勿对外宣传。请勿点播院线影片。")
QUALITIES    = os.getenv("QUALITIES",
    "1080p,2160p,2160p DoVi,HDR10,4K Remux,BD Remux,SDR Remux").split(",")
PORT         = int(os.getenv("PORT", 8866))
CACHE_TTL    = 86400 * 30  # 图片缓存 30 天

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("seek-panel")

# ---------- HTTP 会话 ----------
_session = requests.Session()
_session.headers["Accept"] = "application/json"

def _normalize_proxy(value):
    value = str(value or "").strip()
    if not value:
        return ""
    if len(value) > 300:
        raise ValueError("代理地址过长")
    if "://" not in value:
        value = "http://" + value
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError:
        raise ValueError("代理地址格式不正确")
    if parts.scheme.lower() not in ("http", "https", "socks5", "socks5h", "socks4"):
        raise ValueError("代理仅支持 http / https / socks5 / socks4")
    if not parts.hostname:
        raise ValueError("代理地址缺少主机名")
    return value

def _apply_proxy():
    if PROXY:
        _session.proxies = {"http": PROXY, "https": PROXY}
    else:
        _session.proxies = {}

_apply_proxy()

def tmdb_get(path, **params):
    params["api_key"]  = TMDB_API_KEY
    params["language"] = TMDB_LANG
    last=None
    for attempt in range(3):
        try:
            r = _session.get(f"{TMDB_BASE}{path}", params=params, timeout=25)
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            last=e
            if attempt<2: time.sleep(.6*(attempt+1))
    raise last

def tmdb_search(kind, q, page=1):
    return tmdb_get(f"/search/{kind}", query=q, page=page, include_adult="false")

def tmdb_detail(kind, tmdb_id):
    app_to = "credits,videos,images"
    if kind == "movie":
        app_to += ",releases"
    return tmdb_get(f"/{kind}/{tmdb_id}", append_to_response=app_to,
                    include_image_language="en,zh-CN")

# ---------- 数据库 ----------
def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    return c

def init_db():
    global MP_BASE, MP_TOKEN, EMBY_BASE, EMBY_API_KEY, PROXY, _ADMIN_OVERRIDE, _ADMIN_USERNAME_OVERRIDE
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS requests (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            tmdb_id        INTEGER NOT NULL,
            media_type     TEXT NOT NULL,              -- movie | tv
            title          TEXT NOT NULL,
            year           TEXT,
            poster_path    TEXT,
            backdrop_path  TEXT,
            overview       TEXT,
            genres         TEXT,                       -- JSON [{id,name}]
            original_title TEXT,
            request_by     TEXT NOT NULL,
            quality        TEXT DEFAULT '1080p',
            note           TEXT,
            status         TEXT DEFAULT 'pending',      -- pending|requested|done|failed|rejected
            mp_task_id     TEXT,
            mp_result      TEXT,
            created_at     TEXT DEFAULT (datetime('now','+8 hours')),
            updated_at     TEXT DEFAULT (datetime('now','+8 hours'))
        );
        """)
        cols={r["name"] for r in c.execute("PRAGMA table_info(requests)")}
        if "request_user_id" not in cols:
            c.execute("ALTER TABLE requests ADD COLUMN request_user_id TEXT")
        if "category" not in cols:
            c.execute("ALTER TABLE requests ADD COLUMN category TEXT")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_requests_user    ON requests(request_by);
        CREATE INDEX IF NOT EXISTS idx_requests_status  ON requests(status);

        CREATE TABLE IF NOT EXISTS announcements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now','+8 hours'))
        );

        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT DEFAULT (datetime('now','+8 hours')),
            level TEXT,
            msg TEXT
        );
        """)
        for setting in c.execute("SELECT key,value FROM app_settings"):
            if setting["key"] == "mp_base" and setting["value"]: MP_BASE=setting["value"].rstrip("/")
            elif setting["key"] == "mp_token" and setting["value"]: MP_TOKEN=setting["value"]
            elif setting["key"] == "emby_base" and setting["value"]: EMBY_BASE=setting["value"].rstrip("/")
            elif setting["key"] == "emby_api_key" and setting["value"]: EMBY_API_KEY=setting["value"]
            elif setting["key"] == "admin_username" and setting["value"]: _ADMIN_USERNAME_OVERRIDE=setting["value"]
            elif setting["key"] == "tg_bot_token" and setting["value"]: TG_BOT_TOKEN=setting["value"]
            elif setting["key"] == "tg_chat_ids" and setting["value"]: TG_CHAT_IDS=[x.strip() for x in setting["value"].split(",") if x.strip()]
            elif setting["key"] == "tg_notify": TG_NOTIFY=setting["value"] == "1"
            elif setting["key"] == "tg_poll": TG_POLL=setting["value"] == "1"
            elif setting["key"] == "admin_token" and setting["value"]: _ADMIN_OVERRIDE=setting["value"]
        row = c.execute("SELECT value FROM app_settings WHERE key='proxy'").fetchone()
        if row is not None:
            PROXY = (row["value"] or "").strip()
        _apply_proxy()
        if c.execute("SELECT COUNT(*) FROM announcements").fetchone()[0] == 0:
            c.execute("INSERT INTO announcements(content) VALUES (?)", (SITE_NOTICE,))

def _row(r):
    d = dict(r)
    if d.get("genres"):
        try: d["genres"] = json.loads(d["genres"])
        except Exception: pass
    if d.get("mp_result"):
        try: d["mp_result"] = json.loads(d["mp_result"])
        except Exception: pass
    return d

def _sort_results_newest(data):
    """Newest release first (full ISO date, missing dates last)."""
    results = data.get("results") if isinstance(data, dict) else None
    if isinstance(results, list):
        results.sort(key=lambda x: (str(x.get("release_date") or x.get("first_air_date") or "") if isinstance(x, dict) else "", float(x.get("popularity") or 0) if isinstance(x, dict) else 0), reverse=True)
    return data

# ---------- MoviePilot v2 客户端 ----------
def _mp_headers():
    return {"X-API-KEY": MP_TOKEN, "Content-Type": "application/json"}

def mp_subscribe(title, tmdb_id, media_type, year="", quality="1080p"):
    """Submit a strict TMDB-identified subscription to current MoviePilot."""
    if not MP_TOKEN:
        raise RuntimeError("MP_TOKEN 未配置")
    media_type = "tv" if media_type == "tv" else "movie"
    try:
        detail = tmdb_get(f"/{media_type}/{int(tmdb_id)}")
    except Exception as e:
        raise RuntimeError(f"TMDB 详情校验失败: {str(e)[:120]}")
    canonical_title = detail.get("name" if media_type == "tv" else "title") or title
    canonical_date = detail.get("first_air_date" if media_type == "tv" else "release_date") or ""
    canonical_year = canonical_date[:4] or str(year or "")
    is_tv = media_type == "tv"
    payload = {
        "title": canonical_title,
        "year": canonical_year,
        "media_type": "tv" if is_tv else "movie",
        "mtype": "电视剧" if is_tv else "电影",
        "tmdbid": int(tmdb_id),
        "media_source": "themoviedb",
        "media_id": str(int(tmdb_id)),
        "source": "themoviedb",
        "season": 1 if is_tv else None,
        "quality": quality or "1080p",
    }
    r = requests.post(f"{MP_BASE}/api/v1/subscribe/", json=payload,
                      headers=_mp_headers(), timeout=60)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"MP HTTP {r.status_code}: {r.text[:300]}")
    try: return r.json()
    except ValueError: return {"response": r.text[:500]}

def mp_search_movie(title, tmdb_id, quality, year="", sync=False, notify=True):
    return mp_subscribe(title, tmdb_id, "movie", year, quality)

def mp_search_tv(title, tmdb_id, quality, year="", sync=False, notify=True):
    return mp_subscribe(title, tmdb_id, "tv", year, quality)

def mp_ping():
    """测试 MP 认证"""
    if not MP_TOKEN:
        return False, "MP_TOKEN 未配置"
    try:
        r = requests.get(f"{MP_BASE}/openapi.json",
                         headers={"X-API-KEY": MP_TOKEN}, timeout=8)
        return r.status_code == 200, f"HTTP {r.status_code}"
    except Exception as e:
        return False, str(e)[:120]

# ---------- Telegram ----------
def tg_api_url():
    return "https://api.telegram.org/bot" + TG_BOT_TOKEN
def tg_send(chat_id, text, reply_markup=None):
    if not TG_BOT_TOKEN or not TG_NOTIFY: return False
    try:
        payload={"chat_id": chat_id, "text": text[:4000],
                 "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup: payload["reply_markup"]=reply_markup
        r = _session.post(f"{tg_api_url()}/sendMessage", json=payload, timeout=30)
        data = r.json()
        if r.status_code == 200 and data.get("ok"):
            return True
        log.warning("TG send API rejected message: %s", data.get("description", "unknown"))
        return False
    except Exception as e:
        log.warning("TG send failed: %s", type(e).__name__)
        return False

def tg_send_photo(chat_id, photo_url, caption, reply_markup=None):
    if not TG_BOT_TOKEN or not TG_NOTIFY: return False
    try:
        payload={"chat_id":chat_id,"photo":photo_url,"caption":caption[:1024],"parse_mode":"HTML"}
        if reply_markup: payload["reply_markup"]=json.dumps(reply_markup,ensure_ascii=False)
        r=_session.post(f"{tg_api_url()}/sendPhoto",json=payload,timeout=45)
        data=r.json()
        return bool(r.status_code==200 and data.get("ok"))
    except Exception as e:
        log.warning("TG photo send failed: %s",type(e).__name__)
        return False

def tg_notify_all(text):
    for cid in TG_CHAT_IDS:
        tg_send(cid, text)

def tg_notify_new(req):
    """紧凑格式求片通知；动态字段 HTML 转义，保留审核操作按钮。"""
    esc=lambda value: html.escape(str(value if value is not None else "-"), quote=False)
    media_type=req.get("media_type")
    category_main=esc(req.get("category_main") or req.get("category") or ("电影" if media_type=="movie" else "剧集"))
    title=esc(req.get("title","未知"))
    username=esc(req.get("request_by","未知"))
    year=esc(req.get("year") or "-")
    genres=req.get("genres") or []
    if isinstance(genres,str):
        try: genres=json.loads(genres)
        except Exception: genres=[genres]
    genre_text="、".join(str(g.get("name", "")) if isinstance(g,dict) else str(g) for g in genres if g) or "-"
    raw_tmdb=str(req.get("tmdb_id", "-"))
    tmdb_id=esc(raw_tmdb)
    tmdb_type="tv" if media_type == "tv" else "movie"
    tmdb_url=f"https://www.themoviedb.org/{tmdb_type}/{raw_tmdb}"
    quality=esc(req.get("quality", "1080p"))
    remark=esc(req.get("note") or "无备注")
    created=esc(req.get("created_at") or "-")
    request_id=esc(req.get("id", ""))
    original=esc(req.get("original_title") or "")
    overview=esc((req.get("overview") or "").strip()[:360])
    rating=req.get("vote_average") or req.get("rating")
    rating_text=f"⭐ {float(rating):.1f}/10" if rating else "⭐ 暂无评分"
    type_text="电影" if media_type=="movie" else "剧集"
    title_line=f"🎬 <b>{title}</b> ({year})"
    if original and original != title: title_line += f"\n　<i>{original}</i>"
    msg=(
        "📥 <b>新求片请求</b>  <code>#"+request_id+"</code>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>请求人</b>：{username}\n"
        f"📂 <b>资源类型</b>：{category_main} · {type_text}\n"
        f"{title_line}\n"
        f"📅 <b>年份</b>：{year}　{rating_text}\n"
        f"🎭 <b>题材</b>：{esc(genre_text)}\n"
        f"⭐ <b>TMDB</b>：<a href=\"{tmdb_url}\">{tmdb_id} ↗</a>\n"
        f"🖼️ <b>画质</b>：{quality}\n"
        f"💬 <b>备注</b>：{remark}\n"
        f"📝 <b>简介</b>：{overview or '暂无简介'}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📅 请求时间：{created}\n"
        "🔖 状态：<b>待入库 · 等待管理员确认</b>"
    )
    try:
        rkb={"inline_keyboard":[
            [{"text":"📥 MP 订阅下载","callback_data":f"mp:{req['id']}"},{"text":"📤 手动上传","callback_data":f"manual:{req['id']}"}],
            [{"text":"🚫 拒绝","callback_data":f"reject:{req['id']}"}]
        ]}
        poster=req.get("poster_path")
        photo_url=f"{TMDB_IMG}/w780{poster}" if poster else ""
        for chat_id in TG_CHAT_IDS:
            if photo_url and tg_send_photo(chat_id,photo_url,msg,rkb):
                continue
            tg_send(chat_id,msg,reply_markup=rkb)
    except Exception as e:
        log.warning("TG request notification failed: %s",type(e).__name__)

def tg_notify_status(rid, old, new, req):
    labels={"pending":"等待管理员确认","requested":"已发送至下载队列","done":"已入库完成","failed":"处理失败","rejected":"管理员拒绝"}
    icons={"pending":"⏳","requested":"📥","done":"✅","failed":"❌","rejected":"🚫"}
    icon=icons.get(new,"🔄")
    title=html.escape(str(req.get("title", "未知")),quote=False)
    user=html.escape(str(req.get("request_by", "未知")),quote=False)
    tg_notify_all(f"{icon} <b>求片状态更新  #{rid}</b>\n━━━━━━━━━━━━━━━━━━\n🎬 <b>{title}</b>\n👤 请求用户：{user}\n📊 当前状态：<b>{labels.get(new,new)}</b>\n━━━━━━━━━━━━━━━━━━")

# ---------- Emby 账号登录 / 库检查 ----------
_emby_lock = threading.Lock()

def emby_token(force=False):
    """使用 Emby 用户名密码登录，缓存服务端返回的 AccessToken。"""
    global _EMBY_AUTH_TOKEN, _EMBY_AUTH_AT
    if not EMBY_USERNAME or not EMBY_PASSWORD:
        return EMBY_API_KEY
    with _emby_lock:
        if _EMBY_AUTH_TOKEN and not force and time.time() - _EMBY_AUTH_AT < 3600:
            return _EMBY_AUTH_TOKEN
        headers = {
            "X-Emby-Authorization": 'MediaBrowser Client="SharkRequest", Device="Server", DeviceId="shark-request-panel", Version="1.0.0"',
            "Content-Type": "application/json",
        }
        try:
            r = requests.post(
                f"{EMBY_BASE}/Users/AuthenticateByName",
                json={"Username": EMBY_USERNAME, "Pw": EMBY_PASSWORD},
                headers=headers, timeout=12)
            r.raise_for_status()
            data = r.json()
            token = data.get("AccessToken") or data.get("SessionInfo", {}).get("AccessToken")
            if not token:
                log.warning("Emby login response had no access token")
                _EMBY_AUTH_TOKEN = ""
                return ""
            _EMBY_AUTH_TOKEN = token
            _EMBY_AUTH_AT = time.time()
            return token
        except Exception as e:
            log.warning("Emby username/password login failed: %s", type(e).__name__)
            _EMBY_AUTH_TOKEN = ""
            return ""

def emby_headers():
    token = emby_token()
    return {"X-Emby-Token": token} if token else {}

def emby_enabled():
    return bool((EMBY_USERNAME and EMBY_PASSWORD) or EMBY_API_KEY)

def emby_check(kind, tmdb_id):
    """查询 Emby 库是否已入库。返回 (in_library, season_detail_or_none)"""
    token = emby_token()
    if not token:
        return False, None
    try:
        r = requests.get(f"{EMBY_BASE}/Items",
            params={"Recursive":"true","IncludeItemTypes": "Movie" if kind == "movie" else "Series", 
                    "Fields":"Overview,SeasonUserData,UserData"},
            headers={"X-Emby-Token": token}, timeout=15)
        if r.status_code != 200:
            return False, None
        items = r.json().get("Items", [])
        # 通过 Path/Name 匹配 tmdb_id 或 name 匹配
        matched = []
        for it in items:
            name = it.get("Name","")
            path = it.get("Path","")
            # TMDB ID 在 emby item metadata 里，通过 path/name 匹配
            if str(tmdb_id) in path or str(tmdb_id) in name:
                matched.append(it)
            else:
                # 尝试匹配 tmdbId 在 path 或 name 中
                for f in ["Path","Name"]:
                    v = it.get(f,"")
                    if f"tmdbid={tmdb_id}" in v.lower():
                        matched.append(it)
                        break
        if not matched:
            # fallback: 名称匹配
            return False, None
        # 剧集：按季汇总
        if kind == "tv":
            series = matched[0]
            series_id = series["Id"]
            r2 = requests.get(f"{EMBY_BASE}/Shows/{series_id}/Seasons",
                headers={"X-Emby-Token": token}, timeout=15)
            seasons = {}
            if r2.status_code == 200:
                for s in r2.json().get("Items", []):
                    sn = s.get("IndexNumber")
                    n = s.get("RecursiveItemCount", 0) or s.get("ChildCount", 0) or 0
                    if sn is not None and sn >= 0:
                        seasons[str(sn)] = {"name": s.get("Name",""), "episodes": n}
            return True, seasons
        # 电影
        return True, {"is_movie": True, "path": matched[0].get("Path","")}
    except Exception as e:
        log.warning(f"Emby check fail: {e}")
        return False, None

def emby_match_catalog(items):
    """Build a TMDB-id index from Emby ProviderIds; gracefully empty if auth/library unavailable."""
    token = emby_token()
    if not token:
        return {}
    result = {}
    headers = {"X-Emby-Token": token}
    for item_type in ("Movie", "Series"):
        try:
            r = requests.get(f"{EMBY_BASE}/Items", params={
                "Recursive":"true", "IncludeItemTypes":item_type,
                "Fields":"ProviderIds,ProductionYear,ChildCount,RecursiveItemCount",
                "Limit":10000
            }, headers=headers, timeout=20)
            if r.status_code != 200: continue
            for item in r.json().get("Items", []):
                providers = item.get("ProviderIds") or {}
                tid = str(providers.get("Tmdb") or providers.get("TMDB") or "").strip()
                if not tid: continue
                result[f"{item_type.lower()}:{tid}"] = {
                    "id":item.get("Id"), "name":item.get("Name"),
                    "year":item.get("ProductionYear"),
                    "episodes":item.get("RecursiveItemCount") or item.get("ChildCount") or 0
                }
        except Exception as e:
            log.warning("Emby catalog lookup failed for %s: %s", item_type, type(e).__name__)
    return result

# ---------- 管理员鉴权 ----------
def current_admin_username():
    return _ADMIN_USERNAME_OVERRIDE or ADMIN_USERNAME

def current_admin_token():
    return _ADMIN_OVERRIDE or ADMIN_TOKEN

def _portal_admin_request():
    return request.headers.get("X-Seek-Admin", "") == "1" and request.remote_addr in ("127.0.0.1", "::1")

def _portal_sso_user():
    if request.headers.get("X-Seek-Portal-Admin", "") == "1" and request.remote_addr in ("127.0.0.1", "::1"):
        return {"user": "管理员", "user_id": "portal-admin", "created": time.time()}
    return None

def _portal_emby_user():
    raw = request.headers.get("X-Seek-Portal-User", "")
    if not raw or request.remote_addr not in ("127.0.0.1", "::1"):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8"))
        uid = str(payload.get("id") or "")[:128]
        name = str(payload.get("name") or "")[:128]
        if uid and name:
            return {"user": name, "user_id": "emby:" + uid, "created": time.time()}
    except Exception:
        pass
    return None

GUEST_COOKIE = "seek_guest"

def _guest_identity():
    gid = request.cookies.get(GUEST_COOKIE, "")
    fresh = False
    if not re.fullmatch(r"[0-9a-f]{8,32}", gid or ""):
        gid = secrets.token_hex(4)
        fresh = True
    return {"user": "访客-" + gid[:4], "user_id": "guest-" + gid, "created": time.time()}, gid, fresh

def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        # The portal gateway validates the main Emby Live admin session and injects
        # this loopback-only header. seek-panel no longer has its own admin login.
        if _portal_admin_request():
            return fn(*args, **kwargs)
        return jsonify({"error":"admin_login_required"}), 401
    wrapped.__name__ = fn.__name__
    return wrapped

# ---------- Flask App ----------
app = Flask(__name__, static_folder=STATIC_DIR)

@app.get("/")
def home():
    return send_from_directory(STATIC_DIR, "index.html")

@app.get("/admin")
@app.get("/admin/")
def admin_home():
    return send_from_directory(STATIC_DIR, "admin.html")

@app.get("/<path:fname>")
def static_files(fname):
    if fname in ("style.css", "app.js", "admin.css", "admin.js", "admin.html", "admin-manifest.json", "admin-sw.js", "admin-icon-192.png", "admin-icon-512.png", "favicon.ico"): 
        return send_from_directory(STATIC_DIR, fname)
    abort(404)

@app.get("/api/health")
def api_health():
    mp_ok, mp_info = mp_ping()
    return jsonify({"status":"ok", "site":SITE_NAME,
                    "mp_enabled": bool(MP_TOKEN), "mp_ok": mp_ok, "mp_info": mp_info})

@app.get("/api/site")
def api_site():
    return jsonify({"name": SITE_NAME, "notice": SITE_NOTICE,
                    "qualities": QUALITIES, "mp_enabled": bool(MP_TOKEN),
                    "emby_login_enabled": False})

@app.post("/api/auth/login")
def api_auth_login():
    return jsonify({"error": "求片站已取消账号密码登录，直接搜索求片即可"}), 403

@app.get("/api/auth/me")
def api_auth_me():
    portal = _portal_emby_user() or _portal_sso_user()
    if portal:
        return jsonify({"authenticated": True, "user": portal["user"], "userId": portal["user_id"], "sso": True})
    guest, gid, fresh = _guest_identity()
    resp = jsonify({"authenticated": True, "user": guest["user"], "userId": guest["user_id"], "sso": False, "guest": True})
    if fresh:
        resp.set_cookie(GUEST_COOKIE, gid, httponly=True, samesite="Lax", secure=request.is_secure, max_age=30*86400, path="/")
    return resp

@app.post("/api/auth/logout")
def api_auth_logout():
    sid=request.cookies.get(AUTH_COOKIE,"")
    with _AUTH_LOCK: _AUTH_SESSIONS.pop(sid,None)
    resp=jsonify({"ok":True}); resp.delete_cookie(AUTH_COOKIE,path="/")
    return resp

@app.get("/api/announcements")
def api_announcements():
    with _conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM announcements ORDER BY id DESC LIMIT 5")]
    return jsonify(rows)

@app.post("/api/announcements")
@admin_required
def api_post_announcement():
    d = request.get_json(silent=True) or {}
    if not d.get("content", "").strip():
        return jsonify({"error":"empty content"}), 400
    with _conn() as c:
        c.execute("INSERT INTO announcements(content) VALUES (?)", (d["content"].strip()[:500],))
    return jsonify({"ok":True})

@app.delete("/api/announcements/<int:aid>")
@admin_required
def api_del_announcement(aid):
    with _conn() as c:
        c.execute("DELETE FROM announcements WHERE id=?", (aid,))
    return jsonify({"ok":True})

# ---------- 搜索 ----------
@app.get("/api/search")
def api_search():
    q = (request.args.get("q") or "").strip()
    kind = request.args.get("type", "multi") or "multi"
    if kind not in ("multi","tv","movie"): kind = "multi"
    try: page = max(1, int(request.args.get("page",1)))
    except: page = 1
    if not q:
        return jsonify({"error":"empty query"}), 400
    try:
        data = tmdb_search(kind, q, page)
        return jsonify(_sort_results_newest(data))
    except Exception as e:
        log.error(f"search {q}: {e}")
        return jsonify({"error":str(e)[:200]}), 502

# ---------- 分类发现 ----------
@app.get("/api/category")
def api_category():
    category = (request.args.get("category") or "trending").lower()
    try: page = max(1, min(int(request.args.get("page", 1)), 500))
    except ValueError: page = 1
    specs = {
        "trending": ("/trending/all/week", {"include_adult":"false"}),
        "cn-movies": ("/discover/movie", {"with_original_language":"zh", "region":"CN", "sort_by":"popularity.desc", "include_adult":"false"}),
        "western-movies": ("/discover/movie", {"with_origin_country":"US|GB|CA|AU", "sort_by":"popularity.desc", "include_adult":"false"}),
        "kr-dramas": ("/discover/tv", {"with_origin_country":"KR", "with_original_language":"ko", "sort_by":"popularity.desc", "include_adult":"false"}),
        "jp-dramas": ("/discover/tv", {"with_origin_country":"JP", "with_original_language":"ja", "without_genres":"16", "sort_by":"popularity.desc", "include_adult":"false"}),
        "anime": ("/discover/tv", {"with_genres":"16", "with_original_language":"ja", "sort_by":"popularity.desc", "include_adult":"false"}),
        "cn-dramas": ("/discover/tv", {"with_origin_country":"CN|TW|HK", "with_original_language":"zh", "sort_by":"popularity.desc", "include_adult":"false"}),
        "documentaries": ("/discover/movie", {"with_genres":"99", "sort_by":"popularity.desc", "include_adult":"false"}),
        "variety": ("/discover/tv", {"with_genres":"10764", "sort_by":"popularity.desc", "include_adult":"false"}),
    }
    if category not in specs:
        return jsonify({"error":"unknown category"}), 400
    path, params = specs[category]
    # 前端分类面板的可选筛选：媒体类型、风格、年份、语言、排序
    media_type = (request.args.get("media_type") or "").lower()
    genre = (request.args.get("genre") or "").strip()
    year = (request.args.get("year") or "").strip()
    language = (request.args.get("language") or "").strip()
    country = (request.args.get("country") or "").strip()
    sort = (request.args.get("sort") or "").strip()
    if category == "anime":
        anime_type = media_type if media_type in ("movie", "tv") else "tv"
        path = "/discover/movie" if anime_type == "movie" else "/discover/tv"
        params = {"with_genres":"16", "sort_by":"popularity.desc", "include_adult":"false"}
        if not language: params["with_original_language"]="ja"
    elif category in ("documentaries", "variety") and media_type in ("movie", "tv"):
        path = "/discover/movie" if media_type == "movie" else "/discover/tv"
        params = {"with_genres":"99" if category=="documentaries" else "10764", "sort_by":"popularity.desc", "include_adult":"false"}
    elif media_type in ("movie", "tv") and path.startswith("/discover/"):
        path = "/discover/movie" if media_type == "movie" else "/discover/tv"
        params.pop("with_origin_country", None)
        params.pop("with_original_language", None)
    if genre:
        genre_ids=[x for x in genre.split(",") if x.isdigit()]
        if genre_ids: params["with_genres"] = ",".join(genre_ids)
    if year.isdigit() and len(year) == 4:
        params["primary_release_year" if "/movie" in path else "first_air_date_year"] = year
    if language and len(language) <= 8: params["with_original_language"] = language
    if country and all(x.isalpha() and len(x)==2 for x in country.split("|")):
        params["with_origin_country"] = country
    if sort in ("popularity.desc", "vote_average.desc", "first_air_date.desc", "primary_release_date.desc"):
        params["sort_by"] = sort
    elif path.startswith("/discover/movie"):
        params["sort_by"] = "primary_release_date.desc"
        params["primary_release_date.lte"] = time.strftime("%Y-%m-%d")
    elif path.startswith("/discover/tv"):
        params["sort_by"] = "first_air_date.desc"
        params["first_air_date.lte"] = time.strftime("%Y-%m-%d")
    try:
        data = tmdb_get(path, page=page, **params)
        default_type = "movie" if "/movie" in path else "tv"
        for item in data.get("results", []):
            item.setdefault("media_type", default_type)
        data = _sort_results_newest(data)
        data["category"] = category
        return jsonify(data)
    except Exception as e:
        log.error("category %s failed: %s", category, e)
        return jsonify({"error":str(e)[:200]}), 502

# ---------- TMDB 最新推荐 ----------
@app.get("/api/latest")
def api_latest():
    try:
        data = tmdb_get("/trending/all/week", page=1, include_adult="false")
        data["results"] = [x for x in data.get("results", []) if x.get("media_type") in ("movie", "tv")]
        return jsonify(_sort_results_newest(data))
    except Exception as e:
        log.error(f"latest {e}")
        return jsonify({"error": str(e)[:200]}), 502

# ---------- 详情 ----------
@app.get("/api/detail")
def api_detail():
    kind = request.args.get("type")
    if kind not in ("tv","movie"):
        return jsonify({"error":"invalid type"}), 400
    try: tmdb_id = int(request.args.get("id"))
    except: return jsonify({"error":"invalid id"}), 400
    try:
        data = tmdb_detail(kind, tmdb_id)
        return jsonify(data)
    except Exception as e:
        log.error(f"detail {kind}/{tmdb_id}: {e}")
        return jsonify({"error":str(e)[:200]}), 502

# ---------- 图片代理 ----------
@app.get("/api/img/<path:path>")
def api_img(path):
    if not path or len(path) > 240 or ".." in path or "\\" in path or path.startswith("/"):
        return jsonify({"error": "invalid path"}), 400
    size = request.args.get("s", "w500") or "w500"
    # 安全检查
    if size not in ("w92","w185","w342","w500","w780","original","w154"):
        size = "w500"
    url = f"{TMDB_IMG}/{size}/{path}"
    try:
        # TMDB 图片偶发 EOF，重试一次；复用带 mihomo 代理的会话
        last = None
        for attempt in range(2):
            try:
                r = _session.get(url, timeout=20)
                if r.status_code == 200 and r.content:
                    resp = send_file(io.BytesIO(r.content),
                                     mimetype=r.headers.get("content-type","image/jpeg"),
                                     max_age=CACHE_TTL)
                    resp.headers["Cache-Control"] = "public, max-age=2592000"
                    return resp
                last = f"HTTP {r.status_code}"
            except requests.RequestException as e:
                last = str(e)
                if attempt == 0:
                    time.sleep(.25)
        log.warning(f"img {path}: {last}")
        return jsonify({"error": "TMDB 图片暂时不可用"}), 502
    except Exception as e:
        log.warning(f"img {path}: {e}")
        return jsonify({"error":str(e)[:200]}), 502

# ---------- 我的求片 ----------
@app.get("/api/requests")
def api_list_requests():
    status = request.args.get("status")
    try:
        limit = max(1, min(int(request.args.get("limit", 200) or 200), 500))
    except (TypeError, ValueError):
        limit = 200
    is_admin = _portal_admin_request() or _portal_sso_user() is not None
    current = _portal_emby_user() or _portal_sso_user()
    fresh = False
    gid = None
    if is_admin:
        user = request.args.get("user")
    else:
        if not current:
            guest, gid, fresh = _guest_identity()
            current = guest
        user = None  # never let a caller select another user's requests
    with _conn() as c:
        q = "SELECT * FROM requests"; w=[]; args=[]
        if is_admin:
            if user: w.append("request_by = ?"); args.append(user)
        else:
            w.append("(request_user_id = ? OR ((request_user_id IS NULL OR request_user_id = '') AND request_by = ?))")
            args.extend([current.get("user_id") or current.get("user"), current.get("user")])
        if status: w.append("status = ?"); args.append(status)
        if w: q += " WHERE " + " AND ".join(w)
        q += " ORDER BY id DESC LIMIT ?"; args.append(limit)
        rows = [_row(r) for r in c.execute(q, args)]
    resp = jsonify(rows)
    if gid is not None:
        resp.set_cookie(GUEST_COOKIE, gid, httponly=True, samesite="Lax", secure=request.is_secure, max_age=30*86400, path="/")
    return resp

@app.post("/api/requests")
def api_add_request():
    d = request.get_json(silent=True) or {}
    session = _portal_emby_user() or _portal_sso_user()
    if not session:
        session, _, _ = _guest_identity()
    d["request_by"]=session["user"]
    d["request_user_id"]=session.get("user_id") or session["user"]
    for k in ("tmdb_id","media_type","title"):
        if not d.get(k):
            return jsonify({"error":f"missing {k}"}), 400
    kind = d["media_type"]
    if kind not in ("tv","movie"):
        return jsonify({"error":"invalid media_type"}), 400
    try: tmdb_id = int(d["tmdb_id"])
    except: return jsonify({"error":"invalid tmdb_id"}), 400

    # 去重：同一用户+同一 TMDB 项+未 done 状态时，不重复提交
    with _conn() as c:
        dup = c.execute("""SELECT id FROM requests
            WHERE tmdb_id=? AND media_type=? AND request_by=? AND status IN ('pending','requested')""",
            (tmdb_id, kind, d["request_by"])).fetchone()
        if dup:
            return jsonify({"error":"已在求片队列中", "id": dup["id"]}), 409
    quality  = d.get("quality") or "1080p"
    note     = (d.get("note") or "")[:200]
    overview = (d.get("overview") or "")[:800]
    genres   = json.dumps(d.get("genres") or [], ensure_ascii=False)
    with _conn() as c:
        cur = c.execute("""INSERT INTO requests
            (tmdb_id, media_type, title, year, poster_path, backdrop_path,
             overview, genres, original_title, request_by, request_user_id, category, quality, note)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (tmdb_id, kind, d["title"], d.get("year"),
             d.get("poster_path"), d.get("backdrop_path"),
             overview, genres, d.get("original_title"), d["request_by"], d["request_user_id"], d.get("category") or ("电影" if kind=="movie" else "剧集"), quality, note))
        rid = cur.lastrowid

    mp_out = None
    mp_err = None
    # 所有求片默认先等管理员审核；只有 TG 点“确认并 MP 搜索”才下发
    if MP_TOKEN and d.get("auto_mp", False):
        try:
            mp_out = (mp_search_tv if kind == "tv" else mp_search_movie)(
                d["title"], tmdb_id, quality)
            with _conn() as c:
                c.execute("""UPDATE requests SET
                    status='requested',
                    mp_task_id=?,
                    mp_result=?,
                    updated_at=datetime('now','+8 hours') WHERE id=?""",
                    (str(mp_out.get("id") or "")[:64] if isinstance(mp_out, dict) else "",
                     json.dumps(mp_out, ensure_ascii=False)[:3000], rid))
        except Exception as e:
            mp_err = str(e)[:200]
            log.warning(f"mp search fail for #{rid}: {mp_err}")
            with _conn() as c:
                c.execute("""UPDATE requests SET
                    note = COALESCE(note,'') || ' | MP: ' || ?,
                    updated_at=datetime('now','+8 hours') WHERE id=?""",
                    (mp_err, rid))

    # TG 通知
    try:
        with _conn() as c:
            row = c.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
            if row:
                tg_notify_new(_row(row))
    except Exception as e:
        log.warning(f"TG notify new fail: {e}")

    return jsonify({"id": rid, "ok": True, "mp": mp_out, "mp_error": mp_err})

@app.patch("/api/requests/<int:rid>")
@admin_required
def api_update_request(rid):
    d = request.get_json(silent=True) or {}
    allowed = {"status","quality","note","request_by"}
    sets, args = [], []
    for k in allowed:
        if k in d:
            sets.append(f"{k} = ?"); args.append(d[k])
    if not sets:
        return jsonify({"error":"nothing to update"}), 400
    # 记录旧状态，用于 TG 通知
    old_status = None
    with _conn() as c:
        r = c.execute("SELECT status FROM requests WHERE id=?", (rid,)).fetchone()
        if r: old_status = r["status"]
    sets.append("updated_at = datetime('now','+8 hours')")
    with _conn() as c:
        c.execute(f"UPDATE requests SET {', '.join(sets)} WHERE id=?", args + [rid])
    # 状态变更时 TG 通知
    if "status" in d and d["status"] != old_status:
        try:
            with _conn() as c:
                row = c.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
                if row:
                    tg_notify_status(rid, old_status, d["status"], _row(row))
        except Exception as e:
            log.warning(f"TG notify status fail: {e}")
    return jsonify({"ok":True})

# ---------- Emby 库检查 API ----------
@app.get("/api/emby/check")
def api_emby_check():
    kind = request.args.get("type")
    if kind not in ("tv","movie"):
        return jsonify({"error":"invalid type"}), 400
    try: tmdb_id = int(request.args.get("id"))
    except: return jsonify({"error":"invalid id"}), 400
    in_lib, detail = emby_check(kind, tmdb_id)
    return jsonify({"in_library": in_lib, "detail": detail,
                    "emby_enabled": emby_enabled()})

@app.get("/api/emby/status")
def api_emby_status():
    token = emby_token()
    return jsonify({"enabled": emby_enabled(), "connected": bool(token)})

@app.post("/api/emby/match")
def api_emby_match():
    if not emby_enabled():
        return jsonify({"enabled":False,"items":{}})
    d=request.get_json(silent=True) or {}
    requested=d.get("items") or []
    if not isinstance(requested,list): return jsonify({"error":"items must be a list"}),400
    requested=requested[:80]
    index=emby_match_catalog(requested)
    found={}
    for obj in requested:
        try:
            kind="movie" if obj.get("type")=="movie" else "series"
            key=f"{kind}:{int(obj.get('id'))}"
            if key in index: found[str(obj.get("type"))+":"+str(obj.get("id"))]=index[key]
        except (TypeError,ValueError,AttributeError): continue
    return jsonify({"enabled":True,"items":found})

@app.delete("/api/requests/<int:rid>")
@admin_required
def api_del_request(rid):
    with _conn() as c:
        c.execute("DELETE FROM requests WHERE id=?", (rid,))
    return jsonify({"ok":True})

@app.get("/api/requests/stats")
def api_stats():
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT status, COUNT(*) c FROM requests GROUP BY status")]
    total = sum(r["c"] for r in rows)
    return jsonify({"total": total, "by_status": {r["status"]: r["c"] for r in rows}})

@app.post("/api/admin/login")
def api_admin_login():
    return jsonify({"error": "已改为使用主项目管理员登录", "sso": True}), 403

@app.get("/api/admin/settings")
@admin_required
def api_admin_get_settings():
    return jsonify({"admin_username":current_admin_username(),"mp_base":MP_BASE,"mp_configured":bool(MP_TOKEN),"admin_password_configured":bool(current_admin_token()),"emby_base":EMBY_BASE,"emby_configured":bool(EMBY_API_KEY or (EMBY_USERNAME and EMBY_PASSWORD)),"tg_configured":bool(TG_BOT_TOKEN and TG_CHAT_IDS),"tg_chat_ids":TG_CHAT_IDS,"tg_notify":TG_NOTIFY,"tg_poll":TG_POLL,"emby_login_required":True,"proxy":PROXY,"proxy_configured":bool(PROXY)})

@app.post("/api/admin/settings")
@admin_required
def api_admin_save_settings():
    global MP_BASE, MP_TOKEN, EMBY_BASE, EMBY_API_KEY, TG_BOT_TOKEN, TG_CHAT_IDS, TG_NOTIFY, TG_POLL, PROXY, _ADMIN_OVERRIDE
    data=request.get_json(silent=True) or {}
    mp_base=str(data.get("mp_base", MP_BASE)).strip().rstrip("/")
    emby_base=str(data.get("emby_base", EMBY_BASE)).strip().rstrip("/")
    new_proxy = None
    if data.get("proxy") is not None:
        try:
            new_proxy = _normalize_proxy(data.get("proxy"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
    new_emby_key=data.get("emby_api_key")
    new_tg_token=data.get("tg_bot_token")
    new_tg_chats=str(data.get("tg_chat_ids", "")).strip()
    new_tg_notify=data.get("tg_notify")
    new_tg_poll=data.get("tg_poll")
    if emby_base and not emby_base.startswith(("http://","https://")):
        return jsonify({"error":"Emby 地址必须以 http:// 或 https:// 开头"}),400
    if mp_base and not mp_base.startswith(("http://","https://")):
        return jsonify({"error":"MoviePilot 地址必须以 http:// 或 https:// 开头"}),400
    new_mp_token=data.get("mp_token")
    # Admin credentials are managed by the main Emby Live project (/admin).
    new_admin=None
    new_username=""
    with _SETTINGS_LOCK:
        MP_BASE=mp_base or MP_BASE
        EMBY_BASE=emby_base or EMBY_BASE
        if new_mp_token is not None and str(new_mp_token).strip(): MP_TOKEN=str(new_mp_token).strip()
        if new_emby_key is not None and str(new_emby_key).strip(): EMBY_API_KEY=str(new_emby_key).strip()
        if new_tg_token is not None and str(new_tg_token).strip(): TG_BOT_TOKEN=str(new_tg_token).strip()
        if data.get("tg_chat_ids") is not None: TG_CHAT_IDS=[x.strip() for x in new_tg_chats.split(",") if x.strip()]
        if new_tg_notify is not None: TG_NOTIFY=bool(new_tg_notify)
        if new_tg_poll is not None: TG_POLL=bool(new_tg_poll)
        if new_proxy is not None: PROXY=new_proxy
    if new_proxy is not None:
        _apply_proxy()
    with _conn() as c:
        c.execute("INSERT INTO app_settings(key,value) VALUES('emby_base',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(EMBY_BASE,))
        if new_emby_key is not None and str(new_emby_key).strip():
            c.execute("INSERT INTO app_settings(key,value) VALUES('emby_api_key',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(EMBY_API_KEY,))
        if new_tg_token is not None and str(new_tg_token).strip():
            c.execute("INSERT INTO app_settings(key,value) VALUES('tg_bot_token',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(TG_BOT_TOKEN,))
        if data.get("tg_chat_ids") is not None:
            c.execute("INSERT INTO app_settings(key,value) VALUES('tg_chat_ids',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(",".join(TG_CHAT_IDS),))
        if new_tg_notify is not None:
            c.execute("INSERT INTO app_settings(key,value) VALUES('tg_notify',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",("1" if TG_NOTIFY else "0",))
        if new_tg_poll is not None:
            c.execute("INSERT INTO app_settings(key,value) VALUES('tg_poll',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",("1" if TG_POLL else "0",))
        if new_proxy is not None:
            c.execute("INSERT INTO app_settings(key,value) VALUES('proxy',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(PROXY,))
    return jsonify({"ok":True,"mp_base":MP_BASE,"mp_configured":bool(MP_TOKEN),"emby_base":EMBY_BASE,"emby_configured":bool(EMBY_API_KEY or (EMBY_USERNAME and EMBY_PASSWORD)),"proxy":PROXY,"proxy_configured":bool(PROXY)})

@app.post("/api/admin/proxy/test")
@admin_required
def api_admin_proxy_test():
    data=request.get_json(silent=True) or {}
    try:
        test_proxy=_normalize_proxy(data.get("proxy", PROXY))
    except ValueError as e:
        return jsonify({"ok":False,"error":str(e)}),400
    probe=requests.Session()
    probe.headers["Accept"]="application/json"
    if test_proxy:
        probe.proxies={"http":test_proxy,"https":test_proxy}
    try:
        r=probe.get(f"{TMDB_BASE}/configuration", params={"api_key":TMDB_API_KEY}, timeout=12)
        if r.status_code==200:
            return jsonify({"ok":True,"proxy":test_proxy,"message":"代理连接 TMDB 正常"})
        return jsonify({"ok":False,"error":f"TMDB 返回 HTTP {r.status_code}"}),502
    except requests.RequestException as e:
        return jsonify({"ok":False,"error":"代理连接失败："+type(e).__name__}),502

@app.post("/api/tg/test")
@admin_required
def api_tg_test():
    if not TG_BOT_TOKEN:
        return jsonify({"ok":False,"error":"TG_BOT_TOKEN 未配置"}),503
    results={}
    for chat_id in TG_CHAT_IDS:
        try:
            r=_session.post(f"{tg_api_url()}/sendMessage",json={"chat_id":chat_id,"text":"✅ 鲨鱼求片站 Bot 通知测试成功"},timeout=45)
            data=r.json(); results[chat_id]={"ok":bool(r.ok and data.get("ok")),"description":data.get("description","")}
        except Exception as e:
            results[chat_id]={"ok":False,"description":type(e).__name__}
    return jsonify({"ok":bool(results) and all(x["ok"] for x in results.values()),"results":results})

@app.get("/api/admin/overview")
@admin_required
def api_admin_overview():
    with _conn() as c:
        total = c.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        by_status = {r["status"]: r["n"] for r in c.execute(
            "SELECT status,COUNT(*) n FROM requests GROUP BY status")}
        users = c.execute("SELECT COUNT(DISTINCT request_by) FROM requests").fetchone()[0]
        recent = [_row(r) for r in c.execute(
            "SELECT * FROM requests ORDER BY id DESC LIMIT 12")]
        queue = c.execute("SELECT COUNT(*) FROM requests WHERE status IN ('pending','requested')").fetchone()[0]
        latest_notice = c.execute("SELECT * FROM announcements ORDER BY id DESC LIMIT 1").fetchone()
    return jsonify({"total": total, "by_status": by_status, "users": users,
                    "queue": queue, "recent": recent,
                    "notice": dict(latest_notice) if latest_notice else None,
                    "site": SITE_NAME, "admin_enabled": bool(ADMIN_TOKEN),
                    "emby_enabled": emby_enabled(), "tg_enabled": bool(TG_BOT_TOKEN)})

@app.get("/api/admin/requests")
@admin_required
def api_admin_requests():
    status = request.args.get("status", "")
    qtext = (request.args.get("q") or "").strip()
    try: limit = min(max(int(request.args.get("limit", 200)), 1), 500)
    except ValueError: limit = 200
    sql = "SELECT * FROM requests WHERE 1=1"; args = []
    if status:
        sql += " AND status=?"; args.append(status)
    if qtext:
        like = "%" + qtext + "%"
        sql += " AND (title LIKE ? OR request_by LIKE ? OR CAST(id AS TEXT) LIKE ?)"
        args.extend([like, like, like])
    sql += " ORDER BY id DESC LIMIT ?"; args.append(limit)
    with _conn() as c:
        rows = [_row(r) for r in c.execute(sql, args)]
    return jsonify(rows)

@app.post("/api/admin/requests/bulk-status")
@admin_required
def api_admin_bulk_status():
    d = request.get_json(silent=True) or {}
    ids = d.get("ids") or []
    status = d.get("status")
    if status not in ("pending", "requested", "done", "failed", "rejected"):
        return jsonify({"error":"无效状态"}), 400
    try: ids = list(dict.fromkeys(int(x) for x in ids))[:200]
    except (ValueError, TypeError): return jsonify({"error":"ids 格式错误"}), 400
    if not ids: return jsonify({"error":"未选择记录"}), 400
    changed = 0
    for rid in ids:
        with _conn() as c:
            old = c.execute("SELECT status FROM requests WHERE id=?", (rid,)).fetchone()
            if not old: continue
            c.execute("UPDATE requests SET status=?,updated_at=datetime('now','+8 hours') WHERE id=?", (status,rid))
            row = c.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
        changed += 1
        if old["status"] != status:
            try: tg_notify_status(rid, old["status"], status, _row(row))
            except Exception as e: log.warning("TG bulk notification failed: %s", e)
    return jsonify({"ok":True,"updated":changed})


# ---------- Telegram Bot 交互轮询 ----------
_TG_STOP = threading.Event()
_TG_OFFSET = 0
_TG_ALLOWED = set(TG_CHAT_IDS)
_TG_LABEL = {"pending":"待处理", "requested":"已下发", "done":"已入库", "failed":"失败", "rejected":"已拒绝"}

def _tg_reply(chat_id, text, parse_mode=None):
    # 对交互命令回复，即使 TG_NOTIFY 关闭也允许回复
    if not TG_BOT_TOKEN: return
    try:
        payload = {"chat_id":str(chat_id), "text":text[:4000], "disable_web_page_preview":True}
        if parse_mode: payload["parse_mode"] = parse_mode
        _session.post(f"{tg_api_url()}/sendMessage", json=payload, timeout=20)
    except Exception as e:
        log.warning("TG reply failed: %s", e)

def _fmt_ticks(ticks):
    try:
        seconds = max(0, int(float(ticks) / 10000000))
    except (TypeError, ValueError):
        return ""
    h, m = divmod(seconds // 60, 60)
    return f"{h}:{m:02d}" if h else f"{m}:{seconds % 60:02d}"


def _portal_live_snapshot():
    """Read the same sanitized live snapshot the user monitor displays."""
    admin_url = os.getenv("ADMIN_INTERNAL_URL", "").rstrip("/")
    key_file = os.getenv("INTERNAL_KEY_FILE", "")
    if not admin_url or not key_file:
        return None
    try:
        token = open(key_file, encoding="ascii").read().strip()
        if not token:
            return None
        r = requests.get(admin_url + "/internal/snapshot", headers={"X-Internal-Token": token}, timeout=10)
        if r.status_code != 200:
            return None
        snap = r.json()
        return snap if isinstance(snap, dict) else None
    except Exception:
        return None

def _tg_playing_text():
    snap = _portal_live_snapshot()
    stale = False
    if snap is not None:
        if not snap.get("configured"):
            return "⚠️ 主监控尚未配置 Emby，请先在管理员后台配置 Emby 连接。"
        sessions = snap.get("sessions") if isinstance(snap.get("sessions"), list) else []
        stale = bool(snap.get("stale"))
    else:
        token = emby_token()
        if not token:
            return "⚠️ Emby 尚未配置或无法获取访问令牌，请先在后台对接设置检查 Emby。"
        try:
            r = requests.get(f"{EMBY_BASE.rstrip('/')}/Sessions", headers={"X-Emby-Token": token}, timeout=15)
            if r.status_code != 200:
                return f"⚠️ 读取 Emby 会话失败（HTTP {r.status_code}）。"
            sessions = r.json()
            if not isinstance(sessions, list):
                return "⚠️ Emby 会话响应格式异常。"
        except Exception as e:
            log.warning("TG /bf Emby request failed: %s", type(e).__name__)
            return "⚠️ 暂时连不上 Emby，请稍后重试。"
    active = [s for s in sessions if isinstance(s, dict) and s.get("NowPlayingItem")]
    if not active:
        return "📭 当前没有正在播放的会话。"
    esc = lambda v: html.escape(str(v or ""), quote=False)
    blocks = [f"🎬 <b>当前正在播放</b> · {len(active)} 个会话"]
    if stale:
        blocks.insert(0, "⚠️ 监控快照正在重试同步，以下为最近一次数据")
    now_text = time.strftime("%Y-%m-%d %H:%M:%S")
    for s in active:
        item = s.get("NowPlayingItem") or {}
        play = s.get("PlayState") or {}
        user = s.get("UserName") or "未知用户"
        device = s.get("DeviceName") or "未知设备"
        client = s.get("Client") or ""
        device_line = f"{device}（{client}）" if client else device
        season = item.get("ParentIndexNumber")
        episode = item.get("IndexNumber")
        ep = f"S{season:02d}E{episode:02d}" if isinstance(season, int) and isinstance(episode, int) else ""
        if item.get("Type") == "Episode" and item.get("SeriesName"):
            title_text = f"{item['SeriesName']} {ep}".strip()
        else:
            title_text = item.get("Name") or "未知影片"
        state = "⏸️ 已暂停" if play.get("IsPaused") else "▶️ 播放中"
        lines = [f"{state} · <b>{esc(title_text)}</b>",
                 f"👤 用户：{esc(user)}",
                 f"📺 设备：{esc(device_line)}"]
        pos = _fmt_ticks(play.get("PositionTicks"))
        total = _fmt_ticks(item.get("RunTimeTicks"))
        if total and item.get("RunTimeTicks"):
            try:
                pct = min(100.0, max(0.0, float(play.get("PositionTicks") or 0) / float(item["RunTimeTicks"]) * 100))
            except (TypeError, ValueError, ZeroDivisionError):
                pct = 0.0
            lines.append(f"🕐 进度：{pct:.1f}%（{pos or '0:00'} / {total}）")
        elif pos and pos != "0:00":
            lines.append(f"🕐 进度：{pos}")
        else:
            lines.append("🕐 进度：—")
        lines.append("🖥 服务器：Emby")
        if s.get("TranscodingInfo"):
            lines.append("⚡ 转码中")
        lines.extend(["", f"🕐 {now_text}"])
        overview = str(item.get("Overview") or "").strip()
        episode_name = str(item.get("Name") or "").strip() if item.get("Type") == "Episode" else ""
        detail = ""
        if episode_name and episode_name != item.get("SeriesName"):
            detail = f"📖 {episode_name}" + (f" · {overview}" if overview else "")
        elif overview:
            detail = f"📖 {overview}"
        if detail:
            lines.extend(["", f"<blockquote>{esc(detail[:600])}</blockquote>"])
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _tg_command(chat_id, text, username=""):
    parts = (text or "").strip().split()
    if not parts: return
    cmd = parts[0].split("@",1)[0].lower()
    if cmd in ("/start", "/help"):
        _tg_reply(chat_id, "🐳 鲨鱼求片站管理 Bot\n\n/list — 查看待处理和已下发求片\n/all — 最近求片记录\n/bf — 当前正在播放的用户、设备和影片\n/approve <编号> — MP 订阅下载\n/reject <编号> — 拒绝求片\n\n新求片消息中可直接选择：\n📥 MP 订阅下载\n📤 手动上传\n🚫 拒绝")
        return
    if cmd == "/bf":
        _tg_reply(chat_id, _tg_playing_text(), parse_mode="HTML")
        return
    if cmd in ("/list", "/all"):
        status_filter = "" if cmd == "/all" else " AND status IN ('pending','requested')"
        with _conn() as c:
            rows = c.execute("SELECT id,title,media_type,request_by,quality,status FROM requests WHERE 1=1"+status_filter+" ORDER BY id DESC LIMIT 20").fetchall()
        if not rows:
            _tg_reply(chat_id,"当前没有待处理求片 ✅"); return
        lines=["📋 最近求片："]
        for r in rows:
            icon="📺" if r["media_type"]=="tv" else "🎬"
            lines.append(f"#{r['id']} {icon} {r['title']}\n　{r['request_by']} · {r['quality']} · {_TG_LABEL.get(r['status'],r['status'])}")
        _tg_reply(chat_id,"\n".join(lines)); return
    actions={"/approve":"mp", "/reject":"rejected"}
    if cmd in actions:
        if len(parts)<2 or not parts[1].lstrip("#").isdigit():
            _tg_reply(chat_id,"用法："+cmd+" <求片编号>，例如："+cmd+" 12"); return
        rid=int(parts[1].lstrip("#")); new=actions[cmd]
        if new == "mp":
            _tg_callback({"id":f"cmd-{rid}","from":{"id":chat_id},"message":{"chat":{"id":chat_id},"message_id":0},"data":f"mp:{rid}"})
            return
        with _conn() as c:
            old=c.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone()
            if not old:
                _tg_reply(chat_id,f"找不到求片 #{rid}"); return
            c.execute("UPDATE requests SET status=?,updated_at=datetime('now','+8 hours') WHERE id=?",(new,rid))
            updated=c.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone()
        req=_row(updated)
        try: tg_notify_status(rid,old["status"],new,req)
        except Exception as e: log.warning("TG status notify failed: %s",e)
        _tg_reply(chat_id,f"✅ #{rid}《{req['title']}》状态已更新为：{_TG_LABEL[new]}")
        return
    _tg_reply(chat_id,"未知命令。发送 /help 查看命令列表。")

def _tg_callback(update):
    cb=update.get("callback_query") or {}
    data=str(cb.get("data", "")); msg=cb.get("message") or {}; chat=msg.get("chat") or {}; cid=str(chat.get("id", "")); mid=msg.get("message_id")
    cbid=cb.get("id")
    if _TG_ALLOWED and cid not in _TG_ALLOWED:
        if cbid: _session.post(f"{tg_api_url()}/answerCallbackQuery",json={"callback_query_id":cbid,"text":"未授权"},timeout=10)
        return
    try:
        action,rid_s=data.split(":",1); rid=int(rid_s)
        with _conn() as c: row=c.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone()
        if not row:
            _tg_reply(cid,f"求片 #{rid} 不存在"); return
        req=_row(row)
        if action=="reject":
            with _conn() as c: c.execute("UPDATE requests SET status='rejected',updated_at=datetime('now','+8 hours') WHERE id=?",(rid,))
            tg_notify_status(rid,req.get("status"),"rejected",req)
            answer=f"已拒绝 #{rid}"
        elif action=="manual":
            with _conn() as c: c.execute("UPDATE requests SET status='requested',updated_at=datetime('now','+8 hours') WHERE id=?",(rid,))
            tg_notify_status(rid,req.get("status"),"requested",req)
            answer=f"#{rid} 已转为手动上传处理"
        elif action=="mp":
            if not MP_TOKEN:
                answer="MP_TOKEN 未配置，请先在后台 MoviePilot 设置填写 API Token"
            else:
                fn=mp_search_tv if req["media_type"]=="tv" else mp_search_movie
                try:
                    result=fn(req["title"],int(req["tmdb_id"]),req.get("quality") or "1080p",req.get("year") or "")
                    task_id=""
                    if isinstance(result,dict):
                        nested=result.get("data") if isinstance(result.get("data"),dict) else {}
                        task_id=str(result.get("id") or result.get("subscribe_id") or nested.get("id") or f"tmdb:{req['tmdb_id']}")
                    with _conn() as c: c.execute("UPDATE requests SET status='requested',mp_task_id=?,mp_result=?,updated_at=datetime('now','+8 hours') WHERE id=?",(task_id,json.dumps(result,ensure_ascii=False)[:3000],rid))
                    req["status"]="requested"
                    # MP 接口返回成功只表示已确认收到订阅，不在此处虚报下载完成。
                    tg_notify_all(f"📥 <b>MP 已确认收到求片 #{rid}</b>\n🎬 {html.escape(req['title'],quote=False)}\n🆔 TMDB：<code>{html.escape(str(req['tmdb_id']))}</code>\n📌 订阅已提交，等待 MoviePilot 后续处理。")
                    answer=f"MP 已确认收到求片 #{rid}"
                except Exception as mp_error:
                    with _conn() as c: c.execute("UPDATE requests SET status='failed',note=COALESCE(note,'')||?,updated_at=datetime('now','+8 hours') WHERE id=?",(f' | MP下发失败: {str(mp_error)[:150]}',rid))
                    req["status"]="failed"
                    tg_notify_all(f"❌ <b>MP 订阅提交失败 #{rid}</b>\n🎬 {html.escape(req['title'],quote=False)}\n原因：{html.escape(str(mp_error)[:500],quote=False)}\n可重新配置 MP 或改为手动上传。")
                    answer=f"MP 订阅提交失败 #{rid}：{str(mp_error)[:120]}"
        else: answer="未知操作"
        if cbid: _session.post(f"{tg_api_url()}/answerCallbackQuery",json={"callback_query_id":cbid,"text":answer[:180]},timeout=10)
        if mid:
            _session.post(f"{tg_api_url()}/editMessageReplyMarkup",json={"chat_id":cid,"message_id":mid,"reply_markup":{"inline_keyboard":[]}},timeout=10)
        _tg_reply(cid,"✅ "+answer)
    except Exception as e:
        log.exception("TG callback processing failed")
        if cbid: _session.post(f"{tg_api_url()}/answerCallbackQuery",json={"callback_query_id":cbid,"text":"处理失败，请看服务器日志"},timeout=10)

def _tg_poll_loop():
    global _TG_OFFSET
    if not TG_BOT_TOKEN:
        log.info("TG bot disabled: token missing"); return
    log.info("TG bot polling started; allowed chats=%s", len(_TG_ALLOWED))
    try:
        # getUpdates 与 webhook 不能同时使用；切换成轮询模式
        _session.post(f"{tg_api_url()}/deleteWebhook",json={"drop_pending_updates":False},timeout=15).raise_for_status()
    except Exception as e:
        log.warning("TG deleteWebhook failed: %s", type(e).__name__)
    while not _TG_STOP.is_set():
        try:
            r=_session.get(f"{tg_api_url()}/getUpdates",params={"offset":_TG_OFFSET,"timeout":20,"allowed_updates":json.dumps(["message","callback_query"])},timeout=30)
            data=r.json()
            if not data.get("ok"):
                log.warning("TG getUpdates API returned not-ok")
                _TG_STOP.wait(5); continue
            for upd in data.get("result",[]):
                _TG_OFFSET=max(_TG_OFFSET,int(upd.get("update_id",0))+1)
                if upd.get("callback_query"):
                    _tg_callback(upd); continue
                msg=upd.get("message") or {}; chat=msg.get("chat") or {}; cid=str(chat.get("id", ""))
                text=msg.get("text", "")
                if not text.startswith("/"): continue
                cmd_name = text.strip().split()[0].split("@",1)[0].lower()
                if _TG_ALLOWED and cid not in _TG_ALLOWED and cmd_name not in ("/bf", "/help", "/start"):
                    log.warning("Ignored TG command from unauthorized chat")
                    continue
                _tg_command(cid,text,(msg.get("from") or {}).get("username", ""))
        except Exception as e:
            log.warning("TG polling connection failed: %s", type(e).__name__)
            _TG_STOP.wait(5)

def tg_set_commands():
    if not TG_BOT_TOKEN: return
    commands=[
        {"command":"start","description":"打开求片管理 Bot"},
        {"command":"help","description":"查看命令帮助"},
        {"command":"list","description":"查看待处理求片"},
        {"command":"all","description":"查看最近求片"},
        {"command":"bf","description":"查看当前播放用户、设备和影片"},
        {"command":"approve","description":"MP 订阅下载，例如 /approve 12"},
        {"command":"reject","description":"拒绝求片，例如 /reject 12"},
    ]
    try:
        r=_session.post(f"{tg_api_url()}/setMyCommands",json={"commands":commands},timeout=30)
        if not r.ok or not r.json().get("ok"):
            log.warning("TG command menu rejected: %s",r.text[:200])
        else:
            log.info("TG command menu registered")
    except Exception as e:
        log.warning("TG command menu failed: %s",type(e).__name__)

def start_tg_bot():
    if TG_BOT_TOKEN and TG_POLL:
        tg_set_commands()
        t=threading.Thread(target=_tg_poll_loop,name="telegram-poll",daemon=True)
        t.start()

# ---------- 启动 ----------
def create_app():
    init_db()
    return app

if __name__ == "__main__":
    init_db()
    start_tg_bot()
    log.info(f"seek-panel listening on 0.0.0.0:{PORT}")
    log.info(f"MP_TOKEN: {'SET' if MP_TOKEN else 'EMPTY'}")
    app.run(host="0.0.0.0", port=PORT, debug=False)
