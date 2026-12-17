import { useEffect, useRef, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import Modal from './ui/Modal'
import CardImage from './CardImage'
import { resolveCardImageUrl } from '../utils/imageUrl'
import { bulkAddToCollection } from '../api/client'
import { createBulkCollectionDraft, bulkCollectionItems } from '../utils/bulkCollectionDraft'

// Reuses the collection API's per-item commit contract. Never replay a batch
// after a partial result or an uncertain transport failure.
export default function BulkCollectionAddReview({ cards, lang, t, onClose, onFinished, onResult, onSelectTarget, isOpen = true }) {
  const [draft, setDraft] = useState(() => createBulkCollectionDraft(cards))
  const [pending, setPending] = useState(false)
  const [outcome, setOutcome] = useState(null)
  const [menuOpen, setMenuOpen] = useState(false)
  const actionsRef = useRef(null)
  const arrowRef = useRef(null)
  useEffect(() => {
    if (!menuOpen) return undefined
    const dismiss = event => {
      if (!actionsRef.current?.contains(event.target)) setMenuOpen(false)
    }
    document.addEventListener('pointerdown', dismiss)
    actionsRef.current?.querySelector('[role="menuitem"]')?.focus()
    return () => document.removeEventListener('pointerdown', dismiss)
  }, [menuOpen])
  const menuKeyDown = event => {
    if (!menuOpen) return
    const options = Array.from(actionsRef.current.querySelectorAll('[role="menuitem"]'))
    const index = options.indexOf(document.activeElement)
    if (event.key === 'Escape') {
      event.stopPropagation()
      setMenuOpen(false)
      arrowRef.current?.focus()
    } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
      event.preventDefault()
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length
      options[next]?.focus()
    } else if (event.key === 'Tab') setMenuOpen(false)
  }
  const [wishlistError, setWishlistError] = useState(null)
  const [wishlistUncertain, setWishlistUncertain] = useState(false)
  const wishlistKey = useRef(null)
  const wishlistSubmitting = useRef(false)
  const selectTarget = async target => {
    if (pending || wishlistSubmitting.current || wishlistUncertain) return
    setMenuOpen(false)
    if (target !== 'wishlist') { onSelectTarget(target, undefined, items); return }
    wishlistSubmitting.current = true
    setPending(true)
    setWishlistError(null)
    if (!wishlistKey.current) wishlistKey.current = globalThis.crypto?.randomUUID?.() || `wishlist_${Date.now()}_${Math.random().toString(36).slice(2)}`
    try { await onSelectTarget(target, wishlistKey.current) }
    catch (error) {
      const uncertain = !error.response || error.response.status >= 500
      setWishlistUncertain(uncertain)
      setWishlistError(t(uncertain ? 'setSelection.wishlistUncertain' : 'setSelection.wishlistFailed'))
    } finally { wishlistSubmitting.current = false; setPending(false) }
  }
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

  return <Modal isOpen={isOpen} onClose={pending ? undefined : outcome ? onFinished : onClose} title={t('setBulkAdd.review')} size="lg">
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
        {wishlistError && <p role="alert" className="text-sm text-brand-red">{wishlistError}</p>}
        {!items && <p role="status" className="text-sm text-brand-red">{t('setBulkAdd.invalid')}</p>}
        <div className="flex flex-col-reverse gap-2 border-t border-border pt-4 sm:flex-row sm:justify-end">
          <button type="button" className="btn-ghost" disabled={pending} onClick={onClose}>{t('common.cancel')}</button>
          <div className="relative flex" ref={actionsRef} onKeyDown={menuKeyDown}>
            <button type="button" className={`btn-primary flex-1 ${onSelectTarget ? 'rounded-r-none' : ''}`} disabled={pending || wishlistUncertain || !items} onClick={submit}>{pending ? t('card.adding') : t('setSelection.toCollection')}</button>
            {onSelectTarget && <>
              <button type="button" ref={arrowRef} className="btn-primary rounded-l-none border-l border-white/30 px-1" disabled={pending || wishlistUncertain || cards.length > 500}
                aria-label={t('setSelection.moreActions')} aria-haspopup="menu" aria-expanded={menuOpen}
                onClick={() => setMenuOpen(open => !open)} onKeyDown={event => {
                  if (['ArrowDown', 'ArrowUp'].includes(event.key)) { event.preventDefault(); setMenuOpen(true) }
                }}><ChevronDown size={18} aria-hidden="true" /></button>
              {menuOpen && <div role="menu" aria-label={t('setSelection.moreActions')} className="absolute bottom-full right-0 mb-2 min-w-56 rounded-xl border border-border bg-bg-card p-1 shadow-xl z-10">
                {['wishlist', 'binder'].map(target => <button key={target} role="menuitem" type="button" className="w-full rounded-lg px-3 py-2.5 text-left text-sm hover:bg-bg-elevated focus:bg-bg-elevated focus:outline-none" onClick={() => selectTarget(target)}>{t(target === 'wishlist' ? 'setSelection.toWishlist' : 'setSelection.toBinder')}</button>)}
              </div>}
            </>}
          </div>
        </div>
      </>}
    </div>
  </Modal>
}
