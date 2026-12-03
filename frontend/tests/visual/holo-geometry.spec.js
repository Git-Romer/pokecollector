import { test, expect } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import vm from 'node:vm'

const root = fileURLToPath(new URL('../../', import.meta.url))
const read = file => fs.readFileSync(path.join(root, file), 'utf8').replace(/@import\s+[^;]+;/g, '')
const upstream = read('src/vendor/pokemon-cards-css/scoped.css')
const css = [
  'src/vendor/pokemon-cards-css/scoped.css', 'src/components/card-system/styles.css',
  'src/components/HoloGeometry.css', 'src/components/HoloEffectOverlay.css', 'src/holo-preview.css', 'src/components/HoloCoverage.css',
].map(read).join('\n')
const scan = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="825"><path fill="white" d="M0 0h600v825H0z"/><path fill="red" d="M0 0h40v40H0zM560 785h40v40h-40z"/></svg>')
const art = cls => {
  const image = `<img src="${scan}" style="display:block;width:100%;height:${cls === 'holo-zoom-artwork' ? 'auto' : '100%'};object-fit:${cls === 'holo-zoom-artwork' ? 'contain' : 'cover'}">`
  // UnifiedCard renders CardImage's wrapper; zoom and the standalone adapter
  // render their image directly.
  const content = cls === 'unified-card-art' ? `<div class="unified-card-image relative w-full h-full" style="position:relative;width:100%;height:100%">${image}</div>` : image
  return `<div data-holo-artwork class="${cls} pc-holo-card masked" data-rarity="rare holo" style="--mask:url('${scan}')">${content}<span class="holo-effect-layer"><span class="pc-holo-card__shine"></span><span class="pc-holo-card__glare"></span></span></div>`
}
const surfaces = {
  grid: `<div class="unified-card-frame"><div data-holo-rotator>${art('unified-card-art')}</div></div>`,
  compact: `<div class="unified-card-compact-artwork" style="--pc-card-compact-width:112px;--pc-card-compact-art-height:156px"><div class="unified-card-frame"><div data-holo-rotator>${art('unified-card-art')}</div></div></div>`,
  dialog: `<div class="unified-card-frame"><div data-holo-rotator>${art('unified-card-art')}</div></div>`,
  zoom: `<div data-holo-rotator>${art('holo-zoom-artwork')}</div>`,
  gallery: `<span class="collection-holo-surface" data-holo-host><span data-holo-rotator>${art('')}</span></span>`,
}

for (const [surface, markup] of Object.entries(surfaces)) {
  test(`${surface}: scan geometry stays aligned without overriding the profile mask`, async ({ page }) => {
    await page.setContent(`<style>${upstream}</style><main style="width:316px;max-width:100%">${markup}</main>`)
    const upstreamMaskSize = await page.locator('.pc-holo-card__shine').evaluate(el => getComputedStyle(el).maskSize)
    await page.addStyleTag({ content: css })
    const actual = await page.evaluate(async () => {
      const art = document.querySelector('[data-holo-artwork]'), image = art.querySelector('img')
      await image.decode()
      // Geometry is measured without tilt, which intentionally transforms both together.
      const a = art.getBoundingClientRect(), i = image.getBoundingClientRect()
      const shine = getComputedStyle(art.querySelector('.pc-holo-card__shine'))
      const fit = getComputedStyle(image).objectFit
      const scale = fit === 'cover' ? Math.max(i.width / 600, i.height / 825) : Math.min(i.width / 600, i.height / 825)
      return {
        ratioError: Math.abs(a.height - a.width * 825 / 600),
        imageRatioError: Math.abs(i.height - i.width * 825 / 600),
        left: Math.abs(i.left - a.left), top: Math.abs(i.top - a.top),
        right: Math.abs(i.right - a.right), bottom: Math.abs(i.bottom - a.bottom),
        croppedX: Math.abs(600 * scale - a.width), croppedY: Math.abs(825 * scale - a.height),
        maskSize: shine.maskSize, width: a.width,
      }
    })
    expect(actual.width).toBeGreaterThan(0)
    for (const key of ['ratioError', 'imageRatioError', 'left', 'top', 'right', 'bottom', 'croppedX', 'croppedY']) {
      expect(actual[key], `${surface}: ${key}`).toBeLessThanOrEqual(0.05)
    }
    expect(actual.maskSize).toBe(upstreamMaskSize)
  })
}

test('ordinary card dimensions remain unchanged when Advanced Holo is absent', async ({ page }) => {
  await page.setContent(`<style>${css}</style><main style="width:316px"><div class="unified-card-art"></div></main>`)
  const box = await page.locator('.unified-card-art').boundingBox()
  expect(Math.abs(box.height - box.width * 3.5 / 2.5)).toBeLessThanOrEqual(0.05)
})

// Optional cross-repository integration input; never require a companion checkout
// to run the app's own checks.
const website = process.env.HOLO_GEOMETRY_WEBSITE_ROOT
if (website) {
  const siteRead = file => fs.readFileSync(path.join(website, file), 'utf8')
  const shared = siteRead('holo-contributions/collection-preview/collection-geometry.css')
  test('every supported profile keeps the compiled renderer on the same coordinate system', async ({ page }) => {
    const literal = read('src/utils/holoMotion.js').match(/const profiles = (\{[\s\S]*?\n\})/)[1]
    const profiles = Object.keys(vm.runInNewContext(`(${literal})`))
    await page.setContent(`<style>${siteRead('holo-contributions/collection-preview/collection-preview.css')}</style><main style="width:316px"></main>`)
    await page.addScriptTag({ content: siteRead('holo-contributions/collection-preview/collection-preview.js') })
    const results = await page.evaluate(async ({ profiles, scan, upstream }) => {
      const results = []
      const compiledStyle = document.querySelector('style')
      const nativeStyle = document.createElement('style'); nativeStyle.textContent = upstream; document.head.append(nativeStyle)
      for (const profile of profiles) {
        const dispose = window.HoloCollectionPreview.mount(document.querySelector('main'), {
          imageUrl: scan, effect: { foilProfile: profile, maskUrl: scan, foilMapUrl: scan },
          card: { category: profile === 'trainerfullart' ? 'Trainer' : 'Pokemon', set: { id: 'swsh1' }, localId: '1' },
          mode: 'interactive',
        })
        const a = document.querySelector('[data-holo-artwork]'), i = a.querySelector('img'), s = a.querySelector('.pc-holo-card__shine')
        await i.decode()
        compiledStyle.disabled = true; nativeStyle.disabled = false
        const nativeMaskSize = getComputedStyle(s).maskSize
        nativeStyle.disabled = true; compiledStyle.disabled = false
        const box = a.getBoundingClientRect(), image = i.getBoundingClientRect(), effect = s.getBoundingClientRect()
        results.push({ profile, nativeMaskSize, maskSize: getComputedStyle(s).maskSize,
          error: Math.max(Math.abs(box.height - box.width * 825 / 600), ...['left', 'right', 'top', 'bottom'].flatMap(k => [Math.abs(box[k] - image[k]), Math.abs(box[k] - effect[k])])),
        })
        dispose()
      }
      return results
    }, { profiles, scan, upstream })
    expect(results).toHaveLength(profiles.length)
    for (const result of results) {
      expect(result.error, result.profile).toBeLessThanOrEqual(0.05)
      // Profiles choose their own mask sizing, including multi-layer VSTAR masks.
      expect(result.maskSize, result.profile).toBe(result.nativeMaskSize)
    }
    expect(await page.locator('[data-holo-host]').count()).toBe(0)
  })
  const base = siteRead('holo-contributions/vendor/pokemon-cards-css/public/css/cards/base.css')
    + siteRead('holo-contributions/vendor/pokemon-cards-css/public/css/cards.css')
  for (const [name, html, styles, selector] of [
    ['contributor', 'holo-contributions/index.html', 'holo-contributions/portal.css', '#contributor-stage'],
    ['reviewer', 'server/holo-dashboard/public/admin.html', 'server/holo-dashboard/public/admin.css', '#preview-stage'],
  ]) {
    test(`${name}: actual preview markup uses the exported geometry without cropping`, async ({ page }) => {
      await page.setContent(`<style>${base}</style>`)
      await page.evaluate(({ html, selector, scan }) => {
        const source = new DOMParser().parseFromString(html, 'text/html')
        const stage = source.querySelector(selector)
        stage.classList.remove('no-scan', 'no-mask')
        stage.querySelectorAll('[hidden]').forEach(e => e.removeAttribute('hidden'))
        const card = stage.querySelector('.card')
        card.classList.add('masked'); card.style.setProperty('--mask', `url("${scan}")`)
        stage.querySelector('img.base-card').src = scan
        document.body.append(stage)
      }, { html: siteRead(html), selector, scan })
      const upstreamMaskSize = await page.locator('.card__shine').evaluate(el => getComputedStyle(el).maskSize)
      await page.addStyleTag({ content: `${siteRead(styles)}\n${shared}` })
      const actual = await page.evaluate(async () => {
        const front = document.querySelector('.card__front'), image = front.querySelector('img')
        await image.decode()
        const a = front.getBoundingClientRect(), b = image.getBoundingClientRect()
        return {
          error: Math.abs(a.height - a.width * 825 / 600),
          edges: ['left', 'right', 'top', 'bottom'].map(k => Math.abs(a[k] - b[k])),
          maskSize: getComputedStyle(front.querySelector('.card__shine')).maskSize,
          width: a.width,
        }
      })
      expect(actual.width).toBeGreaterThan(0)
      expect(actual.error).toBeLessThanOrEqual(0.05)
      actual.edges.forEach(error => expect(error).toBeLessThanOrEqual(0.05))
      expect(actual.maskSize).toBe(upstreamMaskSize)
    })
  }
  test('generated gallery CSS preserves the same image and mask bounds', async ({ page }) => {
    await page.setContent(`<style>${siteRead('holo-contributions/portal.css')}\n${siteRead('holo-contributions/collection-preview/collection-preview.css')}\n${shared}</style><main style="width:316px">${surfaces.gallery}</main>`)
    const boxes = await page.evaluate(async () => {
      const a = document.querySelector('[data-holo-artwork]'), i = a.querySelector('img')
      await i.decode()
      const x = a.getBoundingClientRect(), y = i.getBoundingClientRect()
      return { ratio: Math.abs(x.height - x.width * 825 / 600), edges: ['left', 'right', 'top', 'bottom'].map(k => Math.abs(x[k] - y[k])) }
    })
    expect(boxes.ratio).toBeLessThanOrEqual(0.05)
    boxes.edges.forEach(error => expect(error).toBeLessThanOrEqual(0.05))
  })
}


test('all native profiles use masks without fixed artwork windows and keep rounded effect corners', async ({ page }) => {
  const literal = read('src/utils/holoMotion.js').match(/const profiles = (\{[\s\S]*?\n\})/)[1]
  const profiles = vm.runInNewContext(`(${literal})`)
  await page.setContent(`<style>${css}</style><main style="width:316px">${surfaces.grid}</main>`)
  const results = await page.evaluate(({ profiles, scan }) => {
    const art = document.querySelector('[data-holo-artwork]'), output = []
    const variables = ['--clip', '--clip-stage', '--clip-trainer', '--clip-invert', '--clip-stage-invert', '--clip-trainer-invert', '--clip-borders']
    for (const [profile, rarity] of Object.entries(profiles)) for (const subtype of ['basic', 'stage1', 'supporter']) for (const mask of [true, false]) {
      art.dataset.rarity = rarity; art.dataset.subtypes = subtype
      art.dataset.supertype = subtype === 'supporter' ? 'trainer' : 'pokémon'
      art.dataset.trainerGallery = String(profile.startsWith('trainer-gallery'))
      art.style.setProperty('--mask', mask ? `url("${scan}")` : 'none')
      const style = getComputedStyle(art)
      output.push({ profile, subtype, mask, clips: variables.map(key => style.getPropertyValue(key).trim()),
        corners: [...art.querySelectorAll('.pc-holo-card__shine,.pc-holo-card__glare')].map(e => getComputedStyle(e).clipPath),
        pseudo: [...art.querySelectorAll('.pc-holo-card__shine,.pc-holo-card__glare')].flatMap(e => ['::before','::after'].map(p => getComputedStyle(e,p).clipPath)),
      })
    }
    return output
  }, { profiles, scan })
  expect(results).toHaveLength(Object.keys(profiles).length * 6)
  for (const result of results) {
    expect(result.clips, JSON.stringify(result)).toEqual(Array(7).fill('none'))
    expect(result.pseudo.every(clip => clip === 'none'), JSON.stringify(result)).toBe(true)
    expect(result.corners.every(clip => clip.startsWith('inset(0px round')), JSON.stringify(result)).toBe(true)
  }
})
