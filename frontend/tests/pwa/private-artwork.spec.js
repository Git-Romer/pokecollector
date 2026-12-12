import { test, expect } from '@playwright/test'
import { cardArtwork, collectionFixture, expectNoCardPageErrors } from './helpers/windowed-cards'

function customItems(items) {
  const item = items[0]
  return { '/api/collection/': [{ ...item, card_id: 'custom-fixture', card: { ...item.card, id: 'custom-fixture', is_custom: true, name: 'Private fixture artwork' } }] }
}

test('official Holo artwork loads through the authenticated proxy after its loading placeholder', async ({ page }) => {
  const requests = []
  let releaseArtwork
  const pendingArtwork = new Promise(resolve => { releaseArtwork = resolve })
  try {
    await collectionFixture(page, {
      holo: true,
      extraResponses: items => ({ '/api/collection/': [items[0]] }),
      artworkRoute: async route => {
        requests.push({ url: route.request().url(), authorization: route.request().headers().authorization })
        await pendingArtwork
        if (route.request().headers().authorization !== 'Bearer window-fixture') {
          return route.fulfill({ status: 401, json: { detail: 'Not authenticated' } })
        }
        return route.fulfill({ body: cardArtwork, contentType: 'image/jpeg' })
      },
    })
    await expect.poll(() => requests.length).toBeGreaterThan(0)
    await expect(page.locator('.unified-card-skeleton').first()).toBeVisible()
    await expect(page.locator('.unified-card-image img')).toHaveCount(0)
    releaseArtwork()
    const artwork = page.locator('.unified-card-image img').first()
    await expect(artwork).toHaveAttribute('src', /^blob:/)
    await expect.poll(() => artwork.evaluate(img => img.complete && img.naturalWidth > 0)).toBe(true)
    await expect(page.locator('[data-holo-profile="swholo"]').first()).toBeAttached()
    expect(requests.every(request => request.authorization === 'Bearer window-fixture')).toBe(true)
    expect(requests.every(request => !request.url.includes('window-fixture'))).toBe(true)
    expectNoCardPageErrors(page)
  } finally {
    releaseArtwork()
  }
})

test('private custom artwork uses a bearer header and releases blob URLs on unmount', async ({ page }) => {
  const requests = []
  await page.addInitScript(() => {
    window.artworkBlobs = { created: [], revoked: [] }
    const create = URL.createObjectURL.bind(URL)
    const revoke = URL.revokeObjectURL.bind(URL)
    URL.createObjectURL = blob => {
      const url = create(blob)
      window.artworkBlobs.created.push(url)
      return url
    }
    URL.revokeObjectURL = url => { window.artworkBlobs.revoked.push(url); revoke(url) }
  })
  await collectionFixture(page, {
    extraResponses: customItems,
    artworkRoute: route => {
      requests.push({ url: route.request().url(), authorization: route.request().headers().authorization })
      if (route.request().headers().authorization !== 'Bearer window-fixture') {
        return route.fulfill({ status: 401, json: { detail: 'Not authenticated' } })
      }
      return route.fulfill({ body: cardArtwork, contentType: 'image/jpeg', headers: { 'cache-control': 'private, no-store' } })
    },
  })
  const artwork = page.locator('.unified-card-image img').first()
  await expect(artwork).toHaveAttribute('src', /^blob:/)
  await expect.poll(() => artwork.evaluate(img => img.complete && img.naturalWidth > 0)).toBe(true)
  expect(requests.length).toBeGreaterThan(0)
  expect(requests.every(request => request.authorization === 'Bearer window-fixture')).toBe(true)
  expect(requests.every(request => !request.url.includes('window-fixture'))).toBe(true)
  await page.getByRole('button', { name: /^Wishlist/ }).first().click()
  await expect.poll(() => page.evaluate(() => window.artworkBlobs.created.every(url => window.artworkBlobs.revoked.includes(url)))).toBe(true)
  expectNoCardPageErrors(page)
})

test('an unauthorized image is not retried without its authentication header', async ({ page }) => {
  const headers = []
  await collectionFixture(page, {
    extraResponses: customItems,
    artworkRoute: route => {
      headers.push(route.request().headers().authorization)
      return route.fulfill({ status: 401, json: { detail: 'Not authenticated' } })
    },
  })
  await expect(page.locator('.unified-card-image-error').first()).toBeVisible()
  expect(headers.length).toBeGreaterThan(0)
  expect(headers.every(header => header === 'Bearer window-fixture')).toBe(true)
  expectNoCardPageErrors(page)
})
