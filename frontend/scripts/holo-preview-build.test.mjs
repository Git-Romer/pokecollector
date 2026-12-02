import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import crypto from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
test('preview export includes the shared geometry and hashes every layout input', async () => {
  const temporary = await fs.mkdtemp(path.join(os.tmpdir(), 'holo-geometry-build-'))
  try {
    const output = path.join(temporary, 'preview')
    const result = spawnSync(process.execPath, [path.join(root, 'scripts/build-holo-preview.mjs'), output, '/holo-contributions/collection-preview/'], { encoding: 'utf8', timeout: 30000 })
    assert.equal(result.status, 0, result.stderr)
    const original = await fs.readFile(path.join(root, 'src/components/HoloGeometry.css'))
    assert.deepEqual(await fs.readFile(path.join(output, 'collection-geometry.css')), original)
    const foil = await fs.readFile(path.join(root, 'src/components/HoloUploadedFoil.css'))
    assert.deepEqual(await fs.readFile(path.join(output, 'collection-foil.css')), foil)
    const provenance = JSON.parse(await fs.readFile(path.join(output, 'provenance.json'), 'utf8'))
    for (const input of ['src/components/HoloGeometry.css', 'src/components/HoloUploadedFoil.css', 'src/holo-preview.css']) {
      const bytes = await fs.readFile(path.join(root, input))
      assert.equal(provenance.sources[input], crypto.createHash('sha256').update(bytes).digest('hex'))
    }
  } finally { await fs.rm(temporary, { recursive: true, force: true }) }
})
