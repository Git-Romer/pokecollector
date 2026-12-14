import { useEffect, useState } from 'react'
import { isCardImageProxy, loadCardImage } from '../utils/authenticatedCardImage'

export function useCardImageSource(src, enabled = true) {
  const token = typeof window === 'undefined' ? null : window.localStorage.getItem('token')
  const authenticatedProxy = isCardImageProxy(src)
  const [result, setResult] = useState(null)

  useEffect(() => {
    if (!enabled || !authenticatedProxy) return undefined
    const controller = new AbortController()
    let resource
    loadCardImage(src, { token, signal: controller.signal }).then(image => {
      if (controller.signal.aborted) { image.release(); return }
      resource = image
      setResult({ source: src, token, src: image.src, resource: image, failed: false })
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ source: src, token, src: null, failed: true })
    })
    return () => {
      controller.abort()
      resource?.release()
    }
  }, [src, token, enabled, authenticatedProxy])

  if (!authenticatedProxy) return { src, failed: false }
  if (!enabled || result?.source !== src || result?.token !== token) return { src: null, failed: false }
  if (!result.failed && !result.resource.active) return { src: null, failed: false }
  return result
}
