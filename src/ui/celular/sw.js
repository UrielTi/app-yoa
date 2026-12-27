/* Service worker de la app del celular: guarda la app para que abra aunque el PC esté apagado, dormido o lejos.
 * Solo funciona en una dirección segura (https, la de Tailscale). Los datos no pasan por aquí: los pide la app
 * al PC y, sin conexión, muestra lo último que guardó en el celular.
 * Primero lo guardado (abre al instante): si se esperara al PC y el PC está dormido, la pantalla quedaría
 * en negro hasta que el celular se canse de esperar. Lo nuevo llega con una versión nueva de este archivo:
 * el PC le pone su versión al servirlo, y entonces se baja la app completa de una sola vez. */
const VERSION = "scmoviltec-celular-__VERSION__";
const APP = ["/m", "/celular.js", "/celular.css", "/deudas-datos.js", "/iconos.js", "/logo.png", "/icono-180.png", "/icono.png", "/icono.ico", "/manifest.webmanifest"];

// cada versión se guarda completa y sin la caché del navegador: nunca quedan archivos de dos versiones mezclados
self.addEventListener("install", (e) => e.waitUntil(caches.open(VERSION)
  .then((c) => c.addAll(APP.map((u) => new Request(u, { cache: "reload" }))))
  .then(() => self.skipWaiting())));
self.addEventListener("activate", (e) => e.waitUntil(caches.keys()
  .then((ks) => Promise.all(ks.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
  .then(() => self.clients.claim())));
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/api/") || u.pathname.startsWith("/fotos/")) return;
  const clave = e.request.mode === "navigate" || u.pathname === "/" ? "/m" : u.pathname;
  e.respondWith(caches.open(VERSION).then(async (cache) => {
    const guardada = await cache.match(clave);
    if (guardada) return guardada;
    const r = await fetch(e.request).catch(() => null);
    if (r && r.ok && APP.includes(clave)) cache.put(clave, r.clone());
    return r || new Response("Sin conexión con el PC", { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
  }));
});
