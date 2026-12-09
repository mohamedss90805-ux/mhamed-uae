/* Service Worker — تشغيل بلا إنترنت بعد اكتمال التجهيز
   يخزّن مسبقاً أصول التطبيق وكل المكتبات المحلية (PDF.js وعامله، pdf-lib، JSZip،
   Tesseract وعامله ونواته WASM وبيانات العربية) من نفس الموقع فقط، دون أي مصدر خارجي. */
const PREFIX = 'maktab-pdf-';
const VERSION = 'v2-local-libs-1';
const CACHE = PREFIX + VERSION;

const CORE = [
  './',
  './index.html',
  './manifest.webmanifest',
  './icon-192.png',
  './icon-512.png',
  './icon-maskable.png'
];

// نسخ محلية مثبّتة الإصدار — انظر libs/README.md
const LIBS = [
  './libs/pdfjs/pdf.min.js',
  './libs/pdfjs/pdf.worker.min.js',
  './libs/pdf-lib/pdf-lib.min.js',
  './libs/jszip/jszip.min.js',
  './libs/tesseract/tesseract.min.js',
  './libs/tesseract/worker.min.js',
  './libs/tesseract-core/tesseract-core-simd-lstm.wasm.js',
  './libs/tesseract-core/tesseract-core-lstm.wasm.js',
  './libs/tessdata/4.0.0_best_int/ara.traineddata.gz'
];

const abs = p => new URL(p, self.location).href;
const PRECACHE = [...CORE, ...LIBS].map(abs);
const CORE_SET = new Set(CORE.map(abs));
const PRECACHE_SET = new Set(PRECACHE);
const INDEX = abs('./index.html');

async function broadcast(msg) {
  const list = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
  list.forEach(c => c.postMessage(msg));
}

// تخزين ملف بملف مع إعلام الصفحة بالتقدم؛ يتخطى ما خُزّن سابقاً في نفس الإصدار
// فتُستكمل المحاولة التالية بعد أي انقطاع. أي فشل يُفشل التثبيت كاملاً.
async function precache() {
  const cache = await caches.open(CACHE);
  const total = PRECACHE.length;
  let done = 0;
  for (const url of PRECACHE) {
    if (!(await cache.match(url))) {
      const res = await fetch(new Request(url, { cache: 'reload' }));
      if (!res.ok) throw new Error(`${url} → HTTP ${res.status}`);
      await cache.put(url, res);
    }
    done++;
    broadcast({ type: 'progress', done, total });
  }
}

async function status() {
  const cache = await caches.open(CACHE);
  const missing = [];
  for (const url of PRECACHE) if (!(await cache.match(url))) missing.push(url);
  return { type: 'status', version: VERSION, total: PRECACHE.length, missing };
}

self.addEventListener('install', e => {
  e.waitUntil(
    precache()
      .then(() => self.skipWaiting())
      .catch(err => {
        broadcast({ type: 'install-failed', error: String(err) });
        throw err;
      })
  );
});

// يحذف فقط مخازن هذا التطبيق القديمة (البادئة maktab-pdf-) ولا يمس مخازن
// أي تطبيق آخر يشارك نفس النطاق (مثل username.github.io).
self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k.startsWith(PREFIX) && k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('message', e => {
  if (!e.data || e.data.type !== 'status') return;
  const port = e.ports && e.ports[0];
  e.waitUntil(status().then(s => (port || e.source).postMessage(s)));
});

async function refresh(cache, req, key) {
  if (self.navigator && self.navigator.onLine === false) return null;
  try {
    const res = await fetch(req, { cache: 'no-cache' });
    if (res.ok && res.type === 'basic') await cache.put(key, res.clone());
    return res;
  } catch (_) {
    return null;
  }
}

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return; // لا تعامل مع أي طلب خارجي

  e.respondWith((async () => {
    const cache = await caches.open(CACHE);

    // فتح الصفحة: من المخزن فوراً مع تحديث خلفي (stale-while-revalidate)
    if (req.mode === 'navigate') {
      let key = url.origin + url.pathname;
      let cached = await cache.match(key);
      if (!cached) { key = INDEX; cached = await cache.match(INDEX); }
      const net = refresh(cache, req, key);
      if (cached) { e.waitUntil(net); return cached; }
      return (await net) || new Response('غير متصل ولم يكتمل تجهيز التطبيق للعمل دون اتصال بعد.', {
        status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' }
      });
    }

    const key = url.origin + url.pathname;
    const cached = await cache.match(key);
    if (cached) {
      // أصول التطبيق: تحديث خلفي؛ المكتبات ثابتة الإصدار فلا داعي لتحديثها
      if (CORE_SET.has(key)) e.waitUntil(refresh(cache, req, key));
      return cached;
    }
    const res = await fetch(req);
    if (res.ok && res.type === 'basic' && PRECACHE_SET.has(key)) e.waitUntil(cache.put(key, res.clone()));
    return res;
  })());
});
