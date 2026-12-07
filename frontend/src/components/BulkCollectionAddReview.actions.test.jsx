import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import BulkCollectionAddReview from './BulkCollectionAddReview'

vi.mock('./ui/Modal', () => ({ default: ({ children }) => <section>{children}</section> }))
vi.mock('./CardImage', () => ({ default: () => null }))
const render = (onSelectTarget) => renderToStaticMarkup(<BulkCollectionAddReview cards={[{ id: 'a', name: 'Test card', variants_normal: true }]} lang="en" t={key => key} onSelectTarget={onSelectTarget} />)

describe('review selected destination actions', () => {
  it('keeps collection as the default with alternatives hidden behind the arrow', () => {
    const html = render(() => {})
    expect(html).toContain('setSelection.toCollection')
    expect(html).toContain('aria-haspopup="menu"')
    expect(html).toContain('aria-expanded="false"')
    expect(html).not.toContain('role="menuitem"')
    expect(html).not.toContain('setSelection.toBinder')
    expect(html).not.toContain('setSelection.toWishlist')
  })
  it('does not add destination controls to other callers', () => {
    expect(render()).not.toContain('aria-haspopup')
  })
})
