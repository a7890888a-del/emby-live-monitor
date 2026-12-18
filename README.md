# Emby Live Monitor

Emby 实时在线观看页：普通用户只读；管理员通过独立登录页设置 Emby 地址与 API Key。

## 双服务结构（管理员与用户分离）

- **管理员服务**：`admin_server.py`，容器 `emby-live-admin`，`0.0.0.0:8791`。提供 `/admin` 登录页和 `/api/admin/*`；运行管理员会话、CSRF、登录限速、Emby 凭据保存和 `/Sessions` 轮询。内部接口 `/internal/snapshot`、`/internal/images/*`、`/internal/brand-logo` 仅允许本机回环 + 共享随机令牌。
- **品牌外观**：管理员后台「品牌外观」模块可设置项目名称、副标题并上传 PNG/JPEG/WebP 图标（浏览器端压到 256px 内、服务端校验 1.5MB 上限）；配置和各 Logo 存管理服务私有 `/data`，随快照脱敏下发；用户页通过 `/api/live/brand-logo` 公共代理读取并应用侧栏名称、标题与图标。
- **用户只读服务**：`monitor_server.py`，容器 `emby-live-monitor-web`，`0.0.0.0:8790`，对公网。托管用户页面和 `/api/live/*`，不挂载私有 `state/`，没有 Emby API Key。快照向 8791 取脱敏数据，海报由 8791 代为读取。
- 8790 作为网关把 `/admin`、`/admin.css`、`/admin.js`、`/api/admin/*` 原样转发到独立管理服务；管理HTML/JS/登录状态/设置/轮询都在 8791，`/internal/*` 不对外。这样 `8790/admin` 和公网域名 `/admin` 都可打开管理员登录页。**用户页不放管理员链接**。
- 管理端口令与 Emby 配置只存 `./state/`（仅挂给管理员容器）；`./bridge/internal.key` 是两服务共享的内部令牌（0600），不含 Emby 凭据。


## 用户端 Emby 登录

- 用户页 `/` 现在先显示 Emby 账号登录层（用户名 + 密码），登录后才加载在线会话；未登录访问 `/api/live/sessions` 与 `/api/live/images/*` 返回 401。
- 浏览器只把账号密码 POST 给 `/api/live/auth/login`；monitor web 通过内部令牌调用 admin 服务 `/internal/emby-login`，由 admin 使用已配置的 Emby 地址调用 `POST /Users/AuthenticateByName`，只回传 `{id,name}` 脱敏用户信息。
- 登录成功写入 HttpOnly/SameSite=Lax 的 `emby_user_session` cookie（7 天，服务端内存会话）；用户页顶栏显示用户名和退出按钮；`/api/live/auth/me` 返回登录状态及品牌信息。

## 角色与访问

- **用户端（8790 `/`）**：看在线观看、设备、播放进度与转码状态；无设置表单。
- **管理端（`8790/admin` 转发到独立 8791 服务）**：管理员密码登录后才能配置/断开 Emby、设置用户端可见模块及顺序、修改管理员入口路径、更换密码。模块设置通过 `PUT /api/admin/modules` 保存到管理服务私有配置，并随脱敏快照下发给用户页。
- **管理员入口路径**：`/admin` 内的「管理员入口路径」可改为 8-48 位自定义路径（支持随机生成）。`PUT /api/admin/path` 保存后旧 `/admin` 立即失效，网关与管理员服务都改用新路径并自动跳转；入口路径只是隐藏，不是密码替代。若忘记，SSH 改私有 `state/config.json` 的 `admin_path`（或删掉该字段回到默认 `admin`）后重启 `emby-live-admin`。
- Emby API Key 只保存在管理服务私有卷 `/data/config.json`（权限 0600），绝不写入用户服务卷或浏览器；用户服务只拿到白名单脱敏快照。

## 9022 部署

- 用户 LAN：`http://192.168.1.122:8790`；管理员 LAN：`http://192.168.1.122:8791/admin`（也可经 `http://192.168.1.122:8790/admin` 网关转发）
- Cloudflare Quick Tunnel：`https://lawrence-climbing-secretary-virtue.trycloudflare.com`（指 8790；`/admin` 经网关转发；容器重建可能换地址）
- 容器：`emby-live-admin`（8791，私有 state + bridge）、`emby-live-monitor-web`（8790，只读 public + bridge 只读）。两个容器均为 host network、非 root、只读根文件系统、cap_drop ALL。
- 私有状态目录：`/vol1/1000/docker/emby-live-monitor-test/state/`；内部令牌目录：`/vol1/1000/docker/emby-live-monitor-test/bridge/`，勿公开或提交仓库。
- 首次管理员初始化口令：SSH 登录 NAS 后执行 `docker exec emby-live-admin cat /data/initial-admin-password.txt`；首次登录后设置新密码才会删除初始口令。
- FRP `emby-live-monitor` → `192.168.1.122:8790` / remote port `18099`；FRPC 已 running，但公网 HTTP 还需 VPS 安全组放行 TCP 18099。管理员 8791 端口仍仅供 LAN 直连和本机网关转发。
- 用户页是公开只读视图、无用户账号鉴权；公网只应展示你愿意公开的在线观看信息。管理员页始终需要密码。

## 皮肤

五套宽幅主题：紫电机甲、极光霜刃、日蚀远征、霓虹都市、皮卡丘·十万伏特。机甲图取自用户视频参考帧，皮卡丘主题取自用户提供素材包；Pikachu 电弧精灵图由 4×4 网格重渲染为 16 帧 WebP。素材包注明 PNGAll 原图仅供个人非商业使用。

## 六个独立模块

- **在线观看**：会话、进度和活动脉冲只在本页。
- **用户与设备**：在线用户汇总、设备明细、终端分布，支持用户名/设备/客户端搜索和 TV/移动/Web 类型筛选。
- **电影与剧集**：电影数（MovieCount）、剧集数（SeriesCount）、合计（电影 + 剧集）、单集数（EpisodeCount，补充）与片库构成；数据由管理员服务调用 Emby `/Items/Counts`（带用户作用域及 TotalRecordCount 回退）每 60 秒刷新，只读提供给用户页。
- **播放洞察**：会话 KPI、观看人数趋势、播放事件时间线；图表只使用本次打开的真实快照，不造历史数据。
- **系统构图**：完整数据链路图，加服务器轮询周期、快照新鲜度、活动会话数与最近同步时间。
- **求片站**：旧项目 `seek-panel`（TMDB 搜索、免登录访客求片、MoviePilot、Telegram 审核）已并入主 web 服务进程；用户页是原生 Shadow DOM 模块（不是 iframe），已移除筛选/重置面板；求片管理已内嵌到主项目管理员台：总览/求片记录/公告/对接设置四个标签直接在管理员页内操作，无需跳转 `/seek/admin`。管理员台本身也拆成独立模块页：Emby 连接、用户端模块、求片管理、入口与安全，通过顶部模块标签切换。

## 求片站整合（seek-panel）

- 已合并到 `emby-live-monitor-web` 同一容器/同一进程：启动 `monitor_server.py` 时用 importlib 加载 `seek-panel/app.py` 的 Flask 应用，由 werkzeug 在 `127.0.0.1:8867` 提供服务；不再有 `emby-live-seek` 容器或对外 8866 端口。网关 `/seek/*` 剥前缀转发到内嵌服务（保留 Cookie/PATCH），`/seek/api/img` 经主域名可用。
- 用户页原生内嵌：`public/app.js` 在首次打开「求片站」模块时创建 Shadow DOM，拉取 `/seek-fragment.html` 与 `/seek-embed.css`，再用 `/seek/app.js` 的运行模式直接挂载在页面中；无 iframe，样式与主站隔离。`seek-panel/static/embed-override.css` 是 Portal 主题适配层：把旧的浅色蓝按钮主题映射到主站 `--surface/--text/--cyan/--amber/--accent-rgb` 变量，英雄区压成模块工具栏、卡片/搜索/筛选/弹窗跟随当前皮肤；由 `build_seek_embed.py` 重新生成 `public/seek-embed.css`。
- 配置：`seek-panel/app.py` 的静态目录改为绝对 `BASE_DIR/static`，DB 路径由 `DB_PATH=/app/data/requests.db` 指向挂载的 `./seek-panel/data`；web 容器构建用 `Dockerfile.web`（python:3.11-slim + Flask 3.0.3 + requests 2.32.3，`seek-panel/requirements.txt`），根目录 `.dockerignore` 排除 `state/.env/bridge/seek-panel/data`。
- 数据：旧 `/vol1/1000/docker/seek-panel/data/requests.db` 复制到新 `seek-panel/data/requests.db`（保留 17 条记录），旧目录未改；Emby 地址/API Key 对齐主监控服务的当前 Emby（主机地址换成容器可访问的 `host.docker.internal`），MoviePilot 地址改 `host.docker.internal:13000`。
- 配置：`emby-live-monitor-test/.env`（0600）集中放 `SEEK_*` 变量，勿提交仓库；MP/TG/Emby 设置沿用旧 SQLite `app_settings`。容器 `user 1000:1001`、只读根文件系统，仅 `./seek-panel/data` 可写。
- 求片管理后台 SSO：`/seek/admin` 不再有独立管理员账号/口令登录；网关校验主项目 `emby_admin` 管理员会话（通过 admin_server 内部 `/internal/admin-check`），未登录会 302 到主项目管理员入口并带 `?next=/seek/admin`，登录后返回。求片后台 API 的 `X-Seek-Admin` 仅由网关在回环转发时注入；`/api/admin/login` 已禁用，旧“管理员账号与口令”设置面板已移除。
- 求片用户身份：已取消求片站自己的账号密码登录与登录弹窗。身份优先级：主站已登录的 Emby 用户（网关根据 `emby_user_session` 注入 `X-Seek-Portal-User`，求片显示该 Emby 用户名）→ 主项目管理员会话有效时识别为“管理员” → 未登录则自动签发 `seek_guest` cookie 显示 `访客-xxxx`。`X-Seek-Admin` 仍只在主管理员会话校验通过时由网关注入，普通用户无法调用求片管理接口。
- 源码：`seek-panel/app.py`、`seek-panel/static/`、`seek-panel/Dockerfile`；构建上下文带 `.dockerignore`（排除 data/.env）。

## 代码

- `admin_server.py`：管理员登录、设置、Emby 凭据轮询、脱敏快照/图片内部接口
- `monitor_server.py`：用户只读静态服务、快照缓存与海报代理；无凭据、无管理路由
- `admin-static/admin.html` / `admin.js` / `admin.css`：管理员静态页面（不属于 public）
- `public/`：仅用户只读页面与皮肤资源
- `docker-compose.yml`：管理员服务 + 用户/求片站合并 web 服务，私有状态卷、共享内部令牌目录
- `Dockerfile.web`：web 服务镜像（含 Flask/requests，供内嵌求片站）
- `seek-panel/`：旧求片站 Flask 源码、静态页与 Dockerfile（路径适配 `/seek`，数据在 `seek-panel/data/`，不进仓库）
- `tests/backend_smoke.py`：双服务隔离、权限、登录、配置、脱敏、海报代理集成测试
- `tests/smoke.js`：五套皮肤、侧栏返回与移动端交互测试
- `tests/modules_smoke.js`：管理员模块启停/排序在用户页生效的测试
- `generate_skins.py` / `generate_pikachu.py`：封面与电弧动画生成

运行验证：

```sh
node tests/smoke.js
node tests/modules_smoke.js
python3 tests/backend_smoke.py
```

- Telegram Bot `/bf`：优先读取主监控服务同一份脱敏实时快照（管理员服务 `/internal/snapshot`，5 秒轮询；与用户端控制台完全一致），读取失败时回退 Emby `/Sessions`；回复当前正在播放的用户、设备/客户端、片名（剧集含季集）、进度、暂停与转码状态；无播放时回复“当前没有正在播放的会话”。`/bf`（含 `/bf@bot`）和 `/help` 允许在群组中使用，`/list`、`/all`、`/approve`、`/reject` 仍只允许 `TG_CHAT_IDS` 中的会话。已登记到 `/help` 与 Bot 命令菜单。

## 权限审计（2026-12-18）

- 匿名访问 `/api/live/sessions`、`/api/live/images/*` 均 401；仅 Emby 账号登录 cookie 可读会话；管理员 cookie 不能替代用户登录。
- `/api/admin/*` 管理接口除 status/login 外均需管理员 cookie，写操作还校验 CSRF；伪造成员 cookie/CSRF 返回 401/403。
- 求片管理接口 `/seek/api/admin/*`、公告写、求片 PATCH/DELETE、`/seek/api/tg/test` 未登录/伪造 `X-Seek-*` 头均 401。
- `/seek/api/requests` 已按当前身份（主站 Emby 用户 > 管理员 > 访客）过滤，普通用户不能通过 `?user=` 查看他人求片；管理员仍可检索全部。
- `/seek/api/emby/status` 不再暴露内部 Emby 地址；`/seek/api/img` 拒绝含 `..` 的路径。
- 公网 8790 不提供 `/internal/*`（404），静态路径穿越和 `state/config.json` 访问均 404；管理员入口旧 `/admin` 404，自定义路径仅提供登录页。

## PWA

- 用户页提供 `/manifest.webmanifest`（动态读取管理后台品牌名称）、`/sw.js`、`/icons/icon-192.png|icon-512.png|icon-maskable-512.png|apple-touch-icon.png`。
- 浏览器通过 HTTPS 访问时会注册 Service Worker，缓存登录页、CSS/JS、皮肤和求片站静态外壳，支持离线打开外壳与添加到主屏幕；管理后台、`/seek/`、`/api/*` 与内部接口不经过缓存。
- Chrome/Android 支持时顶部会显示「安装应用」按钮；iOS Safari 可通过分享菜单「添加到主屏幕」安装。

## Docker 镜像

- 公共镜像地址：`ghcr.io/a7890888a-del/emby-live-monitor:latest`（`admin` 和 `web` 两个服务共用同一个镜像，通过不同的启动命令运行）。
- 镜像内已打包 admin/web 代码、管理后台页面、用户前端、PWA 资源和内嵌求片站；运行时只挂载 `./state:/data`、`./bridge:/bridge`、`./seek-panel/data:/app/data`。
- 更新：在部署目录执行 `docker compose pull && docker compose up -d`，或 `IMAGE_TAG=latest docker compose up -d --pull always`。
- 仓库根目录 `Dockerfile` 是镜像构建文件；`docker-compose.yml` 已配置 `image: ghcr.io/a7890888a-del/emby-live-monitor:latest`，也保留 `build: .` 方便本地构建。
- 私有 GHCR 包需先 `docker login ghcr.io -u <GitHub用户名>`（PAT 需 `read:packages`）；登录后即可拉取。
