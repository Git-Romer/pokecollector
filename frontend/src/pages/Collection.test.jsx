import { describe, expect, it } from 'vitest'
import { buildCollectionQuery, collectionItemMatchesListMembership } from './Collection'

describe('Collection Rule text query', () => {
  it('sends a non-empty Rule text value to the collection endpoint', () => {
    expect(buildCollectionQuery('Thunder Jab').params).toEqual({ rule_text: 'Thunder Jab' })
  })

  it('omits rule_text when Rule text is empty', () => {
    expect(buildCollectionQuery('').params).toEqual({})
  })

  it('trims Rule text and omits whitespace-only values', () => {
    expect(buildCollectionQuery('  Thunder Jab  ').params).toEqual({ rule_text: 'Thunder Jab' })
    expect(buildCollectionQuery('   ').params).toEqual({})
  })

  it('changes the collection query state when Rule text changes', () => {
    expect(buildCollectionQuery('Thunder Jab').queryKey).not.toEqual(buildCollectionQuery('Solar Engine').queryKey)
  })

  it('retains previous collection data while a Rule text query is fetching', () => {
    const previousData = [{ id: 1, card_id: 'sv1-1_en' }]
    expect(buildCollectionQuery('Thunder Jab').placeholderData(previousData)).toBe(previousData)
  })

  it('removes rule_text from the collection request when Rule text is cleared', () => {
    expect(buildCollectionQuery('Thunder Jab').params).toEqual({ rule_text: 'Thunder Jab' })
    expect(buildCollectionQuery('').params).toEqual({})
  })

  it('reset input value produces an unfiltered collection query', () => {
    expect(buildCollectionQuery('').params).toEqual({})
  })
})

describe('Collection list-membership filter', () => {
  it('keeps every row when no membership filter is set', () => {
    expect(collectionItemMatchesListMembership({ allocated_quantity: 0, available_quantity: 2 }, '')).toBe(true)
    expect(collectionItemMatchesListMembership({ allocated_quantity: 2, available_quantity: 0 }, '')).toBe(true)
  })

  it('matches rows with no copy allocated to a physical list', () => {
    expect(collectionItemMatchesListMembership({ allocated_quantity: 0, available_quantity: 3 }, 'unfiled')).toBe(true)
    expect(collectionItemMatchesListMembership({ allocated_quantity: 1, available_quantity: 2 }, 'unfiled')).toBe(false)
  })

  it('matches rows that still have an unfiled copy', () => {
    expect(collectionItemMatchesListMembership({ allocated_quantity: 1, available_quantity: 2 }, 'has_unfiled')).toBe(true)
    expect(collectionItemMatchesListMembership({ allocated_quantity: 3, available_quantity: 0 }, 'has_unfiled')).toBe(false)
  })

  it('derives free copies from quantity when the API omits available_quantity', () => {
    expect(collectionItemMatchesListMembership({ quantity: 2 }, 'has_unfiled')).toBe(true)
    expect(collectionItemMatchesListMembership({ quantity: 1, allocated_quantity: 1 }, 'has_unfiled')).toBe(false)
  })
})
