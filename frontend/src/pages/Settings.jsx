import { useState, useRef, useEffect } from 'react'
import { formatDistanceToNow } from 'date-fns'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Crown, RefreshCw, Download, Upload, Plus, Pencil, Trash2, User, UserCheck, UserX, Copy, Link2, ShieldCheck, Unlink } from 'lucide-react'
import {
  downloadBackup, restoreBackup, exportCSV,
  getArtworkStatus, startArtworkRecheck,
  getSetting, setSetting, getTelegramStatus, setAuthMode,
  getUsers, createUser, updateUser, deleteUser, changePassword, changeAvatar, changeUsername,
  getContributors, getSupporters, downloadDebugLog,
  getProfile, updateProfile, deleteScanDiagnostics,
  deleteAllCollectionCardPhotos,
  getOidcIdentity, linkOidcIdentity, unlinkOidcIdentity,
} from '../api/client'
import api from '../api/client'
import { useAuth } from '../contexts/AuthContext'
import { useTheme } from '../hooks/useTheme'
import { useSettings } from '../contexts/SettingsContext'
import { useReleaseNotes } from '../contexts/ReleaseNotesContext'
import { useConfirmDialog } from '../contexts/ConfirmDialogContext'
import Modal from '../components/ui/Modal'
import AvatarPicker from '../components/AvatarPicker'
import ScannerSettingsCard from '../components/ScannerSettingsCard'
import NotificationsCard from '../components/pwa/NotificationsCard'
import WhatTrackSettingsCard from '../components/WhatTrackSettingsCard'
import { SectionHeader, SettingsCard, SettingsRow, Toggle, SelectControl } from '../components/ui/SettingsControls'
import toast from 'react-hot-toast'
import { APP_LANGUAGES } from '../utils/appLanguages'
import { currencyOptionsFor } from '../utils/currencyOptions'
import { invalidateCollectionPhotoState } from '../utils/queryInvalidation'
import { parseOidcIdentity, safeAuthorizationUrl } from '../utils/oidcAuth'

// ─── Sub-components ───────────────────────────────────────────────────────────

function ContributorsSection({ t }) {
  const { data: contributors = [], isLoading } = useQuery({
    queryKey: ['contributors'],
    queryFn: () => getContributors(),
    staleTime: 60 * 60 * 1000,
  })

  if (isLoading) {
    return (
      <SettingsCard>
        <div className="p-4 flex justify-center">
          <div className="skeleton h-8 w-48 rounded" />
        </div>
      </SettingsCard>
    )
  }

  return (
    <SettingsCard>
      <div className="p-4">
        <div className="flex flex-wrap gap-4 justify-center">
          {contributors.map((c) => (
            <a key={c.login} href={c.html_url} target="_blank" rel="noreferrer" className="flex flex-col items-center gap-1.5 group">
              <img src={c.avatar_url} alt={c.login} className="w-12 h-12 rounded-full border-2 border-border group-hover:border-brand-red transition-colors" />
              <span className="text-[10px] font-semibold text-text-secondary group-hover:text-text-primary transition-colors">{c.login}</span>
              <span className="text-[9px] text-text-muted">
                {c.manual ? (c.note || t('settings.manualContributor')) : `${c.contributions} ${t('settings.commits')}`}
              </span>
            </a>
          ))}
        </div>
      </div>
    </SettingsCard>
  )
}

const SUPPORTER_CROWN_COLORS = {
  gold: '#facc15',
  silver: '#d1d5db',
  bronze: '#fb923c',
}

const CURRENCY_SYMBOLS = {
  EUR: '€',
  USD: '$',
  GBP: '£',
}

function formatSupporterAmount(amountCents, currency = 'EUR') {
  const cents = typeof amountCents === 'bigint' ? amountCents : BigInt(amountCents || 0)
  const safeCurrency = currency || 'EUR'
  const formattedAmount = `${cents / 100n}.${String(cents % 100n).padStart(2, '0')}`
  const symbol = CURRENCY_SYMBOLS[safeCurrency]
  if (symbol) return `${symbol}${formattedAmount}`
  return `${formattedAmount} ${safeCurrency}`
}

export function summarizeSupporters(supporters = []) {
  const amountTotals = new Map()
  let donationCount = 0n
  let hasMixedCurrency = false

  for (const supporter of supporters) {
    if (!supporter.support) continue
    const support = supporter.support
    donationCount += BigInt(support.donation_count)
    if (support.currency === 'MIXED') {
      hasMixedCurrency = true
      continue
    }
    amountTotals.set(
      support.currency,
      (amountTotals.get(support.currency) || 0n) + BigInt(support.total_amount_cents),
    )
  }

  return {
    supporterCount: supporters.length,
    donationCount,
    amountTotals: [...amountTotals.entries()]
      .sort(([leftCurrency], [rightCurrency]) => leftCurrency.localeCompare(rightCurrency))
      .map(([currency, amountCents]) => ({ currency, amountCents })),
    hasMixedCurrency,
  }
}

function SupporterCard({ supporter, t }) {
  const support = supporter.support
  const content = (
    <div className="flex items-center gap-3 px-3 py-2 rounded-xl bg-bg-elevated border border-border text-left transition-colors hover:border-brand-red/50">
      {supporter.crown && (
        <Crown
          size={18}
          fill="currentColor"
          style={{ color: SUPPORTER_CROWN_COLORS[supporter.crown] || SUPPORTER_CROWN_COLORS.gold }}
          aria-label={supporter.crown}
          className="flex-shrink-0"
        />
      )}
      <div className="min-w-0">
        <p className="text-xs font-semibold text-text-primary truncate">{supporter.name}</p>
        {support && (
          <p className="text-[11px] text-text-secondary">
            {formatSupporterAmount(support.total_amount_cents, support.currency)} · {support.donation_count} {support.donation_count === 1 ? t('settings.supporterDonation') : t('settings.supporterDonations')}
          </p>
        )}
        {support?.latest_supported_on && (
          <p className="text-[10px] text-text-muted">{t('settings.latestSupport')}: {support.latest_supported_on}</p>
        )}
      </div>
    </div>
  )

  if (supporter.url) {
    return (
      <a href={supporter.url} target="_blank" rel="noreferrer" className="block min-w-[180px] flex-1 max-w-xs">
        {content}
      </a>
    )
  }

  return <div className="min-w-[180px] flex-1 max-w-xs">{content}</div>
}

export function SupportersPanel({ supporters = [], isLoading = false, unavailable = false, t }) {
  if (isLoading) {
    return (
      <SettingsCard>
        <div className="p-4 flex justify-center">
          <div className="skeleton h-8 w-48 rounded" />
        </div>
      </SettingsCard>
    )
  }

  if (unavailable) {
    return (
      <SettingsCard>
        <div className="p-4 text-center">
          <p className="text-sm text-text-muted">{t('settings.supportersUnavailable')}</p>
        </div>
      </SettingsCard>
    )
  }

  if (supporters.length === 0) {
    return (
      <SettingsCard>
        <div className="p-4 text-center">
          <p className="text-sm text-text-muted">{t('settings.noSupportersYet')}</p>
        </div>
      </SettingsCard>
    )
  }

  const summary = summarizeSupporters(supporters)
  const supporterLabel = summary.supporterCount === 1 ? t('settings.supporter') : t('settings.supporterPlural')
  const donationLabel = summary.donationCount === 1n ? t('settings.supporterDonation') : t('settings.supporterDonations')

  return (
    <SettingsCard>
      <div className="p-4">
        <div className="mb-4 pb-4 border-b border-border flex flex-wrap items-center justify-center gap-x-4 gap-y-2 text-xs text-text-secondary">
          <span><strong className="text-text-primary">{summary.supporterCount}</strong> {supporterLabel}</span>
          <span><strong className="text-text-primary">{summary.donationCount.toString()}</strong> {donationLabel}</span>
          {summary.amountTotals.length > 0 && (
            <span>
              <strong className="text-text-primary">
                {summary.amountTotals
                  .map(({ currency, amountCents }) => formatSupporterAmount(amountCents, currency))
                  .join(' + ')}
              </strong>{' '}{t('settings.totalSupport')}
            </span>
          )}
          {summary.hasMixedCurrency && <span>{t('settings.mixedCurrencySupport')}</span>}
        </div>
        <div className="flex flex-wrap gap-3 justify-center">
          {supporters.map((supporter, index) => (
            <SupporterCard key={`${supporter.name}-${supporter.url || index}`} supporter={supporter} t={t} />
          ))}
        </div>
      </div>
    </SettingsCard>
  )
}

export function supporterQueryOptions(queryFn = getSupporters) {
  return {
    queryKey: ['supporters'],
    queryFn,
    enabled: false,
    retry: false,
    staleTime: 0,
    gcTime: Infinity,
    refetchInterval: false,
    refetchIntervalInBackground: false,
    refetchOnMount: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    networkMode: 'always',
  }
}

function SupportersSection({ t }) {
  // Reuse one entry request across React StrictMode's effect replay, but not across real remounts.
  const entryRequestRef = useRef(null)
  const [entryPending, setEntryPending] = useState(true)
  const { data: supporters = [], refetch, isFetching, isError, isRefetchError } = useQuery(supporterQueryOptions())

  useEffect(() => {
    let active = true
    const entryRequest = entryRequestRef.current || refetch()
    entryRequestRef.current = entryRequest
    const finishEntry = () => {
      if (active) setEntryPending(false)
    }
    void entryRequest.then(finishEntry, finishEntry)
    return () => {
      active = false
    }
  }, [refetch])

  return <SupportersPanel supporters={supporters} isLoading={entryPending || isFetching} unavailable={isError || isRefetchError} t={t} />
}


// ─── Main Page ────────────────────────────────────────────────────────────────

export default function Settings() {
  const { openReleaseNotes, available: releaseNotesAvailable } = useReleaseNotes()
  const fileInputRef = useRef(null)
  const [restoring, setRestoring] = useState(false)
  const [showAvatarPicker, setShowAvatarPicker] = useState(false)
  const [editingUsername, setEditingUsername] = useState(false)
  const [usernameInput, setUsernameInput] = useState('')
  const queryClient = useQueryClient()
  const { user, updateCurrentUser, multiUser, modeLocked, authMode, passwordLoginEnabled, oidcEnabled, oidcDisplayName } = useAuth()
  const { settings, updateSettings, t, pricePrimaryField, currency: displayCurrency, exchangeRateReady, usdExchangeRateReady, exchangeRateStale, exchangeRateDate } = useSettings()
  const { data: currencyMetadata, isError: currencyListError } = useQuery({
    queryKey: ['currencies'],
    queryFn: () => api.get('/settings/currencies').then(r => r.data),
    staleTime: 24 * 60 * 60 * 1000,
  })
  const currencyList = currencyMetadata?.currencies || []
  const supportPageUrl = settings.language === 'de'
    ? 'https://pokecollector.romerg.de/de/#support'
    : 'https://pokecollector.romerg.de/#support'
  const confirmDialog = useConfirmDialog()
  const publicProfilesEnabled = settings.public_profiles_enabled === 'true'
  // AUTH_MODE=mixed/oidc-only forces the login screen on, so the toggle is
  // pinned by that variable too. Say which variable is responsible instead of
  // always blaming USER_MODE.
  const modeManagedByAuthMode = authMode !== 'local'
  const modeToggleLocked = modeLocked || modeManagedByAuthMode
  const multiUserModeDescription = modeManagedByAuthMode
    ? t('settings.multiUserModeManaged')
    : modeLocked
      ? t('settings.multiUserModeLocked')
      : t('settings.multiUserModeDesc')
  const { theme, setTheme, themes } = useTheme()
  const [activeTab, setActiveTab] = useState('general')

  const [backupOptions, setBackupOptions] = useState(['full'])
  const [debugModeEnabled, setDebugModeEnabled] = useState(false)
  const [scanDiagnosticsSaving, setScanDiagnosticsSaving] = useState(false)
  const [scanDiagnosticsDeleting, setScanDiagnosticsDeleting] = useState(false)
  const [geminiFallbackSaving, setGeminiFallbackSaving] = useState(false)
  const [cardPhotosDeleting, setCardPhotosDeleting] = useState(false)
  const [sweepPhase, setSweepPhase] = useState('idle')
  const [sweepError, setSweepError] = useState('')
  const [sweepResult, setSweepResult] = useState(null)
  const sweepRunIdRef = useRef(null)

  // Notification settings
  const [priceAlertsEnabled, setPriceAlertsEnabled] = useState(false)
  const [alertThreshold, setAlertThreshold] = useState('10')

  // Changing authentication mode has immediate access consequences, so always warn first.
  const [multiUserModalMode, setMultiUserModalMode] = useState(null)
  const [multiUserSaving, setMultiUserSaving] = useState(false)

  // Account linking uses the current password as a fresh re-authentication
  // step; unlinking is deliberately a separate confirmation before the modal.
  const [oidcDialog, setOidcDialog] = useState(null)
  const [oidcPassword, setOidcPassword] = useState('')

  const applyMultiUserMode = async (val) => {
    try {
      await setAuthMode(val)
      window.location.reload()
      return true
    } catch {
      toast.error(t('common.error'))
      return false
    }
  }

  const confirmMultiUserChange = async () => {
    if (!multiUserModalMode) return
    setMultiUserSaving(true)
    const applied = await applyMultiUserMode(multiUserModalMode === 'enable')
    if (!applied) setMultiUserSaving(false)
  }

  // Load individual settings from backend
  const { data: priceAlertsData } = useQuery({
    queryKey: ['setting', 'price_alerts_enabled'],
    queryFn: () => getSetting('price_alerts_enabled').catch(() => ({ value: 'false' })),
  })

  const { data: alertThresholdData } = useQuery({
    queryKey: ['setting', 'price_alert_threshold'],
    queryFn: () => getSetting('price_alert_threshold').catch(() => ({ value: '10' })),
  })

  const { data: artworkStatus, dataUpdatedAt: artworkStatusUpdatedAt, isLoading: artworkStatusLoading, isError: artworkStatusError } = useQuery({
    queryKey: ['artwork-status'],
    queryFn: getArtworkStatus,
    enabled: user?.role === 'admin',
    // Poll only while a sweep is active (started here or elsewhere).
    refetchInterval: (query) => (query.state.data?.running || sweepPhase === 'running' ? 2500 : false),
  })

  // Only the accepted run's terminal result confirms completion. Global
  // counters and an idle worker can change for unrelated reasons.
  useEffect(() => {
    if (sweepPhase !== 'running' || !sweepRunIdRef.current) return
    const run = artworkStatus?.run
    if (run?.id !== sweepRunIdRef.current) return
    if (['completed', 'partial', 'failed'].includes(run.state)) finishArtworkSweep(artworkStatus)
  }, [artworkStatus, artworkStatusUpdatedAt, sweepPhase])

  useEffect(() => {
    if (sweepPhase !== 'running' || artworkStatus?.run?.id === sweepRunIdRef.current) return
    // A restart loses process-local progress. Explain the uncertainty rather
    // than inventing success, and keep the server's duplicate-run protection.
    const timer = setTimeout(() => {
      setSweepPhase('idle')
      setSweepError(t('settings.artworkStatusUnknown'))
    }, 30000)
    return () => clearTimeout(timer)
  }, [sweepPhase, artworkStatus?.run?.id])

  useEffect(() => {
    if (!artworkStatusError || sweepPhase !== 'running') return
    // A transient status failure can recover on the next poll; give the query a
    // few retries before unlocking the action with an explanation.
    const timeoutId = setTimeout(() => {
      setSweepPhase('idle')
      setSweepError(t('settings.artworkStatusError'))
    }, 15000)
    return () => clearTimeout(timeoutId)
  }, [artworkStatusError, sweepPhase])

  // Public profile
  const [profilePublic, setProfilePublic] = useState(false)
  const [publicShowValues, setPublicShowValues] = useState(false)
  const [wishlistVisibility, setWishlistVisibility] = useState('private')
  const [profileDirty, setProfileDirty] = useState(false)
  const [publicFeatureSaving, setPublicFeatureSaving] = useState(false)

  const { data: profileData } = useQuery({
    queryKey: ['profile'],
    queryFn: () => getProfile(),
  })

  useEffect(() => {
    if (profileData && !profileDirty) {
      setProfilePublic(!!profileData.is_profile_public)
      setPublicShowValues(!!profileData.public_show_values)
      setWishlistVisibility(profileData.wishlist_visibility || 'private')
    }
  }, [profileData, profileDirty])


  const [telegramBotToken, setTelegramBotToken] = useState('')
  const [telegramBotTokenDirty, setTelegramBotTokenDirty] = useState(false)
  const [telegramChatId, setTelegramChatId] = useState('')
  const [telegramChatIdDirty, setTelegramChatIdDirty] = useState(false)


  const { data: telegramBotTokenData } = useQuery({
    queryKey: ['setting', 'telegram_bot_token'],
    queryFn: () => getSetting('telegram_bot_token').catch(() => ({ value: '' })),
  })

  const { data: telegramChatIdData } = useQuery({
    queryKey: ['setting', 'telegram_chat_id'],
    queryFn: () => getSetting('telegram_chat_id').catch(() => ({ value: '' })),
  })

  const { data: telegramStatus } = useQuery({
    queryKey: ['telegram-status'],
    queryFn: () => getTelegramStatus().catch(() => ({ configured: false })),
  })

  // Values supplied by the server environment are not returned by the API, so
  // the inputs stay empty and say where the value comes from. Typing a value
  // marks the field dirty and saving it overrides the environment.
  const telegramBotTokenFromEnvironment = telegramBotTokenData?.source === 'environment'
  const telegramChatIdFromEnvironment = telegramChatIdData?.source === 'environment'
  const [telegramSaving, setTelegramSaving] = useState(false)
  const saveTelegramCredential = async (key, value) => {
    setTelegramSaving(true)
    try {
      await setSetting(key, value)
      if (key === 'telegram_bot_token') {
        setTelegramBotToken(value)
        setTelegramBotTokenDirty(false)
      } else {
        setTelegramChatId(value)
        setTelegramChatIdDirty(false)
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['setting', key] }),
        queryClient.invalidateQueries({ queryKey: ['telegram-status'] }),
      ])
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    } finally {
      setTelegramSaving(false)
    }
  }

  useEffect(() => {
    if (priceAlertsData?.value) setPriceAlertsEnabled(priceAlertsData.value === 'true')
  }, [priceAlertsData])

  useEffect(() => {
    if (alertThresholdData?.value) setAlertThreshold(alertThresholdData.value)
  }, [alertThresholdData])

  useEffect(() => {
    setDebugModeEnabled(settings.debug_mode === 'true')
  }, [settings.debug_mode])


  useEffect(() => {
    if (telegramBotTokenData?.value !== undefined && !telegramBotTokenDirty) setTelegramBotToken(telegramBotTokenData.value)
  }, [telegramBotTokenData])

  useEffect(() => {
    if (telegramChatIdData?.value !== undefined && !telegramChatIdDirty) setTelegramChatId(telegramChatIdData.value)
  }, [telegramChatIdData])

  const avatarMutation = useMutation({
    mutationFn: (avatarId) => changeAvatar(avatarId),
    onSuccess: (updatedUser) => {
      updateCurrentUser(updatedUser)
      localStorage.setItem('lastUserAvatar', updatedUser.avatar_id || '')
      toast.success(t('auth.avatarChanged'))
    },
    onError: (err) => toast.error(err.response?.data?.detail || t('common.error')),
  })

  const profileMutation = useMutation({
    mutationFn: (data) => updateProfile(data),
    onSuccess: (data) => {
      queryClient.setQueryData(['profile'], data)
      queryClient.invalidateQueries({ queryKey: ['leaderboard'] })
      setProfilePublic(!!data.is_profile_public)
      setPublicShowValues(!!data.public_show_values)
      setWishlistVisibility(data.wishlist_visibility || 'private')
      setProfileDirty(false)
      toast.success(t('settings.saved'))
    },
    onError: (err) => toast.error(err.response?.data?.detail || t('settings.saveFailed')),
  })

  const savePublicProfile = () => {
    profileMutation.mutate({
      is_profile_public: profilePublic,
      public_show_values: publicShowValues,
      wishlist_visibility: wishlistVisibility,
    })
  }

  const publicHandle = profileData?.public_handle || ''
  const publicHandleError = profileData?.public_handle_error || ''
  const publicProfileUrl = publicHandle ? `${window.location.origin}/u/${publicHandle}` : ''
  const publicProfileSaveDisabled = profileMutation.isPending || (profilePublic && !publicHandle)

  const handlePublicProfilesToggle = async (enabled) => {
    setPublicFeatureSaving(true)
    try {
      await updateSettings({ public_profiles_enabled: enabled ? 'true' : 'false' })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['profile'] }),
        queryClient.invalidateQueries({ queryKey: ['binders'] }),
        queryClient.invalidateQueries({ queryKey: ['leaderboard'] }),
      ])
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    } finally {
      setPublicFeatureSaving(false)
    }
  }

  const copyPublicProfileUrl = async () => {
    try {
      await navigator.clipboard.writeText(publicProfileUrl)
      toast.success(t('settings.linkCopied'))
    } catch {
      toast.error(t('settings.linkCopyFailed'))
    }
  }

  // Save helper
  const saveSetting = async (key, value) => {
    try {
      await setSetting(key, value)
      queryClient.invalidateQueries({ queryKey: ['setting', key] })
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    }
  }

  const handlePriceAlertsToggle = async (val) => {
    setPriceAlertsEnabled(val)
    await saveSetting('price_alerts_enabled', val ? 'true' : 'false')
  }

  const handleAlertThresholdBlur = async () => {
    await saveSetting('price_alert_threshold', alertThreshold)
  }

  const handleLanguageChange = async (lang) => {
    try {
      await updateSettings({ language: lang })
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    }
  }

  const handleCurrencyChange = async (val) => {
    try {
      await updateSettings({ currency: val })
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    }
  }

  const handlePriceTypeChange = async (val) => {
    try {
      await updateSettings({ price_primary: val })
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    }
  }

  const handleDebugModeToggle = async (enabled) => {
    setDebugModeEnabled(enabled)
    try {
      await setSetting('debug_mode', enabled ? 'true' : 'false')
      queryClient.invalidateQueries({ queryKey: ['setting', 'debug_mode'] })
      toast.success(t('settings.saved'))
    } catch {
      setDebugModeEnabled(!enabled)
      toast.error(t('settings.saveFailed'))
    }
  }

  const handleScanDiagnosticsToggle = async (enabled) => {
    setScanDiagnosticsSaving(true)
    try {
      await updateSettings({ scan_diagnostics_enabled: enabled ? 'true' : 'false' })
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    } finally {
      setScanDiagnosticsSaving(false)
    }
  }

  const handleGeminiFallbackToggle = async (enabled) => {
    setGeminiFallbackSaving(true)
    try {
      await updateSettings({ scanner_gemini_fallback: enabled ? 'true' : 'false' })
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    } finally {
      setGeminiFallbackSaving(false)
    }
  }

  const handlePhotoPreferenceToggle = async (enabled) => {
    try {
      await updateSettings({ prefer_own_card_photos: enabled ? 'true' : 'false' })
      invalidateCollectionPhotoState(queryClient)
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    }
  }

  const handleHoloEffectsToggle = async (enabled) => {
    try {
      await updateSettings({ holo_effects_enabled: enabled ? 'true' : 'false' })
      toast.success(t('settings.saved'))
    } catch {
      toast.error(t('settings.saveFailed'))
    }
  }

  const handleDeleteCardPhotos = async () => {
    const confirmed = await confirmDialog({
      title: t('common.delete'),
      message: t('settings.deleteCardPhotosConfirm'),
      confirmLabel: t('common.delete'),
      destructive: true,
    })
    if (!confirmed) return
    setCardPhotosDeleting(true)
    try {
      await deleteAllCollectionCardPhotos()
      invalidateCollectionPhotoState(queryClient)
      toast.success(t('settings.cardPhotosDeleted'))
    } catch {
      toast.error(t('settings.cardPhotosDeleteFailed'))
    } finally {
      setCardPhotosDeleting(false)
    }
  }

  const handleDeleteScanDiagnostics = async () => {
    const confirmed = await confirmDialog({
      title: t('common.delete'),
      message: t('settings.scanDiagnosticsDeleteConfirm'),
      confirmLabel: t('common.delete'),
      destructive: true,
    })
    if (!confirmed) return
    setScanDiagnosticsDeleting(true)
    try {
      await deleteScanDiagnostics()
      toast.success(t('settings.scanDiagnosticsDeleted'))
    } catch {
      toast.error(t('settings.scanDiagnosticsDeleteFailed'))
    } finally {
      setScanDiagnosticsDeleting(false)
    }
  }

  const finishArtworkSweep = (status) => {
    const run = status.run
    if (run.state === 'failed') {
      setSweepError(t('settings.artworkSweepFailed'))
    } else {
      setSweepResult({ cardsFixed: run.stats?.cards_updated ?? null, imagelessCards: status.imagelessCards ?? null })
      if (run.state === 'partial') setSweepError(t('settings.artworkSweepPartial'))
    }
    setSweepPhase('done')
    sweepRunIdRef.current = null
  }

  const handleArtworkRecheck = async () => {
    setSweepError('')
    setSweepResult(null)
    sweepRunIdRef.current = null
    setSweepPhase('running')
    try {
      const data = await startArtworkRecheck()
      if (!data?.started) {
        setSweepPhase('idle')
        setSweepError(data?.reason || t('settings.artworkRecheckBusy'))
        return
      }
      sweepRunIdRef.current = data.runId
      queryClient.invalidateQueries({ queryKey: ['artwork-status'] })
    } catch (err) {
      setSweepPhase('idle')
      setSweepError(err.response?.data?.detail || t('settings.artworkRecheckFailed'))
    }
  }

  const handleDownloadDebugLog = async () => {
    try {
      await downloadDebugLog()
    } catch {
      toast.error(t('settings.debugLogDownloadFailed'))
    }
  }

  const handleRestoreUpload = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    if (!file.name.endsWith('.sql')) {
      toast.error(t('settings.selectSql'))
      return
    }
    const confirmed = await confirmDialog({
      title: t('common.restore'),
      message: t('settings.restoreConfirm'),
      confirmLabel: t('common.restore'),
      destructive: true,
    })
    if (!confirmed) {
      e.target.value = ''
      return
    }

    setRestoring(true)
    try {
      await restoreBackup(file)
      toast.success(t('settings.restoreSuccess'))
      queryClient.invalidateQueries()
    } catch (err) {
      toast.error(t('settings.errorPrefix') + (err.response?.data?.detail || err.message))
    } finally {
      setRestoring(false)
    }
  }

  const currentLang = settings.language || 'en'
  const currentAppLang = currentLang === 'zh' ? 'zh-cn' : currentLang
  const currentCurrency = settings.currency || 'EUR'
  const currentPriceType = settings.price_primary || 'trend'
  const currencyOptions = currencyOptionsFor(currencyList, currentCurrency)
  const currencyDescription = currencyListError
    ? t('settings.currencyListUnavailable')
    : ((!exchangeRateReady || !usdExchangeRateReady)
      ? t('settings.currencyRateUnavailable')
      : (exchangeRateStale
        ? `${t('settings.currencyRateCached')} ${exchangeRateDate || ''}`.trim()
        : t('settings.currencyDesc')))
  const exportParams = { price_field: pricePrimaryField, currency: displayCurrency }
  const handleCsvExport = async () => {
    try {
      await exportCSV(exportParams)
    } catch (error) {
      toast.error(error.response?.data?.detail || t('common.error'))
    }
  }
  const scanDiagnosticsEnabled = settings.scan_diagnostics_enabled === 'true'
  const scanDiagnosticsAvailable = settings.scan_diagnostics_available === 'true'
  const scanDiagnosticsDeletionAvailable = settings.scan_diagnostics_deletion_available === 'true'
  const geminiFallbackEnabled = settings.scanner_gemini_fallback === 'true'
  const preferOwnCardPhotos = settings.prefer_own_card_photos === 'true'
  const holoEffectsEnabled = settings.holo_effects_enabled === 'true'

  const usernameMutation = useMutation({
    mutationFn: (username) => changeUsername(username),
    onSuccess: (updatedUser) => {
      updateCurrentUser(updatedUser)
      queryClient.invalidateQueries({ queryKey: ['profile'] })
      queryClient.invalidateQueries({ queryKey: ['leaderboard'] })
      setEditingUsername(false)
      toast.success(t('common.saved'))
    },
    onError: (error) => toast.error(error.response?.data?.detail || t('common.error')),
  })

  // Linking is only offered when the deployment has OIDC. The identity endpoint
  // may not exist in an older running backend, so a failed lookup keeps the
  // section explanatory instead of breaking the whole settings page.
  const oidcIdentityQuery = useQuery({
    queryKey: ['oidc-identity'],
    queryFn: getOidcIdentity,
    enabled: oidcEnabled,
    retry: false,
    staleTime: 30_000,
  })
  const oidcIdentity = parseOidcIdentity(oidcIdentityQuery.data)
  const oidcProviderName = oidcDisplayName || t('auth.ssoDefaultName')
  const oidcIdentityUnavailable = oidcIdentityQuery.isError
    || (!oidcIdentityQuery.isLoading && !oidcIdentity)
  const oidcIdentityLoading = oidcIdentityQuery.isLoading && !oidcIdentity

  const oidcLinkMutation = useMutation({
    mutationFn: linkOidcIdentity,
    onSuccess: (payload) => {
      const authorizationUrl = safeAuthorizationUrl(payload)
      if (!authorizationUrl) {
        toast.error(t('settings.oidc.linkFailed'))
        return
      }
      setOidcDialog(null)
      setOidcPassword('')
      window.location.assign(authorizationUrl)
    },
    onError: (error) => toast.error(
      error?.response?.status === 401
        ? t('settings.oidc.incorrectPassword')
        : t('settings.oidc.linkFailed')
    ),
  })

  const oidcUnlinkMutation = useMutation({
    mutationFn: unlinkOidcIdentity,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['oidc-identity'] })
      setOidcDialog(null)
      setOidcPassword('')
      toast.success(t('settings.oidc.unlinked'))
    },
    onError: (error) => toast.error(
      error?.response?.status === 401
        ? t('settings.oidc.incorrectPassword')
        : t('settings.oidc.unlinkFailed')
    ),
  })

  const oidcPending = oidcLinkMutation.isPending || oidcUnlinkMutation.isPending
  const oidcDialogError = oidcDialog === 'link' ? oidcLinkMutation.isError : oidcUnlinkMutation.isError

  const openOidcDialog = (kind) => {
    oidcLinkMutation.reset()
    oidcUnlinkMutation.reset()
    setOidcPassword('')
    setOidcDialog(kind)
  }

  const startOidcUnlink = async () => {
    const confirmed = await confirmDialog({
      title: t('settings.oidc.unlinkTitle'),
      message: t('settings.oidc.unlinkConfirm'),
      confirmLabel: t('settings.oidc.unlink'),
      cancelLabel: t('common.cancel'),
      destructive: true,
    })
    if (confirmed) openOidcDialog('unlink')
  }

  const submitOidcPassword = (event) => {
    event.preventDefault()
    if (!oidcPassword || oidcPending) return
    if (oidcDialog === 'link') {
      oidcLinkMutation.mutate(oidcPassword)
    } else {
      oidcUnlinkMutation.mutate(oidcPassword)
    }
  }

  const closeOidcDialog = () => {
    if (oidcPending) return
    setOidcDialog(null)
    setOidcPassword('')
  }

  const handleAvatarSelect = (avatarId) => {
    avatarMutation.mutate(avatarId)
  }

  const lastArtworkSweepText = artworkStatus?.lastSweepAt
    ? formatDistanceToNow(new Date(artworkStatus.lastSweepAt), { addSuffix: true })
    : t('settings.artworkNeverChecked')
  const lastArtworkSweepTitle = artworkStatus?.lastSweepAt
    ? new Date(artworkStatus.lastSweepAt).toLocaleString()
    : undefined
  const artworkBusy = sweepPhase === 'running' || Boolean(artworkStatus?.running)

  return (
    <div className="space-y-6 py-6">
      <div className="px-1">
        <h1 className="text-2xl font-black text-text-primary tracking-tight">{t('settings.title')}</h1>
        <p className="text-sm text-text-muted mt-1">{t('settings.appConfig')}</p>
      </div>
      <div className="flex border-b border-border overflow-x-auto scrollbar-none -mx-4 px-4" style={{WebkitOverflowScrolling:"touch"}}>
        {[
          { key: 'general', label: t('settings.tabs.general') },
          ...(user?.role === 'admin' ? [{ key: 'sync', label: t('settings.sectionData') }] : []),
          { key: 'notifications', label: t('settings.tabs.notifications') },
          { key: 'community', label: t('settings.tabs.community') },
          ...(user?.role === 'admin' && multiUser ? [{ key: 'users', label: t('settings.tabs.users') }] : []),
        ].map((tab) => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`px-3 py-2 text-xs sm:text-sm font-semibold whitespace-nowrap transition-colors border-b-2 flex-shrink-0 ${
              activeTab === tab.key ? 'border-brand-red text-brand-red' : 'border-transparent text-text-muted hover:text-text-primary'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === 'general' && (
        <>
          {/* ── 1. TRAINER ── */}
          <section className="space-y-1">
            <SectionHeader title={t('settings.sectionTrainer')} />
            <SettingsCard>
              <SettingsRow
                label={t('auth.chooseAvatar')}
                description={user?.username || 'Trainer'}
              >
                <button
                  type="button"
                  onClick={() => setShowAvatarPicker(true)}
                  className="flex items-center gap-3 rounded-2xl border border-border bg-bg-primary px-3 py-2 transition-colors hover:border-brand-red/50"
                >
                  <div className="flex h-16 w-16 items-center justify-center rounded-full border border-border bg-bg-card">
                    {user?.avatar_id ? (
                      <img
                        src={`https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/versions/generation-v/black-white/animated/${user.avatar_id}.gif`}
                        alt={`${user.username} avatar`}
                        className="h-12 w-12 pixelated"
                      />
                    ) : (
                      <User size={24} className="text-text-muted" />
                    )}
                  </div>
                  <span className="text-xs font-semibold text-text-primary">
                    {avatarMutation.isPending ? t('common.loading') : t('common.edit')}
                  </span>
                </button>
              </SettingsRow>
              <SettingsRow label={t('settings.username')} description={t('settings.usernameDesc')} last>
                {editingUsername ? (
                  <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); usernameInput.trim() && usernameMutation.mutate(usernameInput.trim()) }}>
                    <input
                      type="text"
                      value={usernameInput}
                      onChange={(e) => setUsernameInput(e.target.value)}
                      className="w-32 rounded-lg border border-border bg-bg-primary px-2 py-1.5 text-xs text-text-primary outline-hidden focus:border-brand-red"
                      style={{ WebkitTextFillColor: "var(--color-text-primary)", WebkitBoxShadow: "0 0 0px 1000px var(--color-bg) inset" }}
                      autoFocus
                      maxLength={32}
                    />
                    <button type="submit" disabled={usernameMutation.isPending} className="rounded-lg bg-brand-red px-2 py-1.5 text-xs font-semibold text-white">
                      {usernameMutation.isPending ? '...' : '✓'}
                    </button>
                    <button type="button" onClick={() => setEditingUsername(false)} className="rounded-lg border border-border px-2 py-1.5 text-xs text-text-muted">
                      ✕
                    </button>
                  </form>
                ) : (
                  <button
                    onClick={() => { setUsernameInput(user?.username || ''); setEditingUsername(true) }}
                    className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-semibold text-text-primary transition-colors hover:border-brand-red/50"
                  >
                    <Pencil size={12} />
                    {user?.username || 'Trainer'}
                  </button>
                )}
              </SettingsRow>

            </SettingsCard>
          </section>

          {/* ── SINGLE SIGN-ON ── */}
          {oidcEnabled && (
            <section className="space-y-1">
              <SectionHeader title={t('settings.sectionSignIn')} />
              <SettingsCard>
                <SettingsRow
                  label={t('settings.oidc.providerLabel')}
                  description={`${oidcProviderName} · ${t('settings.oidc.providerDesc')}`}
                  last={oidcIdentityLoading || oidcIdentityUnavailable || !oidcIdentity}
                >
                  {oidcIdentityLoading ? (
                    <span role="status" aria-live="polite" className="text-xs text-text-muted">
                      {t('settings.oidc.checking')}
                    </span>
                  ) : oidcIdentityUnavailable ? (
                    <div className="flex flex-col items-start gap-2 sm:items-end">
                      <span className="text-xs text-text-muted">{t('settings.oidc.unavailable')}</span>
                      <button
                        type="button"
                        className="btn-ghost-sm"
                        onClick={() => oidcIdentityQuery.refetch()}
                        disabled={oidcIdentityQuery.isFetching}
                      >
                        <RefreshCw size={13} className={oidcIdentityQuery.isFetching ? 'animate-spin' : ''} aria-hidden="true" />
                        {t('settings.oidc.retry')}
                      </button>
                    </div>
                  ) : (
                    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${
                      oidcIdentity.linked ? 'bg-green/10 text-green' : 'bg-white/5 text-text-muted'
                    }`}>
                      {oidcIdentity.linked
                        ? <ShieldCheck size={13} aria-hidden="true" />
                        : <Unlink size={13} aria-hidden="true" />}
                      {oidcIdentity.linked ? t('settings.oidc.linked') : t('settings.oidc.notLinked')}
                    </span>
                  )}
                </SettingsRow>

                {oidcIdentity && !oidcIdentityUnavailable && (
                  oidcIdentity.linked ? (
                    <SettingsRow
                      label={t('settings.oidc.unlinkLabel')}
                      description={
                        !passwordLoginEnabled
                          ? t('settings.oidc.unlinkOidcOnly')
                          : !oidcIdentity.unlinkPermitted
                            ? t('settings.oidc.unlinkNotPermitted')
                            : t('settings.oidc.unlinkDesc')
                      }
                      last
                    >
                      <button
                        type="button"
                        className="btn-ghost-sm border-brand-red/30 text-brand-red hover:bg-brand-red/10"
                        disabled={!passwordLoginEnabled || !oidcIdentity.unlinkPermitted}
                        onClick={startOidcUnlink}
                      >
                        <Unlink size={13} aria-hidden="true" />
                        {t('settings.oidc.unlink')}
                      </button>
                    </SettingsRow>
                  ) : (
                    <SettingsRow
                      label={t('settings.oidc.linkLabel')}
                      description={passwordLoginEnabled
                        ? t('settings.oidc.linkDesc')
                        : t('settings.oidc.linkNeedsPassword')}
                      last
                    >
                      <button
                        type="button"
                        className="btn-ghost-sm"
                        disabled={!passwordLoginEnabled}
                        onClick={() => openOidcDialog('link')}
                      >
                        <Link2 size={13} aria-hidden="true" />
                        {t('settings.oidc.link')}
                      </button>
                    </SettingsRow>
                  )
                )}
              </SettingsCard>
            </section>
          )}

          {/* ── PUBLIC PROFILE ── */}
          {(user?.role === 'admin' || publicProfilesEnabled) && <section className="space-y-1">
            <SectionHeader title={t('settings.sectionPublicProfile')} />
            <SettingsCard>
              {user?.role === 'admin' && (
                <SettingsRow
                  label={t('settings.publicProfilesGlobal')}
                  description={publicProfilesEnabled
                    ? t('settings.publicProfilesGlobalEnabledDesc')
                    : t('settings.publicProfilesGlobalDisabledDesc')}
                  last={!publicProfilesEnabled}
                >
                  <Toggle
                    value={publicProfilesEnabled}
                    onChange={handlePublicProfilesToggle}
                    label={t('settings.publicProfilesGlobal')}
                    disabled={publicFeatureSaving}
                  />
                </SettingsRow>
              )}
              {publicProfilesEnabled && <SettingsRow label={t('settings.publicTrainerName')} description={t('settings.publicTrainerNameDesc')}>
                <div className="flex w-full flex-col items-end gap-1 sm:w-64">
                  <span className="w-full truncate rounded-lg border border-border bg-bg-primary px-3 py-2 text-xs font-semibold text-text-primary">
                    {profileData?.trainer_name || user?.username || t('settings.username')}
                  </span>
                  {publicProfileUrl && (
                    <span className="w-full truncate text-right font-mono text-[10px] text-text-muted">
                      {publicProfileUrl}
                    </span>
                  )}
                  {publicHandleError && (
                    <span className="w-full text-right text-[11px] font-semibold text-brand-red">
                      {publicHandleError}
                    </span>
                  )}
                </div>
              </SettingsRow>}
              {publicProfilesEnabled && <SettingsRow label={t('settings.publicProfileToggle')} description={t('settings.publicProfileToggleDesc')}>
                <Toggle
                  value={profilePublic}
                  onChange={(val) => { setProfilePublic(val); setProfileDirty(true) }}
                  label={t('settings.publicProfileToggle')}
                />
              </SettingsRow>}
              {publicProfilesEnabled && <SettingsRow label={t('settings.wishlistVisibility')} description={t('settings.wishlistVisibilityDesc')}>
                <SelectControl
                  value={wishlistVisibility}
                  options={[
                    { value: 'private', label: t('settings.wishlistVisibilityPrivate') },
                    { value: 'trade_matches', label: t('settings.wishlistVisibilityMatches') },
                    { value: 'public', label: t('settings.wishlistVisibilityPublic') },
                  ]}
                  onChange={(value) => { setWishlistVisibility(value); setProfileDirty(true) }}
                />
              </SettingsRow>}
              {publicProfilesEnabled && <SettingsRow label={t('settings.publicShowValues')} description={t('settings.publicShowValuesDesc')} last={!(profilePublic && publicHandle)}>
                <Toggle
                  value={publicShowValues}
                  onChange={(val) => { setPublicShowValues(val); setProfileDirty(true) }}
                  label={t('settings.publicShowValues')}
                />
              </SettingsRow>}
              {publicProfilesEnabled && profilePublic && publicHandle && (
                <SettingsRow label={t('settings.publicProfileLink')} description={publicProfileUrl} last>
                  <button
                    type="button"
                    onClick={copyPublicProfileUrl}
                    className="flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg transition-opacity flex-shrink-0"
                    style={{ background: 'rgba(255,255,255,0.07)', color: '#90a4ae', border: '1px solid rgba(255,255,255,0.1)' }}
                  >
                    <Copy size={13} /> {t('common.copy')}
                  </button>
                </SettingsRow>
              )}
            </SettingsCard>
            {publicProfilesEnabled && <div className="flex justify-end px-1">
              <button
                onClick={savePublicProfile}
                disabled={publicProfileSaveDisabled}
                className="btn-primary-sm"
              >
                {profileMutation.isPending ? t('common.saving') : t('common.save')}
              </button>
            </div>}
          </section>}

          {/* ── 2. THEME ── */}
          <section className="space-y-1">
            <SectionHeader title={t('settings.sectionTheme')} />
            <SettingsCard>
              <div className="px-4 py-3.5">
                <p className="text-sm font-semibold text-text-primary mb-3">{t('settings.theme')}</p>
                <div className="grid grid-cols-3 sm:grid-cols-5 gap-2">
                  {themes.map((th) => (
                    <button
                      key={th.id}
                      onClick={() => setTheme(th.id)}
                      className={`flex flex-col items-center gap-1.5 rounded-xl p-3 transition-all ${
                        theme === th.id
                          ? 'ring-2 ring-offset-1 ring-offset-transparent'
                          : 'hover:bg-bg-elevated'
                      }`}
                      style={{
                        background: theme === th.id ? `${th.color}15` : 'rgba(255,255,255,0.03)',
                        border: `1px solid ${theme === th.id ? `${th.color}50` : 'rgba(255,255,255,0.05)'}`,
                        ...(theme === th.id ? { ringColor: th.color } : {}),
                      }}
                    >
                      <span className="text-xl">{th.emoji}</span>
                      <span className="text-[10px] font-semibold text-text-secondary">{th.label}</span>
                    </button>
                  ))}
                </div>
              </div>
            </SettingsCard>
          </section>

          {user?.role === 'admin' && (
            <section className="space-y-1">
              <SectionHeader title={t('settings.sectionMultiUser')} />
              <SettingsCard>
                <SettingsRow
                  label={t('settings.multiUserMode')}
                  description={multiUserModeDescription}
                  last
                >
                  <Toggle
                    value={multiUser}
                    disabled={modeToggleLocked}
                    label={t('settings.multiUserMode')}
                    onChange={(val) => {
                      if (modeToggleLocked) return
                      setMultiUserModalMode(val ? 'enable' : 'disable')
                    }}
                  />
                </SettingsRow>
              </SettingsCard>

              <Modal
                isOpen={Boolean(multiUserModalMode)}
                onClose={() => {
                  if (!multiUserSaving) setMultiUserModalMode(null)
                }}
                title={t(multiUserModalMode === 'disable'
                  ? 'settings.multiUserDisableTitle'
                  : 'settings.multiUserEnableTitle')}
                size="sm"
                mobileSheet={false}
              >
                <div className="space-y-4 p-4">
                  <p className="text-sm text-text-primary">
                    {multiUserModalMode === 'disable'
                      ? t('settings.multiUserDisableWarning')
                      : t('settings.multiUserEnableWarning').replace('{username}', user?.username ?? 'admin')}
                  </p>
                  <p className="text-xs text-text-muted">
                    {t(multiUserModalMode === 'disable'
                      ? 'settings.multiUserDisablePreserved'
                      : 'settings.multiUserEnableResetHint')}
                  </p>
                  <div className="flex gap-3 pt-2">
                    <button
                      type="button"
                      onClick={() => setMultiUserModalMode(null)}
                      disabled={multiUserSaving}
                      className="btn-ghost flex-1"
                    >
                      {t('common.cancel')}
                    </button>
                    <button
                      type="button"
                      onClick={confirmMultiUserChange}
                      disabled={multiUserSaving}
                      className="btn-primary flex-1 whitespace-normal"
                    >
                      {multiUserSaving
                        ? t('common.saving')
                        : t(multiUserModalMode === 'disable'
                          ? 'settings.multiUserDisableConfirm'
                          : 'settings.multiUserEnableConfirm')}
                    </button>
                  </div>
                </div>
              </Modal>
            </section>
          )}

          {/* ── 3. DARSTELLUNG ── */}
          <section className="space-y-1">
            <SectionHeader title={t('settings.sectionAppearance')} />
            <SettingsCard>
              <SettingsRow label={t('settings.language')} description={t('settings.languageDesc')}>
                <SelectControl
                  value={currentAppLang}
                  options={APP_LANGUAGES}
                  onChange={handleLanguageChange}
                />
              </SettingsRow>
              <SettingsRow label={t('settings.currency')} description={currencyDescription}>
                <SelectControl
                  value={currentCurrency}
                  options={currencyOptions}
                  onChange={handleCurrencyChange}
                  disabled={!currencyList.length}
                />
              </SettingsRow>
              <SettingsRow label={t('settings.priceType')} description={t('settings.priceTypeDesc')}>
                <SelectControl
                  value={currentPriceType}
                  options={[
                    { value: 'trend', label: t('settings.priceTrend') },
                    { value: 'avg', label: t('settings.priceAvg') },
                    { value: 'avg1', label: t('settings.priceAvg1') },
                    { value: 'avg7', label: t('settings.priceAvg7') },
                    { value: 'avg30', label: t('settings.priceAvg30') },
                    { value: 'low', label: t('settings.priceLow') },
                  ]}
                  onChange={handlePriceTypeChange}
                />
              </SettingsRow>
              <SettingsRow
                label={t('settings.preferOwnCardPhotos')}
                description={t('settings.preferOwnCardPhotosDesc')}
              >
                <Toggle
                  value={preferOwnCardPhotos}
                  label={t('settings.preferOwnCardPhotos')}
                  onChange={handlePhotoPreferenceToggle}
                />
              </SettingsRow>
              <SettingsRow
                label={t('settings.holoEffects')}
                description={t('settings.holoEffectsDesc')}
              >
                <Toggle
                  value={holoEffectsEnabled}
                  label={t('settings.holoEffects')}
                  onChange={handleHoloEffectsToggle}
                />
              </SettingsRow>
              <SettingsRow
                label={t('settings.deleteCardPhotos')}
                description={t('settings.deleteCardPhotosDesc')}
                last
              >
                <button
                  type="button"
                  onClick={handleDeleteCardPhotos}
                  disabled={cardPhotosDeleting}
                  className="btn-ghost flex items-center gap-1.5 px-2.5 py-1.5 text-xs text-brand-red disabled:opacity-50"
                >
                  <Trash2 size={13} />
                  {cardPhotosDeleting ? t('common.deleting') : t('common.delete')}
                </button>
              </SettingsRow>
            </SettingsCard>
          </section>

          {/* ── 6. KI / KARTEN-SCANNER ── */}
          <section className="space-y-1">
            <SectionHeader title={t('settings.sectionAI')} />
            <ScannerSettingsCard t={t} />
            <SettingsCard>
              <SettingsRow
                label={t('settings.geminiFallback')}
                description={t('settings.geminiFallbackDesc')}
              >
                <Toggle
                  value={geminiFallbackEnabled}
                  label={t('settings.geminiFallback')}
                  onChange={handleGeminiFallbackToggle}
                  disabled={geminiFallbackSaving}
                />
              </SettingsRow>
              <SettingsRow
                label={t('settings.scanDiagnostics')}
                description={scanDiagnosticsAvailable
                  ? t('settings.scanDiagnosticsDesc')
                  : t('settings.scanDiagnosticsUnavailable')}
                last
              >
                <div className="flex items-center gap-2">
                  <Toggle
                    value={scanDiagnosticsEnabled}
                    label={t('settings.scanDiagnostics')}
                    onChange={handleScanDiagnosticsToggle}
                    disabled={!scanDiagnosticsAvailable || scanDiagnosticsSaving}
                  />
                  <button
                    type="button"
                    onClick={handleDeleteScanDiagnostics}
                    disabled={!scanDiagnosticsDeletionAvailable || scanDiagnosticsDeleting}
                    className="btn-ghost flex items-center gap-1.5 px-2.5 py-1.5 text-xs text-brand-red disabled:opacity-50"
                  >
                    <Trash2 size={13} />
                    {scanDiagnosticsDeleting
                      ? t('settings.scanDiagnosticsDeleting')
                      : t('settings.scanDiagnosticsDelete')}
                  </button>
                </div>
              </SettingsRow>
            </SettingsCard>
          </section>

          <section className="space-y-1">
            <SectionHeader title={t('settings.sectionWhatTrack')} />
            <WhatTrackSettingsCard t={t} />
          </section>

          {/* ── 7. EBAY API ── */}
          

          {/* ── 8. ÜBER DIE APP ── */}
          <section className="space-y-1">
            <SectionHeader title={t('settings.sectionAbout')} />
            <SettingsCard>
              <SettingsRow label={t('settings.app')} description="Pokemon TCG Collection">
                <button type="button" onClick={openReleaseNotes} disabled={!releaseNotesAvailable}
                  title={t('releaseNotes.historyTitle')}
                  className="text-xs font-semibold text-brand-red hover:opacity-80 transition-opacity disabled:cursor-default focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-red">
                  v{__APP_VERSION__}
                </button>
              </SettingsRow>
              <SettingsRow label={t('settings.dataSource')} description={t('settings.dataSourceDesc')}>
                <a
                  href="https://tcgdex.dev"
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs font-semibold text-brand-red hover:opacity-80 transition-opacity"
                >
                  TCGdex ↗
                </a>
              </SettingsRow>
              <SettingsRow label={t('settings.sourceCode')} description={t('settings.sourceCodeDesc')}>
                <a
                  href="https://github.com/Git-Romer/pokecollector"
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs font-semibold text-brand-red hover:opacity-80 transition-opacity"
                >
                  GitHub ↗
                </a>
              </SettingsRow>
              <SettingsRow label={t('settings.creatorWebsite')} description={t('settings.creatorWebsiteDesc')}>
                <a
                  href="https://romerg.de/"
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs font-semibold text-brand-red hover:opacity-80 transition-opacity"
                >
                  romerg.de ↗
                </a>
              </SettingsRow>
              <SettingsRow label={t('settings.contact')} description={t('settings.contactDesc')} last>
                <a
                  href="mailto:info@romerg.de"
                  className="text-xs font-semibold text-brand-red hover:opacity-80 transition-opacity"
                >
                  info@romerg.de
                </a>
              </SettingsRow>
            </SettingsCard>
            <div className="text-center mt-4 mb-2">
              <p className="text-[11px] text-text-muted">
                {t('settings.madeWith')} <a href="https://romerg.de/" target="_blank" rel="noreferrer" className="text-brand-red hover:opacity-80 transition-opacity font-semibold">Gilles Romer</a>
              </p>
            </div>
          </section>
        </>
      )}

      {activeTab === 'sync' && (
        <>
          {/* ── CARD ARTWORK ── */}
          <section className="space-y-1">
            <SectionHeader title={t('settings.sectionArtwork')} />
            <SettingsCard>
              <div className="px-4 py-3.5" style={{ borderBottom: '1px solid rgba(255,255,255,0.05)' }}>
                {artworkStatusError ? (
                  <p className="text-xs" style={{ color: '#ef4444' }}>{t('settings.artworkStatusError')}</p>
                ) : (
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                    <div
                      className="rounded-xl px-3 py-2.5"
                      style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.05)' }}
                    >
                      <p className="text-[10px] font-black uppercase tracking-[0.14em] text-text-muted">
                        {t('settings.artworkCardsMissing')}
                      </p>
                      <p className="text-xl font-black text-text-primary mt-1 tabular-nums">
                        {artworkStatusLoading ? '—' : (artworkStatus?.imagelessCards ?? '—')}
                      </p>
                      <p className="text-[11px] text-text-muted mt-0.5">
                        {artworkStatus?.imagelessSets != null
                          ? `${artworkStatus.imagelessSets} ${t('settings.artworkSetsAffected')}`
                          : '\u00a0'}
                      </p>
                    </div>
                    <div
                      className="rounded-xl px-3 py-2.5"
                      style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.05)' }}
                    >
                      <p className="text-[10px] font-black uppercase tracking-[0.14em] text-text-muted">
                        {t('settings.artworkSetsPending')}
                      </p>
                      <p className="text-xl font-black text-text-primary mt-1 tabular-nums">
                        {artworkStatusLoading ? '—' : (artworkStatus?.pendingSets ?? '—')}
                      </p>
                      <p className="text-[11px] text-text-muted mt-0.5">
                        {artworkStatus?.dueSets != null
                          ? `${artworkStatus.dueSets} ${t('settings.artworkSetsDue')}`
                          : '\u00a0'}
                      </p>
                    </div>
                    <div
                      className="col-span-2 sm:col-span-1 rounded-xl px-3 py-2.5"
                      style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.05)' }}
                    >
                      <p className="text-[10px] font-black uppercase tracking-[0.14em] text-text-muted">
                        {t('settings.artworkLastCheck')}
                      </p>
                      <p className="text-base font-bold text-text-primary mt-1.5" title={lastArtworkSweepTitle}>
                        {artworkStatusLoading ? '—' : lastArtworkSweepText}
                      </p>
                    </div>
                  </div>
                )}
                <p className="text-[11px] text-text-muted mt-3 leading-relaxed">
                  {t('settings.artworkWhyMissing')}
                </p>
              </div>

              <SettingsRow label={t('settings.artworkRefresh')} description={t('settings.artworkRefreshDesc')} last>
                <button
                  onClick={handleArtworkRecheck}
                  disabled={artworkBusy}
                  aria-busy={artworkBusy}
                  className="flex items-center justify-center gap-1.5 w-full sm:w-auto text-xs font-semibold px-3 py-1.5 rounded-lg transition-opacity disabled:opacity-50 disabled:cursor-not-allowed"
                  style={{ background: 'rgba(227,0,11,0.15)', color: '#e3000b', border: '1px solid rgba(227,0,11,0.3)' }}
                >
                  <RefreshCw size={13} className={artworkBusy ? 'animate-spin' : ''} />
                  {artworkBusy ? t('settings.artworkRefreshBusy') : t('settings.artworkRefresh')}
                </button>
              </SettingsRow>

              {(artworkBusy || sweepError || sweepResult) && (
                <div className="-mt-1 px-4 pb-3.5 text-[11px] leading-relaxed" aria-live="polite">
                  {sweepError && <p style={{ color: '#ef4444' }}>{sweepError}</p>}
                  {artworkBusy && (
                    <p className="flex items-center gap-1.5 text-text-muted">
                      <RefreshCw size={11} className="animate-spin" />
                      {t('settings.artworkSweepRunning')}
                    </p>
                  )}
                  {!artworkBusy && sweepResult && (
                    <p className="text-text-muted">
                      {sweepResult.cardsFixed == null
                        ? t('settings.artworkSweepFinished')
                        : sweepResult.cardsFixed > 0
                          ? `${sweepResult.cardsFixed} ${sweepResult.cardsFixed === 1 ? t('settings.artworkCardSingular') : t('settings.artworkCardPlural')} ${t('settings.artworkSweepGained')}.`
                          : t('settings.artworkSweepNoNew')}
                      {sweepResult.imagelessCards != null && (
                        <> {`${sweepResult.imagelessCards} ${sweepResult.imagelessCards === 1 ? t('settings.artworkCardSingular') : t('settings.artworkCardPlural')} ${t('settings.artworkStillMissing')}`}</>
                      )}
                    </p>
                  )}
                </div>
              )}
            </SettingsCard>
          </section>

          {/* ── 5. DATEN ── */}
          <section className="space-y-1">
            <SectionHeader title={t('settings.sectionData')} />
            <SettingsCard>
              {user?.role === 'admin' && (
                <SettingsRow label={t('settings.debugMode')} description={t('settings.debugModeDesc')}>
                  <div className="flex items-center gap-2 justify-end">
                    <button
                      onClick={handleDownloadDebugLog}
                      className="flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg transition-opacity"
                      style={{ background: 'rgba(255,255,255,0.07)', color: '#90a4ae', border: '1px solid rgba(255,255,255,0.1)' }}
                    >
                      <Download size={13} /> {t('settings.debugLogDownload')}
                    </button>
                    <Toggle value={debugModeEnabled} onChange={handleDebugModeToggle} label={t('settings.debugMode')} />
                  </div>
                </SettingsRow>
              )}
              <SettingsRow label={t('settings.clearImageCache')} description={t('settings.clearImageCacheDesc')}>
                <button
                  onClick={async () => {
                    const confirmed = await confirmDialog({
                      title: t('settings.clearImageCache'),
                      message: t('settings.clearImageCacheConfirm'),
                      confirmLabel: t('settings.clearImageCache'),
                      destructive: true,
                    })
                    if (!confirmed) return
                    try {
                      await api.post('/backup/clear-image-cache')
                      toast.success(t('settings.clearImageCacheSuccess'))
                    } catch {
                      toast.error(t('settings.clearImageCacheFailed'))
                    }
                  }}
                  className="flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg transition-opacity"
                  style={{ background: 'rgba(239,68,68,0.12)', color: '#ef4444', border: '1px solid rgba(239,68,68,0.25)' }}
                >
                  🗑️ {t('settings.clearImageCache')}
                </button>
              </SettingsRow>
              <SettingsRow label={t('settings.csvExport')} description={t('settings.csvExportDesc')}>
                <button
                  onClick={handleCsvExport}
                  className="flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg transition-opacity"
                  style={{ background: 'rgba(255,255,255,0.07)', color: '#90a4ae', border: '1px solid rgba(255,255,255,0.1)' }}
                >
                  <Download size={13} /> {t('settings.exportButton')}
                </button>
              </SettingsRow>
              <SettingsRow label={t('settings.backupDownload')} description={t('settings.backupDownloadDesc')}>
                <div className="flex flex-col gap-2 items-end">
                  <div className="flex flex-wrap gap-1.5 justify-end">
                    {[
                      { key: 'full', label: t('settings.backupFull') },
                      { key: 'collection', label: t('settings.backupCollection') },
                      { key: 'users', label: t('settings.backupUsers') },
                      { key: 'cards', label: t('settings.backupCards') },
                      { key: 'products', label: t('settings.backupProducts') },
                      { key: 'images', label: t('settings.backupImages') },
                    ].map(opt => {
                      const active = backupOptions.includes(opt.key)
                      return (
                        <button
                          key={opt.key}
                          onClick={() => {
                            if (opt.key === 'full') {
                              setBackupOptions(active ? [] : ['full'])
                            } else {
                              setBackupOptions(prev => {
                                const next = prev.filter(k => k !== 'full')
                                return active ? next.filter(k => k !== opt.key) : [...next, opt.key]
                              })
                            }
                          }}
                          className="text-[11px] font-semibold px-2.5 py-1 rounded-full transition-all"
                          style={active
                            ? { background: 'rgba(239,21,21,0.2)', color: '#EF1515', border: '1px solid rgba(239,21,21,0.4)' }
                            : { background: 'rgba(255,255,255,0.05)', color: '#606078', border: '1px solid rgba(255,255,255,0.08)' }
                          }
                        >
                          {opt.label}
                        </button>
                      )
                    })}
                  </div>
                  <button
                    onClick={() => downloadBackup(backupOptions.join(',') || 'full')}
                    disabled={backupOptions.length === 0}
                    className="flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg transition-opacity disabled:opacity-50"
                    style={{ background: 'rgba(255,255,255,0.07)', color: '#90a4ae', border: '1px solid rgba(255,255,255,0.1)' }}
                  >
                    <Download size={13} /> {t('settings.backupButton')}
                  </button>
                </div>
              </SettingsRow>
              <SettingsRow label={t('settings.backupImport')} description={t('settings.backupImportDesc')} last>
                <button
                  onClick={() => fileInputRef.current?.click()}
                  disabled={restoring}
                  className="flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg transition-opacity disabled:opacity-50"
                  style={{ background: 'rgba(255,255,255,0.07)', color: '#90a4ae', border: '1px solid rgba(255,255,255,0.1)' }}
                >
                  <Upload size={13} /> {restoring ? t('settings.importing') : t('settings.importButton')}
                </button>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".sql"
                  className="hidden"
                  onChange={handleRestoreUpload}
                />
              </SettingsRow>
            </SettingsCard>
          </section>
        </>
      )}

      {activeTab === 'notifications' && (
        <>
          {/* ── 4. BENACHRICHTIGUNGEN ── */}
          <section className="space-y-1">
            <SectionHeader title={t('settings.sectionNotifications')} />
            <SettingsCard>
              <SettingsRow
                label={t('settings.telegramBot')}
                description={t('settings.telegramBotDesc')}
              >
                {telegramStatus?.configured ? (
                  <span
                    className="text-xs font-bold px-2.5 py-1 rounded-full"
                    style={{ background: 'rgba(102,187,106,0.15)', color: '#66bb6a', border: '1px solid rgba(102,187,106,0.3)' }}
                  >
                    {t('settings.telegramConfigured')}
                  </span>
                ) : (
                  <span
                    className="text-xs font-bold px-2.5 py-1 rounded-full"
                    style={{ background: 'rgba(227,0,11,0.1)', color: '#e3000b', border: '1px solid rgba(227,0,11,0.25)' }}
                  >
                    {t('settings.telegramNotConfigured')}
                  </span>
                )}
              </SettingsRow>
              <SettingsRow label={t('settings.telegramBotToken')} description={t('settings.telegramBotTokenDesc')}>
                <div className="flex items-center gap-2 flex-wrap justify-end">
                  <input
                    type="password"
                    value={telegramBotToken}
                    onChange={e => { setTelegramBotToken(e.target.value); setTelegramBotTokenDirty(true) }}
                    placeholder="1234567890:AAF..."
                    aria-label={t('settings.telegramBotToken')}
                    className="input text-xs font-mono"
                    style={{ minWidth: 0, width: 180 }}
                  />
                  {telegramBotTokenFromEnvironment && !telegramBotTokenDirty && (
                    <span
                      className="text-xs text-text-muted flex-shrink-0"
                      title={t('settings.telegramSetByEnvironmentHint')}
                    >
                      {t('settings.telegramSetByEnvironment')}
                    </span>
                  )}
                  {telegramBotTokenData?.source === 'user' && !telegramBotTokenDirty && (
                    <>
                      <span className="text-xs text-text-muted">{t('settings.telegramPersonalSetting')}</span>
                      {user?.role === 'admin' && (
                        <button
                          disabled={telegramSaving}
                          onClick={() => saveTelegramCredential('telegram_bot_token', '')}
                          className="btn-secondary-sm"
                          title={t('settings.telegramUseServerHint')}
                        >
                          {t('settings.telegramUseServer')}
                        </button>
                      )}
                    </>
                  )}
                  {telegramBotTokenDirty && (
                    <button
                      disabled={telegramSaving}
                      onClick={() => saveTelegramCredential('telegram_bot_token', telegramBotToken)}
                      className="btn-primary-sm flex-shrink-0"
                    >
                      {t('common.save')}
                    </button>
                  )}
                </div>
              </SettingsRow>
              <SettingsRow label={t('settings.telegramChatId')} description={t('settings.telegramChatIdDesc')}>
                <div className="flex items-center gap-2 flex-wrap justify-end">
                  <input
                    type="text"
                    value={telegramChatId}
                    onChange={e => { setTelegramChatId(e.target.value); setTelegramChatIdDirty(true) }}
                    placeholder="-100123456789"
                    aria-label={t('settings.telegramChatId')}
                    className="input text-xs font-mono"
                    style={{ minWidth: 0, width: 140 }}
                  />
                  {telegramChatIdFromEnvironment && !telegramChatIdDirty && (
                    <span
                      className="text-xs text-text-muted flex-shrink-0"
                      title={t('settings.telegramSetByEnvironmentHint')}
                    >
                      {t('settings.telegramSetByEnvironment')}
                    </span>
                  )}
                  {telegramChatIdData?.source === 'user' && !telegramChatIdDirty && (
                    <>
                      <span className="text-xs text-text-muted">{t('settings.telegramPersonalSetting')}</span>
                      {user?.role === 'admin' && (
                        <button
                          disabled={telegramSaving}
                          onClick={() => saveTelegramCredential('telegram_chat_id', '')}
                          className="btn-secondary-sm"
                          title={t('settings.telegramUseServerHint')}
                        >
                          {t('settings.telegramUseServer')}
                        </button>
                      )}
                    </>
                  )}
                  {telegramChatIdDirty && (
                    <button
                      disabled={telegramSaving}
                      onClick={() => saveTelegramCredential('telegram_chat_id', telegramChatId)}
                      className="btn-primary-sm flex-shrink-0"
                    >
                      {t('common.save')}
                    </button>
                  )}
                </div>
              </SettingsRow>
              {telegramBotTokenData?.source && telegramChatIdData?.source && telegramBotTokenData.source !== telegramChatIdData.source && (
                <p className="text-xs text-amber-400 px-4 py-2">{t('settings.telegramMixedSources')}</p>
              )}
              <SettingsRow
                label={t('settings.priceAlerts')}
                description={t('settings.priceAlertsDesc')}
              >
                <Toggle value={priceAlertsEnabled} onChange={handlePriceAlertsToggle} label={t('settings.priceAlerts')} />
              </SettingsRow>
              {priceAlertsEnabled && (
                <SettingsRow
                  label={t('settings.threshold')}
                  description={t('settings.thresholdDesc')}
                  last
                >
                  <div className="flex items-center gap-1.5">
                    <input
                      type="number"
                      value={alertThreshold}
                      onChange={(e) => setAlertThreshold(e.target.value)}
                      onBlur={handleAlertThresholdBlur}
                      min="1"
                      max="100"
                      className="text-xs font-semibold text-text-primary rounded-lg px-3 py-1.5 outline-hidden focus-visible:ring-2 focus-visible:ring-brand-red/60 w-16 text-right"
                      style={{
                        background: 'rgba(255,255,255,0.07)',
                        border: '1px solid rgba(255,255,255,0.1)',
                      }}
                    />
                    <span className="text-xs text-text-muted">%</span>
                  </div>
                </SettingsRow>
              )}
              {!priceAlertsEnabled && <div style={{ height: 0 }} />}
            </SettingsCard>
          </section>

          <NotificationsCard />
        </>
      )}

      {activeTab === 'community' && (
        <>
          <section className="space-y-1">
            <SectionHeader title={t('settings.contributors')} />
            <ContributorsSection t={t} />
          </section>

          <section className="space-y-1 mt-4">
            <SectionHeader title={t('settings.supporters')} />
            <SupportersSection t={t} />
          </section>

          <section className="space-y-1 mt-4">
            <SectionHeader title={t('settings.sponsors')} />
            <SettingsCard>
              <div className="p-4 text-center space-y-3">
                <p className="text-2xl">🐾</p>
                <p className="text-sm font-semibold text-text-secondary">PokéCollector × Tierrettung Köln-Porz</p>
                <a
                  href={supportPageUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-brand-red text-white text-sm font-semibold hover:opacity-90 transition-opacity"
                >
                  🐾 Betterplace
                </a>
              </div>
            </SettingsCard>
          </section>
        </>
      )}

      {activeTab === 'users' && user?.role === 'admin' && multiUser && (
        <UsersTab t={t} queryClient={queryClient} />
      )}

      <Modal
        isOpen={Boolean(oidcDialog)}
        onClose={closeOidcDialog}
        title={oidcDialog === 'link' ? t('settings.oidc.linkTitle') : t('settings.oidc.unlinkModalTitle')}
        size="sm"
        mobileSheet={false}
      >
        <form onSubmit={submitOidcPassword} className="space-y-4 p-4">
          <p className="text-sm leading-relaxed text-text-muted">
            {oidcDialog === 'link'
              ? t('settings.oidc.linkPasswordHint')
              : t('settings.oidc.unlinkPasswordHint')}
          </p>
          <div>
            <label htmlFor="oidc-current-password" className="mb-1 block text-xs text-text-secondary">
              {t('settings.users.currentPassword')}
            </label>
            <input
              id="oidc-current-password"
              type="password"
              value={oidcPassword}
              onChange={(e) => setOidcPassword(e.target.value)}
              className="input w-full"
              autoComplete="current-password"
              autoFocus
              required
            />
          </div>
          {oidcDialogError && (
            <p role="alert" className="text-sm text-brand-red">
              {oidcDialog === 'link'
                ? t('settings.oidc.linkFailed')
                : t('settings.oidc.unlinkFailed')}
            </p>
          )}
          <div className="flex flex-col-reverse gap-2 border-t border-border pt-4 sm:flex-row sm:justify-end">
            <button
              type="button"
              className="btn-ghost w-full sm:w-auto"
              onClick={closeOidcDialog}
              disabled={oidcPending}
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              className={
                oidcDialog === 'unlink'
                  ? 'btn-ghost w-full border-brand-red/30 text-brand-red hover:bg-brand-red/10 sm:w-auto'
                  : 'btn-primary w-full sm:w-auto'
              }
              disabled={!oidcPassword || oidcPending}
            >
              {oidcPending
                ? t('common.saving')
                : oidcDialog === 'link'
                  ? t('settings.oidc.link')
                  : t('settings.oidc.unlink')}
            </button>
          </div>
        </form>
      </Modal>

      <AvatarPicker
        isOpen={showAvatarPicker}
        onClose={() => setShowAvatarPicker(false)}
        onSelect={handleAvatarSelect}
        currentAvatarId={user?.avatar_id ?? null}
      />
    </div>
  )
}

function UsersTab({ t, queryClient }) {
  const confirmDialog = useConfirmDialog()
  const [showModal, setShowModal] = useState(false)
  const [editingUser, setEditingUser] = useState(null)
  const [formUsername, setFormUsername] = useState('')
  const [formPassword, setFormPassword] = useState('')
  const [formRole, setFormRole] = useState('trainer')
  const [formForceChange, setFormForceChange] = useState(false)
  const [currentPw, setCurrentPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const { user: currentUser } = useAuth()

  const { data: users = [] } = useQuery({ queryKey: ['users'], queryFn: getUsers })
  const activeAdminCount = users.filter((u) => u.role === 'admin' && u.is_active).length
  const isLastActiveAdmin = (u) => u?.role === 'admin' && u?.is_active && activeAdminCount <= 1

  const createMut = useMutation({
    mutationFn: (data) => createUser(data),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['users'] }); toast.success(t('settings.users.userCreated')); setShowModal(false) },
    onError: (e) => toast.error(e.response?.data?.detail || t('common.error')),
  })
  const updateMut = useMutation({
    mutationFn: ({ id, data }) => updateUser(id, data),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['users'] }); toast.success(t('settings.users.userUpdated')); setShowModal(false); setEditingUser(null) },
    onError: (e) => toast.error(e.response?.data?.detail || t('common.error')),
  })
  const deleteMut = useMutation({
    mutationFn: (id) => deleteUser(id),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['users'] }); toast.success(t('settings.users.userDeleted')) },
    onError: (e) => toast.error(e.response?.data?.detail || t('common.error')),
  })
  const changePwMut = useMutation({
    mutationFn: (data) => changePassword(data),
    onSuccess: () => { toast.success(t('settings.users.passwordChanged')); setCurrentPw(''); setNewPw('') },
    onError: (e) => toast.error(e.response?.data?.detail || t('common.error')),
  })

  const openCreate = () => {
    setEditingUser(null)
    setFormUsername('')
    setFormPassword('')
    setFormRole('trainer')
    setFormForceChange(false)
    setShowModal(true)
  }
  const openEdit = (u) => { setEditingUser(u); setFormUsername(u.username); setFormPassword(''); setFormRole(u.role); setShowModal(true) }
  const handleSubmit = (e) => {
    e.preventDefault()
    if (editingUser) {
      const data = {}
      if (formUsername !== editingUser.username) data.username = formUsername
      if (formPassword) data.password = formPassword
      if (formRole !== editingUser.role) data.role = formRole
      updateMut.mutate({ id: editingUser.id, data })
    } else {
      createMut.mutate({
        username: formUsername,
        password: formPassword,
        role: formRole,
        must_change_password: formForceChange,
      })
    }
  }

  return (
    <>
      <section className="space-y-1">
        <div className="flex items-center justify-between px-1 mb-3">
          <p className="text-[10px] font-black uppercase tracking-[0.2em] text-text-muted">{t('settings.users.title')}</p>
          <button onClick={openCreate} className="flex items-center gap-1 text-xs font-semibold text-brand-red hover:text-brand-red/80">
            <Plus size={14} /> {t('settings.users.addUser')}
          </button>
        </div>
        <SettingsCard>
          {users.map((u, i) => {
            const lastActiveAdmin = isLastActiveAdmin(u)
            return (
              <SettingsRow key={u.id} label={u.username} description={`${u.role} · ${u.is_active ? t('settings.users.active') : t('settings.users.inactive')}`} last={i === users.length - 1}>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => updateMut.mutate({ id: u.id, data: { is_active: !u.is_active } })}
                    disabled={lastActiveAdmin}
                    className={`text-text-muted hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-35 disabled:hover:text-text-muted`}
                    title={lastActiveAdmin ? t('settings.users.lastAdminRequired') : (u.is_active ? t('settings.users.deactivate') : t('settings.users.activate'))}
                  >
                    {u.is_active ? <UserCheck size={15} /> : <UserX size={15} />}
                  </button>
                  <button onClick={() => openEdit(u)} className="text-text-muted hover:text-text-primary"><Pencil size={15} /></button>
                  {u.id !== currentUser?.id && (
                    <button onClick={async () => {
                      const confirmed = await confirmDialog({
                        title: t('common.delete'),
                        message: t('settings.users.deleteConfirm'),
                        confirmLabel: t('common.delete'),
                        destructive: true,
                      })
                      if (confirmed) deleteMut.mutate(u.id)
                    }} className="text-text-muted hover:text-brand-red"><Trash2 size={15} /></button>
                  )}
                </div>
              </SettingsRow>
            )
          })}
        </SettingsCard>
      </section>

      <section className="space-y-1">
        <SectionHeader title={t('settings.users.changePassword')} />
        <SettingsCard>
          <div className="px-4 py-3 space-y-3">
            <input type="password" name="current-password" id="change-current-password" autoComplete="current-password" aria-label={t('settings.users.currentPassword')} placeholder={t('settings.users.currentPassword')} value={currentPw} onChange={(e) => setCurrentPw(e.target.value)} className="input w-full" />
            <input type="password" name="new-password" id="change-new-password" autoComplete="new-password" aria-label={t('settings.users.newPassword')} placeholder={t('settings.users.newPassword')} value={newPw} onChange={(e) => setNewPw(e.target.value)} className="input w-full" />
            <button onClick={() => changePwMut.mutate({ current_password: currentPw, new_password: newPw })} disabled={!currentPw || !newPw || changePwMut.isPending} className="btn-primary text-sm">
              {t('settings.users.changePassword')}
            </button>
          </div>
        </SettingsCard>
      </section>

      <Modal isOpen={showModal} onClose={() => setShowModal(false)} title={editingUser ? t('common.edit') : t('settings.users.addUser')} size="sm">
        <form onSubmit={handleSubmit} className="space-y-4 p-4">
          <div>
            <label className="text-xs text-text-secondary mb-1 block">{t('settings.users.username')}</label>
            <input type="text" name="new-user-username" id="user-form-username" autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false} value={formUsername} onChange={(e) => setFormUsername(e.target.value)} className="input w-full" required />
          </div>
          <div>
            <label className="text-xs text-text-secondary mb-1 block">{t('settings.users.password')}{editingUser && ' (leave blank to keep)'}</label>
            <input type="password" name="new-user-password" id="user-form-password" autoComplete="new-password" value={formPassword} onChange={(e) => setFormPassword(e.target.value)} className="input w-full" {...(!editingUser && { required: true })} />
          </div>
          <div>
            <label className="text-xs text-text-secondary mb-1 block">{t('settings.users.role')}</label>
            <select value={formRole} onChange={(e) => setFormRole(e.target.value)} className="select w-full">
              <option value="trainer" disabled={isLastActiveAdmin(editingUser)}>{t('settings.users.trainer')}</option>
              <option value="admin">{t('settings.users.admin')}</option>
            </select>
            {isLastActiveAdmin(editingUser) && (
              <p className="mt-1 text-xs text-text-muted">{t('settings.users.lastAdminRequired')}</p>
            )}
          </div>
          {!editingUser && (
            <label className="flex items-center gap-2 text-sm text-text-primary">
              <input
                type="checkbox"
                checked={formForceChange}
                onChange={(e) => setFormForceChange(e.target.checked)}
              />
              <span>{t('settings.users.forcePasswordChange')}</span>
            </label>
          )}
          <div className="flex gap-3 pt-2">
            <button type="button" onClick={() => setShowModal(false)} className="btn-ghost flex-1">{t('common.cancel')}</button>
            <button type="submit" disabled={createMut.isPending || updateMut.isPending} className="btn-primary flex-1">
              {editingUser ? t('common.save') : t('settings.users.addUser')}
            </button>
          </div>
        </form>
      </Modal>
    </>
  )
}
