import { execFileSync, spawnSync } from 'node:child_process'
import { readFileSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { resolve, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { setTimeout } from 'node:timers/promises'

// Coordination only: never generates a review stamp or changes either validator.
// A superseded head cannot satisfy checks for the new head. The replacement
// synchronize/edited event still has to pass its own unchanged validation.
export async function validateCurrentCandidate({ event, eventName, repository, mode, api, run, settle }) {
  if (!['version', 'release-notes'].includes(mode)) throw new Error('Unknown validation mode')
  if (eventName !== 'pull_request') return run(null)
  const number = event.number, head = event.pull_request?.head?.sha
  const base = event.pull_request?.base?.ref
  if (!Number.isSafeInteger(number) || number < 1 || !/^[a-f0-9]{40}$/.test(head ?? '') ||
      !base || event.repository?.full_name !== repository) throw new Error('Invalid PR event')
  const snapshot = async () => {
    const pr = await api(`repos/${repository}/pulls/${number}`)
    if (pr.number !== number || !['open', 'closed'].includes(pr.state) ||
        !/^[a-f0-9]{40}$/.test(pr.head?.sha ?? '') || !pr.base?.ref ||
        pr.base.repo?.full_name !== repository) throw new Error('Invalid live PR')
    if (pr.state === 'open' && pr.head.sha === head && pr.base.ref !== base) {
      throw new Error('PR target changed on the same head; require validation against the new target')
    }
    return pr
  }
  const obsolete = pr => pr.state !== 'open' || pr.head.sha !== head
  const identity = pr => JSON.stringify([pr.body, pr.draft])
  await settle()
  let current = await snapshot()
  for (let attempt = 0; attempt < 2; attempt++) {
    if (obsolete(current)) {
      console.log('Superseded PR event; the current head/target has its own check.')
      return 0
    }
    const result = await run(current)
    const latest = await snapshot()
    if (obsolete(latest)) {
      console.log('PR advanced during validation; retiring this obsolete result.')
      return 0
    }
    if (mode === 'version' || identity(current) === identity(latest)) return result
    current = latest
  }
  console.error('PR notes/readiness kept changing during validation. Wait for the latest edited/ready check; no review has been approved.')
  return 1
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  let directory
  try {
    const [mode, separator, ...command] = process.argv.slice(2)
    if (separator !== '--' || !command.length) throw new Error('Usage: ci-validation.mjs version|release-notes -- <validator> [arguments]')
    const event = JSON.parse(readFileSync(process.env.GITHUB_EVENT_PATH, 'utf8'))
    const repository = process.env.GITHUB_REPOSITORY
    if (!/^[\w.-]+\/[\w.-]+$/.test(repository ?? '')) throw new Error('Invalid repository')
    directory = mkdtempSync(join(tmpdir(), 'ci-validation-'))
    const input = join(directory, 'current-pr.json')
    process.exitCode = await validateCurrentCandidate({ event, repository, mode,
      eventName: process.env.GITHUB_EVENT_NAME,
      api: async path => JSON.parse(execFileSync('gh', ['api', path], { encoding: 'utf8', timeout: 30000, maxBuffer: 8 * 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe'] })),
      // A short, fixed coalescing window lets a coordinated head/body publication
      // settle; it does not retry failed checks or wait indefinitely for approval.
      settle: () => setTimeout(15000),
      run: async pr => {
        if (pr) writeFileSync(input, JSON.stringify(pr), { mode: 0o600 })
        const args = command.slice(1).map(arg => arg === '{pr}' ? input : arg)
        const child = spawnSync(command[0], args, { stdio: 'inherit', timeout: 120000 })
        if (child.error) throw child.error
        return child.status ?? 1
      },
    })
  } catch (error) {
    // Do not dump gh error objects: they can include captured API response text.
    console.error(error.message)
    process.exitCode = 1
  } finally {
    if (directory) rmSync(directory, { recursive: true, force: true })
  }
}
