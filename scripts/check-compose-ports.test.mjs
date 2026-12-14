import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

import { checkComposePorts } from './check-compose-ports.mjs'

const composeUrl = new URL('../docker-compose.yml', import.meta.url)
const compose = await readFile(composeUrl, 'utf8')

function replaceOnce(source, search, replacement) {
  assert.ok(source.includes(search), `Expected compose fixture to include ${search}`)
  return source.replace(search, replacement)
}

test('all bundled services, including the startup check, share the app network', () => {
  // Check each actual service block, not a similarly named documentation block.
  const services = compose.match(/^services:\n([\s\S]*?)(?=^\S|$(?![\s\S]))/m)?.[1]
  assert.ok(services)
  for (const name of ['postgres', 'backend', 'frontend', 'update-check']) {
    const block = services.match(new RegExp(`^  ${name}:\\n([\\s\\S]*?)(?=^  [a-zA-Z]|$(?![\\s\\S]))`, 'm'))?.[1]
    assert.ok(block, `Missing service ${name}`)
    assert.match(block, /^    networks:\n(?:      - app|      app:)/m, `${name} must reach the app network`)
  }
})

test('changing the frontend address also changes the default trusted proxy', () => {
  assert.ok(compose.includes('FORWARDED_ALLOW_IPS: ${FORWARDED_ALLOW_IPS:-${POKECOLLECTOR_FRONTEND_IP:-172.16.238.250}}'))
  assert.ok(compose.includes('ipv4_address: ${POKECOLLECTOR_FRONTEND_IP:-172.16.238.250}'))
})

test('the current compose host-port mappings are correct', () => {
  assert.deepEqual(checkComposePorts(compose), [])
})

test('backend requires the colon default form so an empty variable keeps the stable host port', () => {
  const mutated = replaceOnce(compose, '${BACKEND_PORT:-8000}', '${BACKEND_PORT-8000}')

  assert.ok(checkComposePorts(mutated).length > 0)
})

test('frontend requires the colon default form so an empty variable keeps the stable host port', () => {
  const mutated = replaceOnce(compose, '${FRONTEND_PORT:-3000}', '${FRONTEND_PORT-3000}')

  assert.ok(checkComposePorts(mutated).length > 0)
})

test('backend requires the expected published-port default', () => {
  const mutated = replaceOnce(compose, '${BACKEND_PORT:-8000}', '${BACKEND_PORT:-9000}')

  assert.ok(checkComposePorts(mutated).length > 0)
})

test('backend rejects a fully hardcoded port mapping', () => {
  const mutated = replaceOnce(compose, '"${BACKEND_PORT:-8000}:8000"', '"8000:8000"')

  assert.ok(checkComposePorts(mutated).length > 0)
})

test('frontend requires the expected container port', () => {
  const mutated = replaceOnce(compose, '"${FRONTEND_PORT:-3000}:80"', '"${FRONTEND_PORT:-3000}:8080"')

  assert.ok(checkComposePorts(mutated).length > 0)
})

test('another published port alongside the parameterised one is accepted', () => {
  const mutated = replaceOnce(
    compose,
    '      - "${BACKEND_PORT:-8000}:8000"',
    '      - "9000:9000"\n      - "${BACKEND_PORT:-8000}:8000"',
  )

  assert.deepEqual(checkComposePorts(mutated), [])
})

test('the mapping only counts inside the service ports list', () => {
  const mutated = replaceOnce(
    compose,
    '      - "${BACKEND_PORT:-8000}:8000"',
    '      - "${BACKEND_PORT-8000}:8000"\n    x-port-check:\n      - "${BACKEND_PORT:-8000}:8000"',
  )

  assert.ok(checkComposePorts(mutated).length > 0)
})

test('a service-shaped block outside the services section cannot stand in for a service', () => {
  const decoy = 'x-templates:\n  backend:\n    ports:\n      - "${BACKEND_PORT:-8000}:8000"\n\n'

  // The decoy is ignored and the real services still satisfy the check.
  assert.deepEqual(checkComposePorts(decoy + compose), [])

  // The decoy cannot mask a real service that is broken.
  const broken = replaceOnce(compose, '${BACKEND_PORT:-8000}', '${BACKEND_PORT-8000}')
  assert.ok(checkComposePorts(decoy + broken).length > 0)
})

test('an unrelated compose setting is not reported', () => {
  const mutated = replaceOnce(compose, 'POSTGRES_DB: pokemon_tcg', 'POSTGRES_DB: port_check_fixture')

  assert.deepEqual(checkComposePorts(mutated), [])
})
