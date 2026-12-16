import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { X, ChevronDown } from 'lucide-react'
import { useDialogBehavior } from './ui/dialogBehavior'
import TcgdexLanguageSelect from './TcgdexLanguageSelect'
import { printingDetailLabel } from '../utils/printingDetails'
import { CARD_VARIANTS } from '../utils/cardVariants'
import './CollectionFilterPanel.css'

const CONDITIONS = ['Mint', 'NM', 'LP', 'MP', 'HP']
function FilterChoices({ label, allLabel, options, values, onChange }) {
  const detailsRef = useRef(null)
  useEffect(() => {
    const closeOutside = event => {
      if (!detailsRef.current?.contains(event.target)) detailsRef.current?.removeAttribute('open')
    }
    // A label-text pointer press can focus the dialog before its forwarded
    // checkbox click. Close on outside pointer presses, not that focus change.
    document.addEventListener('pointerdown', closeOutside)
    return () => {
      document.removeEventListener('pointerdown', closeOutside)
    }
  }, [])
  return <div className="collection-filter-choice">
    <span className="collection-filter-label">{label}</span>
    <details ref={detailsRef}>
      <summary tabIndex={0}><span>{values.length ? values.join(', ') : allLabel}</span><ChevronDown size={14} aria-hidden="true" /></summary>
      <fieldset>
        <legend className="sr-only">{label}</legend>
        {options.map(value => <label key={value}>
          <input type="checkbox" checked={values.includes(value)}
            onChange={() => onChange(values.includes(value) ? values.filter(entry => entry !== value) : [...values, value])} />
          <span>{value}</span>
        </label>)}
      </fieldset>
    </details>
  </div>
}

// Mounted only while open: each opening starts a fresh, isolated draft.
export default function CollectionFilterPanel({ filters, defaults, onApply, onClose, t,
  rarities, printingDetailOptions, sets, types, cardCategories, cardSubtypes, visibleLanguages }) {
  const [draft, setDraft] = useState(filters)
  const titleId = useId()
  const { dialogRef, onDialogKeyDown } = useDialogBehavior(true, onClose)
  useEffect(() => {
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = overflow }
  }, [])
  const setDynamicFilter = (key, value) => setDraft(current => ({ ...current, [key]: value }))
  const { filterRarity, filterCondition, filterVariant, filterPrintingDetail, filterSet, filterType, filterCategories, filterSubtypes, filterLegality, filterLang, filterMinPrice, filterMaxPrice, filterDuplicates, filterListMembership, ruleText } = draft
  return createPortal(
    <div className="fixed inset-0 z-[100] bg-black/60" onClick={onClose}>
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}
        onKeyDown={onDialogKeyDown} onClick={event => event.stopPropagation()}
        className="collection-filter-panel absolute inset-y-0 right-0 flex flex-col outline-none">
        <header className="collection-filter-head">
          <div><h2 id={titleId}>{t('collection.filters')}</h2><p>{t('collection.filterSubtitle')}</p></div>
          <button type="button" className="btn-ghost p-2" aria-label={t('common.close')} onClick={onClose}><X size={20} /></button>
        </header>
        <div className="collection-filter-body min-h-0 flex-1 overflow-y-auto overscroll-contain">
<section className="collection-filter-group"><h3 className="font-semibold text-text-primary">{t('collection.filterGroupCard')}</h3><div className="collection-filter-fields">
            <div>
              <label htmlFor="collection-filter-set" className="text-sm text-text-secondary mb-1 block">{t('collection.filterSet')}</label>
              <select id="collection-filter-set" className="select py-1.5 text-sm" value={filterSet} onChange={(e) => setDynamicFilter('filterSet', e.target.value)}>
                <option value="">{t('collection.allSets')}</option>
                {sets.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-rarity" className="text-sm text-text-secondary mb-1 block">{t('common.rarity')}</label>
              <select id="collection-filter-rarity" className="select py-1.5 text-sm" value={filterRarity} onChange={(e) => setDynamicFilter('filterRarity', e.target.value)}>
                <option value="">{t('common.allRarities')}</option>
                {rarities.map(r => <option key={r} value={r}>{r}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-energy-type" className="text-sm text-text-secondary mb-1 block">{t('collection.filterEnergyType')}</label>
              <select id="collection-filter-energy-type" className="select py-1.5 text-sm" value={filterType} onChange={(e) => setDynamicFilter('filterType', e.target.value)}>
                <option value="">{t('collection.allEnergyTypes')}</option>
                {types.map(tp => <option key={tp} value={tp}>{tp}</option>)}
              </select>
            </div>
            <FilterChoices label={t('collection.filterCardCategory')} allLabel={t('collection.allCategories')}
              options={cardCategories} values={filterCategories} onChange={value => setDynamicFilter('filterCategories', value)} />
            <FilterChoices label={t('collection.filterSubtype')} allLabel={t('collection.allSubtypes')}
              options={cardSubtypes} values={filterSubtypes} onChange={value => setDynamicFilter('filterSubtypes', value)} />
</div></section>
<section className="collection-filter-group"><h3 className="font-semibold text-text-primary">{t('collection.filterGroupCopies')}</h3><div className="collection-filter-fields">
            <div>
              <label htmlFor="collection-filter-condition" className="text-sm text-text-secondary mb-1 block">{t('common.condition')}</label>
              <select id="collection-filter-condition" className="select py-1.5 text-sm" value={filterCondition} onChange={(e) => setDynamicFilter('filterCondition', e.target.value)}>
                <option value="">{t('common.allConditions')}</option>
                {CONDITIONS.map(c => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-variant" className="text-sm text-text-secondary mb-1 block">{t('variants.filterVariant')}</label>
              <select id="collection-filter-variant" className="select py-1.5 text-sm" value={filterVariant} onChange={(e) => setDynamicFilter('filterVariant', e.target.value)}>
                <option value="">{t('variants.allVariants')}</option>
                {CARD_VARIANTS.map(v => <option key={v} value={v}>{v}</option>)}
              </select>
            </div>
            <div className="col-span-2">
              <label htmlFor="collection-filter-list-membership" className="text-sm text-text-secondary mb-1 block">{t('collection.filterListMembership')}</label>
              <select id="collection-filter-list-membership" className="select py-1.5 text-sm" value={filterListMembership} onChange={(e) => setDynamicFilter('filterListMembership', e.target.value)}>
                <option value="">{t('common.all')}</option>
                <option value="unfiled">{t('collection.listMembershipUnfiled')}</option>
                <option value="has_unfiled">{t('collection.listMembershipHasUnfiled')}</option>
              </select>
              <p className="collection-filter-hint">{t('collection.listMembershipHint')}</p>
            </div>
            <div>
              <label htmlFor="collection-filter-printing-detail" className="text-sm text-text-secondary mb-1 block">{t('printingDetails.label')}</label>
              <select id="collection-filter-printing-detail" className="select py-1.5 text-sm" value={filterPrintingDetail} onChange={(e) => setDynamicFilter('filterPrintingDetail', e.target.value)}>
                <option value="">{t('printingDetails.all')}</option>
                <option value="@filter/custom">{t('printingDetails.customOnly')}</option>
                <option value="@filter/unselected">{t('printingDetails.unselected')}</option>
                {printingDetailOptions.map(name => <option key={name} value={name}>{printingDetailLabel(name)}{name.startsWith('@holo/') ? ` (${t('printingDetails.mappedEffect')})` : ''}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-duplicates">{t('collection.duplicatesLabel')}</label>
              <select id="collection-filter-duplicates" className="select" value={filterDuplicates ? '1' : ''}
                onChange={event => setDynamicFilter('filterDuplicates', event.target.value === '1')}>
                <option value="">{t('collection.anyQuantity')}</option>
                <option value="1">{t('collection.filterDuplicates')}</option>
              </select>
            </div>
</div></section>
<section className="collection-filter-group"><h3 className="font-semibold text-text-primary">{t('collection.filterGroupOther')}</h3><div className="collection-filter-fields">
            <div>
              <label htmlFor="collection-filter-language" className="text-sm text-text-secondary mb-1 block">{t('lang.filter')}</label>
              <TcgdexLanguageSelect
                id="collection-filter-language"
                value={filterLang || 'all'}
                includeAll
                allLabel={t('lang.all')}
                compact
                languages={visibleLanguages}
                onChange={(value) => setDynamicFilter('filterLang', value === 'all' ? '' : value)}
                className="select py-1.5 text-sm"
              />
            </div>
            <div>
              <label htmlFor="collection-filter-legality" className="text-sm text-text-secondary mb-1 block">{t('collection.filterLegality')}</label>
              <select id="collection-filter-legality" className="select py-1.5 text-sm" value={filterLegality} onChange={(e) => setDynamicFilter('filterLegality', e.target.value)}>
                <option value="">{t('collection.allLegalities')}</option>
                <option value="standard">{t('collection.standardLegal')}</option>
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-min-price" className="text-sm text-text-secondary mb-1 block">{t('collection.filterMinPrice')}</label>
              <input id="collection-filter-min-price" type="number" min="0" step="0.01" placeholder={t('collection.noMinimum')} value={filterMinPrice}
                onChange={(e) => setDynamicFilter('filterMinPrice', e.target.value)} className="input py-1.5 text-sm" />
            </div>
            <div>
              <label htmlFor="collection-filter-max-price" className="text-sm text-text-secondary mb-1 block">{t('collection.filterMaxPrice')}</label>
              <input id="collection-filter-max-price" type="number" min="0" step="0.01" placeholder={t('collection.noMaximum')} value={filterMaxPrice}
                onChange={(e) => setDynamicFilter('filterMaxPrice', e.target.value)} className="input py-1.5 text-sm" />
            </div>
            <div className="col-span-2">
              <label htmlFor="collection-filter-rule-text" className="text-sm text-text-secondary mb-1 block">{t('collection.ruleText')}</label>
              <input id="collection-filter-rule-text" type="text" value={ruleText} onChange={(e) => setDynamicFilter('ruleText', e.target.value)} className="input py-1.5 text-sm" />
            </div>
</div></section>
        </div>
        <footer data-filter-footer className="collection-filter-footer">
          <button type="button" className="btn-ghost" onClick={() => setDraft(defaults)}>{t('collection.clearAllFilters')}</button>
          <button type="button" className="btn-primary" onClick={() => onApply(draft)}>{t('collection.applyFilters')}</button>
        </footer>
      </div>
    </div>, document.body)
}
