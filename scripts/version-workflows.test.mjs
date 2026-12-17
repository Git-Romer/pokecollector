import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
const root = resolve(import.meta.dirname, '..')

test('the version workflow checks all pushes and PR updates without path filters', () => {
  const source = readFileSync(resolve(root, '.github/workflows/version-check.yml'), 'utf8')
  assert.doesNotMatch(source, /^\s+paths(?:-ignore)?:/m)
  assert.match(source, /^  push:/m)
  assert.match(source, /^  pull_request:/m)
  assert.match(source, /--base/)
  assert.match(source, /--check-tags/)
  // Keep edited: a PR can retarget its base without changing its head SHA.
  // Skipping that required job could replace a real failure with a skipped success.
  assert.match(source, /types: \[opened, synchronize, reopened, edited, ready_for_review\]/)
  assert.doesNotMatch(source, /github.event.action != 'edited'/)
  assert.match(source, /github.run_id \|\| 'candidate'/)
  assert.match(source, /concurrency:/)
  // Push and PR checks can both be required on one SHA. Neither may cancel the other.
  assert.match(source, /group: version-\$\{\{ github.event_name \}\}-/)
  assert.match(source, /github.event.pull_request.head.repo.full_name/)
  assert.match(source, /ci-validation.mjs version -- node scripts\/check-version.mjs/)
  assert.match(source, /pull-requests: read/)
})

test('the write workflow runs trusted main and uses a dedicated token for fresh CI', () => {
  const source = readFileSync(resolve(root, '.github/workflows/weblate-version.yml'), 'utf8')
  assert.match(source, /workflow_run:/)
  assert.match(source, /workflows: \[Version Consistency\]/)
  assert.match(source, /branches: \[weblate-translations\]/)
  assert.match(source, /types: \[requested, completed\]/)
  assert.match(source, /workflow_run.head_repository.full_name == github.repository/)
  assert.doesNotMatch(source, /pull_request_target|download-artifact|workflow_run.head_sha/)
  assert.match(source, /refs\/heads\/main/)
  assert.match(source, /secrets\.WEBLATE_VERSION_TOKEN/)
  assert.match(source, /cancel-in-progress: false/)
  assert.doesNotMatch(source, /pull_request\.head\.sha|persist-credentials: true|contents: write/)
})
