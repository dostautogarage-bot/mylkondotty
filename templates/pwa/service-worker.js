{% load static %}/* Pravarthana Fund service worker.
 * - Static assets: network-first (always fresh, revalidated), cached copy used only when offline.
 * - Pages: always network; when offline, a generic offline page is shown.
 * - Authenticated HTML / POST requests are NEVER cached (data stays private and fresh).
 */
const VERSION = "pf-v7";
const STATIC_CACHE = VERSION + "-static";
const OFFLINE_URL = "{% url 'core:offline' %}";
const PRECACHE = [
  OFFLINE_URL,
  "{% static 'vendor/bootstrap/bootstrap.min.css' %}",
  "{% static 'vendor/bootstrap/bootstrap.bundle.min.js' %}",
  "{% static 'css/app.css' %}",
  "{% static 'js/app.js' %}",
  "{% static 'pwa/icon-192.png' %}"
];

self.addEventListener("install", function (event) {
  event.waitUntil(
    caches.open(STATIC_CACHE).then(function (cache) {
      // cache:"reload" bypasses the browser HTTP cache so we never precache a stale file.
      return Promise.all(PRECACHE.map(function (u) {
        return fetch(new Request(u, { cache: "reload" })).then(function (res) { if (res.ok) { return cache.put(u, res); } });
      }));
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) { return k.indexOf(VERSION) !== 0; }).map(function (k) { return caches.delete(k); }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener("fetch", function (event) {
  var req = event.request;
  if (req.method !== "GET") { return; }
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) { return; }

  // Page navigations: network only, offline page as fallback.
  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(function () { return caches.match(OFFLINE_URL); }));
    return;
  }

  // Static files: stale-while-revalidate (instant from cache, refreshed in background).
  if (url.pathname.indexOf("{% get_static_prefix %}") === 0) {
    event.respondWith(
      caches.open(STATIC_CACHE).then(function (cache) {
        return cache.match(req, { ignoreSearch: true }).then(function (cached) {
          var network = fetch(req).then(function (res) {
            if (res && res.status === 200) { cache.put(req, res.clone()); }
            return res;
          }).catch(function () { return cached; });
          return cached || network;
        });
      })
    );
  }
});
