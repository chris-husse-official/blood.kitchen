import type { KeyboardEvent } from 'react'
import './TextField.css'

interface Props {
  value: string
  onChange: (value: string) => void
  /** Enter was pressed. Shift+Enter starts a new line. Without this, Enter does too */
  onEnter?: () => void
  placeholder: string
  disabled?: boolean
}

/** A field for text that grows with its lines. */
export function TextField({ value, onChange, onEnter, placeholder, disabled = false }: Props) {
  const onKeyDown = (event: KeyboardEvent) => {
    if (!onEnter || event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    if (!event.repeat) onEnter() // held down, it would also answer what comes next
  }
  return (
    <textarea className="text-field" rows={1} value={value} placeholder={placeholder} aria-label={placeholder} disabled={disabled}
      onChange={event => onChange(event.target.value)} onKeyDown={onKeyDown} />
  )
}
