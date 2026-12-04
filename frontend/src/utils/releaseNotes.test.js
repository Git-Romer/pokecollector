import { describe, expect, it } from 'vitest'
import { compareReleaseVersions, newerSeenVersion, selectReleaseNotes, advanceReleaseBaseline, releaseNoteSections } from './releaseNotes'
const payload = { current_version: '1.64.0', releases: [
  { version: '1.65.0' }, { version: '1.64.0' }, { version: '1.63.2' }, { version: '1.9.0' }, { version: 'invalid' },
] }
describe('loaded release notes', () => {
  it('compares semantic components numerically', () => {
    expect(compareReleaseVersions('1.10.0', '1.9.0')).toBe(1)
    expect(newerSeenVersion('1.64.0', '1.63.2', 'bad')).toBe('1.64.0')
  })
  it('shows only current highlights without a baseline, including first installation', () => {
    expect(selectReleaseNotes(payload, '1.64.0', null)).toEqual([{ version: '1.64.0' }])
  })
  it('includes skipped releases but never future releases', () => {
    expect(selectReleaseNotes(payload, '1.64.0', '1.62.0')).toEqual([{ version: '1.64.0' }, { version: '1.63.2' }])
  })
  it('does not repeat acknowledged versions or announce on a downgrade', () => {
    expect(selectReleaseNotes(payload, '1.64.0', '1.64.0')).toEqual([])
    expect(selectReleaseNotes(payload, '1.64.0', '1.65.0')).toEqual([])
  })
  it('does not announce when an old document runs against an updated backend', () => {
    expect(selectReleaseNotes(payload, '1.63.2', null)).toEqual([])
  })
  it('can reopen older notes from settings and tolerates missing API data', () => {
    expect(selectReleaseNotes(payload, '1.64.0', '1.64.0', true)).toEqual([{ version: '1.64.0' }, { version: '1.63.2' }, { version: '1.9.0' }])
    expect(selectReleaseNotes({}, '1.64.0', null)).toEqual([])
  })
  it('keeps the previous loaded version as the update baseline until acknowledgement', () => {
    const record = advanceReleaseBaseline({ version: '1.63.2', from: '1.62.0' }, '1.64.0')
    expect(record).toEqual({ version: '1.64.0', from: '1.63.2' })
    expect(advanceReleaseBaseline(record, '1.64.0')).toEqual(record)
    expect(selectReleaseNotes(payload, '1.64.0', record.from)).toEqual([{ version: '1.64.0' }])
    expect(advanceReleaseBaseline(null, '1.64.0')).toEqual({ version: '1.64.0', from: null })
  })

})

describe('English release history', () => {
  const original = "## What's Changed\n* A credited contribution by @someone"
  const structured = `## Release notes\n\n- Readable English notes.\n\n## Technical changelog\n\n${original}`
  it('separates English highlights from the original technical details without language selection', () => {
    expect(releaseNoteSections(structured)).toEqual({ notes: '- Readable English notes.', technical: original })
  })
  it('preserves legacy bodies and leading upgrade warnings', () => {
    expect(releaseNoteSections(original)).toEqual({ notes: original, technical: '' })
    const warning = `## Important upgrade warning\nDo not discard your database.\n\n${structured}`
    expect(releaseNoteSections(warning)).toEqual({ notes: warning, technical: '' })
  })
})
