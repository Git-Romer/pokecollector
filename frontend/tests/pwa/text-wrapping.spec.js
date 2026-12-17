import { test, expect } from '@playwright/test'
import { collectionFixture } from './helpers/windowed-cards'

// `word-break: break-word` is an alias for `overflow-wrap: anywhere`, which
// drops a text run's minimum width to a single character. A table column can
// then collapse below the width of the word it holds and split that word
// character by character, even though the word would have fitted on a line of
// its own. `overflow-wrap: break-word` keeps the word as the minimum instead.
test('tables keep words whole when their columns are tight', async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 900 })
  await collectionFixture(page, {
    routePath: '/wishlist',
    readySelector: 'table',
    extraResponses: items => ({ '/api/wishlist/': items.slice(0, 20) }),
  })

  const splitWords = await page.evaluate(() => {
    const split = []
    for (const cell of document.querySelectorAll('thead th')) {
      const node = [...cell.childNodes].find(child => child.nodeType === Node.TEXT_NODE)
      if (!node?.nodeValue.trim()) continue
      for (const match of node.nodeValue.matchAll(/\S+/g)) {
        const range = document.createRange()
        range.setStart(node, match.index)
        range.setEnd(node, match.index + match[0].length)
        const lines = [...range.getClientRects()].filter(rect => rect.width > 0 && rect.height > 0)
        if (lines.length > 1) split.push(`${match[0]} in "${cell.textContent.trim()}"`)
      }
    }
    return split
  })

  expect(splitWords).toEqual([])
})
