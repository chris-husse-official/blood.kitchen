// What follows from a review, without the page and without the server.
import type { Section } from '../parts/GroupedList'
import type { Answer, Pair, Review, Screen } from './api'

/** Screens with the same cause in the same bucket. A Screen names its own. */
export type Group = Pick<Screen, 'bucket' | 'group'>

const BUCKETS = [{ bucket: 'unexpected', title: 'Unexpected', tone: 'warning' }, { bucket: 'expected', title: 'Expected' }] as const

/** The groups of a bucket. Screens without a cause come first, each alone, so that they don't seem to belong to the group above. */
function groupsOf(review: Review, bucket: Screen['bucket']): { title: string | null, screens: Screen[] }[] {
  const screens = review.screens.filter(screen => screen.bucket === bucket)
  const causes = [...new Set(screens.map(screen => screen.group))].filter(group => group !== null)
  return [
    ...screens.filter(screen => screen.group === null).map(screen => ({ title: null, screens: [screen] })),
    ...causes.map(title => ({ title, screens: groupOf(review, { bucket, group: title }) })),
  ]
}

function markOf({ answer, bucket }: Screen): string {
  if (answer) return answer.answer === 'approved' ? '✅' : '💬'
  return bucket === 'unexpected' ? '❗' : '○'
}

/** The list of screens. */
export function sections(review: Review): Section[] {
  return BUCKETS.map(({ bucket, ...section }) => ({
    ...section,
    groups: groupsOf(review, bucket).map(({ title, screens }) => ({
      title, items: screens.map(screen => ({ id: screen.story, label: screen.title, mark: markOf(screen) })),
    })),
  })).filter(section => section.groups.length > 0)
}

/** All screens, in the order of the list. */
export function inOrder(review: Review): Screen[] {
  return BUCKETS.flatMap(({ bucket }) => groupsOf(review, bucket).flatMap(group => group.screens))
}

export function groupOf(review: Review, { bucket, group }: Group): Screen[] {
  return review.screens.filter(screen => group !== null && screen.bucket === bucket && screen.group === group)
}

/** The screens without an answer, of this group or of all. */
export function openIn(review: Review, group?: Group): Screen[] {
  return (group ? groupOf(review, group) : inOrder(review)).filter(screen => !screen.answer)
}

/** The next open screen in the list, which starts again at its end. */
export function nextOpen(review: Review, after: string): string | null {
  const screens = inOrder(review)
  const at = screens.findIndex(screen => screen.story === after)
  return [...screens.slice(at + 1), ...screens.slice(0, Math.max(at, 0))].find(screen => !screen.answer)?.story ?? null
}

export function counts(review: Review): { done: number, total: number } {
  const total = review.screens.length
  return { done: total - openIn(review).length, total }
}

/** The review after this answer to these screens was saved. */
export function withAnswer(review: Review, screens: Pair[], answer: Answer | null): Review {
  const stories = new Set(screens.map(screen => screen.story))
  return {
    ...review,
    screens: review.screens.map(screen => stories.has(screen.story) ? { ...screen, answer } : screen),
    closed: review.closed.map(closed => closed.screens.some(screen => stories.has(screen.story)) ? { ...closed, answer } : closed),
  }
}
