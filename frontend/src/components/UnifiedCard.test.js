import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import {
  CardArtworkFrame,
  CardCaption,
  CompactCardArtwork,
  getCardFallbackKinds,
  getCardSetNumber,
  getFallbackBorderGradient,
  handleKeyboardActivation,
  shouldDimUnownedCard,
  withCollectionItemState,
} from './UnifiedCard'

vi.mock('@tanstack/react-query', async importOriginal => {
  const actual = await importOriginal()
  return { ...actual, useQuery: () => ({ data: null }) }
})

vi.mock('../contexts/SettingsContext', () => ({
  useSettings: () => ({
    t: key => key,
  }),
}))

describe('CardCaption', () => {
  it('keeps the title and metadata in separate fixed rows with an ellipsis-ready title', () => {
    const markup = renderToStaticMarkup(createElement(CardCaption, {
      card: { name: 'A very long Pokémon card name' },
      setNumber: 'PBL 096',
      price: '€12.34',
    }))

    expect(markup).toContain('class="unified-card-caption-name"')
    expect(markup).toContain('title="A very long Pokémon card name"')
    expect(markup).toContain('PBL 096')
    expect(markup).toContain('€12.34')
  })

  it('renders caption-shaped loading placeholders while artwork is loading', () => {
    const markup = renderToStaticMarkup(createElement(CardCaption, {
      card: { name: 'Pikachu' },
      loading: true,
    }))

    expect(markup.match(/unified-card-caption-skeleton/g)).toHaveLength(2)
    expect(markup).not.toContain('Pikachu')
  })

  it('can place a contextual status at the right edge of the name row', () => {
    const markup = renderToStaticMarkup(createElement(CardCaption, {
      card: { name: 'Pikachu' },
      captionAccessory: createElement('span', { 'aria-label': 'Progress: 0/1' }, '0/1'),
    }))

    expect(markup).toContain('ml-auto flex shrink-0 items-center')
    expect(markup).toContain('aria-label="Progress: 0/1"')
  })

  it('keeps the custom marker off the narrow caption row', () => {
    const markup = renderToStaticMarkup(createElement(CardCaption, {
      card: { name: 'Manual Pikachu', is_custom: true },
    }))

    expect(markup).not.toContain('Custom')
  })
})

describe('CompactCardArtwork', () => {
  it('uses the shared compact frame and contains the full artwork', () => {
    const markup = renderToStaticMarkup(createElement(CompactCardArtwork, {
      card: { id: 'sv8-001', name: 'Pikachu' },
      image: 'https://example.test/pikachu.webp',
      alt: 'Pikachu',
    }))

    expect(markup).toContain('unified-card-compact-artwork')
    expect(markup).toContain('unified-card-frame-thumbnail')
    expect(markup).toContain('object-contain')
  })
})

describe('CardArtworkFrame', () => {
  it.each([0, 0.5, -1, 1, 2])('starts opt-in completion %s grey with a persistent animation mask', completionFraction => {
    const markup = renderToStaticMarkup(createElement(CardArtworkFrame, {
      card: { id: 'sv8-001', name: 'Pikachu' },
      completionFraction,
      dimmed: true,
    }))
    expect(markup).not.toContain('unified-card-missing-overlay')
    expect(markup).toContain('unified-card-progress-grayscale')
    expect(markup).toContain('--card-missing-boundary:100%')
    expect(markup).toContain('--card-progress-feather:0%')
  })

  it.each([undefined, NaN, Infinity])('preserves binary dimming without valid completion (%s)', completionFraction => {
    const markup = renderToStaticMarkup(createElement(CardArtworkFrame, {
      card: { id: 'sv8-001', name: 'Pikachu' },
      completionFraction,
      dimmed: true,
    }))
    expect(markup).toContain('unified-card-missing-overlay')
    expect(markup).not.toContain('unified-card-progress-grayscale')
    expect(markup).not.toContain('data-completion-fraction')
  })

  it('renders selected state with a font-independent check icon', () => {
    const markup = renderToStaticMarkup(createElement(CardArtworkFrame, {
      card: { id: 'sv8-001', name: 'Pikachu' },
      image: 'https://example.test/pikachu.webp',
      selected: true,
    }))

    expect(markup).toContain('unified-card-selection')
    expect(markup).toContain('lucide-check')
  })

  it('marks unavailable artwork as disabled and removes it from keyboard order', () => {
    const markup = renderToStaticMarkup(createElement(CardArtworkFrame, {
      card: { id: 'sv8-001', name: 'Pikachu' },
      image: 'https://example.test/pikachu.webp',
      interactive: true,
      unavailableReason: 'Already assigned',
    }))

    expect(markup).toContain('aria-disabled="true"')
    expect(markup).not.toContain('tabindex="0"')
  })
})

describe('handleKeyboardActivation', () => {
  it.each(['Enter', ' '])('activates the frame with %s', (key) => {
    const onClick = vi.fn()
    const currentTarget = {}
    const event = { key, target: currentTarget, currentTarget, preventDefault: vi.fn() }

    expect(handleKeyboardActivation(event, onClick)).toBe(true)
    expect(event.preventDefault).toHaveBeenCalledOnce()
    expect(onClick).toHaveBeenCalledWith(event)
  })

  it('ignores keyboard events from nested action buttons', () => {
    const onClick = vi.fn()
    const event = { key: 'Enter', target: {}, currentTarget: {}, preventDefault: vi.fn() }

    expect(handleKeyboardActivation(event, onClick)).toBe(false)
    expect(event.preventDefault).not.toHaveBeenCalled()
    expect(onClick).not.toHaveBeenCalled()
  })
})

describe('getCardFallbackKinds', () => {
  it('reuses the price border for an eligible marketplace fallback, not recovered Cardmarket prices', () => {
    const card = { lang: 'de', tcgplayer_fallback_allowed: true, price_tcg_normal_market: 4, price_tcg_usd_to_eur: 0.9 }
    expect(getCardFallbackKinds(card)).toEqual(['price'])
    expect(getCardFallbackKinds({ ...card, tcgplayer_fallback_allowed: false })).toEqual([])
    expect(getCardFallbackKinds({ ...card, price_trend: 2 })).toEqual([])
    expect(getCardFallbackKinds({ ...card, price_tcg_usd_to_eur: null })).toEqual([])
    const firstEdition = { lang: 'en', price_tcg_first_edition_market: 8, price_tcg_usd_to_eur: 0.9, owned_variants: [{ variant: 'First Edition', quantity: 1 }] }
    expect(getCardFallbackKinds(firstEdition)).toEqual(['price'])
  })

  it('returns fallback kinds in a stable order', () => {
    expect(getCardFallbackKinds({
      price_source_lang: 'en',
      image_source_lang: 'de',
      data_source_lang: 'fr',
      custom_image_url: 'https://example.test/card.webp',
    })).toEqual(['data', 'price', 'image'])
  })

  it('uses the shared image-fallback frame for manual artwork when official artwork is missing', () => {
    expect(getCardFallbackKinds({
      custom_image_url: 'https://example.test/card.webp',
    })).toEqual(['image'])

    expect(getCardFallbackKinds({
      custom_image_url: 'https://example.test/card.webp',
      images_small: 'https://example.test/official.webp',
    })).toEqual([])
  })

  it('accepts a privacy-safe manual fallback signal from public APIs', () => {
    expect(getCardFallbackKinds({
      image: '/api/images/card/custom/small',
      has_custom_image_fallback: true,
    })).toEqual(['image'])
  })
})

describe('getFallbackBorderGradient', () => {
  it('uses one solid color for a single fallback', () => {
    expect(getFallbackBorderGradient(['price'])).toBe('var(--pc-card-border-price, #f0aa38)')
  })

  it('splits two fallbacks with blended corner transitions', () => {
    const gradient = getFallbackBorderGradient(['data', 'image'])
    expect(gradient).toContain('conic-gradient(from 45deg')
    expect(gradient).toContain('#a56cff')
    expect(gradient).toContain('#55a7ff')
  })

  it('uses all three fixed fallback colors', () => {
    const gradient = getFallbackBorderGradient(['data', 'price', 'image'])
    expect(gradient).toContain('#a56cff')
    expect(gradient).toContain('#f0aa38')
    expect(gradient).toContain('#55a7ff')
  })
})

describe('getCardSetNumber', () => {
  it('prefers the set abbreviation and local card number', () => {
    expect(getCardSetNumber({
      set: { id: 'me05', abbreviation: 'pbl' },
      localId: '096',
    })).toBe('PBL 096')
  })

  it('collapses cleanly when catalogue metadata is incomplete', () => {
    expect(getCardSetNumber({ number: '12' })).toBe('12')
    expect(getCardSetNumber({})).toBe('')
  })
})

describe('withCollectionItemState', () => {
  it('maps the collection row quantity and variant into visible card state', () => {
    expect(withCollectionItemState(
      { id: 'sv8-001', name: 'Pikachu' },
      { quantity: 2, variant: 'Reverse Holo' },
    )).toMatchObject({
      owned: true,
      owned_quantity: 2,
      owned_variants: [{ variant: 'Reverse Holo', quantity: 2 }],
    })
  })

  it('keeps a single normal copy visible as a Normal badge', () => {
    expect(withCollectionItemState(
      { id: 'sv8-001', name: 'Pikachu' },
      { quantity: 1 },
    )).toMatchObject({
      owned: true,
      owned_quantity: 1,
      owned_variants: [{ variant: 'Normal', quantity: 1 }],
    })
  })

  it('does not invent ownership for an empty collection row', () => {
    expect(withCollectionItemState(
      { id: 'sv8-001', name: 'Pikachu' },
      { quantity: 0, variant: 'Holo' },
    )).toMatchObject({
      owned: false,
      owned_quantity: 0,
      owned_variants: [],
    })
  })
})

describe('shouldDimUnownedCard', () => {
  it('dims only missing cards in ownership-comparison views', () => {
    expect(shouldDimUnownedCard({ owned: false, owned_quantity: 0 }, true)).toBe(true)
    expect(shouldDimUnownedCard({ owned: true, owned_quantity: 1 }, true)).toBe(false)
    expect(shouldDimUnownedCard({ owned: false, owned_quantity: 2 }, true)).toBe(false)
    expect(shouldDimUnownedCard({ owned: false, owned_quantity: 0 }, false)).toBe(false)
  })
})
