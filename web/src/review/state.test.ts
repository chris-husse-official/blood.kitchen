import { expect, test } from 'vitest'
import { approved, commented, firstRound } from './made-up'
import { counts, groupOf, nextOpen, openIn, sections, withAnswer } from './state'

const none = { ...firstRound, screens: firstRound.screens.map(screen => ({ ...screen, answer: null })) }
const all = { ...none, screens: none.screens.map(screen => ({ ...screen, answer: approved })) }
const stories = (screens: { story: string }[]) => screens.map(screen => screen.story)

test('unexpected screens come first, groups have their cause, and a screen without one stands alone', () => {
  expect(sections(firstRound).map(({ title, tone, groups }) => [title, tone, groups.map(g => [g.title, g.items.map(i => `${i.mark} ${i.label}`)])])).toEqual([
    ['Unexpected', 'warning', [['No reason found', ['❗ Sidebar › Empty']]]],
    ['Expected', undefined, [
      [null, ['○ Progress › Paused']],
      [null, ['○ Sidebar › Compact']],
      ['Accent colour changed', ['✅ Button › Primary', '○ Frame › Channel open', '💬 Frame › Thread open']],
    ]],
  ])
})

test('a bucket without screens has no section', () => {
  expect(sections({ ...firstRound, screens: firstRound.screens.filter(s => s.bucket === 'expected') }).map(s => s.title)).toEqual(['Expected'])
})

test('the next open screen is the next one in the list, from the top again after the end', () => {
  expect(nextOpen(firstRound, 'sidebar--empty')).toBe('progress--paused')
  expect(nextOpen(firstRound, 'sidebar--compact')).toBe('frame--channel-open')
  expect(nextOpen(firstRound, 'frame--channel-open')).toBe('sidebar--empty')
})

test('with nothing else open there is no next one', () => {
  expect(nextOpen(all, 'button--primary')).toBeNull()
  const last = { ...all, screens: all.screens.map(s => s.story === 'sidebar--empty' ? { ...s, answer: null } : s) }
  expect(nextOpen(last, 'button--primary')).toBe('sidebar--empty')
  expect(nextOpen(last, 'sidebar--empty')).toBeNull()
})

test('open screens are counted in all and in a group', () => {
  expect(stories(openIn(firstRound))).toEqual(['sidebar--empty', 'progress--paused', 'sidebar--compact', 'frame--channel-open'])
  expect(stories(openIn(firstRound, { bucket: 'expected', group: 'Accent colour changed' }))).toEqual(['frame--channel-open'])
  expect(counts(firstRound)).toEqual({ done: 2, total: 6 })
})

test('the same cause among the unexpected ones is another group', () => {
  const same = { ...none, screens: none.screens.map(s => ({ ...s, group: 'Accent colour changed' })) }
  expect(stories(groupOf(same, { bucket: 'unexpected', group: 'Accent colour changed' }))).toEqual(['sidebar--empty'])
})

test('an answer reaches its screens, or the closed comment they belong to', () => {
  const closed = { screens: [{ story: 'x', before: null, after: null }], comment: 'why?', outcome: 'done', answer: null }
  const review = { ...none, closed: [closed] }
  const again = commented('still wrong')
  expect(withAnswer(review, closed.screens, again).closed[0]!.answer).toEqual(again)
  const changed = withAnswer(review, [none.screens[0]!], again)
  expect(changed.screens.map(s => s.answer)).toEqual([again, null, null, null, null, null])
  expect(changed.closed[0]!.answer).toBeNull()
})
