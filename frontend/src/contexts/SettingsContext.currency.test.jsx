import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'

vi.mock('./AuthContext', () => ({
  useAuth: () => ({ user: { id: 17 }, loading: false, multiUser: false }),
}))

import { SettingsProvider, useSettings } from './SettingsContext'

function CurrencyProbe() {
  const { currency, formatPrice, formatUsdPrice, settings } = useSettings()
  return createElement(
    'span',
    null,
    `${currency}|${formatPrice(10)}|${formatUsdPrice(5)}|holo:${settings.holo_effects_enabled}|offline:${settings.offline_collection_enabled}`,
  )
}

describe('SettingsContext selected-currency fallback', () => {
  it('keeps the saved currency selected and never labels unconverted values as EUR or USD', () => {
    vi.stubGlobal('localStorage', {
      getItem: (key) => (key === 'app_currency' ? 'DKK' : null),
    })

    const markup = renderToStaticMarkup(createElement(
      SettingsProvider,
      null,
      createElement(CurrencyProbe),
    ))

    expect(markup).toContain('DKK')
    expect(markup.match(/Unavailable \(DKK\)/g)).toHaveLength(2)
    expect(markup).not.toContain('EUR')
    expect(markup).not.toContain('USD')
    expect(markup).not.toContain('€')
    expect(markup).not.toContain('$')
    expect(markup).toContain('holo:true')
    expect(markup).toContain('offline:false')
    vi.unstubAllGlobals()
  })
  it('preserves a saved explicit Holo opt-out in the per-user offline cache', () => {
    vi.stubGlobal('localStorage', {
      getItem: key => key === 'pc.settings.cache' ? JSON.stringify({
        v: 1, users: { '17': { settings: { holo_effects_enabled: 'false' } } },
      }) : null,
    })
    const markup = renderToStaticMarkup(createElement(SettingsProvider, null, createElement(CurrencyProbe)))
    expect(markup).toContain('holo:false')
    vi.unstubAllGlobals()
  })

})
