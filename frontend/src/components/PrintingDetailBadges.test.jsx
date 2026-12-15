import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import PrintingDetailBadges from './PrintingDetailBadges'
it('renders the mapped label with a trailing four-point yellow sparkle, never stars custom names', () => {
  const mapped = renderToStaticMarkup(<PrintingDetailBadges details={[{name:'Holo · Cosmos',value:'@holo/cosmos',effect_key:'cosmos'}]} />)
  const custom = renderToStaticMarkup(<PrintingDetailBadges details={[{name:'Holo · Cosmos'}]} />)
  expect(mapped).toContain('data-printing-effect="cosmos"')
  expect(mapped.indexOf('Holo · Cosmos')).toBeLessThan(mapped.indexOf('<svg'))
  expect(custom).not.toContain('<svg')
  expect(custom).not.toContain('inline-flex items-center gap-1')
})
