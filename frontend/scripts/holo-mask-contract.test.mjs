import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
const cssUrl = new URL('../src/components/HoloGeometry.css', import.meta.url)
test('canonical coverage masks shine and glare once, using PNG alpha only', async () => {
 const css=await fs.readFile(cssUrl,'utf8')
 assert.match(css,/mask-mode:\s*alpha\s*;/)
 assert.doesNotMatch(css,/--holo-mask-mode/)
 for(const prefix of ['.pc-holo-card__','.card__']) for(const layer of ['shine','glare']) {
  const selector=prefix+layer
  assert.ok(css.includes(selector),selector)
 }
 assert.match(css,/mask-image:\s*none\s*!important/,'nested masks must not multiply partial coverage')
 assert.match(css,/clip-path:\s*none\s*!important/,'uploaded coverage supersedes profile illustration windows')
})
