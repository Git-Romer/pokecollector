// Physical destinations use only explicit, matching owned-copy choices.
export function availableSelection(cards, reviewed, copies, collection, contents) {
  const finishes = {}, shortages = [], rows = []
  let total = 0
  for (const card of cards) {
    for (const [variant, value] of Object.entries(reviewed[card.id] || {})) {
      const requested = Number(value)
      if (!Number.isInteger(requested) || requested <= 0) continue
      const matches = collection.filter(row => row.card_id === card.id && row.variant === variant)
      const assigned = contents.filter(row => matches.some(item => item.id === row.collection_item_id))
      const already = assigned.reduce((sum, row) => sum + Math.max(0, Number(row.required_quantity) || 0), 0)
      const item = matches.find(row => row.id === copies[card.id]?.[variant])
      const capacity = item && !assigned.some(row => row.collection_item_id === item.id) ? Number(item.available_quantity) || 0 : 0
      const remaining = Math.max(0, requested - already)
      const adding = Math.min(remaining, Math.max(0, Math.floor(capacity)))
      const missing = remaining - adding
      if (adding) {
        (finishes[card.id] ||= {})[variant] = adding
        total += adding
      }
      if (missing) shortages.push({ card_id: card.id, variant, quantity: missing })
      rows.push({ card_id: card.id, variant, requested, already, adding, missing })
    }
  }
  return { cards: cards.filter(card => finishes[card.id]), finishes, shortages, rows, total }
}

// Carry reviewed finishes and quantities unchanged into planned destinations.
export function setSelectionPayload(cards, target, destination = {}, copies = {}, finishes = {}) {
  if (!cards.length || cards.length > 500 || new Set(cards.map(card => card.id)).size !== cards.length) return null
  if (target === 'binder' && !destination.id && !destination.name?.trim()) return null
  const physical = target === 'binder' && destination.binder_type === 'collection'
  const items = []
  for (const card of cards) {
    const reviewed = Object.entries(finishes[card.id] || {}).filter(([, quantity]) => Number(quantity) !== 0)
    if (target === 'binder' && reviewed.length) {
      for (const [variant, value] of reviewed) {
        const quantity = Number(value)
        if (!Number.isInteger(quantity) || quantity < 1 || quantity > 99) return null
        if (physical) {
          const id = Number(copies[card.id]?.[variant])
          if (!Number.isSafeInteger(id) || id < 1) return null
          items.push({ card_id: card.id, collection_item_id: id, quantity })
        } else items.push({ card_id: card.id, variant, quantity })
      }
    } else {
      if (target === 'binder' && Object.hasOwn(finishes, card.id)) return null
      if (physical) {
        const id = Number(copies[card.id])
        if (!Number.isSafeInteger(id) || id < 1) return null
        items.push({ card_id: card.id, collection_item_id: id })
      } else items.push({ card_id: card.id })
    }
  }
  if (items.length > 500 || (physical && new Set(items.map(item => item.collection_item_id)).size !== items.length)) return null
  return { target, items, ...(target === 'binder' ? destination.id
    ? { binder_id: Number(destination.id) }
    : { new_binder: { name: destination.name.trim(), binder_type: destination.binder_type } } : {}) }
}
