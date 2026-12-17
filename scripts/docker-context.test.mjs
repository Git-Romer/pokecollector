import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const ignoreRules = fs.readFileSync(path.join(root, '.dockerignore'), 'utf8')
  .split(/\r?\n/).map(line => line.trim()).filter(line => line && !line.startsWith('#'))

// Configuration regressions, not a substitute for inspecting a real build context.
test('the root build context excludes generated backend authentication material', () => {
  assert.ok(ignoreRules.includes('backend/data/auth'), 'backend/data/auth must be excluded from the build context')
})

test('both Dockerfiles use the reviewed root ignore file without a specific override', () => {
  for (const dockerfile of ['backend/Dockerfile', 'frontend/Dockerfile']) {
    assert.equal(fs.existsSync(path.join(root, `${dockerfile}.dockerignore`)), false,
      `${dockerfile}.dockerignore takes precedence and needs its own context review`)
  }
})

test('backend catalogue data remains an explicit tracked build input', () => {
  assert.ok(fs.statSync(path.join(root, 'backend/data/pokedex.json')).isFile())
  assert.ok(!ignoreRules.includes('backend/data'), 'do not exclude tracked catalogue data with authentication files')
  assert.match(fs.readFileSync(path.join(root, 'backend/Dockerfile'), 'utf8'), /^COPY backend\/ \.\s*$/m)
})
