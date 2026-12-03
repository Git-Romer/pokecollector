// Public effect data only. Private collection metadata stays in the user-scoped read cache.
export const HOLO_BROWSE_CACHE = 'pc-holo-browse-v1'
export const HOLO_COLLECTION_CACHE = 'pc-holo-collection-v1'
export const HOLO_METADATA_TTL_MS = 5 * 60 * 1000
const MAX_BROWSE_BYTES = 160 * 1024 * 1024
const MAX_BROWSE_ENTRIES = 1024
const writers = new WeakMap()

export function createHoloCache({ cachesImpl = globalThis.caches, cacheName = HOLO_BROWSE_CACHE,
  canPersist = () => true, requirePersistence = false } = {}) {
  const key = url => new URL(url, globalThis.location?.origin || 'https://offline.invalid').href
  const enabled = async () => {
    if (!cachesImpl || !canPersist()) return false
    const names = await cachesImpl.keys()
    if (!names.includes('pc-offline-policy-v1')) return true
    const policy = await cachesImpl.open('pc-offline-policy-v1')
    const response = await policy.match(key('/__pc_offline_collection_policy__'))
    return !response || await response.text() !== 'off'
  }
  return {
    async read(url) {
      try {
        if (!await enabled()) return null
        const names = await cachesImpl.keys()
        for (const name of [...new Set([HOLO_COLLECTION_CACHE, cacheName])]) {
          if (!names.includes(name)) continue
          const response = await (await cachesImpl.open(name)).match(key(url))
          if (response) return response
        }
      } catch { /* Storage denial must not prevent online rendering. */ }
      return null
    },
    async write(url, response) {
      if (!cachesImpl) {
        if (requirePersistence) throw new Error('holo_storage_unavailable')
        return false
      }
      // Serialize eviction with writes across concurrent cards sharing this CacheStorage.
      const previous = writers.get(cachesImpl) || Promise.resolve()
      const work = previous.catch(() => {}).then(async () => {
        if (!await enabled()) {
          if (requirePersistence) throw new Error('holo_storage_disabled')
          return false
        }
        const bytes = await response.arrayBuffer()
        const headers = new Headers(response.headers)
        if (!headers.has('x-pc-saved-at')) headers.set('x-pc-saved-at', String(Date.now()))
        headers.set('x-pc-bytes', String(bytes.byteLength))
        if (!canPersist()) throw new Error('account_changed')
        const cache = await cachesImpl.open(cacheName)
        await cache.put(key(url), new Response(bytes, { headers }))
        if (!await enabled()) {
          await cache.delete(key(url))
          if (requirePersistence) throw new Error('holo_storage_disabled')
          return false
        }
        if (cacheName === HOLO_BROWSE_CACHE) {
          const entries = []
          let total = 0
          for (const request of await cache.keys()) {
            const item = await cache.match(request)
            const size = Number(item?.headers.get('x-pc-bytes')) || 0
            total += size
            entries.push({ request, size })
          }
          while (total > MAX_BROWSE_BYTES || entries.length > MAX_BROWSE_ENTRIES) {
            const oldest = entries.shift()
            await cache.delete(oldest.request)
            total -= oldest.size
          }
        }
        return true
      })
      writers.set(cachesImpl, work)
      try { return await work } catch (error) {
        if (requirePersistence) throw error
        return false
      }
    },
  }
}
