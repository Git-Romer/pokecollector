import { test, expect } from '@playwright/test'
import { build } from 'vite'
import { buildServiceWorker } from '../../scripts/build-sw.mjs'
import fs from 'node:fs/promises'
import { createServer } from 'node:http'
import { createHash } from 'node:crypto'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../../', import.meta.url))
let directory, server, origin, apiRequests = 0
const version = 'r2-11111111-1111-4111-8111-111111111111'
const card = { id: 'sv1-1_en', tcg_card_id: 'sv1-1', lang: 'en', images_large: '/official-image.png' }

test.beforeAll(async () => {
  directory = await fs.mkdtemp(path.join(os.tmpdir(), 'holo-offline-browser-'))
  const entry = path.join(directory, 'harness-entry.js')
  await fs.writeFile(entry, `export { getHoloEffectForCard } from ${JSON.stringify(path.join(root, 'src/utils/holoEffects.js'))}; export { downloadCollectionHoloEffects } from ${JSON.stringify(path.join(root, 'src/offline/collectionHoloDownload.js'))}; export { clearCollectionArtwork } from ${JSON.stringify(path.join(root, 'src/offline/collectionDownload.js'))};`)
  await build({ configFile: false, root, publicDir: false, logLevel: 'error',
    build: { outDir: directory, emptyOutDir: false, lib: { entry, name: 'HoloOfflineTest', formats: ['iife'], fileName: () => 'assets/holo-client.js' } } })
  await fs.mkdir(path.join(directory, 'holo-effects/textures'), { recursive: true })
  const bytes = await fs.readFile(path.join(root, 'public/icon-192.png'))
  await fs.writeFile(path.join(directory, 'holo-effects/textures/glitter.png'), bytes)
  const hash = createHash('sha256').update(bytes).digest('hex')
  const design = { cardId: 'sv1-1', language: 'en', finish: 'holo', foilProfile: 'reverse', version, revision: 2, baseImageSha256: hash }
  const manifest = { ...design, schemaVersion: 2, assets: Object.fromEntries(['mask', 'foilMap'].map(role => [role, { path: `/api/holo/versions/${version}/assets/${role}`, sha256: hash, bytes: bytes.length, mime: 'image/png' }])) }
  const html = '<!doctype html><html><div id="root"></div><script src="/assets/holo-client.js"></script></html>'
  await fs.writeFile(path.join(directory, 'index.html'), html)
  buildServiceWorker({ distDir: directory, swSource: path.join(root, 'src/sw/sw.js'), killSource: path.join(root, 'src/sw/sw.kill.js') })
  server = createServer(async (req, res) => {
    try {
      const url = new URL(req.url, 'http://localhost')
      if (url.pathname === '/__network_probe__') {
        res.writeHead(200, { 'content-type': 'text/plain', 'cache-control': 'no-store' }); return res.end('reachable')
      }
      if (url.pathname.startsWith('/api/')) {
        apiRequests++
        let body
        if (url.pathname.endsWith('/fingerprint')) body = { tcgCardId: 'sv1-1', language: 'en', sha256: hash }
        else if (url.pathname === '/api/holo/list') body = { schemaVersion: 1, entries: [design] }
        else if (url.pathname === '/api/holo/current') body = { cardId: 'sv1-1', language: 'en', finish: 'holo', foilProfile: 'reverse', version, revision: 2, publishedAt: '2026-01-01T00:00:00Z', manifestUrl: `/api/holo/versions/${version}/manifest` }
        else if (url.pathname.endsWith('/manifest')) body = manifest
        if (body) { res.writeHead(200, { 'content-type': 'application/json' }); return res.end(JSON.stringify(body)) }
        if (/\/assets\/(mask|foilMap)$/.test(url.pathname)) { res.writeHead(200, { 'content-type': 'image/png' }); return res.end(bytes) }
        res.writeHead(404); return res.end()
      }
      const file = url.pathname === '/' ? 'index.html' : url.pathname.slice(1)
      if (file.includes('..')) { res.writeHead(400); return res.end() }
      const body = await fs.readFile(path.join(directory, file))
      res.writeHead(200, { 'content-type': file.endsWith('.js') ? 'application/javascript' : file.endsWith('.png') ? 'image/png' : 'text/html' })
      res.end(body)
    } catch { res.writeHead(404); res.end() }
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  origin = `http://127.0.0.1:${server.address().port}`
})

test.afterAll(async () => {
  if (server) { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)) }
  if (directory) await fs.rm(directory, { recursive: true, force: true })
})

test('pinned effects survive a fresh document offline using the real service worker and CacheStorage', async ({ page, context }) => {
  await page.goto(origin)
  await page.evaluate(async () => { await navigator.serviceWorker.register('/sw.js'); await navigator.serviceWorker.ready })
  await page.reload()
  await page.waitForFunction(() => window.HoloOfflineTest && navigator.serviceWorker.controller)
  const result = await page.evaluate(async card => HoloOfflineTest.downloadCollectionHoloEffects([{ card, variant: 'Holo' }], { baseUrl: location.origin }), card)
  expect(result).toEqual({ completed: 1, total: 1, available: 1 })
  await page.evaluate(() => caches.delete('pc-holo-browse-v1'))
  // Establish that the uncached control endpoint is reachable before disconnecting.
  expect(await page.evaluate(() => fetch('/__network_probe__', { cache: 'no-store' }).then(response => response.ok))).toBe(true)
  const requestsBefore = apiRequests
  expect(requestsBefore).toBe(6)
  await context.setOffline(true)
  await page.reload()
  await page.waitForFunction(() => window.HoloOfflineTest)
  const saved = await page.evaluate(async card => {
    const effect = await HoloOfflineTest.getHoloEffectForCard(card, { enabled: true, variant: 'Holo', imageUrl: '/api/images/card/sv1-1_en/large', baseUrl: location.origin })
    if (!effect) return null
    for (const url of [effect.maskUrl, effect.foilMapUrl]) { const image = new Image(); image.src = url; await image.decode() }
    const texture = await fetch('/holo-effects/textures/glitter.png')
    // navigator.onLine is an OS/browser hint, not proof of network reachability.
    const networkBlocked = await fetch('/__network_probe__', { cache: 'no-store', signal: AbortSignal.timeout(5000) }).then(() => false, () => true)
    return { version: effect.version, textureBytes: (await texture.arrayBuffer()).byteLength, networkBlocked }
  }, card)
  expect(saved).toMatchObject({ version, networkBlocked: true })
  expect(saved.textureBytes).toBeGreaterThan(0)
  expect(apiRequests).toBe(requestsBefore)
  await page.evaluate(() => HoloOfflineTest.clearCollectionArtwork())
  await page.reload()
  await page.waitForFunction(() => window.HoloOfflineTest)
  expect(await page.evaluate(async card => HoloOfflineTest.getHoloEffectForCard(card, { enabled: true, variant: 'Holo', imageUrl: '/api/images/card/sv1-1_en/large', baseUrl: location.origin }), card)).toBeNull()
})
