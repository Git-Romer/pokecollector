import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from './holo-preview'
import { holoDeviceMotion } from './utils/holoDeviceMotion'

vi.mock('./utils/holoMotion', () => ({ attachHoloMotion: vi.fn(() => vi.fn()) }))
vi.mock('./utils/holoDeviceMotion', () => ({ holoDeviceMotion: { start: vi.fn() } }))

function element() {
  return { dataset: {}, append: vi.fn(), replaceChildren: vi.fn(), setAttribute: vi.fn(), remove: vi.fn() }
}
let reduced, stop
beforeEach(() => {
  reduced = new EventTarget()
  reduced.matches = false
  stop = vi.fn()
  holoDeviceMotion.start.mockReset().mockReturnValue(stop)
  vi.stubGlobal('document', { createElement: element })
  vi.stubGlobal('window', { matchMedia: () => reduced })
})
afterEach(() => vi.unstubAllGlobals())
const options = { imageUrl: '/card.png', effect: { maskUrl: '/mask.png', foilMapUrl: '/foil.png' }, card: {}, mode: 'interactive' }

describe('public preview device motion lifecycle', () => {
  it('starts the shared phone controller and stops it when the preview closes', () => {
    const close = mount(element(), options)
    try { expect(holoDeviceMotion.start).toHaveBeenCalledTimes(1) }
    finally { close() }
    expect(stop).toHaveBeenCalledTimes(1)
  })
  it('does not request sensors for a preview without an effect', () => {
    const close = mount(element(), { ...options, effect: null })
    try { expect(holoDeviceMotion.start).not.toHaveBeenCalled() }
    finally { close() }
  })
  it('tracks reduced-motion changes and removes its listener on close', () => {
    reduced.matches = true
    const close = mount(element(), options)
    try {
      expect(holoDeviceMotion.start).not.toHaveBeenCalled()
      reduced.matches = false; reduced.dispatchEvent(new Event('change'))
      expect(holoDeviceMotion.start).toHaveBeenCalledTimes(1)
      reduced.matches = true; reduced.dispatchEvent(new Event('change'))
      expect(stop).toHaveBeenCalledTimes(1)
      reduced.matches = false; reduced.dispatchEvent(new Event('change'))
      expect(holoDeviceMotion.start).toHaveBeenCalledTimes(2)
    } finally { close() }
    expect(stop).toHaveBeenCalledTimes(2)
    reduced.dispatchEvent(new Event('change'))
    expect(holoDeviceMotion.start).toHaveBeenCalledTimes(2)
  })
})
