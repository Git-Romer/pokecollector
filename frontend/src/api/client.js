import axios from 'axios'
import { isPublicSharePath } from '../utils/publicRoutes'
import { prepareUploadPart } from '../utils/memoryBlob'
import { readPwaFlags } from '../pwa/flags'
import { notifyNetworkFailure } from '../offline/networkFailure'
import {
  scannerRecognitionRequestTimeoutMs,
  scannerTestRequestTimeoutMs,
} from '../utils/scannerTimeout'

// iOS upload hardening (design §6.5.1): active when the service worker or queue flag is on.
// With the flags off the original File is appended untouched; otherwise the memory-backed
// part keeps the original filename (the CSV endpoints check the .csv suffix).
const appendUpload = async (formData, field, file) => {
  const flags = readPwaFlags()
  const part = await prepareUploadPart(file, { enabled: flags.sw || flags.queue })
  if (part === file) formData.append(field, file)
  else formData.append(field, part, file.name)
}

const api = axios.create({
  baseURL: '/api',
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
  },
})

api.interceptors.request.use((config) => {
  if (config.skipAuthentication) return config

  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

api.interceptors.response.use(
  (response) => response,
  (error) => {
    // No response at all (network error or timeout): let the reachability monitor check.
    if (!error.response && !axios.isCancel(error)) notifyNetworkFailure()
    if (error.response?.status === 401 && !error.config?.preserveSessionOnUnauthorized) {
      const token = localStorage.getItem('token')
      localStorage.removeItem('token')
      localStorage.removeItem('user')
      if (token && window.location.pathname !== '/login' && !isPublicSharePath(window.location.pathname)) {
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  }
)

export const login = (username, password) => {
  const params = new URLSearchParams()
  params.append('username', username)
  params.append('password', password)
  return api.post('/auth/login', params, {
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  }).then(r => r.data)
}

export const getMe = ({ withoutToken = false, preserveSession = false, timeout } = {}) => api.get('/auth/me', {
  skipAuthentication: withoutToken,
  preserveSessionOnUnauthorized: preserveSession,
  ...(timeout ? { timeout } : {}),
}).then(r => r.data)
export const getAuthMode = ({ timeout } = {}) => api.get('/auth/mode', {
  ...(timeout ? { timeout } : {}),
  // Mode discovery is public. A leftover token must not influence bootstrap
  // or let a transient/invalid response destroy the stored session.
  skipAuthentication: true,
  preserveSessionOnUnauthorized: true,
}).then(r => r.data)
export const setAuthMode = (enabled) => api.put('/auth/mode', { enabled }).then(r => r.data)
export const getUsers = () => api.get('/auth/users').then(r => r.data)
export const createUser = (data) => api.post('/auth/users', data).then(r => r.data)
export const updateUser = (id, data) => api.put(`/auth/users/${id}`, data).then(r => r.data)
export const deleteUser = (id) => api.delete(`/auth/users/${id}`).then(r => r.data)
export const changePassword = (data) => api.put('/auth/me/password', data).then(r => r.data)
export const forceChangePassword = (newPassword) => api.put('/auth/me/force-password', { new_password: newPassword }).then(r => r.data)
export const changeAvatar = (avatarId) => api.put('/auth/me/avatar', { avatar_id: avatarId }).then(r => r.data)
export const changeUsername = (username) => api.put('/auth/me/username', { username }).then(r => r.data)

// The HttpOnly handoff cookie binds completion to the server-side transaction.
// Only the fallback account-name step sends a username; no provider identity
// or token data comes from the client. Failures must preserve a local session.
export const completeOidcLogin = (body = {}) => api.post('/auth/oidc/complete', body, {
  preserveSessionOnUnauthorized: true,
}).then(r => r.data)
export const getOidcIdentity = () => api.get('/auth/oidc/identity', {
  preserveSessionOnUnauthorized: true,
}).then(r => r.data)
export const linkOidcIdentity = (currentPassword) => api.post('/auth/oidc/link', {
  current_password: currentPassword,
}, {
  preserveSessionOnUnauthorized: true,
}).then(r => r.data)
export const unlinkOidcIdentity = (currentPassword) => api.post('/auth/oidc/unlink', {
  current_password: currentPassword,
  confirmation: true,
}, {
  preserveSessionOnUnauthorized: true,
}).then(r => r.data)


const formatApiErrorDetail = (detail) => {
  if (!detail) return ''
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map(formatApiErrorDetail).filter(Boolean).join('; ')
  }
  if (typeof detail === 'object') {
    const message = detail.msg || detail.message || detail.detail
    const loc = Array.isArray(detail.loc)
      ? detail.loc.filter(part => part !== 'body').join('.')
      : ''
    if (message) return loc ? `${loc}: ${formatApiErrorDetail(message)}` : formatApiErrorDetail(message)
    try {
      return JSON.stringify(detail)
    } catch {
      return ''
    }
  }
  return String(detail)
}

export const getApiErrorMessage = (error, fallback = 'Request failed') => {
  const detail = error?.response?.data?.detail ?? error?.response?.data?.message ?? error?.message
  return formatApiErrorDetail(detail) || fallback
}

// Settings
export const getTcgdexFilterLanguages = () => api.get('/settings/tcgdex-filter-languages').then(r => r.data)

// Public profile (owner controls)
export const getProfile = () => api.get('/profile/').then(r => r.data)
export const updateProfile = (data) => api.put('/profile/', data).then(r => r.data)

// Cards
export const searchCards = (params) => api.get('/cards/search', { params })
export const getArtistChecklist = (params) => api.get('/cards/artist-checklist', { params })
export const getArtistsIndex = (params) => api.get('/cards/artists', { params })
export const getPricingWarnings = (cardIds) => api.post('/cards/pricing-warnings', { card_ids: cardIds }).then(r => r.data)
export const getCard = (id) => api.get(`/cards/${id}`)
export const getPriceHistory = (id) => api.get(`/cards/${id}/price-history`)
export const getUkPrices = (id) => api.get(`/cards/${id}/uk-prices`).then(r => r.data)
export const createCustomCard = (data) => api.post('/cards/custom', data)
export const updateCustomCard = (cardId, data) => api.put(`/cards/custom/${cardId}`, data).then(r => r.data)
export const updateCardCustomImage = (cardId, data) => api.put(`/cards/${cardId}/custom-image`, data).then(r => r.data)
export const deleteCustomCard = (cardId) => api.delete(`/cards/custom/${cardId}`)
export const getCustomCards = () => api.get('/cards/custom')
export const cloneCustomCard = (cardId) => api.post(`/cards/custom/${cardId}/clone`).then(r => r.data)

// Card recognition via Gemini Vision
export const recognizeCard = async (imageFile, requestTimeoutSeconds) => {
  const formData = new FormData()
  await appendUpload(formData, 'file', imageFile)
  return api.post('/cards/recognize', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: scannerRecognitionRequestTimeoutMs(requestTimeoutSeconds),
  }).then(r => r.data)
}

// Persistent background card-scan queue.
export const enqueueScanJob = async (files = [], individualPositions = [], binderId = null) => {
  const formData = new FormData()
  for (const file of files) await appendUpload(formData, 'files', file)
  formData.append('individual_positions', JSON.stringify(individualPositions))
  // Optional destination card list. Omitted entirely when unset, so a batch
  // that was not given a destination behaves exactly as before.
  if (binderId !== null && binderId !== undefined && binderId !== '') {
    formData.append('binder_id', String(binderId))
  }
  return api.post('/cards/recognize/jobs', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then(r => r.data)
}
export const getScanJobs = () => api.get('/cards/recognize/jobs').then(r => r.data)
export const getScanJob = jobId => api.get(`/cards/recognize/jobs/${jobId}`).then(r => r.data)
export const resolveScanJobItem = (jobId, itemId, cardId = null) =>
  api.post(`/cards/recognize/jobs/${jobId}/items/${itemId}/resolve`, {
    card_id: cardId,
  }).then(r => r.data)
export const resolveAndAddScanJobItem = (jobId, itemId, data) =>
  api.post(`/cards/recognize/jobs/${jobId}/items/${itemId}/resolve-and-add`, data)
    .then(r => r.data)
export const retryScanJobItem = (jobId, itemId) =>
  api.post(`/cards/recognize/jobs/${jobId}/items/${itemId}/retry`).then(r => r.data)
export const deleteScanJob = jobId =>
  api.delete(`/cards/recognize/jobs/${jobId}`).then(r => r.data)
export const fetchScanJobItemImage = (jobId, itemId) =>
  api.get(`/cards/recognize/jobs/${jobId}/items/${itemId}/image`, { responseType: 'blob' })
    .then(r => URL.createObjectURL(r.data))
// Raw Blob rather than an object URL — for handing the scanned photo off to
// uploadCollectionItemPhoto when a match is confirmed, not for display.
export const fetchScanJobItemImageBlob = (jobId, itemId) =>
  api.get(`/cards/recognize/jobs/${jobId}/items/${itemId}/image`, { responseType: 'blob' })
    .then(r => r.data)
// Candidate artwork is served from our own cache and, like the photo above,
// needs the bearer token — an <img src> cannot carry one — so this is fetched
// as a blob rather than pointed at directly.
export const fetchScanCandidateImage = (jobId, itemId, index) =>
  api.get(`/cards/recognize/jobs/${jobId}/items/${itemId}/candidates/${index}/image`, { responseType: 'blob' })
    .then(r => URL.createObjectURL(r.data))

// Custom card migration
export const getCustomMatches = () => api.get('/cards/custom/matches')
export const migrateCustomCard = (matchId) => api.post(`/cards/custom/migrate/${matchId}`)
export const dismissCustomMatch = (matchId) => api.post(`/cards/custom/dismiss/${matchId}`)

// Collection
export const getCollection = (params) => api.get('/collection/', { params })
export const getCollectionUnfiledSummary = () => api.get('/collection/unfiled-summary').then(r => r.data)
export const getCollectionOfflineManifest = (signal) => api.get('/collection/offline-manifest', { signal }).then(r => r.data)
export const getUserCollection = (userId, params = {}) => api.get(`/collection/user/${userId}`, { params }).then(r => r.data)
export const addToCollection = (data) => api.post('/collection/', data)

// The owner's own photo of a collected card. A blob rather than an <img src>:
// unlike /api/images this endpoint is authenticated, because the photo belongs
// to the collector and not to the shared card catalogue.
// Returns the Blob — callers make and revoke their own object URLs, so the
// bytes can be cached once and rendered in several places.
export const fetchCollectionItemPhoto = (itemId) =>
  api.get(`/collection/${itemId}/photo`, { responseType: 'blob' }).then(r => r.data)

// For cards collected before the scanner kept photos, added by hand, or scanned
// and resolved earlier — resolve discards the photo, so there is otherwise no
// way to give those a picture. The backend strips EXIF and bounds the size.
export const uploadCollectionItemPhoto = async (itemId, file) => {
  const form = new FormData()
  await appendUpload(form, 'file', file)
  // The header is required, not decoration: this client defaults every request
  // to application/json, so without the override the multipart body is sent
  // under the wrong content type and the server rejects it as a missing field.
  return api.post(`/collection/${itemId}/photo`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then(r => r.data)
}

export const deleteCollectionItemPhoto = (itemId) =>
  api.delete(`/collection/${itemId}/photo`).then(r => r.data)

export const deleteAllCollectionCardPhotos = () =>
  api.delete('/settings/card-photos').then(r => r.data)

export const bulkAddToCollection = (items) => api.post('/collection/bulk-add', { items }).then(r => r.data)
export const importCollectionCsv = async (file) => {
  const formData = new FormData()
  await appendUpload(formData, 'file', file)
  return api.post('/collection/import-csv', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then(r => r.data)
}
export const updateCollectionItem = (id, data) => api.put(`/collection/${id}`, data)
export const removeFromCollection = (id) => api.delete(`/collection/${id}`)
export const bulkRemoveCollectionItems = itemIds => api.post('/collection/bulk-delete', { item_ids: itemIds })
export const releaseCollectionAssignments = payload => api.post('/collection/release-assignments', payload)
export const bulkRemoveBinderEntries = (binderId, itemIds) => api.post(`/binders/${binderId}/entries/bulk-delete`, { item_ids: itemIds })
export const bulkRemoveDeckEntries = (deckId, itemIds) => api.post(`/decks/${deckId}/entries/bulk-delete`, { item_ids: itemIds })
export const getPrintingDetailOptions = (params) => api.get('/collection/printing-detail-options', { params }).then(r => r.data)
export const getPrintingDetailTags = () => api.get('/collection/printing-detail-tags').then(r => r.data)
export const createPrintingDetailTag = (name) => api.post('/collection/printing-detail-tags', { name }).then(r => r.data)
export const updatePrintingDetailTag = (id, name) => api.put(`/collection/printing-detail-tags/${id}`, { name }).then(r => r.data)
export const deletePrintingDetailTag = (id, confirm = false) => api.delete(`/collection/printing-detail-tags/${id}`, { params: { confirm } }).then(r => r.data)

// Decks
export const getDecks = () => api.get('/decks/')
export const getDeck = (id) => api.get(`/decks/${id}`)
export const duplicateDeck = (id) => api.post(`/decks/${id}/duplicate`)
export const convertDeckToReal = (id) => api.post(`/decks/${id}/convert-to-real`)
export const convertDeckToPlanned = (id) => api.post(`/decks/${id}/convert-to-planned`)
export const compareDecks = (params) => api.get('/decks/compare', { params })
export const updateDeck = (id, data) => api.patch(`/decks/${id}`, data)
export const deleteDeck = (id) => api.delete(`/decks/${id}`)
export const addDeckEntry = (deckId, data) => api.post(`/decks/${deckId}/entries`, data)
export const updateDeckEntry = (deckId, entryId, data) => api.patch(`/decks/${deckId}/entries/${entryId}`, data)
export const deleteDeckEntry = (deckId, entryId) => api.delete(`/decks/${deckId}/entries/${entryId}`)
export const getDeckProbability = (deckId, params = {}) => api.get(`/decks/${deckId}/probability`, { params })

// Sets
export const getSets = (params) => api.get('/sets/', { params })
export const getSetChecklist = (id) => api.get(`/sets/${id}/checklist`)
export const addSetSelection = (id, data, key) => api.post(`/sets/${id}/selection`, data, { headers: { 'Idempotency-Key': key } }).then(r => r.data)
export const markSetsSeen = (setIds) => api.post('/sets/mark-seen', Array.isArray(setIds) ? { set_ids: setIds } : undefined)

// Wishlist
export const getWishlist = () => api.get('/wishlist/')
export const addToWishlist = (data) => api.post('/wishlist/', data)
export const updateWishlistItem = (id, data) => api.put(`/wishlist/${id}`, data)
export const removeFromWishlist = (id) => api.delete(`/wishlist/${id}`)

export const getPokedexDirectory = () => api.get('/pokedex/directory').then(r => r.data)
export const getSpeciesDirectory = () => api.get('/pokedex/species').then(r => r.data)
export const getCollectionBySpecies = (params) => api.get('/collection/by-species', { params })

// National Pokédex
export const getPokedex = (params = {}) => api.get('/pokedex', { params }).then(r => r.data)
export const getPokedexSpecies = (dexId, params = {}) => api.get(`/pokedex/${dexId}`, { params }).then(r => r.data)

// Binders
export const getBinders = () => api.get('/binders/')
export const createBinder = (data) => api.post('/binders/', data)
export const updateBinder = (id, data) => api.put(`/binders/${id}`, data)
export const deleteBinder = (id) => api.delete(`/binders/${id}`)
export const getBinderCards = (id, params = {}) => api.get(`/binders/${id}/cards`, { params })
export const addCardToBinder = (binderId, cardId, requiredQuantity = 1, variant) => api.post(`/binders/${binderId}/cards`, null, { params: { card_id: cardId, required_quantity: requiredQuantity, ...(variant ? { variant } : {}) } })
export const addCollectionItemToBinder = (binderId, collectionItemId, quantity = 1) => api.post(`/binders/${binderId}/collection-items`, null, { params: { collection_item_id: collectionItemId, quantity } })
export const addOwnedSetToBinder = (binderId, setId) => api.post(`/binders/${binderId}/add-owned-set?set_id=${encodeURIComponent(setId)}`).then(r => r.data)
export const addOwnedSetToAutoBinder = (setId) => api.post(`/binders/add-owned-set?set_id=${encodeURIComponent(setId)}`).then(r => r.data)
export const updateBinderEntry = (binderId, binderCardId, data) => api.put(`/binders/${binderId}/entries/${binderCardId}`, data)
export const getBinderEntryEquivalentPrints = (binderId, binderCardId, params = {}) => api.get(`/binders/${binderId}/entries/${binderCardId}/equivalent-prints`, { params }).then(r => r.data)
export const getBinderPrintOptimization = (binderId, params = {}) => api.get(`/binders/${binderId}/optimize-prints`, { params }).then(r => r.data)
export const applyBinderPrintOptimization = (binderId, selectedBinderCardIds = null, params = {}) => api.post(`/binders/${binderId}/optimize-prints`, selectedBinderCardIds ? { selected_binder_card_ids: selectedBinderCardIds } : {}, { params }).then(r => r.data)
export const switchBinderEntryCard = (binderId, binderCardId, cardId, collectionItemId = null) => api.put(`/binders/${binderId}/entries/${binderCardId}/card`, { card_id: cardId, collection_item_id: collectionItemId }).then(r => r.data)
export const addBinderEntryToWishlist = (binderId, binderCardId, quantity = null) => api.post(`/binders/${binderId}/entries/${binderCardId}/wishlist`, null, { params: quantity ? { quantity } : {} }).then(r => r.data)
export const addBinderCardsToWishlist = (binderId) => api.post(`/binders/${binderId}/wishlist`).then(r => r.data)
export const convertWishlistBinderToCollection = (binderId) => api.post(`/binders/${binderId}/convert-to-collection`).then(r => r.data)
export const convertCollectionBinderToWishlist = (binderId) => api.post(`/binders/${binderId}/convert-to-wishlist`).then(r => r.data)
export const removeCardFromBinder = (binderId, cardId) => api.delete(`/binders/${binderId}/cards/${cardId}`)
export const removeBinderEntry = (binderId, binderCardId) => api.delete(`/binders/${binderId}/entries/${binderCardId}`)
export const importBinderCsv = async (binderId, file) => {
  const formData = new FormData()
  await appendUpload(formData, 'file', file)
  return api.post(`/binders/${binderId}/import-csv`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then(r => r.data)
}
export const exportBinderCsv = (binderId) => {
  const token = localStorage.getItem('token')
  const config = { responseType: 'blob' }
  if (token) config.headers = { Authorization: `Bearer ${token}` }
  return api.get(`/binders/${binderId}/export-csv`, config).then(r => {
    const url = window.URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = url
    a.download = `binder-${binderId}.csv`
    document.body.appendChild(a)
    a.click()
    setTimeout(() => {
      document.body.removeChild(a)
      window.URL.revokeObjectURL(url)
    }, 0)
  })
}

// Dashboard
export const getDashboard = (params) => api.get('/dashboard/', { params })

// Analytics
export const getSpeciesDuplicates = (params = {}) => api.get('/analytics/species-duplicates', { params })
export const getDuplicates = (params = {}) => api.get('/analytics/duplicates', { params })
export const getTopMovers = (days, params = {}) => api.get('/analytics/top-movers', { params: { ...params, days } })
export const getRarityStats = (params = {}) => api.get('/analytics/rarity-stats', { params })
export const getInvestmentTracker = (params = {}) => api.get('/analytics/investment-tracker', { params })
export const getTradeStats = () => api.get('/analytics/trades-summary')
export const getAnalyticsNewSets = () => api.get('/analytics/new-sets')

// Sync
export const triggerSync = () => api.post('/sync/')
export const triggerAllPriceSync = () => api.post('/sync/prices/all')
export const getSyncStatus = () => api.get('/sync/status')
export const rescheduleFullSync = (intervalDays) => api.post('/sync/reschedule-full', { interval_days: intervalDays })
export const reschedulePriceSync = (intervalMinutes) => api.post('/sync/reschedule-prices', { interval_minutes: intervalMinutes })

// Products
export const getProducts = (params = {}) => api.get('/products/', { params })
export const createProduct = (data) => api.post('/products/', data)
export const createProductBatch = (data) => api.post('/products/batch', data)
export const updateProduct = (id, data) => api.put(`/products/${id}`, data)
export const bulkUpdateProductLifecycle = (data) => api.put('/products/lifecycle/bulk', data)
export const deleteProduct = (id) => api.delete(`/products/${id}`)
export const getProductsSummary = (params = {}) => api.get('/products/summary', { params })
export const linkProductCards = (productId, data) => api.post(`/products/${productId}/cards/bulk`, data).then(r => r.data)
export const unlinkProductCard = (productId, productCardId, params = {}) => api.delete(`/products/${productId}/cards/${productCardId}`, { params }).then(r => r.data)
export const bulkUnlinkProductCards = data => api.post('/products/cards/bulk-unlink', data).then(r => r.data)
export const sellProductCard = (productId, productCardId, data) => api.post(`/products/${productId}/cards/${productCardId}/sell`, data).then(r => r.data)
export const addProductLedgerEntry = (productId, data) => api.post(`/products/${productId}/ledger`, data).then(r => r.data)

export const getTrades = () => api.get('/trades/').then(r => r.data)
export const getTrade = (id) => api.get(`/trades/${id}`).then(r => r.data)
export const createTrade = (data, params = {}) => api.post('/trades/', data, { params }).then(r => r.data)
export const updateTrade = (id, data, params = {}) => api.put(`/trades/${id}`, data, { params }).then(r => r.data)

// Export
export const exportCSV = (params = {}) => {
  const token = localStorage.getItem('token')
  const config = {
    responseType: 'blob',
    params,
  }
  if (token) {
    config.headers = { Authorization: `Bearer ${token}` }
  }
  return api.get('/export/csv', config).then(r => {
    const url = window.URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = url
    a.download = 'collection.csv'
    a.click()
    window.URL.revokeObjectURL(url)
  })
}
export const exportPDF = (params = {}) => {
  const token = localStorage.getItem('token')
  const config = {
    responseType: 'blob',
    params,
  }
  if (token) {
    config.headers = { Authorization: `Bearer ${token}` }
  }
  return api.get('/export/pdf', config).then(r => {
    const url = window.URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = url
    a.download = 'collection.pdf'
    a.click()
    window.URL.revokeObjectURL(url)
  })
}

// Backup
export const downloadBackup = (include = 'full') => {
  const token = localStorage.getItem('token')
  const config = {
    responseType: 'blob',
    params: { include },
  }
  if (token) {
    config.headers = { Authorization: `Bearer ${token}` }
  }
  return api.get('/backup/download', config).then(r => {
    const url = window.URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = url
    a.download = 'pokemon_tcg_backup.sql'
    a.click()
    window.URL.revokeObjectURL(url)
  })
}
export const getArtworkStatus = () => api.get('/sync/artwork-status').then(r => r.data)
export const startArtworkRecheck = (params = {}) => api.post('/sync/artwork-recheck', params).then(r => r.data)

export const restoreBackup = async (file) => {
  const formData = new FormData()
  await appendUpload(formData, 'file', file)
  return api.post('/backup/restore', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}

// Settings
export const getSetting = (key) => api.get(`/settings/${key}`).then(r => r.data)
export const setSetting = (key, value) => api.post(`/settings/${key}`, { value }).then(r => r.data)
export const getScannerConfiguration = () => api.get('/settings/scanner').then(r => r.data)
export const updateScannerConfiguration = (data) => api.put('/settings/scanner', data).then(r => r.data)
export const testScannerConfiguration = (data) => api.post('/settings/scanner/test', data, {
  timeout: scannerTestRequestTimeoutMs(data?.request_timeout_seconds),
}).then(r => r.data)
export const getWhatTrackConfiguration = () => api.get('/settings/whattrack').then(r => r.data)
export const saveWhatTrackKey = (apiKey) => api.put('/settings/whattrack', { api_key: apiKey }).then(r => r.data)
export const deleteWhatTrackKey = () => api.delete('/settings/whattrack').then(r => r.data)
export const getTelegramStatus = () => api.get('/settings/telegram_status').then(r => r.data)
export const deleteScanDiagnostics = () => api.delete('/settings/scan-diagnostics').then(r => r.data)

export const downloadDebugLog = () => {
  const token = localStorage.getItem('token')
  const config = { responseType: 'blob' }
  if (token) {
    config.headers = { Authorization: `Bearer ${token}` }
  }
  return api.get('/settings/debug-log', config).then(r => {
    const url = window.URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = url
    a.download = 'pokecollector-debug.log'
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    setTimeout(() => window.URL.revokeObjectURL(url), 0)
  })
}

// GitHub / Community
export const getContributors = () => api.get('/github/contributors').then(r => r.data)
export const getSupporters = () => api.get('/community/supporters').then(r => r.data)

// Social
export const getLeaderboard = (params = {}) => api.get('/social/leaderboard', { params })
export const compareUsers = (userId, params = {}) => api.get(`/social/compare/${userId}`, { params })
export const getAchievements = (userId, params = {}) => api.get(`/social/achievements/${userId}`, { params })

// Web push (docs/PWA_OFFLINE_DESIGN.md §6.7)
export const getVapidPublicKey = () => api.get('/push/vapid-public-key').then(r => r.data)
export const subscribePush = (subscription) => api.post('/push/subscribe', subscription).then(r => r.data)
export const unsubscribePush = (endpoint) => api.delete('/push/subscribe', { data: { endpoint } })
export const sendTestPush = () => api.post('/push/test').then(r => r.data)

export default api
