import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SetDetail from './SetDetail'

const state = vi.hoisted(() => ({ field: 'price_trend', cards: [], sort: 'number' }))
vi.mock('react', async importOriginal => {
  const actual = await importOriginal()
  return { ...actual, useState: initial => actual.useState(initial === 'number' ? state.sort : initial) }
})
vi.mock('react-router-dom', async importOriginal => ({ ...await importOriginal(), useParams: () => ({ setId: 'sv01' }) }))
vi.mock('../hooks/useListScrollRestoration', () => ({ useDetailBackNavigation: () => vi.fn() }))
vi.mock('../contexts/SettingsContext', () => ({ useSettings: () => ({ t: key => key, pricePrimaryField: state.field, formatPrice: value => `EUR ${Number(value).toFixed(2)}` }) }))
vi.mock('@tanstack/react-query', async importOriginal => ({
  ...await importOriginal(),
  useQuery: ({ queryKey }) => ({ data: queryKey[0] === 'set-checklist' ? { set: { name: 'Test set', lang: 'de' }, cards: state.cards, owned_count: 0, total_count: state.cards.length, progress: 0 } : [] }),
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
  useMutation: () => ({ mutate: vi.fn() }),
}))
vi.mock('../components/WindowedCardGrid', () => ({ default: ({ items, renderItem }) => <div>{items.map(renderItem)}</div> }))
vi.mock('../components/card-system', () => ({ CardDisplay: ({ card, price }) => <span data-card={card.id}>{price}</span>, CardLegend: () => null }))

const renderSet = () => renderToStaticMarkup(<SetDetail />)
beforeEach(() => {
  state.field = 'price_trend'
  state.sort = 'number'
  state.cards = [{ id: 'a', name: 'Cosima', number: '252', lang: 'de', variants_normal: false, variants_holo: true, price_trend: 4.67, price_market: 5.5, price_trend_holo: 3.2, price_market_holo: 6 }]
})

describe('set card pricing', () => {
  it('uses the selected Trend price, not a higher average or reverse price', () => {
    expect(renderSet()).toContain('data-card="a">EUR 4.67</span>')
  })

  it.each(['price_market', 'price_low', 'price_avg1', 'price_avg7', 'price_avg30'])('uses %s even when another category is higher', field => {
    state.field = field
    state.cards[0][field] = 1.23
    expect(renderSet()).toContain('data-card="a">EUR 1.23</span>')
  })

  it.each(['price_asc', 'price_desc'])('sorts by the displayed configured price for %s', sort => {
    state.sort = sort
    state.cards.push({ id: 'b', number: '253', lang: 'de', price_trend: 5, price_market: 1 })
    const html = renderSet()
    expect(html.indexOf('data-card="a"') < html.indexOf('data-card="b"')).toBe(sort === 'price_asc')
  })

  it('uses the default reverse variant rather than a different higher quote', () => {
    Object.assign(state.cards[0], { variants_holo: false, variants_reverse: true })
    expect(renderSet()).toContain('data-card="a">EUR 3.20</span>')
  })

  it('uses the shared average fallback when the selected quote is missing', () => {
    state.cards[0].price_trend = null
    expect(renderSet()).toContain('data-card="a">EUR 5.50</span>')
  })

  it('supports converted TCGPlayer prices for eligible cards', () => {
    state.cards = [{ id: 'a', lang: 'en', variants_normal: false, variants_holo: true, price_tcg_holo_market: 10, price_tcg_usd_to_eur: 0.9 }]
    expect(renderSet()).toContain('data-card="a">EUR 9.00</span>')
  })

  it('leaves unpriced cards without a displayed quote', () => {
    state.cards = [{ id: 'a', lang: 'de' }]
    expect(renderSet()).toContain('data-card="a"></span>')
  })
})
