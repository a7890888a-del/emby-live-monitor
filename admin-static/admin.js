(() => {
  const $ = s => document.querySelector(s);
  let csrf = '';
  const nextParam = new URLSearchParams(location.search).get('next') || '';
  const safeNext = /^\/(?!\/)[A-Za-z0-9_\-./?=&]*$/.test(nextParam) ? nextParam : '';
  const MODULE_CATALOG = [
    { id: 'live', label: '在线观看', desc: '实时播放会话、进度与活动脉冲' },
    { id: 'users', label: '用户与设备', desc: '在线用户、设备明细和终端分布' },
    { id: 'library', label: '电影与剧集', desc: '电影数、剧集数、合计与单集数' },
    { id: 'insights', label: '播放洞察', desc: 'KPI、观看人数趋势与事件时间线' },
    { id: 'architecture', label: '系统构图', desc: '数据链路、轮询状态与新鲜度' },
    { id: 'seek', label: '求片站', desc: 'TMDB 搜索、Emby 登录与求片管理' }
  ];
  let currentModules = MODULE_CATALOG.map(item => item.id);
  const error = (id, text) => { const e = $(id); e.textContent = text; e.hidden = false; };
  const success = (id, text) => { const e = $(id); e.textContent = text; e.hidden = false; };
  const hide = (...ids) => ids.forEach(id => { $(id).hidden = true; });
  async function api(path, options = {}) {
    const headers = { 'Accept': 'application/json', ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(options.method && options.method !== 'GET' ? { 'X-CSRF-Token': csrf } : {}), ...(options.headers || {}) };
    const response = await fetch(path, { credentials: 'same-origin', cache: 'no-store', ...options, headers });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.message || data.error || `HTTP ${response.status}`);
    return data;
  }
  function showSetup() { $('#setup-card').hidden = false; $('#login-card').hidden = true; $('#console').hidden = true; }
  function showLogin() { $('#setup-card').hidden = true; $('#login-card').hidden = false; $('#console').hidden = true; }
  const SEEK_STATUS = { pending: '待处理', requested: '已下发', done: '已入库', failed: '失败', rejected: '已拒绝' };
  let seekRows = [];
  const seekEsc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const seekTime = v => v ? String(v).replace('T', ' ').slice(0, 16) : '—';
  const seekApi = (path, options = {}) => api('/seek' + path, options);
  function seekMsg(text, bad = false) {
    const e = $('#seek-msg'); if (!e) return;
    e.textContent = text; e.classList.toggle('error', bad); e.classList.toggle('success', !bad); e.hidden = false;
    clearTimeout(seekMsg._t); seekMsg._t = setTimeout(() => { e.hidden = true; }, 4500);
  }
  function seekBadge(label, on, okText) {
    return `<div class="seek-badge-row"><span>${label}</span><b class="seek-badge ${on ? 'ok' : ''}">${on ? (okText || '已启用') : '未配置'}</b></div>`;
  }
  async function loadSeekOverview() {
    try {
      const [d, h] = await Promise.all([
        seekApi('/api/admin/overview'),
        seekApi('/api/health').catch(() => ({}))
      ]);
      $('#seek-stat-total').textContent = d.total ?? '—';
      $('#seek-stat-queue').textContent = d.queue ?? '—';
      $('#seek-stat-done').textContent = (d.by_status && d.by_status.done) || 0;
      $('#seek-stat-users').textContent = d.users ?? '—';
      const rows = d.recent || [];
      $('#seek-recent-rows').innerHTML = rows.length ? rows.slice(0, 8).map(r => `<tr><td><b>${seekEsc(r.title)}</b><small>#${seekEsc(r.id)} · ${r.media_type === 'tv' ? '剧集' : '电影'}</small></td><td>${seekEsc(r.request_by)}</td><td><span class="seek-badge ${r.status === 'done' ? 'ok' : r.status === 'failed' || r.status === 'rejected' ? 'bad' : ''}">${seekEsc(SEEK_STATUS[r.status] || r.status)}</span></td><td>${seekTime(r.created_at)}</td></tr>`).join('') : '<tr><td colspan="4">暂无求片记录</td></tr>';
      $('#seek-notice-preview').textContent = (d.notice && d.notice.content) || '暂无公告';
      $('#seek-service-badges').innerHTML =
        seekBadge('Emby 库检查', !!d.emby_enabled) +
        seekBadge('Telegram 通知', !!d.tg_enabled) +
        seekBadge('MoviePilot', !!(h.mp_ok && h.mp_enabled), '已连接');
    } catch (err) {
      seekMsg('求片总览加载失败：' + err.message, true);
    }
  }
  function renderSeekRequests() {
    const rows = seekRows || [];
    $('#seek-request-rows').innerHTML = rows.length ? rows.map(r => `<tr><td><input type="checkbox" class="seek-row-check" value="${r.id}"></td><td><b>${seekEsc(r.title)}</b><small>#${r.id}${r.year ? ' · ' + seekEsc(r.year) : ''} · ${r.media_type === 'tv' ? '剧集' : '电影'}</small></td><td>${seekEsc(r.request_by)}</td><td>${seekEsc(r.quality || '—')}</td><td><select class="seek-row-status" data-id="${r.id}">${Object.entries(SEEK_STATUS).map(([v, l]) => `<option value="${v}" ${r.status === v ? 'selected' : ''}>${l}</option>`).join('')}</select></td><td>${seekTime(r.created_at)}</td><td><button type="button" class="ghost seek-mini seek-row-delete" data-id="${r.id}">删除</button></td></tr>`).join('') : '<tr><td colspan="7">没有符合条件的求片记录</td></tr>';
    const all = $('#seek-select-all'); if (all) all.checked = false;
    $('#seek-selected-count').textContent = '已选 0 条';
  }
  async function loadSeekRequests() {
    try {
      const q = new URLSearchParams();
      const status = $('#seek-request-status').value; if (status) q.set('status', status);
      const text = $('#seek-request-q').value.trim(); if (text) q.set('q', text);
      q.set('limit', '300');
      seekRows = await seekApi('/api/admin/requests?' + q.toString());
      renderSeekRequests();
    } catch (err) { seekMsg('求片列表加载失败：' + err.message, true); }
  }
  async function seekChangeStatus(id, status) {
    try { await seekApi(`/api/requests/${id}`, { method: 'PATCH', body: JSON.stringify({ status }) }); seekMsg('状态已更新'); loadSeekRequests(); }
    catch (err) { seekMsg('状态更新失败：' + err.message, true); }
  }
  async function seekDeleteRequest(id) {
    if (!confirm(`确认删除求片 #${id}？此操作不可撤销。`)) return;
    try { await seekApi(`/api/requests/${id}`, { method: 'DELETE' }); seekMsg('求片已删除'); loadSeekRequests(); }
    catch (err) { seekMsg('删除失败：' + err.message, true); }
  }
  async function seekBulkApply() {
    const ids = [...document.querySelectorAll('.seek-row-check:checked')].map(x => Number(x.value));
    const status = $('#seek-bulk-status').value;
    if (!ids.length || !status) return seekMsg('请选择记录和目标状态', true);
    try { const d = await seekApi('/api/admin/requests/bulk-status', { method: 'POST', body: JSON.stringify({ ids, status }) }); seekMsg(`已更新 ${d.updated} 条`); loadSeekRequests(); }
    catch (err) { seekMsg('批量更新失败：' + err.message, true); }
  }
  async function loadSeekNotices() {
    try {
      const list = await seekApi('/api/announcements');
      $('#seek-notice-history').innerHTML = list.length ? list.map(n => `<div class="seek-notice-item"><time>${seekTime(n.created_at)}</time><p>${seekEsc(n.content)}</p><button type="button" class="ghost seek-mini" data-del-notice="${n.id}">删除</button></div>`).join('') : '<div class="seek-empty">暂无公告记录</div>';
    } catch (err) { seekMsg('公告加载失败：' + err.message, true); }
  }
  async function loadSeekSettings() {
    try {
      const d = await seekApi('/api/admin/settings');
      $('#seek-mp-base').value = d.mp_base || '';
      $('#seek-mp-hint').textContent = d.mp_configured ? 'Token 已配置（不会显示）' : '尚未配置 Token';
      $('#seek-emby-base').value = d.emby_base || '';
      $('#seek-emby-hint').textContent = d.emby_configured ? 'Key 已配置（不会显示）' : '尚未配置 Key';
      $('#seek-tg-chats').value = (d.tg_chat_ids || []).join(',');
      $('#seek-tg-notify').checked = !!d.tg_notify;
      $('#seek-tg-poll').checked = !!d.tg_poll;
      $('#seek-tg-hint').textContent = d.tg_configured ? 'Bot Token 已配置（不会显示）' : '尚未配置 Bot Token';
      $('#seek-proxy').value = d.proxy || '';
      $('#seek-proxy-hint').textContent = d.proxy_configured ? '当前已启用代理；留空保存可改为直连。TMDB / Telegram 请求会走此代理。' : '当前直连（未使用代理）。支持 http:// / https:// / socks5://。';
    } catch (err) { seekMsg('对接设置加载失败：' + err.message, true); }
  }
  async function seekSave(payload, okText) {
    try { await seekApi('/api/admin/settings', { method: 'POST', body: JSON.stringify(payload) }); seekMsg(okText); loadSeekSettings(); return true; }
    catch (err) { seekMsg('保存失败：' + err.message, true); return false; }
  }
  function switchSeekTab(tab) {
    document.querySelectorAll('.seek-tab').forEach(b => b.classList.toggle('active', b.dataset.seekTab === tab));
    ['overview', 'requests', 'notices', 'settings'].forEach(name => { const panel = $('#seek-panel-' + name); if (panel) panel.hidden = name !== tab; });
    if (tab === 'overview') loadSeekOverview();
    if (tab === 'requests') loadSeekRequests();
    if (tab === 'notices') loadSeekNotices();
    if (tab === 'settings') loadSeekSettings();
  }
  let seekAdminBound = false;
  function bindSeekAdmin() {
    if (seekAdminBound) return; seekAdminBound = true;
    document.querySelectorAll('.seek-tab').forEach(b => b.addEventListener('click', () => switchSeekTab(b.dataset.seekTab)));
    $('#seek-open-requests').addEventListener('click', () => switchSeekTab('requests'));
    $('#seek-request-search').addEventListener('click', loadSeekRequests);
    $('#seek-request-reload').addEventListener('click', loadSeekRequests);
    $('#seek-request-status').addEventListener('change', loadSeekRequests);
    $('#seek-request-q').addEventListener('keydown', e => { if (e.key === 'Enter') loadSeekRequests(); });
    $('#seek-select-all').addEventListener('change', e => { document.querySelectorAll('.seek-row-check').forEach(c => { c.checked = e.target.checked; }); const n = document.querySelectorAll('.seek-row-check:checked').length; $('#seek-selected-count').textContent = `已选 ${n} 条`; });
    $('#seek-request-rows').addEventListener('change', e => {
      if (e.target.classList.contains('seek-row-status')) seekChangeStatus(e.target.dataset.id, e.target.value);
      if (e.target.classList.contains('seek-row-check')) { const n = document.querySelectorAll('.seek-row-check:checked').length; $('#seek-selected-count').textContent = `已选 ${n} 条`; }
    });
    $('#seek-request-rows').addEventListener('click', e => { const b = e.target.closest('.seek-row-delete'); if (b) seekDeleteRequest(b.dataset.id); });
    $('#seek-bulk-apply').addEventListener('click', seekBulkApply);
    $('#seek-notice-input').addEventListener('input', e => { $('#seek-notice-length').textContent = `${e.target.value.length} / 500`; });
    $('#seek-notice-save').addEventListener('click', async () => {
      const content = $('#seek-notice-input').value.trim(); if (!content) return seekMsg('请填写公告内容', true);
      try { await seekApi('/api/announcements', { method: 'POST', body: JSON.stringify({ content }) }); $('#seek-notice-input').value = ''; $('#seek-notice-length').textContent = '0 / 500'; seekMsg('公告已发布'); loadSeekNotices(); }
      catch (err) { seekMsg('公告发布失败：' + err.message, true); }
    });
    $('#seek-notice-history').addEventListener('click', async e => {
      const b = e.target.closest('[data-del-notice]'); if (!b) return;
      if (!confirm('确定删除这条公告？')) return;
      try { await seekApi('/api/announcements/' + b.dataset.delNotice, { method: 'DELETE' }); seekMsg('公告已删除'); loadSeekNotices(); }
      catch (err) { seekMsg('公告删除失败：' + err.message, true); }
    });
    $('#seek-proxy-save').addEventListener('click', () => seekSave({ proxy: $('#seek-proxy').value.trim() }, '代理配置已保存'));
    $('#seek-proxy-test').addEventListener('click', async () => { try { const d = await seekApi('/api/admin/proxy/test', { method: 'POST', body: JSON.stringify({ proxy: $('#seek-proxy').value.trim() }) }); seekMsg(d.message || (d.ok ? '代理连接正常' : '代理连接失败'), !d.ok); } catch (err) { seekMsg('测试失败：' + err.message, true); } });
    $('#seek-mp-save').addEventListener('click', () => seekSave({ mp_base: $('#seek-mp-base').value.trim(), mp_token: $('#seek-mp-token').value.trim() || null }, 'MoviePilot 配置已保存').then(ok => { if (ok) $('#seek-mp-token').value = ''; }));
    $('#seek-mp-test').addEventListener('click', async () => { try { const d = await seekApi('/api/health'); seekMsg(d.mp_ok ? 'MoviePilot 连接正常' : 'MoviePilot 连接失败', !d.mp_ok); } catch (err) { seekMsg('测试失败：' + err.message, true); } });
    $('#seek-emby-save').addEventListener('click', () => seekSave({ emby_base: $('#seek-emby-base').value.trim(), emby_api_key: $('#seek-emby-key').value.trim() || null }, 'Emby 配置已保存').then(ok => { if (ok) $('#seek-emby-key').value = ''; }));
    $('#seek-emby-test').addEventListener('click', async () => { try { const d = await seekApi('/api/emby/status'); seekMsg(d.enabled ? 'Emby 配置已启用' : '请先保存 Emby 地址和 API Key', !d.enabled); } catch (err) { seekMsg('测试失败：' + err.message, true); } });
    $('#seek-tg-save').addEventListener('click', () => seekSave({ tg_bot_token: $('#seek-tg-token').value.trim() || null, tg_chat_ids: $('#seek-tg-chats').value.trim(), tg_notify: $('#seek-tg-notify').checked, tg_poll: $('#seek-tg-poll').checked }, 'Telegram 配置已保存').then(ok => { if (ok) $('#seek-tg-token').value = ''; }));
    $('#seek-tg-test').addEventListener('click', async () => { try { const d = await seekApi('/api/tg/test', { method: 'POST', body: '{}' }); const failed = Object.values(d.results || {}).filter(x => !x.ok); seekMsg(d.ok ? 'Telegram 测试消息已发送' : '发送失败：' + (failed[0] && failed[0].description || '请检查配置'), !d.ok); } catch (err) { seekMsg('测试失败：' + err.message, true); } });
  }
  let brandLogoData = null, brandRemoveLogo = false, brandBound = false;
  function brandMsg(text, bad = false) {
    const e = $('#brand-error'), ok = $('#brand-success');
    if (e) e.hidden = true; if (ok) ok.hidden = true;
    const target = bad ? e : ok; if (!target) return;
    target.textContent = text; target.hidden = false;
  }
  function renderBrandPreview(src, fallback = 'E') {
    const box = $('#brand-logo-preview'); if (!box) return;
    box.innerHTML = '';
    if (src) { const img = document.createElement('img'); img.src = src; img.alt = ''; box.appendChild(img); }
    else box.textContent = String(fallback || 'E').trim().slice(0, 1).toUpperCase() || 'E';
  }
  async function loadBrand() {
    try {
      const d = await api('/api/admin/brand');
      $('#brand-name-input').value = d.name || '';
      $('#brand-subtitle-input').value = d.subtitle || '';
      brandLogoData = null; brandRemoveLogo = false;
      renderBrandPreview(d.has_logo ? `/api/live/brand-logo?v=${d.logo_version || 0}` : '', (d.name || 'E').slice(0, 1));
    } catch (err) { brandMsg('读取品牌设置失败：' + err.message, true); }
  }
  function readBrandLogo(file) {
    if (!file) return;
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) return brandMsg('图片仅支持 PNG / JPEG / WebP', true);
    if (file.size > 5_000_000) return brandMsg('图片过大，请选择 5MB 以内的图片', true);
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const scale = Math.min(1, 256 / Math.max(img.width || 1, img.height || 1));
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(img.width * scale)); canvas.height = Math.max(1, Math.round(img.height * scale));
        canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
        brandLogoData = canvas.toDataURL('image/png'); brandRemoveLogo = false;
        renderBrandPreview(brandLogoData);
        brandMsg('图片已选择，点击“保存品牌设置”生效');
      };
      img.onerror = () => brandMsg('图片解析失败', true);
      img.src = reader.result;
    };
    reader.onerror = () => brandMsg('图片读取失败', true);
    reader.readAsDataURL(file);
  }
  function bindBrand() {
    if (brandBound) return; brandBound = true;
    $('#brand-logo-file').addEventListener('change', e => readBrandLogo(e.target.files && e.target.files[0]));
    $('#brand-remove-logo').addEventListener('click', () => {
      brandLogoData = null; brandRemoveLogo = true;
      renderBrandPreview('', ($('#brand-name-input').value || 'E').slice(0, 1));
      brandMsg('已标记移除图片，保存后生效');
    });
    $('#brand-save').addEventListener('click', async () => {
      const name = $('#brand-name-input').value.trim(), subtitle = $('#brand-subtitle-input').value.trim();
      if (!name) return brandMsg('项目名称不能为空', true);
      const payload = { name, subtitle };
      if (brandLogoData) payload.logo_data = brandLogoData;
      if (brandRemoveLogo) payload.remove_logo = true;
      try {
        const out = await api('/api/admin/brand', { method: 'PUT', body: JSON.stringify(payload) });
        brandLogoData = null; brandRemoveLogo = false;
        renderBrandPreview(out.brand.has_logo ? `/api/live/brand-logo?v=${out.brand.logo_version || 0}` : '', (out.brand.name || 'E').slice(0, 1));
        brandMsg('品牌设置已保存，用户端下一次轮询后生效。');
      } catch (err) { brandMsg('保存失败：' + err.message, true); }
    });
  }
  let adminNavBound = false;
  function switchAdminPage(page) {
    const pages = { emby: '#admin-page-emby', modules: '#admin-page-modules', seek: '#admin-page-seek', brand: '#admin-page-brand', security: '#admin-page-security' };
    if (!pages[page]) page = 'emby';
    document.querySelectorAll('.admin-tab').forEach(b => b.classList.toggle('active', b.dataset.adminPage === page));
    Object.entries(pages).forEach(([name, sel]) => { const el = $(sel); if (el) el.hidden = name !== page; });
    if (page === 'seek') { bindSeekAdmin(); const active = document.querySelector('.seek-tab.active'); switchSeekTab(active ? active.dataset.seekTab : 'overview'); }
    if (page === 'brand') { bindBrand(); loadBrand(); }
  }
  function bindAdminNav() {
    if (adminNavBound) return; adminNavBound = true;
    document.querySelectorAll('.admin-tab').forEach(b => b.addEventListener('click', () => switchAdminPage(b.dataset.adminPage)));
  }
  async function showConsole(token) {
    csrf = token || csrf;
    $('#setup-card').hidden = true; $('#login-card').hidden = true; $('#console').hidden = false;
    bindAdminNav(); bindSeekAdmin(); bindBrand(); switchAdminPage('emby');
    await loadConfig();
  }
  function renderModules() {
    const enabled = new Set(currentModules);
    const ordered = [...currentModules, ...MODULE_CATALOG.map(item => item.id).filter(id => !enabled.has(id))];
    $('#module-list').innerHTML = ordered.map(id => {
      const item = MODULE_CATALOG.find(x => x.id === id);
      const on = enabled.has(id);
      return `<div class="module-row" data-id="${item.id}"><label class="module-check"><input type="checkbox" data-module="${item.id}" ${on ? 'checked' : ''}><span><strong>${item.label}</strong><small>${item.desc}</small></span></label><div class="module-order"><button type="button" data-move="up" aria-label="上移 ${item.label}">↑</button><button type="button" data-move="down" aria-label="下移 ${item.label}">↓</button></div></div>`;
    }).join('');
  }
  async function loadConfig() {
    try {
      const cfg = await api('/api/admin/config');
      $('#emby-url').value = cfg.url || '';
      $('#key-state').textContent = cfg.key_set ? 'API Key 已设置。输入新 Key 才会替换；留空保持不变。' : '尚未配置 API Key';
      if (Array.isArray(cfg.modules)) currentModules = cfg.modules;
      renderModules();
      const adminPath = cfg.admin_path || 'admin';
      $('#admin-path').value = adminPath;
      $('#current-path').textContent = `当前入口：/${adminPath}`;
    } catch (e) {
      if (e.message === 'admin_login_required') showLogin(); else error('#config-error', e.message);
    }
  }
  $('#module-list').addEventListener('click', e => {
    const button = e.target.closest('button[data-move]');
    if (!button) return;
    const row = button.closest('.module-row');
    if (button.dataset.move === 'up' && row.previousElementSibling) row.parentNode.insertBefore(row, row.previousElementSibling);
    if (button.dataset.move === 'down' && row.nextElementSibling) row.parentNode.insertBefore(row.nextElementSibling, row);
  });
  $('#save-modules').addEventListener('click', async () => {
    hide('#module-error', '#module-success');
    const modules = [...document.querySelectorAll('#module-list input[data-module]:checked')].map(input => input.dataset.module);
    if (!modules.length) return error('#module-error', '至少保留一个用户端模块。');
    try {
      const out = await api('/api/admin/modules', { method: 'PUT', body: JSON.stringify({ modules }) });
      currentModules = out.modules;
      renderModules();
      success('#module-success', '模块设置已保存，用户页会在下一次轮询后生效。');
    } catch (err) {
      error('#module-error', err.message === 'csrf_check_failed' ? '登录已过期，请重新登录。' : (err.message || '模块设置保存失败。'));
    }
  });
  $('#login-form').addEventListener('submit', async e => {
    e.preventDefault(); hide('#login-error');
    try { const out = await api('/api/admin/login', { method: 'POST', body: JSON.stringify({ password: $('#login-password').value }) }); $('#login-password').value = ''; await showConsole(out.csrf); if (safeNext) window.location.assign(safeNext); }
    catch (err) { if (err.message === 'invalid_credentials') error('#login-error', '密码不正确。'); else if (err.message === 'too_many_attempts') error('#login-error', '尝试次数太多，请稍后再试。'); else error('#login-error', '登录失败，请稍后重试。'); }
  });
  $('#setup-form').addEventListener('submit', async e => {
    e.preventDefault(); hide('#setup-error');
    const next = $('#setup-new').value;
    if (next !== $('#setup-confirm').value) return error('#setup-error', '两次输入的新密码不一致。');
    try {
      const login = await api('/api/admin/login', { method: 'POST', body: JSON.stringify({ password: $('#setup-current').value }) }); csrf = login.csrf;
      await api('/api/admin/password', { method: 'POST', body: JSON.stringify({ old_password: $('#setup-current').value, new_password: next }) });
      $('#setup-current').value = ''; $('#setup-new').value = ''; $('#setup-confirm').value = ''; await showConsole(csrf); if (safeNext) window.location.assign(safeNext);
    } catch (err) { error('#setup-error', err.message === 'invalid_credentials' ? '初始密码不正确。' : (err.message || '初始化失败。')); }
  });
  $('#config-form').addEventListener('submit', async e => {
    e.preventDefault(); hide('#config-error', '#config-success');
    try {
      const out = await api('/api/admin/config', { method: 'PUT', body: JSON.stringify({ url: $('#emby-url').value, api_key: $('#emby-key').value }) });
      $('#emby-key').value = ''; $('#key-state').textContent = 'API Key 已安全保存在服务器。';
      success('#config-success', `连接成功：${out.server || 'Emby'} · 当前 ${out.session_count} 个会话。`);
    } catch (err) { error('#config-error', err.message === 'emby_unreachable' ? '连不上 Emby。检查服务器地址、网络和 HTTPS 证书。' : (err.message || '保存失败。')); }
  });
  $('#disconnect').addEventListener('click', async () => {
    hide('#config-error', '#config-success');
    if (!confirm('断开 Emby 会清除服务器保存的地址和 API Key，用户页将显示未配置。继续？')) return;
    try { await api('/api/admin/config', { method: 'DELETE' }); $('#emby-url').value = ''; $('#emby-key').value = ''; $('#key-state').textContent = '尚未配置 API Key'; success('#config-success', 'Emby 已断开。'); }
    catch (err) { error('#config-error', err.message); }
  });
  $('#password-form').addEventListener('submit', async e => {
    e.preventDefault(); hide('#password-error', '#password-success');
    try { await api('/api/admin/password', { method: 'POST', body: JSON.stringify({ old_password: $('#password-old').value, new_password: $('#password-new').value }) }); $('#password-old').value = ''; $('#password-new').value = ''; success('#password-success', '管理员密码已更新。'); }
    catch (err) { error('#password-error', err.message === 'current_password_invalid' ? '当前密码不正确。' : '密码至少 14 位；请检查后重试。'); }
  });
  function randomAdminPath() {
    const bytes = new Uint8Array(6);
    if (window.crypto && window.crypto.getRandomValues) window.crypto.getRandomValues(bytes);
    else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
    return 'ops-' + [...bytes].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 10);
  }
  $('#random-path').addEventListener('click', () => { $('#admin-path').value = randomAdminPath(); hide('#path-error', '#path-success'); });
  $('#save-path').addEventListener('click', async () => {
    hide('#path-error', '#path-success');
    const newPath = $('#admin-path').value.trim().toLowerCase().replace(/^\/+|\/+$/g, '');
    if (!/^[a-z0-9][a-z0-9_-]{7,47}$/.test(newPath)) return error('#path-error', '入口路径需 8-48 位，仅小写字母、数字、- 或 _，且以字母或数字开头。');
    try {
      const out = await api('/api/admin/path', { method: 'PUT', body: JSON.stringify({ admin_path: newPath }) });
      $('#admin-path').value = out.admin_path;
      $('#current-path').textContent = `当前入口：/${out.admin_path}`;
      success('#path-success', `入口已改为 /${out.admin_path}，正在跳转…`);
      setTimeout(() => { window.location.assign('/' + out.admin_path); }, 450);
    } catch (err) {
      error('#path-error', err.message === 'invalid_admin_path' ? '入口路径不符合要求或已被占用。' : (err.message || '入口路径保存失败。'));
    }
  });
  $('#logout').addEventListener('click', async () => { try { await api('/api/admin/logout', { method: 'POST', body: '{}' }); } catch (_) {} csrf = ''; showLogin(); });
  (async () => {
    try {
      const status = await api('/api/admin/status');
      if (status.authenticated) { if (safeNext) { window.location.assign(safeNext); return; } await showConsole(status.csrf); }
      else if (status.initialized) showLogin();
      else showSetup();
    } catch (_) { error('#login-error', '管理服务暂不可用，请稍后重试。'); showLogin(); }
  })();
})();
