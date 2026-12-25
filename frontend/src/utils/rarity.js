// The server ranks rarities from common to rare (rarity_rank). Cards without a
// known rarity stay last in both directions, and names order cards in a tie.
export function compareRarity(left, right, order = 'asc') {
  const a = left?.rarity_rank
  const b = right?.rarity_rank
  const byName = () => (left?.name || '').localeCompare(right?.name || '')
  if (a == null || b == null) return (a == null) - (b == null) || byName()
  return (order === 'desc' ? b - a : a - b) || byName()
}
