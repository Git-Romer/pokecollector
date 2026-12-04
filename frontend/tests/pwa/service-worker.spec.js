import { copyFileSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

const dist = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'dist')
function publishUpdate(marker) {
  const path = resolve(dist, 'sw.js')
  const source = readFileSync(path, 'utf8')
  const buildId = createHash('sha256').update(source + marker).digest('hex').slice(0, 12)
  // Every real build changes BUILD_ID when the worker or any precached asset changes.
  if (!/^const BUILD_ID = /m.test(source)) throw new Error('Built worker has no BUILD_ID')
  writeFileSync(path, source.replace(/const BUILD_ID = [^\n]+/, `const BUILD_ID = "${buildId}"`) + `\n// ${marker}\n`)
}
// The harness serves the real dist/ directory, so tests that swap dist/sw.js restore it afterwards.
test.afterEach(() => {
  copyFileSync(resolve(dist, 'sw.real.js'), resolve(dist, 'sw.js'))
})

async function waitForRegistration(page) {
  await expect.poll(() => page.evaluate(async () => Boolean(await navigator.serviceWorker.getRegistration())), { timeout: 15000 }).toBe(true)
  await page.evaluate(() => navigator.serviceWorker.ready)
}

// Resolves once no registration and no pc-* cache exists at the same time. The wait is a poll
// because the kill worker and the page-side reset finish their cleanup asynchronously.
async function waitForCleanState(page) {
  await expect.poll(() => page.evaluate(async () => {
    const registrations = await navigator.serviceWorker.getRegistrations()
    const names = (await caches.keys()).filter(name => name.startsWith('pc-'))
    return registrations.length === 0 && names.length === 0
  }), { timeout: 15000, intervals: [50] }).toBe(true)
}

// First load registers; after a reload the worker controls the page.
async function loadControlled(page) {
  // Registration is intentionally deferred until idle. An existing registration
  // alone does not mean this document has attached its update listeners yet.
  await page.addInitScript(() => {
    const register = navigator.serviceWorker.register.bind(navigator.serviceWorker)
    navigator.serviceWorker.register = (...args) => register(...args).then(registration => {
      window.__pcRegistrationReady = true
      return registration
    })
  })
  await page.goto('/')
  await expect(page.getByText('Hello,')).toBeVisible()
  await waitForRegistration(page)
  await page.reload()
  await page.waitForFunction(() => Boolean(navigator.serviceWorker.controller))
  await expect(page.getByText('Hello,')).toBeVisible()
  await page.waitForFunction(() => window.__pcRegistrationReady === true)
}

test('registers on first load, controls after reload and precaches every asset but no HTML', async ({ page }) => {
  await loadControlled(page)

  const cached = await page.evaluate(async () => {
    const names = (await caches.keys()).filter(name => name.startsWith('pc-precache-'))
    const keys = await (await caches.open(names[0])).keys()
    return { names, urls: keys.map(request => new URL(request.url).pathname) }
  })
  expect(cached.names).toHaveLength(1)
  for (const file of readdirSync(resolve(dist, 'assets')).filter(name => !name.endsWith('.map'))) {
    expect(cached.urls).toContain(`/assets/${file}`)
  }
  expect(cached.urls).not.toContain('/index.html')
  expect(cached.urls).not.toContain('/robots.txt')
  expect(cached.urls).not.toContain('/')
})

test('renders the app shell offline instead of a blank page', async ({ page, context }) => {
  await loadControlled(page)
  await page.unrouteAll({ behavior: 'ignoreErrors' })
  // With the offline queue on a cached sign-in would open Home; this test is about the bare shell.
  await page.evaluate(() => localStorage.removeItem('pc.auth.snapshot'))
  await context.setOffline(true)
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Cannot reach PokéCollector' })).toBeVisible()
  await context.setOffline(false)
})

test('page API requests are not served by the service worker', async ({ page }) => {
  const apiResponses = []
  page.on('response', response => {
    if (new URL(response.url()).pathname.startsWith('/api/')) apiResponses.push(response)
  })
  await loadControlled(page)
  expect(apiResponses.length).toBeGreaterThan(0)
  for (const response of apiResponses) expect(response.fromServiceWorker()).toBe(false)
})

test('shows the update banner and activates two consecutive workers after one reload each', async ({ page }) => {
  test.setTimeout(60000)
  await loadControlled(page)
  let reloads = 0
  page.on('framenavigated', frame => { if (frame === page.mainFrame()) reloads++ })
  for (const update of [1, 2]) {
    publishUpdate(`byte-different update ${update}`)
    await page.evaluate(async () => {
      await (await navigator.serviceWorker.getRegistration()).update()
    })
    await expect.poll(() => page.evaluate(async () => Boolean((await navigator.serviceWorker.getRegistration()).waiting)), { timeout: 15000 }).toBe(true)
    const banner = page.getByTestId('update-banner')
    await expect(banner).toBeVisible()
    await expect(banner).toContainText('A new version is available.')

    await page.evaluate(() => { window.__beforeUpdate = true })
    await banner.getByRole('button', { name: 'Update' }).click()
    await page.waitForFunction(() => window.__beforeUpdate === undefined)
    await expect(page.getByText('Hello,')).toBeVisible()
    await page.waitForFunction(() => window.__pcRegistrationReady === true)
    await expect(page.getByTestId('update-banner')).toHaveCount(0)
    const state = await page.evaluate(async () => {
      const registration = await navigator.serviceWorker.getRegistration()
      return { waiting: Boolean(registration.waiting), controlled: Boolean(navigator.serviceWorker.controller) }
    })
    expect(state).toEqual({ waiting: false, controlled: true })
    expect(reloads).toBe(update)
  }
})

test('a stale update prompt reloads after another tab already activated the worker', async ({ page, context }) => {
  test.setTimeout(60000)
  await loadControlled(page)
  const other = await context.newPage()
  await loadControlled(other)
  publishUpdate('stale-prompt multi-tab update')
  await page.evaluate(async () => (await navigator.serviceWorker.getRegistration()).update())
  // update() starts the job; installation must finish precaching before a prompt is valid.
  await expect.poll(() => page.evaluate(async () => Boolean((await navigator.serviceWorker.getRegistration()).waiting)), { timeout: 15000 }).toBe(true)
  await expect(page.getByTestId('update-banner')).toBeVisible()
  await expect(other.getByTestId('update-banner')).toBeVisible()
  await other.evaluate(() => { window.__beforeUpdate = true })
  await other.getByTestId('update-banner').getByRole('button', { name: 'Update' }).click()
  await other.waitForFunction(() => window.__beforeUpdate === undefined)
  await expect.poll(() => page.evaluate(async () => Boolean((await navigator.serviceWorker.getRegistration()).waiting))).toBe(false)
  await expect(page.getByTestId('update-banner')).toBeVisible()
  // Even a stale prompt must not discard staged scanner photos.
  await page.getByRole('button', { name: 'Card Search', exact: true }).click()
  await page.getByTitle('Scan card', { exact: true }).click()
  await page.locator('input[multiple]').setInputFiles({ name: 'guard-card.jpg', mimeType: 'image/jpeg', buffer: readFileSync(resolve(dist, 'cardback.jpg')) })
  await expect(page.getByText('1/50 photos', { exact: true })).toBeVisible()
  await page.evaluate(() => { window.__guardedUpdate = true })
  await page.getByTestId('update-banner').getByRole('button', { name: 'Update' }).click()
  await expect(page.getByTestId('update-banner')).toContainText("Finish what you're doing first.")
  expect(await page.evaluate(() => window.__guardedUpdate)).toBe(true)
  await expect(page.getByTestId('update-overlay')).toHaveCount(0)
  await expect(page.getByText('1/50 photos', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Remove', exact: true }).click()
  await expect(page.getByText('0/50 photos', { exact: true })).toBeVisible()
  let reloads = 0
  page.on('framenavigated', frame => { if (frame === page.mainFrame()) reloads++ })
  await page.evaluate(() => { window.__beforeUpdate = true })
  await page.getByTestId('update-banner').getByRole('button', { name: 'Update' }).click()
  await page.waitForFunction(() => window.__beforeUpdate === undefined)
  await expect(page.getByTitle('Scan card', { exact: true })).toBeVisible()
  await expect(page.getByTestId('update-banner')).toHaveCount(0)
  await expect(page.getByTestId('update-overlay')).toHaveCount(0)
  expect(reloads).toBe(1)
  await other.close()
})

test('shows an updating screen after Update and offers a manual reload if nothing reloads', async ({ page }) => {
  await loadControlled(page)
  publishUpdate('updating overlay')

  await page.evaluate(async () => {
    await (await navigator.serviceWorker.getRegistration()).update()
  })
  const banner = page.getByTestId('update-banner')
  await expect(banner).toBeVisible()
  // Real layout, not class names: index.css makes #root's direct children position: relative,
  // which once overrode `fixed` and put this banner at the end of the page.
  expect(await banner.evaluate(el => getComputedStyle(el).position)).toBe('fixed')
  expect(await banner.evaluate(el => el.parentElement === document.body)).toBe(true)
  const box = await banner.boundingBox()
  expect(box.y).toBe(0)
  expect(box.y + box.height).toBeLessThan(page.viewportSize().height / 2)

  // Swallow controllerchange so the page does not reload and the updating screen stays visible.
  await page.evaluate(() => {
    const add = navigator.serviceWorker.addEventListener.bind(navigator.serviceWorker)
    navigator.serviceWorker.addEventListener = (type, ...rest) => (type === 'controllerchange' ? undefined : add(type, ...rest))
  })
  await page.clock.install()
  await banner.getByRole('button', { name: 'Update' }).click()

  const overlay = page.getByTestId('update-overlay')
  await expect(overlay).toBeVisible()
  await expect(overlay).toHaveAttribute('role', 'status')
  await expect(overlay).toHaveAttribute('aria-live', 'polite')
  // Full screen: covers the viewport whatever the page's scroll height.
  expect(await overlay.evaluate(el => getComputedStyle(el).position)).toBe('fixed')
  const cover = await overlay.boundingBox()
  expect(cover).toEqual({ x: 0, y: 0, width: page.viewportSize().width, height: page.viewportSize().height })
  await expect(overlay.locator('img.pokeball-loader')).toBeVisible()
  await expect(overlay).toContainText('Updating PokéCollector…')
  await expect(overlay).toContainText("Please don't close the app. It will reload on its own.")
  await expect(page.getByTestId('update-banner')).toHaveCount(0)
  await expect(overlay.getByRole('button', { name: 'Reload now' })).toHaveCount(0)

  await page.clock.fastForward(16000)
  await expect(overlay.getByRole('button', { name: 'Reload now' })).toBeVisible()
})

test('kill switch removes the registration and pc-* caches but leaves IndexedDB alone', async ({ page }) => {
  await loadControlled(page)
  await page.evaluate(() => new Promise((resolveDb, reject) => {
    const open = indexedDB.open('pc-test-db', 1)
    open.onupgradeneeded = () => open.result.createObjectStore('keep')
    open.onsuccess = () => { open.result.close(); resolveDb() }
    open.onerror = () => reject(open.error)
  }))

  copyFileSync(resolve(dist, 'sw.kill.js'), resolve(dist, 'sw.js'))
  // The kill worker navigates its clients after clearing caches and unregistering.
  // Subscribe before update so the IndexedDB assertion runs in the new document.
  await Promise.all([
    page.waitForEvent('domcontentloaded'),
    page.evaluate(async () => {
      await (await navigator.serviceWorker.getRegistration()).update()
    }),
  ])

  await waitForCleanState(page)
  const databases = await page.evaluate(async () => (await indexedDB.databases()).map(db => db.name))
  expect(databases).toContain('pc-test-db')
})

test('/?pc_sw=off unregisters the worker and strips the parameter', async ({ page }) => {
  await loadControlled(page)
  await page.goto('/?pc_sw=off')
  await page.waitForFunction(() => !location.search.includes('pc_sw'))
  await waitForCleanState(page)
  expect(new URL(page.url()).search).toBe('')
  await page.waitForTimeout(3500)
  await waitForCleanState(page)
  await page.reload()
  await waitForRegistration(page)
})

test('waiting worker activates without application startup', async ({ page }) => {
  await page.goto('/manifest.json')
  await page.evaluate(async () => { await navigator.serviceWorker.register('/sw.js'); await navigator.serviceWorker.ready })
  await page.reload()
  await page.waitForFunction(() => Boolean(navigator.serviceWorker.controller))
  publishUpdate('isolated worker activation')
  await page.evaluate(async () => (await navigator.serviceWorker.getRegistration()).update())
  await expect.poll(() => page.evaluate(async () => Boolean((await navigator.serviceWorker.getRegistration()).waiting))).toBe(true)
  await page.evaluate(async () => (await navigator.serviceWorker.getRegistration()).waiting.postMessage({type:'SKIP_WAITING'}))
  await expect.poll(() => page.evaluate(async () => Boolean((await navigator.serviceWorker.getRegistration()).waiting)), {timeout: 10000}).toBe(false)
})
