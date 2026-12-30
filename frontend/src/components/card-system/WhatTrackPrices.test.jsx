import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import CardPriceDetails from './CardPriceDetails'

vi.mock('../../contexts/SettingsContext', () => ({
  useSettings: () => ({
    t: key => key,
    formatPrice: value => `EUR ${Number(value).toFixed(2)}`,
    formatUsdPrice: value => `USD ${Number(value).toFixed(2)}`,
    pricePrimary: 'trend',
    pricePrimaryField: 'price_trend',
  }),
}))

const card = { id: 'swsh12-138_en', name: 'Lugia V', number: '138', price_trend: 16.23 }
const answer = {
  status: 'ok',
  currency: 'GBP',
  prices: [
    { variant: 'Holo', amount: 1234.5, basis: 'uk_sales' },
    { variant: 'Reverse Holo', amount: 2, basis: 'estimate' },
  ],
}

function render({ configured = true, prices, cardProps = {} } = {}) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  queryClient.setQueryData(['whattrack-configuration'], { configured })
  if (prices) queryClient.setQueryData(['uk-prices', card.id], prices)
  return renderToStaticMarkup(createElement(
    QueryClientProvider,
    { client: queryClient },
    createElement(CardPriceDetails, { card: { ...card, ...cardProps } }),
  ))
}

describe('WhatTrackPrices', () => {
  it('shows each price in pounds, says what it rests on, and links the source', () => {
    const markup = render({ prices: answer })
    expect(markup).toContain('data-price-source="whattrack"')
    expect(markup).toContain('£1,234.50')
    expect(markup).toContain('£2.00')
    expect(markup).toContain('prices.whattrackSales')
    expect(markup).toContain('prices.whattrackEstimate')
    expect(markup).toContain('href="https://whattrack.io"')
    expect(markup).toContain('EUR 16.23')
  })

  it('shows nothing without a key, without a price, or for a custom card', () => {
    for (const markup of [
      render({ configured: false, prices: answer }),
      render({ prices: { status: 'ok', prices: [] } }),
      render(),
      render({ prices: answer, cardProps: { is_custom: true } }),
    ]) {
      expect(markup).not.toContain('whattrack')
      expect(markup).toContain('EUR 16.23')
    }
  })

  it('says why prices are missing when the key or the limit is the reason', () => {
    expect(render({ prices: { status: 'invalid_key', prices: [] } })).toContain('prices.whattrackInvalidKey')
    expect(render({ prices: { status: 'limit_reached', prices: [] } })).toContain('prices.whattrackLimitReached')
  })
})
