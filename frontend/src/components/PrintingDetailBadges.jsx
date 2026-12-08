import Badge from './ui/Badge'
import { printingDetailValues, printingDetailLabel } from '../utils/printingDetails'
import PrintingEffectSparkle from './PrintingEffectSparkle'

export default function PrintingDetailBadges({ details, limit = null, className = '' }) {
  const values = printingDetailValues(details)
  if (!values.length) return null
  const visible = limit == null ? values : values.slice(0, limit)
  const hiddenCount = values.length - visible.length
  return (
    <div className={`flex min-w-0 flex-wrap gap-1 ${className}`.trim()}>
      {visible.map(value => <Badge key={value} variant="blue" size="sm">{value.startsWith('@holo/') ? <span className="inline-flex items-center gap-1" data-printing-effect={value.slice(6)}>{printingDetailLabel(value)}<PrintingEffectSparkle /></span> : printingDetailLabel(value)}</Badge>)}
      {hiddenCount > 0 && <Badge variant="gray" size="sm">+{hiddenCount}</Badge>}
    </div>
  )
}
