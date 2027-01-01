const CACHE = 'staff-connect-v12';
const FILES = [
  './', './index.html', './styles.css?v=10', './config.js?v=10',
  './app.js?v=10', './manifest.json', './crest.svg?v=10',
];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(FILES)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    const stale = keys.filter((k) => k !== CACHE);
    await Promise.all(stale.map((k) => caches.delete(k)));
    await self.clients.claim();
    if (stale.length) {
      const tabs = await self.clients.matchAll({ type: 'window' });
      for (const tab of tabs) {
        tab.postMessage({ type: 'STAFF_CONNECT_UPDATED' });
        if (tab.url && tab.url.startsWith(self.location.origin)) tab.navigate(tab.url).catch(() => {});
      }
    }
  })());
});
self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET' || !event.request.url.startsWith(self.location.origin)) return;
  event.respondWith(
    fetch(event.request).then((response) => {
      const copy = response.clone();
      caches.open(CACHE).then((c) => c.put(event.request, copy));
      return response;
    }).catch(() => caches.match(event.request).then((r) => r || caches.match('./index.html')))
  );
});
