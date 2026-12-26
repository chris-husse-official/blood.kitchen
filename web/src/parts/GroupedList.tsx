import type { ReactNode } from 'react'
import './GroupedList.css'

interface Item {
  id: string
  label: string
  /** a sign in front of it, such as its state */
  mark: ReactNode
}

export interface Section {
  /** the number of its items is written behind it */
  title: string
  tone?: 'warning'
  /** items that belong together. Without a title they stand alone */
  groups: { title: string | null, items: Item[] }[]
}

interface Props {
  sections: Section[]
  current: string | null
  onOpen: (id: string) => void
}

export function GroupedList({ sections, current, onOpen }: Props) {
  return (
    <div className="grouped-list">
      {sections.map(({ title, tone, groups }) => (
        <section key={title} aria-label={title} className={tone}>
          <h2>{title} · {groups.reduce((count, group) => count + group.items.length, 0)}</h2>
          {groups.map((group, i) => (
            <div key={i} className="group">
              {group.title !== null && <h3>{group.title}</h3>}
              {group.items.map(item => (
                <button key={item.id} type="button" aria-current={item.id === current || undefined} onClick={() => onOpen(item.id)}>
                  <span className="mark">{item.mark}</span><span className="label">{item.label}</span>
                </button>
              ))}
            </div>
          ))}
        </section>
      ))}
    </div>
  )
}
