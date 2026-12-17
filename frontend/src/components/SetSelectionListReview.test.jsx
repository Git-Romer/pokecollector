import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SetSelectionListReview from './SetSelectionListReview'

const state = vi.hoisted(() => ({ destination: 'new', type: 'wishlist', collection: [], assigned: [] }))
vi.mock('react', async original => {
  const actual = await original()
  return { ...actual, useState: initial => actual.useState(initial === 'choose' ? state.destination : initial === 'wishlist' ? state.type : initial) }
})
vi.mock('./CardImage', () => ({ default: () => null }))
vi.mock('./ui/Modal', () => ({ default: ({ children }) => <section>{children}</section> }))
vi.mock('@tanstack/react-query', () => ({ useQuery: ({ queryKey }) => ({ data: queryKey[0] === 'binders' ? [{ id: 7, name: 'Existing', binder_type: 'collection' }] : queryKey[0] === 'set-selection-copies' ? state.collection : { cards: state.assigned } }) }))
const render = (target = 'binder') => renderToStaticMarkup(<SetSelectionListReview cards={[{ id: 'a', name: 'Pineco', number: '001' }]} set={{ id: 'sv01_en', name: 'My set' }} target={target} t={key => key} onClose={() => {}} onFinished={() => {}} />)
beforeEach(() => Object.assign(state, { destination: 'new', type: 'wishlist', collection: [], assigned: [] }))

describe('set selection list review', () => {
  it('starts with a binder chooser, not an open creation form', () => {
    state.destination = 'choose'
    const html = render()
    expect(html).toContain('setSelection.chooseBinder')
    expect(html).toContain('Existing')
    expect(html).not.toContain('value="My set"')
    expect(html).toMatch(/disabled="">setSelection.addToBinder/)
    expect(html).not.toContain('<select')
  })
  it('defaults to a planned binder and suggests the set name', () => {
    const html = render()
    expect(html).toContain('value="My set"')
    expect(html).toMatch(/aria-pressed="true"[^>]*>.*?setSelection.plannedShort/)
    expect(html).not.toContain('Owned copy:')
  })
  it('does not request owned-copy choices for the global wishlist', () => {
    const html = render('wishlist')
    expect(html).not.toContain('<select')
    expect(html).not.toContain('setSelection.noOwnedCopy')
    expect(html).toContain('setSelection.toWishlist')
  })
  it('explains unavailable ownership and disables submission until a copy is chosen', () => {
    state.type = 'collection'
    const html = render()
    expect(html).toContain('setSelection.noOwnedCopy')
    expect(html).toMatch(/disabled="">setSelection.addCount/)
  })
  it('shows already assigned copies without offering to add them again', () => {
    state.destination = '7'
    state.collection = [{ id: 8, card_id: 'a', available_quantity: 0, variant: 'Normal' }, { id: 9, card_id: 'a', available_quantity: 0, variant: 'Holo' }]
    state.assigned = [{ collection_item_id: 8 }]
    const html = render()
    expect(html).toContain('Normal')
    expect(html).toContain('setSelection.existingCopy')
    expect(html).toMatch(/disabled=""[^>]*>[^]*?Normal/)
    expect(html).toMatch(/disabled=""[^>]*>.*?Holo/)
    expect(html).toMatch(/disabled="">setSelection.addCount/)
  })
})
