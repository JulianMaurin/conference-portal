// Stale-while-revalidate Service Worker for offline schedule browsing.
// Static assets use stale-while-revalidate; public read-only schedule/talk HTML pages use
// network-first with cache fallback so CSRF tokens and auth state stay fresh online while cached
// views remain readable when conference Wi-Fi drops. Authenticated responses carry
// Cache-Control: private, no-store and are never cached; logout and account deletion purge
// PAGE_CACHE even on POST requests.

const CACHE_VERSION = "conference-portal-v2";
const STATIC_CACHE = `${CACHE_VERSION}-static`;
const PAGE_CACHE = `${CACHE_VERSION}-pages`;
const ACTIVE_CACHES = new Set([STATIC_CACHE, PAGE_CACHE]);

const BYPASS_PREFIXES = ["/accounts/", "/admin/", "/staffing/", "/ht/", "/i18n/"];
const PRIVATE_TALK_SEGMENTS = ["/questions", "/open-spaces", "/saved/", "/notes/", "/kiosk"];

function isLogoutOrDelete(pathname) {
  return (
    pathname.startsWith("/accounts/logout") ||
    pathname.startsWith("/accounts/profile/delete") ||
    pathname.endsWith("/logout/")
  );
}

function isCacheablePage(url) {
  if (BYPASS_PREFIXES.some((prefix) => url.pathname.startsWith(prefix))) {
    return false;
  }
  if (url.pathname.endsWith(".ics") || url.pathname.endsWith(".md")) {
    return false;
  }
  if (PRIVATE_TALK_SEGMENTS.some((seg) => url.pathname.includes(seg))) {
    return false;
  }
  return url.pathname === "/" || url.pathname.startsWith("/talks/");
}

function isCacheableResponse(response) {
  if (!response || response.status !== 200 || response.type !== "basic") {
    return false;
  }
  const cacheControl = (response.headers.get("Cache-Control") || "").toLowerCase();
  return !cacheControl.includes("no-store") && !cacheControl.includes("private");
}

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => !ACTIVE_CACHES.has(key)).map((key) => caches.delete(key)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  // Clear cached HTML pages on logout or account deletion (both GET and POST).
  if (isLogoutOrDelete(url.pathname)) {
    event.waitUntil(caches.delete(PAGE_CACHE));
    return;
  }

  if (request.method !== "GET") {
    return;
  }
  // Never intercept HTMX fragment requests or polls.
  if (request.headers.get("HX-Request")) {
    return;
  }

  // Static assets: stale-while-revalidate.
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.open(STATIC_CACHE).then((cache) =>
        cache.match(request).then((cached) => {
          const networkPromise = fetch(request)
            .then((response) => {
              if (response && response.status === 200 && response.type === "basic") {
                cache.put(request, response.clone());
              }
              return response;
            })
            .catch(() => cached || Response.error());
          return cached || networkPromise;
        })
      )
    );
    return;
  }

  // Public browsable schedule and talk pages: network-first with offline cache fallback.
  if (request.mode === "navigate" && isCacheablePage(url)) {
    event.respondWith(
      caches.open(PAGE_CACHE).then((cache) =>
        fetch(request)
          .then((response) => {
            if (isCacheableResponse(response)) {
              cache.put(request, response.clone());
            }
            return response;
          })
          .catch(() => cache.match(request).then((cached) => cached || Response.error()))
      )
    );
  }
});
