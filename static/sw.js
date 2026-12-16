const CACHE_NAME = 'liga-futbol-v1.08.00'; // <-- CAMBIA ESTO CADA VEZ QUE ACTUALICES (ej: v1.02.01)
const urlsToCache = [
    '/',
    '/static/index.html',
    '/static/logo.png',
    '/static/Equipo_Canal.png',
    '/static/escudo_canal.png'
];

// Instalar y forzar la activación inmediata
self.addEventListener('install', event => {
    self.skipWaiting(); 
    event.waitUntil(
        caches.open(CACHE_NAME).then(cache => {
            return cache.addAll(urlsToCache);
        })
    );
});

// Limpiar cachés antiguas y tomar el control de forma segura
self.addEventListener('activate', event => {
    event.waitUntil(
        caches.keys().then(cacheNames => {
            return Promise.all(
                cacheNames.map(cacheName => {
                    if (cacheName !== CACHE_NAME) {
                        return caches.delete(cacheName);
                    }
                })
            );
        }).then(() => self.clients.claim())
    );
});

// Estrategias de red
self.addEventListener('fetch', event => {
    if (event.request.method !== 'GET') return;

    // Las peticiones de administrador (llevan el PIN) nunca se guardan en la caché del dispositivo
    if (event.request.headers.has('x-admin-pin')) return;

    const url = new URL(event.request.url);

    // 1. NETWORK FIRST: Para HTML, API y datos dinámicos
    if (url.pathname === '/' || 
        url.pathname.endsWith('.html') || url.pathname.endsWith('.css') || 
        url.pathname.startsWith('/api/') || 
        url.pathname.endsWith('grupos.json')) {
        
        event.respondWith(
            fetch(event.request)
                .then(networkResponse => {
                    if (networkResponse && networkResponse.status === 200) {
                        const responseClone = networkResponse.clone();
                        caches.open(CACHE_NAME).then(cache => cache.put(event.request, responseClone));
                    }
                    return networkResponse;
                })
                .catch(() => {
                    return caches.match(event.request);
                })
        );
        return;
    }

    // 2. STALE-WHILE-REVALIDATE: Para imágenes, CDNs y recursos estáticos
    event.respondWith(
        caches.open(CACHE_NAME).then(cache => {
            return cache.match(event.request).then(cachedResponse => {
                const fetchPromise = fetch(event.request).then(networkResponse => {
                    if (networkResponse && networkResponse.status === 200) {
                        cache.put(event.request, networkResponse.clone());
                    }
                    return networkResponse;
                }).catch(() => {});

                return cachedResponse || fetchPromise;
            });
        })
    );
});


// ═══ NOTIFICACIONES PUSH ═══
self.addEventListener('push', event => {
    let d = {};
    try { d = event.data ? event.data.json() : {}; } catch (e) { d = { body: event.data ? event.data.text() : '' }; }
    event.waitUntil(self.registration.showNotification(d.title || 'Ligas Infantiles', {
        body: d.body || '',
        icon: '/static/icon-192.png',
        badge: '/static/icon-192.png',
        tag: d.tag || undefined,
        data: { url: d.url || '/' }
    }));
});

self.addEventListener('notificationclick', event => {
    event.notification.close();
    const destino = (event.notification.data && event.notification.data.url) || '/';
    event.waitUntil(
        self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(lista => {
            for (const c of lista) { if ('focus' in c) return c.focus(); }
            return self.clients.openWindow(destino);
        })
    );
});
