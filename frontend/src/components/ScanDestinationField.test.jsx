import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { ScanDestinationField, ScanDestinationSummary } from './ScanDestinationField'

vi.mock('../contexts/SettingsContext', () => ({
  useSettings: () => ({
    t: key => (key === 'scanner.destinationSummary' ? 'Filing into {name}' : key),
  }),
}))

const lists = [
  { id: 1, name: 'Trade Binder', binder_type: 'collection' },
  { id: 2, name: 'Modern Core', binder_type: 'physical_deck' },
  { id: 3, name: 'Wanted', binder_type: 'wishlist' },
  { id: 4, name: 'Planned Deck', binder_type: 'deck' },
]

const render = props => renderToStaticMarkup(createElement(ScanDestinationField, {
  id: 'destination',
  binders: lists,
  value: '',
  onChange: () => {},
  ...props,
}))

describe('ScanDestinationField', () => {
  it('offers only the lists that can hold exact owned copies', () => {
    const markup = render()

    expect(markup).toContain('Trade Binder')
    expect(markup).toContain('Modern Core')
    expect(markup).not.toContain('Wanted')
    expect(markup).not.toContain('Planned Deck')
    expect(markup).toContain('scanner.destinationBinders')
    expect(markup).toContain('scanner.destinationRealDecks')
  })

  it('is disabled with an explanation when the user has no Binder or Real Deck', () => {
    const markup = render({ binders: lists.slice(2) })

    expect(markup).toContain('disabled=""')
    expect(markup).toContain('scanner.destinationEmpty')
  })

  it('keeps the collection-only choice as the default option', () => {
    const markup = render()

    expect(markup).toContain('<option value=""')
    expect(markup).toContain('scanner.destinationNone')
  })

  it('summarises the chosen list and says so when none is chosen', () => {
    expect(renderToStaticMarkup(createElement(ScanDestinationSummary, { binder: null })))
      .toContain('scanner.destinationSummaryNone')
    expect(renderToStaticMarkup(createElement(ScanDestinationSummary, { binder: lists[0] })))
      .toContain('Filing into Trade Binder')
  })
})
