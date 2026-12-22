// Xenai: se o servidor estiver desligado, mostra "Xenai está ligando..." e entra sozinha quando ele voltar.
const CACHE = "xenai-ligando-v1";
const ARQS = ["/static/ligando.html", "/static/logo.svg"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(ARQS))); self.skipWaiting(); });
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  if (e.request.mode !== "navigate") return;          // só as páginas; o resto segue normal
  e.respondWith(fetch(e.request).then(r => {
    if (r.status >= 502 && r.status <= 504) return caches.match("/static/ligando.html").then(p => p || r);
    return r;
  }).catch(() => caches.match("/static/ligando.html")));
});
