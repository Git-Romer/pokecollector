import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { ProtectedRoutes } from './App'

const authState = vi.hoisted(() => ({ current: null }))

vi.mock('./contexts/AuthContext', () => ({
  useAuth: () => authState.current,
  AuthProvider: ({ children }) => children,
}))

vi.mock('./contexts/SettingsContext', () => ({
  useSettings: () => ({ t: key => key }),
  SettingsProvider: ({ children }) => children,
}))

const generatedAdmin = {
  id: 1,
  username: 'admin',
  role: 'admin',
  must_change_password: true,
}

function renderGate({ user = generatedAdmin, multiUser, path = '/__gate__' }) {
  authState.current = {
    user,
    loading: false,
    connectionError: null,
    multiUser,
    retryConnection: () => {},
    updateCurrentUser: () => {},
  }
  return renderToStaticMarkup(createElement(
    QueryClientProvider,
    { client: new QueryClient({ defaultOptions: { mutations: { retry: false } } }) },
    createElement(
      MemoryRouter,
      { initialEntries: [path] },
      createElement(ProtectedRoutes),
    ),
  ))
}

describe('protected-route password gate', () => {
  it('shows the forced-change screen for a generated admin in multi-user mode', () => {
    const html = renderGate({ multiUser: true })

    expect(html).toContain('settings.users.changePassword')
    expect(html).toContain('settings.users.forcePasswordChange')
  })

  it('does not gate a single-user auto-authenticated admin with the same flag', () => {
    const html = renderGate({ multiUser: false })

    expect(html).not.toContain('settings.users.changePassword')
  })

  it('does not gate a multi-user session whose password does not need changing', () => {
    const html = renderGate({
      multiUser: true,
      user: { ...generatedAdmin, must_change_password: false },
    })

    expect(html).not.toContain('settings.users.changePassword')
  })
})
