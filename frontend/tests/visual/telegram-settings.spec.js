import { expect, test } from '@playwright/test'

// Synthetic API fixtures: no Telegram requests or live credentials.
async function installApi(page, { role = 'admin', legacyCache = false, stored = false, hiddenStored = false, failReset = false } = {}) {
  const user = { id: 1, username: role, role, is_active: true, must_change_password: false }
  await page.addInitScript(({ user, legacyCache }) => {
    localStorage.setItem('token', 'telegram-settings-test-session')
    localStorage.setItem('user', JSON.stringify(user))
    localStorage.setItem('app_language', 'en')
    if (legacyCache) localStorage.setItem('pc.settings.cache', JSON.stringify({
      v: 1, users: {
        1: { settings: { currency: 'EUR', telegram_bot_token: 'old-cache-token', telegram_chat_id: 'old-cache-chat' } },
        2: { settings: { currency: 'GBP', telegram_bot_token: 'other-cache-token', telegram_chat_id: 'other-cache-chat' } },
      },
    }))
  }, { user, legacyCache })
  const personal = stored ? { telegram_bot_token: '555:legacy', telegram_chat_id: '-100555' } : {}
  const writes = []
  const effective = key => personal[key]
    ? { key, value: hiddenStored ? '' : personal[key], source: 'user' }
    : { key, value: '', ...(role === 'admin' ? { source: 'environment' } : {}) }
  const settings = () => ({
    language: 'en', currency: 'EUR', price_primary: 'trend', price_display: '["trend"]',
    offline_collection_enabled: 'false', ...personal,
  })
  // Match API paths only, not Vite source modules such as /src/api/client.js.
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const fulfill = json => route.fulfill({ json })
    if (path === '/api/auth/mode') return fulfill({ multi_user: true, locked: false })
    if (path === '/api/auth/me') return fulfill(user)
    if (path === '/api/settings/') return fulfill(settings())
    if (path === '/api/settings/telegram_status') return fulfill({ configured: role === 'admin' })
    if (/\/api\/settings\/telegram_(bot_token|chat_id)$/.test(path)) {
      const key = path.split('/').pop()
      if (request.method() === 'POST') {
        const body = request.postDataJSON()
        writes.push({ key, value: body.value })
        if (failReset && body.value === '') return route.fulfill({ status: 500, json: { detail: 'Synthetic save failure' } })
        personal[key] = body.value
        return fulfill({ key, value: body.value })
      }
      return fulfill(effective(key))
    }
    if (path === '/api/settings/scanner') return fulfill({ providers: [], status: 'not_configured' })
    if (path === '/api/settings/exchange-rate') return fulfill({ rate: 1 })
    if (path === '/api/settings/tcgdex-filter-languages') return fulfill({ languages: [{ code: 'en', name: 'English' }] })
    if (path === '/api/profile/') return fulfill({ is_profile_public: false, public_show_values: false })
    if (path === '/api/sync/status') return fulfill({ is_running: false, is_price_sync_running: false })
    if (path.includes('contributors') || path.includes('supporters') || path === '/api/users/' || path === '/api/sets/') return fulfill([])
    return fulfill({})
  })
  await page.goto('/settings', { waitUntil: 'domcontentloaded' })
  await page.getByRole('button', { name: 'Notifications', exact: true }).click()
  await expect(page.getByLabel('Telegram Bot Token', { exact: true })).toBeVisible()
  return writes
}

test('environment credentials stay empty and show their source without overflow', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await installApi(page)
  await expect(page.getByLabel('Telegram Bot Token', { exact: true })).toHaveValue('')
  await expect(page.getByLabel('Telegram Chat ID', { exact: true })).toHaveValue('')
  await expect(page.getByText('Set by server environment', { exact: true })).toHaveCount(2)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  expect(errors).toEqual([])
})

test('saving and clearing personal credentials restores the environment label', async ({ page }) => {
  const writes = await installApi(page)
  for (const [label, key, value] of [
    ['Telegram Bot Token', 'telegram_bot_token', '555:personal-example'],
    ['Telegram Chat ID', 'telegram_chat_id', '-100555'],
  ]) {
    const input = page.getByLabel(label, { exact: true })
    const row = input.locator('..')
    await input.fill(value)
    await row.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(row.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0)
    await expect(row.getByText('Set by server environment', { exact: true })).toHaveCount(0)
    await expect(input).toHaveValue(value)
    await expect(row.getByText('Personal setting', { exact: true })).toBeVisible()
    await row.getByRole('button', { name: 'Use server configuration', exact: true }).click()
    await expect(row.getByText('Set by server environment', { exact: true })).toBeVisible()
    await expect(input).toHaveValue('')
    expect(writes.filter(write => write.key === key).map(write => write.value)).toEqual([value, ''])
  }
})

test('legacy overrides switch independently to server configuration', async ({ page }) => {
  const writes = await installApi(page, { stored: true })
  const token = page.getByLabel('Telegram Bot Token', { exact: true })
  const chat = page.getByLabel('Telegram Chat ID', { exact: true })
  await expect(page.getByText('Personal setting', { exact: true })).toHaveCount(2)
  await token.locator('..').getByRole('button', { name: 'Use server configuration', exact: true }).click()
  await expect(token).toHaveValue('')
  await expect(chat).toHaveValue('-100555')
  await expect(page.getByText('Check that the token and chat ID belong together', { exact: false })).toBeVisible()
  expect(writes).toEqual([{ key: 'telegram_bot_token', value: '' }])
  await chat.locator('..').getByRole('button', { name: 'Use server configuration', exact: true }).click()
  await expect(page.getByText('Set by server environment', { exact: true })).toHaveCount(2)
})

test('a withheld stored credential can still switch to server configuration', async ({ page }) => {
  await installApi(page, { stored: true, hiddenStored: true })
  const row = page.getByLabel('Telegram Bot Token', { exact: true }).locator('..')
  await expect(row.getByText('Personal setting', { exact: true })).toBeVisible()
  await row.getByRole('button', { name: 'Use server configuration', exact: true }).click()
  await expect(row.getByText('Set by server environment', { exact: true })).toBeVisible()
})

test('failed source switching retains the personal configuration', async ({ page }) => {
  await installApi(page, { stored: true, failReset: true })
  const token = page.getByLabel('Telegram Bot Token', { exact: true })
  const row = token.locator('..')
  await row.getByRole('button', { name: 'Use server configuration', exact: true }).click()
  await expect(page.getByText('Failed to save', { exact: false })).toBeVisible()
  await expect(token).toHaveValue('555:legacy')
  await expect(row.getByText('Personal setting', { exact: true })).toBeVisible()
  await expect(row.getByRole('button', { name: 'Use server configuration', exact: true })).toBeEnabled()
})

test('trainer startup scrubs old credentials for every cached account', async ({ page }) => {
  await installApi(page, { role: 'trainer', legacyCache: true })
  await expect(page.getByText('Set by server environment', { exact: true })).toHaveCount(0)
  await expect.poll(() => page.evaluate(() => localStorage.getItem('pc.settings.cache'))).not.toContain('cache-token')
  const cache = await page.evaluate(() => localStorage.getItem('pc.settings.cache'))
  expect(cache).not.toContain('cache-chat')
  expect(JSON.parse(cache).users['2'].settings.currency).toBe('GBP')
})
