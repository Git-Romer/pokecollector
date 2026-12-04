import { createHash } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'

// Ignore authoring guidance without joining fragments into new comment delimiters.
function withoutComments(body) {
  const output = []
  let inside = false
  for (const token of String(body ?? '').replace(/\r\n/g, '\n').split(/(<!--|--!?>)/)) {
    if (token === '<!--') {
      if (inside) throw new Error('Nested HTML comments are not allowed')
      inside = true
      output.push('\n')
    } else if (token === '-->' || token === '--!>') {
      if (!inside) throw new Error('Unexpected HTML comment closing delimiter')
      inside = false
    } else if (!inside) output.push(token)
  }
  if (inside) throw new Error('Unterminated HTML comment')
  return output.join('')
}

// Deliberately small shared contract: one English section with plain bullet highlights.
export function parseNotes(body) {
  const clean = withoutComments(body)
  const sections = [...clean.matchAll(/^## Release notes[ \t]*\n([\s\S]*?)(?=^## |$(?![\s\S]))/gm)]
  if (sections.length !== 1) throw new Error('Exactly one ## Release notes section is required')
  const markdown = sections[0][0].trim()
  const content = sections[0][1].trim()
  const lines = content.split('\n').map(line => line.trim()).filter(Boolean)
  if (!lines.length || lines.length > 12 || lines.some(line => !/^[-*] \S/.test(line))) throw new Error('Release notes: write 1–12 English bullet points')
  const result = { markdown, en: lines.map(line => line.slice(2)) }
  if (result.en.some(line => line.length > 500 || /^(TODO|TBD|N\/A|\.\.\.|Add a summary|Describe the change)[.! ]*$/i.test(line))) throw new Error('Release notes: replace the placeholder with actual release notes')
  return result
}

export function reviewKey(body, head) {
  if (!/^[a-f0-9]{40}$/.test(head ?? '')) throw new Error('A full PR head SHA is required')
  return `${head}:${createHash('sha256').update(parseNotes(body).markdown).digest('hex')}`
}

export function validatePR(pr, { final = !pr.draft } = {}) {
  const notes = parseNotes(pr.body)
  const key = reviewKey(pr.body, pr.head?.sha ?? pr.headRefOid)
  const stamps = [...String(pr.body).matchAll(/<!-- release-notes-reviewed: ([a-f0-9]{40}:[a-f0-9]{64}) -->/g)]
  if (final && (stamps.length !== 1 || stamps[0][1] !== key)) {
    throw new Error(`Final release-note review is missing or stale. Recheck the final diff and notes, then add: <!-- release-notes-reviewed: ${key} -->`)
  }
  return notes
}

export function releaseBody(pr, generated) {
  return `${validatePR(pr, { final: true }).markdown}\n\n## Technical changelog\n\n${generated.trim()}\n`
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const [command, input, generated, output] = process.argv.slice(2)
    const payload = JSON.parse(readFileSync(input, 'utf8'))
    const pr = payload.pull_request ?? payload
    if (command === 'check') validatePR(pr)
    else if (command === 'review-key') console.log(`<!-- release-notes-reviewed: ${reviewKey(pr.body, pr.head?.sha ?? pr.headRefOid)} -->`)
    else if (command === 'build') writeFileSync(output, releaseBody(pr, readFileSync(generated, 'utf8')))
    else throw new Error('Usage: release-notes.mjs check|review-key <PR JSON> OR build <PR JSON> <generated Markdown> <output>')
  } catch (error) { console.error(error.message); process.exitCode = 1 }
}
