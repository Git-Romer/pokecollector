import { test, expect } from '@playwright/test'
import { collectionFixture, expectNoCardPageErrors } from './helpers/windowed-cards'

test.afterEach(({ page }) => expectNoCardPageErrors(page))

const shortcut = page => page.getByRole('link', { name: 'Not in a list — No copies assigned to a binder or Real Deck', exact: true })

test('unfiled shortcut is available before creating the first list', async ({ page }) => {
  await collectionFixture(page, {
    routePath: '/binders', readySelector: 'h1',
    extraResponses: () => ({ '/api/collection/unfiled-summary': { items: 2, copies: 5 } }),
  })
  await expect(shortcut(page)).toBeVisible()
  await expect(shortcut(page)).toContainText('5 cards')
  await shortcut(page).click()
  await expect(page).toHaveURL(/\/collection\?list_membership=unfiled$/)
  await expect(page.getByRole('button', { name: 'Remove filter: No copies assigned', exact: true })).toBeVisible()
})

test('deleting a list refreshes the count without a reload or stale-time wait', async ({ page }) => {
  let deleted = false

  await collectionFixture(page, {
    routePath: '/binders', readySelector: 'h1',
    extraResponses: () => {

      return {
        '/api/binders/': deleted ? [] : [{ id: 7, name: 'Physical binder', binder_type: 'collection', color: '#EF1515', card_count: 5 }],
        '/api/collection/unfiled-summary': deleted ? { items: 2, copies: 5 } : { items: 0, copies: 0 },
      }
    },
  })
  let summaryRequests = 0
  page.on('request', request => { if (new URL(request.url()).pathname === '/api/collection/unfiled-summary') summaryRequests += 1 })
  await page.route('**/api/binders/7', route => {
    expect(route.request().method()).toBe('DELETE')
    deleted = true
    return route.fulfill({ json: { ok: true } })
  })
  await page.getByRole('button', { name: 'Delete: Physical binder', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true }).click()
  await expect.poll(() => summaryRequests).toBeGreaterThan(0)
  await expect(shortcut(page)).toBeVisible()
  await expect(shortcut(page)).toContainText('5 cards')

})

for (const width of [390, 1440]) {
  test(`membership filters and URL reset distinguish partial allocations at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await collectionFixture(page, {
      routePath: '/collection?list_membership=unfiled',
      extraResponses: items => ({ '/api/collection/': [
        { ...items[0], quantity: 3, allocated_quantity: 0, available_quantity: 3 },
        { ...items[1], quantity: 3, allocated_quantity: 1, available_quantity: 2 },
        { ...items[2], quantity: 2, allocated_quantity: 2, available_quantity: 0 },
      ] }),
    })
    await page.getByRole('button', { name: 'Filters', exact: true }).click()
    const panel = page.getByRole('dialog', { name: 'Filters', exact: true })
    const filter = panel.getByLabel('Binder or Real Deck', { exact: true })
    const captions = page.locator('.unified-card-caption')
    await expect(filter).toBeVisible()
    await expect(captions).toHaveCount(1)
    await expect(captions.first()).toContainText('Window card 0000')
    await filter.selectOption('has_unfiled')
    await panel.getByRole('button', { name: 'Apply filters', exact: true }).click()
    await expect(page).toHaveURL(/list_membership=has_unfiled/)
    await expect(captions).toHaveCount(2)
    await expect(captions.nth(1)).toContainText('Window card 0001')
    // Filter edits intentionally replace history; a reload must restore the URL.
    await page.reload()
    await page.getByRole('button', { name: 'Filters', exact: true }).click()
    await expect(filter).toHaveValue('has_unfiled')
    await expect(captions).toHaveCount(2)
    await filter.selectOption('')
    await panel.getByRole('button', { name: 'Apply filters', exact: true }).click()
    await expect(page).not.toHaveURL(/list_membership/)
    await expect(captions).toHaveCount(3)
  })
}
