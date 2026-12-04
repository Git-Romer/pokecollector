import { it, expect, vi } from 'vitest'
import { createHoloCache, HOLO_BROWSE_CACHE, HOLO_COLLECTION_CACHE } from './holoCache'

function browserCaches() {
  const stores = new Map()
  return { stores, keys: async () => [...stores.keys()], delete: async name => stores.delete(name),
    open: async name => {
      if (!stores.has(name)) stores.set(name, new Map())
      const entries = stores.get(name), key = input => input.url || input
      return { match: async input => entries.get(key(input))?.clone(),
        put: async (input, response) => entries.set(key(input), response.clone()),
        delete: async input => entries.delete(key(input)),
        keys: async () => [...entries.keys()].map(url => new Request(url)) }
    } }
}
const url = 'https://effects.example/api/holo/list'

it('bounds browse entries without evicting explicitly downloaded effects', async () => {
  const cachesImpl = browserCaches(), cache = await cachesImpl.open(HOLO_BROWSE_CACHE)
  for (let i = 0; i < 1024; i++) await cache.put(`${url}?i=${i}`, new Response('x', { headers: { 'x-pc-bytes': '1' } }))
  const pinned = await cachesImpl.open(HOLO_COLLECTION_CACHE)
  await pinned.put(url, new Response('pinned'))
  await createHoloCache({ cachesImpl }).write(url, new Response('new'))
  expect((await cache.keys()).length).toBe(1024)
  expect(await cache.match(`${url}?i=0`)).toBeUndefined()
  expect(await (await pinned.match(url)).text()).toBe('pinned')
})

it('enforces the browse byte limit as well as the entry count', async () => {
  const cachesImpl = browserCaches(), cache = await cachesImpl.open(HOLO_BROWSE_CACHE)
  await cache.put(url, new Response('old', { headers: { 'x-pc-bytes': String(160 * 1024 * 1024) } }))
  await createHoloCache({ cachesImpl }).write(`${url}?new`, new Response('new'))
  expect(await cache.match(url)).toBeUndefined()
  expect(await (await cache.match(`${url}?new`)).text()).toBe('new')
})

it('does not renew metadata freshness when pinning a cached response', async () => {
  const cachesImpl = browserCaches(), savedAt = String(Date.now() - 600000)
  await createHoloCache({ cachesImpl, cacheName: HOLO_COLLECTION_CACHE }).write(url,
    new Response('{}', { headers: { 'x-pc-saved-at': savedAt } }))
  expect((await (await cachesImpl.open(HOLO_COLLECTION_CACHE)).match(url)).headers.get('x-pc-saved-at')).toBe(savedAt)
})

it('rejects explicit persistence disabled during an in-flight write and removes that write', async () => {
  const cachesImpl = browserCaches(), open = cachesImpl.open
  let enabled = true
  cachesImpl.open = async name => {
    const cache = await open(name), put = cache.put
    return { ...cache, put: async (...args) => { await put(...args); enabled = false } }
  }
  const client = createHoloCache({ cachesImpl, requirePersistence: true, canPersist: () => enabled })
  await expect(client.write(url, new Response('new'))).rejects.toThrow('holo_storage_disabled')
  expect(await (await open(HOLO_BROWSE_CACHE)).match(url)).toBeUndefined()
})

it('keeps the previous saved response when an atomic replacement fails', async () => {
  const cachesImpl = browserCaches(), open = cachesImpl.open
  await (await open(HOLO_COLLECTION_CACHE)).put(url, new Response('old'))
  cachesImpl.open = async name => ({ ...await open(name), put: async () => { throw new DOMException('Full', 'QuotaExceededError') } })
  await expect(createHoloCache({ cachesImpl, cacheName: HOLO_COLLECTION_CACHE, requirePersistence: true }).write(url, new Response('new'))).rejects.toThrow('Full')
  expect(await (await (await open(HOLO_COLLECTION_CACHE)).match(url)).text()).toBe('old')
})

it('honours the existing offline policy and degrades safely when storage is denied', async () => {
  const cachesImpl = browserCaches()
  await (await cachesImpl.open('pc-offline-policy-v1')).put('https://offline.invalid/__pc_offline_collection_policy__', new Response('off'))
  expect(await createHoloCache({ cachesImpl }).write(url, new Response('new'))).toBe(false)
  expect(await createHoloCache({ cachesImpl }).read(url)).toBeNull()
  await expect(createHoloCache({ cachesImpl, requirePersistence: true }).write(url, new Response('new'))).rejects.toThrow('holo_storage_disabled')
  const denied = { keys: vi.fn(async () => { throw new Error('denied') }) }
  expect(await createHoloCache({ cachesImpl: denied }).write(url, new Response('new'))).toBe(false)
})
