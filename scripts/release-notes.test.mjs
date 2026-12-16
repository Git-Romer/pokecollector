import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFileSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { parseNotes, reviewKey, validatePR, releaseBody } from './release-notes.mjs'

const root = new URL('../', import.meta.url)
const head = 'a'.repeat(40)
const notes = '## Release notes\n\n- Fix updating from an older tab.\n'
const reviewed = body => ({ body: body + `\n<!-- release-notes-reviewed: ${reviewKey(body, head)} -->`, head: { sha: head }, draft: false })

test('extracts just the English notes, not the rest of the PR', () => {
  assert.equal(parseNotes('## Purpose\nA description.\n' + notes + '\n## Validation\n- Tests pass.').en[0], 'Fix updating from an older tab.')
  assert.equal(parseNotes(notes).de, undefined)
})
test('requires English bullets and rejects template placeholders and duplicate sections', () => {
  for (const body of ['', notes.replace('- Fix updating from an older tab.', '### Deutsch\n- Nur Deutsch.'), notes.replace('Fix updating from an older tab.', 'TODO'), notes + notes, notes.replace('- Fix updating from an older tab.', '<!-- - Add a summary -->')]) {
    assert.throws(() => parseNotes(body))
  }
})
test('rejects nested or unterminated comments instead of constructing new markup', () => {
  for (const comment of ['<!-- outer <!-- inner --> tail -->', '<!-- unfinished']) {
    assert.throws(() => parseNotes(notes.replace('older tab.', `older tab. ${comment}`)), /comment/i)
  }
  for (const ending of ['-->', '--!>']) {
    assert.equal(parseNotes(`<!-- ordinary template guidance ${ending}\n` + notes).en[0], 'Fix updating from an older tab.')
  }
})
test('final review becomes stale when the head or release notes change', () => {
  const pr = reviewed(notes)
  assert.doesNotThrow(() => validatePR(pr))
  assert.throws(() => validatePR({ ...pr, head: { sha: 'b'.repeat(40) } }), /review/i)
  assert.throws(() => validatePR({ ...pr, body: pr.body.replace('Fix updating', 'Improve updating') }), /review/i)
  assert.doesNotThrow(() => validatePR({ ...pr, body: '## Purpose\nUpdated context.\n' + pr.body }))
})
test('drafts require notes but can defer the final review stamp', () => {
  assert.doesNotThrow(() => validatePR({ body: notes, head: { sha: head }, draft: true }))
  assert.throws(() => validatePR({ body: '', head: { sha: head }, draft: true }))
})
test('published body contains reviewed highlights and preserves generated credits and comparison', () => {
  const generated = '* Fix by @contributor in #123\n\n**Full Changelog**: https://github.com/Git-Romer/pokecollector/compare/v1.0.0...v1.1.0'
  const body = releaseBody(reviewed(notes), generated)
  assert.match(body, /## Release notes\n\n- Fix updating/)
  assert.doesNotMatch(body, /### English|### Deutsch/)
  assert.match(body, /@contributor/)
  assert.match(body, /Full Changelog/)
  assert.doesNotMatch(body, /release-notes-reviewed/)
  assert.throws(() => releaseBody({ body: notes, head: { sha: head } }, generated))
})

test('PR and release workflows use the same validated notes contract', () => {
  const check = readFileSync(new URL('.github/workflows/release-notes.yml', root), 'utf8')
  assert.match(check, /synchronize/)
  assert.match(check, /edited/)
  assert.match(check, /release-notes.mjs check/)
  assert.match(check, /ci-validation.mjs release-notes -- node scripts\/release-notes.mjs check '\{pr\}'/)
  assert.match(check, /pull-requests: read/)
  assert.doesNotMatch(check, /pull_request_target|contents: write/)
  const release = readFileSync(new URL('.github/workflows/release.yml', root), 'utf8')
  assert.match(release, /release-notes.mjs build/)
  assert.match(release, /--notes-file/)
  assert.match(release, /Refresh reviewed notes when recovering a draft/)
  assert.match(release, /release_is_draft == 'true'/)
  assert.doesNotMatch(release, /--generate-notes/)
})

test('CLI builds the release body and fails closed on a stale review', t => {
  const dir = mkdtempSync(join(tmpdir(), 'release-notes-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const input = join(dir, 'pr.json'), generated = join(dir, 'generated.md'), output = join(dir, 'release.md')
  writeFileSync(input, JSON.stringify(reviewed(notes)))
  writeFileSync(generated, '* A linked contribution by @someone')
  const command = fileURLToPath(new URL('scripts/release-notes.mjs', root))
  assert.equal(spawnSync(process.execPath, [command, 'build', input, generated, output]).status, 0)
  assert.match(readFileSync(output, 'utf8'), /@someone/)
  writeFileSync(input, JSON.stringify({ ...reviewed(notes), head: { sha: 'b'.repeat(40) } }))
  assert.equal(spawnSync(process.execPath, [command, 'check', input]).status, 1)
})
