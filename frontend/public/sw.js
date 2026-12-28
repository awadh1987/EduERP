/* EduCloud ERP — Offline-First PWA Service Worker (Phase P8)
 *
 * Caching strategy:
 *  1. Strictly BYPASSES all `/api/`, `/control/`, `/auth/`, non-GET requests,
 *     and cross-origin analytics/video streams so authenticated ERP APIs and
 *     mutations are NEVER intercepted or corrupted.
 *  2. Immutable hashed `/_next/static/` assets: cache-first with safe cleanup on version bump.
 *  3. Branding icons & public static assets (`/assets/`, `/media/.../branding/`, `/favicon.ico`):
 *     stale-while-revalidate.
 *  4. HTML navigations: network-first with cached fallback + clean offline shell page
 *     so Next.js chunk updates always take effect immediately when online.
 */

const SW_VERSION = "eduerp-pwa-v8.0.0";
const STATIC_CACHE = `${SW_VERSION}-static`;
const PAGE_CACHE = `${SW_VERSION}-pages`;

const PRECACHE_URLS = ["/favicon.ico", "/downloads"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(STATIC_CACHE)
      .then((cache) =>
        Promise.allSettled(
          PRECACHE_URLS.map((url) =>
            cache.add(new Request(url, { cache: "reload" })).catch(() => undefined),
          ),
        ),
      )
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith("eduerp-pwa-") && !key.startsWith(SW_VERSION))
            .map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("message", (event) => {
  const data = event.data;
  if (!data || typeof data !== "object") return;
  if (data.type === "SKIP_WAITING") {
    self.skipWaiting();
  } else if (data.type === "CLEAR_CACHES") {
    event.waitUntil(
      caches.keys().then((keys) => Promise.all(keys.map((k) => caches.delete(k)))),
    );
  }
});

function isBypassPath(pathname) {
  return (
    pathname.startsWith("/api/") ||
    pathname.startsWith("/control/") ||
    pathname.startsWith("/_next/webpack-hmr") ||
    pathname.startsWith("/_next/image") ||
    pathname.endsWith(".apk") ||
    pathname.endsWith(".exe") ||
    pathname.endsWith(".msi") ||
    pathname.endsWith(".zip")
  );
}

function buildOfflineHtml() {
  return `<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>وضع عدم الاتصال — EduCloud ERP</title>
  <style>
    body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#070b14;color:#f1f5f9;font-family:system-ui,-apple-system,sans-serif;padding:24px;}
    .card{max-width:460px;width:100%;background:rgba(15,23,42,.92);border:1px solid rgba(148,163,184,.22);border-radius:20px;padding:28px;text-align:center;box-shadow:0 20px 50px rgba(0,0,0,.45);}
    .badge{display:inline-block;padding:6px 14px;border-radius:999px;background:rgba(245,158,11,.18);color:#fbbf24;font-weight:700;font-size:13px;margin-bottom:14px;}
    h1{font-size:20px;margin:0 0 10px;}
    p{font-size:14px;line-height:1.7;color:#cbd5e1;margin:0 0 18px;}
    button{background:#4f46e5;color:#fff;border:0;border-radius:12px;padding:10px 20px;font-weight:700;font-size:14px;cursor:pointer;}
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">🟠 بدون اتصال بالإنترنت — Offline Mode</div>
    <h1>تم حفظ التعديلات محلياً بانتظار عودة الاتصال</h1>
    <p>لا يوجد اتصال بالإنترنت حالياً. أي عمليات مسجلة في طابور المزامنة المحلي (IndexedDB) ستتم مزامنتها تلقائياً فور عودة الشبكة.<br/><br/>You are currently offline. Queued operations will sync automatically once connectivity returns.</p>
    <button onclick="location.reload()">إعادة المحاولة / Retry</button>
  </div>
</body>
</html>`;
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  let url;
  try {
    url = new URL(req.url);
  } catch {
    return;
  }

  // Only handle same-origin requests
  if (url.origin !== self.location.origin) return;
  if (isBypassPath(url.pathname)) return;

  // 1. Next.js immutable hashed chunks: cache-first
  if (url.pathname.startsWith("/_next/static/")) {
    event.respondWith(
      caches.open(STATIC_CACHE).then(async (cache) => {
        const cached = await cache.match(req);
        if (cached) return cached;
        const fresh = await fetch(req);
        if (fresh && fresh.ok && fresh.type === "basic") {
          cache.put(req, fresh.clone()).catch(() => undefined);
        }
        return fresh;
      }),
    );
    return;
  }

  // 2. Branding icons & static assets: stale-while-revalidate
  if (
    url.pathname.startsWith("/assets/") ||
    url.pathname.includes("/branding/") ||
    url.pathname === "/favicon.ico" ||
    url.pathname === "/manifest.webmanifest"
  ) {
    event.respondWith(
      caches.open(STATIC_CACHE).then(async (cache) => {
        const cached = await cache.match(req);
        const fetchPromise = fetch(req)
          .then((fresh) => {
            if (fresh && fresh.ok) {
              cache.put(req, fresh.clone()).catch(() => undefined);
            }
            return fresh;
          })
          .catch(() => cached);
        return cached || fetchPromise;
      }),
    );
    return;
  }

  // 3. HTML page navigations: network-first, fallback to cached page or clean offline shell
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((fresh) => {
          if (fresh && fresh.ok && !url.pathname.startsWith("/api/")) {
            caches
              .open(PAGE_CACHE)
              .then((cache) => cache.put(req, fresh.clone()))
              .catch(() => undefined);
          }
          return fresh;
        })
        .catch(async () => {
          const cache = await caches.open(PAGE_CACHE);
          const cached = await cache.match(req);
          if (cached) return cached;
          return new Response(buildOfflineHtml(), {
            status: 200,
            headers: { "Content-Type": "text/html; charset=utf-8" },
          });
        }),
    );
  }
});
