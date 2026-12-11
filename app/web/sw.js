// Service worker: recibe Web Push (avisos sin datos personales) y abre el caso al tocar.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('push', e => {
  let d = {}; try { d = e.data ? e.data.json() : {}; } catch (_) {}
  e.waitUntil(self.registration.showNotification(d.titulo || 'Soporte TI', {
    body: d.cuerpo || '', tag: d.caso_id || 'jarvis', renotify: true,
    icon: '/icon-192.png', badge: '/icon-192.png', data: { caso_id: d.caso_id || '' }
  }));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = '/?mode=app' + (e.notification.data.caso_id ? '&caso=' + e.notification.data.caso_id : '');
  e.waitUntil(clients.matchAll({ type: 'window', includeUncontrolled: true }).then(ws => {
    for (const w of ws) { if ('focus' in w) { w.postMessage({ caso: e.notification.data.caso_id }); return w.focus(); } }
    return clients.openWindow(url);
  }));
});
