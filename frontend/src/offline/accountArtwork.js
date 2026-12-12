// Explicit offline artwork storage, separate from the worker's public image caches.
// A random generation prevents an in-flight write from reviving a signed-out/disabled cache.
// Tokens are checked in memory only; neither cache keys nor stored responses contain them.
export const ARTWORK_POLICY_KEY = 'pc.artwork.policy.v1'
export const ARTWORK_PREFIX = 'pc-account-artwork-v1-'
const IMAGE_LIMIT = 800
const MAX_BYTES = 8 * 1024 * 1024

function safeStorage() {
  try { return globalThis.localStorage } catch { return null }
}
function owner(storage) {
  try { const id = JSON.parse(storage?.getItem('user'))?.id; return Number.isSafeInteger(id) ? id : null } catch { return null }
}
function policy(storage) {
  try { return JSON.parse(storage?.getItem(ARTWORK_POLICY_KEY)) } catch { return null }
}
export function artworkIdentity({ storage = safeStorage(), token } = {}) {
  try {
    const userId = owner(storage)
    const credential = token === undefined ? storage?.getItem('token') : token
    if (userId === null || (storage.getItem('token') || null) !== (credential || null)) return null
    return { userId, current: () => owner(storage) === userId && (storage.getItem('token') || null) === (credential || null) }
  } catch { return null }
}
export function artworkScope({ storage = safeStorage(), token } = {}) {
  try {
    const identity = artworkIdentity({ storage, token })
    const raw = storage.getItem(ARTWORK_POLICY_KEY), value = policy(storage)
    if (!identity || !value || value.userId !== identity.userId || !/^[a-z0-9-]+$/.test(value.generation)) return null
    return {
      userId: value.userId,
      name: ARTWORK_PREFIX + value.userId + '-' + value.generation,
      current: () => storage.getItem(ARTWORK_POLICY_KEY) === raw && identity.current(),
    }
  } catch { return null }
}

export async function configureArtwork(enabled, { storage = safeStorage(), cachesImpl = globalThis.caches } = {}) {
  // Invalidate synchronously, before waiting for any cache operation.
  const id = owner(storage)
  if (!enabled || id === null) storage?.removeItem(ARTWORK_POLICY_KEY)
  else if (policy(storage)?.userId !== id) storage.setItem(ARTWORK_POLICY_KEY, JSON.stringify({ userId: id, generation: crypto.randomUUID() }))
  if (!cachesImpl) return
  for (const name of await cachesImpl.keys()) {
    if (name.startsWith(ARTWORK_PREFIX) && name !== artworkScope({ storage })?.name) await cachesImpl.delete(name)
  }
}

export async function cachedArtwork(scope, src, { cachesImpl = globalThis.caches, origin = globalThis.location?.origin } = {}) {
  if (!scope?.current() || !cachesImpl || !await cachesImpl.has(scope.name)) return null
  const cache = await cachesImpl.open(scope.name)
  if (!scope.current()) { await cachesImpl.delete(scope.name); return null }
  const url = new URL(src, origin)
  // A revision is meaningful for downloads; rendering may request the unversioned route.
  let hit = await cache.match(url.href, { ignoreSearch: !url.search })
  if (!hit && /\/(small|large)$/.test(url.pathname)) {
    url.pathname = url.pathname.replace(/\/(small|large)$/, (_match, size) => size === 'large' ? '/small' : '/large')
    hit = await cache.match(url.href, { ignoreSearch: !url.search })
  }
  if (!scope.current()) { await cachesImpl.delete(scope.name); return null }
  return hit
}

export async function saveArtwork(scope, src, blob, { cachesImpl = globalThis.caches, origin = globalThis.location?.origin, pinned = false } = {}) {
  if (!scope?.current() || !cachesImpl || !/^image\//i.test(blob.type) || blob.size > MAX_BYTES) return false
  const cache = await cachesImpl.open(scope.name)
  if (!scope.current()) { await cachesImpl.delete(scope.name); return false }
  const url = new URL(src, origin).href
  // Store bytes and MIME only. No Authorization request, Vary or upstream headers survive.
  await cache.put(url, new Response(blob, { headers: { 'Content-Type': blob.type, 'X-PC-Pinned': pinned ? '1' : '0' } }))
  if (!scope.current()) { await cachesImpl.delete(scope.name); return false }
  const keys = pinned ? [] : await cache.keys()
  if (keys.length <= IMAGE_LIMIT) return scope.current()
  // Downloaded originals are retained; only opportunistic browsing copies are bounded.
  let browsing = []
  for (const key of keys) {
    if ((await cache.match(key))?.headers.get('X-PC-Pinned') !== '1') browsing.push(key)
  }
  while (browsing.length > IMAGE_LIMIT) await cache.delete(browsing.shift())
  return scope.current()
}

export async function forgetArtwork(scope, src, { cachesImpl = globalThis.caches, origin = globalThis.location?.origin } = {}) {
  if (!scope?.current() || !cachesImpl || !await cachesImpl.has(scope.name)) return
  const cache = await cachesImpl.open(scope.name)
  const pathname = new URL(src, origin).pathname.replace(/\/(small|large)$/, '')
  for (const key of await cache.keys()) {
    if (new URL(key.url).pathname.replace(/\/(small|large)$/, '') === pathname) await cache.delete(key)
  }
}
