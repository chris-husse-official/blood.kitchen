import type { ReactNode } from 'react'
import './Button.css'

interface Props {
  /** `main` is the one that most people want */
  kind?: 'main' | 'plain'
  disabled?: boolean
  onClick: () => void
  children: ReactNode
}

export function Button({ kind = 'plain', disabled = false, onClick, children }: Props) {
  return <button type="button" className={`button ${kind}`} disabled={disabled} onClick={onClick}>{children}</button>
}
