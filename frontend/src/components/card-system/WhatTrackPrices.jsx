import { useQuery } from '@tanstack/react-query'
import { ExternalLink } from 'lucide-react'
import { getUkPrices, getWhatTrackConfiguration } from '../../api/client'
import { useSettings } from '../../contexts/SettingsContext'

const PROBLEMS = {
  invalid_key: 'prices.whattrackInvalidKey',
  limit_reached: 'prices.whattrackLimitReached',
  unavailable: 'prices.whattrackUnavailable',
}

const formatPounds = amount => new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(amount)

// Optional UK prices, asked with the user's own key. Renders nothing without a key or
// without a price, and never feeds collection values.
export default function WhatTrackPrices({ card }) {
  const { t } = useSettings()
  const cardId = card?.card_id || (typeof card?.id === 'string' ? card.id : null)
  const supported = Boolean(cardId) && !card?.is_custom
  const { data: configuration } = useQuery({
    queryKey: ['whattrack-configuration'],
    queryFn: getWhatTrackConfiguration,
    enabled: supported,
    staleTime: 5 * 60 * 1000,
    retry: false,
  })
  const configured = configuration?.configured === true
  const { data } = useQuery({
    queryKey: ['uk-prices', cardId],
    queryFn: () => getUkPrices(cardId),
    enabled: supported && configured,
    // A reached limit or an outage should be asked again the next time a card is opened.
    staleTime: query => (query.state.data?.status === 'ok' ? 5 * 60 * 1000 : 0),
    retry: false,
  })

  if (!supported || !configured || !data) return null
  const prices = Array.isArray(data.prices) ? data.prices : []
  const problem = PROBLEMS[data.status]
  if (prices.length === 0 && !problem) return null

  return (
    <div className="bg-bg-card rounded-xl p-3 space-y-2" data-price-source="whattrack">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <p className="text-xs text-text-muted font-medium uppercase tracking-wide">{t('prices.whattrackTitle')}</p>
        <a
          href="https://whattrack.io"
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 text-xs text-text-secondary hover:underline"
        >
          {t('prices.whattrackSource')}
          <ExternalLink size={12} />
        </a>
      </div>
      {problem ? (
        <p className="text-xs text-text-muted">{t(problem)}</p>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
          {prices.map(({ variant, amount, basis }) => (
            <div key={variant}>
              <span className="text-text-muted block">{t(`variants.${variant}`)}</span>
              <span className="font-bold text-text-primary">{formatPounds(amount)}</span>
              <span className="text-[10px] text-text-muted block">
                {basis === 'uk_sales' ? t('prices.whattrackSales') : t('prices.whattrackEstimate')}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
