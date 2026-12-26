import { GroupedList } from '../parts/GroupedList'
import { Progress } from '../parts/Progress'
import type { Review } from './api'
import './Review.css'
import { counts, sections } from './state'

interface Props {
  review: Review
  /** the open screen, or null for the closed comments */
  current: string | null
  onOpen: (story: string | null) => void
}

/** All screens of a round, and how far the owner is. */
export function ScreenList({ review, current, onOpen }: Props) {
  return (
    <nav className="screen-list" aria-label="Screens">
      <header>
        <div className="title">Review of {review.branch}</div>
        <div className="round"><span>Round {review.round} ·</span><Progress {...counts(review)} /></div>
      </header>
      <div className="screens">
        <GroupedList sections={sections(review)} current={current} onOpen={onOpen} />
        {review.closed.length > 0 && (
          <button type="button" className="closed" aria-current={current === null || undefined} onClick={() => onOpen(null)}>
            Closed comments · {review.closed.length}
          </button>
        )}
      </div>
    </nav>
  )
}
