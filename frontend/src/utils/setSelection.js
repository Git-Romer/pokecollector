// The API adds one copy per card and preserves existing destination entries.
export function setSelectionPayload(cards, target, destination = {}, copies = {}) {
  if (!cards.length || cards.length > 500 || new Set(cards.map(card => card.id)).size !== cards.length) return null
  const physical = destination.binder_type === 'collection'
  if (target === 'binder' && !destination.id && !destination.name?.trim()) return null
  if (physical && cards.some(card => !copies[card.id])) return null
  return {
    target,
    items: cards.map(card => ({ card_id: card.id, ...(physical ? { collection_item_id: Number(copies[card.id]) } : {}) })),
    ...(target === 'binder' ? destination.id
      ? { binder_id: Number(destination.id) }
      : { new_binder: { name: destination.name.trim(), binder_type: destination.binder_type } } : {}),
  }
}
