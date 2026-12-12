// Only same-origin card proxy paths receive the application bearer token.
// Fetching a Blob lets <img> render private artwork without tokens in URLs,
// cookies, logs or referrers. The owner releases each temporary object URL.
export const isCardImageProxy = (src) => typeof src === 'string'
  && /^\/api\/images\/card\/[^/?#]+\/(?:small|large)(?:\?[^#]*)?$/.test(src)

export async function loadCardImage(src, {
  token,
  signal,
  fetchImpl = globalThis.fetch,
  objectUrls = URL,
} = {}) {
  if (!isCardImageProxy(src)) return { src, release() {} }
  const response = await fetchImpl(src, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    credentials: 'same-origin',
    signal,
  })
  if (!response.ok) throw new Error('Artwork unavailable')
  const blob = await response.blob()
  signal?.throwIfAborted()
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
