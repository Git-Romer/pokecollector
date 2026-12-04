import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import api from '../api/client'
import { useAuth } from './AuthContext'
import { useSettings } from './SettingsContext'
import Modal from '../components/ui/Modal'
import ReleaseMarkdown from '../components/ReleaseMarkdown'
import { newerSeenVersion, selectReleaseNotes, advanceReleaseBaseline, releaseNoteSections } from '../utils/releaseNotes'

const ReleaseNotesContext = createContext({ openReleaseNotes: () => {}, available: false })
export const useReleaseNotes = () => useContext(ReleaseNotesContext)
const storageKey = id => `pc.releaseNotesSeen.${id ?? 'single'}`
function readSeen(id) {
  try { return localStorage.getItem(storageKey(id)) } catch { return null }
}

export function ReleaseNotesProvider({ children }) {
  const { user, loading: authLoading } = useAuth()
  const { settings, loaded, updateSettings, t } = useSettings()
  const [manual, setManual] = useState(false)
  const [baseline, setBaseline] = useState(null)
  const [localSeen, setLocalSeen] = useState(() => readSeen(user?.id))
  useEffect(() => {
    setLocalSeen(readSeen(user?.id))
    setManual(false)
    const onStorage = event => {
      if (event.key === storageKey(user?.id)) setLocalSeen(event.newValue)
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [user?.id])
  const { data } = useQuery({
    queryKey: ['release-notes', user?.id],
    queryFn: () => api.get('/releases/').then(response => response.data),
    enabled: loaded && !authLoading,
    staleTime: 60 * 60 * 1000,
    retry: false,
    refetchInterval: query => query.state.data?.current_release_available === false ? 60_000 : false,
  })
  useEffect(() => {
    if (!loaded || authLoading || data?.current_version !== __APP_VERSION__ || data?.current_release_available === false) return
    const key = `${storageKey(user?.id)}.loaded`
    let previous = null
    try { previous = JSON.parse(localStorage.getItem(key)) } catch { /* First use or unavailable storage. */ }
    const record = advanceReleaseBaseline(previous, __APP_VERSION__)
    try { localStorage.setItem(key, JSON.stringify(record)) } catch { /* Keep this document's baseline in memory. */ }
    setBaseline({ owner: user?.id ?? 'single', from: record.from })
  }, [user?.id, loaded, authLoading, data?.current_version, data?.current_release_available])
  const seen = newerSeenVersion(localSeen, settings.release_notes_seen_version)
  const since = newerSeenVersion(seen, baseline?.from)
  const baselineReady = baseline?.owner === (user?.id ?? 'single')
  const entries = useMemo(() => loaded && (manual || (baselineReady && data?.current_release_available !== false))
    ? selectReleaseNotes(data, __APP_VERSION__, since, manual) : [], [data, loaded, baselineReady, since, manual])
  const allEntries = selectReleaseNotes(data, __APP_VERSION__, null, true)
  const close = () => {
    if (manual) { setManual(false); return }
    setManual(false)
    const version = newerSeenVersion(seen, __APP_VERSION__)
    setLocalSeen(version)
    try { localStorage.setItem(storageKey(user?.id), version) } catch { /* Memory still prevents a repeat in this tab. */ }
    // The existing settings API keeps the acknowledgement per user. Local fallback
    // avoids repeating the dialog on this device when the request fails offline.
    updateSettings({ release_notes_seen_version: version }).catch(() => {})
  }
  return (
    <ReleaseNotesContext.Provider value={{ openReleaseNotes: () => setManual(true), available: allEntries.length > 0 }}>
      {children}
      {entries.length > 0 && (
        <Modal isOpen title={t(manual ? 'releaseNotes.historyTitle' : 'releaseNotes.title')} onClose={close} size="md">
          <div className="px-4 lg:px-5 py-4 text-left">
            <p className="text-sm text-text-muted mb-4">{t(manual ? 'releaseNotes.historyIntro' : 'releaseNotes.intro')}</p>
            <div className="space-y-5">
              {entries.map(entry => (
                <section key={entry.version} aria-label={`v${entry.version}`}>
                  {manual ? (
                    <details open={entry.version === __APP_VERSION__} className="group">
                      <summary className="font-bold text-text-primary cursor-pointer py-2 break-words">v{entry.version}</summary>
                      <ReleaseEntryContent entry={entry} full t={t} />
                    </details>
                  ) : <>
                    <h3 className="font-bold text-text-primary mb-2">v{entry.version}</h3>
                    <ReleaseEntryContent entry={entry} t={t} />
                  </>}
                </section>
              ))}
            </div>
            <div className="flex justify-end mt-6"><button type="button" className="btn-primary" onClick={close}>{t('releaseNotes.gotIt')}</button></div>
          </div>
        </Modal>
      )}
    </ReleaseNotesContext.Provider>
  )
}

function ReleaseEntryContent({ entry, full = false, t }) {
  const notes = full && entry.notes?.en
  const highlights = entry.highlights?.en || []
  const sections = notes ? releaseNoteSections(notes) : null
  return <div className="min-w-0 break-words [overflow-wrap:anywhere]">
    {sections ? <>
      <ReleaseMarkdown>{sections.notes}</ReleaseMarkdown>
      {sections.technical && <details className="mt-3">
        <summary className="cursor-pointer text-sm text-text-muted py-2">{t('releaseNotes.technicalChangelog')}</summary>
        <ReleaseMarkdown>{sections.technical}</ReleaseMarkdown>
      </details>}
    </> : (
      <ul className="list-disc pl-5 space-y-2 text-sm text-text-secondary leading-relaxed">
        {highlights.map((text, index) => <li key={index}>{text}</li>)}
      </ul>
    )}
    <a className="inline-block text-sm text-brand-primary mt-3 hover:underline" href={`https://github.com/Git-Romer/pokecollector/releases/tag/v${entry.version}`} target="_blank" rel="noreferrer">{t('releaseNotes.fullNotes')}</a>
  </div>
}
