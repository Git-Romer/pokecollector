import { describe, expect, it } from 'vitest'
import { setSelectionPayload, availableSelection } from './setSelection'

it('bounds explicit selections by available copies without substituting finishes or blocking other cards', () => {
  const cards = [{ id: 'a' }, { id: 'b' }]
  const collection = [{ id: 10, card_id: 'a', variant: 'Normal', available_quantity: 2 }]
  const result = availableSelection(cards, { a: { Normal: 3, 'Reverse Holo': 1 }, b: { Normal: 1 } }, { a: { Normal: 10 } }, collection, [])
  expect(result.finishes).toEqual({ a: { Normal: 2 } })
  expect(result.cards).toEqual([{ id: 'a' }])
  expect(result.total).toBe(2)
  expect(result.shortages).toEqual([{ card_id: 'a', variant: 'Normal', quantity: 1 }, { card_id: 'a', variant: 'Reverse Holo', quantity: 1 }, { card_id: 'b', variant: 'Normal', quantity: 1 }])
  expect(availableSelection(cards, { a: { Normal: 3 } }, {}, collection, []).total).toBe(0)
  const existing = availableSelection(cards, { a: { Normal: 3 } }, { a: { Normal: 10 } }, collection, [{ card_id: 'a', variant: 'Normal', collection_item_id: 10, required_quantity: 1 }])
  expect(existing.total).toBe(0)
  expect(existing.rows).toEqual([{ card_id: 'a', variant: 'Normal', requested: 3, already: 1, adding: 0, missing: 2 }])
  const split = availableSelection(cards, { a: { Normal: 5 } }, { a: { Normal: 12 } }, [...collection, { id: 12, card_id: 'a', variant: 'Normal', available_quantity: 2 }], [{ collection_item_id: 10, required_quantity: 1 }])
  expect(split.rows).toEqual([{ card_id: 'a', variant: 'Normal', requested: 5, already: 1, adding: 2, missing: 2 }])
  expect(split.total).toBe(2)
  expect(availableSelection(cards, { a: { Normal: 1 } }, {}, collection, [{ collection_item_id: 10, required_quantity: 3 }]).rows[0]).toEqual({ card_id: 'a', variant: 'Normal', requested: 1, already: 3, adding: 0, missing: 0 })
})

describe('set selection payload', () => {
  const cards = [{ id: 'a' }, { id: 'b' }]
  it('creates a wishlist batch without ownership', () => {
    expect(setSelectionPayload(cards, 'wishlist')).toEqual({ target: 'wishlist', items: [{ card_id: 'a' }, { card_id: 'b' }] })
  })
  it('creates a planned binder with all selected cards', () => {
    expect(setSelectionPayload(cards, 'binder', { name: ' My set ', binder_type: 'wishlist' }).new_binder).toEqual({ name: 'My set', binder_type: 'wishlist' })
  })
  it('requires an exact owned copy for every physical binder card', () => {
    const binder = { id: 2, binder_type: 'collection' }
    expect(setSelectionPayload(cards, 'binder', binder, { a: 10 })).toBeNull()
    expect(setSelectionPayload(cards, 'binder', binder, { a: '10', b: '11' })).toEqual({ target: 'binder', binder_id: 2, items: [{ card_id: 'a', collection_item_id: 10 }, { card_id: 'b', collection_item_id: 11 }] })
  })
  it('preserves the reviewed quantity for each exact finish', () => {
    const request = setSelectionPayload([cards[0]], 'binder', { id: 2, binder_type: 'collection' }, { a: { Normal: 10, 'Reverse Holo': 11 } }, { a: { Normal: 2, 'Reverse Holo': 1 } })
    expect(request.items).toEqual([
      { card_id: 'a', collection_item_id: 10, quantity: 2 },
      { card_id: 'a', collection_item_id: 11, quantity: 1 },
    ])
    expect(setSelectionPayload([cards[0]], 'binder', { id: 2, binder_type: 'collection' }, { a: { Normal: 10, 'Reverse Holo': 11 } }, { a: { Normal: 1 } }).items).toEqual([{ card_id: 'a', collection_item_id: 10, quantity: 1 }])
  })
  it('keeps planned finish quantities without creating owned copies', () => {
    const destination = { name: 'Plan', binder_type: 'wishlist' }
    expect(setSelectionPayload([cards[0]], 'binder', destination, {}, { a: { Normal: 2, 'Reverse Holo': 1 } })).toEqual({
      target: 'binder', new_binder: destination,
      items: [{ card_id: 'a', variant: 'Normal', quantity: 2 }, { card_id: 'a', variant: 'Reverse Holo', quantity: 1 }],
    })
    expect(setSelectionPayload([cards[0]], 'binder', destination, {}, { a: { Normal: 100 } })).toBeNull()
    expect(setSelectionPayload([cards[0]], 'binder', destination, {}, { a: { Normal: 0 } })).toBeNull()
  })
  it('rejects empty, duplicate and oversized selections and blank names', () => {
    for (const selection of [[], [cards[0], cards[0]], Array.from({ length: 501 }, (_, id) => ({ id }))]) expect(setSelectionPayload(selection, 'wishlist')).toBeNull()
    expect(setSelectionPayload(cards, 'binder', { name: ' ', binder_type: 'wishlist' })).toBeNull()
  })
})
