import { useEffect, useRef } from 'react'

// Paint only the progress mask, not the complete card/Holo tree, on each frame.
// A new target continues from the currently displayed fraction in either direction.
export default function useArtworkCompletion(target, ready) {
  const maskRef = useRef(null)
  const displayed = useRef(0)

  useEffect(() => {
    const node = maskRef.current
    if (!node || target === undefined) return
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    let frame
    const paint = value => {
      displayed.current = value
      node.style.setProperty('--card-missing-boundary', `${(1 - value) * 100}%`)
      // Shrink the feather near the endpoints, leaving no colour at zero and
      // no residual grey at full completion, without a discrete mask swap.
      node.style.setProperty('--card-progress-feather', `${Math.min(6, value * 100, (1 - value) * 100)}%`)
    }
    const start = () => {
      cancelAnimationFrame(frame)
      if (motion.matches) { paint(target); return }
      if (!ready || displayed.current === target) return
      const from = displayed.current
      let began
      const tick = time => {
        began ??= time
        const elapsed = Math.min(1, (time - began) / 800)
        paint(elapsed === 1 ? target : from + (target - from) * (1 - (1 - elapsed) ** 3))
        if (elapsed < 1) frame = requestAnimationFrame(tick)
      }
      frame = requestAnimationFrame(tick)
    }
    start()
    motion.addEventListener('change', start)
    return () => {
      cancelAnimationFrame(frame)
      motion.removeEventListener('change', start)
    }
  }, [target, ready])

  return maskRef
}
