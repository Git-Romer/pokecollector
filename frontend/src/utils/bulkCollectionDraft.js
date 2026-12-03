import { CARD_VARIANTS, getAvailableVariants, getDefaultVariant } from './cardVariants'

export function createBulkCollectionDraft(cards) {
  return cards.map(card => {
    const available = getAvailableVariants(card)
    const variants = available.length ? available : CARD_VARIANTS
    const preferred = getDefaultVariant(card)
    return { card, condition: 'NM', quantities: Object.fromEntries(variants.map(variant => [variant, variant === preferred ? '1' : '0'])) }
  })
}

export function bulkCollectionItems(draft, lang) {
  const items = []
  for (const { card, condition, quantities } of draft) {
    for (const [variant, value] of Object.entries(quantities)) {
      const quantity = Number(value)
      if (String(value).trim() === '' || !Number.isInteger(quantity) || quantity < 0 || quantity > 999) return null
      if (quantity > 0) items.push({ card_id: card.id, quantity, condition, variant, purchase_price: null, lang, printing_details: [] })
    }
  }
  return items.length ? items : null
}
