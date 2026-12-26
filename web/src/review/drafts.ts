import { useRef, useState } from 'react'
import type { Review } from './api'

/**
 * What the owner has typed and not sent, by story, or by the first story of a closed comment. It's kept in the browser, so
 * that it survives a reload. `write` with `null` forgets it. `latest` also knows what was typed after `drafts` was drawn.
 */
export function useDrafts({ branch, round, screens, closed }: Review): {
  drafts: Record<string, string>
  write: (story: string, text: string | null) => void
  latest: (story: string) => string | undefined
} {
  const key = (story: string) => `review:${branch}:${round}:${story}`
  const [drafts, setDrafts] = useState(() => {
    const stories = [...screens, ...closed.flatMap(({ screens }) => screens)].map(({ story }) => story)
    return Object.fromEntries(stories.flatMap(story => {
      const text = localStorage.getItem(key(story))
      return text === null ? [] : [[story, text]]
    }))
  })
  const now = useRef(drafts)
  const write = (story: string, text: string | null) => {
    if (text === null) localStorage.removeItem(key(story))
    else localStorage.setItem(key(story), text)
    const next = { ...now.current }
    if (text === null) delete next[story]
    else next[story] = text
    now.current = next
    setDrafts(next)
  }
  return { drafts, write, latest: story => now.current[story] }
}
