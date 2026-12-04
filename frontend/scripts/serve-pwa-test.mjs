// Test harness for tests/pwa: builds the app with the PWA default on, then serves dist/
// with vite preview on a fixed local port (design §9.2 P3 task 12).
import { execSync } from 'node:child_process'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { preview } from 'vite'

const root = resolve(fileURLToPath(import.meta.url), '..', '..')

execSync('npm run build', {
  cwd: root,
  stdio: 'inherit',
  env: { ...process.env, VITE_PWA_DEFAULT: 'on' },
})

const admin = { id: 1, username: 'admin', role: 'admin', avatar_id: null, must_change_password: false }
const fixtureResponses = {
  '/api/auth/mode': { multi_user: false, locked: false }, '/api/auth/me': admin,
  '/api/health': { status: 'ok', service: 'pokemon-tcg-collection', api_level: 1, features: ['idempotency-v1'] },
  '/api/settings/': { language: 'en', currency: 'EUR' }, '/api/settings/exchange-rate': { rate: 1 },
  '/api/sets/': [], '/api/cards/custom': [], '/api/settings/tcgdex-filter-languages': ['en'],
  '/api/settings/scanner': { provider: 'none', providers: [], request_timeout_seconds: 60 },
  '/api/dashboard/': { recent_additions: [], top_cards: [] }, '/api/analytics/investment-tracker': [],
  '/api/cards/recognize/jobs': { jobs: [] }, '/api/sync/status': { is_running: false, is_price_sync_running: false },
}
const server = await preview({
  // Native HTTP fixtures avoid DevTools request interception during worker activation.
  plugins: [{ name: 'pwa-test-api', configurePreviewServer(server) {
    server.middlewares.use((request, response, next) => {
      const path = new URL(request.url, 'http://localhost').pathname
      if (!path.startsWith('/api/')) return next()
      response.setHeader('Content-Type', 'application/json')
      response.end(JSON.stringify(fixtureResponses[path] ?? {}))
    })
  } }],
  root,
  preview: { host: '127.0.0.1', port: 4175, strictPort: true },
})
server.printUrls()

const stop = () => server.httpServer.close(() => process.exit(0))
process.on('SIGINT', stop)
process.on('SIGTERM', stop)
