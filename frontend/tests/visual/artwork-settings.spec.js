import { expect, test } from '@playwright/test'

async function installApi(page) {
  const user = { id: 1, username: 'admin', role: 'admin', is_active: true, must_change_password: false }
  await page.addInitScript(user => {
    localStorage.setItem('token', 'synthetic-artwork-test')
    localStorage.setItem('user', JSON.stringify(user))
    localStorage.setItem('app_language', 'en')
  }, user)
  const state = { run: null, imagelessCards: 100, polls: 0 }
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const path = new URL(route.request().url()).pathname
    const fulfill = json => route.fulfill({ json })
    if (path === '/api/auth/mode') return fulfill({ multi_user: true, locked: false })
    if (path === '/api/auth/me') return fulfill(user)
    if (path === '/api/settings/') return fulfill({ language: 'en', currency: 'EUR', offline_collection_enabled: 'false' })
    if (path === '/api/sync/artwork-status') {
      state.polls++
      return fulfill({
      imagelessCards: state.imagelessCards, imagelessSets: 5, pendingSets: 0, dueSets: 5,
      lastSweepAt: null, running: false, run: state.run,
    })
    }
    if (path === '/api/sync/artwork-recheck') return fulfill({ started: true, status: 'queued', runId: 'my-run' })
    if (path === '/api/sync/status') return fulfill({ is_running: false, is_price_sync_running: false })
    if (path === '/api/settings/scanner') return fulfill({ providers: [], status: 'not_configured' })
    if (path === '/api/settings/tcgdex-filter-languages') return fulfill({ languages: [{ code: 'en', name: 'English' }] })
    if (path.includes('contributors') || path.includes('supporters') || path === '/api/users/' || path === '/api/sets/') return fulfill([])
    return fulfill({})
  })
  await page.goto('/settings', { waitUntil: 'domcontentloaded' })
  await page.getByRole('button', { name: 'Data', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Refresh missing artwork', exact: true })).toBeVisible()
  await page.clock.install()
  await page.getByRole('button', { name: 'Refresh missing artwork', exact: true }).click()
  return state
}

test('idle status polls cannot fabricate a successful manual check', async ({ page }) => {
  const state = await installApi(page)
  // More than the old four-idle-poll fallback. The backend has not confirmed
  // this run, so the UI must not claim that no new artwork was published.
  for (let poll = 0; poll < 6; poll++) {
    const previous = state.polls
    await page.clock.runFor(2600)
    await expect.poll(() => state.polls).toBeGreaterThan(previous)
  }
  await expect(page.getByText('No new artwork was published since the last check.', { exact: true })).toHaveCount(0)
  await expect(page.getByText('Check finished.', { exact: true })).toHaveCount(0)
})

test('reports partial failure without inventing full success', async ({ page }) => {
  const state = await installApi(page)
  state.run = { id: 'my-run', state: 'partial', stats: { cards_updated: 2, sets_failed: 1, sets_checked: 3 } }
  await page.clock.runFor(2600)
  await expect(page.getByText('Some sets could not be checked. They remain due for a later attempt.', { exact: true })).toBeVisible()
  await expect(page.getByText('2 cards gained artwork.', { exact: false })).toBeVisible()
})

test('lost run identity reports uncertainty instead of success', async ({ page }) => {
  const state = await installApi(page)
  state.run = { id: 'different-run', state: 'completed', stats: { cards_updated: 99 } }
  for (let poll = 0; poll < 13; poll++) {
    await page.clock.runFor(2600)
    // Let each async API response reach React before advancing another tick.
    await expect.poll(() => state.polls).toBeGreaterThan(0)
  }
  await expect(page.getByText("The artwork check's result could not be confirmed. Refresh the status before trying again.", { exact: true })).toBeVisible()
  await expect(page.getByText('99 cards gained artwork.', { exact: false })).toHaveCount(0)
})

test('uses matching run counts rather than unrelated catalogue changes', async ({ page }) => {
  const state = await installApi(page)
  state.imagelessCards = 20
  state.run = { id: 'my-run', state: 'completed', stats: { cards_updated: 3, sets_failed: 0, sets_checked: 2 } }
  await page.clock.runFor(2600)
  await expect(page.getByText('3 cards gained artwork.', { exact: false })).toBeVisible()
  await expect(page.getByText('80 cards gained artwork.', { exact: false })).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})
