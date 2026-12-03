import { test, expect } from '@playwright/test'
import { collectionFixture, expectNoCardPageErrors } from './helpers/windowed-cards'

async function setup(page, { lang = 'en', count = 4, holoOnly = false } = {}) {
  const requests = []
  await collectionFixture(page, {
    routePath: `/sets/window_${lang}`,
    extraResponses: items => ({ [`/api/sets/window_${lang}/checklist`]: {
      set: { id: `window_${lang}`, name: 'Window set', lang },
      cards: items.slice(0, count).map((item, index) => ({ ...item.card, id: `window-${index}_${lang}`, lang, owned: index === 0, variants_normal: !holoOnly, variants_reverse: !holoOnly, variants_holo: holoOnly })),
      total_count: count, owned_count: 1, progress: 100 / count,
    } }),
  })
  await page.route('**/api/collection/bulk-add', async route => {
    requests.push(route.request().postDataJSON())
    await route.fulfill({ json: { added: 2, updated: 0, failed: 0, errors: [] } })
  })
  return requests
}

test.afterEach(({ page }) => expectNoCardPageErrors(page))

for (const width of [1100, 390]) test(`set bulk add reviews exact quantities and finishes at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  const requests = await setup(page)
  const header = page.locator('header').filter({ has: page.getByRole('heading', { name: 'Window set', exact: true }) })
  await header.getByRole('button', { name: 'Select cards', exact: true }).click()
  const toolbar = page.getByRole('toolbar', { name: 'Select cards' })
  await expect(toolbar).toBeVisible()
  expect(await toolbar.evaluate(el => getComputedStyle(el).position)).toBe(width < 1024 ? 'fixed' : 'static')
  await page.emulateMedia({ reducedMotion: 'reduce' })
  expect(await toolbar.evaluate(el => getComputedStyle(el).animationName)).toBe('none')
  await expect(header.getByRole('button', { name: 'Add owned to binder', exact: true })).toHaveCount(0)
  const tiles = page.locator('[data-window-item] .unified-card-frame')
  await tiles.nth(1).click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  const thumbnail = dialog.getByRole('img', { name: 'Window card 0001', exact: true })
  await expect(thumbnail).toBeVisible()
  await expect(thumbnail).toHaveAttribute('src', '/api/images/card/window-1_en/small')
  await expect.poll(() => thumbnail.evaluate(img => img.complete && img.naturalWidth > 0)).toBe(true)
  const group = dialog.getByRole('group')
  expect(await group.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  await dialog.getByLabel('Normal: Window card 0001', { exact: true }).fill('2')
  await dialog.getByLabel('Reverse Holo: Window card 0001', { exact: true }).fill('1')
  await dialog.getByRole('button', { name: 'Add to collection', exact: true }).click()
  await expect.poll(() => requests.length).toBe(1)
  expect(requests[0]).toEqual({ items: [
    { card_id: 'window-1_en', quantity: 2, condition: 'NM', variant: 'Normal', purchase_price: null, lang: 'en', printing_details: [] },
    { card_id: 'window-1_en', quantity: 1, condition: 'NM', variant: 'Reverse Holo', purchase_price: null, lang: 'en', printing_details: [] },
  ] })
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Select cards', exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('selection survives filters and sorting, and cancel clears it without writing', async ({ page }) => {
  const requests = await setup(page)
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.getByRole('button', { name: 'Window card 0000', exact: true }).focus()
  await page.keyboard.press('Space')
  await expect(page.getByRole('button', { name: 'Window card 0000', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('button', { name: 'Missing (3)', exact: true }).click()
  await page.getByRole('button', { name: 'Select filtered (3)', exact: true }).click()
  await expect(page.getByRole('toolbar')).toContainText('4 selected')
  await page.getByRole('combobox', { name: 'Sort by' }).selectOption('name_desc')
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('group')).toHaveCount(4)
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page.getByRole('toolbar')).toContainText('4 selected')
  await page.getByRole('button', { name: 'Cancel selection', exact: true }).click()
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Review selected', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: 'Cancel selection', exact: true }).click()
  expect(requests).toEqual([])
})

test('review validates quantities and uses existing collection conditions', async ({ page }) => {
  await setup(page)
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.getByRole('button', { name: 'Window card 0001', exact: true }).click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  const dialog = page.getByRole('dialog')
  expect(await dialog.getByRole('combobox', { name: 'Condition' }).locator('option').allTextContents()).toEqual(['Mint', 'NM', 'LP', 'MP', 'HP'])
  const quantity = dialog.getByLabel('Normal: Window card 0001', { exact: true })
  for (const value of ['', '0', '-1', '1.5', '1000']) {
    await quantity.fill(value)
    await expect(dialog.getByRole('button', { name: 'Add to collection', exact: true })).toBeDisabled()
  }
  await quantity.fill('999')
  await expect(dialog.getByRole('button', { name: 'Add to collection', exact: true })).toBeEnabled()
})

for (const partial of [true, false]) test(`${partial ? 'partial result' : 'lost response'} cannot replay a submitted batch`, async ({ page }) => {
  await setup(page)
  let calls = 0
  let release
  const held = new Promise(resolve => { release = resolve })
  await page.route('**/api/collection/bulk-add', async route => {
    calls++
    await held
    if (partial) await route.fulfill({ json: { added: 1, updated: 0, failed: 1, errors: ['window-1_en: card unavailable'] } })
    else await route.abort('failed')
  })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.getByRole('button', { name: 'Select filtered (4)', exact: true }).click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Add to collection', exact: true }).evaluate(button => { button.click(); button.click() })
  await expect.poll(() => calls).toBe(1)
  await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  release()
  await expect(dialog.getByRole('alert')).toContainText(partial ? 'Successful entries have already been saved.' : 'Some cards may already have been added.')
  if (partial) await expect(dialog).toContainText('window-1_en: card unavailable')
  await expect(dialog.getByRole('button', { name: 'Add to collection', exact: true })).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Close', exact: true }).last().click()
  await expect(page.getByRole('button', { name: 'Select cards', exact: true })).toBeVisible()
  expect(calls).toBe(1)
})


test('bulk review preserves the set language and Holo-only availability', async ({ page }) => {
  const requests = await setup(page, { lang: 'de', holoOnly: true })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.getByRole('button', { name: 'Window card 0001', exact: true }).click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('spinbutton')).toHaveCount(1)
  await expect(dialog.getByLabel('Holo: Window card 0001', { exact: true })).toHaveValue('1')
  await dialog.getByRole('combobox', { name: 'Condition' }).selectOption('LP')
  await dialog.getByRole('button', { name: 'Add to collection', exact: true }).click()
  await expect.poll(() => requests.length).toBe(1)
  expect(requests[0].items).toEqual([{ card_id: 'window-1_de', lang: 'de', quantity: 1, variant: 'Holo', condition: 'LP', purchase_price: null, printing_details: [] }])
})

test('selection covers unmounted cards and resets when navigating to another set', async ({ page }) => {
  await setup(page, { count: 2000 })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await expect.poll(() => page.locator('[data-window-item]').count()).toBeLessThan(150)
  await page.getByRole('button', { name: 'Select filtered (2000)', exact: true }).click()
  await expect(page.getByRole('toolbar')).toContainText('2000 selected')
  await page.route('**/api/sets/other_en/checklist', route => route.fulfill({ json: {
    set: { id: 'other_en', name: 'Other set', lang: 'en' }, cards: [], total_count: 0, owned_count: 0, progress: 0,
  } }))
  await page.evaluate(() => { history.pushState({}, '', '/sets/other_en'); dispatchEvent(new PopStateEvent('popstate')) })
  await expect(page.getByRole('heading', { name: 'Other set', exact: true })).toBeVisible()
  await expect(page.getByRole('toolbar')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Select cards', exact: true })).toBeVisible()
})


test('ordinary card dialogs still work after cancelling selection', async ({ page }) => {
  const requests = await setup(page)
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.getByRole('button', { name: 'Cancel selection', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Add owned to binder', exact: true })).toBeVisible()
  // The existing hover Add layer and primary action share the artwork area.
  // Click the artwork as a user would, allowing its current top action to handle it.
  await page.locator('[data-window-item] .unified-card-frame').nth(1).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page.getByRole('dialog')).toContainText('Window card 0001')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(requests).toEqual([])
})

for (const width of [1100, 390]) test(`clicking Select uses the binder selection-mode transition at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  const requests = await setup(page)
  const checklist = await page.evaluate(() => fetch('/api/sets/window_en/checklist').then(response => response.json()))
  const card = checklist.cards[0]
  await page.route(url => url.pathname === '/api/binders/11/cards', route => route.fulfill({ json: {
    binder: { id: 11, name: 'Selection reference', binder_type: 'collection', color: '#e3000b' },
    cards: [{ ...card, binder_card_id: 101, collection_item_id: 1, quantity: 1, required_quantity: 1, owned_quantity: 1, missing_quantity: 0 }],
    available_collection_item_quantities: {},
  } }))
  const enterSelection = async (path, actions, cancelLabel) => {
    await page.goto(path)
    const select = page.getByRole('button', { name: 'Select cards', exact: true })
    await expect(select).toBeEnabled()
    expect(await select.evaluate(el => Boolean(el.closest('header')?.querySelector('h1')))).toBe(true)
    await select.evaluate(el => {
      window.__normalAddAction = el.closest('header').querySelectorAll('button')[1]
      window.__selectionTransitions = []
      document.addEventListener('transitionrun', event => {
        if (event.target === window.__normalAddAction) window.__selectionTransitions.push(event.propertyName)
      })
    })
    await select.click()
    await expect(actions).toBeVisible()
    expect(await actions.getByRole('button').first().evaluate(el => el === window.__normalAddAction)).toBe(true)
    await expect.poll(() => page.evaluate(() => window.__selectionTransitions.includes('border-top-width'))).toBe(true)
    await expect(select).toHaveCount(0)
    await expect(actions.getByRole('button')).toHaveCount(3)
    if (width < 1024) {
      const firstAction = await actions.getByRole('button').first().boundingBox()
      const cancelAction = await actions.getByRole('button', { name: cancelLabel, exact: true }).boundingBox()
      expect(cancelAction.y).toBeGreaterThan(firstAction.y)
    }
    const presentation = await actions.evaluate(el => {
      const s = getComputedStyle(el)
      return { position: s.position, border: s.border, padding: s.padding, background: s.backgroundColor,
        animation: s.animationName, headerPosition: getComputedStyle(el.closest('header')).position }
    })
    const tile = page.locator('[data-window-item] button[aria-pressed]').first()
    await expect(tile).toHaveAttribute('aria-pressed', 'false')
    await tile.click()
    await expect(tile).toHaveAttribute('aria-pressed', 'true')
    await actions.getByRole('button', { name: cancelLabel, exact: true }).click()
    await expect(actions).toHaveCount(0)
    await expect(select).toBeVisible()
    await expect(page.locator('[data-window-item] button[aria-pressed]')).toHaveCount(0)
    return presentation
  }
  const binder = await enterSelection('/binders/11', page.getByRole('region', { name: 'Selection actions' }), 'Cancel selection')
  const set = await enterSelection('/sets/window_en', page.getByRole('toolbar'), 'Cancel selection')
  expect(set).toEqual(binder)
  expect(set.animation).toBe('none')
  expect(requests).toEqual([])
})

for (const width of [1512, 390]) test(`selection controls enter horizontally while the final action stays anchored at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  const requests = await setup(page)
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.evaluate(() => {
    window.__selectionEntrance = []
    document.addEventListener('animationstart', event => {
      if (event.animationName !== 'selection-controls-enter') return
      const animation = event.target.getAnimations().find(item => item.animationName === event.animationName)
      animation.pause()
      window.__selectionEntrance.push({ element: event.target, animation })
    })
  })
  const beforeLayout = await page.locator('header').evaluate(el => ({ height: el.getBoundingClientRect().height, nextTop: el.nextElementSibling.getBoundingClientRect().top }))
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  const toolbar = page.getByRole('toolbar')
  if (width >= 1024) {
    const afterLayout = await toolbar.evaluate(el => {
      const header = el.closest('header')
      return { height: header.getBoundingClientRect().height, nextTop: header.nextElementSibling.getBoundingClientRect().top }
    })
    expect(afterLayout).toEqual(beforeLayout)
  }
  await expect.poll(() => page.evaluate(() => window.__selectionEntrance.length)).toBe(3)
  expect(await toolbar.evaluate(el => {
    const style = getComputedStyle(el.closest('header'))
    return { background: style.backgroundColor, backdropFilter: style.backdropFilter }
  })).toEqual({ background: 'rgba(0, 0, 0, 0)', backdropFilter: 'none' })
  const samples = await toolbar.evaluate(el => {
    const last = el.lastElementChild
    return [0, 0.72, 1].map(progress => {
      for (const { animation } of window.__selectionEntrance) animation.currentTime = animation.effect.getTiming().duration * progress
      return { offsets: window.__selectionEntrance.map(({ element }) => new DOMMatrix(getComputedStyle(element).transform).m41), lastX: last.getBoundingClientRect().x }
    })
  })
  expect(samples[0].offsets.every(x => x > 0)).toBe(true)
  expect(samples[1].offsets.every(x => x < 0)).toBe(true)
  expect(samples[2].offsets.every(x => Math.abs(x) < 0.01)).toBe(true)
  expect(samples.map(sample => sample.lastX)).toEqual([samples[0].lastX, samples[0].lastX, samples[0].lastX])
  await page.evaluate(() => window.__selectionEntrance.forEach(({ animation }) => animation.finish()))
  await page.locator('[data-window-item] button[aria-pressed]').first().click()
  expect(await page.evaluate(() => window.__selectionEntrance.length)).toBe(3)
  await toolbar.getByRole('button', { name: 'Cancel selection', exact: true }).click()
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  expect(await toolbar.evaluate(el => [...el.children].every(child => getComputedStyle(child).animationName === 'none'))).toBe(true)
  expect(requests).toEqual([])
})


