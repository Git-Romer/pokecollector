import { useRef, useState } from 'react'
import Modal from './ui/Modal'
import CardImage from './CardImage'
import { resolveCardImageUrl } from '../utils/imageUrl'
import { bulkAddToCollection } from '../api/client'
import { createBulkCollectionDraft, bulkCollectionItems } from '../utils/bulkCollectionDraft'

// Reuses the collection API's per-item commit contract. Never replay a batch
// after a partial result or an uncertain transport failure.
export default function BulkCollectionAddReview({ cards, lang, t, onClose, onFinished, onResult }) {
  const [draft, setDraft] = useState(() => createBulkCollectionDraft(cards))
  const [pending, setPending] = useState(false)
  const [outcome, setOutcome] = useState(null)
  const submitting = useRef(false)
  const items = bulkCollectionItems(draft, lang)
  const updateQuantity = (id, variant, value) => setDraft(previous => previous.map(row => row.card.id === id
    ? { ...row, quantities: { ...row.quantities, [variant]: value } } : row))

  const submit = async () => {
    if (submitting.current || !items) return
    submitting.current = true
    setPending(true)
    try {
      const result = await bulkAddToCollection(items)
      onResult(result)
      if (result.failed === 0) onFinished()
      else setOutcome({ errors: result.errors || [], partial: true })
    } catch {
      // A lost response does not prove that the server wrote nothing.
      onResult(null)
      setOutcome({ errors: [], partial: false })
    } finally {
      setPending(false)
    }
  }

  return <Modal isOpen onClose={pending ? undefined : outcome ? onFinished : onClose} title={t('setBulkAdd.review')} size="lg">
    <div className="space-y-4 p-4 sm:p-5">
      {outcome ? <div role="alert" className="space-y-3">
        <p>{t(outcome.partial ? 'setBulkAdd.partial' : 'setBulkAdd.uncertain')}</p>
        <ul className="space-y-1 break-words text-sm text-text-secondary">{outcome.errors.map((error, index) => <li key={index}>{error}</li>)}</ul>
        <button type="button" className="btn-primary" onClick={onFinished}>{t('common.close')}</button>
      </div> : <>
        <p className="text-sm text-text-secondary">{t('setBulkAdd.instructions')}</p>
        <div className="max-h-[50dvh] overflow-y-auto space-y-3 pr-1">
          {draft.map(({ card, quantities, condition }) => <fieldset disabled={pending} key={card.id} className="min-w-0 rounded-xl border border-border bg-bg-elevated/40 p-3 sm:p-4">
            <legend className="sr-only">{card.name} · {card.number}</legend>
            <div className="flex items-start gap-3 sm:gap-4">
              <div className="w-16 shrink-0 overflow-hidden rounded-lg sm:w-20">
                <CardImage src={resolveCardImageUrl(card)} alt={card.name} className="aspect-[63/88] w-full object-contain" compactError />
              </div>
              <div className="min-w-0 flex-1 space-y-3">
                <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                  <h3 className="text-sm font-semibold text-text-primary break-words">{card.name}</h3>
                  <span className="text-xs tabular-nums text-text-muted">#{card.number}</span>
                </div>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  {Object.entries(quantities).map(([variant, value]) => <label key={variant} className="text-sm">
                    <span className="block text-text-secondary mb-1">{variant}</span>
                    <input type="number" min="0" max="999" step="1" inputMode="numeric" className="input w-full" value={value}
                      aria-label={`${variant}: ${card.name}`} onChange={event => updateQuantity(card.id, variant, event.target.value)} />
                  </label>)}
                  <label className="col-span-2 text-sm sm:col-span-1"><span className="block text-text-secondary mb-1">{t('card.condition')}</span>
                    <select className="select w-full" value={condition} onChange={event => setDraft(previous => previous.map(row => row.card.id === card.id ? { ...row, condition: event.target.value } : row))}>
                      {['Mint', 'NM', 'LP', 'MP', 'HP'].map(value => <option key={value} value={value}>{value}</option>)}
                    </select>
                  </label>
                </div>
              </div>
            </div>
          </fieldset>)}
        </div>
        {!items && <p role="status" className="text-sm text-brand-red">{t('setBulkAdd.invalid')}</p>}
        <div className="flex flex-col-reverse gap-2 border-t border-border pt-4 sm:flex-row sm:justify-end">
          <button type="button" className="btn-ghost" disabled={pending} onClick={onClose}>{t('common.cancel')}</button>
          <button type="button" className="btn-primary" disabled={pending || !items} onClick={submit}>{pending ? t('card.adding') : t('cardSearch.addSelected')}</button>
        </div>
      </>}
    </div>
  </Modal>
}
