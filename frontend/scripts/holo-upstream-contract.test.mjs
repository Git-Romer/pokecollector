import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'

const root = new URL('../', import.meta.url)
const read = file => fs.readFile(new URL(file, root), 'utf8')

test('layout adapters do not override the pinned profile mask, clipping, or foil treatment', async () => {
  const geometry = await read('src/components/HoloGeometry.css')
  const overlay = await read('src/components/HoloEffectOverlay.css')
  assert.doesNotMatch(geometry, /(?:-webkit-)?mask-(?:image|mode|size|position|repeat)\s*:/)
  assert.doesNotMatch(geometry, /(?:-webkit-)?clip-path\s*:/)
  assert.doesNotMatch(overlay, /HoloUploadedFoil|background-blend-mode\s*:|--grain\s*:|--foil\s*:/)
  assert.match(geometry, /object-fit:\s*contain/)
})

test('preview export does not install a replacement Sunpillar treatment', async () => {
  const builder = await read('scripts/build-holo-preview.mjs')
  assert.doesNotMatch(builder, /HoloUploadedFoil|collection-foil\.css/)
})
