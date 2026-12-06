import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CardSearch from './CardSearch'

const state = vi.hoisted(() => ({ primary: 'trend', card: {} }))
vi.mock('react-router-dom', async importOriginal => ({
  ...await importOriginal(),
  useLocation: () => ({ pathname: '/search', search: '?q=Cosima&lang=de' }),
  useNavigate: () => vi.fn(),
  useSearchParams: () => [new URLSearchParams('q=Cosima&lang=de'), vi.fn()],
}))
vi.mock('../components/UnifiedCardScanner', () => ({ default: () => null }))
vi.mock('../contexts/SettingsContext', () => ({
  useSettings: () => ({
    settings: { language: 'de' }, t: key => key,
    formatPrice: value => `EUR ${Number(value).toFixed(2)}`,
    pricePrimary: state.primary,
    pricePrimaryField: ({ trend: 'price_trend', avg: 'price_market', avg7: 'price_avg7', low: 'price_low' })[state.primary],
  }),
}))
vi.mock('@tanstack/react-query', async importOriginal => ({
  ...await importOriginal(),
  useQuery: ({ queryKey }) => queryKey[0] === 'card-search'
    ? { data: { data: [state.card], total_count: 1 }, isLoading: false }
    : { data: [] },
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
  useMutation: () => ({ mutate: vi.fn() }),
}))
vi.mock('../hooks/useVisibleTcgdexLanguages', () => ({ useVisibleTcgdexLanguages: () => [{ code: 'de' }] }))
vi.mock('../components/WindowedCardGrid', () => ({ default: ({ items, renderItem }) => <div>{items.map(renderItem)}</div> }))
vi.mock('../components/card-system', () => ({
  CardDisplay: ({ price }) => <span data-testid="search-price">{price}</span>,
  CardLegend: () => null,
}))

function renderSearch() {
  return renderToStaticMarkup(<CardSearch />)
}

beforeEach(() => {
  state.primary = 'trend'
  state.card = { id: 'sv01-252', name: 'Cosima', lang: 'de', price_market: 4.37, price_trend: 4.67 }
})

describe('search result pricing', () => {
  it('uses the configured Trend price instead of the average in issue #491', () => {
    expect(renderSearch()).toContain('data-testid="search-price">EUR 4.67</span>')
  })

  it.each([['avg', 'price_market'], ['avg7', 'price_avg7'], ['low', 'price_low']])('uses the configured %s price', (primary, field) => {
    state.primary = primary
    state.card[field] = 2.34
    expect(renderSearch()).toContain('data-testid="search-price">EUR 2.34</span>')
  })

  it('falls back to average when the selected price is missing', () => {
    state.card.price_trend = null
    expect(renderSearch()).toContain('data-testid="search-price">EUR 4.37</span>')
  })

  it('uses the same default reverse variant as the detail dialog', () => {
    Object.assign(state.card, { variants_normal: false, variants_holo: false, variants_reverse: true, price_trend_holo: 8.76 })
    expect(renderSearch()).toContain('data-testid="search-price">EUR 8.76</span>')
  })

  it('uses converted TCGPlayer pricing for an English holo-only card', () => {
    state.card = { id: 'test', lang: 'en', variants_normal: false, variants_holo: true, price_tcg_holo_market: 10, price_tcg_usd_to_eur: 0.9 }
    expect(renderSearch()).toContain('data-testid="search-price">EUR 9.00</span>')
  })

  it('does not show a price when no eligible quote exists', () => {
    state.card = { id: 'test', lang: 'de', price_tcg_holo_market: 10, price_tcg_usd_to_eur: 0.9 }
    expect(renderSearch()).toContain('data-testid="search-price"></span>')
  })
})
