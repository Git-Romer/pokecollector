import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { Plus, Trash2, Edit2, BookOpen, Star, Package, PackageCheck, Check, X, Library, Heart, Globe, Lock, Copy, Layers3, Inbox } from 'lucide-react'
import { getBinders, createBinder, updateBinder, updateDeck, deleteBinder, getWishlist, getProfile, getCollectionUnfiledSummary } from '../api/client'
import { useSettings } from '../contexts/SettingsContext'
import { useConfirmDialog } from '../contexts/ConfirmDialogContext'
import TabNav from '../components/TabNav'
import AvatarPicker from '../components/AvatarPicker'
import toast from 'react-hot-toast'
import { invalidateTcgdexFilterLanguages } from '../utils/queryInvalidation'

const SPRITE_BASE_URL = 'https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/versions/generation-v/black-white/animated'

const BINDER_COLORS = [
  '#EF1515', '#3b82f6', '#22c55e', '#eab308', '#8b5cf6',
  '#ec4899', '#06b6d4', '#84cc16',
]
const FORMAT_OPTIONS = ['Standard', 'Expanded', 'Unlimited', 'Casual']

function BinderForm({ initial = {}, onSubmit, onCancel, loading }) {
  const { t } = useSettings()
  const isEditing = Boolean(initial.id)
  const [name, setName] = useState(initial.name || '')
  const [desc, setDesc] = useState(initial.description || '')
  const [color, setColor] = useState(initial.color || '#EF1515')
  const [binderType, setBinderType] = useState(initial.binder_type || 'collection')
  const [format, setFormat] = useState(initial.format || '')
  const [targetSize, setTargetSize] = useState(initial.target_size || 60)
  const [iconPokemonId, setIconPokemonId] = useState(initial.icon_pokemon_id || null)
  const [showIconPicker, setShowIconPicker] = useState(false)

  return (
    <div className="space-y-3">
      <input type="text" maxLength={255} placeholder={t('binders.cardListName')} value={name}
        onChange={(e) => setName(e.target.value)} className="input" autoFocus />
      <input type="text" placeholder={t('binders.description')} value={desc}
        onChange={(e) => setDesc(e.target.value)} className="input" />

      {(!isEditing || initial.binder_type !== 'collection') && <div>
        <label className="text-xs text-text-muted mb-2 block">{t('binderTypes.typeLabel')}</label>
        <div className={`grid gap-2 ${isEditing ? 'sm:grid-cols-2' : 'sm:grid-cols-2 lg:grid-cols-4'}`}>
          {!isEditing && <button type="button" onClick={() => setBinderType('collection')}
            className={`flex-1 py-2.5 px-3 rounded-lg border text-sm font-medium transition-all flex items-center justify-center gap-2 ${
              binderType === 'collection'
                ? 'bg-blue/20 border-blue text-blue'
                : 'bg-bg-card border-border text-text-muted hover:border-text-muted'
            }`}>
            <Package size={16} /> {t('binderTypes.collection')}
          </button>}
          <button type="button" onClick={() => setBinderType('wishlist')}
            className={`flex-1 py-2.5 px-3 rounded-lg border text-sm font-medium transition-all flex items-center justify-center gap-2 ${
              binderType === 'wishlist'
                ? 'bg-yellow/20 border-yellow text-yellow'
                : 'bg-bg-card border-border text-text-muted hover:border-text-muted'
            }`}>
            <Star size={16} /> {t('binderTypes.planned')}
          </button>
          <button type="button" onClick={() => setBinderType('deck')}
            className={`flex-1 py-2.5 px-3 rounded-lg border text-sm font-medium transition-all flex items-center justify-center gap-2 ${
              binderType === 'deck'
                ? 'bg-purple-500/20 border-purple-400 text-purple-300'
                : 'bg-bg-card border-border text-text-muted hover:border-text-muted'
            }`}>
            <Layers3 size={16} /> {t('binderTypes.plannedDeck')}
          </button>
          {!isEditing && <button type="button" onClick={() => setBinderType('physical_deck')}
            className={`flex-1 py-2.5 px-3 rounded-lg border text-sm font-medium transition-all flex items-center justify-center gap-2 ${
              binderType === 'physical_deck'
                ? 'bg-green/20 border-green text-green'
                : 'bg-bg-card border-border text-text-muted hover:border-text-muted'
            }`}>
            <PackageCheck size={16} /> {t('binderTypes.realDeck')}
          </button>}
        </div>
        <p className="text-xs text-text-muted mt-1.5">
          {binderType === 'collection'
            ? t('binderTypes.collectionDesc')
            : binderType === 'deck'
              ? t('binderTypes.plannedDeckDesc')
              : binderType === 'physical_deck'
                ? t('binderTypes.realDeckDesc')
              : t('binderTypes.plannedDesc')}
        </p>
      </div>}

      {['deck', 'physical_deck'].includes(binderType) && <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label className="text-xs text-text-muted mb-2 block">{t('binderTypes.format')}</label>
          <select value={format || 'Casual'} onChange={(e) => setFormat(e.target.value)} className="select">
            {FORMAT_OPTIONS.map(option => <option key={option} value={option}>{option}</option>)}
          </select>
          <p className="text-xs text-text-muted mt-1.5">{t('binderTypes.deckFormatHint')}</p>
        </div>
        <div>
          <label className="text-xs text-text-muted mb-2 block">{t('decks.target')}</label>
          <select value={targetSize} onChange={(e) => setTargetSize(Number(e.target.value))} className="select">
            {[20, 40, 60].map(size => <option key={size} value={size}>{size}</option>)}
          </select>
          <p className="text-xs text-text-muted mt-1.5">{t('binderTypes.deckSizeHint')}</p>
        </div>
      </div>}

      <div>
        <label className="text-xs text-text-muted mb-2 block">{t('binders.color')}</label>
        <div className="flex gap-2">
          {BINDER_COLORS.map((c) => (
            <button key={c} type="button"
              className={`w-6 h-6 rounded-full border-2 transition-all ${
                color === c ? 'border-white scale-110' : 'border-transparent hover:scale-110'
              }`}
              style={{ backgroundColor: c }}
              onClick={() => setColor(c)} />
          ))}
        </div>
      </div>

      <div>
        <label className="text-xs text-text-muted mb-2 block">{t('binders.icon')}</label>
        <div className="rounded-xl border border-border bg-bg-card p-4">
          <div className="flex items-center gap-4">
            <button
              type="button"
              onClick={() => setShowIconPicker(true)}
              className="w-24 h-24 rounded-2xl border border-border bg-bg-surface flex items-center justify-center flex-shrink-0 hover:border-brand-red/50 transition-colors"
              aria-label={t('binders.chooseIcon')}
              title={t('binders.chooseIcon')}
            >
              {iconPokemonId ? (
                <img src={`${SPRITE_BASE_URL}/${iconPokemonId}.gif`} alt={`Pokemon ${iconPokemonId}`} className="max-h-20 max-w-full object-contain pixelated" />
              ) : (
                <BookOpen size={32} style={{ color }} />
              )}
            </button>
            <div className="min-w-0 space-y-1">
              <p className="text-sm font-medium text-text-primary">{t('binders.chooseIcon')}</p>
              <p className="text-xs text-text-muted">{t('binders.iconHint')}</p>
              {iconPokemonId && (
                <button type="button" onClick={() => setIconPokemonId(null)} className="text-xs text-text-muted hover:text-brand-red">
                  {t('binders.clearIcon')}
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
      <div className="flex gap-2">
        <button onClick={() => onSubmit({
          name: name.trim(),
          description: desc,
          color,
          ...((!isEditing || initial.binder_type !== 'collection') && { binder_type: binderType }),
          format: ['deck', 'physical_deck'].includes(binderType) ? (format || 'Casual') : null,
          target_size: ['deck', 'physical_deck'].includes(binderType) ? targetSize : null,
          icon_pokemon_id: iconPokemonId,
        })}
          disabled={!name.trim() || loading} className="btn-primary flex-1">
          <Check size={14} /> {loading ? t('common.saving') : t('common.save')}
        </button>
        <button onClick={onCancel} className="btn-ghost">
          <X size={14} /> {t('common.cancel')}
        </button>
      </div>
      <AvatarPicker
        isOpen={showIconPicker}
        onClose={() => setShowIconPicker(false)}
        onSelect={(pokemonId) => setIconPokemonId(pokemonId)}
        currentAvatarId={iconPokemonId}
        title={t('binders.chooseIcon')}
      />
    </div>
  )
}

export default function Binders() {
  const navigate = useNavigate()
  const { t } = useSettings()
  const confirmDialog = useConfirmDialog()
  const queryClient = useQueryClient()
  const [creating, setCreating] = useState(false)
  const [editingId, setEditingId] = useState(null)
  const { data: binderData = [], isLoading } = useQuery({
    queryKey: ['binders'],
    queryFn: () => getBinders().then(r => r.data),
  })

  // A count, not a list: "not in a list" is whichever collection rows no binder
  // or Real Deck has allocated, so it is derived on every visit instead of stored.
  const { data: unfiledSummary } = useQuery({
    queryKey: ['collection-unfiled-summary'],
    queryFn: getCollectionUnfiledSummary,
  })

  const { data: wishlistItems = [] } = useQuery({
    queryKey: ['wishlist'],
    queryFn: () => getWishlist().then(r => r.data),
    staleTime: 60000,
  })

  const { data: profileData } = useQuery({
    queryKey: ['profile'],
    queryFn: () => getProfile(),
    staleTime: 60000,
  })
  const profileIsPublic = !!profileData?.is_profile_public
  const publicHandle = profileData?.public_handle
  const publicProfilesEnabled = !!profileData?.feature_enabled
  const binders = Array.isArray(binderData) ? binderData : []

  const COLLECTION_TABS = [
    { to: '/collection', label: t('nav.collection'), icon: Library },
    { to: '/binders', label: t('nav.binders'), icon: BookOpen },
    { to: '/wishlist', label: t('nav.wishlist'), icon: Heart, badge: wishlistItems.length },
  ]

  const createMutation = useMutation({
    mutationFn: createBinder,
    onSuccess: () => {
      toast.success(t('binders.created'))
      queryClient.invalidateQueries({ queryKey: ['binders'] })
      queryClient.invalidateQueries({ queryKey: ['decks'] })
      invalidateTcgdexFilterLanguages(queryClient)
      setCreating(false)
    },
    onError: () => toast.error(t('binders.createFailed')),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, data }) => updateBinder(id, data),
    onSuccess: () => {
      toast.success(t('binders.updated'))
      queryClient.invalidateQueries({ queryKey: ['binders'] })
      queryClient.invalidateQueries({ queryKey: ['decks'] })
      invalidateTcgdexFilterLanguages(queryClient)
      setEditingId(null)
    },
    onError: (error) => toast.error(error.response?.data?.detail || t('binders.updateFailed')),
  })

  const deleteMutation = useMutation({
    mutationFn: deleteBinder,
    onSuccess: () => {
      toast.success(t('binders.deleted'))
      queryClient.invalidateQueries({ queryKey: ['binders'] })
      queryClient.invalidateQueries({ queryKey: ['decks'] })
      invalidateTcgdexFilterLanguages(queryClient)
    },
  })

  const publicToggleMutation = useMutation({
    mutationFn: ({ id, is_public, isDeck }) => isDeck
      ? updateDeck(id, { is_public })
      : updateBinder(id, { is_public }),
    onSuccess: () => {
      toast.success(t('binders.publicUpdated'))
      queryClient.invalidateQueries({ queryKey: ['binders'] })
    },
    onError: (error) => toast.error(error.response?.data?.detail || t('binders.updateFailed')),
  })

  const copyPublicBinderLink = async (binderId, isDeck = false) => {
    const url = `${window.location.origin}/u/${publicHandle}/${isDeck ? 'deck' : 'binder'}/${binderId}`
    try {
      await navigator.clipboard.writeText(url)
      toast.success(t('settings.linkCopied'))
    } catch {
      toast.error(t('settings.linkCopyFailed'))
    }
  }

  return (
    <div className="space-y-4 pb-2">
      <TabNav tabs={COLLECTION_TABS} />
      <div className="flex items-center justify-between gap-2 mb-4 flex-wrap">
        <div className="min-w-0">
          <h1 className="text-xl font-bold text-text-primary">{t('binders.title')}</h1>
          <p className="text-sm text-text-secondary mt-1">{t('binders.subtitle')}</p>
        </div>
        <button onClick={() => setCreating(true)} className="btn-primary">
          <Plus size={16} /> {t('binders.newCardList')}
        </button>
      </div>

      {creating && (
        <div className="card border-brand-red/30">
          <h3 className="text-base font-semibold text-text-primary mb-4">{t('binders.createCardList')}</h3>
          <BinderForm onSubmit={(data) => createMutation.mutate(data)} onCancel={() => setCreating(false)} loading={createMutation.isPending} />
        </div>
      )}

      {isLoading ? (
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4">
          {[...Array(4)].map((_, i) => <div key={i} className="skeleton h-40 rounded-xl" />)}
        </div>
      ) : binders.length === 0 && !creating ? (
        <div className="card text-center py-20">
          <BookOpen size={48} className="mx-auto mb-4 text-text-muted" />
          <p className="text-text-muted">{t('binders.empty')}</p>
          <p className="text-xs text-text-muted mt-1">{t('binders.emptyHint')}</p>
          <button onClick={() => setCreating(true)} className="btn-primary mt-4 mx-auto w-fit">
            <Plus size={16} /> {t('binders.createFirst')}
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4">
          {binders.length > 0 && unfiledSummary?.copies > 0 && (
            <Link
              to="/collection?list_membership=unfiled"
              className="card relative block cursor-pointer border-dashed transition-colors hover:border-text-muted/50"
              aria-label={`${t('binders.unfiledTitle')} — ${t('binders.unfiledHint')}`}
            >
              <div className="pt-2">
                <Inbox size={32} className="mb-3 text-text-muted" />
                <h3 className="mb-1 truncate text-sm font-semibold text-text-primary">{t('binders.unfiledTitle')}</h3>
                <div className="mt-1.5">
                  <span className="inline-flex items-center gap-1 rounded-full bg-bg-elevated px-2 py-0.5 text-[11px] font-medium text-text-muted">
                    <Inbox size={11} /> {t('binders.unfiledBadge')}
                  </span>
                </div>
                <p className="text-xs text-text-muted mt-1">{t('binders.unfiledHint')}</p>
                <p className="text-sm text-text-secondary mt-2">
                  {unfiledSummary.copies} {unfiledSummary.copies === 1 ? t('binders.card') : t('binders.cards')}
                </p>
              </div>
            </Link>
          )}
          {binders.map((binder) => {
            const isWishlist = binder.binder_type === 'wishlist'
            const isPlannedDeck = binder.binder_type === 'deck'
            const isRealDeck = binder.binder_type === 'physical_deck'
            const isDeck = isPlannedDeck || isRealDeck
            const TypeIcon = isRealDeck ? PackageCheck : isPlannedDeck ? Layers3 : isWishlist ? Star : BookOpen
            const totalCount = binder.card_count || 0
            const uniqueCount = binder.unique_card_count || 0
            const showUniqueCount = uniqueCount > 0 && uniqueCount !== totalCount
            return (
              <div key={binder.id}>
                {editingId === binder.id ? (
                  <div className="card">
                    <BinderForm initial={binder}
                      onSubmit={(data) => updateMutation.mutate({ id: binder.id, data })}
                      onCancel={() => setEditingId(null)} loading={updateMutation.isPending} />
                  </div>
                ) : (
                  <div className="card cursor-pointer hover:border-opacity-50 group relative"
                    style={{ borderColor: `${binder.color}30` }}
                    onClick={() => navigate(isDeck ? `/decks/${binder.id}` : `/binders/${binder.id}`)}>
                    <div className="absolute top-0 left-0 right-0 h-1 rounded-t-xl" style={{ backgroundColor: binder.color }} />
                    <div className="pt-2">
                      {binder.icon_pokemon_id ? (
                        <img src={`${SPRITE_BASE_URL}/${binder.icon_pokemon_id}.gif`} alt="" className="max-h-10 max-w-10 object-contain mb-2 pixelated" loading="lazy" />
                      ) : (
                        <TypeIcon size={32} className="mb-3" style={{ color: binder.color }} />
                      )}
                      <h3 className="mb-1 truncate pr-10 text-sm font-semibold text-text-primary">{binder.name}</h3>
                      <div className="mt-1.5">
                        <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          isRealDeck ? 'bg-green/20 text-green' : isPlannedDeck ? 'bg-purple-500/20 text-purple-300' : isWishlist ? 'bg-yellow/20 text-yellow' : 'bg-blue/20 text-blue'
                        }`}>
                          <TypeIcon size={11} /> {isRealDeck ? t('binderTypes.realDeck') : isPlannedDeck ? t('binderTypes.plannedDeck') : isWishlist ? t('binderTypes.planned') : t('binderTypes.collection')}
                        </span>
                      </div>
                      {binder.description && (
                        <p className="text-xs text-text-muted mt-1 line-clamp-2">{binder.description}</p>
                      )}
                      {isDeck && (
                        <p className="text-xs text-yellow mt-1">{t(`decks.format${binder.format || 'Casual'}`)} · {binder.target_size || 60} {t('binders.cards')}</p>
                      )}
                      <p className="text-sm text-text-secondary mt-2">
                        {totalCount} {totalCount === 1 ? t('binders.card') : t('binders.cards')}
                      </p>
                      {showUniqueCount && (
                        <p className="text-xs text-text-muted mt-0.5">
                          {uniqueCount} {uniqueCount === 1 ? t('binders.uniqueCard') : t('binders.uniqueCards')}
                        </p>
                      )}
                      {!isWishlist && publicProfilesEnabled && (
                        <div className="mt-2 pt-2 border-t border-border/50" onClick={(e) => e.stopPropagation()}>
                          {profileIsPublic ? (
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-[11px] text-text-muted flex items-center gap-1">
                                {binder.is_public ? <Globe size={12} className="text-green" /> : <Lock size={12} />}
                                {t('binders.sharePublicly')}
                              </span>
                              <button
                                type="button"
                                onClick={() => publicToggleMutation.mutate({ id: binder.id, is_public: !binder.is_public, isDeck })}
                                disabled={publicToggleMutation.isPending}
                                aria-label={t('binders.sharePublicly')}
                                aria-pressed={!!binder.is_public}
                                className={`relative w-9 h-5 rounded-full transition-colors flex-shrink-0 ${
                                  binder.is_public ? 'bg-brand-red' : 'bg-bg-elevated border border-border'
                                }`}
                              >
                                <span
                                  className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white shadow transition-transform ${
                                    binder.is_public ? 'translate-x-4' : 'translate-x-0'
                                  }`}
                                />
                              </button>
                            </div>
                          ) : (
                            <p className="text-[10px] text-text-muted leading-snug">
                              {t('binders.enablePublicProfileHint')}
                            </p>
                          )}
                          {binder.is_public && profileIsPublic && publicHandle && (
                            <button
                              type="button"
                              onClick={() => copyPublicBinderLink(binder.id, isDeck)}
                              className="mt-1 flex items-center gap-1 text-[10px] text-text-muted hover:text-text-primary transition-colors"
                            >
                              <Copy size={10} /> {t('binders.copyPublicLink')}
                            </button>
                          )}
                        </div>
                      )}
                    </div>

                    <div className="absolute top-3 right-3 flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                      <button onClick={(e) => { e.stopPropagation(); setEditingId(binder.id) }}
                        className="text-text-muted hover:text-text-primary bg-bg/80 rounded p-1 transition-colors">
                        <Edit2 size={12} />
                      </button>
                      <button onClick={async (e) => {
                        e.stopPropagation()
                        const confirmed = await confirmDialog({
                          title: t('common.delete'),
                          message: t('binders.deleteConfirm').replace('{name}', binder.name),
                          confirmLabel: t('common.delete'),
                          destructive: true,
                        })
                        if (confirmed) deleteMutation.mutate(binder.id)
                      }} className="text-text-muted hover:text-brand-red bg-bg/80 rounded p-1 transition-colors"
                        aria-label={`${t('common.delete')}: ${binder.name}`}>
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
