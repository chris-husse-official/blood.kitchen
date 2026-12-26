import type { ReactNode } from 'react'
import './Frame.css'

/** What is opened next to a page, such as a thread or a ticket. */
export function SidePane({ title, onClose, children }: { title: string, onClose: () => void, children: ReactNode }) {
  return (
    <aside className="side-pane" aria-label={title}>
      <header className="pane-head">
        <div className="title">{title}</div>
        <button type="button" className="close" onClick={onClose} aria-label="Close">✕</button>
      </header>
      <div className="pane-body">{children}</div>
    </aside>
  )
}
