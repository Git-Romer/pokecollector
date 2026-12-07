import { describe, expect, it } from 'vitest'
import { setSelectionPayload } from './setSelection'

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
  it('rejects empty, duplicate and oversized selections and blank names', () => {
    for (const selection of [[], [cards[0], cards[0]], Array.from({ length: 501 }, (_, id) => ({ id }))]) expect(setSelectionPayload(selection, 'wishlist')).toBeNull()
    expect(setSelectionPayload(cards, 'binder', { name: ' ', binder_type: 'wishlist' })).toBeNull()
  })
})
