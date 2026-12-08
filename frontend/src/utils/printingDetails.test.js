import { describe, expect, it } from 'vitest'
import {
  arePrintingDetailNamesSimilar,
  normalizePrintingDetailName,
  printingDetailNames, printingDetailValues, printingDetailLabel, matchesPrintingDetailFilter,
} from './printingDetails'

describe('printing details', () => {
  it('normalizes accents, punctuation, case, and spacing for reuse', () => {
    expect(normalizePrintingDetailName('  Poké--BALL  ')).toBe('poke ball')
    expect(normalizePrintingDetailName('Poke_Ball')).toBe('poke ball')
  })

  it('deduplicates strings and API tag objects while preserving display names', () => {
    expect(printingDetailNames([
      { id: 1, name: 'Poké Ball' },
      'Poke-Ball',
      'Cosmos Holo',
    ])).toEqual(['Poké Ball', 'Cosmos Holo'])
  })

  it('warns about likely spelling mistakes but not unrelated labels', () => {
    expect(arePrintingDetailNamesSimilar('Poké Ball', 'Poke Bal')).toBe(true)
    expect(arePrintingDetailNamesSimilar('Cosmos Holo', 'Cosmos')).toBe(true)
    expect(arePrintingDetailNamesSimilar('Cosmos Holo', 'Expansion Stamp')).toBe(false)
  })
})

it('keeps mapped references separate from identically named custom details', () => {
  const details = [{name:'Holo · Cosmos',value:'@holo/cosmos',effect_key:'cosmos'}, {name:'Holo · Cosmos'}]
  expect(printingDetailValues(details)).toEqual(['@holo/cosmos','Holo · Cosmos'])
  expect(printingDetailLabel('@holo/cosmos')).toBe('Holo · Cosmos')
  expect(normalizePrintingDetailName('@holo/cosmos')).not.toBe(normalizePrintingDetailName('Holo · Cosmos'))
})
it('labels and filters Standard reverse without converting matching custom text', () => {
  expect(printingDetailLabel('@holo/reverse-standard')).toBe('Reverse Holo · Standard')
  const mapped = { printing_details: [{name: 'Reverse Holo · Standard', value: '@holo/reverse-standard', effect_key: 'reverse-standard'}] }
  const custom = { printing_details: [{name: 'Reverse Holo · Standard'}] }
  expect(matchesPrintingDetailFilter(mapped, '@holo/reverse-standard')).toBe(true)
  expect(matchesPrintingDetailFilter(custom, '@holo/reverse-standard')).toBe(false)
  expect(matchesPrintingDetailFilter(mapped, '@filter/custom')).toBe(false)
  expect(matchesPrintingDetailFilter(custom, '@filter/custom')).toBe(true)
})
it('filters custom, unselected, and explicit mapped tags without name reassignment', () => {
  const custom = {printing_details:[{name:'cosmos'}],mapped_treatment_available:true}
  const mapped = {printing_details:[{name:'Holo · Cosmos',value:'@holo/cosmos',effect_key:'cosmos'}],mapped_treatment_available:true}
  expect(matchesPrintingDetailFilter(custom, '@filter/custom')).toBe(true)
  expect(matchesPrintingDetailFilter(mapped, '@filter/custom')).toBe(false)
  expect(matchesPrintingDetailFilter(custom, '@filter/unselected')).toBe(true)
  expect(matchesPrintingDetailFilter(mapped, '@filter/unselected')).toBe(false)
  expect(matchesPrintingDetailFilter(mapped, '@holo/cosmos')).toBe(true)
  expect(matchesPrintingDetailFilter(custom, '@holo/cosmos')).toBe(false)
})
