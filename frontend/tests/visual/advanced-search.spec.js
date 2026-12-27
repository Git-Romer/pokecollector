import { expect, test } from '@playwright/test'

const USER = {
  id: 1,
  username: 'Search Reviewer',
  role: 'admin',
  is_active: true,
  must_change_password: false,
}

const SEARCH_CARD = {
  id: 'search-card_en',
  card_id: 'search-card_en',
  name: 'Rule Text Result',
  number: '001',
  set_id: 'search-set_en',
  set_name: 'Search Set',
  set_ref: { id: 'search-set_en', name: 'Search Set', abbreviation: 'SRC' },
  rarity: 'Rare Holo',
  supertype: 'Pokemon',
  types: ['Lightning'],
  attacks: [{ name: 'Helpful Draw', effect: 'Draw 3 cards.' }],
  price_market: 20.43,
  price_trend: 16.23,
  price_avg1: 16.67,
  price_avg7: 16.52,
  price_avg30: 19.41,
  price_low: 7.5,
  price_tcg_normal_market: 9.5,
  price_tcg_reverse_market: 11.25,
  price_tcg_holo_market: 14,
  cardmarket_products: [{ product_id: 12345, variant: 'Normal' }],
  variants_normal: true,
}

const OTHER_CARD = {
  ...SEARCH_CARD,
  id: 'other-card_en',
  card_id: 'other-card_en',
  name: 'Other Collection Card',
  number: '002',
  rarity: 'Common',
  attacks: [],
}

const collectionItem = (card, id) => ({
  id,
  card_id: card.id,
  quantity: 1,
  variant: 'Normal',
  condition: 'NM',
  lang: 'en',
  added_at: '2026-09-12T12:00:00',
  card,
})

async function installApi(page, language = 'en') {
  const requests = { search: [], collection: [] }

  await page.addInitScript(({ user, language }) => {
    localStorage.setItem('token', 'advanced-search-test-token')
    localStorage.setItem('user', JSON.stringify(user))
    localStorage.setItem('app_language', language)
  }, { user: USER, language })

  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (!path.startsWith('/api/')) return route.continue()

    if (path.startsWith('/api/images/card/')) {
      return route.fulfill({ status: 404, json: { detail: 'No test artwork' } })
    }
    if (path.endsWith('/price-history')) {
      return route.fulfill({ json: [
        { date: '2026-09-01', price_market: 18, price_trend: 15, price_low: 7 },
        { date: '2026-09-14', price_market: 20.43, price_trend: 16.23, price_low: 7.5 },
      ] })
    }
    if (path === '/api/cards/search') {
      const ruleText = url.searchParams.get('rule_text')
      requests.search.push(ruleText)
      const cards = ruleText === 'draw 3 cards' ? [SEARCH_CARD] : []
      return route.fulfill({ json: { data: cards, total_count: cards.length, page: 1, page_size: 20 } })
    }
    if (path === '/api/collection/') {
      const ruleText = url.searchParams.get('rule_text')
      requests.collection.push(ruleText)
      if (ruleText === 'fail request') {
        return route.fulfill({ status: 503, json: { detail: 'Temporary search failure' } })
      }
      const items = ruleText && ruleText !== 'draw 3 cards'
        ? []
        : ruleText
          ? [collectionItem(SEARCH_CARD, 1)]
          : [collectionItem(SEARCH_CARD, 1), collectionItem(OTHER_CARD, 2)]
      return route.fulfill({ json: items })
    }

    const responses = {
      '/api/auth/mode': { multi_user: true },
      '/api/auth/me': USER,
      '/api/settings/': {
        language,
        price_primary: 'trend',
        price_display: '["trend"]',
        tcgdex_sync_languages: 'en',
        currency: 'EUR',
      },
      '/api/settings/tcgdex-filter-languages': ['en'],
      '/api/sets/': [{ id: 'search-set_en', name: 'Search Set', series: 'Review' }],
      '/api/cards/custom': [],
      '/api/cards/recognize/jobs': { jobs: [] },
      '/api/wishlist/': [],
      '/api/collection/printing-detail-tags': [],
    }
    return route.fulfill({ json: responses[path] ?? {} })
  })

  return requests
}

test('Card Search uses the shared selection header and preserves bulk actions', async ({ page }) => {
  const desktop = page.viewportSize().width >= 1024
  if (desktop) await page.setViewportSize({ width: 1512, height: 1000 })
  const requests = await installApi(page)
  const additions = []
  await page.route('**/api/collection/printing-detail-tags', route => route.fulfill({ json: [] }))
  await page.route('**/api/collection/bulk-add', async route => {
    additions.push(route.request().postDataJSON())
    await route.fulfill({ json: { added: 1, updated: 0, failed: 0, errors: [] } })
  })
  await page.goto('/search?rule_text=draw+3+cards', { waitUntil: 'domcontentloaded' })
  await expect(page.getByRole('button', { name: 'Rule Text Result', exact: true })).toBeVisible()
  const select = page.getByRole('button', { name: 'Select cards', exact: true })
  await expect(select).toBeVisible()
  expect(await select.evaluate(el => Boolean(el.closest('header')?.querySelector('h1')))).toBe(true)
  const before = await select.evaluate(el => {
    const header = el.closest('header')
    return { height: header.getBoundingClientRect().height, nextTop: header.nextElementSibling.getBoundingClientRect().top }
  })
  await select.click()
  const actions = page.getByRole('toolbar', { name: 'Select cards' })
  await expect(actions).toBeVisible()
  await expect(select).toHaveCount(0)
  const appearance = await actions.evaluate(el => {
    const header = el.closest('header'), style = getComputedStyle(header)
    return { background: style.backgroundColor, blur: style.backdropFilter, paddingTop: style.paddingTop, paddingBottom: style.paddingBottom, height: header.getBoundingClientRect().height, nextTop: header.nextElementSibling.getBoundingClientRect().top, position: getComputedStyle(el).position }
  })
  expect(appearance).toMatchObject({ background: 'rgba(0, 0, 0, 0)', blur: 'none', paddingTop: '0px', paddingBottom: '0px', position: desktop ? 'static' : 'fixed' })
  if (desktop) expect({ height: appearance.height, nextTop: appearance.nextTop }).toEqual(before)
  if (!desktop) {
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
    const card = await page.getByRole('button', { name: 'Rule Text Result', exact: true }).boundingBox()
    const bar = await actions.boundingBox()
    expect(card.y + card.height).toBeLessThanOrEqual(bar.y)
  }
  await actions.getByRole('button', { name: 'Select page', exact: true }).click()
  await expect(actions).toContainText('1 selected')
  await actions.getByRole('button', { name: 'Clear', exact: true }).click()
  await expect(actions).toContainText('0 selected')
  const searches = requests.search.length
  await actions.getByRole('button', { name: 'Select all matching (1)', exact: true }).click()
  await expect(actions).toContainText('1 selected')
  expect(requests.search.length).toBeGreaterThan(searches)
  await actions.getByRole('button', { name: 'Printing details', exact: true }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).filter({ hasText: /^Close$/ }).click()
  await actions.getByRole('button', { name: 'Cancel selection', exact: true }).click()
  await expect(select).toBeVisible()
  expect(additions).toEqual([])
  await select.click()
  await actions.getByRole('button', { name: 'Select page', exact: true }).click()
  await actions.getByRole('button', { name: 'Add to collection', exact: true }).click()
  await expect(select).toBeVisible()
  expect(additions).toEqual([{ items: [{ card_id: SEARCH_CARD.id, quantity: 1, condition: 'NM', variant: 'Normal', purchase_price: null, lang: 'en', printing_details: [] }] }])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('German Card Search selection keeps the desktop header stationary', async ({ page }) => {
  test.skip(page.viewportSize().width < 1024, 'Desktop header geometry')
  await page.setViewportSize({ width: 1512, height: 1000 })
  await installApi(page, 'de')
  await page.goto('/search?rule_text=draw+3+cards', { waitUntil: 'domcontentloaded' })
  await expect(page.getByRole('button', { name: 'Rule Text Result', exact: true })).toBeVisible()
  const select = page.getByRole('button', { name: 'Karten auswählen', exact: true })
  const before = await select.evaluate(el => {
    const header = el.closest('header')
    return { height: header.getBoundingClientRect().height, nextTop: header.nextElementSibling.getBoundingClientRect().top }
  })
  await select.click()
  const after = await page.getByRole('toolbar').evaluate(el => {
    const header = el.closest('header')
    return { height: header.getBoundingClientRect().height, nextTop: header.nextElementSibling.getBoundingClientRect().top }
  })
  expect(after).toEqual(before)
  await page.getByRole('toolbar').getByRole('button', { name: 'Auswahl abbrechen', exact: true }).click()
  await expect(select).toBeVisible()
})

test('updates Card Search filters and URL dynamically without reloading', async ({ page }) => {
  const requests = await installApi(page)
  let documentRequests = 0
  page.on('request', request => {
    if (request.resourceType() === 'document') documentRequests += 1
  })
  await page.goto('/search')

  await page.locator('#card-search-sort-by').selectOption('name')
  await expect(page).toHaveURL(/sort_by=name/)

  await page.getByRole('button', { name: 'Filters' }).click()
  await expect(page.getByRole('heading', { name: 'Normal filters' })).toBeVisible()
  const advanced = page.getByRole('button', { name: 'Advanced filters' })
  await expect(advanced).toHaveAttribute('aria-expanded', 'false')
  await expect(page.locator('#card-search-rule-text')).toHaveCount(0)

  await advanced.click()
  const ruleText = page.locator('#card-search-rule-text')
  await ruleText.pressSequentially('  draw 3 cards  ', { delay: 20 })
  await expect(ruleText).toHaveValue('  draw 3 cards  ')
  await expect(ruleText).toBeFocused()
  await expect(page).toHaveURL(/rule_text=draw(?:\+|%20)3(?:\+|%20)cards/)
  await expect(page.getByRole('button', { name: 'Rule Text Result', exact: true })).toBeVisible()
  expect(requests.search).not.toHaveLength(0)
  expect(requests.search.every(value => value === 'draw 3 cards')).toBe(true)
  await expect(page.getByRole('dialog')).toBeVisible()
  expect(documentRequests).toBe(1)

  await page.getByLabel('Rarity').selectOption('Rare Holo')
  await expect(page).toHaveURL(/rarity=Rare(?:\+|%20)Holo/)
  await expect(page.getByLabel('Rarity')).toHaveValue('Rare Holo')
})

test('restores Card Search filters from direct links and reloads without overflow', async ({ page }) => {
  const requests = await installApi(page)
  await page.goto('/search?sort_by=name&rule_text=draw+3+cards&rarity=Rare+Holo')
  await expect(page.getByRole('button', { name: 'Rule Text Result', exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: 'Rule Text Result', exact: true })).toBeVisible()
  await expect(page).toHaveURL(/rule_text=draw(?:\+|%20)3(?:\+|%20)cards/)
  await expect(page).toHaveURL(/rarity=Rare(?:\+|%20)Holo/)
  await expect(page.locator('#card-search-sort-by')).toHaveValue('name')
  expect(requests.search.filter(value => value === 'draw 3 cards').length).toBeGreaterThanOrEqual(2)
  await page.getByRole('button', { name: 'Filters' }).click()
  await expect(page.locator('#card-search-rule-text')).toHaveValue('draw 3 cards')
  await expect(page.getByLabel('Rarity')).toHaveValue('Rare Holo')
  const overflow = await page.locator('main').evaluate(main => Array.from(main.querySelectorAll('*'))
    .filter(element => {
      const rect = element.getBoundingClientRect()
      return rect.width > 0 && (rect.right > document.documentElement.clientWidth + 1 || rect.left < -1)
    })
    .slice(0, 10)
    .map(element => ({ tag: element.tagName, className: element.className, text: element.textContent?.trim().slice(0, 60) })))
  expect(overflow).toEqual([])
})

test('keeps focus in a Collection filter reached as the panel opens', async ({ page }) => {
  await installApi(page)
  await page.goto('/collection')
  await expect(page.getByRole('button', { name: 'Rule Text Result', exact: true })).toBeVisible({ timeout: 20_000 })
  // Focus the field in the task that mounts the panel, before its opening frame.
  await page.evaluate(() => {
    const observer = new MutationObserver(() => {
      const input = document.querySelector('#collection-filter-rule-text')
      if (!input) return
      observer.disconnect()
      input.focus()
    })
    observer.observe(document, { childList: true, subtree: true })
  })
  const trigger = page.getByRole('button', { name: 'Filters', exact: true })
  await trigger.click()
  const ruleText = page.locator('#collection-filter-rule-text')
  await expect(ruleText).toBeVisible()
  await page.waitForTimeout(200)
  await expect(ruleText).toBeFocused()
  // Closing still hands focus back to the button that opened the panel.
  await page.keyboard.press('Escape')
  await expect(ruleText).toHaveCount(0)
  await expect(trigger).toBeFocused()
})

test('keeps Collection filter drafts isolated and applied rule searches debounced', async ({ page }) => {
  const requests = await installApi(page)
  await page.goto('/collection')
  const result = page.getByRole('button', { name: 'Rule Text Result', exact: true })
  // Allow the cold development-server route to compile before interaction checks.
  await expect(result).toBeVisible({ timeout: 20_000 })
  const trigger = page.getByRole('button', { name: 'Filters', exact: true })
  const panel = page.getByRole('dialog', { name: 'Filters', exact: true })
  const apply = panel.getByRole('button', { name: 'Apply filters', exact: true })
  await trigger.click()
  await page.locator('#collection-filter-rarity').selectOption('Common')
  await expect(page).not.toHaveURL(/rarity=Common/)
  await apply.click()
  await expect(page).toHaveURL(/rarity=Common/)
  await expect(result).toHaveCount(0)
  await trigger.click()
  await page.locator('#collection-filter-rarity').selectOption('')
  const initialRequests = requests.collection.length
  const ruleText = page.locator('#collection-filter-rule-text')
  await ruleText.fill('   ')
  await apply.click()
  await expect(result).toBeVisible()
  await page.waitForTimeout(350)
  expect(requests.collection).toHaveLength(initialRequests)
  await expect(page).not.toHaveURL(/rule_text=/)
  await trigger.click()
  await ruleText.fill('draw 3 cards')
  await expect(ruleText).toBeFocused()
  await expect(page).not.toHaveURL(/rule_text=/)
  await apply.click()
  await expect(page).toHaveURL(/rule_text=draw(?:\+|%20)3(?:\+|%20)cards/)
  await expect.poll(() => requests.collection.at(-1)).toBe('draw 3 cards')
  await expect(result).toBeVisible()
  expect(requests.collection.filter(Boolean).every(value => value === 'draw 3 cards')).toBe(true)
  await trigger.click()
  await ruleText.fill('fail request')
  await apply.click()
  await expect(result).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('Please try again')
  await expect(page).toHaveURL(/rule_text=fail(?:\+|%20)request/)
  expect(await page.locator('main').evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
})

test('delayed dialog opening focus does not interrupt filter input', async ({ page }) => {
  await installApi(page)
  await page.goto('/collection')
  await expect(page.getByRole('button', { name: 'Rule Text Result', exact: true })).toBeVisible({ timeout: 20_000 })
  // Hold the opening frame so input can arrive before initial dialog focus.
  await page.evaluate(() => {
    const original = window.requestAnimationFrame
    window.pendingDialogFrames = []
    window.requestAnimationFrame = callback => {
      window.pendingDialogFrames.push(callback)
      return -window.pendingDialogFrames.length
    }
    window.restoreDialogFrames = () => { window.requestAnimationFrame = original }
  })
  await page.getByRole('button', { name: 'Filters', exact: true }).evaluate(button => button.click())
  await expect.poll(() => page.evaluate(() => window.pendingDialogFrames.length)).toBeGreaterThan(0)
  await page.evaluate(() => window.restoreDialogFrames())
  const ruleText = page.locator('#collection-filter-rule-text')
  await ruleText.fill('draw 3 cards')
  await expect(ruleText).toBeFocused()
  await page.evaluate(() => window.pendingDialogFrames.splice(0).forEach(callback => callback(performance.now())))
  await expect(ruleText).toBeFocused()
  await expect(ruleText).toHaveValue('draw 3 cards')
})

test('generic card dialogs reuse the complete shared price details', async ({ page }) => {
  await installApi(page)
  await page.goto('/search?rule_text=draw%203%20cards')

  const result = page.getByRole('button', { name: 'Rule Text Result', exact: true })
  await result.focus()
  await result.press('Enter')
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('tab', { name: 'Prices' }).click()

  await expect(dialog.getByText(/Cardmarket Prices/)).toBeVisible()
  await expect(dialog.getByText('1-Day Avg')).toBeVisible()
  await expect(dialog.getByText('Buy on Cardmarket')).toBeVisible()
  await expect(dialog.getByText('TCGPlayer')).toBeVisible()
  await expect(dialog.getByText('Price History')).toBeVisible()
})

// #479: exercise the real card dialog rather than an isolated number input.
test('add-card quantity can be cleared, retyped and submitted as an integer', async ({ page }) => {
  await installApi(page)
  const additions = []
  await page.route('**/api/collection/', async route => {
    if (route.request().method() !== 'POST') return route.fallback()
    additions.push(route.request().postDataJSON())
    return route.fulfill({ json: { id: 99 } })
  })
  await page.goto('/search?rule_text=draw%203%20cards', { waitUntil: 'domcontentloaded' })
  const result = page.getByRole('button', { name: 'Rule Text Result', exact: true })
  await result.focus()
  await result.press('Enter')
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('tab', { name: 'Add to collection', exact: true }).click()
  const quantity = dialog.getByRole('spinbutton').first()
  const add = dialog.getByRole('button', { name: 'Add to Collection', exact: true })
  await quantity.fill('')
  await expect(quantity).toHaveValue('')
  await expect(add).toBeDisabled()
  for (const invalid of ['0', '-1', '1.5', '1000']) {
    await quantity.fill(invalid)
    await expect(add).toBeDisabled()
  }
  await expect.poll(() => additions.length).toBe(0)
  await quantity.fill('999')
  await expect(add).toBeEnabled()
  await quantity.fill('')
  await quantity.pressSequentially('22')
  await expect(quantity).toHaveValue('22')
  await expect(add).toBeEnabled()
  await add.click()
  await expect.poll(() => additions.length).toBe(1)
  expect(additions[0]).toMatchObject({ card_id: SEARCH_CARD.id, quantity: 22, condition: 'NM', variant: 'Normal', lang: 'en' })
  expect(typeof additions[0].quantity).toBe('number')
})

for (const path of ['/dashboard', '/']) {
  test(`most valuable cards on ${path} display the per-card quote, not the holding total`, async ({ page }) => {
    await installApi(page)
    await page.route('**/api/dashboard/**', route => route.fulfill({ json: {
      total_value: 32, total_cards: 23, unique_cards: 2, recent_additions: [],
      top_cards: [{ ...SEARCH_CARD, id: 'unit-price_en', name: 'Individual price example',
        display_price: 1, total_value: 22, quantity: 22, collection_item_id: 91, variant: 'Normal' }],
    } }))
    await page.route('**/api/analytics/investment-tracker**', route => route.fulfill({ json: [] }))
    await page.goto(path, { waitUntil: 'domcontentloaded' })
    const title = path === '/dashboard'
      ? page.getByRole('heading', { name: 'Top 10 Most Valuable Cards' })
      : page.getByText('Most Valuable Cards', { exact: true })
    await expect(title).toBeVisible({ timeout: 15000 })
    const section = title.locator('xpath=ancestor::*[.//p[normalize-space()="€1.00"]][1]')
    const subtitle = section.getByText('Value per copy', { exact: true })
    await expect(subtitle).toBeVisible()
    const titleBox = await title.boundingBox()
    const subtitleBox = await subtitle.boundingBox()
    if (page.viewportSize().width >= 640) {
      expect(subtitleBox.x).toBeGreaterThanOrEqual(titleBox.x + titleBox.width)
      expect(Math.abs(subtitleBox.y - titleBox.y)).toBeLessThan(6)
    } else {
      expect(subtitleBox.y).toBeGreaterThanOrEqual(titleBox.y + titleBox.height)
    }
    await expect(section.getByText('22×', { exact: true })).toHaveCount(0)
    await expect(section.getByText('×22', { exact: true })).toBeVisible()
    await expect(section.getByText('#1', { exact: true })).toBeVisible()
    await expect(section.getByText('€1.00', { exact: true })).toBeVisible()
    await expect(section.getByText('€22.00', { exact: true })).toHaveCount(0)
  })
}
