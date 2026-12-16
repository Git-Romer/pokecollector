import { test, expect } from '@playwright/test'
import { cardArtwork, collectionFixture, expectNoCardPageErrors } from './helpers/windowed-cards'

const proxy = '/api/images/card-override/11111111-1111-4111-8111-111111111111?v='
for (const width of [390, 1440]) {
  test(`personal artwork uses authenticated Blobs and refreshes after editing at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    let source = 'https://example.invalid/first.jpg'
    let revision = '1111111111111111'
    let currentCard
    const fetched = []
    await collectionFixture(page, {
      extraResponses: items => {
        currentCard = { ...items[0].card, images_small: null, images_large: null,
          custom_image_url: 'https://example.invalid/shared.jpg',
          custom_image_url_override: source, custom_image_proxy_url: proxy + revision }
        return { '/api/collection/': [{ ...items[0], card: currentCard }] }
      },
      artworkRoute: route => {
        expect(route.request().headers().authorization).toBe('Bearer window-fixture')
        fetched.push(route.request().url())
        return route.fulfill({ body: cardArtwork, contentType: 'image/jpeg', headers: { 'Cache-Control': 'private, no-store' } })
      },
    })
    const image = page.locator('.unified-card-frame-interactive').first().locator('img').first()
    await expect(image).toHaveAttribute('src', /^blob:/)
    await expect.poll(() => image.evaluate(img => img.naturalWidth)).toBeGreaterThan(0)
    expect(fetched.some(url => url.endsWith(proxy + revision))).toBe(true)
    await page.route('**/api/cards/window-0_en/custom-image', async route => {
      expect(route.request().headers().authorization).toBe('Bearer window-fixture')
      expect(route.request().postDataJSON()).toEqual({ custom_image_url: 'https://example.invalid/second.jpg' })
      source = 'https://example.invalid/second.jpg'
      revision = '2222222222222222'
      await route.fulfill({ json: { ...currentCard, custom_image_url_override: source, custom_image_proxy_url: proxy + revision } })
    })
    await page.locator('.unified-card-primary-action').first().focus()
    await page.keyboard.press('Enter')
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    const input = dialog.getByLabel('Custom image URL', { exact: true })
    await expect(input).toHaveValue(source)
    await input.fill('https://example.invalid/second.jpg')
    await dialog.getByRole('button', { name: 'Save image URL', exact: true }).click()
    await expect.poll(() => fetched.some(url => url.endsWith(proxy + '2222222222222222'))).toBe(true)
    await expect(input).toHaveValue(source)
    await expect(dialog.locator('img[src^="blob:"]').first()).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    expect(fetched.every(url => !url.includes('?v=1111111111111111?v=') && !url.includes('token='))).toBe(true)
    expectNoCardPageErrors(page)
  })
}

test('personal artwork renders from account storage during transport failure but not a live denial', async ({ page }) => {
  const imagePath = proxy + '1111111111111111'
  let mode = 'online'
  await collectionFixture(page, {
    extraResponses: items => {
      const item = { ...items[0], card: { ...items[0].card, images_small: null, images_large: null,
        custom_image_url_override: 'https://example.invalid/personal.jpg', custom_image_proxy_url: imagePath } }
      return { '/api/collection/': [item],
        '/api/settings/': { language: 'en', currency: 'EUR', offline_collection_enabled: 'true', offline_collection_revision: '0' },
        '/api/collection/offline-manifest': { version: 1, user_id: 1, items: [item], image_urls: [imagePath], missing_artwork_card_ids: [] } }
    },
    artworkRoute: route => {
      expect(route.request().headers().authorization).toBe('Bearer window-fixture')
      if (mode === 'offline') return route.abort('connectionfailed')
      if (mode === 'denied') return route.fulfill({ status: 404, json: { detail: 'Image not found' } })
      return route.fulfill({ body: cardArtwork, contentType: 'image/jpeg', headers: { 'Cache-Control': 'private, no-store' } })
    },
  })
  const stored = () => page.evaluate(async path => {
    const name = (await caches.keys()).find(n => n.startsWith('pc-account-artwork-v1-1-'))
    return name ? Boolean(await (await caches.open(name)).match(path)) : false
  }, imagePath)
  await expect.poll(stored).toBe(true)
  mode = 'offline'
  await page.locator('.unified-card-primary-action').first().focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog')
  const image = dialog.locator('img[src^="blob:"]').first()
  await expect(image).toBeVisible()
  await expect.poll(() => image.evaluate(img => img.naturalWidth)).toBeGreaterThan(0)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  mode = 'denied'
  await page.locator('.unified-card-primary-action').first().focus()
  await page.keyboard.press('Enter')
  await expect(dialog).toBeVisible()
  await expect.poll(stored).toBe(false)
  await expect(dialog.locator('img[src^="blob:"]')).toHaveCount(0)
  expectNoCardPageErrors(page)
})
