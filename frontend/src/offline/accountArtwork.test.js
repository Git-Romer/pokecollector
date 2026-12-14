// @vitest-environment node
import { afterEach, expect, it, vi } from 'vitest'
import { setCollectionCachePolicy } from './collectionDownload'
import { loadCardImage } from '../utils/authenticatedCardImage'

const origin = 'https://pc.test'
const path = '/api/images/card/private-custom/small'
const offline = () => Promise.reject(new TypeError('Network unavailable'))
const objectUrls = { createObjectURL: vi.fn(() => 'blob:saved'), revokeObjectURL: vi.fn() }
function fixture() {
  const values = new Map([['user', JSON.stringify({ id: 7 })], ['token', 'synthetic-token']])
  const storage = { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) }
  const stores = new Map()
  const cachesImpl = {
    keys: async () => [...stores.keys()], has: async name => stores.has(name), delete: async name => stores.delete(name),
    open: async name => {
      if (!stores.has(name)) {
        const data = new Map()
        const key = value => new URL(value.url || value, origin).href
        stores.set(name, {
          match: async (value, options = {}) => {
            const url = key(value)
            const found = options.ignoreSearch ? [...data.keys()].find(k => k.split('?')[0] === url.split('?')[0]) : url
            return data.get(found)?.clone()
          },
          put: async (value, response) => data.set(key(value), response.clone()),
          delete: async value => data.delete(key(value)), keys: async () => [...data.keys()].map(url => ({ url })),
        })
      }
      return stores.get(name)
    },
  }
  vi.stubGlobal('localStorage', storage)
  vi.stubGlobal('location', { origin })
  vi.stubGlobal('caches', cachesImpl)
  const options = { token: 'synthetic-token', objectUrls }
  const response = () => new Response('private pixels', { headers: { 'Content-Type': 'image/png', 'Cache-Control': 'private, no-store', Vary: 'Authorization' } })
  return { storage, cachesImpl, stores, options, response, enable: () => setCollectionCachePolicy(true, { cachesImpl, origin }) }
}
afterEach(() => vi.unstubAllGlobals())

it('saves first-view artwork when the offline policy becomes ready during the request', async () => {
  const f = fixture()
  let release
  const pending = loadCardImage(path, { ...f.options, fetchImpl: () => new Promise(resolve => { release = resolve }) })
  await f.enable()
  release(f.response()); await pending
  await expect(loadCardImage(path, { ...f.options, fetchImpl: offline })).resolves.toMatchObject({ src: 'blob:saved' })
})

it('cannot read another account artwork after switching accounts', async () => {
  const f = fixture(); await f.enable()
  await loadCardImage(path, { ...f.options, fetchImpl: async () => f.response() })
  f.storage.setItem('user', JSON.stringify({ id: 8 }))
  f.storage.setItem('token', 'other-synthetic-token')
  await f.enable()
  await expect(loadCardImage(path, { ...f.options, token: 'other-synthetic-token', fetchImpl: offline })).rejects.toThrow('Network unavailable')
  expect([...f.stores.keys()].filter(name => /^pc-account-artwork-/.test(name))).toHaveLength(0)
})

it('rejects a late image response belonging to the previous account', async () => {
  const f = fixture(); await f.enable()
  let release
  const pending = loadCardImage(path, { ...f.options, fetchImpl: () => new Promise(resolve => { release = resolve }) })
  f.storage.setItem('user', JSON.stringify({ id: 8 }))
  f.storage.setItem('token', 'other-synthetic-token')
  await f.enable()
  release(f.response())
  await expect(pending).rejects.toThrow('Artwork account changed')
  expect([...f.stores.keys()].some(name => /^pc-account-artwork-/.test(name))).toBe(false)
})

it('disabling offline storage removes artwork and cannot be undone by an in-flight response', async () => {
  const f = fixture(); await f.enable()
  let release
  const pending = loadCardImage(path, { ...f.options, fetchImpl: () => new Promise(resolve => { release = resolve }) })
  await setCollectionCachePolicy(false, { cachesImpl: f.cachesImpl, origin })
  release(f.response()); await pending
  await expect(loadCardImage(path, { ...f.options, fetchImpl: offline })).rejects.toThrow('Network unavailable')
  expect([...f.stores.keys()].some(name => /^pc-account-artwork-/.test(name))).toBe(false)
})

it('does not resurrect cached artwork after an online authorization denial', async () => {
  const f = fixture(); await f.enable()
  await loadCardImage(path, { ...f.options, fetchImpl: async () => f.response() })
  await expect(loadCardImage(path, { ...f.options, fetchImpl: async () => new Response('', { status: 403 }) })).rejects.toThrow('Artwork unavailable')
  await expect(loadCardImage(path, { ...f.options, fetchImpl: offline })).rejects.toThrow('Network unavailable')
})

it('renders small cards offline from their downloaded large originals', async () => {
  const f = fixture(); await f.enable()
  await loadCardImage(path.replace('/small', '/large'), { ...f.options, fetchImpl: async () => f.response() })
  const result = await loadCardImage(path, { ...f.options, fetchImpl: offline })
  expect(result.src).toBe('blob:saved')
})

it('uses the saved small artwork when the large version was never downloaded', async () => {
  const f = fixture(); await f.enable()
  await loadCardImage(path, { ...f.options, fetchImpl: async () => f.response() })
  const result = await loadCardImage(path.replace('/small', '/large'), { ...f.options, fetchImpl: offline })
  expect(result.src).toBe('blob:saved')
})

it('keeps authenticated private artwork available offline only in account storage', async () => {
  const f = fixture()
  await f.enable()
  await loadCardImage(path, { ...f.options, fetchImpl: async () => f.response() })
  const saved = await loadCardImage(path, { ...f.options, fetchImpl: offline })
  expect(saved.src).toBe('blob:saved')
  expect([...f.stores.keys()].filter(name => /^pc-account-artwork-/.test(name))).toHaveLength(1)
  expect(await (await f.cachesImpl.open('pc-images-v1')).match(path)).toBeUndefined()
  expect(await (await f.cachesImpl.open('pc-collection-originals-v1')).match(path)).toBeUndefined()
})
