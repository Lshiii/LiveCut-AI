const config = /*__LIVECUT_OFFLINE_CONFIG__*/;

const directory = new URL('./', self.location.href)
const localPage = new URL('local.html', directory)
const digestPattern = /^[0-9a-f]{64}$/
const assetPattern = /^assets\/[A-Za-z0-9._-]+\.(?:js|css)$/
const speechWorkerPattern = /^local\.html\.speech\.worker-[\w-]+\.js$/
const cachePrefix = `livecut:offline:${encodeURIComponent(self.registration.scope)}:`
const cacheName = cachePrefix + config.revision
const files = new Map()

const secureOrigin = directory.protocol === 'https:'
  || directory.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(directory.hostname)
if (!secureOrigin || self.registration.scope !== localPage.href || !digestPattern.test(config.revision) || !Array.isArray(config.files)) {
  throw new Error('Invalid local editor offline configuration.')
}
for (const { path, sha256 } of config.files) {
  if (path !== 'local.html' && path !== 'THIRD-PARTY-NOTICES.md' && path !== 'sample/lesson.jpg'
    && !assetPattern.test(path) && !speechWorkerPattern.test(path)) {
    throw new Error('Unexpected local editor offline path.')
  }
  const url = new URL(path, directory).href
  if (files.has(url) || !digestPattern.test(sha256)) throw new Error('Invalid local editor offline file.')
  files.set(url, sha256)
}
if (!files.has(localPage.href)) throw new Error('The offline bundle is missing the local editor.')

async function verifiedResponse(url, expected, signal) {
  const response = await fetch(url, { mode: 'same-origin', credentials: 'omit', cache: 'no-store', redirect: 'error', signal })
  if (response.status !== 200 || response.type !== 'basic' || response.url !== url) {
    throw new Error('An offline file is unavailable.')
  }
  const digest = await crypto.subtle.digest('SHA-256', await response.clone().arrayBuffer())
  const hex = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')
  if (hex !== expected) throw new Error('An offline file did not match the installed revision.')
  return response
}

async function writeBundle() {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 30_000)
  try {
    // Stage every verified response before touching Cache Storage, so a broken deployment cannot replace a bundle.
    const verified = await Promise.all(Array.from(files, async ([url, sha256]) =>
      [url, await verifiedResponse(url, sha256, controller.signal)]))
    controller.signal.throwIfAborted()
    const existed = await caches.has(cacheName)
    try {
      const cache = await caches.open(cacheName)
      for (const [url, response] of verified) await cache.put(url, response)
    } catch (error) {
      if (!existed) await caches.delete(cacheName)
      throw error
    }
  } finally {
    clearTimeout(timer)
    controller.abort()
  }
}

let writing
function prepareBundle() {
  writing ??= writeBundle().finally(() => { writing = undefined })
  return writing
}

function fromBundle(url) {
  return caches.match(url, { cacheName, ignoreVary: true }).catch(() => undefined)
}

async function hasBundle() {
  const entries = await Promise.all(Array.from(files.keys(), fromBundle))
  return entries.every(Boolean)
}

self.addEventListener('install', event => { event.waitUntil(prepareBundle()) })

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    await self.clients.claim()
    if (!await hasBundle()) return
    const keys = await caches.keys()
    await Promise.all(keys.filter(key => key !== cacheName && key.startsWith(cachePrefix)
      && digestPattern.test(key.slice(cachePrefix.length))).map(key => caches.delete(key)))
  })())
})

function isLocalClient(client) {
  if (client?.type !== 'window') return false
  const url = new URL(client.url)
  return url.origin === directory.origin && url.pathname === localPage.pathname
}

async function navigateLocal(request) {
  const cached = await fromBundle(localPage.href)
  // Pin HTML and hashed chunks to the active revision. If storage was evicted, allow online recovery.
  if (!cached) return fetch(request)
  if (await hasBundle()) return cached
  try {
    const online = await fetch(request)
    return online.ok ? online : cached
  } catch { return cached }
}

async function readAsset(request, url, clientId) {
  // A dedicated worker's initial request can lack a window client ID.
  // Only allow the exact, digest-verified entry in this revision's manifest.
  if ((request.destination === 'worker' && speechWorkerPattern.test(url.slice(directory.href.length)))
    || (clientId && isLocalClient(await self.clients.get(clientId)))) {
    const cached = await fromBundle(url)
    if (cached) return cached
  }
  return fetch(request)
}

self.addEventListener('fetch', event => {
  const { request } = event
  if (request.method !== 'GET' || request.headers.has('Range')) return
  const url = new URL(request.url)
  if (url.origin !== directory.origin || url.protocol !== directory.protocol) return
  if (request.mode === 'navigate' && url.pathname === localPage.pathname) {
    event.respondWith(navigateLocal(request))
  } else if (url.pathname !== localPage.pathname && files.has(url.href)) {
    event.respondWith(readAsset(request, url.href, event.clientId))
  }
})

self.addEventListener('message', event => {
  const port = event.ports[0]
  const type = event.data?.type
  if (!port || !isLocalClient(event.source) || (type !== 'LIVECUT_OFFLINE_STATUS' && type !== 'LIVECUT_OFFLINE_REPAIR')) return
  event.waitUntil((async () => {
    if (type === 'LIVECUT_OFFLINE_REPAIR') await prepareBundle().catch(() => {})
    port.postMessage({ ready: await hasBundle(), revision: config.revision })
  })())
})
