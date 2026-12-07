import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import BinderIcon from './BinderIcon'

describe('binder icon', () => {
  it('uses the owner-selected Pokemon sprite', () => {
    const html = renderToStaticMarkup(<BinderIcon binder={{ icon_pokemon_id: 25, color: '#123456' }} />)
    expect(html).toContain('/animated/25.gif')
    expect(html).not.toContain('lucide-book-open')
  })
  it('uses a coloured book when no custom icon was selected', () => {
    const html = renderToStaticMarkup(<BinderIcon binder={{ color: '#123456' }} />)
    expect(html).toContain('lucide-book-open')
    expect(html).toContain('color:#123456')
  })
})
