import { BookOpen, FolderInput, PackageCheck } from 'lucide-react'

import { useSettings } from '../contexts/SettingsContext'

// ─── Batch destination ─────────────────────────────────────────────────────
// Only physical lists can take a card this batch actually adds: a Binder or a
// Real Deck holds exact owned copies, so the backend can file the new card
// there. Planned binders/decks are things you collect *towards*, not places a
// scanned card can physically go, so they are deliberately not offered.
function physicalScanDestinations(binders = []) {
  const lists = Array.isArray(binders) ? binders : []
  return {
    binders: lists.filter(binder => binder.binder_type === 'collection'),
    realDecks: lists.filter(binder => binder.binder_type === 'physical_deck'),
  }
}

export function ScanDestinationField({ id, binders = [], value, onChange, disabled = false }) {
  const { t } = useSettings()
  const { binders: binderLists, realDecks } = physicalScanDestinations(binders)
  const hasLists = binderLists.length > 0 || realDecks.length > 0
  const hintId = `${id}-hint`

  return (
    <div className="rounded-2xl border border-border bg-bg-surface p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <label htmlFor={id} className="block text-[10px] font-black uppercase tracking-[0.2em] text-text-muted">
            {t('scanner.destinationLabel')}
          </label>
          <p id={hintId} className="mt-1 text-xs leading-relaxed text-text-muted">{t('scanner.destinationHint')}</p>
        </div>
        <FolderInput size={16} className="mt-0.5 flex-shrink-0 text-brand-red/70" aria-hidden />
      </div>
      <select
        id={id}
        value={value}
        onChange={event => onChange(event.target.value)}
        disabled={disabled || !hasLists}
        aria-describedby={hintId}
        className="select mt-3 w-full"
      >
        <option value="">{t('scanner.destinationNone')}</option>
        {binderLists.length > 0 && (
          <optgroup label={t('scanner.destinationBinders')}>
            {binderLists.map(binder => (
              <option key={binder.id} value={String(binder.id)}>{binder.name}</option>
            ))}
          </optgroup>
        )}
        {realDecks.length > 0 && (
          <optgroup label={t('scanner.destinationRealDecks')}>
            {realDecks.map(deck => (
              <option key={deck.id} value={String(deck.id)}>{deck.name}</option>
            ))}
          </optgroup>
        )}
      </select>
      {!hasLists && (
        <p className="mt-2 text-xs text-text-muted">{t('scanner.destinationEmpty')}</p>
      )}
    </div>
  )
}

// The last thing above the start button: one quiet line that says where the
// staged photos are about to go, so the choice in the panel above cannot be
// forgotten at the moment the batch is submitted.
export function ScanDestinationSummary({ binder }) {
  const { t } = useSettings()

  if (!binder) {
    return (
      <p className="flex items-center justify-center gap-1.5 text-xs text-text-muted">
        <FolderInput size={13} className="flex-shrink-0 opacity-70" aria-hidden />
        {t('scanner.destinationSummaryNone')}
      </p>
    )
  }

  const Icon = binder.binder_type === 'physical_deck' ? PackageCheck : BookOpen
  return (
    <p className="flex min-w-0 items-center justify-center gap-1.5 text-xs text-text-secondary">
      <Icon size={13} className="flex-shrink-0 text-brand-red" aria-hidden />
      <span className="truncate">{t('scanner.destinationSummary').replace('{name}', binder.name)}</span>
    </p>
  )
}
