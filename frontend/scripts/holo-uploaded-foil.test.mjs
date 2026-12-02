import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import { existsSync } from 'node:fs'
const root = new URL('../', import.meta.url)
test('uploaded Sunpillar foil is registered to the card rather than replaced by shared grain', async () => {
 const file=new URL('src/components/HoloUploadedFoil.css',root)
 assert.ok(existsSync(file),'missing canonical uploaded Sunpillar foil adapter')
 const css=await fs.readFile(file,'utf8')
 for(const prefix of ['.pc-holo-card','.preview-stage .card']) assert.ok(css.includes(prefix),prefix)
 assert.match(css,/\[data-rarity="rare holo v"\]/)
 assert.match(css,/:not\(\[data-trainer-gallery="true"\]\)/,'do not change Trainer Gallery V')
 assert.match(css,/--grain:\s*var\(--foil\)\s*;/,'consume verified uploaded foil in the existing texture layer')
 assert.match(css,/--imgsize:\s*100%\s*;/,'the uploaded map must register full-canvas, not repeat at 500px')
 assert.match(css,/background-blend-mode:\s*multiply,\s*hue,\s*hard-light\s*;/,'uploaded white must preserve lighting, not screen the card to white')
 assert.match(css,/__shine::after/,'the second texture pass must share the same registration')
 assert.doesNotMatch(css,/mask-image|mask-mode|opacity|filter|mix-blend-mode|background-image|transform/,'preserve coverage, lighting and motion')
 const overlay=await fs.readFile(new URL('src/components/HoloEffectOverlay.css',root),'utf8')
 assert.match(overlay,/@import ['"]\.\/HoloUploadedFoil\.css['"]/)
})
test('website export includes the identical uploaded-foil adapter and its provenance',async()=>{
 const builder=await fs.readFile(new URL('scripts/build-holo-preview.mjs',root),'utf8')
 assert.match(builder,/collection-foil\.css/)
 assert.match(builder,/src\/components\/HoloUploadedFoil\.css/)
})
