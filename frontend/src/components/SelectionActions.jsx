import { createElement } from 'react'
import { CheckSquare } from 'lucide-react'

export function SelectionToggle({ label, disabled, onClick }) {
  return <button type="button" className="btn-ghost text-sm" disabled={disabled} onClick={onClick}><CheckSquare size={16} />{label}</button>
}

// Shared header/bottom action placement for binders, collections and set cards.
export default function SelectionActions({ active, label, status, role = 'region', enterMotion = false, children, defaultActions }) {
  if (!active) return defaultActions
  // Keep the original binder's flat child positions. Nesting children in a
  // fragment remounts every action and prevents the existing CSS transitions.
  const actions = Array.isArray(children) ? children : [children]
  return createElement('div', {
    className: `${enterMotion ? 'selection-actions-enter ' : ''}fixed bottom-[calc(5rem+env(safe-area-inset-bottom))] left-3 right-3 z-40 flex flex-wrap items-center gap-2 rounded-xl border border-border bg-bg-surface/95 p-3 shadow-xl backdrop-blur lg:static lg:ml-auto lg:rounded-none lg:border-0 lg:bg-transparent lg:p-0 lg:shadow-none lg:backdrop-blur-none`,
    role,
    'aria-label': label,
  }, <span className="mr-auto text-sm font-medium" aria-live="polite">{status}</span>, ...actions)
}
