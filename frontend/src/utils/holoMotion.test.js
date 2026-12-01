import { afterEach, expect, it, vi } from 'vitest'
import { attachHoloMotion } from './holoMotion'

vi.mock('./holoDeviceMotion', () => ({ holoDeviceMotion: { get: () => null, subscribe: () => () => {} } }))
afterEach(() => vi.unstubAllGlobals())

it.each([[undefined, 'alpha'], ['alpha', 'alpha'], ['luminance', 'luminance']])(
  'uses revision mode %s and restores the artwork on disposal', (maskMode, expected) => {
    const reduced = Object.assign(new EventTarget(), { matches: true })
    vi.stubGlobal('window', { matchMedia: () => reduced })
    vi.stubGlobal('document', new EventTarget())
    vi.stubGlobal('cancelAnimationFrame', vi.fn())
    vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} })
    const values = new Map()
    const rotator = { style: { transform: '' } }
    const host = Object.assign(new EventTarget(), { querySelector: () => rotator })
    const art = {
      closest: () => host, setAttribute: vi.fn(), removeAttribute: vi.fn(),
      getAttribute: () => 'color: red',
      classList: { add: vi.fn(), remove: vi.fn() },
      style: { setProperty: (key, value) => values.set(key, value) },
    }
    const dispose = attachHoloMotion({ closest: () => art }, {
      foilProfile: 'sunpillar', maskUrl: 'blob:mask', foilMapUrl: 'blob:foil', maskMode,
    }, { category: 'Pokemon' }, 'interactive')
    expect(values.get('--holo-mask-mode')).toBe(expected)
    expect(art.classList.add).toHaveBeenCalledWith('pc-holo-card', 'interactive', 'masked')
    dispose()
    expect(art.setAttribute).toHaveBeenCalledWith('style', 'color: red')
    expect(art.classList.remove).toHaveBeenCalledWith('pc-holo-card', 'interactive', 'masked')
  },
)
