import WindowedCardGrid from './WindowedCardGrid'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Camera, Check, HelpCircle, ImagePlus, Loader2, Trash2, Upload, Video, X } from 'lucide-react'
import toast from 'react-hot-toast'

import { enqueueScanJob, getBinders, getScannerConfiguration } from '../api/client'
import { ScanDestinationField, ScanDestinationSummary } from './ScanDestinationField'
import { useSettings } from '../contexts/SettingsContext'
import { MAX_PHOTO_BYTES } from '../offline/constants'
import { submitScanBatch } from '../offline/ops/scanSubmit'
import { useOutbox } from '../offline/useOutbox'
import { addUpdateGuard } from '../pwa/register'
import { isSupportedScannerImage, SCANNER_IMAGE_ACCEPT } from '../utils/scannerImages'
import ConfirmDialog from './ui/ConfirmDialog'
import Modal from './ui/Modal'
import WebcamCapture from './WebcamCapture'

const isWebcamSupported = () => (
  typeof window !== 'undefined'
  && window.isSecureContext
  && Boolean(window.navigator?.mediaDevices?.getUserMedia)
)


function PhotoPositionGuide({ title, description }) {
  return (
    <div className="space-y-3">
      <div className="mx-auto w-36 rounded-2xl border-2 border-text-muted/50 bg-bg-surface p-3 shadow-inner">
        <div className="relative mx-auto aspect-[2.5/3.5] w-20 rounded-md border-2 border-brand-yellow bg-bg-elevated">
          <span className="absolute left-1 top-1 h-3 w-3 rounded-xs border-l-2 border-t-2 border-white" />
          <span className="absolute right-1 top-1 h-3 w-3 rounded-xs border-r-2 border-t-2 border-white" />
          <span className="absolute bottom-1 left-1 h-3 w-3 rounded-xs border-b-2 border-l-2 border-white" />
          <span className="absolute bottom-1 right-1 h-3 w-3 rounded-xs border-b-2 border-r-2 border-white" />
          <div className="absolute inset-x-2 top-3 h-8 rounded bg-white/10" />
          <div className="absolute inset-x-2 bottom-3 space-y-1">
            <div className="h-1 rounded bg-white/20" />
            <div className="h-1 rounded bg-white/20" />
          </div>
        </div>
      </div>
      <div>
        <p className="text-sm font-semibold text-text-primary">{title}</p>
        <p className="mt-1 text-xs leading-relaxed text-text-secondary">{description}</p>
      </div>
    </div>
  )
}


export default function UnifiedCardScanner({ isOpen, onClose }) {
  const [stagedFiles, setStagedFiles] = useState([])
  const [submitting, setSubmitting] = useState(false)
  const [destinationBinderId, setDestinationBinderId] = useState('')
  const [confirmation, setConfirmation] = useState(null)
  const [photoGuidePinned, setPhotoGuidePinned] = useState(false)
  const [photoGuideHovered, setPhotoGuideHovered] = useState(false)
  const [mode, setMode] = useState('staging')
  const [webcamSupported] = useState(isWebcamSupported)
  const cameraRef = useRef()
  const galleryRef = useRef()
  const singlePhotoRef = useRef()
  const takePhotosRef = useRef()

  useEffect(() => {
    if (mode === 'camera-choice') singlePhotoRef.current?.focus()
  }, [mode])
  const stagedFilesRef = useRef([])
  const submittingRef = useRef(false)
  const { enabled: queueEnabled, outbox, reachability } = useOutbox()
  const reachabilityRef = useRef(reachability.state)
  const { t } = useSettings()
  const navigate = useNavigate()
  const { data: scannerConfiguration } = useQuery({
    queryKey: ['scanner-configuration'],
    queryFn: getScannerConfiguration,
    enabled: isOpen,
  })
  const { data: binderData = [] } = useQuery({
    queryKey: ['binders'],
    queryFn: () => getBinders().then(r => r.data),
    enabled: isOpen,
  })
  const destinationBinder = (Array.isArray(binderData) ? binderData : [])
    .find(binder => String(binder.id) === destinationBinderId) || null

  useEffect(() => {
    stagedFilesRef.current = stagedFiles
  }, [stagedFiles])

  useEffect(() => {
    reachabilityRef.current = reachability.state
  }, [reachability.state])

  // The update banner must not reload the page while photos are staged or being saved.
  useEffect(() => addUpdateGuard(() => stagedFilesRef.current.length > 0 || submittingRef.current), [])

  useEffect(() => () => {
    stagedFilesRef.current.forEach(item => URL.revokeObjectURL(item.previewUrl))
  }, [])

  useEffect(() => {
    if (!isOpen) {
      setMode('staging')
      setPhotoGuidePinned(false)
      setPhotoGuideHovered(false)
    }
  }, [isOpen])

  const appendFiles = fileList => {
    const incoming = Array.from(fileList || []).filter(file => {
      if (isSupportedScannerImage(file)) return true
      toast.error(t('scanner.unsupportedImage'))
      return false
    })
    if (!incoming.length) return
    if (queueEnabled && incoming.some(file => file.size > MAX_PHOTO_BYTES)) {
      toast.error(t('sync.photoTooLarge'))
      return
    }
    const remaining = Math.max(0, 50 - stagedFilesRef.current.length)
    const accepted = incoming.slice(0, remaining)
    if (accepted.length < incoming.length) toast.error(t('scanner.batchLimitReached'))
    const additions = accepted.map(file => ({
      id: globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`,
      file,
      previewUrl: URL.createObjectURL(file),
      individual: false,
    }))
    setStagedFiles(current => [...current, ...additions])
  }

  const removeFile = id => {
    setStagedFiles(current => {
      const removed = current.find(item => item.id === id)
      if (removed) URL.revokeObjectURL(removed.previewUrl)
      return current.filter(item => item.id !== id)
    })
  }

  const clearFiles = () => {
    stagedFilesRef.current.forEach(item => URL.revokeObjectURL(item.previewUrl))
    stagedFilesRef.current = []
    setStagedFiles([])
  }

  const finishClose = () => {
    clearFiles()
    setPhotoGuidePinned(false)
    setPhotoGuideHovered(false)
    setConfirmation(null)
    setMode('staging')
    onClose?.()
  }

  const closeScanner = () => {
    setMode('staging')
    if (stagedFiles.length) {
      setConfirmation('close')
      return
    }
    finishClose()
  }

  const requestClear = () => {
    setMode('staging')
    setConfirmation('clear')
  }

  const confirmDiscard = () => {
    if (confirmation === 'close') finishClose()
    else {
      clearFiles()
      setConfirmation(null)
    }
  }

  const toggleIndividual = id => {
    setStagedFiles(current => current.map(item => (
      item.id === id ? { ...item, individual: !item.individual } : item
    )))
  }

  const allIndividual = stagedFiles.length > 0 && stagedFiles.every(item => item.individual)
  const toggleAllIndividual = () => {
    setStagedFiles(current => current.map(item => ({ ...item, individual: !allIndividual })))
  }
  // A composite asks the model to read several cards out of one image, which
  // needs the same multi-image capability visual verification does — a
  // provider that already failed that probe cannot do this reliably either.
  // The server enforces this regardless of what these toggles say, so
  // showing them here would just be an override with nothing to override.
  const canComposite = scannerConfiguration?.visual_verification === 'automatic'

  const startScanning = async () => {
    if (mode !== 'staging' || !stagedFiles.length || submitting) return
    submittingRef.current = true
    setSubmitting(true)
    setMode('staging')
    try {
      const individualPositions = stagedFiles
        .map((item, position) => item.individual ? position : null)
        .filter(position => position !== null)
      if (queueEnabled) {
        const result = await submitScanBatch({
          files: stagedFiles.map(item => item.file),
          individualPositions,
          binderId: destinationBinder ? destinationBinder.id : null,
          outbox,
          reachability: reachabilityRef.current,
        })
        setDestinationBinderId('')
        clearFiles()
        onClose?.()
        if (result.mode === 'sent' && result.jobIds.length === 1) navigate(`/scans/${result.jobIds[0]}`)
        else if (result.mode === 'sent') navigate('/scans')
        else toast.success(t('sync.savedOffline'))
        return
      }
      const job = await enqueueScanJob(
        stagedFiles.map(item => item.file),
        individualPositions,
        destinationBinder ? destinationBinder.id : null,
      )
      setDestinationBinderId('')
      clearFiles()
      onClose?.()
      navigate(`/scans/${job.id}`)
    } catch (error) {
      // Only the durable prefix left staging. Keep the unsaved photos and their
      // individual flags for retry; already queued chunks have their own identity.
      if (queueEnabled && Number.isInteger(error?.savedPhotoCount) && error.savedPhotoCount > 0) {
        const persisted = new Set(stagedFiles.slice(0, error.savedPhotoCount).map(item => item.id))
        stagedFiles.filter(item => persisted.has(item.id)).forEach(item => URL.revokeObjectURL(item.previewUrl))
        const remaining = stagedFilesRef.current.filter(item => !persisted.has(item.id))
        stagedFilesRef.current = remaining
        setStagedFiles(remaining)
        toast.success(t('sync.savedOffline'))
      }
      if (error?.code === 'quota' || error?.code === 'too_many_items') toast.error(t('sync.storageFull'))
      else if (error?.code === 'server_old') toast.error(t('sync.serverTooOld'))
      else if (error?.code === 'too_large' || error?.code === 'photo_too_large') toast.error(t('sync.photoTooLarge'))
      else toast.error(error?.response?.data?.detail || t('scanner.batchSubmitFailed'))
    } finally {
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  return (
    <>
      <Modal
        isOpen={isOpen}
        onClose={closeScanner}
        title={t('scanner.title')}
        size="xl"
        isObscured={Boolean(confirmation)}
      >
        <div className="space-y-4 p-4 sm:p-5">
          {mode !== 'webcam' && <p className="text-sm text-text-secondary">{t('scanner.subtitle')}</p>}
          {mode !== 'webcam' && scannerConfiguration?.visual_verification === 'disabled' && (
            <div role="status" className="rounded-xl border border-brand-yellow/35 bg-brand-yellow/10 px-3 py-2.5">
              <p className="text-xs font-semibold text-brand-yellow">{t('settings.scannerDegradedTitle')}</p>
              <p className="mt-1 text-[11px] text-text-secondary">{t('settings.scannerDegradedWarning')}</p>
            </div>
          )}
          <input
            ref={cameraRef}
            type="file"
            accept={SCANNER_IMAGE_ACCEPT}
            capture="environment"
            className="hidden"
            onChange={event => {
              appendFiles(event.target.files)
              event.target.value = ''
            }}
          />
          <input
            ref={galleryRef}
            type="file"
            accept={SCANNER_IMAGE_ACCEPT}
            multiple
            className="hidden"
            onChange={event => {
              appendFiles(event.target.files)
              event.target.value = ''
            }}
          />

          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-[10px] font-black uppercase tracking-[0.2em] text-text-muted">
                {t('scanner.photos')}
              </p>
              <p className="text-sm text-text-secondary">{stagedFiles.length}/50 {t('scanner.photos')}</p>
            </div>
            {stagedFiles.length > 0 && (
              <button
                type="button"
                onClick={requestClear}
                className="btn-ghost border-brand-red/30 px-3 py-1.5 text-xs text-brand-red hover:bg-brand-red/10"
              >
                <Trash2 size={14} />
                <span>{t('scanner.clearBatch')}</span>
              </button>
            )}
          </div>

          {mode === 'webcam' ? (
            <WebcamCapture
              onCapture={file => appendFiles([file])}
              onExit={() => setMode('staging')}
              maxReached={stagedFiles.length >= 50}
            />
          ) : stagedFiles.length > 0 ? (
            <WindowedCardGrid measureRows className="grid grid-cols-3 gap-3 sm:grid-cols-5 md:grid-cols-7" items={stagedFiles} renderItem={(item, index) => (
                <div key={item.id} className="space-y-1.5">
                  <div className="relative aspect-[2.5/3.5] overflow-hidden rounded-xl border border-white/10 bg-bg-surface">
                    <img src={item.previewUrl} alt="" className="h-full w-full object-contain" />
                    <span className="absolute bottom-1 left-1 rounded bg-black/75 px-1.5 py-0.5 text-[10px] font-bold text-white">
                      {index + 1}
                    </span>
                    <button
                      type="button"
                      onClick={() => removeFile(item.id)}
                      aria-label={t('common.remove')}
                      className="absolute right-1 top-1 grid h-6 w-6 place-items-center rounded-full bg-black/75 text-white hover:bg-brand-red"
                    >
                      <X size={13} />
                    </button>
                  </div>
                  {stagedFiles.length > 1 && canComposite && (
                    <button
                      type="button"
                      onClick={() => toggleIndividual(item.id)}
                      className={`flex w-full items-center justify-center gap-1 rounded-lg border px-1 py-1 text-[9px] font-semibold transition-colors ${
                        item.individual
                          ? 'border-brand-red/50 bg-brand-red/20 text-brand-red'
                          : 'border-white/10 bg-white/5 text-text-muted'
                      }`}
                    >
                      {item.individual && <Check size={10} />}
                      <span>{t('scanner.scanIndividually')}</span>
                    </button>
                  )}
                </div>
)} />
          ) : (
            <div className="rounded-2xl border-2 border-dashed border-white/10 py-12 text-center text-sm text-text-muted">
              {t('scanner.noPhotosStaged')}
            </div>
          )}

          {mode === 'camera-choice' && (
            <div role="group" aria-label={t('scanner.takePhotos')} className="space-y-3 rounded-2xl border border-border bg-bg-surface p-4">
              <p className="text-sm font-semibold text-text-primary">{t('scanner.takePhotos')}</p>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-2">
                  <button
                    ref={singlePhotoRef}
                    type="button"
                    disabled={stagedFiles.length >= 50}
                    onClick={() => {
                      cameraRef.current?.click()
                      setMode('staging')
                    }}
                    aria-describedby="scanner-single-photo-help"
                    className="btn-secondary flex w-full items-center justify-center gap-2"
                  >
                    <Camera size={16} />
                    <span>{t('scanner.singlePhoto')}</span>
                  </button>
                  <p id="scanner-single-photo-help" className="text-xs text-text-secondary">{t('scanner.singlePhotoDescription')}</p>
                </div>
                <div className="space-y-2">
                  <button
                    type="button"
                    onClick={() => setMode('webcam')}
                    disabled={stagedFiles.length >= 50 || !webcamSupported}
                    aria-describedby="scanner-continuous-help"
                    className="btn-secondary flex w-full items-center justify-center gap-2"
                  >
                    <Video size={16} />
                    <span>{t('scanner.continuousCapture')}</span>
                  </button>
                  <p id="scanner-continuous-help" className="text-xs text-text-secondary">
                    {t('scanner.continuousCaptureDescription')}
                    {!webcamSupported && <span className="mt-1 block">{t('scanner.webcamUnsupported')}</span>}
                  </p>
                </div>
              </div>
              <button type="button" className="btn-ghost" onClick={() => {
                setMode('staging')
                requestAnimationFrame(() => takePhotosRef.current?.focus())
              }}>{t('common.cancel')}</button>
            </div>
          )}

          {mode === 'staging' && (
          <div className="grid gap-2 sm:grid-cols-2">
            <div className="flex gap-2">
              <button
                type="button"
                ref={takePhotosRef}
                onClick={() => setMode('camera-choice')}
                disabled={stagedFiles.length >= 50}
                className="btn-secondary flex flex-1 items-center justify-center gap-2"
              >
                <Camera size={16} />
                <span>{t('scanner.takePhotos')}</span>
              </button>
              <div
                className="group relative z-20"
                onMouseEnter={() => {
                  if (window.matchMedia?.('(hover: hover) and (pointer: fine)').matches) {
                    setPhotoGuideHovered(true)
                  }
                }}
                onMouseLeave={() => setPhotoGuideHovered(false)}
              >
                <button
                  type="button"
                  onClick={event => {
                    const helpButton = event.currentTarget
                    setPhotoGuidePinned(current => {
                      if (current) requestAnimationFrame(() => helpButton.blur())
                      return !current
                    })
                  }}
                  className="btn-ghost grid h-full min-h-10 w-10 place-items-center p-0"
                  aria-label={t('scanner.photoGuide')}
                  aria-describedby="scanner-photo-guide"
                >
                  <HelpCircle size={18} />
                </button>
                <div
                  id="scanner-photo-guide"
                  role="tooltip"
                  className={`absolute bottom-12 right-0 w-72 rounded-2xl border border-border bg-bg-card p-4 shadow-xl transition-all group-focus-within:visible group-focus-within:translate-y-0 group-focus-within:opacity-100 ${
                    photoGuidePinned || photoGuideHovered
                      ? 'visible translate-y-0 opacity-100'
                      : 'invisible translate-y-1 opacity-0'
                  }`}
                >
                  <PhotoPositionGuide
                    title={t('scanner.photoGuideTitle')}
                    description={t('scanner.photoGuideDescription')}
                  />
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => galleryRef.current?.click()}
              disabled={stagedFiles.length >= 50}
              className="btn-secondary flex items-center justify-center gap-2"
            >
              <Upload size={16} />
              <span>{t('scanner.chooseFromGallery')}</span>
            </button>
          </div>
          )}

          {mode === 'staging' && stagedFiles.length > 1 && canComposite && (
            <button
              type="button"
              onClick={toggleAllIndividual}
              className="btn-ghost flex w-full items-center justify-center gap-2"
            >
              {allIndividual ? <ImagePlus size={16} /> : <Check size={16} />}
              <span>{allIndividual ? t('scanner.useAutomaticGrouping') : t('scanner.scanAllIndividually')}</span>
            </button>
          )}

          {mode === 'staging' && stagedFiles.length > 0 && (
            <>
              <ScanDestinationField
                id="unified-scanner-destination"
                binders={binderData}
                value={destinationBinderId}
                onChange={setDestinationBinderId}
                disabled={submitting}
              />

              <ScanDestinationSummary binder={destinationBinder} />
            </>
          )}

          {mode === 'staging' && (
            <button
              type="button"
              onClick={startScanning}
              disabled={!stagedFiles.length || submitting}
              className="btn-primary flex w-full items-center justify-center gap-2 py-3"
            >
              {submitting ? <Loader2 size={16} className="animate-spin" /> : <ImagePlus size={16} />}
              <span>{submitting ? t('scanner.submittingBatch') : t('scanner.startScanning')}</span>
            </button>
          )}
        </div>
      </Modal>

      <ConfirmDialog
        isOpen={Boolean(confirmation)}
        onClose={() => setConfirmation(null)}
        onConfirm={confirmDiscard}
        title={confirmation === 'clear' ? t('scanner.clearBatch') : t('scanner.title')}
        message={confirmation === 'clear' ? t('scanner.clearBatchConfirm') : t('scanner.discardStagedConfirm')}
        confirmLabel={confirmation === 'clear' ? t('scanner.clearBatch') : t('scanner.discardAndClose')}
        cancelLabel={t('common.cancel')}
        destructive
      />
    </>
  )
}
