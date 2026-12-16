import { expect, test } from '@playwright/test'
const pixel = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64')
async function setup(page, fail) {
  const user = { id: 1, username: 'admin', role: 'admin', is_active: true, must_change_password: false }
  await page.addInitScript(user => {
    localStorage.setItem('token', 'synthetic-underlay-token')
    localStorage.setItem('user', JSON.stringify(user))
  }, user)
  const requests = []
  let release
  const held = new Promise(resolve => { release = resolve })
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const path = new URL(route.request().url()).pathname
    if (path.includes('/images/card/')) {
      requests.push({ path, authorization: route.request().headers().authorization })
      if (path.endsWith('/large')) {
        await held
        return fail ? route.fulfill({ status: 403, json: { detail: 'denied' } }) : route.fulfill({ contentType: 'image/png', body: pixel })
      }
      return route.fulfill({ contentType: 'image/png', body: pixel })
    }
    if (path === '/api/auth/mode') return route.fulfill({ json: { multi_user: true, locked: false } })
    if (path === '/api/auth/me') return route.fulfill({ json: user })
    return route.fulfill({ json: { language: 'en', offline_collection_enabled: 'false' } })
  })
  await page.goto('/tests/visual/fixtures/artwork-underlay.html', { waitUntil: 'domcontentloaded' })
  return { requests, release }
}

test('authenticated thumbnail decodes while full artwork waits then crossfades', async ({ page }) => {
  const state = await setup(page, false)
  try {
    const underlay = page.locator('img.unified-card-underlay')
    await expect(underlay).toBeVisible()
    await expect.poll(() => underlay.evaluate(image => image.naturalWidth)).toBeGreaterThan(0)
    expect(state.requests.every(request => request.authorization === 'Bearer synthetic-underlay-token')).toBe(true)
    state.release()
    const primary = page.getByAltText('Test card', { exact: true })
    await expect.poll(() => primary.evaluate(image => image.naturalWidth)).toBeGreaterThan(0)
    await expect(primary).toHaveCSS('opacity', '1')
  } finally { state.release() }
})

test('live full-artwork denial removes the already loaded thumbnail', async ({ page }) => {
  const state = await setup(page, true)
  try {
    await expect(page.locator('img.unified-card-underlay')).toBeVisible()
    state.release()
    await expect(page.locator('img.unified-card-underlay')).toHaveCount(0)
    await expect(page.getByAltText('Test card', { exact: true })).toHaveCount(0)
    await expect(page.getByRole('img', { name: 'Test card: Artwork unavailable', exact: true })).toBeVisible()
  } finally { state.release() }
})
