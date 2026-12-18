import { test, expect } from '@playwright/test'
import { collectionFixture, expectNoCardPageErrors } from './helpers/windowed-cards'

for (const width of [1100, 390]) for (const type of ['deck', 'physical_deck']) for (const createNew of [false, true]) {
  test(`${createNew ? 'new' : 'existing'} ${type} picker preserves finish and quantity at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    const requests = []
    let card
    const deck = { id: 1, name: 'Finish deck', binder_type: type, target_size: 60, format: 'Casual', entries: [], composition_counts: {}, missing_copy_count: 0, current_card_count: 0 }
    await collectionFixture(page, { routePath: createNew ? '/binders' : '/decks/1', readySelector: 'h1', extraResponses: items => {
      card = { ...items[0].card, variants_normal: true, variants_reverse: true }
      return { '/api/decks/1': deck, '/api/collection/': [{ ...items[0], variant: 'Reverse Holo', quantity: 3, available_quantity: 3, card }] }
    } })
    if (createNew) {
      const created = []
      await page.route(url => url.pathname === '/api/binders/', route => {
        if (route.request().method() === 'POST') {
          created.push(route.request().postDataJSON())
          return route.fulfill({ json: deck })
        }
        return route.fulfill({ json: created.length ? [deck] : [] })
      })
      await page.getByRole('button', { name: 'New Card List', exact: true }).click()
      await page.getByPlaceholder('Card List name').fill('Finish deck')
      await page.getByRole('button', { name: type === 'deck' ? 'Planned Deck' : 'Real Deck', exact: true }).click()
      await page.getByRole('button', { name: 'Save', exact: true }).click()
      await expect.poll(() => created.length).toBe(1)
      expect(created[0].binder_type).toBe(type)
      await page.goto('/decks/1')
    }
    await page.route('**/api/decks/1/entries', route => {
      const payload = route.request().postDataJSON()
      requests.push(payload)
      deck.entries.push({ id: 100 + requests.length, card_id: card.id, card, variant: payload.variant, required_quantity: payload.required_quantity, owned_quantity: payload.variant === 'Reverse Holo' ? 1 : 0, available_quantity: payload.variant === 'Reverse Holo' ? 1 : 0, shortage: payload.required_quantity - (payload.variant === 'Reverse Holo' ? 1 : 0) })
      return route.fulfill({ json: deck })
    })
    await page.getByRole('button', { name: 'Add cards', exact: true }).click()
    const picker = page.getByTestId('card-list-picker-grid')
    await picker.locator('[data-window-item]').first().click()
    await page.getByRole('button', { name: 'Add (1)', exact: true }).filter({ visible: true }).first().click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('combobox', { name: /Finish/ })).toBeVisible()
    await dialog.getByRole('combobox', { name: /Finish/ }).selectOption('Reverse Holo')
    await dialog.getByRole('spinbutton').fill('2')
    await dialog.getByRole('button', { name: 'Add', exact: true }).click()
    await expect.poll(() => requests.length).toBe(1)
    expect(requests[0]).toEqual({ card_id: card.id, required_quantity: 2, variant: 'Reverse Holo' })
    {
      // A second finish must remain selectable without duplicating artwork.
      await picker.locator('[data-window-item]').first().click()
      await page.getByRole('button', { name: 'Add (1)', exact: true }).filter({ visible: true }).first().click()
      await dialog.getByRole('combobox', { name: /Finish/ }).selectOption('Normal')
      await dialog.getByRole('spinbutton').fill('1')
      await dialog.getByRole('button', { name: 'Add', exact: true }).click()
      await expect.poll(() => requests.length).toBe(2)
      expect(requests[1].variant).toBe('Normal')
      const gallery = page.getByTestId('card-list-gallery')
      await expect(gallery.locator('[data-window-item]')).toHaveCount(1)
      await expect(gallery.getByLabel('Reverse Holo ×2', { exact: true })).toBeVisible()
      await expect(gallery.getByLabel('Normal ×1', { exact: true })).toBeVisible()
      await gallery.locator('[data-window-item]').click()
      await expect(dialog.locator('[data-finish-requirement="Reverse Holo"] dd')).toHaveText(['2', '1', '1'])
      await expect(dialog.locator('[data-finish-requirement="Normal"] dd')).toHaveText(['1', '0', '1'])
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    expectNoCardPageErrors(page)
  })
}
