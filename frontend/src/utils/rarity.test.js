import { describe, expect, it } from 'vitest'
import { compareRarity } from './rarity'

const cards = [
  { name: 'Unknown', rarity_rank: null },
  { name: 'Ultra', rarity_rank: 30 },
  { name: 'B common', rarity_rank: 0 },
  { name: 'A common', rarity_rank: 0 },
  { name: 'Uncommon', rarity_rank: 2 },
]
const names = order => [...cards].sort((a, b) => compareRarity(a, b, order)).map(card => card.name)

describe('compareRarity', () => {
  it('orders from common to rare, by name within a rarity', () => {
    expect(names('asc')).toEqual(['A common', 'B common', 'Uncommon', 'Ultra', 'Unknown'])
  })
  it('keeps cards without a known rarity last when reversed', () => {
    expect(names('desc')).toEqual(['Ultra', 'Uncommon', 'A common', 'B common', 'Unknown'])
  })
})
