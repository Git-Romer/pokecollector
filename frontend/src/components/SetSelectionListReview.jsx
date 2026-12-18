import { useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import Modal from './ui/Modal'
import CardImage from './CardImage'
import { resolveCardImageUrl } from '../utils/imageUrl'
import { Plus, Check, Search } from 'lucide-react'
import BinderIcon from './card-lists/BinderIcon'
import { addSetSelection, getBinders, getBinderCards, getCollection } from '../api/client'
import { setSelectionPayload, availableSelection } from '../utils/setSelection'

export default function SetSelectionListReview({ cards, set, target, initialItems = [], t, onClose, onFinished }) {
  const [destinationId, setDestinationId] = useState('choose')
  const [search, setSearch] = useState(() => '')
  const [binderType, setBinderType] = useState('wishlist')
  const [finishes] = useState(() => {
    const selected = {}
    for (const item of initialItems) {
      const finishes = selected[item.card_id] ||= {}
      finishes[item.variant] = (Number(finishes[item.variant]) || 0) + item.quantity
    }
    return selected
  })
  const [name, setName] = useState(set.name || '')
  const [copies, setCopies] = useState({})
  const [pending, setPending] = useState(false)
  const [error, setError] = useState(null)
  const [uncertain, setUncertain] = useState(false)
  const submitting = useRef(false)
  const key = useRef(null)
  const { data: binders = [], isLoading: loadingBinders, isError: binderError } = useQuery({
    queryKey: ['binders'], queryFn: () => getBinders().then(r => r.data), enabled: target === 'binder',
  })
  const eligible = binders.filter(b => ['collection', 'wishlist'].includes(b.binder_type || 'collection')).map(b => ({ ...b, binder_type: b.binder_type || 'collection' }))
  const destination = destinationId === 'new' ? { name, binder_type: binderType } : eligible.find(b => String(b.id) === destinationId) || {}
  const physical = target === 'binder' && destination.binder_type === 'collection'
  const { data: collection = [], isLoading: loadingCopies, isError: copyError } = useQuery({
    queryKey: ['set-selection-copies'], queryFn: () => getCollection().then(r => r.data), enabled: physical,
  })
  const { data: binderContents, isLoading: loadingContents, isError: contentsError } = useQuery({
    queryKey: ['set-selection-binder', destination.id], queryFn: () => getBinderCards(destination.id).then(r => r.data), enabled: physical && Boolean(destination.id),
  })
  const alreadyAssigned = new Set((binderContents?.cards || []).map(entry => entry.collection_item_id))
  const available = availableSelection(cards, finishes, copies, collection, binderContents?.cards || [])
  const payload = setSelectionPayload(physical ? available.cards : cards, target, destination, copies, physical ? available.finishes : finishes)
  const submit = async () => {
    if (!payload || submitting.current || uncertain) return
    submitting.current = true
    setPending(true)
    setError(null)
    // Keep this key for a lost-response retry; never retry automatically.
    if (!key.current) key.current = globalThis.crypto?.randomUUID?.() || `selection_${Date.now()}_${Math.random().toString(36).slice(2)}`
    try {
      const result = await addSetSelection(set.id, payload, key.current)
      onFinished(result)
    } catch (failure) {
      const detail = failure.response?.data?.detail
      if (!failure.response || failure.response.status >= 500) setUncertain(true)
      setError(detail && typeof detail === 'object' ? detail : { message: t('setSelection.failed') })
    } finally {
      submitting.current = false
      setPending(false)
    }
  }
  const chooseDestination = value => { setDestinationId(value); setCopies({}); setError(null) }
  const choiceStyle = selected => `w-full rounded-xl border p-3 text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-red ${selected ? 'border-brand-red bg-brand-red/5' : 'border-border bg-bg-elevated/30 hover:border-text-muted'}`
  const canSubmit = !pending && !uncertain && payload && !(physical && (loadingCopies || copyError || (destination.id && loadingContents) || contentsError))
  return <Modal isOpen title={t(target === 'wishlist' ? 'setSelection.toWishlist' : 'setSelection.toBinder')} onClose={pending ? undefined : onClose} size="lg" className="[&>div:last-child]:flex [&>div:last-child]:min-h-0 [&>div:last-child]:flex-col [&>div:last-child]:overflow-hidden">
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="space-y-5 overflow-y-auto p-4 sm:p-5">
      <div className="flex items-center gap-3 rounded-xl bg-bg-elevated/50 px-3 py-2.5">
        <div className="flex -space-x-3 shrink-0" aria-hidden="true">{cards.slice(0, 3).map(card => <div key={card.id} className="w-9 overflow-hidden rounded border border-border bg-bg-card"><CardImage src={resolveCardImageUrl(card)} alt="" compactError className="aspect-[63/88] w-full object-contain" /></div>)}</div>
        <div className="min-w-0"><p className="font-medium text-sm">{cards.length} {t('cardSearch.selected')}</p><p className="text-xs text-text-muted truncate">{set.name}</p></div>
      </div>
      <fieldset disabled={pending || uncertain} className="min-w-0 space-y-4">
        {target === 'binder' && <>
          <legend className="text-sm font-semibold mb-3">{t('setSelection.chooseBinder')}</legend>
          {destinationId === 'choose' ? <>
          {eligible.length > 5 && <label className="relative block"><Search size={16} aria-hidden="true" className="absolute left-3 top-3 text-text-muted" /><input className="input w-full pl-9" aria-label={t('setSelection.searchBinders')} placeholder={t('setSelection.searchBinders')} value={search} onChange={event => setSearch(event.target.value)} /></label>}
          {loadingBinders && <p role="status">{t('common.loading')}</p>}
          {binderError && <p role="alert">{t('setSelection.loadFailed')}</p>}
          <div className="max-h-52 overflow-y-auto space-y-2 pr-1" role="group" aria-label={t('setSelection.destination')}>
            {eligible.filter(b => b.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())).map(b => <button key={b.id} type="button" aria-pressed={destinationId === String(b.id)} className={choiceStyle(destinationId === String(b.id))} onClick={() => chooseDestination(String(b.id))}>
              <span className="flex items-center gap-3"><span className="flex h-10 w-9 shrink-0 items-center justify-center rounded-lg bg-bg-card border border-border"><BinderIcon binder={b} size={26} /></span><span className="flex-1 min-w-0"><span className="block font-medium text-sm break-words">{b.name}</span><span className="block text-xs text-text-muted">{t(b.binder_type === 'collection' ? 'setSelection.physicalShort' : 'setSelection.plannedShort')}</span></span>{destinationId === String(b.id) && <Check size={18} className="text-brand-red shrink-0" />}</span>
            </button>)}
            {search.trim() && !eligible.some(b => b.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())) && <p className="text-sm text-text-muted p-2">{t('setSelection.noBindersFound')}</p>}
          </div>
          <button type="button" aria-pressed={destinationId === 'new'} className={choiceStyle(destinationId === 'new')} onClick={() => chooseDestination('new')}><span className="flex items-center gap-3"><Plus size={20} className="text-brand-red" /><span className="flex-1 text-sm font-medium">{t('setSelection.newBinder')}</span>{destinationId === 'new' && <Check size={18} className="text-brand-red" />}</span></button>
          </> : <div className="flex items-center gap-3 rounded-xl border border-border bg-bg-elevated/30 p-3"><BinderIcon binder={destinationId === 'new' ? null : destination} size={26} /><div className="min-w-0 flex-1"><p className="text-sm font-medium break-words">{destinationId === 'new' ? t('setSelection.newBinder') : destination.name}</p>{destinationId !== 'new' && <p className="text-xs text-text-secondary">{t(physical ? 'setSelection.physicalShort' : 'setSelection.plannedShort')}</p>}</div><button type="button" className="btn-ghost text-sm shrink-0" onClick={() => chooseDestination('choose')}>{t('setSelection.changeBinder')}</button></div>}
          {destinationId === 'new' && <div className="space-y-3 rounded-xl border border-border p-3 sm:p-4">
            <label className="block text-sm font-medium">{t('setSelection.name')}<input className="input w-full mt-1.5" value={name} maxLength={255} onChange={event => setName(event.target.value)} /></label>
            <div className="grid gap-2 sm:grid-cols-2" role="group" aria-label={t('setSelection.type')}>
              {['wishlist', 'collection'].map(type => <button key={type} type="button" aria-pressed={binderType === type} className={choiceStyle(binderType === type)} onClick={() => { setBinderType(type); setCopies({}); setError(null) }}><span className="flex items-center justify-between gap-2"><span className="font-medium text-sm">{t(type === 'wishlist' ? 'setSelection.plannedShort' : 'setSelection.physicalShort')}</span>{binderType === type && <Check size={16} className="text-brand-red shrink-0" />}</span><span className="mt-1 block text-xs text-text-secondary leading-relaxed">{t(type === 'wishlist' ? 'setSelection.plannedHelp' : 'setSelection.physicalHelp')}</span></button>)}
            </div>

          </div>}
        </>}
        {target === 'binder' && !physical && <div className="space-y-2" aria-label={t('setSelection.reviewedCopies')}>
          <p className="text-xs text-text-secondary">{t('setSelection.reviewedHelp')}</p>
          {cards.map(card => <div key={card.id} className="text-sm"><strong>{card.name}</strong>{Object.entries(finishes[card.id] || {}).filter(([, quantity]) => Number(quantity) > 0).map(([variant, quantity]) => <p key={variant}>{quantity} × {variant}</p>)}</div>)}
        </div>}
        {physical ? <>
          <div><h3 className="font-semibold text-sm">{t('setSelection.chooseCopies')}</h3><p className="mt-1 text-xs text-text-secondary">{t('setSelection.ownedInstructions')}</p></div>
          {(loadingCopies || (destination.id && loadingContents)) && <p role="status">{t('common.loading')}</p>}
          {(copyError || contentsError) && <p role="alert">{t('setSelection.loadFailed')}</p>}
          <div className="space-y-3">
            {cards.map(card => <div key={card.id} className="rounded-xl border border-border p-3">
              <div className="flex gap-3"><div className="w-12 shrink-0"><CardImage src={resolveCardImageUrl(card)} alt="" compactError className="aspect-[63/88] w-full object-contain rounded" /></div><div className="min-w-0 flex-1"><p className="text-sm font-medium break-words">{card.name}</p><p className="text-xs text-text-muted">#{card.number}</p>
                <div className="mt-2 space-y-2" role="group" aria-label={`${t('setSelection.copy')}: ${card.name}`}>
                  {Object.entries(finishes[card.id] || { '': 1 }).filter(([, quantity]) => Number(quantity) > 0).map(([variant, quantity]) => <div key={variant} className="space-y-2">
                    <p className="text-sm font-semibold">{variant || card.name}</p>
                    {(() => { const row = available.rows.find(row => row.card_id === card.id && row.variant === variant); return row && !loadingCopies && !(destination.id && loadingContents) && <dl className="grid grid-cols-2 gap-2 rounded-lg bg-bg-elevated/50 p-2 text-xs" aria-label={`${variant}: ${card.name}`}>
                      {['requested', 'already', 'adding', 'missing'].map(field => <div key={field}><dt className="text-text-secondary">{t(`setSelection.count_${field}`)}</dt><dd className={`mt-0.5 text-base font-semibold tabular-nums ${field === 'adding' ? 'text-green-600 dark:text-green-400' : field === 'missing' && row.missing ? 'text-amber-600 dark:text-amber-400' : 'text-text-primary'}`}>{row[field]}</dd></div>)}
                    </dl> })()}
                    {collection.filter(item => item.card_id === card.id && (!variant || item.variant === variant)).map(item => {
                      const selected = variant ? copies[card.id]?.[variant] === item.id : copies[card.id] === item.id
                      const assigned = (binderContents?.cards || []).find(entry => entry.collection_item_id === item.id)
                      const enough = !assigned && item.available_quantity > 0 && (available.rows.find(row => row.card_id === card.id && row.variant === variant)?.already || 0) < Number(quantity)
                      return <button key={item.id} type="button" aria-pressed={selected} disabled={!enough} className={choiceStyle(selected) + ' disabled:opacity-40 disabled:cursor-not-allowed'} onClick={() => setCopies(previous => ({ ...previous, [card.id]: variant ? { ...(previous[card.id] || {}), [variant]: selected ? undefined : item.id } : selected ? undefined : item.id }))}>
                        <span className="flex items-center justify-between gap-2"><span className="text-xs font-medium">{[item.variant, item.condition, item.lang?.toUpperCase()].filter(Boolean).join(' · ')}</span>{selected && <Check size={16} className="text-brand-red shrink-0" />}</span><span className="block text-xs text-text-muted mt-1">{alreadyAssigned.has(item.id) ? t('setSelection.existingCopy').replace('{count}', assigned.required_quantity) : t('setSelection.freeCopy').replace('{count}', item.available_quantity)}</span>
                      </button>
                    })}
                    {!loadingCopies && !collection.some(item => item.card_id === card.id && (!variant || item.variant === variant)) && <p className="text-xs text-brand-red">{t('setSelection.noOwnedCopy')}</p>}
                  </div>)}
                </div>
              </div></div>
            </div>)}
          </div>
        </> : <details className="text-sm"><summary className="cursor-pointer text-text-secondary">{t('setSelection.viewSelection')} ({cards.length})</summary><ul className="max-h-40 overflow-y-auto mt-2 space-y-1 text-text-muted">{cards.map(card => <li key={card.id}>{card.name} · #{card.number}</li>)}</ul></details>}
      </fieldset>
      {error && <div role="alert" className="text-sm text-brand-red space-y-1"><p>{t(uncertain ? 'setSelection.uncertain' : 'setSelection.failed')}</p><ul>{error.blockers?.map((blocker, index) => <li key={index}>{cards.find(card => card.id === blocker.card_id)?.name || blocker.card_id || blocker.binder_id || set.name}: {t(`setSelection.${blocker.reason}`)}</li>)}</ul></div>}
      </div>
      <div className="shrink-0 border-t border-border p-4 sm:px-5 space-y-3">
        {physical && !loadingCopies && !(destination.id && loadingContents) && <p role="status" className="text-sm text-text-secondary">{t('setSelection.assignmentSummary').replace('{adding}', available.total).replace('{missing}', available.rows.reduce((sum, row) => sum + row.missing, 0))}</p>}
        {!physical && <p className="text-xs text-text-muted">{t('setSelection.instructions')}</p>}
        <div className="flex flex-wrap justify-end gap-2"><button type="button" className="btn-ghost" disabled={pending} onClick={onClose}>{t('common.back')}</button><button type="button" className="btn-primary" disabled={!canSubmit} onClick={submit}>{pending ? t('card.adding') : physical ? t('setSelection.addCount').replace('{count}', available.total) : target === 'wishlist' ? t('setSelection.toWishlist') : destinationId === 'new' ? t('setSelection.createAndAdd') : t('setSelection.addToBinder')}</button></div>
      </div>
    </div>
  </Modal>
}
