import { bulkRemoveCollectionItems } from '../api/client'

import { useBulkRemoval } from '../hooks/useBulkRemoval'
import BulkRemovalToolbar, { BulkRemovalToggle, BulkRemovalActions } from '../components/BulkRemovalToolbar'
import { useState, useMemo, useId, useRef, useEffect, useLayoutEffect } from 'react'
import { createPortal } from 'react-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Trash2, Check, X, Filter, SortAsc, Download, Upload, Loader2, ChevronUp, ChevronDown, Search, PenLine, Grid2X2, List, Library, BookOpen, Heart, Copy, ArrowLeft, Package, Tags } from 'lucide-react'
import { getCollection, updateCollectionItem, updateCardCustomImage, removeFromCollection, importCollectionCsv, exportCSV, exportPDF, getSets, addToCollection, getBinders, addCollectionItemToBinder, getWishlist, getApiErrorMessage, uploadCollectionItemPhoto, deleteCollectionItemPhoto } from '../api/client'
import { CustomCardModal } from '../components/CardItem'
import ActionErrorNotice, { productLinkErrorNotice } from '../components/ActionErrorNotice'
import ProductSourceList from '../components/ProductSourceList'
import { useSettings } from '../contexts/SettingsContext'
import { useConfirmDialog } from '../contexts/ConfirmDialogContext'
import WindowedCardGrid from '../components/WindowedCardGrid'
import CollectionSpeciesView from '../components/CollectionSpeciesView'
import { cardDexIds } from '../utils/species'
import { getSpeciesDirectory } from '../api/client'
import { useListScrollRestoration } from '../hooks/useListScrollRestoration'
import { CardDialog, CardLegend, CardPriceDetails, PricingWarningPrice, withCollectionItemState } from '../components/card-system'
import { CollectionCardDisplay, CollectionCardIdentity, CollectionCardRow, OwnPhotoOverlayBadge, useCollectionPhotoUrl } from '../components/CollectionCardImage'
import MoneyInput from '../components/MoneyInput'
import TabNav from '../components/TabNav'
import toast from 'react-hot-toast'
import clsx from 'clsx'
import { cardImageUrl, hasCatalogueImage, resolveCardImageUrl } from '../utils/imageUrl'
import AuthenticatedCardImage from '../components/AuthenticatedCardImage'
import { cardNumberMatches } from '../utils/cardNumbers'
import { normalizeSearchText, textIncludes } from '../utils/textSearch'
import { getEffectiveCardPrice } from '../utils/prices'
import TcgdexLanguageSelect from '../components/TcgdexLanguageSelect'
import { normalizeTcgdexLanguage, tcgdexLanguageLabel } from '../utils/tcgdexLanguages'
import { invalidateCardState, invalidateCollectionPhotoState, invalidateTcgdexFilterLanguages } from '../utils/queryInvalidation'
import { useVisibleTcgdexLanguages } from '../hooks/useVisibleTcgdexLanguages'
import { formatMoneyInputValue, parseMoneyInputValue } from '../utils/moneyInput'
import { useDynamicFilterUrlState } from '../hooks/useDynamicFilterUrlState'
import { hasFilterUrlState } from '../utils/filterUrlState'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import PrintingDetailBadges from '../components/PrintingDetailBadges'
import PrintingEffectSparkle from '../components/PrintingEffectSparkle'
import PrintingDetailSelector from '../components/PrintingDetailSelector'
import PrintingDetailTagManager from '../components/PrintingDetailTagManager'
import { getScanCatalogueEvidence } from '../hooks/useScanCatalogue'
import { normalizePrintingDetailName, printingDetailNames, printingDetailValues, printingDetailLabel, matchesPrintingDetailFilter } from '../utils/printingDetails'
import { CARD_VARIANTS, getAvailableVariants, getEditableVariants } from '../utils/cardVariants'

const CONDITIONS = ['Mint', 'NM', 'LP', 'MP', 'HP']
const CONDITION_COLORS = {
  Mint: 'badge-green',
  NM: 'badge-blue',
  LP: 'badge-yellow',
  MP: 'badge-red',
  HP: 'badge-red',
}
const VARIANT_COLORS = {
  'Holo': 'badge-purple',
  'Reverse Holo': 'badge-blue',
  'First Edition': 'badge-green',
  'Normal': 'badge-gray',
}

const CARD_CATEGORY_OPTIONS = ['Pokémon', 'Trainer', 'Energy']
const CARD_SUBTYPE_OPTIONS = ['Item', 'Supporter', 'Stadium', 'Pokémon Tool', 'EX', 'ex', 'GX', 'Stage 1', 'Stage 2', 'Basic']
const COLLECTION_FILTER_DEFINITIONS = {
  filterRarity: { param: 'rarity', default: '' },
  filterCondition: { param: 'condition', default: '' },
  filterVariant: { param: 'variant', default: '' },
  filterPrintingDetail: { param: 'printing_detail', default: '' },
  filterSet: { param: 'set', default: '' },
  filterType: { param: 'energy_type', default: '' },
  filterCategories: { param: 'category', default: [], type: 'list' },
  filterSubtypes: { param: 'subtype', default: [], type: 'list' },
  filterLegality: { param: 'legality', default: '' },
  filterLang: { param: 'lang', default: '' },
  filterMinPrice: { param: 'min_price', default: '' },
  filterMaxPrice: { param: 'max_price', default: '' },
  filterDuplicates: { param: 'duplicates', default: false, type: 'boolean' },
  filterListMembership: { param: 'list_membership', default: '' },
  ruleText: { param: 'rule_text', default: '' },
}

export const RULE_TEXT_DEBOUNCE_MS = 300

// A row's allocation counts only physical Card Lists (binders and Real Decks);
// planned binders and decks show shortages but reserve nothing, so a card there
// still counts as unfiled.
export function collectionItemMatchesListMembership(item, membership) {
  if (membership !== 'unfiled' && membership !== 'has_unfiled') return true
  const allocated = Number(item?.allocated_quantity) || 0
  const available = item?.available_quantity == null
    ? Math.max((Number(item?.quantity) || 0) - allocated, 0)
    : Number(item.available_quantity) || 0
  return membership === 'unfiled' ? allocated === 0 : available > 0
}

export function buildCollectionQuery(ruleText) {
  const normalizedRuleText = String(ruleText || '').trim()
  const params = normalizedRuleText ? { rule_text: normalizedRuleText } : {}
  return {
    params,
    queryKey: ['collection', params],
    placeholderData: (previousData) => previousData,
  }
}

const normalizeCardFilterValue = (value) => String(value || '')
  .normalize('NFD')
  .replace(/[\u0300-\u036f]/g, '')
  .trim()
  .toLowerCase()

const normalizeCardFilterLabelKey = (value) => String(value || '')
  .normalize('NFD')
  .replace(/[\u0300-\u036f]/g, '')
  .trim()

const CARD_FILTER_DISPLAY_LABELS = new Map(
  [...CARD_CATEGORY_OPTIONS, ...CARD_SUBTYPE_OPTIONS].map(label => [normalizeCardFilterLabelKey(label), label])
)

const getPreferredCardFilterLabel = (value) => (
  CARD_FILTER_DISPLAY_LABELS.get(normalizeCardFilterLabelKey(value)) || String(value || '').trim()
)

const getCardCategoryLabel = (card) => {
  const supertype = String(card?.supertype || '').trim()
  if (normalizeCardFilterValue(supertype) === 'pokemon') return 'Pokémon'
  if (supertype) return getPreferredCardFilterLabel(supertype)
  return ''
}

const getCardSubtypeLabels = (card) => {
  const labels = new Set()
  ;(card?.subtypes || []).forEach(subtype => {
    if (subtype) labels.add(getPreferredCardFilterLabel(subtype))
  })
  ;[card?.trainer_type, card?.energy_type, card?.stage].forEach(subtype => {
    if (subtype) labels.add(getPreferredCardFilterLabel(subtype))
  })
  return [...labels].filter(Boolean)
}

const sortCardFilterLabels = (preferredOrder, labels) => {
  const preferredIndex = new Map(preferredOrder.map((label, index) => [normalizeCardFilterLabelKey(label), index]))
  return [...labels].sort((a, b) => {
    const indexA = preferredIndex.get(normalizeCardFilterLabelKey(a))
    const indexB = preferredIndex.get(normalizeCardFilterLabelKey(b))
    if (indexA !== undefined || indexB !== undefined) {
      return (indexA ?? Number.MAX_SAFE_INTEGER) - (indexB ?? Number.MAX_SAFE_INTEGER)
    }
    return a.localeCompare(b)
  })
}

const toggleFilterValue = (values, value) => (
  values.includes(value) ? values.filter(item => item !== value) : [...values, value]
)

const getProductSourceSummary = (item) => {
  const sources = (item?.product_sources || []).filter(source => (source?.active_quantity || 0) > 0)
  if (sources.length === 0) return null
  const primary = sources[0]
  const totalQuantity = sources.reduce((sum, source) => sum + (source.active_quantity || 0), 0)
  const label = sources.length > 1 ? `${primary.product_name} +${sources.length - 1}` : primary.product_name
  const title = sources
    .map(source => `${source.product_name}${source.active_quantity > 1 ? ` x${source.active_quantity}` : ''}`)
    .join('\n')
  return { sources, primary, totalQuantity, label, title }
}

function ProductSourceBadge({ item, t, compact = false, className = '' }) {
  const summary = getProductSourceSummary(item)
  if (!summary) return null

  if (compact) {
    return (
      <span
        title={`${t('collection.foundIn')}: ${summary.title}`}
        className={clsx(
          'inline-flex items-center justify-center rounded-full border border-yellow/40 bg-bg/85 text-yellow shadow-lg backdrop-blur-xs',
          className || 'h-6 w-6'
        )}
      >
        <Package size={12} />
      </span>
    )
  }

  return (
    <span
      title={`${t('collection.foundIn')}: ${summary.title}`}
      className={clsx(
        'inline-flex min-w-0 max-w-full items-center gap-1 rounded-full border border-yellow/30 bg-yellow/10 px-2 py-0.5 text-[10px] font-semibold leading-tight text-yellow',
        className
      )}
    >
      <Package size={12} className="flex-shrink-0" />
      <span className="truncate">{summary.label}</span>
      {summary.totalQuantity > 1 && <span className="flex-shrink-0">x{summary.totalQuantity}</span>}
    </span>
  )
}


const CSV_IMPORT_HEADER = 'set_code,number,quantity,condition,variant,lang,purchase_price,printing_details'
const CSV_IMPORT_TEMPLATE = `${CSV_IMPORT_HEADER}\nASC,152,1,NM,Holo,en,,Cosmos Holo|Play! Pokémon\n`

const naturalCardNumberKey = (number) => String(number || '').trim().split(/(\d+)/).map(part => /^\d+$/.test(part) ? part.padStart(8, '0') : part.toLowerCase()).join('')

const collectionCardIdKey = (item) => {
  const card = item.card || {}
  const setKey = (card.set_ref?.abbreviation || card.set_id || '').toLowerCase()
  return `${setKey}|${naturalCardNumberKey(card.number)}|${card.name || ''}`
}

const downloadCsvImportTemplate = () => {
  const blob = new Blob([CSV_IMPORT_TEMPLATE], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'collection-import-template.csv'
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(url)
}

function CsvImportModal({ t, onClose, onChooseFile, onDownloadTemplate, isImporting }) {
  return createPortal(
    <div
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-xs md:flex md:items-center md:justify-center md:bg-black/80"
      onClick={onClose}
    >
      <div
        className={[
          'fixed bottom-0 left-0 right-0 rounded-t-2xl max-h-[90dvh] overflow-y-auto',
          'bg-bg-surface border-t border-border more-sheet-enter',
          'md:static md:rounded-2xl md:border md:max-w-lg md:w-full md:max-h-[85vh] md:animate-none',
        ].join(' ')}
        onClick={e => e.stopPropagation()}
      >
        <div className="flex justify-center pt-3 pb-1 md:hidden">
          <div className="w-10 h-1 bg-border rounded-full" />
        </div>

        <div className="p-5 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h2 className="text-base font-bold text-text-primary">{t('collection.csvImportFormatTitle')}</h2>
              <p className="text-xs text-text-secondary mt-1">{t('collection.csvImportFormatDescription')}</p>
            </div>
            <button onClick={onClose} className="text-text-muted hover:text-text-primary flex-shrink-0 p-1">
              <X size={18} />
            </button>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={onChooseFile}
              disabled={isImporting}
              className="btn-primary justify-center"
            >
              <Upload size={16} /> {isImporting ? t('collection.importingCsv') : t('collection.importCsv')}
            </button>
            <button
              type="button"
              onClick={onDownloadTemplate}
              className="btn-ghost justify-center"
            >
              <Download size={16} /> {t('collection.downloadCsvTemplate')}
            </button>
          </div>

          <div className="rounded-xl bg-bg-elevated/35 p-3 text-xs text-text-secondary space-y-3">
            <div className="space-y-1">
              <p className="font-semibold text-text-primary">{t('collection.csvImportSectionCardCode')}</p>
              <p>{t('collection.csvImportValueHelp')}</p>
              <p className="font-mono text-[11px] text-text-primary">
                <span className="text-brand-red">ASC</span> → set_code · <span className="text-brand-red">152</span> → number
              </p>
            </div>

            <div className="border-t border-white/5 pt-3 space-y-2">
              <p className="font-semibold text-text-primary">{t('collection.csvImportSectionColumns')}</p>
              <code className="block overflow-x-auto rounded-lg bg-bg/70 px-3 py-2 text-[11px] text-text-primary font-mono">
                {CSV_IMPORT_HEADER}
              </code>
              <p className="rounded-lg bg-brand-red/10 px-3 py-2 text-[11px] text-text-secondary">
                {t('collection.csvImportRequiredOptionalHint')}
              </p>
            </div>

            <div className="border-t border-white/5 pt-3 space-y-2">
              <p className="font-semibold text-text-primary">{t('collection.csvImportSectionValues')}</p>
              <div className="rounded-lg bg-bg/60 px-3 py-2">
                <p className="text-[11px] font-semibold text-text-primary mb-1">{t('collection.csvImportDefaultsTitle')}</p>
                <div className="grid grid-cols-3 gap-2 text-[11px]">
                  <div><span className="font-mono text-text-primary">quantity</span><br /><span className="text-text-muted">1</span></div>
                  <div><span className="font-mono text-text-primary">condition</span><br /><span className="text-text-muted">NM</span></div>
                  <div><span className="font-mono text-text-primary">lang</span><br /><span className="text-text-muted">en</span></div>
                </div>
              </div>
              <p>{t('collection.csvImportBlankOptionalHint')}</p>
              <p>{t('printingDetails.csvHelp')}</p>
            </div>
          </div>

          <p className="text-[11px] text-yellow/90 bg-yellow/10 rounded-lg px-3 py-2">
            {t('collection.csvImportErrorBehavior')}
          </p>
        </div>
      </div>
    </div>,
    document.body
  )
}

// ─── CollectionEditModal ────────────────────────────────────────────────────
// Opens when clicking any card in the collection. Allows editing + deleting.
export function CollectionEditModal({ item, onClose }) {
  const { t, formatPrice, pricePrimaryField, exchangeRate, exchangeRateReady, settings } = useSettings()
  const confirmDialog = useConfirmDialog()
  const queryClient = useQueryClient()
  const card = item.card
  const itemPriceInput = formatMoneyInputValue(item.purchase_price, exchangeRate)
  const productSourceSummary = getProductSourceSummary(item)

  const [quantity, setQuantity] = useState(item.quantity)
  const [condition, setCondition] = useState(item.condition || 'NM')
  const [variant, setVariant] = useState(item.variant || 'Normal')
  const [printingDetails, setPrintingDetails] = useState(() => printingDetailValues(item.printing_details))
  const [lang, setLang] = useState(item.lang || 'en')
  const [price, setPrice] = useState(itemPriceInput)
  const [showAddVersionForm, setShowAddVersionForm] = useState(false)
  const [newVersionQuantity, setNewVersionQuantity] = useState(1)
  const [newVersionCondition, setNewVersionCondition] = useState(item.condition || 'NM')
  const [newVersionVariant, setNewVersionVariant] = useState(item.variant || 'Normal')
  const [newVersionPrintingDetails, setNewVersionPrintingDetails] = useState([])
  const [newVersionLang, setNewVersionLang] = useState(item.lang || 'en')
  const [newVersionPrice, setNewVersionPrice] = useState('')
  const [customImageUrl, setCustomImageUrl] = useState(card?.custom_image_url || '')
  const [savedCustomImageUrl, setSavedCustomImageUrl] = useState(card?.custom_image_url || '')
  const [customImageVersion, setCustomImageVersion] = useState(0)
  const [activeTab, setActiveTab] = useState('manage')
  const [actionError, setActionError] = useState(null)

  const [hasOwnPhoto, setHasOwnPhoto] = useState(Boolean(item.has_scan_photo))
  const [selectedImageSource, setSelectedImageSource] = useState(
    settings.prefer_own_card_photos === 'true' ? 'own' : 'catalogue'
  )
  const customImageInputId = useId()
  const ownPhotoInputId = useId()
  const manageVariantId = useId()
  const newVersionVariantId = useId()
  const photoItem = { ...item, has_scan_photo: hasOwnPhoto }

  // Finish evidence only describes the row's own language. Switching language in
  // this form repoints the row at a printing whose flags this modal has not
  // fetched, so treat that as unknown rather than applying the old language's
  // restrictions. The stored finish always stays selectable (getEditableVariants);
  // with quantity > 1 a finish change retags every copy in the row.
  const cardIdParts = String(item.card_id || card?.id || '').split('_')
  const cardLanguage = card?.lang
    ? normalizeTcgdexLanguage(card.lang, '')
    : (cardIdParts.length > 1 ? normalizeTcgdexLanguage(cardIdParts.at(-1), '') : '')
  const selectedLanguage = normalizeTcgdexLanguage(lang || 'en')
  const variantEvidence = cardLanguage === selectedLanguage ? getScanCatalogueEvidence(card, selectedLanguage) : null
  const availableVariants = getAvailableVariants(variantEvidence)
  const selectableVariants = getEditableVariants(variantEvidence, item.variant || 'Normal')
  const newVersionSelectedLanguage = normalizeTcgdexLanguage(newVersionLang || 'en')
  const newVersionVariantEvidence = cardLanguage === newVersionSelectedLanguage
    ? getScanCatalogueEvidence(card, newVersionSelectedLanguage)
    : null
  const newVersionAvailableVariants = getAvailableVariants(newVersionVariantEvidence)
  const newVersionSelectableVariants = getEditableVariants(newVersionVariantEvidence, item.variant || 'Normal')

  useEffect(() => {
    setHasOwnPhoto(Boolean(item.has_scan_photo))
  }, [item.id, item.has_scan_photo])

  const prevItemRef = useRef({
    id: item.id,
    quantity: item.quantity,
    condition: item.condition || 'NM',
    variant: item.variant || 'Normal',
    printingDetails: printingDetailValues(item.printing_details),
    lang: item.lang || 'en',
    price: itemPriceInput,
    customImageUrl: card?.custom_image_url || '',
  })

  useEffect(() => {
    const nextItem = {
      id: item.id,
      quantity: item.quantity,
      condition: item.condition || 'NM',
      variant: item.variant || 'Normal',
      printingDetails: printingDetailValues(item.printing_details),
      lang: item.lang || 'en',
      price: itemPriceInput,
      customImageUrl: card?.custom_image_url || '',
    }

    const prevItem = prevItemRef.current
    const isNewItem = nextItem.id !== prevItem.id

    if (isNewItem) {
      setQuantity(nextItem.quantity)
      setCondition(nextItem.condition)
      setVariant(nextItem.variant)
      setPrintingDetails(nextItem.printingDetails)
      setLang(nextItem.lang)
      setPrice(nextItem.price)
      setCustomImageUrl(nextItem.customImageUrl)
      setSavedCustomImageUrl(nextItem.customImageUrl)
    } else {
      if (quantity === prevItem.quantity && nextItem.quantity !== prevItem.quantity) {
        setQuantity(nextItem.quantity)
      }
      if (condition === prevItem.condition && nextItem.condition !== prevItem.condition) {
        setCondition(nextItem.condition)
      }
      if (variant === prevItem.variant && nextItem.variant !== prevItem.variant) {
        setVariant(nextItem.variant)
      }
      if (
        printingDetails.join('|') === prevItem.printingDetails.join('|')
        && nextItem.printingDetails.join('|') !== prevItem.printingDetails.join('|')
      ) {
        setPrintingDetails(nextItem.printingDetails)
      }
      if (lang === prevItem.lang && nextItem.lang !== prevItem.lang) {
        setLang(nextItem.lang)
      }
      if (price === prevItem.price && nextItem.price !== prevItem.price) {
        setPrice(nextItem.price)
      }
      if (customImageUrl === prevItem.customImageUrl && nextItem.customImageUrl !== prevItem.customImageUrl) {
        setCustomImageUrl(nextItem.customImageUrl)
        setSavedCustomImageUrl(nextItem.customImageUrl)
      }
    }

    prevItemRef.current = nextItem
  }, [item.id, item.quantity, item.condition, item.variant, item.lang, item.purchase_price, item.printing_details, itemPriceInput, card?.custom_image_url])

  const { data: binders = [] } = useQuery({
    queryKey: ['binders'],
    queryFn: () => getBinders().then(r => r.data),
  })
  const collectionBinders = binders.filter(binder => (binder.binder_type || 'collection') === 'collection')

  const hasApiImage = hasCatalogueImage(card)
  const canEditCustomImage = card && !card.is_custom && !hasApiImage && typeof item.card_id === 'string'
  const customImageProxyUrl = canEditCustomImage && savedCustomImageUrl
    ? `${cardImageUrl(item.card_id, 'large')}?v=${customImageVersion}`
    : null
  const ownPhotoUrl = useCollectionPhotoUrl(photoItem, { eager: true })
  const catalogueImage = customImageProxyUrl || resolveCardImageUrl(card, 'large')
  // hasApiImage already covers custom cards with an image_url set (the
  // backend stores it in images_small/images_large same as a synced card),
  // so it doesn't need an `is_custom` special case here -- one used to be
  // here, and it meant a custom card with NO image_url was still treated as
  // "has reference artwork", which permanently hid an uploaded own photo
  // behind an actually-blank placeholder.
  const hasReferenceArtwork = Boolean(customImageProxyUrl) || hasApiImage
  const preferOwnPhoto = settings.prefer_own_card_photos === 'true'
  const defaultImageSource = hasOwnPhoto && (preferOwnPhoto || !hasReferenceArtwork)
    ? 'own'
    : 'catalogue'
  const cardImage = selectedImageSource === 'own' && ownPhotoUrl ? ownPhotoUrl : catalogueImage

  useEffect(() => {
    setSelectedImageSource(defaultImageSource)
  }, [item.id, defaultImageSource])

  const updateMutation = useMutation({
    mutationFn: () => updateCollectionItem(item.id, {
      quantity,
      condition,
      variant,
      printing_details: printingDetails,
      lang,
      purchase_price: parseMoneyInputValue(price, exchangeRate, null),
    }),
    onSuccess: () => {
      setActionError(null)
      toast.success(t('collection.updated'))
      invalidateCardState(queryClient)
      invalidateTcgdexFilterLanguages(queryClient)
      onClose()
    },
    onMutate: () => setActionError(null),
    onError: (error) => {
      const notice = productLinkErrorNotice(error, t('collection.updateFailed'))
      if (notice) setActionError(notice)
      else toast.error(getApiErrorMessage(error, t('collection.updateFailed')))
    },
  })

  const deleteMutation = useMutation({
    mutationFn: () => removeFromCollection(item.id),
    onSuccess: () => {
      setActionError(null)
      toast.success(t('collection.removed'))
      invalidateCardState(queryClient)
      invalidateTcgdexFilterLanguages(queryClient)
      onClose()
    },
    onMutate: () => setActionError(null),
    onError: (error) => {
      const notice = productLinkErrorNotice(error, t('collection.removeFailed'))
      if (notice) setActionError(notice)
      else toast.error(getApiErrorMessage(error, t('collection.removeFailed')))
    },
  })

  const cloneMutation = useMutation({
    mutationFn: () => addToCollection({
      card_id: item.card_id,
      quantity: Math.max(1, parseInt(newVersionQuantity, 10) || 1),
      condition: newVersionCondition,
      variant: newVersionVariant,
      printing_details: newVersionPrintingDetails,
      lang: newVersionLang,
      purchase_price: parseMoneyInputValue(newVersionPrice, exchangeRate),
    }),
    onSuccess: () => {
      toast.success(t('collection.versionAdded'))
      invalidateCardState(queryClient)
      invalidateTcgdexFilterLanguages(queryClient)
      onClose()
    },
    onError: () => toast.error(t('card.addFailed')),
  })

  const addToBinderMutation = useMutation({
    mutationFn: (binderId) => addCollectionItemToBinder(binderId, item.id),
    onSuccess: () => {
      toast.success(t('collection.addedToBinder'))
      queryClient.invalidateQueries({ queryKey: ['binders'] })
      // The row's allocated/available copies drive the list-membership filter.
      queryClient.invalidateQueries({ queryKey: ['collection'] })
      invalidateTcgdexFilterLanguages(queryClient)
    },
    onError: (err) => toast.error(err?.response?.data?.detail || t('card.addFailed')),
  })

  const customImageMutation = useMutation({
    mutationFn: (url) => updateCardCustomImage(item.card_id, { custom_image_url: url || null }),
    onSuccess: (updatedCard) => {
      const nextUrl = updatedCard?.custom_image_url || ''
      setCustomImageUrl(nextUrl)
      setSavedCustomImageUrl(nextUrl)
      setCustomImageVersion((version) => version + 1)
      toast.success(t('card.customImageSaved'))
      invalidateCardState(queryClient)
      invalidateTcgdexFilterLanguages(queryClient)
    },
    onError: (err) => {
      const detail = err?.response?.data?.detail || t('common.error')
      toast.error(detail)
    },
  })

  // Invalidating the photo query is what makes the new picture appear: the blob
  // is cached with staleTime Infinity, so nothing refetches on its own.
  const refreshOwnPhoto = () => {
    invalidateCollectionPhotoState(queryClient)
  }

  const ownPhotoMutation = useMutation({
    mutationFn: (file) => uploadCollectionItemPhoto(item.id, file),
    onSuccess: () => {
      toast.success(t('collection.ownPhotoSaved'))
      setHasOwnPhoto(true)
      refreshOwnPhoto()
    },
    // getApiErrorMessage rather than the raw detail: a 422 answers with an
    // array of objects, and handing that to toast.error renders an object as a
    // React child, which throws and unmounts the whole app — the entire page
    // goes dark behind the modal backdrop rather than showing an error.
    onError: (err) => toast.error(getApiErrorMessage(err, t('common.error'))),
  })

  const removeOwnPhotoMutation = useMutation({
    mutationFn: () => deleteCollectionItemPhoto(item.id),
    onSuccess: () => {
      toast.success(t('collection.ownPhotoRemoved'))
      setHasOwnPhoto(false)
      refreshOwnPhoto()
    },
    onError: (err) => toast.error(getApiErrorMessage(err, t('common.error'))),
  })

  const handleDelete = async () => {
    const confirmed = await confirmDialog({
      title: t('common.remove'),
      message: `${card?.name || t('collection.card')} ${t('collection.removeConfirm')}`,
      confirmLabel: t('common.remove'),
      destructive: true,
    })
    if (confirmed) {
      deleteMutation.mutate()
    }
  }

  const openAddVersionForm = () => {
    setNewVersionQuantity(1)
    setNewVersionCondition(condition)
    setNewVersionVariant(variant)
    setNewVersionPrintingDetails(printingDetails)
    setNewVersionLang(lang)
    setNewVersionPrice('')
    setShowAddVersionForm(true)
  }

  const binderSelect = (
    collectionBinders.length === 0 ? (
      <div className="select select-no-arrow text-sm flex items-center justify-center text-center text-text-muted cursor-not-allowed">
        {t('collection.noCollectionBinders')}
      </div>
    ) : (
      <select
        className="select text-sm text-center [text-align-last:center] font-medium"
        value=""
        onChange={(e) => {
          if (e.target.value) addToBinderMutation.mutate(parseInt(e.target.value, 10))
        }}
        disabled={addToBinderMutation.isPending}
      >
        <option value="">{t('collection.addToBinder')}</option>
        {collectionBinders.map(binder => <option key={binder.id} value={binder.id}>{binder.name}</option>)}
      </select>
    )
  )

  const marketPrice = getEffectiveCardPrice(card, item.variant, pricePrimaryField)
  const dialogTabs = [
    { id: 'overview', label: t('cardTabs.overview') },
    { id: 'prices', label: t('cardTabs.prices') },
    { id: 'owned', label: t('cardTabs.owned') },
    { id: 'manage', label: t('cardTabs.manage') },
    { id: 'binder', label: t('cardTabs.binder') },
  ]

  const ownPhotoControls = (
    <div className="space-y-2">
      <div>
        <p className="text-xs font-medium uppercase tracking-wide text-text-muted">
          {t('collection.ownPhotoLabel')}
        </p>
        <p className="mt-1 text-xs text-text-secondary">{t('collection.ownPhotoDesc')}</p>
      </div>
      <input
        id={ownPhotoInputId}
        type="file"
        accept="image/*"
        className="sr-only"
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) ownPhotoMutation.mutate(file)
          e.target.value = ''
        }}
        disabled={ownPhotoMutation.isPending}
      />
      <div className="flex flex-wrap gap-2">
        <label
          htmlFor={ownPhotoInputId}
          aria-disabled={ownPhotoMutation.isPending}
          aria-label={ownPhotoMutation.isPending ? t('collection.processingOwnPhoto') : undefined}
          className={clsx(
            'btn-ghost inline-flex min-w-36 items-center justify-center gap-2 text-sm leading-none',
            ownPhotoMutation.isPending ? 'cursor-not-allowed opacity-50' : 'cursor-pointer',
          )}
        >
          {ownPhotoMutation.isPending ? (
            <Loader2 size={18} className="animate-spin" aria-hidden />
          ) : (
            <>
              <Upload size={16} className="shrink-0" aria-hidden />
              <span>{hasOwnPhoto ? t('collection.replaceOwnPhoto') : t('collection.uploadOwnPhoto')}</span>
            </>
          )}
        </label>
        {hasOwnPhoto && (
          <button
            type="button"
            onClick={() => removeOwnPhotoMutation.mutate()}
            disabled={removeOwnPhotoMutation.isPending}
            className="btn-ghost cursor-pointer text-sm"
          >
            {t('collection.removeOwnPhoto')}
          </button>
        )}
      </div>
    </div>
  )

  return (
    <CardDialog
      card={card}
      image={cardImage}
      imageOverlay={cardImage === ownPhotoUrl && <OwnPhotoOverlayBadge t={t} />}
      imageAccessory={ownPhotoUrl && hasReferenceArtwork ? (
        <div className="grid grid-cols-2 gap-2" role="group" aria-label={t('collection.photoSource')}>
          <button
            type="button"
            onClick={() => setSelectedImageSource('catalogue')}
            aria-pressed={selectedImageSource === 'catalogue'}
            className={clsx(
              'cursor-pointer rounded-lg border px-2 py-2 text-xs font-bold transition-colors',
              selectedImageSource === 'catalogue'
                ? 'border-brand-red bg-brand-red/15 text-brand-red'
                : 'border-border bg-bg-card text-text-secondary hover:bg-bg-elevated'
            )}
          >
            {t('collection.cataloguePhoto')}
          </button>
          <button
            type="button"
            onClick={() => setSelectedImageSource('own')}
            aria-pressed={selectedImageSource === 'own'}
            className={clsx(
              'cursor-pointer rounded-lg border px-2 py-2 text-xs font-bold transition-colors',
              selectedImageSource === 'own'
                ? 'border-brand-red bg-brand-red/15 text-brand-red'
                : 'border-border bg-bg-card text-text-secondary hover:bg-bg-elevated'
            )}
          >
            {t('collection.myCardPhoto')}
          </button>
        </div>
      ) : null}
      variantEffectSource={{ ...item, variant, printing_details: printingDetails, printing_effect: variant === item.variant ? item.printing_effect : null }}
      price={marketPrice > 0 ? formatPrice(marketPrice) : null}
      tabs={dialogTabs}
      activeTab={activeTab}
      onTabChange={(tab) => {
        setShowAddVersionForm(false)
        setActiveTab(tab)
      }}
      onClose={onClose}
    >
      {actionError && (
        <ActionErrorNotice
          message={actionError.message}
          productSources={actionError.productSources}
          t={t}
        />
      )}
      {activeTab === 'overview' && (
        <div className="space-y-3">
        <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
          {[
            [t('card.rarity'), card?.rarity],
            [t('card.type'), card?.supertype],
            [t('card.hp'), card?.hp],
            [t('card.artist'), card?.artist],
            [t('lang.selectLabel'), tcgdexLanguageLabel(item.lang || 'en')],
            [t('card.condition'), item.condition || 'NM'],
          ].filter(([, value]) => value).map(([label, value]) => (
            <div key={label} className="rounded-xl border border-border bg-bg-card p-3">
              <p className="text-xs text-text-muted">{label}</p>
              <p className="mt-1 break-words text-sm font-bold text-text-primary">{value}</p>
            </div>
          ))}
        </div>
        <PrintingDetailBadges details={item.printing_details} />
        </div>
      )}

      {activeTab === 'prices' && (
        <CardPriceDetails
          card={card}
          variant={item.variant}
          summary={(
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-border bg-bg-card p-3">
                <p className="text-xs text-text-muted">{t('collection.marketPrice')}</p>
                <p className="mt-1 text-xl font-black text-green">{marketPrice > 0 ? formatPrice(marketPrice) : '—'}</p>
              </div>
              <div className="rounded-xl border border-border bg-bg-card p-3">
                <p className="text-xs text-text-muted">{t('collection.buyPrice')}</p>
                <p className="mt-1 text-xl font-black text-text-primary">{item.purchase_price ? formatPrice(item.purchase_price) : '—'}</p>
              </div>
              <div className="rounded-xl border border-border bg-bg-card p-3">
                <p className="text-xs text-text-muted">{t('collection.totalVal')}</p>
                <p className="mt-1 text-xl font-black text-text-primary">{marketPrice > 0 ? formatPrice(marketPrice * item.quantity) : '—'}</p>
              </div>
            </div>
          )}
        />
      )}

      {activeTab === 'owned' && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/50 pb-3">
            <div className="min-w-0">
              <p className="font-bold text-text-primary">{item.variant || 'Normal'}</p>
              <p className="mt-1 text-xs text-text-muted">
                {[item.condition || 'NM', tcgdexLanguageLabel(item.lang || 'en')].join(' · ')}
              </p>
              <PrintingDetailBadges details={item.printing_details} className="mt-2" />
            </div>
            <span className="shrink-0 text-sm font-bold text-brand-red">
              ×{item.quantity}
            </span>
          </div>
          {productSourceSummary && (
            <ProductSourceList sources={productSourceSummary.sources} t={t} />
          )}
        </div>
      )}

      {activeTab === 'binder' && (
        <div className="space-y-3">
          <div className="rounded-xl border border-border bg-bg-card p-4">
            <p className="text-sm font-bold text-text-primary">{t('collection.addToBinder')}</p>
            <p className="mt-1 text-xs text-text-muted">{t('cardTabs.binderHelp')}</p>
          </div>
          {binderSelect}
        </div>
      )}

      {activeTab === 'manage' && (
        <div className="grid overflow-hidden [perspective:1200px]">
          <div
            aria-hidden={showAddVersionForm}
            inert={showAddVersionForm ? '' : undefined}
            className={clsx(
              'col-start-1 row-start-1 transition-all duration-300 ease-out transform-gpu',
              showAddVersionForm
                ? '-translate-x-10 -rotate-2 scale-[0.97] opacity-0 pointer-events-none'
                : 'translate-x-0 rotate-0 scale-100 opacity-100'
            )}
          >
            {/* Edit Form */}
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs text-text-muted mb-1 block">{t('card.quantity')}</label>
                  <input
                    type="number" min="1" value={quantity}
                    onChange={e => setQuantity(parseInt(e.target.value) || 1)}
                    className="input"
                  />
                </div>
                <div>
                  <label className="text-xs text-text-muted mb-1 block">{t('card.condition')}</label>
                  <select value={condition} onChange={e => setCondition(e.target.value)} className="select">
                    {CONDITIONS.map(c => <option key={c} value={c}>{c}</option>)}
                  </select>
                </div>
              </div>

              <div>
                <label htmlFor={manageVariantId} className="text-xs text-text-muted mb-1 block">✨ {t('card.variant')}</label>
                <select id={manageVariantId} value={variant} onChange={e => setVariant(e.target.value)} className="select">
                  {CARD_VARIANTS.map(v => <option key={v} value={v} disabled={!selectableVariants.includes(v)} className="disabled:text-text-muted">{v}</option>)}
                </select>
                {availableVariants.length > 0 && (
                  <p className="text-[10px] text-text-muted mt-1">
                    📋 {t('card.availableVariants')}: {availableVariants.join(', ')}
                  </p>
                )}
              </div>

              <div>
                <label className="text-xs text-text-muted mb-1 block">{t('printingDetails.label')}</label>
                <PrintingDetailSelector card={card} lang={lang} variant={variant} value={printingDetails} onChange={setPrintingDetails} />
              </div>

              <div>
                <label className="text-xs text-text-muted mb-1.5 block">🌐 {t('lang.selectLabel')}</label>
                <TcgdexLanguageSelect value={lang} onChange={setLang} className="select w-full" />
              </div>

              <div>
                <label className="text-xs text-text-muted mb-1 block">{t('card.purchasePrice')}</label>
                <MoneyInput
                  placeholder={t('card.purchasePricePlaceholder')}
                  value={price}
                  onChange={e => setPrice(e.target.value)}
                />
              </div>

              {canEditCustomImage && (
                <div className="bg-bg-card rounded-xl p-3 space-y-2 border border-border">
                  {!hasOwnPhoto && (
                    <>
                      <div>
                        <label htmlFor={customImageInputId} className="text-xs text-text-muted font-medium uppercase tracking-wide block">
                          {t('card.customImageUrl')}
                        </label>
                        <p className="text-xs text-text-secondary mt-1">
                          {t('card.customImageUrlDesc')}
                        </p>
                      </div>
                      <input
                        id={customImageInputId}
                        type="url"
                        placeholder="https://..."
                        value={customImageUrl}
                        onChange={(e) => setCustomImageUrl(e.target.value)}
                        className="input w-full"
                      />
                      {customImageProxyUrl && (
                        <div className="w-20 h-28 rounded overflow-hidden border border-border">
                          <AuthenticatedCardImage src={customImageProxyUrl} alt="" className="w-full h-full object-cover" />
                        </div>
                      )}
                      <div className="flex gap-2">
                        <button
                          type="button"
                          onClick={() => customImageMutation.mutate(customImageUrl.trim())}
                          disabled={customImageMutation.isPending || customImageUrl.trim() === savedCustomImageUrl}
                          className="btn-primary text-sm"
                        >
                          {customImageMutation.isPending ? t('common.saving') : t('card.saveCustomImage')}
                        </button>
                        {savedCustomImageUrl && (
                          <button
                            type="button"
                            onClick={() => customImageMutation.mutate('')}
                            disabled={customImageMutation.isPending}
                            className="btn-ghost text-sm"
                          >
                            {t('card.clearCustomImage')}
                          </button>
                        )}
                      </div>
                    </>
                  )}
                  <div className={clsx(!hasOwnPhoto && 'border-t border-border pt-3')}>
                    {ownPhotoControls}
                  </div>
                </div>
              )}

              {/* Cards without catalogue artwork share one box for both ways
                  of supplying an image. Cards with artwork only need this
                  compact private-photo control. */}
              {!canEditCustomImage && ownPhotoControls && (
                <div className="rounded-xl border border-border bg-bg-card p-3">
                  {ownPhotoControls}
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-2">
                <button
                  type="button"
                  onClick={openAddVersionForm}
                  className="btn-ghost justify-center border-brand-red/30 text-brand-red hover:bg-brand-red/10"
                >
                  <Copy size={14} /> {t('collection.addAnotherVersion')}
                </button>
                {binderSelect}
              </div>
            </div>

            {/* Actions */}
            <div className="flex gap-2 mt-5">
              <button
                onClick={() => updateMutation.mutate()}
                disabled={updateMutation.isPending || !exchangeRateReady}
                className="btn-primary flex-1"
              >
                <Check size={16} /> {updateMutation.isPending ? t('common.saving') : t('common.save')}
              </button>
              <button
                onClick={handleDelete}
                disabled={deleteMutation.isPending}
                className="btn-ghost text-brand-red border-brand-red/30 hover:bg-brand-red/10 px-3"
                title={t('collection.remove')}
              >
                <Trash2 size={16} />
              </button>
            </div>
          </div>

          <form
            aria-hidden={!showAddVersionForm}
            inert={!showAddVersionForm ? '' : undefined}
            className={clsx(
              'col-start-1 row-start-1 transition-all duration-300 ease-out transform-gpu',
              showAddVersionForm
                ? 'translate-x-0 rotate-0 scale-100 opacity-100'
                : 'translate-x-[115%] rotate-6 scale-[0.96] opacity-0 pointer-events-none'
            )}
            onSubmit={(e) => {
              e.preventDefault()
              if (!exchangeRateReady) return
              cloneMutation.mutate()
            }}
          >
            <div className="space-y-3">
              <div className="bg-bg-card rounded-xl p-3 border border-brand-red/30 shadow-lg shadow-black/10">
                <h3 className="text-sm font-bold text-text-primary">{t('collection.newVersionDetails')}</h3>
                <p className="text-xs text-text-secondary mt-1">{t('collection.addAnotherVersionHelp')}</p>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs text-text-muted mb-1 block">{t('card.quantity')}</label>
                  <input
                    type="number" min="1" value={newVersionQuantity}
                    onChange={e => setNewVersionQuantity(parseInt(e.target.value, 10) || 1)}
                    className="input"
                  />
                </div>
                <div>
                  <label className="text-xs text-text-muted mb-1 block">{t('card.condition')}</label>
                  <select value={newVersionCondition} onChange={e => setNewVersionCondition(e.target.value)} className="select">
                    {CONDITIONS.map(c => <option key={c} value={c}>{c}</option>)}
                  </select>
                </div>
              </div>

              <div>
                <label htmlFor={newVersionVariantId} className="text-xs text-text-muted mb-1 block">✨ {t('card.variant')}</label>
                <select id={newVersionVariantId} value={newVersionVariant} onChange={e => setNewVersionVariant(e.target.value)} className="select">
                  {CARD_VARIANTS.map(v => <option key={v} value={v} disabled={!newVersionSelectableVariants.includes(v)} className="disabled:text-text-muted">{v}</option>)}
                </select>
                {newVersionAvailableVariants.length > 0 && (
                  <p className="text-[10px] text-text-muted mt-1">
                    📋 {t('card.availableVariants')}: {newVersionAvailableVariants.join(', ')}
                  </p>
                )}
              </div>

              <div>
                <label className="text-xs text-text-muted mb-1 block">{t('printingDetails.label')}</label>
                <PrintingDetailSelector card={card} lang={newVersionLang} variant={newVersionVariant} value={newVersionPrintingDetails} onChange={setNewVersionPrintingDetails} />
              </div>

              <div>
                <label className="text-xs text-text-muted mb-1.5 block">🌐 {t('lang.selectLabel')}</label>
                <TcgdexLanguageSelect value={newVersionLang} onChange={setNewVersionLang} className="select w-full" />
              </div>

              <div>
                <label className="text-xs text-text-muted mb-1 block">{t('card.purchasePrice')}</label>
                <MoneyInput
                  placeholder={t('card.purchasePricePlaceholder')}
                  value={newVersionPrice}
                  onChange={e => setNewVersionPrice(e.target.value)}
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-2">
                <button
                  type="submit"
                  disabled={cloneMutation.isPending || !exchangeRateReady}
                  className="btn-primary justify-center"
                >
                  <Copy size={14} /> {cloneMutation.isPending ? t('card.adding') : t('collection.addVersionToCollection')}
                </button>
                <button
                  type="button"
                  onClick={() => setShowAddVersionForm(false)}
                  disabled={cloneMutation.isPending}
                  className="btn-ghost justify-center"
                >
                  <ArrowLeft size={14} /> {t('common.back')}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}
    </CardDialog>
  )
}

export default function Collection() {
  const { t, settings, formatPrice, pricePrimaryField, currency } = useSettings()
  const visibleLanguages = useVisibleTcgdexLanguages()
  const [viewMode, setViewMode] = useState('grid')
  const [editingCollectionItem, setEditingCollectionItem] = useState(null) // for CollectionEditModal
  const [showCustomModal, setShowCustomModal] = useState(false)
  const [editCard, setEditCard] = useState(null)
  const [sortBy, setSortBy] = useState('added_at')
  const [sortOrder, setSortOrder] = useState('desc')
  const [searchText, setSearchText] = useState('')
  const [showAdvancedFilters, setShowAdvancedFilters] = useState(false)
  const [showCsvImportModal, setShowCsvImportModal] = useState(false)
  const [showPrintingDetailManager, setShowPrintingDetailManager] = useState(false)
  const csvImportInputRef = useRef(null)
  const queryClient = useQueryClient()
  const {
    filters,
    updateFilter,
    clearFilters,
    searchParams,
    setSearchParams,
  } = useDynamicFilterUrlState(COLLECTION_FILTER_DEFINITIONS)
  // A deep link that already carries filters (Card Lists -> "Not in a list") should
  // show the panel that explains why the collection is narrowed.
  const [showFilters, setShowFilters] = useState(() => hasFilterUrlState(searchParams, COLLECTION_FILTER_DEFINITIONS))
  const {
    filterRarity,
    filterCondition,
    filterVariant,
    filterPrintingDetail,
    filterSet,
    filterType,
    filterCategories,
    filterSubtypes,
    filterLegality,
    filterLang,
    filterMinPrice,
    filterMaxPrice,
    filterDuplicates,
    filterListMembership,
    ruleText,
  } = filters

  const debouncedRuleText = useDebouncedValue(ruleText, RULE_TEXT_DEBOUNCE_MS)
  const collectionQuery = buildCollectionQuery(debouncedRuleText)
  const { data: items = [], isLoading, error } = useQuery({
    queryKey: collectionQuery.queryKey,
    queryFn: () => getCollection(collectionQuery.params).then(r => r.data),
    refetchInterval: 60000,
    placeholderData: collectionQuery.placeholderData,
  })

  const { data: speciesDirectory = [] } = useQuery({
    queryKey: ['species-directory'], queryFn: getSpeciesDirectory,
    enabled: viewMode === 'species', staleTime: 24 * 60 * 60 * 1000,
  })
  const speciesByDexId = useMemo(() => new Map(speciesDirectory.map(entry => [entry.dex_id, entry])), [speciesDirectory])

  const { saveScrollPosition } = useListScrollRestoration({ key: 'collection', isReady: !isLoading })
  useLayoutEffect(() => {
    if (isLoading) return undefined
    let lastScrollY = window.scrollY
    const remember = () => { lastScrollY = window.scrollY }
    window.addEventListener('scroll', remember, { passive: true })
    document.addEventListener('click', remember, true)
    return () => {
      window.removeEventListener('scroll', remember)
      document.removeEventListener('click', remember, true)
      // DOM removal can already have changed native scroll anchoring by here.
      saveScrollPosition('collection-grid', undefined, lastScrollY)
    }
  }, [isLoading, saveScrollPosition])

  const { data: wishlistItems = [] } = useQuery({
    queryKey: ['wishlist'],
    queryFn: () => getWishlist().then(r => r.data),
    staleTime: 60000,
  })
  const wishlistedCardIds = useMemo(() => new Set(
    wishlistItems.flatMap(item => [
      item.card_id,
      item.card?.id,
      item.card?.tcg_card_id,
    ]).filter(Boolean).map(String),
  ), [wishlistItems])
  const hasMixedCollectionLanguages = useMemo(
    () => new Set(items.map(item => item.lang).filter(Boolean)).size > 1,
    [items],
  )

  const COLLECTION_TABS = [
    { to: '/collection', label: t('nav.collection'), icon: Library },
    { to: '/binders', label: t('nav.binders'), icon: BookOpen },
    { to: '/wishlist', label: t('nav.wishlist'), icon: Heart, badge: wishlistItems.length },
  ]

  const { data: allSets = [] } = useQuery({
    queryKey: ['sets', settings.language || 'en'],
    queryFn: () => getSets().then(r => r.data),
    staleTime: 5 * 60 * 1000,
  })

  const targetItemId = searchParams.get('itemId')
  const targetCardId = searchParams.get('cardId')

  const clearTargetParams = () => {
    const next = new URLSearchParams(searchParams)
    next.delete('itemId')
    next.delete('cardId')
    setSearchParams(next, { replace: true })
  }

  useEffect(() => {
    if (isLoading || editingCollectionItem || (!targetItemId && !targetCardId)) return

    const targetItem = items.find(item => {
      if (targetItemId && String(item.id) === targetItemId) return true
      if (!targetItemId && targetCardId) {
        return item.card_id === targetCardId || item.card?.id === targetCardId || item.card?.tcg_card_id === targetCardId
      }
      return false
    })

    if (targetItem) setEditingCollectionItem(targetItem)
    else clearTargetParams()
  }, [isLoading, items, editingCollectionItem, targetItemId, targetCardId])

  useEffect(() => {
    if (!editingCollectionItem) return

    const freshItem = items.find(item => String(item.id) === String(editingCollectionItem.id))
    if (freshItem && freshItem !== editingCollectionItem) {
      setEditingCollectionItem(freshItem)
    }
  }, [items, editingCollectionItem])

  const closeCollectionItemModal = () => {
    setEditingCollectionItem(null)
    if (targetItemId || targetCardId) clearTargetParams()
  }

  const csvImportMutation = useMutation({
    mutationFn: (file) => importCollectionCsv(file),
    onSuccess: (result) => {
      const parts = [
        `${result.added} ${t('collection.csvImportAdded')}`,
        `${result.updated} ${t('collection.csvImportUpdated')}`,
      ]
      if (result.failed > 0) parts.push(`${result.failed} ${t('collection.csvImportFailedRows')}`)
      const message = parts.join(' · ')
      if (result.failed > 0 && result.errors?.length) {
        toast.error(`${message}: ${result.errors.slice(0, 2).join('; ')}`)
      } else {
        toast.success(message)
      }
      invalidateCardState(queryClient)
      invalidateTcgdexFilterLanguages(queryClient)
    },
    onError: (err) => {
      toast.error(getApiErrorMessage(err, t('collection.csvImportFailed')))
    },
    onSettled: () => {
      if (csvImportInputRef.current) csvImportInputRef.current.value = ''
    },
  })

  const handleCsvImport = (event) => {
    const file = event.target.files?.[0]
    if (file) {
      setShowCsvImportModal(false)
      csvImportMutation.mutate(file)
    }
  }

  function getEffectivePrice(card, variant, primaryField = pricePrimaryField) {
    return getEffectiveCardPrice(card, variant, primaryField)
  }

  const facetItems = queryClient.getQueryData(['collection', {}]) || items
  const rarities = useMemo(() => [...new Set(facetItems.map(i => i.card?.rarity).filter(Boolean))].sort(), [facetItems])
  const sets = useMemo(() => {
    const map = new Map()
    facetItems.forEach(i => {
      const s = i.card?.set_ref
      if (s?.id) map.set(s.id, s.name)
    })
    return [...map.entries()].sort((a, b) => a[1].localeCompare(b[1]))
  }, [facetItems])
  const types = useMemo(() => {
    const all = new Set()
    facetItems.forEach(i => (i.card?.types || []).forEach(tp => all.add(tp)))
    return [...all].sort()
  }, [facetItems])
  const cardCategories = useMemo(() => {
    const all = new Set(CARD_CATEGORY_OPTIONS)
    facetItems.forEach(i => {
      const label = getCardCategoryLabel(i.card)
      if (label) all.add(label)
    })
    return sortCardFilterLabels(CARD_CATEGORY_OPTIONS, all)
  }, [facetItems])
  const cardSubtypes = useMemo(() => {
    const all = new Set(CARD_SUBTYPE_OPTIONS)
    facetItems.forEach(i => getCardSubtypeLabels(i.card).forEach(label => all.add(label)))
    return sortCardFilterLabels(CARD_SUBTYPE_OPTIONS, all)
  }, [facetItems])

  const printingDetailOptions = useMemo(() => [...new Set(
    facetItems.flatMap(item => printingDetailValues(item.printing_details))
  )].sort((left, right) => left.localeCompare(right)), [facetItems])

  const hasActiveFilters = filterRarity || filterCondition || filterVariant || filterPrintingDetail || filterSet || filterType || filterCategories.length > 0 || filterSubtypes.length > 0 || filterLegality || filterLang || filterMinPrice || filterMaxPrice || filterDuplicates || filterListMembership || ruleText.trim()
  const hasAdvancedFilters = filterCategories.length > 0 || filterSubtypes.length > 0 || filterLegality || filterLang || filterMinPrice || filterMaxPrice || filterDuplicates || ruleText.trim()

  const filtered = useMemo(() => {
    let result = items.filter(item => {
      const card = item.card
      const marketPrice = getEffectivePrice(card, item.variant)
      if (filterRarity && card?.rarity !== filterRarity) return false
      if (filterCondition && item.condition !== filterCondition) return false
      if (filterVariant && item.variant !== filterVariant) return false
      if (!matchesPrintingDetailFilter(item, filterPrintingDetail)) return false
      if (filterSet) {
        if (item.card?.set_ref?.id !== filterSet) return false
      }
      if (filterType && !(card?.types || []).includes(filterType)) return false
      if (filterCategories.length > 0) {
        const category = normalizeCardFilterValue(getCardCategoryLabel(card))
        const categoryMatches = filterCategories.some(filter => normalizeCardFilterValue(filter) === category)
        if (!categoryMatches) return false
      }
      if (filterSubtypes.length > 0) {
        const subtypes = getCardSubtypeLabels(card).map(normalizeCardFilterLabelKey)
        const subtypeMatches = filterSubtypes.some(filter => subtypes.includes(normalizeCardFilterLabelKey(filter)))
        if (!subtypeMatches) return false
      }
      if (filterLegality === 'standard' && !item.standard_legal) return false
      if (filterLang && item.lang !== filterLang) return false
      if (filterMinPrice && marketPrice < parseFloat(filterMinPrice)) return false
      if (filterMaxPrice && marketPrice > parseFloat(filterMaxPrice)) return false
      if (filterDuplicates && item.quantity < 2) return false
      if (!collectionItemMatchesListMembership(item, filterListMembership)) return false
      if (searchText) {
        const q = normalizeSearchText(searchText)
        const nameMatch = textIncludes(card?.name, q)
        const setMatch = textIncludes(card?.set_name, q) || textIncludes(card?.set?.name, q) || textIncludes(card?.set_ref?.name, q)
        const numberMatch = cardNumberMatches(card?.number, q) || cardNumberMatches(card?.localId, q)
        // Support "SET NUMBER" shortcode (e.g. "PFL 001", "OBF 125", "30C 001")
        const codeMatch = /^([A-Za-z0-9]+)\s+(\d+)$/.exec(q)
        let shortcodeMatch = false
        if (codeMatch) {
          const [, setCode, num] = codeMatch
          const normalizedNum = String(parseInt(num, 10))
          const cardAbbr = normalizeSearchText(card?.set_ref?.abbreviation)
          const cardSetId = normalizeSearchText(card?.set_id || card?.set?.id)
          const cardTcgSetId = normalizeSearchText(card?.set_ref?.tcg_set_id)
          shortcodeMatch = (cardAbbr === setCode || cardSetId.includes(setCode) || cardTcgSetId === setCode) && cardNumberMatches(card?.number || card?.localId, normalizedNum)
        }
        if (!nameMatch && !setMatch && !numberMatch && !shortcodeMatch) return false
      }
      return true
    })

    result = [...result].sort((a, b) => {
      let valA, valB
      switch (sortBy) {
        case 'added_at': valA = a.added_at || ''; valB = b.added_at || ''; break
        case 'quantity': valA = a.quantity; valB = b.quantity; break
        case 'purchase_price': valA = a.purchase_price ?? -1; valB = b.purchase_price ?? -1; break
        case 'market_price': valA = getEffectivePrice(a.card, a.variant); valB = getEffectivePrice(b.card, b.variant); break
        case 'price_trend': valA = getEffectivePrice(a.card, a.variant, 'price_trend'); valB = getEffectivePrice(b.card, b.variant, 'price_trend'); break
        case 'set': valA = a.card?.set_ref?.name || ''; valB = b.card?.set_ref?.name || ''; break
        case 'card_id': valA = collectionCardIdKey(a); valB = collectionCardIdKey(b); break
        case 'name': valA = a.card?.name?.toLowerCase() || ''; valB = b.card?.name?.toLowerCase() || ''; break
        default: return 0
      }
      if (valA < valB) return sortOrder === 'asc' ? -1 : 1
      if (valA > valB) return sortOrder === 'asc' ? 1 : -1
      return 0
    })

    return result
  }, [items, filterRarity, filterCondition, filterVariant, filterPrintingDetail, filterSet, filterType, filterCategories, filterSubtypes, filterLegality, filterLang, filterMinPrice, filterMaxPrice, filterDuplicates, filterListMembership, searchText, sortBy, sortOrder, pricePrimaryField])

  const bulkRemoval = useBulkRemoval({
    items: filtered, kind: 'collection', scopeKey: 'collection', t,
    remove: bulkRemoveCollectionItems,
    blocked: csvImportMutation.isPending,
  })
  const selectionCheckbox = item => (
    <input type="checkbox" className="h-4 w-4 accent-brand-red" checked={bulkRemoval.selectedIds.has(item.id)}
      disabled={bulkRemoval.locked} aria-label={`${t('bulkRemoval.select')} ${item.card?.name || item.id}`}
      onClick={event => event.stopPropagation()} onChange={() => bulkRemoval.toggle(item)} />
  )
  const totalValue = filtered.reduce((sum, item) => sum + (getEffectivePrice(item.card, item.variant) * item.quantity), 0)
  const totalCards = filtered.reduce((sum, item) => sum + item.quantity, 0)
  const exportParams = { price_field: pricePrimaryField, currency }
  const handleExport = async (exporter) => {
    try {
      await exporter(exportParams)
    } catch (error) {
      toast.error(getApiErrorMessage(error, t('common.error')))
    }
  }

  const setDynamicFilter = (key, value) => updateFilter(key, value)

  const clearDynamicFilters = () => {
    clearFilters()
    setShowAdvancedFilters(false)
  }

  const toggleFilters = () => {
    if (!showFilters) setShowAdvancedFilters(Boolean(hasAdvancedFilters))
    setShowFilters(current => !current)
  }

  if (isLoading) {
    return (
      <div className="space-y-4">
        <TabNav tabs={COLLECTION_TABS} />
        <div className="skeleton h-8 w-48 rounded" />
        {[...Array(5)].map((_, i) => <div key={i} className="skeleton h-16 rounded-xl" />)}
      </div>
    )
  }

  const renderCollectionCard = item => {
    const card = item.card
    const marketPrice = getEffectivePrice(card, item.variant)
    const cardState = {
      ...withCollectionItemState(card, item),
      wishlisted: [
        item.card_id,
        card?.id,
        card?.tcg_card_id,
      ].filter(Boolean).some(id => wishlistedCardIds.has(String(id))),
    }
    return (
      <CollectionCardDisplay
        key={item.id}
        item={item}
        price={marketPrice > 0 ? formatPrice(marketPrice) : null}
        languageLabel={hasMixedCollectionLanguages && item.lang ? tcgdexLanguageLabel(item.lang) : null}
        variantEffectSource={item}
        stateIndicatorProps={{ card: cardState, alwaysShowQuantity: true }}
        captionAccessory={viewMode === 'species' && cardDexIds(item).length > 1 ? (
          <span className="badge badge-gray px-1 py-0 text-[9px]"
            title={t('collection.multiSpeciesHint')} aria-label={t('collection.multiSpeciesHint')}>
            +{cardDexIds(item).length - 1}
          </span>
        ) : null}
        onClick={bulkRemoval.active ? undefined : () => setEditingCollectionItem(item)}
        onSelect={bulkRemoval.active ? () => bulkRemoval.toggle(item) : undefined}
        selected={bulkRemoval.selectedIds.has(item.id)}
        unavailableReason={bulkRemoval.active && bulkRemoval.locked ? t('common.loading') : undefined}
        overlay={(
          <>
            <ProductSourceBadge item={item} t={t} compact className="absolute bottom-2 left-2 z-20 h-6 w-6" />
          </>
        )}
      />
    )
  }

  return (
    <>
      <div className={`space-y-4 ${bulkRemoval.active ? 'pb-48 lg:pb-6' : 'pb-2'}`}>
        <TabNav tabs={COLLECTION_TABS} />

      {/* ─── Header ───────────────────────────────────────────────── */}
      <header className={`flex items-center justify-between gap-2 mb-4 flex-wrap ${bulkRemoval.active ? 'lg:sticky lg:top-3 lg:z-30' : ''}`}>
        <div className="min-w-0">
          <h1 className="text-xl font-bold text-text-primary">{t('collection.title')}</h1>
          <p className="text-sm text-text-secondary mt-1">
            {totalCards.toLocaleString()} {t('collection.cards')} · {formatPrice(totalValue)} {t('collection.totalValue')}
          </p>
        </div>
        <BulkRemovalActions selection={bulkRemoval} empty={filtered.length === 0}>
          <div className="flex items-center gap-2 flex-wrap">

          <BulkRemovalToggle selection={bulkRemoval} empty={filtered.length === 0} />
          {/* VIEW TOGGLE */}
          <div className="flex items-center gap-0.5 bg-bg-elevated rounded-lg p-1">
            <button
              onClick={() => setViewMode('grid')}
              aria-label={t('collection.binderView')} aria-pressed={viewMode === 'grid'}
              title={t('collection.binderView')}
              className={`p-1.5 rounded-md transition-colors ${viewMode === 'grid' ? 'bg-brand-red text-white' : 'text-text-muted hover:text-text-primary'}`}
            >
              <Grid2X2 size={15} />
            </button>
            <button
              type="button" onClick={() => setViewMode('species')}
              className={`flex items-center gap-1 p-1.5 rounded-md text-xs transition-colors ${viewMode === 'species' ? 'bg-brand-red text-white' : 'text-text-muted hover:text-text-primary'}`}
              aria-label={t('collection.byPokemon')} aria-pressed={viewMode === 'species'}
              title={t('collection.byPokemon')}
            >
              <span data-pikachu-silhouette aria-hidden="true" className="block h-5 w-5 bg-current" style={{ mask: 'url(/pikachu-silhouette.svg) center / contain no-repeat', WebkitMask: 'url(/pikachu-silhouette.svg) center / contain no-repeat' }} />
            </button>
            <button
              onClick={() => setViewMode('list')}
              aria-label={t('collection.listView')} aria-pressed={viewMode === 'list'}
              title={t('collection.listView')}
              className={`p-1.5 rounded-md transition-colors ${viewMode === 'list' ? 'bg-brand-red text-white' : 'text-text-muted hover:text-text-primary'}`}
            >
              <List size={15} />
            </button>
          </div>

          <button onClick={() => setShowCustomModal(true)}
            className="btn-ghost text-sm py-1.5 border-yellow/30 text-yellow hover:bg-yellow/10">
            <PenLine size={14} /> {t('collection.addCustomCard')}
          </button>
          <button
            type="button"
            onClick={() => setShowPrintingDetailManager(true)}
            className="btn-ghost px-2 py-1.5 text-sm"
            title={t('printingDetails.manage')}
            aria-label={t('printingDetails.manage')}
          >
            <Tags size={14} />
          </button>
          <input
            ref={csvImportInputRef}
            type="file"
            accept=".csv,text/csv"
            className="hidden"
            onChange={handleCsvImport}
          />
          <button
            onClick={() => setShowCsvImportModal(true)}
            disabled={csvImportMutation.isPending}
            title={t('collection.importCsvHint')}
            aria-label={t('collection.importCsv')}
            className="btn-ghost text-sm py-1.5 px-2"
          >
            <Upload size={14} />CSV
          </button>
          <button onClick={() => handleExport(exportCSV)} className="btn-ghost text-sm py-1.5 px-2" title="CSV" aria-label="CSV"><Download size={14} />CSV</button>
          <button onClick={() => handleExport(exportPDF)} className="btn-ghost text-sm py-1.5"><Download size={14} />PDF</button>
        </div>
        </BulkRemovalActions>
      </header>

      <PrintingDetailTagManager
        isOpen={showPrintingDetailManager}
        onClose={() => setShowPrintingDetailManager(false)}
      />



      {/* ─── Filter & Sort Bar ────────────────────────────────────── */}
      <div className="card space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <SortAsc size={14} className="text-text-muted" />
            <select className="select w-40 py-1.5 text-sm" value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
              <option value="added_at">{t('collection.sortDateAdded')}</option>
              <option value="name">{t('common.name')}</option>
              <option value="quantity">{t('collection.sortQuantity')}</option>
              <option value="purchase_price">{t('collection.sortPurchasePrice')}</option>
              <option value="market_price">{t('collection.sortMarketPrice')}</option>
              <option value="price_trend">{t('collection.sortTrend')}</option>
              <option value="set">{t('collection.sortSet')}</option>
              <option value="card_id">{t('collection.sortCardId')}</option>
            </select>
            <button
              onClick={() => setSortOrder(o => o === 'asc' ? 'desc' : 'asc')}
              className="btn-ghost py-1.5 px-2"
              aria-label={sortOrder === 'asc' ? t('common.sortDescending') : t('common.sortAscending')}
            >
              {sortOrder === 'asc' ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
            </button>
          </div>

          <div className="relative flex-1 min-w-[160px] max-w-xs">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-text-muted" />
            <input type="text" placeholder={t('collection.searchCards')} value={searchText}
              onChange={(e) => setSearchText(e.target.value)} className="input pl-8 text-sm py-1.5" />
          </div>

          <button onClick={toggleFilters} aria-label={t('common.filter')}
            className={`btn-ghost text-sm py-1.5 ${showFilters || hasActiveFilters ? 'border-brand-red/30 text-brand-red' : ''}`}>
            <Filter size={14} /> {t('common.filter')}
            {hasActiveFilters && <span className="ml-1 bg-brand-red text-white text-xs rounded-full w-4 h-4 flex items-center justify-center leading-none">!</span>}
          </button>

        </div>

        {showFilters && (
          <div className="pt-3 border-t border-border space-y-3">
            <h3 className="text-sm font-semibold text-text-primary">{t('common.normalFilters')}</h3>
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            <div>
              <label htmlFor="collection-filter-rarity" className="text-xs text-text-muted mb-1 block">{t('common.rarity')}</label>
              <select id="collection-filter-rarity" className="select py-1.5 text-sm" value={filterRarity} onChange={(e) => setDynamicFilter('filterRarity', e.target.value)}>
                <option value="">{t('common.allRarities')}</option>
                {rarities.map(r => <option key={r} value={r}>{r}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-condition" className="text-xs text-text-muted mb-1 block">{t('common.condition')}</label>
              <select id="collection-filter-condition" className="select py-1.5 text-sm" value={filterCondition} onChange={(e) => setDynamicFilter('filterCondition', e.target.value)}>
                <option value="">{t('common.allConditions')}</option>
                {CONDITIONS.map(c => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-variant" className="text-xs text-text-muted mb-1 block">✨ {t('variants.filterVariant')}</label>
              <select id="collection-filter-variant" className="select py-1.5 text-sm" value={filterVariant} onChange={(e) => setDynamicFilter('filterVariant', e.target.value)}>
                <option value="">{t('variants.allVariants')}</option>
                {CARD_VARIANTS.map(v => <option key={v} value={v}>{v}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-printing-detail" className="text-xs text-text-muted mb-1 block">{t('printingDetails.label')}</label>
              <select id="collection-filter-printing-detail" className="select py-1.5 text-sm" value={filterPrintingDetail} onChange={(e) => setDynamicFilter('filterPrintingDetail', e.target.value)}>
                <option value="">{t('printingDetails.all')}</option>
                <option value="@filter/custom">{t('printingDetails.customOnly')}</option>
                <option value="@filter/unselected">{t('printingDetails.unselected')}</option>
                {printingDetailOptions.map(name => <option key={name} value={name}>{printingDetailLabel(name)}{name.startsWith('@holo/') ? ` (${t('printingDetails.mappedEffect')})` : ''}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-set" className="text-xs text-text-muted mb-1 block">{t('collection.filterSet')}</label>
              <select id="collection-filter-set" className="select py-1.5 text-sm" value={filterSet} onChange={(e) => setDynamicFilter('filterSet', e.target.value)}>
                <option value="">{t('collection.allSets')}</option>
                {sets.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-energy-type" className="text-xs text-text-muted mb-1 block">{t('collection.filterEnergyType')}</label>
              <select id="collection-filter-energy-type" className="select py-1.5 text-sm" value={filterType} onChange={(e) => setDynamicFilter('filterType', e.target.value)}>
                <option value="">{t('collection.allEnergyTypes')}</option>
                {types.map(tp => <option key={tp} value={tp}>{tp}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-list-membership" className="text-xs text-text-muted mb-1 block">{t('collection.filterListMembership')}</label>
              <select id="collection-filter-list-membership" className="select py-1.5 text-sm" value={filterListMembership} onChange={(e) => setDynamicFilter('filterListMembership', e.target.value)}>
                <option value="">{t('common.all')}</option>
                <option value="unfiled">{t('collection.listMembershipUnfiled')}</option>
                <option value="has_unfiled">{t('collection.listMembershipHasUnfiled')}</option>
              </select>
            </div>
            </div>

            <button
              type="button"
              className="btn-ghost w-full justify-between"
              aria-expanded={showAdvancedFilters}
              aria-controls="collection-advanced-filters"
              onClick={() => setShowAdvancedFilters(value => !value)}
            >
              <span>{t('common.advancedFilters')}</span>
              <ChevronDown size={16} className={`transition-transform ${showAdvancedFilters ? 'rotate-180' : ''}`} />
            </button>

            {showAdvancedFilters && (
            <div id="collection-advanced-filters" className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-9 gap-3 rounded-xl border border-border p-3">
            <div>
              <label htmlFor="collection-filter-rule-text" className="text-xs text-text-muted mb-1 block">{t('collection.ruleText')}</label>
              <input id="collection-filter-rule-text" type="text" value={ruleText} onChange={(e) => setDynamicFilter('ruleText', e.target.value)} className="input py-1.5 text-sm" />
            </div>
            <fieldset className="col-span-2 sm:col-span-3 lg:col-span-2">
              <legend className="text-xs text-text-muted mb-1 block">{t('collection.filterCardCategory')}</legend>
              <div className="min-h-[34px] rounded-lg border border-border bg-bg px-2 py-1.5 flex flex-wrap gap-x-3 gap-y-1.5">
                {cardCategories.map(category => (
                  <label key={category} className="inline-flex items-center gap-1.5 text-xs text-text-secondary cursor-pointer whitespace-nowrap">
                    <input
                      type="checkbox"
                      checked={filterCategories.includes(category)}
                      onChange={() => setDynamicFilter('filterCategories', toggleFilterValue(filterCategories, category))}
                      className="w-3.5 h-3.5 accent-brand-red"
                    />
                    <span>{category}</span>
                  </label>
                ))}
              </div>
            </fieldset>
            <fieldset className="col-span-2 sm:col-span-3 lg:col-span-3">
              <legend className="text-xs text-text-muted mb-1 block">{t('collection.filterSubtype')}</legend>
              <div className="min-h-[34px] rounded-lg border border-border bg-bg px-2 py-1.5 flex flex-wrap gap-x-3 gap-y-1.5">
                {cardSubtypes.map(subtype => (
                  <label key={subtype} className="inline-flex items-center gap-1.5 text-xs text-text-secondary cursor-pointer whitespace-nowrap">
                    <input
                      type="checkbox"
                      checked={filterSubtypes.includes(subtype)}
                      onChange={() => setDynamicFilter('filterSubtypes', toggleFilterValue(filterSubtypes, subtype))}
                      className="w-3.5 h-3.5 accent-brand-red"
                    />
                    <span>{subtype}</span>
                  </label>
                ))}
              </div>
            </fieldset>
            <div>
              <label htmlFor="collection-filter-legality" className="text-xs text-text-muted mb-1 block">{t('collection.filterLegality')}</label>
              <select id="collection-filter-legality" className="select py-1.5 text-sm" value={filterLegality} onChange={(e) => setDynamicFilter('filterLegality', e.target.value)}>
                <option value="">{t('collection.allLegalities')}</option>
                <option value="standard">{t('collection.standardLegal')}</option>
              </select>
            </div>
            <div>
              <label htmlFor="collection-filter-language" className="text-xs text-text-muted mb-1 block">{t('lang.filter')}</label>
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
              <label htmlFor="collection-filter-min-price" className="text-xs text-text-muted mb-1 block">{t('collection.filterMinPrice')}</label>
              <input id="collection-filter-min-price" type="number" min="0" step="0.01" placeholder="0" value={filterMinPrice}
                onChange={(e) => setDynamicFilter('filterMinPrice', e.target.value)} className="input py-1.5 text-sm" />
            </div>
            <div>
              <label htmlFor="collection-filter-max-price" className="text-xs text-text-muted mb-1 block">{t('collection.filterMaxPrice')}</label>
              <input id="collection-filter-max-price" type="number" min="0" step="0.01" placeholder="∞" value={filterMaxPrice}
                onChange={(e) => setDynamicFilter('filterMaxPrice', e.target.value)} className="input py-1.5 text-sm" />
            </div>
            <div className="flex items-center gap-2 col-span-2 sm:col-span-1">
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={filterDuplicates} onChange={(e) => setDynamicFilter('filterDuplicates', e.target.checked)}
                  className="w-4 h-4 accent-brand-red" />
                <span className="text-xs text-text-secondary">{t('collection.filterDuplicates')}</span>
              </label>
            </div>
            </div>
            )}
            <div className="flex justify-start border-t border-border pt-3">
              <button type="button" className="btn-ghost" onClick={clearDynamicFilters}>
                <X size={14} /> {t('common.clear')}
              </button>
            </div>
          </div>
        )}
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-brand-red/40 bg-brand-red/10 px-4 py-3 text-sm text-brand-red">
          {t('collection.ruleTextSearchFailed')}
        </div>
      )}

      {items.length > 0 && (
        <CardLegend
          legendProps={{ showProductSource: true }}
        />
      )}

      <BulkRemovalToolbar selection={bulkRemoval} kind="collection" empty={filtered.length === 0} />

      {viewMode === 'species' && (
        <>
          <p className="text-xs text-text-muted">{t('collection.speciesHint')}</p>
          {filtered.length === 0 ? <p className="card text-text-muted">{t('collection.empty')}</p> : (
            <CollectionSpeciesView items={filtered} speciesByDexId={speciesByDexId}
              language={settings?.language} t={t} formatPrice={formatPrice}
              itemValue={item => getEffectivePrice(item.card, item.variant) * item.quantity}
              renderItem={renderCollectionCard} />
          )}
          <div className="flex justify-between text-sm px-1">
            <span className="text-text-muted">{filtered.length} {t('collection.filtered')}</span>
            <span className="font-bold text-gold">{formatPrice(totalValue)}</span>
          </div>
        </>
      )}

      {/* ─── GRID BINDER VIEW ─────────────────────────────────────── */}
      {viewMode === 'grid' && (
        <>
          {items.length === 0 ? (
            <div className="card text-center py-20">
              <img src="/pokeball.svg" className="w-16 h-16 mx-auto mb-4 opacity-20" alt="" />
              <p className="text-text-muted">{t('collection.empty')}</p>
              <p className="text-xs text-text-muted mt-1">{t('collection.emptyHint')}</p>
            </div>
          ) : (
            <div className="binder-grid">
              <WindowedCardGrid listKey="collection" items={filtered} label={t('collection.title')} renderItem={renderCollectionCard} />
            </div>
          )}
          {filtered.length > 0 && (
            <div className="flex items-center justify-between text-sm pt-1 px-1">
              <span className="text-text-muted">{filtered.length} {t('collection.filtered')}</span>
              <span className="font-bold text-gold">{formatPrice(totalValue)}</span>
            </div>
          )}
        </>
      )}

      {/* ─── LIST VIEW (table + mobile cards) ────────────────────── */}
      {viewMode === 'list' && (
        <>
          {items.length === 0 ? (
            <div className="card text-center py-20">
              <div className="w-24 h-24 pokeball-bg mx-auto mb-4 opacity-20" />
              <p className="text-text-muted">{t('collection.empty')}</p>
              <p className="text-xs text-text-muted mt-1">{t('collection.emptyHint')}</p>
            </div>
          ) : (
            <div className="card p-0 overflow-hidden">
              {/* Desktop Table */}
              <div className="hidden md:block overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border bg-bg/50">
                      <th className="text-left px-4 py-3 text-text-muted font-medium">{t('collection.card')}</th>
                      <th className="text-left px-4 py-3 text-text-muted font-medium">✨ {t('variants.label')}</th>
                      <th className="text-center px-4 py-3 text-text-muted font-medium">{t('collection.qty')}</th>
                      <th className="text-center px-4 py-3 text-text-muted font-medium">{t('common.condition')}</th>
                      <th className="text-right px-4 py-3 text-text-muted font-medium">{t('collection.buyPrice')}</th>
                      <th className="text-right px-4 py-3 text-text-muted font-medium">{t('collection.marketPrice')}</th>
                      <th className="text-right px-4 py-3 text-text-muted font-medium">P&amp;L</th>
                      <th className="px-4 py-3" />
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((item) => {
                      const card = item.card
                      const marketPrice = getEffectivePrice(card, item.variant)
                      const totalVal = marketPrice * item.quantity
                      const buyTotal = (item.purchase_price || 0) * item.quantity
                      const pnl = item.purchase_price ? totalVal - buyTotal : null

                      return (
                        <tr
                          key={item.id}
                          className="border-b border-border/50 hover:bg-bg-elevated/50 transition-colors cursor-pointer"
                          onClick={() => bulkRemoval.active ? bulkRemoval.toggle(item) : setEditingCollectionItem(item)}
                        >
                          <td className="px-4 py-3">
                            {bulkRemoval.active && <span className="mr-3 inline-flex">{selectionCheckbox(item)}</span>}
                            <CollectionCardIdentity
                              item={item}
                              name={card?.name}
                              setNumber={[card?.set_ref?.abbreviation || card?.set_id, card?.number].filter(Boolean).join(' ').toUpperCase()}
                              languageLabel={item.lang ? tcgdexLanguageLabel(item.lang) : null}
                              variantEffectSource={item}
                              details={(
                                <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-1">
                                  <ProductSourceBadge item={item} t={t} className="max-w-[180px]" />
                                  <PrintingDetailBadges details={item.printing_details} limit={2} />
                                </div>
                              )}
                            />
                          </td>
                          <td className="px-4 py-3 text-left">
                            {item.variant ? (
                              <span className={clsx('badge text-xs max-w-[150px] justify-center whitespace-normal break-words text-center leading-tight', VARIANT_COLORS[item.variant] || 'badge-gray')}>{item.variant}</span>
                            ) : (
                              <span className="text-text-muted text-xs">—</span>
                            )}
                          </td>
                          <td className="px-4 py-3 text-center">
                            <span className="font-medium text-text-primary">{item.quantity}</span>
                          </td>
                          <td className="px-4 py-3 text-center">
                            <span className={clsx('badge text-xs', CONDITION_COLORS[item.condition] || 'badge-blue')}>{item.condition}</span>
                          </td>
                          <td className="px-4 py-3 text-right text-text-secondary">
                            {item.purchase_price ? formatPrice(item.purchase_price) : '-'}
                          </td>
                          <td className="px-4 py-3 text-right text-text-primary font-medium">
                            {marketPrice > 0 ? <PricingWarningPrice card={card} value={formatPrice(marketPrice)} variant={item.variant} /> : '-'}
                          </td>
                          <td className="px-4 py-3 text-right text-xs font-medium">
                            {pnl !== null ? (
                              <span className={pnl >= 0 ? 'text-green' : 'text-brand-red'}>
                                {pnl >= 0 ? '+' : ''}{formatPrice(pnl)}
                              </span>
                            ) : '-'}
                          </td>
                          <td className="px-4 py-3 text-right">
                            <button
                              type="button"
                              className="rounded-lg p-2 text-text-muted transition-colors hover:bg-bg-card hover:text-text-primary"
                              onClick={(event) => {
                                event.stopPropagation()
                                if (bulkRemoval.active) bulkRemoval.toggle(item)
                                else setEditingCollectionItem(item)
                              }}
                              aria-label={`${t('common.edit')} ${card?.name || ''}`}
                            >
                              <PenLine size={14} aria-hidden />
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                  <tfoot>
                    <tr className="border-t border-border bg-bg/50">
                      <td colSpan={5} className="px-4 py-3 text-text-muted text-sm">{filtered.length} {t('collection.filtered')}</td>
                      <td className="px-4 py-3 text-right font-bold text-green" aria-label={t('collection.totalValue')}>{formatPrice(totalValue)}</td>
                      <td />
                      <td />
                    </tr>
                  </tfoot>
                </table>
              </div>

              {/* Mobile Card Layout */}
              <div className="md:hidden space-y-2 p-2">
                {filtered.map((item) => {
                  const card = item.card
                  const marketPrice = getEffectivePrice(card, item.variant)
                  const totalVal = marketPrice * item.quantity
                  const buyTotal = (item.purchase_price || 0) * item.quantity
                  const pnl = item.purchase_price ? totalVal - buyTotal : null

                  const badges = []
                  if (item.variant) badges.push({ label: item.variant, variant: 'purple' })
                  if (item.condition) badges.push({
                    label: `${item.condition} ×${item.quantity || 1}`,
                    variant: item.condition === 'Mint' ? 'green' : item.condition === 'NM' ? 'blue' : 'yellow',
                  })
                  printingDetailValues(item.printing_details).slice(0, 2).forEach(name => badges.push({ label: name.startsWith('@holo/') ? <span className="inline-flex items-center gap-1" data-printing-effect={name.slice(6)}>{printingDetailLabel(name)}<PrintingEffectSparkle /></span> : printingDetailLabel(name), variant: 'blue' }))
                  const sourceSummary = getProductSourceSummary(item)
                  if (sourceSummary) badges.push({ label: `${t('collection.foundIn')}: ${sourceSummary.label}`, variant: 'gold' })
                  return (
                    <CollectionCardRow
                      key={item.id}
                      item={item}
                      name={card?.name}
                      setNumber={[card?.set_ref?.abbreviation || card?.set_id, card?.number].filter(Boolean).join(' ').toUpperCase()}
                      languageLabel={item.lang ? tcgdexLanguageLabel(item.lang) : null}
                      badges={badges}
                      value={marketPrice > 0 ? formatPrice(totalVal) : '-'}
                      valueSecondary={pnl !== null ? `${pnl >= 0 ? '+' : ''}${formatPrice(pnl)}` : undefined}
                      onClick={() => bulkRemoval.active ? bulkRemoval.toggle(item) : setEditingCollectionItem(item)}
                      rightAction={bulkRemoval.active ? selectionCheckbox(item) : undefined}
                      variantEffectSource={item}
                    />
                  )
                })}
                <div className="border-t border-border pt-2 px-1 flex items-center justify-between text-sm">
                  <span className="text-text-muted">{filtered.length} {t('collection.filtered')}</span>
                  <span className="font-bold text-green">{formatPrice(totalValue)}</span>
                </div>
              </div>
            </div>
          )}
        </>
      )}

      </div>

      {showCsvImportModal && (
        <CsvImportModal
          t={t}
          isImporting={csvImportMutation.isPending}
          onClose={() => setShowCsvImportModal(false)}
          onChooseFile={() => csvImportInputRef.current?.click()}
          onDownloadTemplate={downloadCsvImportTemplate}
        />
      )}

      {/* ─── CollectionEditModal ──────────────────────────────────── */}
      {editingCollectionItem && (
        <CollectionEditModal
          item={editingCollectionItem}
          onClose={closeCollectionItemModal}
        />
      )}

      {editCard && (
        <CustomCardModal
          editCard={editCard}
          onClose={() => setEditCard(null)}
          onCreated={() => {
            setEditCard(null)
            invalidateCardState(queryClient)
            invalidateTcgdexFilterLanguages(queryClient)
          }}
          sets={allSets}
        />
      )}

      {showCustomModal && (
        <CustomCardModal
          onClose={() => setShowCustomModal(false)}
          onCreated={() => { setShowCustomModal(false) }}
          sets={allSets}
          autoAddCollection={true}
        />
      )}
    </>
  )
}
