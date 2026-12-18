(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const storeKey = 'emby-live-monitor-config-v1';
  const skinThemes = { mecha: '紫电机甲', frost: '极光霜刃', solar: '日蚀远征', neon: '霓虹都市', pikachu: '皮卡丘·十万伏特' };
  const moduleIds = ['live', 'users', 'library', 'insights', 'architecture', 'seek'];
  const palettes = [
    ['#153d54', '#7b3f66'], ['#42234e', '#c26d47'], ['#183d3e', '#b27845'],
    ['#2b315c', '#5b87b5'], ['#4d2c39', '#bd9361'], ['#1d4a4c', '#9a4b5d']
  ];
  const demoSeed = [
    { id: 'sess-01', user: 'Mika', title: '沙丘：第二部', subtitle: 'Dune: Part Two · 2024', client: 'Apple TV', device: '客厅电视', platform: 'tvOS', state: 'playing', progress: 68, position: 6214, duration: 9100, bitrate: 17.4, poster: 'DUNE II', posterA: '#173b4e', posterB: '#a56b3d' },
    { id: 'sess-02', user: 'Kaito', title: '黑袍纠察队', subtitle: 'S04E03 · We’ll Keep the Red Flag Flying Here', client: 'Emby Web', device: 'MacBook Pro', platform: 'macOS', state: 'playing', progress: 42, position: 1890, duration: 4500, bitrate: 8.9, poster: 'THE BOYS', posterA: '#4b1c29', posterB: '#bb6a36' },
    { id: 'sess-03', user: 'Luna', title: '间谍过家家', subtitle: 'SPY×FAMILY · S02E08', client: 'iPhone', device: 'iPhone 15 Pro', platform: 'iOS', state: 'paused', progress: 31, position: 834, duration: 1560, bitrate: 0, poster: 'SPY×FAMILY', posterA: '#243c53', posterB: '#c58c79' },
    { id: 'sess-04', user: 'Haru', title: '奥本海默', subtitle: 'Oppenheimer · 2023', client: 'Android TV', device: '卧室电视', platform: 'Android TV', state: 'playing', progress: 84, position: 9880, duration: 11800, bitrate: 20.5, poster: 'OPPENHEIMER', posterA: '#35302a', posterB: '#b35d3c' }
  ];
  const demoFeedSeed = [
    { type: 'play', title: 'Mika 开始播放', detail: '沙丘：第二部 · 客厅电视', time: '刚刚' },
    { type: 'play', title: 'Haru 继续播放', detail: '奥本海默 · 卧室电视', time: '1 min' },
    { type: 'paused', title: 'Luna 暂停了播放', detail: '间谍过家家 · iPhone 15 Pro', time: '3 min' },
    { type: 'play', title: 'Kaito 正在观看', detail: '黑袍纠察队 · MacBook Pro', time: '6 min' },
    { type: 'done', title: 'Jun 结束播放', detail: '封神第一部 · iPad', time: '12 min' },
    { type: 'play', title: 'Mika 的设备已连接', detail: 'Apple TV · tvOS', time: '18 min' }
  ];
  const query = new URLSearchParams(window.location.search);
  const state = {
    demo: query.get('demo') === '1',
    authenticated: false,
    user: null,
    configured: false,
    stale: false,
    server: '',
    config: loadConfig(),
    sessions: query.get('demo') === '1' ? demoSeed.map(x => ({ ...x })) : [],
    previous: new Map(),
    feed: query.get('demo') === '1' ? demoFeedSeed.map(x => ({ ...x })) : [],
    interval: 5,
    timer: null,
    sortProgress: true,
    userQuery: '',
    userDeviceFilter: 'all',
    currentView: 'live',
    history: query.get('demo') === '1' ? [2, 2, 1, 2, 3, 3, 4, 3, 5, 5, 4, 4, 6, 5, 6, 5, 6, 7, 6, 5, 6, 7, 7, 6] : [0],
    connectedAt: null,
    modules: [...moduleIds],
    library: query.get('demo') === '1' ? { available: true, stale: false, movies: 128, series: 46, episodes: 736, total: 174, asOf: new Date().toISOString() } : { available: false, stale: false, movies: 0, series: 0, episodes: 0, total: 0, asOf: null },
    posterCache: new Map(),
    posterPending: new Set()
  };

  function loadConfig() {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(storeKey) || '{}') || {}; } catch (_) {}
    // The pre-gateway prototype stored credentials in localStorage. Drop them now.
    localStorage.removeItem(storeKey);
    const safe = { skin: skinThemes[saved.skin] ? saved.skin : 'mecha' };
    return safe;
  }
  function saveConfig() {
    localStorage.setItem(storeKey, JSON.stringify({ skin: state.config.skin || 'mecha' }));
  }
  function applySkin(name, announce = false) {
    if (!skinThemes[name]) name = 'mecha';
    document.documentElement.dataset.skin = name;
    $('#hero-banner').dataset.skin = name;
    const cover = $('#hero-cover');
    const pikachu = name === 'pikachu';
    cover.src = pikachu ? './skins/pikachu/dashboard.webp' : `./skins/${name}.webp`;
    cover.alt = pikachu ? '皮卡丘十万伏特封面' : `${skinThemes[name]}参考视频机甲主视觉`;
    $('#hero-tagline').textContent = pikachu ? 'PIKACHU VOLTAGE · THUNDERBOLT ONLINE' : 'REAL-TIME MEDIA FLOW · ORIGINAL MOTION COVER';
    $$('.skin-option').forEach(button => {
      const active = button.dataset.skin === name;
      button.classList.toggle('active', active); button.setAttribute('aria-pressed', String(active));
    });
    state.config.skin = name; saveConfig();
    if (announce) showToast(`已切换：${skinThemes[name]}`);
  }
  function esc(value) { return String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])); }
  function pad(num) { return String(Math.max(0, Math.round(num))).padStart(2, '0'); }
  function ticks(value) { return Number(value || 0) / 10000000; }
  function formatDuration(seconds) {
    if (!Number.isFinite(seconds) || seconds <= 0) return '--:--';
    const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60), s = Math.floor(seconds % 60);
    return h ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
  }
  function formatRelative(date) {
    const diff = Math.max(0, Date.now() - new Date(date).getTime());
    const mins = Math.floor(diff / 60000);
    if (mins < 1) return '刚刚';
    if (mins < 60) return `${mins} min`;
    return `${Math.floor(mins / 60)} h`;
  }
  function posterKey(session) { return String(session.itemId || ''); }
  function imageUrl(session) {
    if (state.demo || !session.itemId) return '';
    return state.posterCache.get(posterKey(session)) || '';
  }
  async function loadPoster(session) {
    const key = posterKey(session);
    if (!session.itemId || state.posterCache.has(key) || state.posterPending.has(key)) return;
    state.posterPending.add(key);
    try {
      const response = await fetch(`/api/live/images/${encodeURIComponent(session.itemId)}`, { cache: 'force-cache', credentials: 'same-origin' });
      if (!response.ok) throw new Error('poster unavailable');
      state.posterCache.set(key, URL.createObjectURL(await response.blob()));
      if (!state.demo) renderSessions();
    } catch (_) { state.posterCache.set(key, ''); }
    finally { state.posterPending.delete(key); }
  }
  function normalizeSession(raw, index) {
    const play = raw.PlayState || {};
    const item = raw.NowPlayingItem || {};
    const trans = raw.TranscodingInfo || null;
    const duration = ticks(item.RunTimeTicks);
    const position = ticks(play.PositionTicks);
    const progress = duration > 0 ? Math.min(100, Math.max(0, position / duration * 100)) : 0;
    const stateName = !item.Id ? 'idle' : play.IsPaused ? 'paused' : 'playing';
    const user = raw.UserName || raw.User?.Name || '未知用户';
    const title = item.SeriesName ? `${item.SeriesName} · ${item.Name || '未命名集数'}` : (item.Name || '未命名媒体');
    const subtitle = item.SeriesName ? `${item.SeasonName || `S${pad(item.ParentIndexNumber || 1)}`}E${pad(item.IndexNumber || 1)} · ${item.Name || ''}` : `${item.ProductionYear || item.Type || 'Media'} · ${item.OfficialRating || 'Emby'}`;
    return {
      id: raw.Id || raw.SessionId || `session-${index}`,
      user, title, subtitle, client: raw.Client || raw.ApplicationVersion || 'Emby Client',
      device: raw.DeviceName || raw.DeviceId || raw.Client || 'Unknown device', platform: raw.Platform || '', state: stateName,
      progress, position, duration, bitrate: Number(trans?.Bitrate || raw.Bitrate || 0) / 1000000,
      transcoding: Boolean(trans), itemId: item.Id || '', poster: item.Name || title, posterA: palettes[index % palettes.length][0], posterB: palettes[index % palettes.length][1],
      lastActivity: raw.LastPlaybackCheckIn || raw.LastActivityDate || new Date().toISOString(), raw
    };
  }
  function activeSessions() { return state.sessions.filter(session => session.state !== 'idle'); }
  function currentViewerCount() { return new Set(activeSessions().map(x => x.user)).size; }
  function currentBandwidth() { return activeSessions().reduce((sum, x) => sum + (x.bitrate || 0), 0); }
  function showToast(message) {
    const toast = $('#toast'); toast.textContent = message; toast.classList.add('show');
    clearTimeout(showToast.timer); showToast.timer = setTimeout(() => toast.classList.remove('show'), 2600);
  }
  function setSidebarOpen(open, restoreFocus = false) {
    const sidebar = $('#sidebar'), backdrop = $('#sidebar-backdrop'), trigger = $('#mobile-menu');
    sidebar.classList.toggle('open', open);
    backdrop.hidden = !open;
    document.body.classList.toggle('nav-open', open);
    trigger.setAttribute('aria-expanded', String(open));
    trigger.setAttribute('aria-label', open ? '关闭导航' : '打开导航');
    if (open) $('#close-sidebar').focus();
    else if (restoreFocus) trigger.focus();
  }
  function addFeed(event) {
    state.feed.unshift({ ...event }); state.feed = state.feed.slice(0, 8); renderFeed();
  }
  function compareSessions(a, b) { return state.sortProgress ? b.progress - a.progress : a.user.localeCompare(b.user); }
  function posterMarkup(session) {
    const bg = imageUrl(session);
    const style = bg ? `style="background-image:linear-gradient(145deg,rgba(5,8,12,.08),rgba(5,8,12,.16)),url('${esc(bg)}');background-size:cover;background-position:center"` : `style="--poster-a:${esc(session.posterA)};--poster-b:${esc(session.posterB)}"`;
    return `<div class="poster" ${style}><span>${esc(session.poster).slice(0, 15)}</span></div>`;
  }
  function renderSessions() {
    const list = $('#session-list'), sessions = activeSessions().sort(compareSessions);
    $('#session-count').textContent = pad(sessions.length); $('#nav-count').textContent = sessions.length;
    $('#empty-state').hidden = sessions.length !== 0;
    if (!state.configured && !state.demo) {
      $('#empty-title').textContent = '等待管理员配置 Emby';
      $('#empty-detail').textContent = '在线数据暂未开放，请稍后刷新。';
    } else if (state.stale && sessions.length === 0) {
      $('#empty-title').textContent = '暂时无法连接媒体服务器';
      $('#empty-detail').textContent = '管理员配置的服务器当前不可达，正在重试。';
    } else {
      $('#empty-title').textContent = '当前无人正在播放';
      $('#empty-detail').textContent = state.demo ? '演示数据模式。' : 'Emby 安静得像凌晨的仓库。';
    }
    list.innerHTML = sessions.map(session => {
      const stateLabel = session.state === 'paused' ? 'PAUSED' : session.transcoding ? 'TRANSCODE' : 'PLAYING';
      return `<article class="session-row" data-id="${esc(session.id)}">
        ${posterMarkup(session)}
        <div class="session-title"><strong>${esc(session.title)}</strong><small>${esc(session.subtitle)}</small></div>
        <div class="progress-block"><div class="progress-label"><span>${formatDuration(session.position)}</span><b>${Math.round(session.progress)}%</b></div><div class="progress-track"><i style="width:${session.progress}%"></i></div></div>
        <div class="client-info"><strong>${esc(session.user)}</strong><small>${esc(session.client)} · ${esc(session.device)}</small></div>
        <div class="session-state ${session.state === 'paused' ? 'transcoding' : ''}">${stateLabel}</div>
      </article>`;
    }).join('');
    sessions.forEach(loadPoster);
  }
  function renderStats() {
    const active = activeSessions();
    const transcodes = active.filter(x => x.transcoding);
    const transcodingRate = transcodes.reduce((sum, x) => sum + (x.bitrate || 0), 0);
    $('#stat-streams').textContent = pad(active.length); $('#stat-viewers').textContent = pad(currentViewerCount());
    $('#hero-stream-count').textContent = pad(active.length); $('#hero-viewer-count').textContent = pad(currentViewerCount());
    $('#trend-streams').textContent = state.demo ? '+2' : 'LIVE'; $('#compare-streams').textContent = state.demo ? 'vs. 1h ago' : 'current sessions';
    $('#trend-viewers').textContent = state.demo ? '+18%' : 'UNIQUE'; $('#compare-viewers').textContent = state.demo ? 'peak 21:40' : 'active viewers';
    $('#trend-transcoding').textContent = state.demo ? '25%' : 'NOW'; $('#compare-transcoding').textContent = state.demo ? 'of active sessions' : 'transcoding sessions';
    $('#trend-bandwidth').textContent = state.demo ? 'stable' : 'LIVE'; $('#compare-bandwidth').textContent = state.demo ? 'last 5 min' : 'active transcodes';
    $('#stat-transcoding').textContent = pad(transcodes.length);
    $('#stat-bandwidth').textContent = (state.demo ? 46.8 : transcodingRate).toFixed(1);
    $('#last-sync').textContent = state.demo ? '演示数据 · 自动跳动' : !state.configured ? '等待管理员配置 Emby' : state.stale ? '服务器状态过期 · 正在重试' : state.connectedAt ? `同步于 ${formatRelative(state.connectedAt)}` : '等待同步';
    $('#connection-label').textContent = state.demo ? 'DEMO STREAM' : !state.configured ? '未配置服务器' : state.stale ? 'STALE · RETRYING' : (state.server || 'EMBY SERVER').toUpperCase();
    $('#connection-card').classList.toggle('real-link', state.configured && !state.stale);
    $('#connection-card').classList.toggle('stale', state.stale);
    $('#poll-interval').textContent = `${state.interval} SEC`;
    drawSpark('spark-streams', state.history.slice(-10)); drawSpark('spark-viewers', state.history.slice(-10).map(x => x + 1));
    drawSpark('spark-transcoding', [1, 1, 2, 1, 2, 1, 1, 2, 1, transcodes.length]);
    drawSpark('spark-bandwidth', [38, 42, 40, 45, 43, 46, 44, 47, 45, state.demo ? 46.8 : transcodingRate]);
  }
  function drawSpark(id, values) {
    const node = $(`#${id}`); if (!node) return;
    const min = Math.min(...values), max = Math.max(...values, min + 1);
    const points = values.map((v, i) => `${(i / (values.length - 1)) * 100}% ${100 - ((v - min) / (max - min)) * 80 - 10}%`).join(', ');
    node.style.clipPath = `polygon(${points})`;
  }
  function renderFeed() {
    const html = state.feed.slice(0, 8).map(event => `<div class="activity-item ${esc(event.type)}"><i class="activity-bullet"></i><div class="activity-copy"><strong>${esc(event.title)}</strong><small>${esc(event.detail)}</small></div><time class="activity-time">${esc(event.time)}</time></div>`).join('');
    $('#activity-feed').innerHTML = html;
    $('#insight-feed').innerHTML = html || '<div class="insight-empty">暂无播放事件。播放开始、暂停或结束时会出现在这里。</div>';
  }
  function renderChart() {
    const values = state.history.slice(-24), max = Math.max(10, ...values), width = 760, height = 145, padX = 5;
    const pts = values.map((v, i) => [padX + i * (width - padX * 2) / (values.length - 1), height - (v / max) * (height - 11)]);
    const line = pts.map((p, i) => `${i ? 'L' : 'M'} ${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(' ');
    const area = `${line} L ${width - padX} ${height} L ${padX} ${height} Z`;
    const dots = pts.filter((_, i) => i === pts.length - 1 || i === Math.floor(pts.length * .62)).map(p => `<circle class="chart-dot" cx="${p[0]}" cy="${p[1]}" r="4"></circle>`).join('');
    const path = `<defs><linearGradient id="chartGradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#67e6ec" stop-opacity=".7"/><stop offset="1" stop-color="#67e6ec" stop-opacity="0"/></linearGradient></defs><path class="chart-area" d="${area}"></path><path class="chart-line" d="${line}"></path>${dots}`;
    $('#insight-chart').innerHTML = path;
    $('#peak-value').textContent = pad(Math.max(...values));
    const top = Math.max(1, Math.ceil(Math.max(...values)));
    $('#chart-y-top').textContent = top; $('#chart-y-mid').textContent = Math.ceil(top / 2);
  }
  function renderDevices() {
    const counts = { TV: 0, Mobile: 0, Web: 0 };
    activeSessions().forEach(s => { const p = `${s.platform} ${s.client}`.toLowerCase(); if (p.includes('tv') || p.includes('apple')) counts.TV++; else if (p.includes('iphone') || p.includes('android') || p.includes('mobile')) counts.Mobile++; else counts.Web++; });
    const rawTotal = Object.values(counts).reduce((a, b) => a + b, 0);
    const total = Math.max(1, rawTotal);
    $('#device-total').textContent = `${rawTotal} devices`;
    $('#device-bars').innerHTML = [['TV', counts.TV, 'var(--violet)'], ['Mobile', counts.Mobile, 'var(--cyan)'], ['Web', counts.Web, 'var(--amber)']].map(([name, count, color]) => `<div class="device-bar-line"><span>${name}</span><div class="device-bar-track"><i style="width:${count / total * 100}%;background:${color}"></i></div><b>${count}</b></div>`).join('');
  }
  function deviceKind(session) {
    const p = `${session.platform} ${session.client} ${session.device}`.toLowerCase();
    if (p.includes('tv') || p.includes('apple tv')) return 'tv';
    if (p.includes('iphone') || p.includes('ipad') || p.includes('android') || p.includes('mobile')) return 'mobile';
    return 'web';
  }
  function renderUsers() {
    const sessions = activeSessions(), byUser = new Map();
    sessions.forEach(s => { if (!byUser.has(s.user)) byUser.set(s.user, []); byUser.get(s.user).push(s); });
    const users = [...byUser.entries()];
    const query = state.userQuery.trim().toLowerCase();
    const visible = sessions.filter(s => {
      const text = `${s.user} ${s.device} ${s.client} ${s.platform} ${s.title}`.toLowerCase();
      return (!query || text.includes(query)) && (state.userDeviceFilter === 'all' || deviceKind(s) === state.userDeviceFilter);
    });
    const visibleByUser = new Map();
    visible.forEach(s => { if (!visibleByUser.has(s.user)) visibleByUser.set(s.user, []); visibleByUser.get(s.user).push(s); });
    $('#unique-users').textContent = pad(users.length);
    $('#user-filter-count').textContent = query || state.userDeviceFilter !== 'all' ? `显示 ${visible.length} / ${sessions.length} 台设备` : `共 ${sessions.length} 台活动设备`;
    $('#user-grid').innerHTML = [...visibleByUser.entries()].map(([name, items]) => {
      const s = items[0], devices = items.map(x => x.device).filter(Boolean).join(' · ');
      const titles = items.map(x => x.title).join(' · ');
      return `<article class="user-card"><div class="user-avatar">${esc(name.slice(0, 2).toUpperCase())}</div><strong>${esc(name)}</strong><small>${items.length} device${items.length === 1 ? '' : 's'} · ${esc(devices || s.client)}</small><div class="user-progress"><span>${esc(titles)}</span><div class="progress-track"><i style="width:${Math.max(...items.map(x => x.progress))}%"></i></div></div></article>`;
    }).join('');
    $('#device-session-count').textContent = pad(visible.length);
    $('#device-empty').hidden = visible.length !== 0;
    if (visible.length === 0) $('#device-empty-detail').textContent = sessions.length && (query || state.userDeviceFilter !== 'all') ? '没有符合当前筛选条件的设备，请清除筛选。' : '服务器出现活动会话后会列在这里。';
    $('#device-session-list').innerHTML = visible.map(s => `<article class="device-session-row"><div class="device-session-client"><span class="device-avatar">${esc((s.platform || s.client).slice(0, 2).toUpperCase())}</span><div><strong>${esc(s.device)}</strong><small>${esc(s.client)} · ${esc(s.platform || 'Unknown platform')}</small></div></div><div class="device-session-user"><strong>${esc(s.user)}</strong><small>${s.state === 'paused' ? '已暂停' : '正在播放'}${s.transcoding ? ' · 转码' : ''}</small></div><div class="device-session-item"><strong>${esc(s.title)}</strong><small>${esc(s.subtitle)}</small></div><div class="device-session-progress"><span>${formatDuration(s.position)} / ${formatDuration(s.duration)}</span><b>${Math.round(s.progress)}%</b><div class="progress-track"><i style="width:${s.progress}%"></i></div></div></article>`).join('');
  }
  function renderInsights() {
    const active = activeSessions(), transcodes = active.filter(s => s.transcoding);
    $('#insight-event-count').textContent = pad(state.feed.length);
    $('#insight-paused-count').textContent = pad(active.filter(s => s.state === 'paused').length);
    $('#insight-transcode-count').textContent = pad(transcodes.length);
    $('#insight-bitrate').textContent = transcodes.reduce((sum, s) => sum + (s.bitrate || 0), 0).toFixed(1);
  }
  function renderLibrary() {
    const lib = state.library || {};
    const ready = Boolean(lib.available);
    const movies = ready ? Number(lib.movies || 0) : 0;
    const series = ready ? Number(lib.series || 0) : 0;
    const episodes = ready ? Number(lib.episodes || 0) : 0;
    const total = movies + series;
    const fmt = value => ready ? Number(value || 0).toLocaleString('en-US') : '—';
    $('#library-movies').textContent = fmt(movies);
    $('#library-series').textContent = fmt(series);
    $('#library-total').textContent = fmt(total);
    $('#library-episodes').textContent = fmt(episodes);
    const movieShare = total > 0 ? movies / total * 100 : 0;
    const seriesShare = total > 0 ? 100 - movieShare : 0;
    const pctLabel = share => total <= 0 ? '—' : share > 0 && share < 1 ? '<1%' : share > 99 && share < 100 ? '>99%' : `${Math.round(share)}%`;
    $('#library-movie-bar').style.width = `${ready ? movieShare : 0}%`;
    $('#library-series-bar').style.width = `${ready ? seriesShare : 0}%`;
    $('#library-movie-pct').textContent = ready ? pctLabel(movieShare) : '—';
    $('#library-series-pct').textContent = ready ? pctLabel(seriesShare) : '—';
    $('#library-updated').textContent = state.demo && ready ? 'DEMO DATA' : ready ? (lib.asOf ? `更新于 ${formatRelative(lib.asOf)}` : '已同步') : '尚未同步';
    const summary = `${fmt(movies)} 部电影 + ${fmt(series)} 部剧集 = ${fmt(total)} 项`;
    if (state.demo) $('#library-status').textContent = ready ? `${summary}（演示数据）` : '演示数据未配置媒体统计。';
    else if (!state.configured) $('#library-status').textContent = '等待管理员配置 Emby。';
    else if (!ready) $('#library-status').textContent = lib.stale ? '暂时无法读取 Emby 媒体统计，管理服务正在重试。' : '尚未收到 Emby 媒体统计。';
    else if (lib.stale) $('#library-status').textContent = `${summary}；当前显示上次成功统计，正在重试刷新。`;
    else $('#library-status').textContent = `${summary}。单集数 ${fmt(episodes)} 集，不计入总数。`;
  }
  function renderArchitecture() {
    $('#arch-poll').textContent = `${state.interval} sec`;
    $('#arch-session-count').textContent = pad(activeSessions().length);
    $('#arch-freshness').textContent = state.demo ? 'DEMO' : state.stale ? 'STALE' : state.configured ? 'LIVE' : 'UNCONFIGURED';
    $('#arch-last-seen').textContent = state.demo ? '演示数据模式 · 不会连接 Emby' : state.stale ? '最近快照已过期，后端正在重试' : state.configured ? (state.connectedAt ? `上次成功：${formatRelative(state.connectedAt)}` : '已配置 · 等待首次轮询') : '等待管理员配置 Emby';
  }
  function renderAll() { renderSessions(); renderStats(); renderFeed(); renderChart(); renderDevices(); renderUsers(); renderLibrary(); renderInsights(); renderArchitecture(); }
  function advanceDemo() {
    state.sessions.forEach(s => { if (s.state === 'playing') { s.position += state.interval; s.progress = Math.min(99, s.position / s.duration * 100); } });
    state.history.push(Math.max(1, activeSessions().length + Math.round(Math.sin(Date.now() / 30000) * 2))); state.history = state.history.slice(-30); renderAll();
  }
  function detectEvents(next) {
    const prev = state.previous;
    next.forEach(s => {
      const before = prev.get(s.id);
      if (!before) addFeed({ type: 'play', title: `${s.user} 开始播放`, detail: `${s.title} · ${s.device}`, time: '刚刚' });
      else if (before.state !== s.state) addFeed({ type: s.state === 'paused' ? 'paused' : 'play', title: `${s.user} ${s.state === 'paused' ? '暂停了播放' : '继续播放'}`, detail: `${s.title} · ${s.device}`, time: '刚刚' });
    });
    prev.forEach((before, id) => { if (!next.some(s => s.id === id)) addFeed({ type: 'done', title: `${before.user} 结束播放`, detail: `${before.title} · ${before.device}`, time: '刚刚' }); });
    state.previous = new Map(next.map(s => [s.id, s]));
  }
  async function fetchRealSessions() {
    const response = await fetch('/api/live/sessions', { headers: { 'Accept': 'application/json' }, cache: 'no-store', credentials: 'same-origin' });
    if (response.status === 401) { showUserLogin(); throw new Error('登录已过期'); }
    if (!response.ok) throw new Error(`监控服务返回 HTTP ${response.status}`);
    const snapshot = await response.json();
    state.configured = Boolean(snapshot.configured);
    state.server = snapshot.server || '';
    state.stale = Boolean(snapshot.stale);
    state.connectedAt = snapshot.asOf || null;
    if (snapshot.library && typeof snapshot.library === 'object') state.library = snapshot.library;
    if (snapshot.brand && typeof snapshot.brand === 'object') applyBrand(snapshot.brand);
    if (Array.isArray(snapshot.modules)) applyModules(snapshot.modules);
    const serverInterval = Number(snapshot.pollIntervalMs) / 1000;
    if (Number.isFinite(serverInterval) && serverInterval >= 3 && serverInterval <= 60) state.interval = Math.round(serverInterval);
    $('#poll-interval').textContent = `${state.interval} SEC`;
    if (!state.configured) {
      state.sessions = [];
      state.feed = [];
      state.previous = new Map();
      state.history.push(0);
    } else if (!state.stale) {
      const next = (Array.isArray(snapshot.sessions) ? snapshot.sessions : []).filter(Boolean).map(normalizeSession);
      detectEvents(next);
      state.sessions = next;
      state.history.push(currentViewerCount());
    }
    state.history = state.history.slice(-30);
    renderAll();
  }
  async function poll() {
    if (state.demo) { advanceDemo(); return; }
    try { await fetchRealSessions(); }
    catch (error) {
      if (!state.authenticated) return;
      if (error && error.message === '登录已过期') return;
      state.stale = true;
      $('#last-sync').textContent = '监控服务暂不可达';
      $('#connection-card').classList.add('stale');
      $('#connection-label').textContent = 'RETRYING';
    }
  }
  function restartTimer() { clearInterval(state.timer); state.timer = setInterval(poll, state.interval * 1000); }
  function applyBrand(brand) {
    if (!brand || typeof brand !== 'object') return;
    const name = String(brand.name || 'EMBY LIVE').trim() || 'EMBY LIVE';
    const nameEl = $('#brand-name');
    if (nameEl) {
      const parts = name.split(/\s+/);
      if (parts.length > 1) nameEl.innerHTML = `${esc(parts.slice(0, -1).join(' '))} <span>${esc(parts[parts.length - 1])}</span>`;
      else nameEl.textContent = name;
    }
    const subEl = $('#brand-subtitle'); if (subEl) subEl.textContent = String(brand.subtitle || '');
    const loginName = $('#login-brand-name'); if (loginName) loginName.textContent = name;
    const loginSub = $('#login-brand-subtitle'); if (loginSub) loginSub.textContent = String(brand.subtitle || '');
    document.title = `${name} // 在线观看监控`;
    const version = Number(brand.logo_version || 0);
    const url = brand.has_logo ? `/api/live/brand-logo?v=${version}` : '';
    const fallback = (Array.from(name)[0] || 'E').toUpperCase();
    for (const id of ['brand-mark', 'login-brand-mark']) {
      const mark = $(`#${id}`); if (!mark) continue;
      if (url) {
        if (mark.dataset.logoUrl !== url) {
          mark.dataset.logoUrl = url; mark.innerHTML = '';
          const img = document.createElement('img'); img.src = url; img.alt = ''; mark.appendChild(img);
        }
      } else if (mark.dataset.logoUrl) {
        mark.dataset.logoUrl = ''; mark.textContent = fallback;
      }
    }
  }
  function applyModules(modules) {
    const clean = [];
    if (Array.isArray(modules)) {
      modules.forEach(id => { if (moduleIds.includes(id) && !clean.includes(id)) clean.push(id); });
    }
    if (clean.length) state.modules = clean;
    const enabled = new Set(state.modules);
    $$('.nav-item').forEach(item => {
      const index = state.modules.indexOf(item.dataset.view);
      item.hidden = index < 0;
      item.style.order = index < 0 ? '99' : String(index);
    });
    if (!enabled.has(state.currentView)) switchView(state.modules[0] || 'live');
  }
  let seekEmbedLoading = false;
  async function ensureSeekPanel() {
    const host = $('#seek-host');
    if (!host || host.shadowRoot || seekEmbedLoading) return;
    seekEmbedLoading = true;
    try {
      const [fragment, css] = await Promise.all([
        fetch('./seek-fragment.html', { cache: 'no-store' }).then(r => { if (!r.ok) throw new Error('fragment'); return r.text(); }),
        fetch('./seek-embed.css', { cache: 'no-store' }).then(r => { if (!r.ok) throw new Error('style'); return r.text(); })
      ]);
      const shadow = host.attachShadow({ mode: 'open' });
      const style = document.createElement('style'); style.textContent = css; shadow.appendChild(style);
      const template = document.createElement('template'); template.innerHTML = fragment; shadow.appendChild(template.content.cloneNode(true));
      window.__SEEK_ROOT__ = shadow; window.__SEEK_HOST__ = host; window.__SEEK_EMBED__ = true;
      if (!document.getElementById('seek-embedded-script')) {
        const script = document.createElement('script');
        script.id = 'seek-embedded-script'; script.src = '/seek/app.js?v=20261218-pwa5';
        script.onerror = () => { host.innerHTML = '<p class="seek-load-error">求片站脚本加载失败，请稍后重试或 <a href="/seek/" target="_blank" rel="noopener">新窗口打开</a>。</p>'; seekEmbedLoading = false; };
        document.body.appendChild(script);
      }
    } catch (_) {
      host.innerHTML = '<p class="seek-load-error">求片站暂时无法加载，请稍后重试或 <a href="/seek/" target="_blank" rel="noopener">新窗口打开</a>。</p>';
      seekEmbedLoading = false;
    }
  }
  function switchView(view) {
    if (!moduleIds.includes(view) || !state.modules.includes(view)) view = state.modules[0] || 'live';
    state.currentView = view;
    if ($('#sidebar').classList.contains('open')) setSidebarOpen(false);
    $$('.nav-item').forEach(item => item.classList.toggle('active', item.dataset.view === view));
    const pages = { live: '#live-page', users: '#users-page', library: '#library-page', insights: '#insights-page', architecture: '#architecture-page', seek: '#seek-page' };
    for (const [name, selector] of Object.entries(pages)) $(selector).hidden = name !== view;
    const titles = { live: 'LIVE NOW', users: 'USERS & DEVICES', library: 'LIBRARY COUNTS', insights: 'PLAYBACK INSIGHTS', architecture: 'SYSTEM MAP', seek: 'SEEK PANEL' };
    $('#view-title').textContent = titles[view] || 'LIVE NOW';
    try { window.scrollTo(0, 0); } catch (_) {}
    if (view === 'seek') ensureSeekPanel();
  }
  function showUserLogin() {
    state.authenticated = false; state.user = null;
    clearInterval(state.timer); state.timer = null;
    const shell = $('#app-shell'), wall = $('#user-login'), chip = $('#user-chip');
    if (shell) shell.hidden = true;
    if (wall) wall.hidden = false;
    if (chip) chip.hidden = true;
    try { window.scrollTo(0, 0); } catch (_) {}
    const userInput = $('#login-username'); if (userInput) setTimeout(() => userInput.focus(), 60);
  }
  function showUserApp() {
    state.authenticated = true;
    const wall = $('#user-login'), shell = $('#app-shell'), chip = $('#user-chip');
    if (wall) wall.hidden = true;
    if (shell) shell.hidden = false;
    try { window.scrollTo(0, 0); } catch (_) {}
    if (chip && state.user) {
      chip.hidden = false;
      const name = state.user.name || 'Emby 用户';
      const n = $('#user-name'); if (n) n.textContent = name;
      const a = $('#user-avatar'); if (a) a.textContent = (Array.from(name)[0] || 'U').toUpperCase();
    }
  }
  async function fetchUserAuth() {
    const response = await fetch('/api/live/auth/me', { headers: { 'Accept': 'application/json' }, cache: 'no-store', credentials: 'same-origin' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }
  async function bootUserAuth() {
    if (state.demo) { state.user = { id: 'demo', name: '演示访客' }; showUserApp(); restartTimer(); return; }
    try {
      const info = await fetchUserAuth();
      if (info.brand) applyBrand(info.brand);
      if (info.authenticated && info.user) { state.user = info.user; showUserApp(); restartTimer(); poll(); return; }
    } catch (_) {}
    showUserLogin();
  }
  async function handleUserLogin(event) {
    event.preventDefault();
    const errEl = $('#login-error'), btn = $('#login-submit');
    if (errEl) errEl.hidden = true;
    const username = ($('#login-username').value || '').trim(), password = $('#login-password').value || '';
    if (!username || !password) { if (errEl) { errEl.textContent = '请输入 Emby 用户名和密码'; errEl.hidden = false; } return; }
    const oldLabel = btn ? btn.innerHTML : '';
    if (btn) { btn.disabled = true; btn.textContent = '正在验证…'; }
    try {
      const response = await fetch('/api/live/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' }, credentials: 'same-origin', body: JSON.stringify({ username, password }) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.authenticated) throw new Error(data.message || 'Emby 账号或密码不正确');
      state.user = data.user; $('#login-password').value = '';
      showUserApp(); restartTimer(); poll();
    } catch (error) {
      if (errEl) { errEl.textContent = error.message || '登录失败，请稍后重试'; errEl.hidden = false; }
    } finally {
      if (btn) { btn.disabled = false; btn.innerHTML = oldLabel; }
    }
  }
  async function handleUserLogout() {
    try { await fetch('/api/live/auth/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin', body: '{}' }); } catch (_) {}
    showUserLogin();
  }
  function bind() {
    $$('.skin-option').forEach(button => button.addEventListener('click', () => applySkin(button.dataset.skin, true)));
    $$('.nav-item').forEach(item => item.addEventListener('click', () => switchView(item.dataset.view)));
    $('#user-login-form').addEventListener('submit', handleUserLogin);
    $('#user-logout').addEventListener('click', handleUserLogout);
    $('#user-search').addEventListener('input', e => { state.userQuery = e.target.value; renderUsers(); });
    $('#user-device-filter').addEventListener('change', e => { state.userDeviceFilter = e.target.value; renderUsers(); });
    $('#reset-user-filter').addEventListener('click', () => { state.userQuery = ''; state.userDeviceFilter = 'all'; $('#user-search').value = ''; $('#user-device-filter').value = 'all'; renderUsers(); });
    $('#mobile-menu').addEventListener('click', () => setSidebarOpen(!$('#sidebar').classList.contains('open')));
    $('#close-sidebar').addEventListener('click', () => setSidebarOpen(false, true));
    $('#sidebar-backdrop').addEventListener('click', () => setSidebarOpen(false, true));
    window.addEventListener('resize', () => { if (window.innerWidth > 820 && $('#sidebar').classList.contains('open')) setSidebarOpen(false); });
    $('#clear-feed').addEventListener('click', () => { state.feed = []; renderFeed(); showToast('活动脉冲已清空'); });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && $('#sidebar').classList.contains('open')) setSidebarOpen(false, true);
      if (e.key.toLowerCase() === 'r' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) poll();
    });
  }
  let installPrompt = null;
  function setupPWA() {
    const installBtn = $('#install-app');
    if (typeof navigator !== 'undefined' && 'serviceWorker' in navigator && (window.location.protocol === 'https:' || ['localhost', '127.0.0.1'].includes(window.location.hostname))) {
      window.addEventListener('load', () => {
        const hadController = !!navigator.serviceWorker.controller;
        let refreshing = false;
        navigator.serviceWorker.addEventListener('controllerchange', () => {
          if (!hadController || refreshing) return;
          refreshing = true;
          window.location.reload();
        });
        navigator.serviceWorker.register('/sw.js', { scope: '/' }).then(reg => { reg.update().catch(() => {}); }).catch(() => {});
      });
    }
    window.addEventListener('beforeinstallprompt', e => {
      e.preventDefault();
      installPrompt = e;
      if (installBtn) installBtn.hidden = false;
    });
    if (installBtn) installBtn.addEventListener('click', async () => {
      if (!installPrompt) return;
      installPrompt.prompt();
      try { await installPrompt.userChoice; } catch (_) {}
      installPrompt = null;
      installBtn.hidden = true;
    });
    window.addEventListener('appinstalled', () => { installPrompt = null; if (installBtn) installBtn.hidden = true; });
  }
  function init() {
    applySkin(state.config.skin || 'mecha');
    setSidebarOpen(false);
    bind(); applyModules(state.modules); renderAll();
    setupPWA();
    bootUserAuth();
  }
  init();
})();
