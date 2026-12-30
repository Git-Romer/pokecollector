import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'

import { deleteWhatTrackKey, getWhatTrackConfiguration, saveWhatTrackKey } from '../api/client'
import { SettingsCard } from './ui/SettingsControls'

const ERRORS = {
  invalid_key: 'settings.whattrackInvalidKey',
  limit_reached: 'settings.whattrackLimitReached',
  unavailable: 'settings.whattrackUnavailable',
}

export default function WhatTrackSettingsCard({ t }) {
  const queryClient = useQueryClient()
  const { data } = useQuery({ queryKey: ['whattrack-configuration'], queryFn: getWhatTrackConfiguration })
  const [apiKey, setApiKey] = useState('')
  const [busy, setBusy] = useState(false)
  const configured = data?.configured === true

  const run = async (action, successKey) => {
    setBusy(true)
    try {
      queryClient.setQueryData(['whattrack-configuration'], await action())
      queryClient.removeQueries({ queryKey: ['uk-prices'] })
      setApiKey('')
      toast.success(t(successKey))
    } catch (error) {
      toast.error(t(ERRORS[error?.response?.data?.detail] || 'settings.saveFailed'))
    } finally {
      setBusy(false)
    }
  }

  const save = (event) => {
    event.preventDefault()
    run(() => saveWhatTrackKey(apiKey.trim()), 'settings.whattrackSaved')
  }

  return (
    <SettingsCard>
      <form onSubmit={save} className="px-4 py-4 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
          <div>
            <p className="text-sm font-semibold text-text-primary">{t('settings.whattrackTitle')}</p>
            <p className="text-xs text-text-muted mt-1 max-w-2xl">{t('settings.whattrackDesc')}</p>
          </div>
          <span className={`self-start rounded-full px-2.5 py-1 text-[11px] font-bold ${configured ? 'bg-green/15 text-green' : 'bg-bg-elevated text-text-muted'}`}>
            {configured ? t('settings.whattrackOn') : t('settings.whattrackOff')}
          </span>
        </div>
        <div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label htmlFor="whattrack-api-key" className="text-xs font-semibold text-text-primary">{t('settings.whattrackKey')}</label>
            {data?.key_help_url && (
              <a href={data.key_help_url} target="_blank" rel="noreferrer" className="text-[11px] font-semibold text-brand-yellow hover:underline">
                {t('settings.whattrackGetKey')} ↗
              </a>
            )}
          </div>
          <input
            id="whattrack-api-key"
            type="password"
            autoComplete="off"
            value={apiKey}
            onChange={event => setApiKey(event.target.value)}
            placeholder={configured ? t('settings.whattrackKeyConfigured') : t('settings.whattrackKeyPlaceholder')}
            className="input mt-1.5 w-full text-xs font-mono"
          />
        </div>
        <div className="flex flex-wrap justify-end gap-2">
          {configured && (
            <button
              type="button"
              disabled={busy}
              onClick={() => run(deleteWhatTrackKey, 'settings.whattrackRemoved')}
              className="btn-ghost px-2.5 py-1.5 text-xs text-brand-red disabled:opacity-50"
            >
              {t('settings.whattrackRemove')}
            </button>
          )}
          <button type="submit" disabled={busy || !apiKey.trim()} className="btn-primary-sm disabled:opacity-50">
            {busy ? t('common.saving') : t('settings.whattrackSave')}
          </button>
        </div>
      </form>
    </SettingsCard>
  )
}
