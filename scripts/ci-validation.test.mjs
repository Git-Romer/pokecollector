import assert from 'node:assert/strict'
import { test } from 'node:test'
import { validatePR, reviewKey } from './release-notes.mjs'
import { mkdtempSync, writeFileSync, rmSync, readdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'

const sha = 'a'.repeat(40), next = 'b'.repeat(40)
const repo = 'Git-Romer/pokecollector'
const event = { number: 12, action: 'synchronize', repository: { full_name: repo }, pull_request: { number: 12, head: { sha }, base: { ref: 'main' } } }
const pr = { number: 12, state: 'open', body: 'old body', draft: false, head: { sha }, base: { ref: 'main', repo: { full_name: repo } } }

async function check(options = {}) {
  const { validateCurrentCandidate } = await import('./ci-validation.mjs')
  const calls = []
  const result = await validateCurrentCandidate({ event, eventName: 'pull_request', repository: repo, mode: 'release-notes',
    api: async path => { calls.push(path); return structuredClone(pr) },
    run: async candidate => { calls.push(candidate.body); return 0 },
    settle: async () => {}, ...options })
  return { result, calls }
}

test('validates current body for the exact event head, not an outdated event body', async () => {
  const { result, calls } = await check()
  assert.equal(result, 0)
  assert.deepEqual(calls, [`repos/${repo}/pulls/12`, 'old body', `repos/${repo}/pulls/12`])
})

test('superseded heads and closed PRs do not report obsolete failures', async () => {
  for (const live of [{ ...pr, head: { sha: next } }, { ...pr, state: 'closed' }]) {
    const { result } = await check({ api: async () => live, run: () => assert.fail('obsolete candidate executed') })
    assert.equal(result, 0)
  }
})

test('retargeting the same head cannot pass validation against the previous target', async () => {
  await assert.rejects(() => check({ api: async () => ({ ...pr, base: { ...pr.base, ref: 'other' } }) }), /target changed/)
})

test('a head update during a failed check retires that obsolete failure', async () => {
  let reads = 0
  const { result } = await check({ api: async () => ++reads === 1 ? pr : { ...pr, head: { sha: next } }, run: async () => 1 })
  assert.equal(result, 0)
})

test('changed release notes are revalidated, never automatically approved', async () => {
  let reads = 0
  const bodies = []
  const { result } = await check({ api: async () => ({ ...pr, body: ++reads === 1 ? 'old' : 'new' }), run: async live => { bodies.push(live.body); return live.body === 'new' ? 0 : 1 } })
  assert.equal(result, 0)
  assert.deepEqual(bodies, ['old', 'new'])
  const failed = await check({ run: async () => 1 })
  assert.equal(failed.result, 1, 'a current missing/stale stamp must fail')
})

test('a passing check cannot mask changed invalid notes or a draft-to-ready transition', async () => {
  let reads = 0
  const bodies = []
  const { result } = await check({ api: async () => ({ ...pr, body: ++reads === 1 ? 'reviewed' : 'invalid' }), run: async live => { bodies.push(live.body); return live.body === 'reviewed' ? 0 : 1 } })
  assert.equal(result, 1)
  assert.deepEqual(bodies, ['reviewed', 'invalid'])
  reads = 0
  const transition = await check({ api: async () => ({ ...pr, draft: ++reads === 1 }), run: async live => live.draft ? 0 : 1 })
  assert.equal(transition.result, 1)
})

test('continuously edited notes fail closed after bounded revalidation', async () => {
  let reads = 0, runs = 0
  const { result } = await check({ api: async () => ({ ...pr, body: String(++reads) }), run: async () => { runs++; return 0 } })
  assert.equal(result, 1)
  assert.equal(runs, 2)
})

test('API errors and mismatched PR identities fail closed', async () => {
  await assert.rejects(() => check({ api: async () => { throw new Error('API unavailable') } }), /API unavailable/)
  for (const live of [{ ...pr, number: 13 }, { ...pr, head: {} }, { ...pr, base: { ...pr.base, repo: { full_name: 'other/repo' } } }]) {
    await assert.rejects(() => check({ api: async () => live }), /Invalid live PR/)
  }
})

test('version checks ignore note edits but keep current candidate failures', async () => {
  let reads = 0
  const { result } = await check({ mode: 'version', api: async () => ({ ...pr, body: String(++reads) }), run: async () => 1 })
  assert.equal(result, 1)
})

test('push and manual checks remain mandatory without a PR lookup', async () => {
  for (const eventName of ['push', 'workflow_dispatch']) {
    const { result } = await check({ eventName, event: {}, api: () => assert.fail('unnecessary PR lookup'), run: async () => 1 })
    assert.equal(result, 1)
  }
})

test('coordination preserves the real final release-note validator', async () => {
  const notes = '## Release notes\n\n- Improve workflow coordination.\n'
  const reviewed = notes + `\n<!-- release-notes-reviewed: ${reviewKey(notes, sha)} -->`
  const run = async live => {
    try { validatePR(live); return 0 } catch { return 1 }
  }
  for (const [body, draft, expected] of [
    ['', false, 1], [notes, false, 1], [reviewed, false, 0],
    [reviewed.replace('Improve workflow', 'Change workflow'), false, 1],
    [reviewed.replace(sha, next), false, 1], [notes, true, 0], ['', true, 1],
  ]) {
    const { result } = await check({ api: async () => ({ ...pr, body, draft }), run })
    assert.equal(result, expected)
  }
})

test('CLI propagates real validator exits and cleans temporary input files', t => {
  const dir = mkdtempSync(join(tmpdir(), 'ci-validation-test-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const input = join(dir, 'pr.json'), payload = join(dir, 'event.json')
  writeFileSync(payload, '{}')
  const env = { ...process.env, TMPDIR: dir, GITHUB_EVENT_NAME: 'push', GITHUB_EVENT_PATH: payload, GITHUB_REPOSITORY: repo }
  const wrapper = fileURLToPath(new URL('./ci-validation.mjs', import.meta.url))
  const validator = fileURLToPath(new URL('./release-notes.mjs', import.meta.url))
  const args = [wrapper, 'release-notes', '--', process.execPath, validator, 'check', input]
  writeFileSync(input, JSON.stringify(pr))
  const failed = spawnSync(process.execPath, args, { env, encoding: 'utf8', timeout: 10000 })
  assert.equal(failed.status, 1)
  assert.match(failed.stderr, /Exactly one/)
  const notes = '## Release notes\n\n- Improve workflow coordination.\n'
  writeFileSync(input, JSON.stringify({ ...pr, body: notes + `\n<!-- release-notes-reviewed: ${reviewKey(notes, sha)} -->` }))
  assert.equal(spawnSync(process.execPath, args, { env, encoding: 'utf8', timeout: 10000 }).status, 0)
  assert.deepEqual(readdirSync(dir).sort(), ['event.json', 'pr.json'])
})
