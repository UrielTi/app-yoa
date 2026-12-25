/* Service worker de la app del celular: guarda la app para que abra aunque no haya conexión con el PC.
 * Solo funciona en HTTPS (la dirección de lejos, por Tailscale). Los datos se piden siempre al PC;
 * sin conexión, la app muestra lo último que guardó (localStorage). */
const CACHE = "scmoviltec-celular-v2";
const APP = ["/m", "/celular.js", "/celular.css", "/deudas-datos.js", "/iconos.js", "/logo.png", "/icono-180.png", "/icono.png", "/manifest.webmanifest"];

self.addEventListener("install", (e) => e.waitUntil(caches.open(CACHE).then((c) => c.addAll(APP)).then(() => self.skipWaiting())));
self.addEventListener("activate", (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/api/") || u.pathname.startsWith("/fotos/")) return;
  const clave = u.pathname === "/" ? "/m" : u.pathname;
  // primero el PC (siempre lo más nuevo); si no responde, lo guardado
  e.respondWith(fetch(e.request).then((r) => {
    if (r.ok && APP.includes(clave)) { const copia = r.clone(); caches.open(CACHE).then((c) => c.put(clave, copia)); }
    return r;
  }).catch(() => caches.match(clave)));
});
