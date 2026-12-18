/* Emby Live Monitor PWA service worker: offline shell only, never caches APIs or admin/seek pages. */
const VERSION = '20261218-pwa3';
const CACHE = 'emby-live-shell-' + VERSION;
const SHELL = [
  '/',
  '/index.html',
  '/app.css',
  '/skins.css',
  '/app.js',
  '/seek-embed.css',
  '/seek-fragment.html',
  '/manifest.webmanifest',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/icon-maskable-512.png',
  '/icons/apple-touch-icon.png',
  '/skins/mecha.webp',
  '/skins/frost.webp',
  '/skins/solar.webp',
  '/skins/neon.webp',
  '/skins/pikachu/dashboard.webp',
  '/skins/pikachu/field.webp',
  '/skins/pikachu/zap.webp'
];
const SHELL_PATHS = new Set(SHELL);

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE)
      .then(cache => Promise.allSettled(SHELL.map(url => cache.add(new Request(url, { cache: 'reload' })))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(key => key.indexOf('emby-live-shell-') === 0 && key !== CACHE).map(key => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  const path = url.pathname;

  // Never intercept dynamic APIs, admin pages/assets, seek pages/APIs or internal services.
  if (path.startsWith('/api/') || path.startsWith('/seek/') || path.startsWith('/internal/')) return;
  if (path === '/sw.js' || path === '/manifest.webmanifest' || path === '/admin.js' || path === '/admin.css') return;

  if (request.mode === 'navigate') {
    if (path !== '/') return;
    event.respondWith(
      fetch(request)
        .then(response => {
          if (response && response.ok) {
            const copy = response.clone();
            caches.open(CACHE).then(cache => cache.put('/', copy)).catch(() => {});
          }
          return response;
        })
        .catch(() => caches.match('/').then(cached => cached || Response.error()))
    );
    return;
  }

  if (!SHELL_PATHS.has(path)) return;

  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const cached = await cache.match(path);
    if (cached) {
      fetch(request).then(response => {
        if (response && response.ok) cache.put(path, response.clone()).catch(() => {});
      }).catch(() => {});
      return cached;
    }
    try {
      const response = await fetch(request);
      if (response && response.ok) cache.put(path, response.clone()).catch(() => {});
      return response;
    } catch (error) {
      return Response.error();
    }
  })());
});
