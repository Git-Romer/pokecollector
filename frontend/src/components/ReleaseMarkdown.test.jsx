import { renderToStaticMarkup } from 'react-dom/server'
import { describe, it, expect } from 'vitest'
import ReleaseMarkdown from './ReleaseMarkdown'

describe('ReleaseMarkdown', () => {
  it('makes bare GitHub PR and comparison URLs clickable without linking inline code', () => {
    const html = renderToStaticMarkup(<ReleaseMarkdown>{'A contribution in https://github.com/Git-Romer/pokecollector/pull/485\n\n**Full Changelog**: https://github.com/Git-Romer/pokecollector/compare/v1.63.1...v1.63.2\n\n`https://example.com/code`'}</ReleaseMarkdown>)
    expect(html.match(/<a /g)).toHaveLength(2)
    expect(html).toContain('href="https://github.com/Git-Romer/pokecollector/pull/485"')
    expect(html).toContain('href="https://github.com/Git-Romer/pokecollector/compare/v1.63.1...v1.63.2"')
    expect(html).toContain('target="_blank"')
    expect(html).toContain('rel="noopener noreferrer"')
  })
})
