# 鲨鱼求片站 seek-panel

单文件 Flask 求片面板：TMDB 搜索 / 分类发现 + Emby 账号登录 + MoviePilot v2 订阅 + Telegram Bot 审核通知 + 管理员后台（含 PWA、明暗主题）。

- 后端：`app.py`（Flask，单文件）
- 前端：`static/`（原生 HTML/CSS/JS，无构建步骤）
- 数据：SQLite，默认 `/app/data/requests.db`（docker volume `./data`）

## 目录结构

```
.
├── app.py                 后端全部逻辑
├── requirements.txt       Flask==3.0.3, requests==2.32.3
├── Dockerfile             python:3.11-slim
├── docker-compose.yml     部署模板（配置全部走 .env）
├── .env.example           环境变量样例
└── static/
    ├── index.html         用户侧「搜索结果 / 我的求片」
    ├── style.css          用户侧样式（含暗色主题 data-theme="dark"）
    ├── app.js             用户侧交互（登录、搜索、分类筛选、求片、Emby 标记）
    ├── admin.html         管理员后台
    ├── admin.css / admin.js
    ├── admin-manifest.json / admin-sw.js   PWA 清单与 Service Worker
    └── admin-icon-192.png / admin-icon-512.png
```

## 快速部署

```bash
cp .env.example .env      # 填写 TMDB_API_KEY 等
docker compose up -d --build
# 用户页    http://<host>:8866/
# 管理后台  http://<host>:8866/admin   （账号 ADMIN_USERNAME / 口令 ADMIN_TOKEN）
```

原生运行（无 Docker）：`pip install -r requirements.txt && TMDB_API_KEY=... python3 app.py`，数据库路径由 `DB_PATH` 指定。

## 环境变量

| 变量 | 说明 | 默认 |
|---|---|---|
| `TMDB_API_KEY` | TMDB v3 API Key（必填） | 空 |
| `TMDB_LANG` | TMDB 语言 | `zh-CN` |
| `PROXY` | 出网代理，如 `http://172.17.0.1:7890`；TMDB / Telegram 需要 | 空 |
| `DB_PATH` | SQLite 路径 | `/app/data/requests.db` |
| `MP_BASE` | MoviePilot v2 地址 | `http://127.0.0.1:13000` |
| `MP_TOKEN` | MoviePilot API Token（请求头 `X-API-KEY`） | 空 |
| `EMBY_BASE` | Emby 地址 | `http://127.0.0.1:8096` |
| `EMBY_USERNAME` / `EMBY_PASSWORD` | Emby 账号密码（库检查/匹配用） | 空 |
| `EMBY_API_KEY` | Emby API Key（可替代账号密码） | 空 |
| `TG_BOT_TOKEN` | Telegram Bot Token | 空 |
| `TG_CHAT_IDS` | 管理员 Chat ID，逗号分隔 | 空 |
| `TG_NOTIFY` | 是否发 TG 通知 (`1`/`0`) | `1` |
| `TG_POLL` | 是否轮询 Telegram 命令/按钮 (`1`/`0`) | `1` |
| `ADMIN_USERNAME` | 后台账号 | `admin` |
| `ADMIN_TOKEN` | 后台口令（可在后台修改，改后存 SQLite `app_settings`） | 空 |
| `SITE_NAME` / `SITE_NOTICE` | 站点名 / 默认公告 | 鲨鱼求片站 / … |
| `QUALITIES` | 画质选项，逗号分隔 | `1080p,2160p,2160p DoVi,HDR10,4K Remux,BD Remux,SDR Remux` |
| `PORT` | 监听端口 | `8866` |

> `/api/admin/settings` 可在线修改 MoviePilot / Emby / Telegram / 管理员账号口令，写入 `app_settings` 表，重启后仍生效。Emby / MP / TG 的 token 不回显，只返回是否已配置。
>
> 注意：`EMBY_USERNAME` / `EMBY_PASSWORD` 仅用于服务端库检查；用户端网页登录是用户在登录框输入自己的 Emby 账号密码 → 服务端 `POST {EMBY_BASE}/Users/AuthenticateByName` 验证 → 只保留不透明会话 Cookie `shark_emby_session`。

## 用户端功能

- TMDB 搜索：`综合 / 剧集 / 电影`
- 分类发现：本周热门、华语电影、欧美电影、国产剧、韩剧、日剧、动漫、纪录片、综艺
- 分类筛选面板：影视类型（全部/电影/剧集/动漫/纪录片/综艺）、来源、排序（热门/高分/最新）、题材多选、年份、语言、资源（全部/有资源/无资源，按 Emby 库匹配过滤）
- 明暗主题切换（`localStorage.seek_theme = dark|light`）
- 求片弹窗：画质、备注；提交后进入 `pending`，TG 推送给管理员审核
- 我的求片列表

## 管理员后台（`/admin`）

- 运营总览、求片筛选、单条/批量改状态（`pending|requested|done|failed|rejected`）、删除
- 公告管理
- 账号与服务设置：管理员账号/口令、MoviePilot（地址 + Token + 测试）、Emby（地址 + API Key）、Telegram（Bot Token + Chat ID + 开关 + 测试）
- PWA：可添加到主屏幕，Service Worker 离线缓存页面与静态资源，API 不缓存
- 鉴权：`POST /api/admin/login` 返回 `token`，之后请求带 `X-Admin-Token: <token>` 或 `Authorization: Bearer <token>`

## HTTP API（集成用）

公开接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | `{status, site, mp_enabled, mp_ok, mp_info}` |
| GET | `/api/site` | `{name, notice, qualities, mp_enabled, emby_login_enabled}` |
| GET | `/api/category?category=&page=&media_type=&genre=&year=&language=&country=&sort=` | TMDB 分类；`category` ∈ `trending,cn-movies,western-movies,cn-dramas,kr-dramas,jp-dramas,anime,documentaries,variety`；`genre` 支持逗号多选 |
| GET | `/api/search?q=&type=multi\|movie\|tv&page=` | TMDB 搜索 |
| GET | `/api/latest` | TMDB 本周热门 |
| GET | `/api/detail?type=movie\|tv&id=<tmdb>` | TMDB 详情 |
| GET | `/api/img/<poster_path>?s=w342` | TMDB 海报代理（带缓存） |
| GET | `/api/requests?user=&status=&limit=` | 求片列表（JSON 数组） |
| POST | `/api/auth/login` `{username,password}` | Emby 账号登录（Set-Cookie HttpOnly） |
| GET | `/api/auth/me` / POST `/api/auth/logout` | 会话信息 / 退出 |
| GET | `/api/announcements` | 最新 5 条公告 |
| GET | `/api/requests/stats` | 状态计数 |
| GET | `/api/emby/check?type=movie\|tv&id=<tmdb>` | `{in_library, detail}` 剧集按季返回集数 |
| GET | `/api/emby/status` | `{enabled, connected, base}` |
| POST | `/api/emby/match` `{items:[{id,type}]}` → `{enabled, items:{"movie:123":{...}}}` | 批量库匹配（ProviderIds 的 TMDB ID） |

需要 Emby 登录 Cookie（用户端）：`POST /api/requests` `{tmdb_id, media_type, title, year, poster_path, overview, genres, quality, note}`。重复提交同一用户同一条目且状态为 pending/requested 会去重。

管理员接口（`X-Admin-Token`）：

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/admin/login` `{username,password}` | → `{ok, token}` |
| GET/POST | `/api/admin/settings` | 读取/保存 MP、Emby、TG、管理员配置 |
| GET | `/api/admin/overview` | 总览 |
| GET | `/api/admin/requests?status=&q=&limit=` | 搜索求片 |
| POST | `/api/admin/requests/bulk-status` `{ids:[],status}` | 批量改状态 |
| PATCH/DELETE | `/api/requests/<id>` | 单条改状态/删除 |
| POST | `/api/tg/test` | 发送 Telegram 测试消息 |
| POST/DELETE | `/api/announcements` | 发布 / 删除公告 |

## Telegram Bot 流程

1. 用户求片 → TG 发送求片卡片（海报 + 编号、求片人、类型、题材、TMDB 链接、画质、备注、简介、时间、状态）带 3 个按钮：
   - `📥 MP 订阅下载` → `callback_data: mp:<id>` → `POST {MP_BASE}/api/v1/subscribe/`（`X-API-KEY`，严格 TMDB：`tmdbid / media_source=themoviedb / media_id / mtype / 标题 / 年份`）；返回 200/201 → 通知「MP 已确认收到」，错误 → 通知「MP 订阅提交失败」
   - `📤 手动上传` → `callback_data: manual:<id>` → 状态置 requested（人工处理）
   - `🚫 拒绝` → `callback_data: reject:<id>` → 状态 rejected
2. 命令：`/start` `/help` `/list` `/all` `/approve <id>` `/reject <id>`
3. 状态变更也会发 TG 通知（`pending|requested|done|failed|rejected`）

轮询参数已包含 `callback_query`，无需 webhook；启动时会 `deleteWebhook` 并 `setMyCommands` 注册命令菜单。

## 数据表（SQLite）

- `requests`：`id, tmdb_id, media_type(movie|tv), title, year, poster_path, backdrop_path, overview, genres(JSON), original_title, request_by(Emby 用户名), request_user_id(Emby UserId), category, quality, note, status(pending|requested|done|failed|rejected), mp_task_id, mp_result, created_at, updated_at`
- `announcements`：`id, content, created_at`
- `app_settings`：`key, value`（`mp_base, mp_token, emby_base, emby_api_key, tg_bot_token, tg_chat_ids, tg_notify, tg_poll, admin_username, admin_token`）
- `logs`：`id, ts, level, msg`

## 对接注意事项

- 所有前端路径为根路径（`/style.css`、`/app.js`、`/admin` 等），若挂到子路径请使用反向代理改写并保持根路径。
- PWA 需要 HTTPS（或 localhost）；`/admin-manifest.json`、`/admin-sw.js`、`/admin-icon-*.png` 由 Flask 路由提供。
- 图片代理 `/api/img/...` 依赖 `PROXY` 能访问 `image.tmdb.org`；Telegram 同理。
- 管理员口令以数据库 `app_settings.admin_token` 优先于环境变量 `ADMIN_TOKEN`；在后台改过口令后，环境变量不再生效。
- 网页用户登录依赖 `EMBY_BASE` 可达；`/api/emby/check` 的深层匹配需要 `EMBY_API_KEY` 或 `EMBY_USERNAME/EMBY_PASSWORD`。
