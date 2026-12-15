import { getHoloEffectForCard } from '../utils/holoEffects'
import { getCardVariantEffectType } from '../utils/cardVariantEffect'
import { HOLO_COLLECTION_CACHE } from './holoCache'
import { mappedPrintingDetail } from '../utils/printingDetails'

// Pin only the owner's official collection printings, not the whole public library.
// This is an exported client operation over the existing offline-manifest and public
// Holo APIs; no server-side download job or private data enters the public cache.
export async function downloadCollectionHoloEffects(items, {
  cachesImpl = globalThis.caches, fetchImpl = globalThis.fetch?.bind(globalThis),
  signal, isCurrentUser = () => true, storage = globalThis.navigator?.storage,
  onProgress = () => {}, baseUrl,
} = {}) {
  const candidates = new Map()
  for (const item of items) {
    const card = item.card
    const type = getCardVariantEffectType(item)
    if (!card || card.is_custom || !card.tcg_card_id || !card.lang || !card.images_large
      || !['holo', 'reverse'].includes(type)) continue
    const id = card.card_id || card.id
    if (!id) continue
    const variant = type === 'holo' ? 'Holo' : 'Reverse Holo'
    const selection = JSON.stringify(mappedPrintingDetail(item.printing_details).sort())
    candidates.set(`${id}:${card.lang}:${variant}:${selection}`, { card, variant, id, printingDetails: item.printing_details })
  }
  let completed = 0, available = 0
  for (const { card, variant, id, printingDetails } of candidates.values()) {
    signal?.throwIfAborted()
    if (!isCurrentUser()) throw new Error('account_changed')
    const estimate = await storage?.estimate?.()
    if (Number.isFinite(estimate?.quota) && Number.isFinite(estimate?.usage)
      && estimate.quota - estimate.usage < 32 * 1024 * 1024) throw new Error('storage_low')
    const effect = await getHoloEffectForCard(card, {
      enabled: true, variant, printingDetails, imageUrl: `/api/images/card/${encodeURIComponent(id)}/large`,
      cachesImpl, cacheName: HOLO_COLLECTION_CACHE, requirePersistence: true,
      canPersist: () => !signal?.aborted && isCurrentUser(), signal, fetchImpl,
      ...(baseUrl === undefined ? {} : { baseUrl }),
      // Download verified bytes, not throwaway blob URLs that need revoking.
      createObjectURL: () => 'offline:verified',
    })
    signal?.throwIfAborted()
    if (!isCurrentUser()) throw new Error('account_changed')
    completed += 1
    if (effect) available += 1
    onProgress({ completed, total: candidates.size, available })
  }
  return { completed, total: candidates.size, available }
}
