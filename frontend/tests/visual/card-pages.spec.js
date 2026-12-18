import { expect, test } from '@playwright/test'

const USER = {
  id: 1,
  username: 'Visual Reviewer',
  role: 'admin',
  is_active: true,
  must_change_password: false,
}

const card = (index, overrides = {}) => ({
  id: `visual-card-${index}`,
  card_id: `visual-card-${index}`,
  name: index === 2 ? 'Pikachu with a deliberately long aligned card name' : `Visual card ${index}`,
  number: String(index).padStart(3, '0'),
  set_id: 'visual-set_en',
  set_name: 'Visual Set',
  set_ref: { id: 'visual-set_en', name: 'Visual Set', abbreviation: 'VIS' },
  rarity: index % 2 ? 'Illustration Rare' : 'Rare Holo',
  supertype: 'Pokemon',
  types: ['Lightning'],
  price_market: 4 + index,
  price_trend: 4 + index,
  price_avg1: 3.8 + index,
  price_avg7: 3.6 + index,
  price_avg30: 3.4 + index,
  price_low: 3 + index,
  price_tcg_normal_market: 5 + index,
  price_tcg_reverse_market: 6 + index,
  price_tcg_holo_market: 7 + index,
  variants_normal: true,
  variants_reverse: true,
  ...overrides,
})

const collection = Array.from({ length: 8 }, (_, offset) => {
  const index = offset + 1
  const variant = index % 3 === 0 ? 'Reverse Holo' : index % 2 === 0 ? 'Holo' : 'Normal'
  return {
    id: index,
    card_id: `visual-card-${index}`,
    quantity: index % 3 + 1,
    variant,
    printing_details: index === 1
      ? [{ id: 11, name: 'Cosmos Holo', usage_count: 3 }]
      : [],
    condition: index % 2 ? 'NM' : 'Mint',
    lang: index % 4 === 0 ? 'de' : 'en',
    purchase_price: 2 + index / 2,
    added_at: `2026-07-${String(20 + index).padStart(2, '0')}T12:00:00`,
    card: card(index, index === 1 ? {
      custom_image_url: 'https://example.test/manual-card.webp',
    } : index === 2 ? {
      supertype: 'Trainer',
    } : index === 3 ? {
      supertype: 'Energy',
    } : index === 4 ? {
      set_id: 'second-set_en',
      set_name: 'Second Set',
      set_ref: { id: 'second-set_en', name: 'Second Set', abbreviation: 'SEC' },
    } : {}),
  }
})

const duplicates = collection.map(item => ({
  ...item.card,
  id: item.card_id,
  quantity: item.quantity + 1,
  total_value: (item.card.price_market || 0) * (item.quantity + 1),
}))

const deck = {
  id: 1,
  name: 'Visual Practice Deck',
  target_size: 40,
  description: 'A visual deck fixture',
  current_card_count: 24,
  remaining_to_target: 16,
  over_target_by: 0,
  missing_copy_count: 1,
  status: 'under',
  composition_counts: { Pokemon: 8, Trainer: 10, Energy: 6, Other: 0 },
  entries: [
    { id: 1, card_id: 'visual-card-1', required_quantity: 8, owned_quantity: 8, shortage: 0, card: card(1, { supertype: 'Pokemon' }) },
    { id: 2, card_id: 'visual-card-2', required_quantity: 10, owned_quantity: 9, shortage: 1, card: card(2, { supertype: 'Trainer' }) },
    { id: 3, card_id: 'visual-card-3', required_quantity: 6, owned_quantity: 6, shortage: 0, card: card(3, { supertype: 'Energy' }) },
  ],
  copy_limit_warnings: [{ name: 'Ultra Ball', quantity: 5 }],
  format: 'Casual',
  validation: {
    valid: false,
    errors: [{ code: 'deck_size', status: 'fail', severity: 'error', message: 'Deck contains 24 of 40 cards.', details: { current: 24, target: 40 } }, { code: 'basic_pokemon', status: 'pass', severity: 'error', message: 'Deck contains a Basic Pokemon.', details: { count: 1 } }],
    warnings: [{ code: 'ownership', status: 'fail', severity: 'warning', message: 'Missing 1 copies from your collection.', details: { missing: 1, cards: [{ entry_id: 2, name: 'Visual card 2', missing: 1 }] } }],
    checks: [{ code: 'deck_size', status: 'fail', severity: 'error', message: 'Deck contains 24 of 40 cards.', details: { current: 24, target: 40 } }, { code: 'basic_pokemon', status: 'pass', severity: 'error', message: 'Deck contains a Basic Pokemon.', details: { count: 1 } }, { code: 'copy_limit', status: 'fail', severity: 'error', message: 'One or more cards exceed the 4-copy limit.', details: { violations: [{ name: 'Visual card 1', quantity: 8 }] } }, { code: 'ownership', status: 'fail', severity: 'warning', message: 'Missing 1 copies from your collection.', details: { missing: 1, cards: [{ entry_id: 2, name: 'Visual card 2', missing: 1 }] } }],
  },
  analysis: {
    composition: { total_cards: 24, pokemon_count: 8, trainer_count: 10, energy_count: 6, other_count: 0, pokemon_percent: 33.333, trainer_percent: 41.667, energy_percent: 25, other_percent: 0 },
    pokemon: { stages: { Basic: 8, 'Stage 1': 0, 'Stage 2': 0, other_unknown: 0 }, types: { Lightning: 8 }, hp: { count: 8, min: 60, max: 60, average: 60, median: 60, missing_hp: 0 }, retreat: { count: 8, min: 1, max: 1, average: 1, median: 1, distribution: { 0: 0, 1: 8, 2: 0, '3+': 0 }, missing_retreat: 0 } },
    trainers: { Item: 10, Supporter: 0, Stadium: 0, Tool: 0, other_unknown: 0 },
    energy: { basic: 6, special: 0, other_unknown: 0, types: { Lightning: 6 } },
    attacks: { fixed_attack_count: 8, variable_attack_count: 1, non_damage_attack_count: 1, unknown_attack_count: 0, unparseable_attack_count: 0, fixed_damage: { count: 8, min: 30, max: 30, average: 30, median: 30 }, cost_distribution: { 0: 0, 1: 8, 2: 0, 3: 0, '4+': 0, unknown: 0 } },
    diversity: { total_cards: 24, unique_printings: 3, unique_card_names: 3 },
    effects: {
      coverage: { draw: { cards: 4, unique_sources: 1, sources: [{ card_id: 'research', name: "Professor's Research", quantity: 4 }] }, pokemon_search: { cards: 7, unique_sources: 2, sources: [{ card_id: 'ultra', name: 'Ultra Ball', quantity: 4 }, { card_id: 'nest', name: 'Nest Ball', quantity: 3 }] }, discard: { cards: 8, unique_sources: 2, sources: [{ card_id: 'ultra', name: 'Ultra Ball', quantity: 4 }, { card_id: 'research', name: "Professor's Research", quantity: 4 }] }, switching: { cards: 0, unique_sources: 0, sources: [] } },
      outs: { draw_outs: { cards: 4, unique_sources: 1, sources: [{ card_id: 'research', name: "Professor's Research", quantity: 4 }] }, pokemon_search_outs: { cards: 7, unique_sources: 2, sources: [{ card_id: 'ultra', name: 'Ultra Ball', quantity: 4 }, { card_id: 'nest', name: 'Nest Ball', quantity: 3 }] }, energy_access_outs: { cards: 0, unique_sources: 0, sources: [] }, switching_outs: { cards: 0, unique_sources: 0, sources: [] }, recovery_outs: { cards: 0, unique_sources: 0, sources: [] } },
      unclassified_cards: { cards: 13, unique_sources: 2 },
    },
  },
}

const deckSummary = { ...deck, entries: [], copy_limit_warnings: [] }
const deckSummaries = [
  deckSummary,
  { ...deckSummary, id: 2, name: 'Complete Deck', current_card_count: 40, remaining_to_target: 0, status: 'complete', composition_counts: { Pokemon: 12, Trainer: 15, Energy: 13, Other: 0 }, validation: { valid: true, errors: [], warnings: [], checks: [] } },
  { ...deckSummary, id: 3, name: 'Over Deck', current_card_count: 41, remaining_to_target: 0, over_target_by: 1, status: 'over', composition_counts: { Pokemon: 12, Trainer: 15, Energy: 14, Other: 0 } },
  { ...deckSummary, id: 4, name: 'Large Over Deck', current_card_count: 55, remaining_to_target: 0, over_target_by: 15, status: 'over', composition_counts: { Pokemon: 26, Trainer: 15, Energy: 14, Other: 0 } },
]

const plannedBinder = {
  id: 10,
  name: 'Visual Planned Binder',
  description: 'A planned collection fixture',
  color: '#eab308',
  binder_type: 'wishlist',
  card_count: 0,
  unique_card_count: 0,
  is_public: false,
  created_at: '2026-08-27T12:00:00',
  updated_at: '2026-08-27T12:00:00',
}

const cardLists = deckSummaries.map(item => ({
  id: item.id,
  name: item.name,
  description: item.description,
  color: '#8b5cf6',
  binder_type: 'deck',
  format: item.format,
  target_size: item.target_size,
  card_count: item.current_card_count,
  unique_card_count: 3,
  is_public: false,
  created_at: '2026-08-27T12:00:00',
  updated_at: '2026-08-27T12:00:00',
})).concat(plannedBinder)

const trades = [{
  id: 7,
  partner_name: 'Misty',
  trade_date: '2026-08-08',
  notes: 'Original trade note',
  outgoing_value: 9,
  incoming_value: 14,
  value_delta: 5,
  items: [
    {
      id: 71,
      trade_id: 7,
      direction: 'outgoing',
      card_id: collection[0].card_id,
      original_collection_item_id: collection[0].id,
      quantity: 1,
      value_per_card: 9,
      value_total: 9,
      card_name: collection[0].card.name,
      set_id: collection[0].card.set_id,
      card_number: collection[0].card.number,
      variant: collection[0].variant,
      condition: collection[0].condition,
      lang: collection[0].lang,
      notes: 'Outgoing note',
      card: collection[0].card,
    },
    {
      id: 72,
      trade_id: 7,
      direction: 'incoming',
      card_id: collection[1].card_id,
      created_collection_item_id: collection[1].id,
      quantity: 1,
      value_per_card: 14,
      value_total: 14,
      card_name: collection[1].card.name,
      set_id: collection[1].card.set_id,
      card_number: collection[1].card.number,
      variant: collection[1].variant,
      condition: collection[1].condition,
      lang: collection[1].lang,
      card: collection[1].card,
    },
  ],
}]

async function installApiFixtures(page) {
  const cardBackResponse = await page.request.get('/cardback.jpg')
  const cardBack = await cardBackResponse.body()
  await page.addInitScript(user => {
    localStorage.setItem('token', 'visual-test-token')
    localStorage.setItem('user', JSON.stringify(user))
    localStorage.setItem('app_language', 'en')
  }, USER)

  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url())
    const path = url.pathname

    // The Vite source path /src/api/client.js also matches the broad glob.
    // Only mock actual backend requests.
    if (!path.startsWith('/api/')) {
      await route.continue()
      return
    }

    if (path.startsWith('/api/images/card/')) {
      await route.fulfill({ status: 200, contentType: 'image/jpeg', body: cardBack })
      return
    }

    if (path.endsWith('/price-history')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([
          { date: '2026-09-01', price_market: 4, price_trend: 4, price_low: 3 },
          { date: '2026-09-14', price_market: 5, price_trend: 5, price_low: 4 },
        ]),
      })
      return
    }

    if (path === '/api/decks/1/probability') {
      const selected = url.searchParams.get('card_name')
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
        deck_size: 24,
        opening_hand_size: Number(url.searchParams.get('hand') || 7),
        subsequent_draws: Number(url.searchParams.get('draws') || 0),
        cards_seen: Number(url.searchParams.get('hand') || 7) + Number(url.searchParams.get('draws') || 0),
        prize_count: Number(url.searchParams.get('prize_count') || 6),
        basic_pokemon: { count: 8, at_least_one: 0.95, none: 0.05 },
        outs: { draw_outs: { count: 4, opening_probability: 0.75, cards_seen_probability: 0.82 }, pokemon_search_outs: { count: 7, opening_probability: 0.91, cards_seen_probability: 0.96 }, energy_access_outs: { count: 0, opening_probability: 0, cards_seen_probability: 0 }, switching_outs: { count: 0, opening_probability: 0, cards_seen_probability: 0 }, recovery_outs: { count: 0, opening_probability: 0, cards_seen_probability: 0 } },
        key_card: selected ? { name: selected, copies: 4, opening_probability: 0.75, cards_seen_probability: 0.82, prize_risk: { at_least_one: 0.7, all_copies: 0.01, expected_copies: 1 } } : null,
      }) })
      return
    }

    if (path === '/api/decks/compare') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
        decks: { left: deck, right: { ...deck, id: 2, name: 'Complete Deck', current_card_count: 40, validation: { valid: true, errors: [], warnings: [], checks: [] } } },
        cards: { changes: [{ name: 'Visual card 1', left: 8, right: 6, delta: -2, status: 'changed', printings: { left: [], right: [] } }, { name: 'Ultra Ball', left: 0, right: 2, delta: 2, status: 'added', printings: { left: [], right: [] } }] },
        composition: [{ metric: 'Pokemon', left: 8, right: 6, delta: -2 }, { metric: 'Trainer', left: 10, right: 12, delta: 2 }],
        validation: { left: deck.validation, right: { valid: true, errors: [], warnings: [], checks: [] }, changes: [{ code: 'deck_size', left: { status: 'fail' }, right: { status: 'pass' } }] },
        ownership: { left: 1, right: 0, delta: -1 },
        effects: { left: deck.analysis.effects, right: deck.analysis.effects, changes: [{ metric: 'draw', left: 4, right: 6, delta: 2 }] },
        probability: { left: { basic_pokemon: { at_least_one: 0.7 }, key_card: { copies: 2, opening_probability: 0.22 } }, right: { basic_pokemon: { at_least_one: 0.8 }, key_card: { copies: 4, opening_probability: 0.4 } } },
      }) })
      return
    }

    if (path === '/api/decks/1/duplicate') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ...deck, id: 99, name: 'Visual Practice Deck (Copy)' }) })
      return
    }

    const responses = {
      '/api/auth/mode': { multi_user: true },
      '/api/auth/me': USER,
      '/api/settings/': {
        language: 'en',
        price_primary: 'trend',
        price_display: '["trend","avg","avg1","avg7","avg30","low"]',
        tcgdex_sync_languages: 'en,de',
        currency: 'EUR',
      },
      '/api/settings/tcgdex-filter-languages': ['en', 'de'],
      '/api/profile/': { feature_enabled: false, is_profile_public: false },
      '/api/cards/custom': [],
      '/api/collection/': collection,
      '/api/collection/printing-detail-tags': [
        { id: 11, name: 'Cosmos Holo', usage_count: 3 },
        { id: 12, name: 'Expansion Stamp', usage_count: 1 },
      ],
      '/api/wishlist/': [],
      '/api/sets/': [],
      '/api/analytics/duplicates': duplicates,
      '/api/analytics/top-movers': [],
      '/api/analytics/rarity-stats': [],
      '/api/analytics/investment-tracker': [],
      '/api/analytics/trades-summary': { trade_count: 0 },
      '/api/analytics/new-sets': [],
      '/api/products/': [],
      '/api/trades/': trades,
      '/api/binders/': cardLists,
      '/api/binders/1/cards': { binder: cardLists[0], cards: [] },
      '/api/binders/10/cards': { binder: plannedBinder, cards: [], available_collection_item_quantities: {} },
      '/api/decks/': deckSummaries,
      '/api/decks/1': deck,
      '/api/decks/99': { ...deck, id: 99, name: 'Visual Practice Deck (Copy)' },
    }

    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(responses[path] ?? {}),
    })
  })
}

async function expandDeckPicker(page) {
  const expand = page.getByRole('button', { name: 'Add cards' })
  if (await expand.getAttribute('aria-expanded') !== 'true') await expand.click()
}

async function expectVisibleArtwork(page) {
  const artwork = page.locator('.unified-card-compact-artwork:visible')
  await expect(artwork.first()).toBeVisible()
  await expect.poll(async () => artwork.locator('img').evaluateAll(images => (
    images.length > 0 && images.every(image => image.complete && image.naturalWidth > 0)
  ))).toBe(true)
  await expect(artwork.locator('.unified-card-skeleton')).toHaveCount(0)
}

test.beforeEach(async ({ page }) => {
  await installApiFixtures(page)
})

async function installPricingMismatchFixtures(page) {
  const rows = collection.slice(0, 3).map((item, index) => ({
    ...item, quantity: 1, lang: 'en', variant: 'Holo',
    card: { ...item.card, name: index < 2 ? 'Raikou ex' : 'Unaffected card',
      number: ['136', '033', '012'][index], lang: 'en', dex_ids: [243],
      price_trend: 0.13, price_market: 0.13,
      cardmarket_products: [{ product_id: index < 2 ? 918849 : 123, variant: 'Holo' }],
    },
  }))
  const calls = []
  await page.route('**/api/collection/', route => route.fulfill({ json: rows }))
  await page.route('**/api/pokedex/species', route => route.fulfill({ json: [{ dex_id: 243, name: 'Raikou' }] }))
  await page.route('**/api/cards/pricing-warnings', route => {
    const ids = route.request().postDataJSON().card_ids
    calls.push(ids)
    return route.fulfill({ json: { warnings: Object.fromEntries(ids.map(id => {
      const index = rows.findIndex(item => item.card_id === id)
      const other = rows[index === 0 ? 1 : 0].card
      return [id, index >= 0 && index < 2 ? [{ code: 'shared_cardmarket_product', severity: 'possible_mismatch', product_id: 918849,
        other_cards: [{ id: other.id, name: other.name, number: other.number, rarity: other.rarity, set_id: other.set_id, lang: 'en' }],
      }] : []]
    })) } })
  })
  return { rows, calls }
}

for (const layout of ['grid', 'list', 'species']) {
  test(`pricing mismatch opens read-only Prices from ${layout} without changing the collection`, async ({ page }, testInfo) => {
    const errors = []
    const writes = []
    page.on('pageerror', error => errors.push(error.message))
    page.on('request', request => {
      if (request.method() !== 'GET' && new URL(request.url()).pathname.startsWith('/api/') && !request.url().endsWith('/pricing-warnings')) writes.push(request.method() + ' ' + request.url())
    })
    const { calls } = await installPricingMismatchFixtures(page)
    await page.goto('/collection')
    await expect(page.locator('button[data-pricing-warning]:visible')).toHaveCount(2)
    if (layout === 'list') await page.getByTitle('List view').click()
    if (layout === 'species') await page.getByRole('button', { name: 'By Pokémon', exact: true }).click()
    const badges = page.locator('button[data-pricing-warning]:visible')
    await expect(badges).toHaveCount(2)
    expect(calls).toHaveLength(1)
    expect(new Set(calls[0]).size).toBe(3)
    if (layout !== 'list') {
      const numbers = page.locator('.unified-card-caption .font-mono')
      await expect(numbers).toHaveCount(3)
      expect(await numbers.evaluateAll(nodes => nodes.map(node => ({ number: node.textContent, clipped: node.scrollWidth > node.clientWidth })))).toEqual(expect.arrayContaining([
        { number: 'VIS 136', clipped: false }, { number: 'VIS 033', clipped: false },
      ]))
    }
    await page.screenshot({ path: testInfo.outputPath(`pricing-mismatch-${layout}-cards.png`) })
    const rareBadge = page.getByRole('button', { name: 'Possible pricing mismatch: Raikou ex 136', exact: true })
    await rareBadge.focus()
    await page.keyboard.press('Enter')
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('tab', { name: 'Prices', exact: true })).toHaveAttribute('aria-selected', 'true')
    const warning = dialog.locator('[data-pricing-warning-details]')
    await expect(warning).toContainText('Possible pricing mismatch')
    await expect(warning).toContainText('918849')
    await expect(warning).toContainText('Raikou ex')
    await expect(warning).toContainText('033')
    await expect(warning).toContainText('Shared products can be legitimate')
    await expect(dialog.getByRole('link', { name: 'Holo', exact: true })).toHaveAttribute('href', 'https://www.cardmarket.com/en/Pokemon/Products?idProduct=918849')
    await expect(dialog).toContainText('0.13')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const warningBox = await warning.boundingBox()
    expect(warningBox.width).toBeGreaterThan(200)
    await page.screenshot({ path: testInfo.outputPath(`pricing-mismatch-${layout}.png`) })
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(rareBadge).toBeFocused()
    expect(calls).toHaveLength(1)
    expect(writes).toEqual([])
    expect(errors).toEqual([])
  })
}

test('pricing mismatch remains visible in the normal card details and search results', async ({ page }) => {
  const { rows } = await installPricingMismatchFixtures(page)
  await page.route('**/api/cards/search?*', route => route.fulfill({ json: { data: rows.map(item => item.card), total_count: 3, page: 1, page_size: 40 } }))
  await page.goto('/collection')
  await expect(page.locator('button[data-pricing-warning]:visible')).toHaveCount(2)
  await page.locator('.unified-card-primary-action[aria-label^="Raikou ex"]').first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('tab', { name: 'Prices', exact: true }).click()
  await expect(dialog.locator('[data-pricing-warning-details]')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.goto('/search?q=Raikou')
  await expect(page.locator('button[data-pricing-warning]:visible')).toHaveCount(2)
})


for (const surface of ['collection', 'deck', 'planned binder', 'physical binder']) {
  test(`digit-first set codes work in the ${surface} browser`, async ({ page }) => {
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    const digitCard = card(99, {
      id: '30th-001_de', name: 'Owei', number: '001', lang: 'de', set_id: '30th',
      set_ref: { id: '30th_de', tcg_set_id: '30th', name: 'Anniversary', abbreviation: '30C' },
    })
    const rows = [{ id: 99, card_id: digitCard.id, quantity: 1, available_quantity: 1, lang: 'de', variant: 'Normal', condition: 'NM', printing_details: [], card: digitCard }, collection[0]]
    await page.route('**/api/collection/', route => route.fulfill({ json: rows }))
    if (surface === 'physical binder') {
      await page.route('**/api/binders/11/cards**', route => route.fulfill({ json: {
        binder: { ...plannedBinder, id: 11, name: 'Physical Binder', binder_type: 'collection' }, cards: [],
        available_collection_item_quantities: { 99: 1, 1: 2 },
      } }))
    }
    await page.goto(surface === 'collection' ? '/collection' : surface === 'deck' ? '/decks/1' : surface === 'physical binder' ? '/binders/11' : '/binders/10')
    if (surface !== 'collection') await page.getByRole('button', { name: 'Add cards', exact: true }).click()
    const input = page.getByPlaceholder(surface === 'collection' ? /Search cards/ : 'Search your collection').first()
    const target = surface === 'collection' ? page.getByRole('button', { name: /Owei/ }) : page.getByRole('button', { name: 'Select Owei', exact: true })
    for (const query of ['30C 001', '30c 1', ' 30C   0001 ']) {
      await input.fill(query)
      await expect(target).toBeVisible()
    }
    await input.fill('30C 999')
    await expect(target).toHaveCount(0)
    await input.fill('Owei')
    await expect(target).toBeVisible()
    await input.fill('')
    await expect(target).toBeVisible()
    expect(errors).toEqual([])
  })
}


test('digit-first Card Search keeps the query through direct links and reloads', async ({ page }) => {
  const queries = []
  await page.route('**/api/cards/search?*', route => {
    const params = new URL(route.request().url()).searchParams
    const query = params.get('q') || params.get('name') || ''
    queries.push(query)
    const matches = /^30c\s+0*1$/i.test(query.trim())
    return route.fulfill({ json: { data: matches ? [card(99, { id: '30th-001_de', name: 'Owei', number: '001', set_id: '30th', set_ref: { id: '30th_de', name: 'Anniversary', abbreviation: '30C' } })] : [], total_count: matches ? 1 : 0, page: 1, page_size: 20 } })
  })
  const result = page.getByRole('button', { name: 'Owei', exact: true })
  await page.goto('/search?q=30C%20001')
  await expect(result).toBeVisible()
  expect(queries).toContain('30C 001')
  await page.reload()
  await expect(result).toBeVisible()
  expect(queries.filter(q => q === '30C 001').length).toBeGreaterThanOrEqual(2)
})

for (const binderType of ['collection', 'wishlist']) {
  test(`binder card dialog opens and updates quantities in a ${binderType} binder`, async ({ page }) => {
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    let requiredQuantity = 2
    const updates = []
    await page.route('**/api/binders/11/cards**', route => route.fulfill({ json: {
      binder: { id: 11, name: 'Dialog regression binder', binder_type: binderType, color: '#e3000b' },
      cards: [{
        ...card(1), binder_card_id: 110, collection_item_id: 1,
        card: { id: 'visual-card-1', name: 'Visual card 1', images_small: null, images_large: null },
        required_quantity: requiredQuantity, owned_quantity: 3, collection_quantity: 3,
        quantity: requiredQuantity, max_assignable_quantity: 3, available_quantity: 3 - requiredQuantity,
        missing_quantity: 0,
      }],
      available_collection_item_quantities: { 1: 3 - requiredQuantity },
    } }))
    await page.route('**/api/binders/11/entries/110', route => {
      requiredQuantity = route.request().postDataJSON().required_quantity
      updates.push(requiredQuantity)
      return route.fulfill({ json: { required_quantity: requiredQuantity } })
    })
    await page.route('**/api/binders/11/entries/110/equivalent-prints?*', route => route.fulfill({ json: { equivalents: [] } }))
    await page.goto('/binders/11')
    await page.getByTestId('card-list-gallery').getByRole('button', { name: 'Visual card 1', exact: true }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    const quantity = dialog.getByText(binderType === 'collection' ? 'Copies in this binder' : 'Any finish · Required in binder', { exact: true }).locator('..')
    await quantity.getByRole('button').first().click()
    await expect.poll(() => updates).toEqual([1])
    await expect(quantity.getByRole('button').first()).toBeDisabled()
    await quantity.getByRole('button').last().click()
    await expect.poll(() => updates).toEqual([1, 2])
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(page.getByTestId('card-list-gallery')).toBeVisible()
    await page.getByTestId('card-list-gallery').getByRole('button', { name: 'Visual card 1', exact: true }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await page.getByRole('dialog').getByRole('button', { name: 'Done', exact: true }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    expect(errors).toEqual([])
  })
}

test('binder card dialog switches between catalogue and private photos', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const photo = await (await page.request.get('/cardback.jpg')).body()
  await page.route('**/api/images/card/**', route => {
    expect(route.request().headers().authorization).toBe('Bearer visual-test-token')
    return route.fulfill({
      contentType: 'image/svg+xml',
      body: '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="96"><rect width="64" height="96" fill="blue"/></svg>',
    })
  })
  const referenceCard = card(1, {
    images_small: 'https://example.test/card-low.webp',
    images_large: 'https://example.test/card-high.webp',
  })
  await page.route('**/api/collection/1/photo', route => route.fulfill({ status: 200, contentType: 'image/jpeg', body: photo }))
  await page.route('**/api/binders/11/cards**', route => route.fulfill({ json: {
    binder: { id: 11, name: 'Photo regression binder', binder_type: 'collection', color: '#e3000b' },
    cards: [{
      ...referenceCard, binder_card_id: 110, collection_item_id: 1,
      card: { id: referenceCard.id, name: referenceCard.name, images_small: referenceCard.images_small, images_large: referenceCard.images_large },
      has_scan_photo: true, required_quantity: 1, owned_quantity: 1, collection_quantity: 1,
      quantity: 1, missing_quantity: 0, max_assignable_quantity: 1,
    }],
    available_collection_item_quantities: {},
  } }))
  await page.route('**/api/binders/11/entries/110/equivalent-prints?*', route => route.fulfill({ json: { equivalents: [] } }))
  await page.goto('/binders/11')
  await page.getByTestId('card-list-gallery').getByRole('button', { name: 'Visual card 1', exact: true }).click()
  const dialog = page.getByRole('dialog')
  const source = dialog.getByRole('group', { name: 'Choose card image' })
  await expect(source).toBeVisible()
  await expect(source.getByRole('button', { name: 'Catalogue', exact: true })).toHaveAttribute('aria-pressed', 'true')
  const artwork = dialog.getByRole('img', { name: 'Visual card 1', exact: true })
  await expect(artwork).toHaveAttribute('src', /^blob:/)
  await expect(artwork).toHaveJSProperty('naturalWidth', 64)
  await expect.poll(() => artwork.evaluate(async image => (await (await fetch(image.src)).blob()).type)).toBe('image/svg+xml')
  await source.getByRole('button', { name: 'My card', exact: true }).click()
  await expect(source.getByRole('button', { name: 'My card', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(artwork).toHaveAttribute('src', /^blob:/)
  await expect.poll(() => artwork.evaluate(async image => (await (await fetch(image.src)).blob()).type)).toBe('image/jpeg')
  await expect.poll(() => artwork.evaluate(image => image.complete && image.naturalWidth > 0)).toBe(true)
  await source.getByRole('button', { name: 'Catalogue', exact: true }).click()
  await expect(artwork).toHaveAttribute('src', /^blob:/)
  await expect(artwork).toHaveJSProperty('naturalWidth', 64)
  await expect.poll(() => artwork.evaluate(async image => (await (await fetch(image.src)).blob()).type)).toBe('image/svg+xml')
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(page.getByTestId('card-list-gallery')).toBeVisible()
  expect(errors).toEqual([])
})

test('legacy physical-deck workflow redirects to the unified Deck editor', async ({ page }) => {
  await page.goto('/decks/1/build')
  await page.waitForURL('**/decks/1')
  await expect(page.getByRole('heading', { name: 'Visual Practice Deck' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Make Real Deck' })).toBeVisible()
})

test('Real Deck uses the unified editor without a manual assignment step', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const realDeck = {
    ...deck,
    binder_type: 'physical_deck',
    missing_copy_count: 0,
    shared_missing_copy_count: 0,
    entries: deck.entries.map(entry => ({ ...entry, shortage: 0, allocated_quantity: entry.required_quantity })),
  }
  await page.route('**/api/decks/1', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(realDeck) }))
  await page.goto('/decks/1')
  // Initial development compilation is readiness, not an editor interaction.
  await expect(page.getByRole('heading', { name: realDeck.name, exact: true })).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText('Real Deck', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Make Planned Deck' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Physical deck (optional)' })).toHaveCount(0)
  await expect(page.locator('header').getByRole('button', { name: 'Add missing to wishlist' })).toHaveCount(0)
  expect(errors).toEqual([])
})

test('deck editor expands structured validation details', async ({ page }) => {
  await page.goto('/decks/1')
  await page.getByRole('button', { name: /Deck Validation/ }).click()
  await expect(page.getByText('Visual card 1: 8')).toBeVisible()
  await expect(page.getByText('Visual card 2: 1 Missing')).toBeVisible()
})

test('deck gallery uses the same progress and price captions as a Planned Binder', async ({ page }) => {
  await page.goto('/decks/1')
  await expect(page.getByLabel('Progress: 8/8')).toBeVisible()
  await expect(page.getByLabel('Progress: 8/8').locator('.lucide-check')).toBeVisible()
  await expect(page.getByLabel('Progress: 9/10')).toHaveText('9/10')
  await expect(page.getByText('€5.00', { exact: true })).toBeVisible()
})

test('deck editor dims a card when no required copy is owned', async ({ page }) => {
  const missingDeck = JSON.parse(JSON.stringify(deck))
  missingDeck.entries[1].owned_quantity = 0
  missingDeck.entries[1].shortage = missingDeck.entries[1].required_quantity
  await page.route('**/api/decks/1', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(missingDeck) }))
  await page.goto('/decks/1')
  const missingCard = page.locator('.unified-card-frame').filter({ has: page.getByRole('button', { name: /Open Pikachu with a deliberately long aligned card name/ }) })
  await expect(missingCard.locator('[data-completion-fraction]')).toHaveAttribute('data-completion-fraction', '0')
  const grayscale = missingCard.locator('.unified-card-progress-grayscale')
  await expect(grayscale).toBeVisible()
  await expect(grayscale).toHaveCSS('--card-missing-boundary', '100%')
})

test('deck editor renders quantity-weighted analytics on desktop and mobile', async ({ page }) => {
  const localizedTypesDeck = JSON.parse(JSON.stringify(deck))
  localizedTypesDeck.analysis.pokemon.types = { water: 3, Wasser: 5 }
  await page.route('**/api/decks/1', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(localizedTypesDeck) }))
  await page.goto('/decks/1')
  await page.getByRole('tab', { name: 'Analytics' }).click()
  await expect(page.getByText('Card diversity')).toBeVisible()
  await expect(page.getByRole('img', { name: 'Deck composition' })).toBeVisible()
  await expect(page.getByRole('img', { name: 'Deck composition' }).getByText('24', { exact: true })).toBeVisible()
  await expect(page.locator('.recharts-tooltip-wrapper')).toHaveCount(0)
  await page.getByRole('tab', { name: 'Pokemon' }).click()
  await expect(page.getByText('Water')).toBeVisible()
  await expect(page.locator('[data-analytics-row="Water"] [data-analytics-color="#3b82f6"]')).toBeVisible()
  await expect(page.locator('[data-analytics-row="Water"] strong')).toHaveText('8')
  await expect(page.getByText('other_unknown', { exact: true })).toHaveCount(0)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('tab', { name: 'Attacks' }).click()
  await expect(page.getByText('Fixed-damage attacks')).toBeVisible()
  await expect(page.getByText(/Shows the attacks available/)).toBeVisible()
})

test('deck analytics consistency shows non-zero effects and expandable sources', async ({ page }) => {
  await page.goto('/decks/1')
  await page.getByRole('tab', { name: 'Analytics' }).click()
  await page.getByRole('tab', { name: 'Consistency' }).click()
  await expect(page.getByText('What is shown here?')).toBeVisible()
  await expect(page.getByText('Key consistency tools')).toBeVisible()
  await expect(page.getByText(/not probabilities or a quality score/)).toBeVisible()
  await expect(page.getByText('Switching', { exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: /Pokemon Search.*7 copies.*2 different cards/ }).first().click()
  await expect(page.getByText('Ultra Ball')).toBeVisible()
})

test('deck analytics explains an empty consistency result', async ({ page }) => {
  const noEffectsDeck = JSON.parse(JSON.stringify(deck))
  noEffectsDeck.analysis.effects = { coverage: {}, outs: {}, unclassified_cards: { cards: 1, unique_sources: 1 } }
  await page.route('**/api/decks/1', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(noEffectsDeck) }))
  await page.goto('/decks/1')
  await page.getByRole('tab', { name: 'Analytics' }).click()
  await page.getByRole('tab', { name: 'Consistency' }).click()
  await expect(page.getByText(/No recognized consistency effects were found/)).toBeVisible()
})

test('deck analytics probability calculates opening, outs, key-card, and prize views', async ({ page }) => {
  await page.goto('/decks/1')
  await page.getByRole('tab', { name: 'Analytics' }).click()
  await page.getByRole('tab', { name: 'Probability' }).click()
  await expect(page.getByText('Basic Pokemon')).toBeVisible()
  await expect(page.getByText('95.0%')).toBeVisible()
  await page.getByLabel('Key card').selectOption({ label: 'Visual card 1' })
  await expect(page.getByText('Key card among the Prize cards')).toBeVisible()
  await page.getByLabel('Extra draws').fill('2')
  await expect(page.getByText('Chance after all selected draws')).toBeVisible()
})

test('deck comparison presents card deltas and compact mobile-safe sections', async ({ page }) => {
  await page.goto('/decks/compare?left=1&right=2')
  await expect(page.getByTestId('deck-comparison-hero')).toBeVisible()
  await expect(page.locator('[data-comparison-deck]')).toHaveCount(2)
  await expect(page.getByText('Card Changes')).toBeVisible()
  await expect(page.locator('section').filter({ hasText: 'Card Changes' }).locator('span').filter({ hasText: 'Visual card 1' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Composition' })).toBeVisible()
  const compositionSection = page.getByRole('heading', { name: 'Composition' }).locator('xpath=ancestor::section[1]')
  await expect(compositionSection.locator('[data-comparison-metric="Pokemon"]')).toBeVisible()
  await expect(compositionSection.locator('[data-comparison-metric="Trainer"]')).toBeVisible()
  await expect(compositionSection.locator('[data-deck-pair="left"]').first()).toBeVisible()
  await expect(compositionSection.locator('[data-deck-pair="right"]').first()).toBeVisible()
  await expect(page.getByText('Collection & Deck checks')).toBeVisible()
  const ownershipSection = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Collection & Deck checks' }) })
  await expect(ownershipSection.locator('[data-deck-pair="left"]').first()).toBeVisible()
  await expect(ownershipSection.locator('[data-deck-pair="right"]').first()).toBeVisible()
  await page.getByLabel('Show unchanged').check()
  await page.getByLabel('Key card').selectOption('Visual card 1')
  const keyCardRow = page.locator('[data-comparison-metric="key-card"]')
  await expect(keyCardRow).toContainText('Opening 7')
  await expect(keyCardRow).toContainText('22.0%')
  await expect(keyCardRow).toContainText('40.0%')
  await page.getByRole('button', { name: 'Swap decks' }).click()
  await expect(page.getByLabel('Deck A')).toHaveValue('2')
  await expect(page.getByLabel('Deck B')).toHaveValue('1')
})

test('deck editor duplicates a deck into an independent editor route', async ({ page }) => {
  await page.goto('/decks/1')
  await page.locator('header').getByRole('button', { name: 'Duplicate' }).click()
  await page.waitForURL('**/decks/99')
  await expect(page.getByRole('heading', { name: 'Visual Practice Deck (Copy)' })).toBeVisible()
})

test('legacy deck inventory route returns to Card Lists', async ({ page }) => {
  await page.goto('/decks/inventory')
  await page.waitForURL('**/binders')
  await expect(page.getByRole('heading', { name: 'Card Lists' })).toBeVisible()
})

test('real Collection list keeps shared artwork, identity, and fallback treatment', async ({ page }) => {
  await page.goto('/collection')
  await page.getByTitle('List view').click()
  // :visible also matches off-screen rows. Load their lazy artwork before
  // capturing the complete list, then restore the original viewport.
  const initialScroll = await page.evaluate(() => ({ x: window.scrollX, y: window.scrollY }))
  for (const artwork of await page.locator('.unified-card-compact-artwork:visible').all()) {
    await artwork.scrollIntoViewIfNeeded()
    await expect(artwork.locator('.unified-card-skeleton')).toHaveCount(0)
  }
  await expectVisibleArtwork(page)
  await page.evaluate(({ x, y }) => window.scrollTo(x, y), initialScroll)

  await expect(page.locator(
    '.unified-card-frame[style*="--pc-card-border-image"]:visible',
  ).first()).toBeVisible()
  await expect(page.locator('main')).toHaveScreenshot('collection-list.png')
})

test('Collection price tabs reuse the complete shared card price details', async ({ page }) => {
  await page.goto('/collection')
  await page.getByRole('button', { name: /Visual card 1/ }).click()

  const dialog = page.getByRole('dialog')
  await dialog.getByRole('tab', { name: 'Prices' }).click()

  await expect(dialog.getByText('Market', { exact: true })).toBeVisible()
  await expect(dialog.getByText('Buy', { exact: true })).toBeVisible()
  await expect(dialog.getByText('Value', { exact: true })).toBeVisible()
  await expect(dialog.getByText(/Cardmarket Prices/)).toBeVisible()
  await expect(dialog.getByText('1-Day Avg')).toBeVisible()
  await expect(dialog.getByText('Buy on Cardmarket')).toBeVisible()
  await expect(dialog.getByText('TCGPlayer')).toBeVisible()
  await expect(dialog.getByText('Price History')).toBeVisible()
})

for (const profiles of [[], ['cosmos'], ['cosmos', 'swholo']]) {
  test(`API-driven Printing details offers exactly ${profiles.length} published effects`, async ({ page }) => {
    let optionRequests = 0
    await page.route('**/api/collection/printing-detail-options?*', async route => {
      optionRequests++
      await route.fulfill({ json: profiles.map(profile => ({
        key: profile === 'swholo' ? 'striped' : profile,
        value: profile === 'swholo' ? '@holo/striped' : '@holo/cosmos',
        name: profile === 'swholo' ? 'Holo · Striped' : 'Holo · Cosmos', foil_profile: profile,
      })) })
    })
    await page.goto('/collection')
    await page.getByRole('button', { name: /^Visual card 4/ }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('tab', { name: 'Manage copies' }).click()
    const search = dialog.getByPlaceholder('Search or create a printing detail').first()
    await search.fill('Holo')
    await expect.poll(() => optionRequests).toBeGreaterThan(0)
    for (const [profile, label] of [['cosmos', 'Holo · Cosmos'], ['swholo', 'Holo · Striped']]) {
      const option = dialog.getByRole('button', { name: new RegExp(`^${label}(?: |$)`) })
      if (profiles.includes(profile)) await expect(option).toBeEnabled()
      else await expect(option).toHaveCount(0)
    }
    if (profiles.length) {
      await dialog.getByRole('button', { name: /^Holo · Cosmos(?: |$)/ }).click()
      await expect(dialog.getByRole('button', { name: 'Remove Holo · Cosmos', exact: true })).toBeVisible()
      await search.fill('Holo')
      if (profiles.length > 1) {
        await expect(dialog.getByRole('button', { name: /^Holo · Striped(?: |$)/ })).toHaveCount(0)
      }
    }
  })
}

test('Collection displays and reuses printing-detail tags in the owned-card editor', async ({ page }) => {
  await page.goto('/collection')
  // Printing details belong in the editor/list, never over the artwork.
  await expect(page.locator('.unified-card-art').getByText('Cosmos Holo', { exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: /Visual card 1/ }).click()

  const dialog = page.getByRole('dialog')
  await dialog.getByRole('tab', { name: 'Overview' }).click()
  await expect(dialog.getByText('Cosmos Holo', { exact: true })).toBeVisible()
  await dialog.getByRole('tab', { name: 'Manage copies' }).click()
  const tagSearch = dialog.getByPlaceholder('Search or create a printing detail').first()
  await tagSearch.fill('Expansion')
  await expect(dialog.getByText('Expansion Stamp', { exact: true })).toBeVisible()
})

for (const surface of ['Collection', 'card search']) {
  for (const action of ['remove', 'update', 'remove without detail']) {
    test(`${surface} explains a rejected collection ${action} and keeps the card`, async ({ page }) => {
      const removing = action.startsWith('remove')
      const detail = action === 'remove without detail' ? '' : removing
        ? 'This collection item is linked to a product. Sell or unlink the product card before removing it from the active collection.'
        : 'Collection quantity cannot be lower than 2 active product-linked copies. Sell or unlink those product cards first.'
      // Availability and mutation failures have independent accessible status messages.
      const availabilityWarning = 'Effect availability could not be checked. Your saved tags have not been changed.'
      await page.route('**/api/collection/printing-detail-options?*', route =>
        route.fulfill({ status: 503, json: { detail: 'Effect catalogue unavailable' } }))
      const requests = []
      await page.route('**/api/collection/1', route => {
        requests.push(route.request().method())
        return route.fulfill({ status: detail ? 409 : 500, json: { detail } })
      })
      if (surface === 'card search') {
        await page.route('**/api/cards/custom', route => route.fulfill({ json: [] }))
        await page.route('**/api/cards/search?*', route => route.fulfill({ json: {
          data: [{ ...collection[0].card, owned_quantity: 2, owned_items: [collection[0]] }],
          total_count: 1,
          page: 1,
          page_size: 20,
        } }))
      }
      await page.goto(surface === 'Collection' ? '/collection' : '/search?q=Visual')
      await page.getByRole('button', { name: /^Visual card 1/ }).press('Enter')
      const dialog = page.getByRole('dialog')
      await dialog.getByRole('tab', { name: surface === 'Collection' ? 'Manage copies' : 'Owned copies' }).click()
      if (removing) {
        await dialog.getByTitle('Remove from collection', { exact: true }).click()
        if (surface === 'Collection') {
          await page.getByRole('button', { name: 'Remove', exact: true }).click()
        }
      } else {
        await dialog.getByRole('spinbutton').first().fill('1')
        if (surface === 'Collection') {
          await dialog.getByRole('button', { name: 'Save', exact: true }).click()
        } else {
          await dialog.getByRole('spinbutton').first().press('Enter')
        }
      }
      await expect.poll(() => requests).toEqual([removing ? 'DELETE' : 'PUT'])
      const rejectionMessage = detail || 'Failed to remove'
      await expect(page.getByRole('status').filter({ hasText: rejectionMessage })).toHaveText(rejectionMessage)
      if (surface === 'Collection') {
        await expect(dialog.getByRole('status').filter({ hasText: availabilityWarning })).toHaveText(availabilityWarning)
      }
      await expect(dialog).toBeVisible()
      await expect(dialog.getByTitle('Remove from collection', { exact: true })).toBeEnabled()
    })
  }
}
test('Collection dialog links each product source to its product cards panel', async ({ page }) => {
  const productName = 'Scarlet & Violet Booster Box'
  const source = {
    product_card_id: 701,
    product_id: 71,
    product_name: productName,
    product_type: 'Booster Box',
    purchase_date: '2026-05-30',
    active_quantity: 2,
    initial_quantity: 2,
  }
  const product = {
    id: 71,
    product_name: productName,
    product_type: 'Booster Box',
    purchase_price: 100,
    purchase_date: '2026-05-30',
    lifecycle_status: 'opened',
    product_cards: [],
    ledger_entries: [],
  }
  await page.route('**/api/collection/', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(collection.map(item => item.id === 1
      ? { ...item, product_sources: [source] }
      : item)),
  }))
  await page.route('**/api/products/**', route => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/products/') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([product]),
      })
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({}) })
  })

  await page.goto('/collection')
  await page.getByRole('button', { name: /Visual card 1/ }).click()
  const dialog = page.getByRole('dialog')
  const ownedTab = dialog.getByRole('tab', { name: 'Owned copies' })
  await ownedTab.click()
  await expect(ownedTab).toHaveAttribute('aria-selected', 'true')
  await expect(dialog.getByText(productName, { exact: true })).toBeVisible()
  await expect(dialog.getByText(/2026-05-30/)).toBeVisible()
  const sourceList = dialog.getByRole('region', { name: 'Found in' })
  await expect(sourceList).toHaveClass(/rounded-xl/)
  await expect(sourceList).toHaveClass(/border-border/)
  await expect(sourceList).toHaveClass(/bg-bg-card/)
  await expect(sourceList.locator('li').first()).not.toHaveClass(/rounded|border|bg-/)
  const cardSummary = dialog.getByText('Normal', { exact: true }).locator('..').locator('..')
  await expect(cardSummary).not.toHaveClass(/bg-bg-card/)
  await expect(cardSummary).not.toHaveClass(/(?:^|\s)border(?:\s|$)/)

  const manageTab = dialog.getByRole('tab', { name: 'Manage copies' })
  await manageTab.click()
  await expect(manageTab).toHaveAttribute('aria-selected', 'true')
  await expect(dialog.getByRole('region', { name: 'Found in' })).toHaveCount(0)
  await expect(dialog.getByText('Add another version')).toBeVisible()

  await ownedTab.click()
  await expect(ownedTab).toHaveAttribute('aria-selected', 'true')
  await dialog.getByRole('link', { name: `Open product: ${productName}` }).click()

  await expect(page).toHaveURL('/products?productId=71')
  await expect(page.getByRole('dialog')).toContainText(productName)
})

test('Card Search owned copies show their linked product and open its cards panel', async ({ page }) => {
  const productName = 'Scarlet & Violet Booster Box'
  const source = {
    product_card_id: 701,
    product_id: 71,
    product_name: productName,
    product_type: 'Booster Box',
    purchase_date: '2026-05-30',
    active_quantity: 2,
    initial_quantity: 2,
  }
  const product = {
    id: 71,
    product_name: productName,
    product_type: 'Booster Box',
    purchase_price: 100,
    purchase_date: '2026-05-30',
    lifecycle_status: 'opened',
    product_cards: [],
    ledger_entries: [],
  }
  const ownedItem = {
    id: 1,
    quantity: 3,
    condition: 'NM',
    variant: 'Normal',
    printing_details: [],
    lang: 'en',
    purchase_price: 2,
    product_sources: [source],
  }
  await page.route('**/api/cards/search?*', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      data: [{
        ...collection[0].card,
        owned: true,
        owned_quantity: ownedItem.quantity,
        owned_items: [ownedItem],
      }],
      total_count: 1,
      page: 1,
      page_size: 20,
    }),
  }))
  await page.route('**/api/products/**', route => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/products/') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([product]),
      })
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({}) })
  })

  await page.goto('/search?q=Visual')
  await page.getByRole('button', { name: /^Visual card 1/ }).press('Enter')
  const dialog = page.getByRole('dialog')
  const ownedTab = dialog.getByRole('tab', { name: 'Owned copies' })
  await ownedTab.click()
  await expect(ownedTab).toHaveAttribute('aria-selected', 'true')
  await expect(dialog.getByText(productName, { exact: true })).toBeVisible()
  const sourceList = dialog.getByRole('region', { name: 'Found in' })
  await expect(sourceList).toHaveClass(/rounded-xl/)
  await expect(sourceList).toHaveClass(/border-border/)
  await expect(sourceList).toHaveClass(/bg-bg-card/)
  await expect(sourceList.locator('li').first()).not.toHaveClass(/rounded|border|bg-/)
  const ownershipSummary = dialog.getByText(/Already in collection/).locator('..')
  await expect(ownershipSummary).not.toHaveClass(/bg-green/)
  await expect(ownershipSummary).not.toHaveClass(/border-green/)
  const ownedCopyRow = dialog.getByRole('spinbutton', { name: 'Quantity' }).locator('..')
  await expect(ownedCopyRow).not.toHaveClass(/bg-bg-card/)
  await expect(ownedCopyRow).not.toHaveClass(/(?:^|\s)border(?:\s|$)/)

  await dialog.getByRole('link', { name: `Open product: ${productName}` }).click()

  await expect(page).toHaveURL('/products?productId=71')
  await expect(page.getByRole('dialog')).toContainText(productName)
})

test('Card Search keeps a product link in linked-copy conflict errors', async ({ page }) => {
  const productName = 'Scarlet & Violet Booster Box'
  const source = {
    product_card_id: 701,
    product_id: 71,
    product_name: productName,
    product_type: 'Booster Box',
    purchase_date: '2026-05-30',
    active_quantity: 2,
    initial_quantity: 2,
  }
  const ownedItem = {
    id: 1,
    quantity: 3,
    condition: 'NM',
    variant: 'Normal',
    printing_details: [],
    lang: 'en',
    purchase_price: 2,
    product_sources: [source],
  }
  const message = 'Collection quantity cannot be lower than 2 active product-linked copies.'
  await page.route('**/api/cards/search?*', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      data: [{
        ...collection[0].card,
        owned: true,
        owned_quantity: ownedItem.quantity,
        owned_items: [ownedItem],
      }],
      total_count: 1,
      page: 1,
      page_size: 20,
    }),
  }))
  await page.route('**/api/collection/1', route => route.fulfill({
    status: 409,
    contentType: 'application/json',
    body: JSON.stringify({ detail: {
      code: 'collection_product_link_conflict',
      message,
      product_sources: [source],
    } }),
  }))

  await page.goto('/search?q=Visual')
  await page.getByRole('button', { name: /^Visual card 1/ }).press('Enter')
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('tab', { name: 'Owned copies' }).click()
  const quantityInput = dialog.getByRole('spinbutton', { name: 'Quantity' })
  await quantityInput.fill('1')
  await quantityInput.press('Tab')

  const alert = dialog.getByRole('alert')
  await expect(alert).toContainText(message)
  await expect(alert.getByRole('link', { name: `Open product: ${productName}` })).toBeVisible()
  await expect(alert).toHaveClass(/rounded-lg/)
  await expect(alert).toHaveClass(/border-brand-red/)
  await expect(alert).toHaveClass(/bg-brand-red/)
  await expect(alert.locator('section')).toHaveCount(0)
})

test('Collection editor keeps a product link in linked-copy conflict errors', async ({ page }) => {
  const productName = 'Scarlet & Violet Booster Box'
  const source = {
    product_card_id: 701,
    product_id: 71,
    product_name: productName,
    product_type: 'Booster Box',
    purchase_date: '2026-05-30',
    active_quantity: 2,
    initial_quantity: 2,
  }
  const message = 'Collection quantity cannot be lower than 2 active product-linked copies.'
  await page.route('**/api/collection/', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(collection.map(item => item.id === 1
      ? { ...item, product_sources: [source] }
      : item)),
  }))
  await page.route('**/api/collection/1', route => route.fulfill({
    status: 409,
    contentType: 'application/json',
    body: JSON.stringify({ detail: {
      code: 'collection_product_link_conflict',
      message,
      product_sources: [source],
    } }),
  }))

  await page.goto('/collection')
  await page.getByRole('button', { name: /Visual card 1/ }).click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('input[type="number"]').first().fill('1')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()

  const alert = dialog.getByRole('alert')
  await expect(alert).toContainText(message)
  await expect(alert.getByRole('link', { name: `Open product: ${productName}` })).toBeVisible()
})

test('currency changes do not display prices using the previous exchange rate', async ({ page }) => {
  const baseSettings = {
    language: 'en',
    price_primary: 'trend',
    price_display: '["trend","avg","avg1","avg7","avg30","low"]',
    tcgdex_sync_languages: 'en,de',
  }
  let selectedCurrency = 'EUR'
  let releaseGbpRate
  let signalUsdRateReady
  let signalGbpRateRequest
  const gbpRateGate = new Promise(resolve => { releaseGbpRate = resolve })
  const usdRateReady = new Promise(resolve => { signalUsdRateReady = resolve })
  const gbpRateRequested = new Promise(resolve => { signalGbpRateRequest = resolve })
  await page.route('**/api/settings/', async route => {
    if (route.request().method() === 'PUT') {
      selectedCurrency = route.request().postDataJSON().currency || selectedCurrency
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ...baseSettings, currency: selectedCurrency }),
    })
  })
  await page.route('**/api/settings/scanner', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ provider: 'gemini', model: '', request_timeout_seconds: 60, providers: [] }),
  }))
  await page.route('**/api/settings/currencies', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ currencies: [
      { code: 'EUR', name: 'Euro', symbol: '€' },
      { code: 'USD', name: 'US Dollar', symbol: '$' },
      { code: 'GBP', name: 'British Pound', symbol: '£' },
    ] }),
  }))
  await page.route('**/api/settings/exchange-rate?*', async route => {
    const url = new URL(route.request().url())
    const from = url.searchParams.get('from')
    const to = url.searchParams.get('to')
    if (from === 'EUR' && to === 'GBP') {
      signalGbpRateRequest()
      await gbpRateGate
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ from, to, rate: 0.8 }) })
      return
    }
    const rate = from === 'EUR' && to === 'USD' ? 1.25
      : from === 'USD' && to === 'EUR' ? 0.8
        : from === 'USD' && to === 'GBP' ? 0.64
          : 1
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ from, to, rate }) })
    if (from === 'EUR' && to === 'USD') signalUsdRateReady()
  })
  await page.route('**/api/wishlist/', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify([{
      id: 91,
      card_id: collection[0].card_id,
      quantity: 1,
      price_alert_above: null,
      price_alert_below: null,
      created_at: '2026-09-14T12:00:00',
      card: collection[0].card,
    }]),
  }))

  await page.goto('/wishlist')
  const navigate = async path => page.evaluate(nextPath => {
    window.history.pushState({}, '', nextPath)
    window.dispatchEvent(new PopStateEvent('popstate'))
  }, path)
  await navigate('/settings')
  const currencySelect = page.locator('select').filter({ has: page.locator('option[value="USD"]') })
  await currencySelect.selectOption('USD')
  await expect.poll(() => selectedCurrency).toBe('USD')
  await usdRateReady
  await navigate('/wishlist')
  await expect(page.getByText('$6.25', { exact: true }).filter({ visible: true }).first()).toBeVisible()

  await navigate('/settings')
  await page.locator('select').filter({ has: page.locator('option[value="GBP"]') }).selectOption('GBP')
  await expect.poll(() => selectedCurrency).toBe('GBP')
  await gbpRateRequested
  await navigate('/wishlist')
  await expect(page.getByText('Unavailable (GBP)', { exact: true }).filter({ visible: true }).first()).toBeVisible()

  releaseGbpRate()
  await expect(page.getByText('£4.00', { exact: true }).filter({ visible: true }).first()).toBeVisible()
})

test('wishlist alert thresholds wait for selected currency settings before enabling conversion', async ({ page }) => {
  let resolveSettings
  const settingsGate = new Promise(resolve => { resolveSettings = resolve })
  await page.route('**/api/settings/', async route => {
    await settingsGate
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        language: 'en',
        price_primary: 'trend',
        price_display: '["trend","avg","avg1","avg7","avg30","low"]',
        tcgdex_sync_languages: 'en,de',
        currency: 'USD',
      }),
    })
  })
  await page.route('**/api/settings/exchange-rate?*', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ from: 'EUR', to: 'USD', rate: 1.25, fallback: false }),
  }))
  await page.route('**/api/wishlist/', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify([{
      id: 91,
      card_id: collection[0].card_id,
      quantity: 2,
      price_alert_above: 10,
      price_alert_below: 8,
      created_at: '2026-09-14T12:00:00',
      card: collection[0].card,
    }]),
  }))
  await page.goto('/wishlist')
  await page.getByRole('button', { name: /Visual card 1/ }).click()

  const dialog = page.getByRole('dialog')
  const above = dialog.locator('input[placeholder="↑ Alert above"]')
  const below = dialog.locator('input[placeholder="↓ Alert below"]')
  const save = above.locator('xpath=../..').getByRole('button').first()
  await expect(above).toBeDisabled()
  await expect(below).toBeDisabled()
  await expect(save).toBeDisabled()

  resolveSettings()
  await expect(above).toBeEnabled()
  await expect(above).toHaveValue('12.50')
  await expect(below).toHaveValue('10.00')

  await above.fill('15.00')
  const updateRequest = page.waitForRequest(request => (
    request.url().includes('/api/wishlist/91') && request.method() === 'PUT'
  ))
  await save.click()
  const request = await updateRequest
  expect(request.postDataJSON()).toMatchObject({
    price_alert_above: 12,
    price_alert_below: 8,
  })
})

test('Wishlist price tabs reuse the complete shared card price details', async ({ page }) => {
  await page.route('**/api/wishlist/', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify([{
      id: 91,
      card_id: collection[0].card_id,
      quantity: 2,
      price_alert_above: null,
      price_alert_below: null,
      created_at: '2026-09-14T12:00:00',
      card: collection[0].card,
    }]),
  }))
  await page.goto('/wishlist')
  await page.getByRole('button', { name: /Visual card 1/ }).click()

  const dialog = page.getByRole('dialog')
  await dialog.getByRole('tab', { name: 'Prices' }).click()

  await expect(dialog.getByText(/Cardmarket Prices/)).toBeVisible()
  await expect(dialog.getByText('1-Day Avg')).toBeVisible()
  await expect(dialog.getByText('Buy on Cardmarket')).toBeVisible()
  await expect(dialog.getByText('TCGPlayer')).toBeVisible()
  await expect(dialog.getByText('Price History')).toBeVisible()
})

test('real Analytics duplicate list stays visually aligned with Collection', async ({ page }) => {
  await page.goto('/analytics')
  await expect(page.getByRole('heading', { name: 'Analytics' })).toBeVisible()
  await expectVisibleArtwork(page)
  const views = page.getByRole('group', { name: 'Duplicate view', exact: true })
  await expect(views.getByRole('button', { name: 'By card', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(views.getByRole('button', { name: 'By Pokémon', exact: true })).toHaveAttribute('aria-pressed', 'false')
  await expect(page.locator('main')).toHaveScreenshot('analytics-duplicates.png')
})

test('trade history opens a prefilled edit draft and submits immutable values', async ({ page }) => {
  await page.goto('/trades')
  await page.getByRole('button', { name: 'History' }).click()
  await expect(page.getByText('Misty')).toBeVisible()
  await page.getByRole('button', { name: 'Edit' }).click()

  await expect(page.locator('input[placeholder="Trade partner"]')).toHaveValue('Misty')
  await expect(page.getByText('Edit: #7')).toBeVisible()
  await expect(page.locator('input[type="number"]:disabled')).toHaveCount(2)

  // Adding the same card again must create a new row. The backend then gives
  // that row a current-value snapshot instead of extending the historical row.
  await page.getByRole('button', { name: 'Add' }).first().click()

  // The mobile review shortcut must not cover the final fields or save action.
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => window.scrollTo(0, 0))
  await expect(page.getByRole('button', { name: 'Review trade' })).toBeVisible()
  await page.locator('#trade-finalize').scrollIntoViewIfNeeded()
  await expect(page.getByRole('button', { name: 'Review trade' })).toBeHidden()

  const updateRequest = page.waitForRequest(request => (
    request.method() === 'PUT' && request.url().endsWith('/api/trades/7?price_field=price_trend')
  ))
  await page.locator('#trade-finalize').getByRole('button', { name: 'Save' }).click()
  const request = await updateRequest
  const payload = request.postDataJSON()

  expect(payload.outgoing[0]).toMatchObject({ trade_item_id: 71, quantity: 1, notes: 'Outgoing note' })
  expect(payload.outgoing[1]).toMatchObject({ collection_item_id: collection[0].id, quantity: 1 })
  expect(payload.outgoing).toHaveLength(2)
  expect(payload.incoming[0]).toMatchObject({ trade_item_id: 72, quantity: 1 })
  expect(payload.outgoing[0]).not.toHaveProperty('value_per_card')
  expect(payload.incoming[0]).not.toHaveProperty('value_per_card')
})

test('Deck editor presents a segmented gallery and keyboard-navigable viewer', async ({ page }) => {
  await page.goto('/decks/1')
  await expect(page.getByLabel('Deck composition').first()).toBeVisible()
  await expect(page.getByText('Pokemon 8')).toBeVisible()
  await expect(page.getByText('Trainer 10')).toBeVisible()
  await expect(page.getByText('Energy 6')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Open Visual card 1' })).toHaveCount(1)
  await expect(page.getByRole('button', { name: 'Increase Visual card 1 quantity' })).toHaveCount(0)
  await expect(page.getByLabel('Progress: 9/10')).toHaveText('9/10')
  await page.getByRole('button', { name: /Deck Validation/ }).click()
  await expect(page.getByText('One or more cards exceed the four-copy limit.', { exact: true })).toBeVisible()
  await expect(page.getByText('Visual card 1: 8', { exact: true })).toBeVisible()
  await expect(page.getByText('svgUltra Ball', { exact: true })).toHaveCount(0)

  await page.getByRole('button', { name: 'Open Visual card 1' }).click()
  const cardDialog = page.getByRole('dialog', { name: 'Visual card 1' })
  await expect(cardDialog).toBeVisible()
  await expect(cardDialog.locator('.unified-card-art')).toBeVisible()
  await expect(cardDialog.getByRole('tab', { name: 'Deck' })).toBeVisible()
  await expect(cardDialog.getByRole('tab', { name: 'Equivalent prints' })).toBeVisible()
  await expect(cardDialog.getByRole('button', { name: 'Increase Visual card 1 quantity' })).toBeVisible()
  await page.getByRole('button', { name: 'Next card' }).click()
  await expect(page.getByRole('dialog', { name: 'Pikachu with a deliberately long aligned card name' })).toBeVisible()
  await page.keyboard.press('ArrowLeft')
  await expect(page.getByRole('dialog', { name: 'Visual card 1' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toBeHidden()
})

test('Card Lists overview includes deck metadata without technical inventory controls', async ({ page }) => {
  await page.goto('/binders')
  await expect(page.getByRole('heading', { name: 'Card Lists' })).toBeVisible()
  await expect(page.getByText('Visual Practice Deck')).toBeVisible()
  await expect(page.getByText('Planned Deck', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('Casual · 40 cards').first()).toBeVisible()
  await expect(page.getByText('24 cards')).toBeVisible()
  const deckCard = page.locator('.card').filter({ hasText: 'Visual Practice Deck' }).first()
  const titleBox = await deckCard.getByRole('heading', { name: 'Visual Practice Deck' }).boundingBox()
  const typeBox = await deckCard.getByText('Planned Deck', { exact: true }).boundingBox()
  expect(typeBox.y).toBeGreaterThan(titleBox.y)
  await expect(page.getByRole('button', { name: 'Export Inventory CSV' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'More' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Compare Decks' })).toHaveCount(0)
  await page.getByRole('button', { name: 'New Card List' }).click()
  await expect(page.getByRole('button', { name: 'Planned Binder', exact: true })).toBeVisible()
})

test('Deck comparison starts from the current Deck Analytics tab', async ({ page }) => {
  await page.goto('/decks/1')
  await page.getByRole('tab', { name: 'Analytics' }).click()
  await page.getByRole('tab', { name: 'Compare Decks' }).click()
  await expect(page.getByLabel('Deck A')).toHaveText('Visual Practice Deck')
  await page.getByLabel('Deck B').selectOption('2')
  await page.getByRole('button', { name: 'Compare Decks' }).click()
  await expect(page).toHaveURL(/\/decks\/compare\?left=1&right=2$/)
})

test('Planned Binder uses the advanced shared card picker controls', async ({ page }) => {
  await page.goto('/binders/10')
  await expect(page.getByText('Deck-style binder')).toHaveCount(0)
  await page.getByRole('button', { name: 'Add cards' }).click()
  await expect(page.getByRole('tab', { name: 'My collection' })).toBeVisible()
  await expect(page.getByRole('tab', { name: 'All cards' })).toBeVisible()
  await expect(page.getByLabel('Filter by card type')).toBeVisible()
  await expect(page.getByLabel('Filter by language')).toBeVisible()
  await expect(page.getByText('Visual card 1', { exact: true })).toBeVisible()
  await page.getByLabel('Filter by card type').selectOption('Trainer')
  await expect(page.getByText('Pikachu with a deliberately long aligned card name', { exact: true })).toBeVisible()
  await expect(page.getByText('Visual card 1', { exact: true })).toHaveCount(0)
})

test('Deck CSV import explains the format before choosing a file', async ({ page }) => {
  await page.goto('/decks/1')
  await page.locator('header').getByRole('button', { name: 'Import deck list (CSV)' }).click()
  await expect(page.getByRole('heading', { name: 'Card List CSV import' })).toBeVisible()
  await expect(page.getByText('Import cards and required quantities into this deck from a CSV file.')).toBeVisible()
  await expect(page.getByText('set_code,number,required_quantity,lang,variant,condition,printing_details,collection_item_id')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Choose CSV file' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Download template' })).toBeVisible()
})

test('Deck and Card List controls are translated in German', async ({ page }) => {
  await page.route('**/api/settings/', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      language: 'de',
      price_primary: 'trend',
      price_display: '["trend","avg","avg1","avg7","avg30","low"]',
      tcgdex_sync_languages: 'en,de',
      currency: 'EUR',
    }),
  }))
  await page.goto('/decks/1')
  await expect(page.getByRole('button', { name: 'In echtes Deck umwandeln' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Karten hinzufügen' })).toBeVisible()
  await page.getByRole('button', { name: /Deckprüfung/ }).click()
  await expect(page.getByText('Das Deck enthält 24 von 40 Karten.')).toBeVisible()
  await expect(page.getByText('One or more cards exceed the 4-copy limit.')).toHaveCount(0)
  await page.getByRole('tab', { name: 'Analyse' }).click()
  await page.getByRole('tab', { name: 'Pokémon' }).click()
  await expect(page.getByText('Elektro', { exact: true })).toBeVisible()
  await page.getByRole('tab', { name: 'Zuverlässigkeit' }).click()
  await expect(page.getByText('Was wird hier gezeigt?')).toBeVisible()
  await page.locator('header').getByRole('button', { name: 'Deckliste importieren (CSV)' }).click()
  await expect(page.getByRole('heading', { name: 'Kartenliste aus CSV importieren' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'CSV-Datei auswählen' })).toBeVisible()
})

test('legacy Binder URL for a Deck redirects to the Deck editor', async ({ page }) => {
  await page.goto('/binders/1')
  await page.waitForURL('**/decks/1')
  await expect(page.getByRole('heading', { name: 'Visual Practice Deck' })).toBeVisible()
})

test('Deck editor refetches after a failed quantity mutation', async ({ page }) => {
  await page.route('**/api/decks/1/entries/1', route => route.fulfill({
    status: 422,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Quantity update rejected' }),
  }))
  await page.goto('/decks/1')
  await page.getByRole('button', { name: 'Open Visual card 1' }).click()
  await page.getByRole('button', { name: 'Increase Visual card 1 quantity' }).click()
  await expect(page.getByText('Quantity update rejected')).toBeVisible()
  await expect(page.getByLabel('Deck composition')).toBeVisible()
})

test('Deck editor batches rapid quantity changes and ignores stale responses', async ({ page }) => {
  const rapidDeck = JSON.parse(JSON.stringify(deck))
  rapidDeck.entries[0].required_quantity = 50
  rapidDeck.current_card_count = 66
  rapidDeck.over_target_by = 26
  rapidDeck.status = 'over'
  const requests = []

  await page.route('**/api/decks/1', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(rapidDeck) }))
  await page.route('**/api/decks/1/entries/1', async route => {
    const quantity = route.request().postDataJSON().required_quantity
    requests.push(quantity)
    if (requests.length === 1) await new Promise(resolve => setTimeout(resolve, 300))
    rapidDeck.entries[0].required_quantity = quantity
    rapidDeck.current_card_count = quantity + 16
    rapidDeck.over_target_by = rapidDeck.current_card_count - 40
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(rapidDeck) })
  })

  await page.goto('/decks/1')
  await page.getByRole('button', { name: 'Open Visual card 1' }).click()
  const increase = page.getByRole('button', { name: 'Increase Visual card 1 quantity' })
  await increase.evaluate(button => { for (let count = 0; count < 5; count += 1) button.click() })
  await expect.poll(() => requests).toEqual([55])
  await increase.evaluate(button => { for (let count = 0; count < 5; count += 1) button.click() })
  await expect(page.getByRole('dialog').locator('[aria-live="polite"]')).toHaveText('60')
  await expect.poll(() => requests).toEqual([55, 60])
  await expect(page.getByRole('dialog').locator('[aria-live="polite"]')).toHaveText('60')

  const decrease = page.getByRole('button', { name: 'Decrease Visual card 1 quantity' })
  await decrease.evaluate(button => { for (let count = 0; count < 15; count += 1) button.click() })
  await expect(page.getByRole('dialog').locator('[aria-live="polite"]')).toHaveText('45')
  await expect.poll(() => requests).toEqual([55, 60, 45])
})

test('Deck editor preserves rapid quantity changes above a 60-card target', async ({ page }) => {
  const rapidDeck = JSON.parse(JSON.stringify(deck))
  rapidDeck.target_size = 60
  rapidDeck.entries[0].required_quantity = 50
  rapidDeck.current_card_count = 66
  rapidDeck.over_target_by = 6
  rapidDeck.status = 'over'
  const requests = []

  await page.route('**/api/decks/1', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(rapidDeck) }))
  await page.route('**/api/decks/1/entries/1', async route => {
    const quantity = route.request().postDataJSON().required_quantity
    requests.push(quantity)
    rapidDeck.entries[0].required_quantity = quantity
    rapidDeck.current_card_count = quantity + 16
    rapidDeck.over_target_by = Math.max(rapidDeck.current_card_count - 60, 0)
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(rapidDeck) })
  })

  await page.goto('/decks/1')
  await page.getByRole('button', { name: 'Open Visual card 1' }).click()
  const increase = page.getByRole('button', { name: 'Increase Visual card 1 quantity' })
  await increase.evaluate(button => { for (let count = 0; count < 20; count += 1) button.click() })
  await expect(page.getByRole('dialog').locator('[aria-live="polite"]')).toHaveText('70')
  await expect.poll(() => requests).toEqual([70])

  const decrease = page.getByRole('button', { name: 'Decrease Visual card 1 quantity' })
  await decrease.evaluate(button => { for (let count = 0; count < 15; count += 1) button.click() })
  await expect(page.getByRole('dialog').locator('[aria-live="polite"]')).toHaveText('55')
  await expect.poll(() => requests).toEqual([70, 55])
})

test('Deck picker adds a selected card with its chosen quantity without detail refetches', async ({ page }) => {
  const updatedDeck = JSON.parse(JSON.stringify(deck))
  const requests = []
  let detailGets = 0
  page.on('request', request => {
    if (request.method() === 'GET' && new URL(request.url()).pathname === '/api/decks/1') detailGets += 1
  })
  await page.route('**/api/decks/1/entries', async route => {
    const quantity = route.request().postDataJSON().required_quantity
    requests.push(quantity)
    updatedDeck.entries.push({ id: 4, card_id: 'visual-card-4', required_quantity: quantity, owned_quantity: 2, shortage: Math.max(quantity - 2, 0), card: collection[3].card })
    updatedDeck.current_card_count = 24 + quantity
    updatedDeck.over_target_by = Math.max(updatedDeck.current_card_count - 40, 0)
    updatedDeck.status = updatedDeck.over_target_by ? 'over' : 'under'
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(updatedDeck) })
  })
  await page.goto('/decks/1')
  await expandDeckPicker(page)
  await page.getByRole('button', { name: 'Select Visual card 4' }).click()
  await page.getByRole('button', { name: 'Add (1)' }).click()
  await page.getByLabel('Quantity: Visual card 4').fill('30')
  await page.getByRole('dialog').getByRole('button', { name: 'Add' }).click()
  await expect(page.getByLabel('Progress: 2/30')).toBeVisible()
  await expect.poll(() => requests).toEqual([30])
  expect(detailGets).toBe(1)
})

test('Deck picker reports a rate-limit response and remains usable', async ({ page }) => {
  await page.route('**/api/decks/1/entries', route => route.fulfill({ status: 429, contentType: 'application/json', body: JSON.stringify({ error: 'Rate limit exceeded: 60 per 1 minute' }) }))
  await page.goto('/decks/1')
  await expandDeckPicker(page)
  await page.getByRole('button', { name: 'Select Visual card 4' }).click()
  await page.getByRole('button', { name: 'Add (1)' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Add' }).click()
  await expect(page.getByText('Too many requests. Please wait a moment and try again.')).toBeVisible()
  await expect(page.getByLabel('Deck composition')).toBeVisible()
})

test('Deck editor filters the owned-card browser and requires an explicit add action', async ({ page }) => {
  const updatedDeck = JSON.parse(JSON.stringify(deck))
  await page.route('**/api/decks/1/entries', async route => {
    const payload = route.request().postDataJSON()
    updatedDeck.entries.push({ id: 4, card_id: payload.card_id, required_quantity: payload.required_quantity, owned_quantity: 1, shortage: 0, card: collection[3].card })
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(updatedDeck) })
  })
  await page.goto('/decks/1')
  await expandDeckPicker(page)

  await page.getByLabel('Filter by card type').selectOption('Trainer')
  const deckTrainer = page.getByRole('button', { name: 'Select Pikachu with a deliberately long aligned card name' })
  // Planned decks allow adding another finish or more copies of an existing card.
  await expect(deckTrainer).toBeVisible()
  await expect(deckTrainer).toBeEnabled()
  await expect(page.getByRole('button', { name: 'Select Visual card 1', exact: true })).toHaveCount(0)

  await page.getByLabel('Filter by card type').selectOption('Pokemon')
  await page.getByRole('button', { name: 'Select Visual card 4' }).click()
  await expect(page.getByRole('button', { name: 'Add (1)' })).toBeVisible()
  const addRequest = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/api/decks/1/entries'))
  await page.getByRole('button', { name: 'Add (1)' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Add' }).click()
  expect((await addRequest).postDataJSON()).toEqual({ card_id: 'visual-card-4', required_quantity: 1, variant: 'Normal' })
})

test('Deck picker preserves card proportions for a large scrollable collection', async ({ page }) => {
  const largeCollection = Array.from({ length: 80 }, (_, index) => ({
    ...collection[index % collection.length],
    id: 1000 + index,
    card_id: `bulk-card-${index + 1}`,
    card: card(index + 1, { id: `bulk-card-${index + 1}`, card_id: `bulk-card-${index + 1}`, name: `Bulk card ${index + 1}` }),
  }))
  await page.route('**/api/collection/', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(largeCollection),
  }))
  await page.goto('/decks/1')
  await expandDeckPicker(page)
  const grid = page.getByTestId('card-list-picker-grid')
  await expect(grid.locator('[data-window-item]').first()).toHaveAttribute('aria-setsize', '80')
  await expect.poll(() => grid.locator('.unified-card-frame').count()).toBeLessThan(80)
  await expect(page.getByRole('button', { name: 'Load more', exact: true })).toHaveCount(0)
  const firstArtwork = page.getByRole('button', { name: 'Select Bulk card 1', exact: true }).locator('..').locator('.unified-card-art')
  await expect(firstArtwork).toBeVisible()
  const firstBox = await firstArtwork.boundingBox()
  expect(firstBox.height / firstBox.width).toBeGreaterThan(1.3)
  await grid.evaluate(element => { element.parentElement.scrollTop = element.parentElement.scrollHeight })
  const lastArtwork = page.getByRole('button', { name: 'Select Bulk card 80', exact: true }).locator('..').locator('.unified-card-art')
  await expect(lastArtwork).toBeVisible()
  const lastBox = await lastArtwork.boundingBox()
  expect(lastBox.height / lastBox.width).toBeGreaterThan(1.3)
})


test('Deck editor supports multi-select and quantity entry on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/decks/1')
  await expandDeckPicker(page)

  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.getByRole('button', { name: 'Select Visual card 4' }).click()
  await page.getByRole('button', { name: 'Select Visual card 5' }).click()
  await expect(page.getByLabel('Selected')).toHaveCount(2)
  await page.getByRole('button', { name: 'Add (2)' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add · Quantity' })
  await expect(dialog.getByLabel('Quantity: Visual card 4')).toBeVisible()
  await expect(dialog.getByLabel('Quantity: Visual card 5')).toBeVisible()
})

test('shared Card List picker preserves failed Deck selections after a partial batch', async ({ page }) => {
  const updatedDeck = JSON.parse(JSON.stringify(deck))
  await page.route('**/api/decks/1/entries', async route => {
    const payload = route.request().postDataJSON()
    if (payload.card_id === 'visual-card-5') {
      await route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ detail: 'Card is unavailable' }) })
      return
    }
    updatedDeck.entries.push({ id: 4, card_id: payload.card_id, required_quantity: payload.required_quantity, owned_quantity: 1, shortage: 0, card: collection[3].card })
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(updatedDeck) })
  })

  await page.goto('/decks/1')
  await expandDeckPicker(page)
  await page.getByRole('button', { name: 'Select Visual card 4' }).click()
  await page.getByRole('button', { name: 'Select Visual card 5' }).click()
  await page.getByRole('button', { name: 'Add (2)' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Add' }).click()

  await expect(page.getByRole('button', { name: 'Add (1)' })).toBeVisible()
  await expect(page.getByLabel('Selected')).toHaveCount(1)
})

test('Planned Binder picker windows the full collection and selects its final card', async ({ page }) => {
  const largeCollection = Array.from({ length: 80 }, (_, index) => ({
    ...collection[index % collection.length],
    id: 2000 + index,
    card_id: `shared-card-${index + 1}`,
    card: card(index + 1, { id: `shared-card-${index + 1}`, card_id: `shared-card-${index + 1}`, name: `Shared card ${index + 1}` }),
  }))
  await page.route('**/api/collection/', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(largeCollection) }))

  await page.goto('/binders/10')
  await page.getByRole('button', { name: 'Add cards' }).click()
  const grid = page.getByTestId('card-list-picker-grid')
  await expect(grid.locator('[data-window-item]').first()).toHaveAttribute('aria-setsize', '80')
  await expect.poll(() => grid.locator('.unified-card-frame').count()).toBeLessThan(80)
  await expect(page.getByRole('button', { name: 'Load more', exact: true })).toHaveCount(0)
  await grid.evaluate(element => { element.parentElement.scrollTop = element.parentElement.scrollHeight })
  const finalCard = page.getByRole('button', { name: 'Select Shared card 80', exact: true })
  await expect(finalCard).toBeVisible()
  await finalCard.click()
  await expect(page.getByRole('button', { name: 'Add (1)', exact: true })).toBeVisible()
})

test('shared picker keeps exact physical Binder copies independently selectable', async ({ page }) => {
  const secondCopy = { ...collection[0], id: 99, quantity: 2, variant: 'Reverse Holo' }
  const physicalBinder = { ...plannedBinder, id: 11, name: 'Physical Binder', binder_type: 'collection' }
  await page.route('**/api/collection/', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([collection[0], secondCopy]) }))
  await page.route('**/api/binders/11/cards**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      binder: physicalBinder,
      cards: [{ ...collection[0].card, binder_card_id: 110, collection_item_id: 1, required_quantity: 1, quantity: 1, owned_quantity: 1 }],
      available_collection_item_quantities: { 1: 0, 99: 2 },
      unavailable_collection_item_ids: [1],
    }),
  }))

  await page.goto('/binders/11')
  await page.getByRole('button', { name: 'Add cards' }).click()
  const copies = page.getByRole('button', { name: 'Select Visual card 1' })
  await expect(copies).toHaveCount(2)
  await expect(copies.nth(0)).toBeDisabled()
  await expect(copies.nth(1)).toBeEnabled()
})
