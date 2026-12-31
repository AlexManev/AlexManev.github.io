// Keeps Twin City playable with no connection. The page always comes from the
// network when there is one, so an update shows up on the next opening; the
// copy kept here is only used offline or when the network is too slow.
// Change NAME only if the list of FONTS changes.
const NAME = 'twin-city-1', PAGE = './', WAIT = 4000;
const FONTS = ['potta-one-latin-400', 'zen-kaku-gothic-new-latin-500', 'zen-kaku-gothic-new-latin-700', 'zen-kaku-gothic-new-latin-900'].map(f => `fonts/${f}-normal.woff2`);

self.addEventListener('install', e => {
  e.waitUntil(caches.open(NAME).then(c => c.addAll([PAGE, ...FONTS].map(u => new Request(u, { cache: 'reload' })))).then(() => self.skipWaiting()));
});

// caches are shared by every app on this site: only ever clear our own
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith('twin-city-') && k !== NAME).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});

// 'no-cache' asks the server whether the browser's own copy is still current
async function fresh() {
  const r = await fetch(PAGE, { cache: 'no-cache' });
  if (!r.ok || r.redirected || !(r.headers.get('content-type') || '').includes('text/html')) throw new Error('not the game');
  await (await caches.open(NAME)).put(PAGE, r.clone());
  return r;
}

async function page(e) {
  const net = fresh(), kept = await caches.match(PAGE, { cacheName: NAME });
  e.waitUntil(net.catch(() => {}));
  if (!kept) return net.catch(() => fetch(e.request));
  return Promise.race([net.catch(() => kept), new Promise(done => setTimeout(done, WAIT, kept))]);
}

self.addEventListener('fetch', e => {
  const u = new URL(e.request.url), here = new URL(PAGE, self.registration.scope).pathname;
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  if (e.request.mode === 'navigate' && (u.pathname === here || u.pathname === here + 'index.html')) e.respondWith(page(e));
  else if (u.pathname.startsWith(here + 'fonts/')) e.respondWith(caches.match(e.request, { cacheName: NAME }).then(r => r || fetch(e.request)));
});
