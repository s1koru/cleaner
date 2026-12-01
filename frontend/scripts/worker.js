self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)))
})

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const names = await caches.keys()
    await Promise.all(names.filter(name => name.startsWith('cleaner-shell-') && name !== CACHE)
      .map(name => caches.delete(name)))
    await self.clients.claim()
  })())
})

self.addEventListener('fetch', event => {
  const request = event.request
  const url = new URL(request.url)
  if (request.method !== 'GET' || url.origin !== self.location.origin) return
  if (SHELL.includes(url.pathname)) {
    event.respondWith(caches.open(CACHE).then(async cache => await cache.match(url.pathname) || fetch(request)))
  } else if (request.mode === 'navigate' && ['/', '/today', '/home', '/week', '/rewards', '/settings'].includes(url.pathname)) {
    event.respondWith(fetch(request).catch(async () => {
      const cache = await caches.open(CACHE)
      return cache.match('/index.html')
    }))
  }
})

self.addEventListener('push', event => {
  let payload = {}
  try { payload = event.data?.json() || {} } catch {}
  event.waitUntil(self.registration.showNotification(payload.title || 'Мел и солнечный дом', {
    body: payload.body || 'Загляни на страницу "Сегодня".',
    tag: payload.tag || 'cleaner-push',
    icon: '/icons/mel-192.png',
    data: { url: '/today' },
  }))
})

self.addEventListener('notificationclick', event => {
  event.notification.close()
  event.waitUntil((async () => {
    const target = new URL('/today', self.location.origin).href
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    for (const client of windows) {
      if (new URL(client.url).origin !== self.location.origin) continue
      try {
        if (client.url === target) return await client.focus()
        const opened = await client.navigate(target)
        if (opened) return await opened.focus()
      } catch {}
    }
    return self.clients.openWindow(target)
  })())
})

