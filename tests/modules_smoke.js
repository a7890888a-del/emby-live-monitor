const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const root = __dirname + '/..';
const html = fs.readFileSync(`${root}/index.html`, 'utf8');
const source = fs.readFileSync(`${root}/app.js`, 'utf8');

function makeElement(dataset = {}) {
  const listeners = {};
  const classes = new Set();
  return {
    dataset, listeners, style: {}, attributes: {}, value: '', textContent: '', innerHTML: '', hidden: false,
    classList: { add: x => classes.add(x), remove: x => classes.delete(x), toggle: (x, force = !classes.has(x)) => (force ? classes.add(x) : classes.delete(x), force), contains: x => classes.has(x) },
    addEventListener(name, fn) { listeners[name] = fn; },
    setAttribute(key, value) { this.attributes[key] = value; }, focus() {}
  };
}

(async () => {
  const elements = new Map();
  for (const [, id] of html.matchAll(/\bid="([^"]+)"/g)) elements.set(id, makeElement());
  const skinButtons = ['mecha', 'frost', 'solar', 'neon', 'pikachu'].map(skin => makeElement({ skin }));
  const navButtons = ['live', 'users', 'library', 'insights', 'architecture', 'seek'].map(view => makeElement({ view }));
  const closeButtons = [makeElement(), makeElement()];
  const documentListeners = {};
  const document = {
    body: makeElement(), documentElement: { dataset: {} }, activeElement: { tagName: 'BODY' },
    querySelector(selector) { return elements.get(selector.startsWith('#') ? selector.slice(1) : '') || null; },
    querySelectorAll(selector) { return selector === '.skin-option' ? skinButtons : selector === '.nav-item' ? navButtons : selector === '[data-close-modal]' ? closeButtons : []; },
    addEventListener(name, fn) { documentListeners[name] = fn; }
  };
  const snapshot = {
    configured: false, stale: false, asOf: null, pollIntervalMs: 5000, sessions: [],
    modules: ['library'],
    library: { available: true, stale: false, movies: 35656, series: 55, episodes: 2799, total: 35711, asOf: null }
  };
  const context = {
    document, window: { innerWidth: 390, location: { search: '' }, addEventListener() {} },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, URL, URLSearchParams, console,
    setInterval: () => 1, clearInterval() {}, setTimeout() {}, clearTimeout() {},
    fetch: async (url) => {
      if (String(url).includes('/api/live/auth/me')) return { ok: true, json: async () => ({ authenticated: true, user: { id: 'test-user', name: 'Test User' }, brand: { name: 'EMBY LIVE', subtitle: 'CONTROL ROOM', has_logo: false, logo_version: 0 } }) };
      return { ok: true, json: async () => snapshot };
    }
  };
  vm.runInNewContext(source, context, { filename: 'app.js' });
  await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(navButtons[0].hidden, true);
  assert.equal(navButtons[1].hidden, true);
  assert.equal(navButtons[2].hidden, false);
  assert.equal(navButtons[3].hidden, true);
  assert.equal(navButtons[4].hidden, true);
  assert.equal(navButtons[2].style.order, '0');
  assert.equal(elements.get('library-page').hidden, false);
  assert.equal(elements.get('live-page').hidden, true);
  assert.equal(elements.get('view-title').textContent, 'LIBRARY COUNTS');
  assert.equal(elements.get('library-movies').textContent, '35,656');
  assert.equal(elements.get('library-series').textContent, '55');
  assert.equal(elements.get('library-total').textContent, '35,711');
  assert.equal(elements.get('library-movie-pct').textContent, '>99%');
  assert.equal(elements.get('library-series-pct').textContent, '<1%');
  console.log('modules smoke OK: admin-selected modules filter and reorder nav');
})().catch(error => { console.error(error); process.exit(1); });
