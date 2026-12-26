import type { ReactNode } from 'react'
import './Frame.css'

interface Props {
  sidebar: ReactNode
  /** the page: usually a `pane-head` and a `pane-body` */
  children: ReactNode
  /** the side pane, when something is opened next to the page */
  side?: ReactNode
}

export function Frame({ sidebar, children, side }: Props) {
  return <div className="frame">{sidebar}<main>{children}</main>{side}</div>
}
