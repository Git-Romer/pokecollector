import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, expect, it, vi } from 'vitest'
const state = vi.hoisted(() => ({ options: { data: [], isError: false, isPending: false } }))
vi.mock('@tanstack/react-query', async importOriginal => ({
  ...await importOriginal(),
  useQuery: ({ queryKey }) => queryKey[0] === 'printing-detail-options' ? state.options : { data: [] },
  useMutation: () => ({}), useQueryClient: () => ({}),
}))
vi.mock('../contexts/SettingsContext', () => ({ useSettings: () => ({ t: key => key }) }))
import PrintingDetailSelector from './PrintingDetailSelector'
beforeEach(() => { state.options = { data: [], isError: false, isPending: false } })
it('does not crash or advertise choices when the options response is not a list', () => {
  state.options.data = {}
  const html = renderToStaticMarkup(<PrintingDetailSelector card={{ id: 'future-999_de', lang: 'de' }} variant="Holo" value={['My tin']} onChange={() => {}} />)
  expect(html).toContain('My tin')
  expect(html).toContain('printingDetails.availabilityUnavailable')
})
it('distinguishes unavailable API knowledge from an incompatible saved tag', () => {
  state.options.isError = true
  const html = renderToStaticMarkup(<PrintingDetailSelector card={{ id: 'future-999_de', lang: 'de' }} variant="Holo" value={['@holo/cosmos']} onChange={() => {}} />)
  expect(html).toContain('printingDetails.availabilityUnavailable')
  expect(html).not.toContain('printingDetails.incompatible')
})
