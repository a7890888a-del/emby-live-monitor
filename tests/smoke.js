const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const root = __dirname + '/..';
const html = fs.readFileSync(`${root}/index.html`, 'utf8');
const source = fs.readFileSync(`${root}/app.js`, 'utf8');
const elements = new Map();
const makeElement = (dataset = {}) => {
  const listeners = {};
  const classes = new Set();
  return {
    dataset, listeners, classList: {
      add: x => classes.add(x), remove: x => classes.delete(x),
      toggle: (x, force = !classes.has(x)) => (force ? classes.add(x) : classes.delete(x), force),
      contains: x => classes.has(x)
    }, style: {}, attributes: {}, value: '', textContent: '', innerHTML: '', hidden: false,
    addEventListener: (name, fn) => { listeners[name] = fn; },
    setAttribute(key, value) { this.attributes[key] = value; },
    focus() {}
  };
};
for (const [, id] of html.matchAll(/\bid="([^"]+)"/g)) elements.set(id, makeElement());
const skinButtons = ['mecha', 'frost', 'solar', 'neon', 'pikachu'].map(skin => makeElement({ skin }));
const navButtons = ['live', 'users', 'library', 'insights', 'architecture', 'seek'].map(view => makeElement({ view }));
const closeButtons = [makeElement(), makeElement()];
const documentElement = { dataset: {} };
const body = makeElement();
const documentListeners = {};
const document = {
  body, documentElement, activeElement: { tagName: 'BODY' },
  querySelector(selector) { const id = selector.startsWith('#') ? selector.slice(1) : ''; return elements.get(id) || null; },
  querySelectorAll(selector) {
    if (selector === '.skin-option') return skinButtons;
    if (selector === '.nav-item') return navButtons;
    if (selector === '[data-close-modal]') return closeButtons;
    return [];
  },
  addEventListener(name, fn) { documentListeners[name] = fn; }
};
const windowListeners = {};
const window = { innerWidth: 390, location: { search: '?demo=1' }, addEventListener(name, fn) { windowListeners[name] = fn; } };
const storage = new Map([['emby-live-monitor-config-v1', JSON.stringify({ url: 'http://old-server', key: 'legacy-secret', skin: 'pikachu' })]]);
const localStorage = { getItem: key => storage.get(key) || null, setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) };
const context = { document, window, localStorage, URL, URLSearchParams, console, setInterval: () => 1, clearInterval() {}, setTimeout() {}, clearTimeout() {}, fetch: async () => { throw Error('unexpected fetch'); } };
vm.runInNewContext(source, context, { filename: 'app.js' });
assert.match(elements.get('session-list').innerHTML, /sess-01/);
assert.deepEqual(JSON.parse(storage.get('emby-live-monitor-config-v1')), { skin: 'pikachu' });
assert.equal((elements.get('session-list').innerHTML.match(/class="session-row"/g) || []).length, 4);
assert.equal(elements.get('hero-stream-count').textContent, '04');
assert.equal(elements.get('hero-cover').src, './skins/pikachu/dashboard.webp');
assert.equal(elements.get('hero-tagline').textContent, 'PIKACHU VOLTAGE · THUNDERBOLT ONLINE');
skinButtons[1].listeners.click();
assert.equal(documentElement.dataset.skin, 'frost');
assert.equal(elements.get('hero-cover').src, './skins/frost.webp');
assert.equal(JSON.parse(storage.get('emby-live-monitor-config-v1')).skin, 'frost');
assert.equal(elements.get('sidebar-backdrop').hidden, true);
elements.get('mobile-menu').listeners.click();
assert.equal(elements.get('sidebar').classList.contains('open'), true);
assert.equal(elements.get('sidebar-backdrop').hidden, false);
assert.equal(body.classList.contains('nav-open'), true);
assert.equal(elements.get('mobile-menu').attributes['aria-expanded'], 'true');
elements.get('sidebar-backdrop').listeners.click();
assert.equal(elements.get('sidebar').classList.contains('open'), false);
assert.equal(elements.get('sidebar-backdrop').hidden, true);
elements.get('mobile-menu').listeners.click();
navButtons[1].listeners.click();
assert.equal(elements.get('sidebar').classList.contains('open'), false);
assert.equal(elements.get('users-page').hidden, false);
assert.equal(elements.get('live-page').hidden, true);
assert.equal(elements.get('insights-page').hidden, true);
assert.equal(elements.get('architecture-page').hidden, true);
elements.get('user-search').listeners.input({ target: { value: 'Kaito' } });
assert.equal(elements.get('device-session-count').textContent, '01');
elements.get('reset-user-filter').listeners.click();
assert.equal(elements.get('device-session-count').textContent, '04');
navButtons[2].listeners.click();
assert.equal(elements.get('library-page').hidden, false);
assert.equal(elements.get('users-page').hidden, true);
assert.equal(elements.get('insights-page').hidden, true);
assert.equal(elements.get('library-movies').textContent, '128');
assert.equal(elements.get('library-series').textContent, '46');
assert.equal(elements.get('library-total').textContent, '174');
assert.equal(elements.get('library-episodes').textContent, '736');
assert.equal(elements.get('library-movie-pct').textContent, '74%');
assert.equal(elements.get('library-series-pct').textContent, '26%');
assert.match(elements.get('library-status').textContent, /128 部电影 \+ 46 部剧集 = 174 项/);
navButtons[3].listeners.click();
assert.equal(elements.get('insights-page').hidden, false);
assert.equal(elements.get('library-page').hidden, true);
assert.equal(elements.get('users-page').hidden, true);
assert.equal(elements.get('live-view').hidden, false);
assert.equal(elements.get('insight-feed').innerHTML, elements.get('activity-feed').innerHTML);
assert.equal(elements.get('insight-event-count').textContent, '06');
assert.equal(elements.get('insight-paused-count').textContent, '01');
navButtons[4].listeners.click();
assert.equal(elements.get('architecture-page').hidden, false);
navButtons[5].listeners.click();
assert.equal(elements.get('seek-page').hidden, false);
assert.equal(elements.get('architecture-page').hidden, true);
assert.equal(elements.get('insights-page').hidden, true);
assert.equal(elements.get('arch-session-count').textContent, '04');
navButtons[0].listeners.click();
assert.equal(elements.get('live-page').hidden, false);
assert.equal(elements.get('architecture-page').hidden, true);
elements.get('mobile-menu').listeners.click();
documentListeners.keydown({ key: 'Escape' });
assert.equal(elements.get('sidebar').classList.contains('open'), false);
skinButtons[4].listeners.click();
assert.equal(documentElement.dataset.skin, 'pikachu');
assert.equal(elements.get('hero-cover').src, './skins/pikachu/dashboard.webp');
assert.equal(elements.get('hero-tagline').textContent, 'PIKACHU VOLTAGE · THUNDERBOLT ONLINE');
assert.equal(skinButtons.filter(x => x.attributes['aria-pressed'] === 'true').length, 1);
assert.equal(JSON.parse(storage.get('emby-live-monitor-config-v1')).skin, 'pikachu');
console.log('smoke OK: dashboard, five skins, drawer close paths');
