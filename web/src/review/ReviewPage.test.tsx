import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import { Outdated, Over, type Answer, type Pair, type Review, type ReviewSource } from './api'
import { ReviewPage } from './ReviewPage'
import { answered, approved, commented, firstRound, secondRound, source } from './made-up'
import { withAnswer } from './state'

beforeEach(() => localStorage.clear())

/** Opens the page on a server that remembers its answers, as the real one does. */
async function open(review: Review, more: Partial<ReviewSource> = {}) {
  let now = review
  const saved: [string[], Answer | null][] = []
  const server = source(review, {
    load: async () => now,
    answer: async (screens: Pair[], answer: Answer | null) => {
      saved.push([screens.map(s => s.story), answer])
      now = withAnswer(now, screens, answer)
    },
    ...more,
  })
  const page = render(<ReviewPage source={server} />)
  await screen.findByRole('navigation')
  return { saved, server, ...page }
}

const title = () => screen.getByRole('main').querySelector('.title')!.textContent
const field = () => screen.getByPlaceholderText<HTMLTextAreaElement>('Comment…')
const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>('button', { name })
const click = (name: string | RegExp) => userEvent.click(button(name))
const openScreen = (name: string) => userEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: new RegExp(name) }))
const everything = answered(firstRound, Object.fromEntries(firstRound.screens.map(s => [s.story, s.answer ?? approved])))

test('it opens the first open screen, and approving opens the next', async () => {
  const { saved } = await open(firstRound)
  expect(title()).toBe('Sidebar › Empty')
  expect(screen.getByText('1 of 6')).toBeTruthy()
  await click('Approve')
  expect(saved).toEqual([[['sidebar--empty'], approved]])
  expect(title()).toBe('Progress › Paused')
  expect(screen.getByText('3 of 6')).toBeTruthy() // the progress
})

test('Enter approves with an empty field and comments with a filled one', async () => {
  const { saved } = await open(firstRound)
  await userEvent.type(field(), '{Enter}')
  await userEvent.type(field(), ' too dark {Enter}')
  expect(saved).toEqual([[['sidebar--empty'], approved], [['progress--paused'], commented('too dark')]])
  expect(title()).toBe('Sidebar › Compact')
  expect(field().value).toBe('')
})

test('with a comment in the field, nothing approves the screen by accident', async () => {
  await open(firstRound)
  await userEvent.type(field(), 'too dark')
  expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
  expect(button('Comment')).toBeTruthy()
})

test('a comment on the whole group answers all its screens', async () => {
  const { saved } = await open(firstRound)
  await openScreen('Channel open')
  expect(button('Comment on the whole group').disabled).toBe(true)
  await userEvent.type(field(), 'too dark')
  await click('Comment on the whole group')
  expect(saved).toEqual([[['button--primary', 'frame--channel-open', 'frame--thread-open'], commented('too dark', 'Accent colour changed')]])
  await openScreen('Button › Primary')
  expect(screen.getByText('You commented on the whole group.')).toBeTruthy()
  expect(field().value).toBe('too dark')
})

test('a screen without a cause has no group to comment on', async () => {
  await open(firstRound)
  await openScreen('Paused')
  expect(screen.queryByRole('button', { name: 'Comment on the whole group' })).toBeNull()
})

test('approving all that is open leaves the other answers alone', async () => {
  const last = answered(firstRound, { 'sidebar--empty': commented('why?'), 'progress--paused': approved })
  const { saved } = await open(last)
  await click('Approve all open (2)')
  expect(saved).toEqual([[['sidebar--compact', 'frame--channel-open'], approved]])
  expect(button('Approve all open (0)').disabled).toBe(true)
})

test('the open screens of a group can be approved together', async () => {
  const review = { ...firstRound, screens: firstRound.screens.map(s => s.story === 'button--primary' ? { ...s, answer: null } : s) }
  const { saved } = await open(review)
  await openScreen('Channel open')
  await click("Approve the group's open screens (2)")
  expect(saved).toEqual([[['button--primary', 'frame--channel-open'], approved]])
})

test('an answer can be changed and taken back until Done', async () => {
  const { saved } = await open(firstRound)
  await openScreen('Thread open')
  expect(field().value).toBe('The button is too dark next to the thread.')
  await userEvent.clear(field())
  await click('Approve')
  await openScreen('Thread open')
  await click('Take back')
  expect(saved).toEqual([[['frame--thread-open'], approved], [['frame--thread-open'], null]])
  expect(title()).toBe('Frame › Thread open')
  expect(screen.queryByText('You approved this.')).toBeNull()
})

test('a comment that is taken back is still in the field', async () => {
  await open(firstRound)
  await openScreen('Thread open')
  await click('Take back')
  expect(field().value).toBe('The button is too dark next to the thread.')
})

test('Done is off while a screen is open, and then ends the round', async () => {
  const done = vi.fn(async () => null)
  const last = { ...everything, screens: everything.screens.map(s => s.story === 'sidebar--empty' ? { ...s, answer: null } : s) }
  await open(last, { done })
  expect(button('Done').disabled).toBe(true)
  await click('Approve')
  await click('Done')
  expect(done).toHaveBeenCalledTimes(1)
  expect(await screen.findByText('Done. You can close this page.')).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})

test('Done opens a comment that was typed and never sent', async () => {
  const done = vi.fn(async () => null)
  await open(everything, { done })
  await openScreen('Compact')
  await userEvent.type(field(), 'keep it')
  await openScreen('Empty')
  await click('Done')
  expect(done).not.toHaveBeenCalled()
  expect(title()).toBe('Sidebar › Compact')
  expect(screen.getByRole('alert').textContent).toContain("This comment isn't sent yet.")
})

test('Done opens a comment whose field was emptied while it is still saved', async () => {
  const done = vi.fn(async () => null)
  const answer = vi.fn<ReviewSource['answer']>().mockRejectedValueOnce(new Error('no connection')).mockResolvedValue()
  await open(everything, { done, answer })
  await openScreen('Thread open')
  await userEvent.clear(field())
  await click('Approve')
  await openScreen('Empty')
  await click('Done')
  expect(done).not.toHaveBeenCalled()
  expect(title()).toBe('Frame › Thread open')
  expect(screen.getByRole('alert').textContent).toBe('The field is empty, but your comment is still saved. Approve the screen, or write the comment again.')
  await click('Approve')
  await click('Done')
  expect(done).toHaveBeenCalledTimes(1)
})

test('Done shows a reopened comment whose field was emptied', async () => {
  const done = vi.fn(async () => null)
  await open({ ...secondRound, screens: [] }, { done })
  const [first] = screen.getAllByPlaceholderText<HTMLTextAreaElement>('New comment…')
  await userEvent.type(first!, 'still too dark{Enter}')
  await userEvent.clear(first!)
  await click('Done')
  expect(done).not.toHaveBeenCalled()
  expect(screen.getByRole('alert').textContent).toBe('The field is empty, but your comment is still saved. Take it back, or write it again.')
  await click('Take back')
  await click('Done')
  expect(done).toHaveBeenCalledTimes(1)
})

test('a field that was emptied before the whole group was commented on does not hold up Done', async () => {
  const done = vi.fn(async () => null)
  await open(everything, { done })
  await openScreen('Button › Primary')
  await userEvent.type(field(), 'too')
  await userEvent.clear(field())
  await openScreen('Channel open')
  await userEvent.type(field(), 'too dark')
  await click('Comment on the whole group')
  await click('Done')
  expect(done).toHaveBeenCalledTimes(1)
})

test('when something is open after all, Done shows it', async () => {
  let review = everything
  await open(everything, { load: async () => review, done: async () => ({ open: ['sidebar--compact'] }) })
  review = { ...everything, screens: everything.screens.map(s => s.story === 'sidebar--compact' ? { ...s, answer: null } : s) }
  await click('Done')
  expect(await screen.findByText(/still open/)).toBeTruthy()
  expect(title()).toBe('Sidebar › Compact')
  expect(button('Done').disabled).toBe(true)
})

test('when Done does not get through, it can be tried again', async () => {
  const done = vi.fn<ReviewSource['done']>().mockRejectedValueOnce(new Error()).mockResolvedValue(null)
  await open(everything, { done })
  await click('Done')
  // the server ends once it's done, so when only its answer was lost, no other try can succeed
  expect(screen.getByRole('alert').textContent).toContain('the review may already be done')
  expect(screen.getByRole('alert').textContent).toContain('look in the session')
  await click('Try again')
  expect(await screen.findByText('Done. You can close this page.')).toBeTruthy()
})

test('a finished round only says so', async () => {
  render(<ReviewPage source={source({ ...firstRound, finished: true })} />)
  expect(await screen.findByText('Done. You can close this page.')).toBeTruthy()
})

test('a failed save says so, keeps the answer and can be tried again', async () => {
  const answer = vi.fn<ReviewSource['answer']>().mockRejectedValueOnce(new Error('no connection')).mockResolvedValue()
  await open(firstRound, { answer })
  await userEvent.type(field(), 'too dark{Enter}')
  expect(screen.getByRole('alert').textContent).toContain('Not saved. Your answer is still here, try again.')
  expect(title()).toBe('Sidebar › Empty')
  expect(field().value).toBe('too dark')
  await click('Try again')
  expect(answer.mock.calls[1]).toEqual(answer.mock.calls[0])
  expect(title()).toBe('Progress › Paused')
  expect(screen.queryByRole('alert')).toBeNull()
})

test('when the pictures have changed, it says so, and loading again keeps what was typed', async () => {
  let review = firstRound
  await open(firstRound, { load: async () => review, answer: async () => { throw new Outdated() } })
  await userEvent.type(field(), 'too dark{Enter}')
  expect(screen.getByRole('alert').textContent).toContain('Not saved. The pictures have changed since this page was loaded.')
  review = { ...firstRound, screens: firstRound.screens.map(s => ({ ...s, reason: 'It is another picture now.' })) }
  await click('Load again')
  expect(await screen.findByText('It is another picture now.')).toBeTruthy()
  expect(field().value).toBe('too dark')
})

test('an answer to a round that is already done says so, and offers no other try', async () => {
  await open(firstRound, { answer: async () => { throw new Over() } })
  await userEvent.type(field(), 'too dark{Enter}')
  expect(screen.getByRole('alert').textContent).toBe('Not saved. This round is already done.')
  expect(field().value).toBe('too dark')
})

test('what was typed and not sent is there again after a reload, for its screen and round only', async () => {
  const { unmount, saved } = await open(firstRound)
  await userEvent.type(field(), 'too da')
  unmount()
  const second = await open(firstRound)
  expect(field().value).toBe('too da')
  await openScreen('Paused')
  expect(field().value).toBe('')
  second.unmount()
  const third = await open({ ...firstRound, round: 2 })
  expect(field().value).toBe('')
  third.unmount()
  await open({ ...firstRound, branch: 'another' })
  expect(field().value).toBe('')
  expect(saved).toEqual([])
})

test('a comment that was sent is not kept as unsent', async () => {
  const { unmount } = await open(firstRound)
  await userEvent.type(field(), 'too dark{Enter}')
  expect(localStorage).toHaveLength(0)
  unmount()
})

/** An answer that takes until `finish` or `fail` is called. */
function slow() {
  const waiting: { finish: () => void, fail: () => void }[] = []
  const answer = vi.fn<ReviewSource['answer']>(() => new Promise<void>((resolve, reject) => {
    waiting.push({ finish: resolve, fail: () => reject(new Error('no connection')) })
  }))
  return { answer, finish: () => act(async () => waiting.shift()!.finish()), fail: () => act(async () => waiting.shift()!.fail()) }
}

test('what is typed while a comment is being saved stays, on the same screen', async () => {
  const { answer, finish } = slow()
  const { unmount } = await open(firstRound, { answer })
  await userEvent.type(field(), 'too dark{Enter}')
  await userEvent.type(field(), ' and too wide')
  await finish()
  expect(answer.mock.calls[0]![1]).toEqual(commented('too dark'))
  expect(title()).toBe('Sidebar › Empty')
  expect(screen.getByText('You commented on this.')).toBeTruthy()
  expect(field().value).toBe('too dark and too wide')
  unmount()
  await open(firstRound)
  expect(field().value).toBe('too dark and too wide')
})

test('what is typed while a save fails is still there after trying again', async () => {
  const { answer, fail, finish } = slow()
  await open(firstRound, { answer })
  await userEvent.type(field(), 'too dark{Enter}')
  await userEvent.type(field(), ' and too wide')
  await fail()
  await click('Try again')
  await finish()
  expect(title()).toBe('Sidebar › Empty')
  expect(field().value).toBe('too dark and too wide')
})

test('what is typed while a closed comment is being reopened stays', async () => {
  const { answer, finish } = slow()
  await open(secondRound, { answer })
  await click(/Closed comments/)
  const [first] = screen.getAllByPlaceholderText<HTMLTextAreaElement>('New comment…')
  await userEvent.type(first!, 'still too dark{Enter}')
  await userEvent.type(first!, ' and too wide')
  await finish()
  expect(screen.getByText('You reopened this.')).toBeTruthy()
  expect(first!.value).toBe('still too dark and too wide')
})

test('a new and a removed screen say which picture is missing', async () => {
  await open(firstRound)
  await openScreen('Paused')
  expect(screen.getByText('New, so there is no picture from before.')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'What differs' })).toBeNull()
  expect(screen.getByRole('link', { name: 'open the live story' })).toBeTruthy()
  await openScreen('Compact')
  expect(screen.getByText('Removed, so there is no picture from now.')).toBeTruthy()
  expect(screen.queryByRole('link', { name: 'open the live story' })).toBeNull()
})

test('HTML in a reason and in a comment is shown as written', async () => {
  const html = '<img src=x onerror=alert(1)>'
  const [one] = secondRound.screens
  await open({
    ...secondRound,
    screens: [{ ...one!, reason: `reason ${html}`, group: `group ${html}`, earlier: { comment: `earlier ${html}`, picture: null } }],
    closed: [{ ...secondRound.closed[0]!, comment: `closed ${html}`, outcome: `outcome ${html}` }],
  })
  expect(screen.getByText(`reason ${html}`)).toBeTruthy()
  expect(screen.getByText(`earlier ${html}`)).toBeTruthy()
  expect(screen.getAllByText(new RegExp(`group ${html.replace(/[()]/g, '\\$&')}`))).not.toHaveLength(0)
  await click(/Closed comments/)
  expect(screen.getByText(`closed ${html}`)).toBeTruthy()
  expect(screen.getByText(`outcome ${html}`)).toBeTruthy()
  expect(document.querySelector('img[src=x]')).toBeNull()
})

test('only a screen with an earlier picture can be compared with it', async () => {
  const { unmount } = await open(firstRound)
  expect(screen.queryByRole('button', { name: 'Since your comment' })).toBeNull()
  unmount()
  await open(secondRound)
  expect(screen.getByText('Why is this brown? It has to be green like everywhere else.')).toBeTruthy()
  await click('Since your comment')
  expect(screen.getByRole('img', { name: 'When you commented' })).toBeTruthy()
  expect(screen.queryByRole('img', { name: 'Before' })).toBeNull()
})

test('a closed comment needs no answer, and can be reopened with a new one', async () => {
  const { saved } = await open(answered(secondRound, { 'sidebar--empty': approved }))
  expect(button('Done').disabled).toBe(false)
  await click(/Closed comments/)
  const [first] = screen.getAllByRole('article')
  expect(within(first!).getByText(/Nothing was changed/)).toBeTruthy()
  expect(within(first!).queryByRole('button', { name: 'Approve' })).toBeNull()
  await userEvent.type(within(first!).getByPlaceholderText('New comment…'), 'still too dark{Enter}')
  expect(saved).toEqual([[['frame--thread-open', 'frame--channel-open'], commented('still too dark')]])
  expect(within(first!).getByText('You reopened this.')).toBeTruthy()
  await userEvent.click(within(first!).getByRole('button', { name: 'Take back' }))
  expect(saved[1]).toEqual([['frame--thread-open', 'frame--channel-open'], null])
})

test('a round with nothing but closed comments shows them, and can be done', async () => {
  await open({ ...secondRound, screens: [] })
  expect(screen.getAllByRole('article')).toHaveLength(2)
  expect(button('Done').disabled).toBe(false)
})

test('a review that cannot be loaded can be tried again', async () => {
  const load = vi.fn<ReviewSource['load']>().mockRejectedValueOnce(new Error()).mockResolvedValue(firstRound)
  render(<ReviewPage source={source(firstRound, { load })} />)
  await userEvent.click(await screen.findByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('navigation')).toBeTruthy()
})
