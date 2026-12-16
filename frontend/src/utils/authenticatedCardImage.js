// Only same-origin card proxy paths receive the application bearer token.
// Fetching a Blob lets <img> render private artwork without tokens in URLs,
// cookies, logs or referrers. The owner releases each temporary object URL.
import { artworkIdentity, artworkScope, cachedArtwork, saveArtwork, forgetArtwork } from '../offline/accountArtwork'

export const isCardImageProxy = (src) => typeof src === 'string'
  && (/^\/api\/images\/card\/[^/?#]+\/(?:small|large)(?:\?[^#]*)?$/.test(src)
    || /^\/api\/images\/card-override\/[a-f0-9-]{36}(?:\?[^#]*)?$/.test(src))

export async function loadCardImage(src, {
  token,
  signal,
  fetchImpl = globalThis.fetch,
  objectUrls = URL,
} = {}) {
  if (!isCardImageProxy(src)) return { src, release() {} }
  const identity = artworkIdentity({ token })
  let scope = artworkScope({ token })
  let response
  let fromNetwork = true
  try { response = await fetchImpl(src, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    credentials: 'same-origin',
    signal,
    cache: 'no-store',
    redirect: 'manual',
  }) } catch (error) {
    signal?.throwIfAborted()
    fromNetwork = false
    response = await cachedArtwork(scope, src).catch(() => null)
    if (!response) throw error
  }
  if (response.type === 'opaqueredirect' || (response.status >= 300 && response.status < 400)) {
    // Missing artwork redirects to the card back. Never follow an auth/proxy
    // redirect with a bearer header or mistake it for an offline cache hit.
    await forgetArtwork(scope, src).catch(() => {})
    return { src: '/cardback.jpg', active: true, release() { this.active = false } }
  }
  if (!response.ok) {
    if ([401, 403, 404].includes(response.status)) await forgetArtwork(scope, src).catch(() => {})
    throw new Error('Artwork unavailable')
  }
  const blob = await response.blob()
  signal?.throwIfAborted()
  if (identity && !identity.current()) throw new Error('Artwork account changed')
  // First render can start just before settings finish enabling offline storage.
  // Attach only if that same account/session is still active, never rebind an old generation.
  if (!scope && identity?.current()) scope = artworkScope({ token })
  if (fromNetwork) await saveArtwork(scope, src, blob).catch(() => {})
  signal?.throwIfAborted()
  if (identity && !identity.current()) throw new Error('Artwork account changed')
  const objectUrl = objectUrls.createObjectURL(blob)
  let active = true
  return {
    src: objectUrl,
    get active() { return active },
    release() {
      if (!active) return
      active = false
      objectUrls.revokeObjectURL(objectUrl)
    },
  }
}
