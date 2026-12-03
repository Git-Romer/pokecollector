import { describe, expect, it } from 'vitest'
import { createBulkCollectionDraft, bulkCollectionItems } from './bulkCollectionDraft'

describe('bulk collection review', () => {
  const cards = [{ id: 'a_de', name: 'A', variants_holo: true }, { id: 'b_de', name: 'B', variants_normal: true, variants_reverse: true }]
  it('defaults to supported finishes and keeps same-card finishes separate', () => {
    const draft = createBulkCollectionDraft(cards)
    expect(draft[0].quantities).toEqual({ Holo: '1' })
    draft[1].quantities.Normal = '2'
    draft[1].quantities['Reverse Holo'] = '1'
    expect(bulkCollectionItems(draft, 'de')).toEqual([
      { card_id: 'a_de', lang: 'de', quantity: 1, variant: 'Holo', condition: 'NM', purchase_price: null, printing_details: [] },
      { card_id: 'b_de', lang: 'de', quantity: 2, variant: 'Normal', condition: 'NM', purchase_price: null, printing_details: [] },
      { card_id: 'b_de', lang: 'de', quantity: 1, variant: 'Reverse Holo', condition: 'NM', purchase_price: null, printing_details: [] },
    ])
  })
  it.each(['', '-1', '1.5', '1000', 'NaN'])('rejects invalid quantities %s before submission', value => {
    const draft = createBulkCollectionDraft(cards)
    draft[0].quantities.Holo = value
    expect(bulkCollectionItems(draft, 'de')).toBeNull()
  })
  it('requires at least one copy and allows zero for an unwanted finish', () => {
    const draft = createBulkCollectionDraft([cards[0]])
    draft[0].quantities.Holo = '0'
    expect(bulkCollectionItems(draft, 'de')).toBeNull()
  })
})
