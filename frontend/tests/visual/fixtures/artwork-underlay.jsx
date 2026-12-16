import React from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AuthProvider } from '../../../src/contexts/AuthContext'
import { SettingsProvider } from '../../../src/contexts/SettingsContext'
import CardImage from '../../../src/components/CardImage'
import '../../../src/components/card-system/styles.css'
import '../../../src/index.css'
createRoot(document.getElementById('root')).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <AuthProvider><SettingsProvider>
      <div style={{ width: 240, height: 330 }}><CardImage src="/api/images/card/synthetic_en/large" underlaySrc="/api/images/card/synthetic_en/small" alt="Test card" loading="eager" /></div>
    </SettingsProvider></AuthProvider>
  </QueryClientProvider>
)
