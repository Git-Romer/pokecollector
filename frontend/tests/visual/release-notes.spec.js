import { test, expect } from '@playwright/test'
import { collectionFixture, expectNoCardPageErrors } from '../pwa/helpers/windowed-cards'
import { readFileSync } from 'node:fs'
const { version } = JSON.parse(readFileSync(new URL('../../package.json', import.meta.url), 'utf8'))

const releases = {
  current_version: version,
  releases: [{ version, highlights: { en: ['A release-note fixture'], de: ['Ein Versionshinweis'] } }, { version: '1.63.2', highlights: { en: ['An earlier release'] }, notes: { en: '### Complete historical release details\n\n- **A readable history bullet**\n\n[Read the original](https://github.com/Git-Romer/pokecollector/releases/tag/v1.63.2)' } }],
}

test('new release notes can be dismissed, stay dismissed after reload, and reopen from Settings', async ({ page }) => {
  await collectionFixture(page, { routePath: '/dashboard', readySelector: 'main', extraResponses: () => ({ '/api/releases/': releases, '/api/settings/scanner': { provider: 'none', providers: [], request_timeout_seconds: 60 } }) })
  const dialog = page.getByRole('dialog', { name: /What’s new/ })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByText('A release-note fixture')).toBeVisible()
  await expect(dialog.getByText('An earlier release')).toHaveCount(0)
  const layout = await dialog.evaluate(element => {
    const title = element.querySelector('h2').getBoundingClientRect()
    const intro = element.querySelector('p').getBoundingClientRect()
    return { inset: intro.left - element.getBoundingClientRect().left, alignment: Math.abs(title.left - intro.left), overflow: element.scrollWidth > element.clientWidth }
  })
  expect(layout.inset).toBeGreaterThanOrEqual(15)
  expect(layout.alignment).toBeLessThanOrEqual(1)
  expect(layout.overflow).toBe(false)
  await dialog.getByRole('button', { name: 'Got it', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await page.reload({ waitUntil: 'domcontentloaded' })
  await expect(page.locator('main')).toBeVisible()
  await expect.poll(() => page.evaluate(() => localStorage.getItem('pc.releaseNotesSeen.1'))).toBe(version)
  await expect(dialog).toHaveCount(0)
  await page.goto('/settings', { waitUntil: 'domcontentloaded' })
  await expect(page.getByRole('button', { name: 'What’s new', exact: true })).toHaveCount(0)
  const versionButton = page.getByRole('button', { name: `v${version}`, exact: true })
  await versionButton.scrollIntoViewIfNeeded()
  await expect(page.getByText('About the App', { exact: true })).toBeVisible()
  await versionButton.click()
  const historyDialog = page.getByRole('dialog', { name: 'Version history', exact: true })
  await expect(historyDialog).toBeVisible()
  await expect(historyDialog).toBeFocused()
  await expect(historyDialog).toHaveCSS('outline-style', 'none')
  await historyDialog.locator('summary').filter({ hasText: 'v1.63.2' }).click()
  await expect(historyDialog.getByRole('heading', { name: 'Complete historical release details', exact: true })).toBeVisible()
  await expect(historyDialog.getByRole('listitem').filter({ hasText: 'A readable history bullet' })).toBeVisible()
  await expect(historyDialog.getByRole('link', { name: 'Read the original', exact: true })).toHaveAttribute('href', 'https://github.com/Git-Romer/pokecollector/releases/tag/v1.63.2')
  await historyDialog.getByRole('button', { name: 'Got it', exact: true }).click()
  expectNoCardPageErrors(page)
})

test('a control focused as a modal opens keeps focus, and closing returns it to the opener', async ({ page }) => {
  await collectionFixture(page, { routePath: '/settings', readySelector: 'main', extraResponses: () => ({ '/api/releases/': { ...releases, current_release_available: false }, '/api/settings/scanner': { provider: 'none', providers: [], request_timeout_seconds: 60 } }) })
  const versionButton = page.getByRole('button', { name: `v${version}`, exact: true })
  await versionButton.scrollIntoViewIfNeeded()
  // Focus the close button in the task that mounts the modal, before its opening frame.
  await page.evaluate(() => {
    const observer = new MutationObserver(() => {
      const close = document.querySelector('[role="dialog"] button[aria-label="Close"]')
      if (!close) return
      observer.disconnect()
      close.focus()
    })
    observer.observe(document, { childList: true, subtree: true })
  })
  await versionButton.click()
  const dialog = page.getByRole('dialog', { name: 'Version history', exact: true })
  await expect(dialog).toBeVisible()
  await page.waitForTimeout(200)
  await expect(dialog.getByRole('button', { name: 'Close', exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(versionButton).toBeFocused()
  expectNoCardPageErrors(page)
})

test('automatic dialogs have no outer focus outline while keyboard controls remain visible', async ({ page }, testInfo) => {
  await collectionFixture(page, { routePath: '/dashboard', readySelector: 'main', extraResponses: () => ({ '/api/releases/': releases }) })
  const dialog = page.getByRole('dialog', { name: 'What’s new', exact: true })
  await expect(dialog).toBeFocused()
  await expect(dialog).toHaveCSS('outline-style', 'none')
  await page.screenshot({ path: testInfo.outputPath('automatic-dialog.png') })
  await page.keyboard.press('Tab')
  const close = dialog.getByRole('button', { name: 'Close', exact: true })
  await expect(close).toBeFocused()
  await expect(close).toHaveCSS('outline-style', 'solid')
  await expect(close).toHaveCSS('outline-width', '2px')
  await expect(close).toHaveCSS('outline-color', 'rgb(227, 0, 11)')
  await page.keyboard.press('Tab')
  const releaseLink = dialog.getByRole('link', { name: 'Full release notes', exact: true })
  await expect(releaseLink).toBeFocused()
  await expect(releaseLink).toHaveCSS('outline-color', 'rgb(227, 0, 11)')
  await expect(releaseLink).toHaveCSS('outline-width', '2px')
  await page.keyboard.press('Tab')
  await expect(dialog.getByRole('button', { name: 'Got it', exact: true })).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(close).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(dialog.getByRole('button', { name: 'Got it', exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  expectNoCardPageErrors(page)
})

test('does not announce a backend release until its frontend is loaded', async ({ page }) => {
  await collectionFixture(page, { routePath: '/dashboard', readySelector: 'main', extraResponses: () => ({ '/api/releases/': { ...releases, current_version: '99.0.0' } }) })
  await expect(page.getByRole('heading', { name: 'Portfolio Value Over Time' })).toBeVisible()
  await expect(page.getByRole('dialog', { name: /What’s new/ })).toHaveCount(0)
})


test('automatic notes include only changes since the previously loaded version, not all history', async ({ page }) => {
  await page.addInitScript(() => {
    if (!localStorage.getItem('pc.releaseNotesSeen.1.loaded')) {
      localStorage.setItem('pc.releaseNotesSeen.1.loaded', JSON.stringify({ version: '1.63.2', from: '1.62.0' }))
      localStorage.setItem('pc.releaseNotesSeen.1', '1.62.0')
    }
  })
  await collectionFixture(page, { routePath: '/dashboard', readySelector: 'main', extraResponses: () => ({ '/api/releases/': releases }) })
  const dialog = page.getByRole('dialog', { name: 'What’s new', exact: true })
  await expect(dialog.getByText('A release-note fixture')).toBeVisible()
  await expect(dialog.getByText('An earlier release')).toHaveCount(0)
  await page.reload({ waitUntil: 'domcontentloaded' })
  await expect(dialog.getByText('A release-note fixture')).toBeVisible()
  await expect(dialog.getByText('An earlier release')).toHaveCount(0)
  expectNoCardPageErrors(page)
})

test('an unpublished current release defers the automatic popup without hiding published history', async ({ page }) => {
  await collectionFixture(page, { routePath: '/settings', readySelector: 'main', extraResponses: () => ({ '/api/releases/': { ...releases, current_release_available: false }, '/api/settings/scanner': { provider: 'none', providers: [], request_timeout_seconds: 60 } }) })
  const versionButton = page.getByRole('button', { name: `v${version}`, exact: true })
  await versionButton.scrollIntoViewIfNeeded()
  await expect(page.getByRole('dialog', { name: /What’s new/ })).toHaveCount(0)
  await versionButton.click()
  await expect(page.getByRole('dialog', { name: 'Version history', exact: true })).toBeVisible()
  expectNoCardPageErrors(page)
})


for (const language of ['en', 'de']) {
  test(`curated history stays English with ${language} app settings and keeps technical details collapsible`, async ({ page }) => {
    const notes = '## Release notes\n\n- A clear English update.\n\n## Technical changelog\n\n### Preserved contribution details\n- Original credit for @someone'
    const corpus = process.env.RELEASE_HISTORY_FIXTURE
      ? JSON.parse(readFileSync(process.env.RELEASE_HISTORY_FIXTURE, 'utf8'))
      : [{ version: '1.63.2', notes: { en: notes, de: notes }, highlights: { en: ['A clear English update.'] } }]
    const latest = corpus.find(entry => entry.version === '1.63.2')
    const expected = latest.highlights.en[0]
    const unwanted = 'Ein verständliches deutsches Update.'
    await collectionFixture(page, { routePath: '/settings', readySelector: 'main', extraResponses: () => ({
      '/api/settings/': { language, currency: 'EUR', offline_collection_enabled: 'false', holo_effects_enabled: 'true' },
      '/api/releases/': { current_version: version, current_release_available: false, releases: corpus },
      '/api/settings/scanner': { provider: 'none', providers: [], request_timeout_seconds: 60 },
    }) })
    const versionButton = page.getByRole('button', { name: `v${version}`, exact: true })
    await versionButton.scrollIntoViewIfNeeded()
    await versionButton.click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.locator('section')).toHaveCount(corpus.length)
    const release = dialog.getByRole('region', { name: 'v1.63.2', exact: true })
    await release.locator(':scope > details > summary').click()
    await expect(release.getByText(expected, { exact: true })).toBeVisible()
    await expect(release.getByText(unwanted, { exact: true })).toHaveCount(0)
    const technical = release.locator('details details')
    await expect(technical).not.toHaveAttribute('open')
    await technical.locator('summary').click()
    await expect(technical).toHaveAttribute('open', '')
    await expect(technical.locator('li').first()).toBeVisible()
    for (const sample of corpus.filter(entry => ['1.20.0', '1.17.0'].includes(entry.version))) {
      const older = dialog.getByRole('region', { name: `v${sample.version}`, exact: true })
      await older.locator(':scope > details > summary').click()
      for (const bullet of sample.highlights.en) await expect(older.getByText(bullet, { exact: true })).toBeVisible()
      const details = older.locator('details details')
      await expect(details).not.toHaveAttribute('open')
      await details.locator('summary').click()
      if (sample.version === '1.20.0') await expect(details.getByRole('heading', { name: 'Important PostgreSQL 18 upgrade note', exact: true })).toBeVisible()
      await expect(details.locator('li').first()).toBeVisible()
    }
    const overflow = await dialog.evaluate(element => element.scrollWidth > element.clientWidth)
    expect(overflow).toBe(false)
    expectNoCardPageErrors(page)
  })
}
