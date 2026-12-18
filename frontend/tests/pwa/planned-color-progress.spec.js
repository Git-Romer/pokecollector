import { test, expect } from '@playwright/test'
import { collectionFixture, expectNoCardPageErrors } from './helpers/windowed-cards'

test('planned artwork animates on entry and settles immediately with reduced motion', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.addInitScript(() => {
    window.progressSamples = []
    const sample = () => {
      const mask = document.querySelector('.unified-card-progress-grayscale')
      if (mask) window.progressSamples.push(parseFloat(getComputedStyle(mask).getPropertyValue('--card-missing-boundary')))
      requestAnimationFrame(sample)
    }
    requestAnimationFrame(sample)
  })
  await collectionFixture(page, { routePath: '/binders/1', extraResponses: items => ({
    '/api/binders/1/cards': {
      binder: { id: 1, name: 'Animated progress', binder_type: 'wishlist' },
      cards: [{ ...items[0].card, binder_card_id: 10, variant: 'Normal', required_quantity: 2, owned_quantity: 1, missing_quantity: 1 }],
    },
  }) })
  const mask = page.locator('.unified-card-progress-grayscale').first()
  await expect.poll(() => mask.evaluate(node => node.style.getPropertyValue('--card-missing-boundary'))).toBe('50%')
  const samples = await page.evaluate(() => window.progressSamples)
  expect(samples.some(value => value > 90)).toBe(true)
  expect(samples.some(value => value > 55 && value < 90)).toBe(true)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.reload()
  await expect(mask).toBeVisible()
  await expect.poll(() => mask.evaluate(node => node.style.getPropertyValue('--card-missing-boundary'))).toBe('50%')
  expect(await page.evaluate(() => window.progressSamples.filter(value => value > 50 && value < 100))).toEqual([])
  expectNoCardPageErrors(page)
})

test('quantity edits animate the background gallery in both directions without resetting', async ({ page }) => {
  let required = 2
  await collectionFixture(page, { holo: true, routePath: '/binders/1', extraResponses: items => ({
    '/api/binders/1/cards': {
      binder: { id: 1, name: 'Animated quantities', binder_type: 'wishlist' },
      cards: [{ ...items[0].card, binder_card_id: 10, variant: 'Holo', required_quantity: required, owned_quantity: 1, missing_quantity: Math.max(0, required - 1) }],
    },
  }) })
  await page.route('**/api/binders/1/entries/10', route => {
    required = route.request().postDataJSON().required_quantity
    return route.fulfill({ json: {} })
  })
  const art = page.getByTestId('card-list-gallery').locator('[data-holo-artwork]').first()
  const mask = art.locator('.unified-card-progress-grayscale')
  const boundary = () => mask.evaluate(node => parseFloat(node.style.getPropertyValue('--card-missing-boundary')))
  await expect.poll(boundary).toBe(50)
  await mask.evaluate(node => { window.originalProgressMask = node })
  await art.locator('xpath=ancestor::*[@data-holo-host]').locator('.unified-card-primary-action').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  const minus = dialog.locator('button').filter({ has: page.locator('svg.lucide-minus') })
  const plus = dialog.locator('button').filter({ has: page.locator('svg.lucide-plus') })
  await minus.click()
  await expect(art).toHaveAttribute('data-completion-fraction', '1')
  await expect.poll(boundary, { intervals: [20] }).toBeLessThan(45)
  expect(await boundary()).toBeGreaterThan(0)
  // Interrupt a running fill: the next change must continue from its current
  // position, not restart from grey or allow the cancelled frame to win.
  await plus.click()
  await expect(art).toHaveAttribute('data-completion-fraction', '0.5')
  expect(await boundary()).toBeLessThan(50)
  await expect.poll(boundary).toBe(50)
  await plus.click()
  await expect.poll(boundary, { intervals: [20] }).toBeGreaterThan(52)
  expect(await boundary()).toBeLessThan(100 * 2 / 3)
  await expect.poll(boundary).toBeCloseTo(100 * 2 / 3, 5)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await minus.click()
  await expect(art).toHaveAttribute('data-completion-fraction', '0.5')
  await expect.poll(boundary).toBe(50)
  expect(await mask.evaluate(node => node === window.originalProgressMask)).toBe(true)
  expectNoCardPageErrors(page)
})

for (const holoProfile of ['swholo', 'cosmos']) for (const width of [1100, 390]) test(`advanced artwork ${holoProfile} retains moving borders and half-colour progress at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 })
  await collectionFixture(page, { holo: true, holoProfile, routePath: '/binders/1', extraResponses: items => ({
    '/api/binders/1/cards': {
      binder: { id: 1, name: 'Advanced progress', binder_type: 'wishlist' },
      cards: [{ ...items[0].card, binder_card_id: 10, variant: 'Holo', required_quantity: 2, owned_quantity: 1, missing_quantity: 1, image_source_lang: 'de' }],
    },
  }) })
  const art = page.locator('[data-holo-artwork][data-holo-mode]').first()
  await expect(art).toHaveAttribute('data-completion-fraction', '0.5')
  await art.scrollIntoViewIfNeeded()
  await expect.poll(() => art.locator('.unified-card-progress-grayscale').evaluate(node => node.style.getPropertyValue('--card-missing-boundary'))).toBe('50%')
  await expect(art.locator('.pc-holo-card__shine')).toBeAttached()
  // Overflow clipping can make Chromium ignore a masked backdrop filter.
  // Use one rounded clip around the complete artwork/effect/progress stack.
  await expect(art).toHaveCSS('overflow', 'visible')
  await expect(art).toHaveCSS('clip-path', /inset\(0px round/)
  const rotator = page.locator('[data-holo-rotator]').first()
  const border = await rotator.evaluate(node => {
    const paint = getComputedStyle(node)
    const image = node.querySelector('[data-holo-artwork]').getBoundingClientRect()
    const frame = node.getBoundingClientRect()
    return { background: paint.background, shadow: paint.boxShadow,
      top: image.top - frame.top, bottom: frame.bottom - image.bottom,
      padding: parseFloat(paint.paddingTop) }
  })
  expect(border.top).toBeCloseTo(border.padding, 1)
  expect(border.bottom).toBeCloseTo(border.padding, 1)
  expect(border.background).toContain('85, 167, 255')
  expect(border.shadow).not.toBe('none')
  const box = await art.boundingBox()
  await page.mouse.move(box.x + box.width * .9, box.y + box.height * .2)
  await expect.poll(() => rotator.evaluate(node => node.style.transform)).toContain('rotateX')
  await expect(art.locator('.unified-card-progress-grayscale')).toHaveCSS('backdrop-filter', 'grayscale(1)')
  await expect(art.getByLabel('Holo ×2', { exact: true })).toBeVisible()
  await expect.poll(() => art.evaluate(node => Number(node.style.getPropertyValue('--card-opacity')))).toBeGreaterThan(.5)
  // Keep the live foil layers visible: the missing portion must desaturate
  // the fully composited artwork, not just its base image.
  const foilSaturation = async () => page.evaluate(async png => {
    const image = new Image(); image.src = `data:image/png;base64,${png}`; await image.decode()
    const canvas = document.createElement('canvas'); canvas.width = image.width; canvas.height = image.height
    const context = canvas.getContext('2d'); context.drawImage(image, 0, 0)
    return [.2, .3, .4, .65, .75, .85].map(y => {
      let total = 0
      for (let x = .2; x < .8; x += .02) {
        const [r, g, b] = context.getImageData(Math.floor(image.width * x), Math.floor(image.height * y), 1, 1).data
        total += Math.max(r, g, b) - Math.min(r, g, b)
      }
      return total / 30
    })
  }, (await art.screenshot()).toString('base64'))
  const activePixels = await foilSaturation()
  expect(Math.max(...activePixels.slice(0, 3)), JSON.stringify(activePixels)).toBeLessThan(5)
  expect(Math.max(...activePixels.slice(3)), 'fulfilled portion retains colour').toBeGreaterThan(10)
  // Controlled compositor fallback: do not rely on backdrop-filter capturing
  // the animated foil. This models missing backdrop capture, not Safari itself.
  const mask = art.locator('.unified-card-progress-grayscale')
  await mask.evaluate(node => {
    node.style.backdropFilter = 'none'; node.style.webkitBackdropFilter = 'none'
  })
  const withoutBackdrop = await foilSaturation()
  expect(Math.max(...withoutBackdrop.slice(0, 3)), 'foil is grey without backdrop capture: ' + JSON.stringify(withoutBackdrop)).toBeLessThan(5)
  expect(Math.max(...withoutBackdrop.slice(3))).toBeGreaterThan(10)
  await mask.evaluate(node => {
    node.style.removeProperty('backdrop-filter'); node.style.removeProperty('-webkit-backdrop-filter')
  })
  await art.locator('xpath=ancestor::*[@data-holo-host]').screenshot({ path: `test-results/advanced-progress-active-${width}.png` })
  await page.mouse.move(0, 0)
  await expect.poll(() => rotator.evaluate(node => node.style.transform)).toBe('')
  await art.locator('xpath=ancestor::*[@data-holo-host]').screenshot({ path: `test-results/advanced-progress-${width}.png` })
  // Read rendered pixels, not just computed mask CSS: rounded clipping used to
  // report the correct gradient while leaving the whole live card grayscale.
  await art.evaluate(node => {
    node.querySelector('.unified-card-image').style.background = 'rgb(0, 255, 0)'
    node.querySelectorAll('img, .pc-holo-card__shine, .pc-holo-card__glare').forEach(child => { child.style.visibility = 'hidden' })
  })
  const pixels = await page.evaluate(async png => {
    const image = new Image()
    image.src = `data:image/png;base64,${png}`
    await image.decode()
    const canvas = document.createElement('canvas')
    canvas.width = image.width; canvas.height = image.height
    const context = canvas.getContext('2d')
    context.drawImage(image, 0, 0)
    return [.25, .47, .5, .53, .75].map(y => [...context.getImageData(Math.floor(image.width / 2), Math.floor(image.height * y), 1, 1).data])
  }, (await art.screenshot()).toString('base64'))
  const saturation = pixels.map(([r, g]) => g - r)
  expect(saturation[0]).toBeLessThan(3)
  expect(saturation[4]).toBeGreaterThan(250)
  expect(saturation[1]).toBeGreaterThan(saturation[0] + 10)
  expect(saturation[2]).toBeGreaterThan(saturation[1] + 10)
  expect(saturation[3]).toBeGreaterThan(saturation[2] + 10)
  expect(saturation[3]).toBeLessThan(saturation[4] - 10)
  // Reproduce the reported narrow top/bottom letterbox at the legacy Holo
  // surface ratio. Artwork must meet the frame even with a rounded scan ratio.
  await art.evaluate(async node => {
    node.closest('[data-holo-host]').style.width = '334px'
    node.style.aspectRatio = '0.718'
    node.querySelector('.unified-card-progress-grayscale').style.display = 'none'
    const image = node.querySelector('img')
    image.style.visibility = 'visible'
    // Wait for this source's load event before decoding. WebKit updates an
    // existing image's request asynchronously; an immediate decode() can still
    // belong to the previous request and reject with "Aborted by source change".
    await new Promise((resolve, reject) => {
      image.addEventListener('load', resolve, { once: true })
      image.addEventListener('error', () => reject(new Error('Letterbox fixture failed to load')), { once: true })
      image.src = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="825"><rect width="600" height="825" fill="white"/></svg>')
    })
    await image.decode()
  })
  // Locator screenshots round fractional CSS bounds outward before rasterizing.
  // At 2x density that adds background pixels below a 454.03125px face.
  // Capture only complete CSS pixels inside the face, still sampling its edges.
  const face = await art.boundingBox()
  const edgeClip = { x: Math.ceil(face.x), y: Math.ceil(face.y),
    width: Math.floor(face.x + face.width) - Math.ceil(face.x),
    height: Math.floor(face.y + face.height) - Math.ceil(face.y) }
  const edges = await page.evaluate(async png => {
    const image = new Image(); image.src = `data:image/png;base64,${png}`; await image.decode()
    const canvas = document.createElement('canvas'); canvas.width = image.width; canvas.height = image.height
    const context = canvas.getContext('2d'); context.drawImage(image, 0, 0)
    return [1, image.height - 2].map(y => [...context.getImageData(Math.floor(image.width / 2), y, 1, 1).data])
  }, (await page.screenshot({ clip: edgeClip })).toString('base64'))
  const edgeGeometry = await art.evaluate(node => {
    const rect = element => {
      const box = element.getBoundingClientRect()
      const style = getComputedStyle(element)
      return { x: box.x, y: box.y, width: box.width, height: box.height,
        position: style.position, fit: style.objectFit, visibility: style.visibility,
        opacity: style.opacity, transform: style.transform }
    }
    return { artwork: rect(node), wrapper: rect(node.querySelector('.unified-card-image')),
      images: [...node.querySelectorAll('img')].map(image => ({ ...rect(image),
        naturalWidth: image.naturalWidth, naturalHeight: image.naturalHeight,
        whiteFixture: image.currentSrc.startsWith('data:image/svg+xml,') })) }
  })
  for (const [r, g, b] of edges) {
    expect(Math.min(r, g, b), `no dark letterbox between artwork and frame: ${JSON.stringify({ edges, edgeGeometry })}`).toBeGreaterThan(240)
  }
  expectNoCardPageErrors(page)
})

for (const kind of ['binder', 'deck']) for (const width of [1100, 390]) {
  test(`${kind} artwork fills from bottom with owned copies at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await collectionFixture(page, { routePath: kind === 'binder' ? '/binders/1' : '/decks/1', readySelector: 'h1', extraResponses: items => {
      const entries = [0, 1, 2, 3].map((owned, index) => ({
        ...items[index].card, id: items[index].card.id,
        binder_card_id: index + 10, variant: 'Normal', required_quantity: 2,
        owned_quantity: owned, available_quantity: owned, missing_quantity: Math.max(0, 2 - owned),
      }))
      return {
        '/api/binders/1/cards': { binder: { id: 1, name: 'Progress binder', binder_type: 'wishlist' }, cards: entries },
        '/api/decks/1': { id: 1, name: 'Progress deck', binder_type: 'deck', format: 'Standard', target_size: 60,
          entries: entries.map(entry => ({ ...entry, card: entry, quantity: 2 })) },
      }
    } })
    const gallery = page.getByTestId('card-list-gallery')
    await expect(gallery.locator('[data-window-item]')).toHaveCount(4)
    for (const [index, fraction] of [[0, 0], [1, 0.5], [2, 1], [3, 1]]) {
      const tile = gallery.locator('[data-window-item]').nth(index)
      await tile.scrollIntoViewIfNeeded()
      const art = tile.locator('[data-holo-artwork]')
      await expect(art).toHaveAttribute('data-completion-fraction', String(fraction))
      await expect(tile.getByLabel('Normal ×2', { exact: true })).toBeVisible()
      const mask = art.locator('.unified-card-progress-grayscale')
      await expect.poll(() => mask.evaluate(node => node.style.getPropertyValue('--card-missing-boundary'))).toBe(`${(1 - fraction) * 100}%`)
      {
        await expect(mask).toBeVisible()
        const geometry = await mask.evaluate(node => {
          const box = node.getBoundingClientRect()
          const parent = node.parentElement.getBoundingClientRect()
          const style = getComputedStyle(node)
          return { ratio: box.height / parent.height, top: box.top - parent.top, filter: style.backdropFilter, pointerEvents: style.pointerEvents,
            mask: style.maskImage, webkitMask: style.webkitMaskImage,
            boundary: style.getPropertyValue('--card-missing-boundary').trim() }
        })
        expect(geometry.ratio).toBeCloseTo(1, 2)
        if (fraction === 0) expect(geometry.mask).toContain('100%')
        else if (fraction === 1) expect(geometry.mask).toContain('0%')
        else {
          expect(geometry.boundary).toBe('50%')
          expect(geometry.mask).toContain('linear-gradient')
          expect(geometry.mask).toContain('44%')
          expect(geometry.mask).toContain('56%')
          expect(geometry.webkitMask).toBe(geometry.mask)
        }
        expect(Math.abs(geometry.top)).toBeLessThan(1)
        expect(geometry.filter).toBe('grayscale(1)')
        expect(geometry.pointerEvents).toBe('none')
      }
      await expect(tile.locator('.unified-card-missing-overlay')).toHaveCount(0)
    }
    expectNoCardPageErrors(page)
  })
}
