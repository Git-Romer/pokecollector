// Presentation only: keep the original requirement identities for edits/removal.
export function groupPlannedEntries(entries) {
  const groups = new Map()
  for (const entry of entries) {
    const key = entry.card_id || entry.id
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(entry)
  }
  return [...groups.values()].map(requirements => ({
    ...requirements[0],
    finish_requirements: requirements,
    required_quantity: requirements.reduce((sum, entry) => sum + (entry.required_quantity || 1), 0),
    owned_quantity: requirements.reduce((sum, entry) => sum + Math.min(entry.owned_quantity || 0, entry.required_quantity || 1), 0),
    ...(requirements.some(entry => entry.available_quantity !== undefined) ? { available_quantity: requirements.reduce((sum, entry) => sum + Math.min(entry.available_quantity || 0, entry.required_quantity || 1), 0) } : {}),
    missing_quantity: requirements.reduce((sum, entry) => sum + (entry.missing_quantity ?? entry.shortage ?? 0), 0),
  }))
}
