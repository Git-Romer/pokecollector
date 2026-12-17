import { test, expect } from '@playwright/test'
import { collectionFixture, expectNoCardPageErrors } from './helpers/windowed-cards'

for (const width of [1100, 390]) test(`planned finishes share artwork and reveal shortages at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  await collectionFixture(page, { routePath: '/binders/1', readySelector: 'h1', extraResponses: items => ({
    '/api/binders/1/cards': {
      binder: { id: 1, name: 'Finish plan', binder_type: 'wishlist' },
      cards: [
        { ...items[0].card, binder_card_id: 101, variant: 'Normal', required_quantity: 1, owned_quantity: 1, missing_quantity: 0 },
        { ...items[0].card, binder_card_id: 102, variant: 'Reverse Holo', required_quantity: 1, owned_quantity: 0, missing_quantity: 1 },
      ], total_count: 2, owned_count: 1, missing_count: 1,
    },
  }) })
  const gallery = page.getByTestId('card-list-gallery')
  await expect(gallery.locator('[data-window-item]')).toHaveCount(1)
  for (const finish of ['Normal', 'Reverse Holo']) {
    const badge = gallery.getByLabel(`${finish} ×1`, { exact: true })
    await expect(badge).toBeVisible()
    const onArtwork = await badge.evaluate(node => {
      const image = node.closest('[data-window-item]').querySelector('img')
      const art = image.getBoundingClientRect()
      const pill = node.getBoundingClientRect()
      return pill.top >= art.top && pill.bottom <= art.bottom && pill.left >= art.left && pill.right <= art.right
    })
    expect(onArtwork).toBe(true)
  }
  await gallery.locator('[data-window-item]').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.locator('[data-finish-requirement="Normal"] dd')).toHaveText(['1', '1', '0'])
  await expect(dialog.locator('[data-finish-requirement="Reverse Holo"] dd')).toHaveText(['1', '0', '1'])
  await dialog.getByRole('button', { name: 'Reverse Holo', exact: true }).click()
  await expect(dialog.getByRole('button', { name: 'Reverse Holo', exact: true })).toHaveAttribute('aria-pressed', 'true')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expectNoCardPageErrors(page)
})


for (const width of [1100, 390]) for (const createNew of [false, true]) test(`${createNew ? 'new' : 'existing'} bulk binder selection keeps both owned finishes at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  await collectionFixture(page, {
    routePath: '/sets/window_en',
    extraResponses: items => ({ '/api/sets/window_en/checklist': {
      set: { id: 'window_en', name: 'Window set', lang: 'en' },
      cards: [{ ...items[0].card, id: 'window-0_en', variants_normal: true, variants_reverse: true }],
      total_count: 1, owned_count: 1, progress: 100,
    } }),
  })
  await page.route(url => url.pathname === '/api/binders/', route => route.fulfill({ json: [
    { id: 11, name: 'Finish binder', binder_type: 'collection' },
  ] }))
  await page.route(url => url.pathname === '/api/binders/11/cards', route => route.fulfill({ json: { cards: [] } }))
  await page.route(url => url.pathname === '/api/collection/', route => route.fulfill({ json: [
    { id: 101, card_id: 'window-0_en', variant: 'Normal', condition: 'NM', lang: 'en', available_quantity: 3 },
    { id: 102, card_id: 'window-0_en', variant: 'Reverse Holo', condition: 'NM', lang: 'en', available_quantity: 1 },
  ] }))
  const requests = []
  await page.route('**/api/sets/window_en/selection', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: { added: 2, skipped: 0, binder_id: 11 } })
  })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.locator('[data-window-item] button[aria-pressed]').first().click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  await page.getByRole('spinbutton', { name: 'Normal: Window card 0000' }).fill('2')
  await page.getByRole('spinbutton', { name: 'Reverse Holo: Window card 0000' }).fill('1')
  await page.getByRole('button', { name: 'Other destinations', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Add selection to binder', exact: true }).click()
  const dialog = page.getByRole('dialog')
  if (createNew) {
    await dialog.getByRole('button', { name: 'Create a new binder', exact: true }).click()
    await dialog.getByRole('textbox').fill('Finish binder')
    await dialog.getByRole('button', { name: /^Collection binder/ }).click()
  } else await dialog.getByRole('button', { name: /Finish binder/ }).click()
  const normal = dialog.getByRole('button', { name: /^Normal · NM · EN/ })
  const reverse = dialog.getByRole('button', { name: /^Reverse Holo · NM · EN/ })
  await normal.click()
  await reverse.click()
  await expect(normal).toHaveAttribute('aria-pressed', 'true')
  await expect(reverse).toHaveAttribute('aria-pressed', 'true')
  await dialog.getByRole('button', { name: /^Add [0-9]+ copies$/ }).click()
  await expect.poll(() => requests.length).toBe(1)
  expect(requests[0].items).toEqual([
    { card_id: 'window-0_en', collection_item_id: 101, quantity: 2 },
    { card_id: 'window-0_en', collection_item_id: 102, quantity: 1 },
  ])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expectNoCardPageErrors(page)
})

for (const width of [1100, 390]) test(`back preserves review quantities and condition at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  await collectionFixture(page, {
    routePath: '/sets/window_en',
    extraResponses: items => ({ '/api/sets/window_en/checklist': {
      set: { id: 'window_en', name: 'Window set', lang: 'en' },
      cards: [{ ...items[0].card, id: 'window-0_en', variants_normal: true, variants_reverse: true }],
      total_count: 1, owned_count: 0, progress: 0,
    } }),
  })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.locator('[data-window-item] button[aria-pressed]').first().click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  const normal = page.getByRole('spinbutton', { name: 'Normal: Window card 0000' })
  const reverse = page.getByRole('spinbutton', { name: 'Reverse Holo: Window card 0000' })
  await normal.fill('2')
  await reverse.fill('1')
  await page.getByRole('dialog').getByRole('combobox').selectOption('LP')
  for (let round = 0; round < 2; round++) {
    await page.getByRole('button', { name: 'Other destinations', exact: true }).click()
    await page.getByRole('menuitem', { name: 'Add selection to binder', exact: true }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toHaveCount(1)
    await dialog.getByRole('button', { name: /^(Cancel|Back)$/ }).click()
    await expect(normal).toHaveValue('2')
    await expect(reverse).toHaveValue('1')
    await expect(page.getByRole('dialog').getByRole('combobox')).toHaveValue('LP')
  }
  await page.getByRole('button', { name: 'Other destinations', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Add selection to binder', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Back', exact: true }).click()
  // A genuine cancellation ends the draft, unlike navigation between steps.
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel', exact: true }).click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  await expect(normal).toHaveValue('1')
  await expect(reverse).toHaveValue('0')
  await expect(page.getByRole('dialog').getByRole('combobox')).toHaveValue('NM')
  expectNoCardPageErrors(page)
})

for (const width of [1100, 390]) test(`partial binder assignment caps quantities at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  await collectionFixture(page, {
    routePath: '/sets/window_en',
    extraResponses: items => ({ '/api/sets/window_en/checklist': {
      set: { id: 'window_en', name: 'Window set', lang: 'en' },
      cards: [{ ...items[0].card, id: 'window-0_en', variants_normal: true, variants_reverse: true }],
      total_count: 1, owned_count: 1, progress: 100,
    } }),
  })
  await page.route(url => url.pathname === '/api/binders/', route => route.fulfill({ json: [
    { id: 11, name: 'Finish binder', binder_type: 'collection' },
  ] }))
  await page.route(url => url.pathname === '/api/binders/11/cards', route => route.fulfill({ json: { cards: [] } }))
  await page.route(url => url.pathname === '/api/collection/', route => route.fulfill({ json: [
    { id: 101, card_id: 'window-0_en', variant: 'Normal', condition: 'NM', lang: 'en', available_quantity: 3 },
    { id: 102, card_id: 'window-0_en', variant: 'Reverse Holo', condition: 'NM', lang: 'en', available_quantity: 1 },
  ] }))
  const requests = []
  await page.route('**/api/sets/window_en/selection', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: { added: 2, skipped: 0, binder_id: 11 } })
  })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.locator('[data-window-item] button[aria-pressed]').first().click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  await page.getByRole('spinbutton', { name: 'Normal: Window card 0000' }).fill('4')
  await page.getByRole('spinbutton', { name: 'Reverse Holo: Window card 0000' }).fill('1')
  await page.getByRole('button', { name: 'Other destinations', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Add selection to binder', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: /Finish binder/ }).click()
  const normal = dialog.getByRole('button', { name: /^Normal · NM · EN/ })
  const reverse = dialog.getByRole('button', { name: /^Reverse Holo · NM · EN/ })
  await normal.click()
  await reverse.click()
  await expect(normal).toHaveAttribute('aria-pressed', 'true')
  await expect(reverse).toHaveAttribute('aria-pressed', 'true')
  await expect(dialog.getByRole('status')).toHaveText('Adding 4 copies · 1 still missing afterwards')
  const counts = dialog.locator('dl[aria-label="Normal: Window card 0000"]')
  await expect(counts.locator('dd')).toHaveText(['4', '0', '3', '1'])
  await dialog.getByRole('button', { name: 'Add 4 copies', exact: true }).click()
  await expect.poll(() => requests.length).toBe(1)
  expect(requests[0].items).toEqual([
    { card_id: 'window-0_en', collection_item_id: 101, quantity: 3 },
    { card_id: 'window-0_en', collection_item_id: 102, quantity: 1 },
  ])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expectNoCardPageErrors(page)
})

for (const width of [1100, 390]) test(`existing binder counts are separate from new additions at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  await collectionFixture(page, {
    routePath: '/sets/window_en',
    extraResponses: items => ({ '/api/sets/window_en/checklist': {
      set: { id: 'window_en', name: 'Window set', lang: 'en' },
      cards: [{ ...items[0].card, id: 'window-0_en', variants_normal: true, variants_reverse: true }],
      total_count: 1, owned_count: 1, progress: 100,
    } }),
  })
  await page.route(url => url.pathname === '/api/binders/', route => route.fulfill({ json: [
    { id: 11, name: 'Finish binder', binder_type: 'collection' },
  ] }))
  await page.route(url => url.pathname === '/api/binders/11/cards', route => route.fulfill({ json: { cards: [{ collection_item_id: 101, required_quantity: 1 }, { collection_item_id: 102, required_quantity: 1 }] } }))
  await page.route(url => url.pathname === '/api/collection/', route => route.fulfill({ json: [
    { id: 101, card_id: 'window-0_en', variant: 'Normal', condition: 'NM', lang: 'en', available_quantity: 3 },
    { id: 103, card_id: 'window-0_en', variant: 'Normal', condition: 'LP', lang: 'en', available_quantity: 1 },
    { id: 102, card_id: 'window-0_en', variant: 'Reverse Holo', condition: 'NM', lang: 'en', available_quantity: 1 },
  ] }))
  const requests = []
  await page.route('**/api/sets/window_en/selection', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: { added: 2, skipped: 0, binder_id: 11 } })
  })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.locator('[data-window-item] button[aria-pressed]').first().click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  await page.getByRole('spinbutton', { name: 'Normal: Window card 0000' }).fill('4')
  await page.getByRole('spinbutton', { name: 'Reverse Holo: Window card 0000' }).fill('1')
  await page.getByRole('button', { name: 'Other destinations', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Add selection to binder', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: /Finish binder/ }).click()
  const normal = dialog.getByRole('button', { name: /^Normal · LP · EN/ })
  const reverse = dialog.getByRole('button', { name: /^Reverse Holo · NM · EN/ })
  await normal.click()
  await expect(reverse).toBeDisabled()
  await expect(normal).toHaveAttribute('aria-pressed', 'true')
  await expect(reverse).toHaveAttribute('aria-pressed', 'false')
  await expect(dialog.getByRole('status')).toHaveText('Adding 1 copies · 2 still missing afterwards')
  const counts = dialog.locator('dl[aria-label="Normal: Window card 0000"]')
  await expect(counts.locator('dd')).toHaveText(['4', '1', '1', '2'])
  await dialog.getByRole('button', { name: 'Add 1 copies', exact: true }).click()
  await expect.poll(() => requests.length).toBe(1)
  expect(requests[0].items).toEqual([
    { card_id: 'window-0_en', collection_item_id: 103, quantity: 1 },
  ])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expectNoCardPageErrors(page)
})

test('add later asks for a planned finish and sends it to the API', async ({ page }) => {
  await collectionFixture(page, { routePath: '/binders/1', readySelector: 'h1', extraResponses: () => ({
    '/api/binders/1/cards': { binder: { id: 1, name: 'Finish plan', binder_type: 'wishlist' }, cards: [] },
  }) })
  const requests = []
  await page.route(url => url.pathname === '/api/binders/1/cards' && url.searchParams.has('card_id'), route => {
    requests.push(new URL(route.request().url()).searchParams.get('variant'))
    return route.fulfill({ json: {} })
  })
  await page.getByRole('button', { name: 'Add cards', exact: true }).click()
  await page.getByTestId('card-list-picker-grid').locator('[data-window-item]').first().click()
  await page.getByRole('button', { name: 'Add (1)', exact: true }).filter({ visible: true }).first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('combobox', { name: /Finish/ }).selectOption('Reverse Holo')
  await dialog.getByRole('button', { name: 'Add', exact: true }).click()
  await expect.poll(() => requests).toEqual(['Reverse Holo'])
  expectNoCardPageErrors(page)
})
test('new planned binder has no list-wide finish toggle', async ({ page }) => {
  await collectionFixture(page, { routePath: '/binders', readySelector: 'h1' })
  await page.getByRole('button', { name: 'New Card List', exact: true }).click()
  await page.getByRole('button', { name: 'Planned Binder', exact: true }).click()
  await expect(page.getByRole('combobox', { name: 'Finish requirements' })).toHaveCount(0)
  expectNoCardPageErrors(page)
})

for (const width of [1100, 390]) test(`planned binder preserves two finish requirements at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  await collectionFixture(page, {
    routePath: '/sets/window_en',
    extraResponses: items => ({ '/api/sets/window_en/checklist': {
      set: { id: 'window_en', name: 'Window set', lang: 'en' },
      cards: [{ ...items[0].card, id: 'window-0_en', variants_normal: true, variants_reverse: true }],
      total_count: 1, owned_count: 0, progress: 0,
    } }),
  })
  await page.route(url => url.pathname === '/api/binders/', route => route.fulfill({ json: [] }))
  const requests = []
  await page.route('**/api/sets/window_en/selection', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: { added: 2, skipped: 0, binder_id: 12 } })
  })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.locator('[data-window-item] button[aria-pressed]').first().click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  await page.getByRole('spinbutton', { name: 'Normal: Window card 0000' }).fill('2')
  await page.getByRole('spinbutton', { name: 'Reverse Holo: Window card 0000' }).fill('1')
  await page.getByRole('button', { name: 'Other destinations', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Add selection to binder', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Create a new binder', exact: true }).click()
  await expect(dialog.getByRole('combobox', { name: 'Finish requirements' })).toHaveCount(0)
  await expect(dialog.getByText('2 × Normal', { exact: true })).toBeVisible()
  await expect(dialog.getByText('1 × Reverse Holo', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('spinbutton')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Create binder & add cards', exact: true }).click()
  await expect.poll(() => requests.length).toBe(1)
  expect(requests[0].new_binder).toEqual({ name: 'Window set', binder_type: 'wishlist' })
  expect(requests[0].items).toEqual([
    { card_id: 'window-0_en', variant: 'Normal', quantity: 2 },
    { card_id: 'window-0_en', variant: 'Reverse Holo', quantity: 1 },
  ])
  expectNoCardPageErrors(page)
})
for (const width of [1100, 390]) test(`one reviewed Normal cannot add Reverse Holo at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  await collectionFixture(page, {
    routePath: '/sets/window_en',
    extraResponses: items => ({ '/api/sets/window_en/checklist': {
      set: { id: 'window_en', name: 'Window set', lang: 'en' },
      cards: [{ ...items[0].card, id: 'window-0_en', variants_normal: true, variants_reverse: true }],
      total_count: 1, owned_count: 1, progress: 100,
    } }),
  })
  await page.route(url => url.pathname === '/api/binders/', route => route.fulfill({ json: [
    { id: 11, name: 'Finish binder', binder_type: 'collection' },
  ] }))
  await page.route(url => url.pathname === '/api/binders/11/cards', route => route.fulfill({ json: { cards: [] } }))
  await page.route(url => url.pathname === '/api/collection/', route => route.fulfill({ json: [
    { id: 101, card_id: 'window-0_en', variant: 'Normal', condition: 'NM', lang: 'en', available_quantity: 3 },
    { id: 102, card_id: 'window-0_en', variant: 'Reverse Holo', condition: 'NM', lang: 'en', available_quantity: 1 },
  ] }))
  const requests = []
  await page.route('**/api/sets/window_en/selection', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: { added: 2, skipped: 0, binder_id: 11 } })
  })
  await page.getByRole('button', { name: 'Select cards', exact: true }).click()
  await page.locator('[data-window-item] button[aria-pressed]').first().click()
  await page.getByRole('button', { name: 'Review selected', exact: true }).click()
  await page.getByRole('spinbutton', { name: 'Normal: Window card 0000' }).fill('1')
  await page.getByRole('spinbutton', { name: 'Reverse Holo: Window card 0000' }).fill('0')
  await page.getByRole('button', { name: 'Other destinations', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Add selection to binder', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: /Finish binder/ }).click()
  const normal = dialog.getByRole('button', { name: /^Normal · NM · EN/ })
  const reverse = dialog.getByRole('button', { name: /^Reverse Holo · NM · EN/ })
  await normal.click()
  await expect(reverse).toHaveCount(0)
  await expect(normal).toHaveAttribute('aria-pressed', 'true')
  await dialog.getByRole('button', { name: /^Add [0-9]+ copies$/ }).click()
  await expect.poll(() => requests.length).toBe(1)
  expect(requests[0].items).toEqual([
    { card_id: 'window-0_en', collection_item_id: 101, quantity: 1 },
  ])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expectNoCardPageErrors(page)
})
