import { useCallback, useEffect, useRef, useState } from 'react'
import '../frame/Frame.css'
import { Button } from '../parts/Button'
import { Outdated, Over, type Answer, type Pair, type Review, type ReviewSource } from './api'
import { ClosedComments } from './ClosedComments'
import { useDrafts } from './drafts'
import './Review.css'
import { ScreenList } from './ScreenList'
import { ScreenView } from './ScreenView'
import { groupOf, inOrder, nextOpen, openIn, withAnswer } from './state'

/** The owner looks at every changed screen of a branch, and approves it or comments on it. */
export function ReviewPage({ source }: { source: ReviewSource }) {
  const [loaded, setLoaded] = useState<{ review: Review, time: number, notice?: string } | 'failed' | null>(null)
  const load = useCallback((notice?: string) => source.load().then(
    review => setLoaded(last => ({ review, notice, time: last && last !== 'failed' ? last.time + 1 : 0 })),
    () => setLoaded('failed'),
  ), [source])
  useEffect(() => { void load() }, [load])

  if (loaded === null) return <div className="review-message">Loading…</div>
  if (loaded === 'failed') {
    return <div className="review-message"><p>The review can't be loaded.</p><Button onClick={() => void load()}>Try again</Button></div>
  }
  return <Round key={loaded.time} source={source} loaded={loaded.review} notice={loaded.notice} onLoad={load} />
}

interface Problem { text: string, action?: { label: string, run: () => void } }

interface RoundProps {
  source: ReviewSource
  loaded: Review
  /** why it was loaded again */
  notice?: string
  onLoad: (notice?: string) => Promise<void>
}

function Round({ source, loaded, notice, onLoad }: RoundProps) {
  const [review, setReview] = useState(loaded)
  const [current, setCurrent] = useState(() => (openIn(loaded)[0] ?? inOrder(loaded)[0])?.story ?? null) // null: the closed comments
  const [problem, setProblem] = useState<Problem | null>(notice ? { text: notice } : null)
  const { drafts, write: setDraft, latest } = useDrafts(loaded)
  const busy = useRef(false)

  if (review.finished) return <div className="review-message">Done. You can close this page.</div>

  const screens = inOrder(review)
  const screen = screens.find(({ story }) => story === current)
  const open = openIn(review)

  const show = (story: string | null) => {
    setCurrent(story)
    setProblem(null)
  }
  const type = (story: string, text: string) => {
    setDraft(story, text)
    setProblem(null)
  }

  /** Does one thing at a time, so that a second click can't answer a screen that the owner hasn't seen yet. */
  const once = async (work: () => Promise<void>) => {
    if (busy.current) return
    busy.current = true
    setProblem(null)
    await work().finally(() => { busy.current = false })
  }

  /**
   * Saves an answer. Only after that, what was typed for `from` is forgotten, and so are emptied fields of the answered screens.
   * What was typed in the meantime isn't part of the answer, so it stays, and so does its screen.
   */
  const save = (screens: Pair[], answer: Answer | null, from?: string): Promise<void> => once(async () => {
    try {
      await source.answer(screens, answer)
    } catch (failed) {
      if (failed instanceof Over) return setProblem({ text: 'Not saved. This round is already done.' })
      return setProblem(failed instanceof Outdated
        ? { text: 'Not saved. The pictures have changed since this page was loaded.', action: { label: 'Load again', run: () => void onLoad() } }
        : { text: 'Not saved. Your answer is still here, try again.', action: { label: 'Try again', run: () => void save(screens, answer, from) } })
    }
    const next = withAnswer(review, screens, answer)
    setReview(next)
    // `drafts` is from when the answer was given, also when this is another try
    const typedSince = (story: string) => latest(story) !== drafts[story]
    const stays = current !== null && typedSince(current)
    for (const { story } of screens) {
      if ((story === from || drafts[story]?.trim() === '') && !typedSince(story)) setDraft(story, null)
    }
    if (answer && current !== null && !stays && screens.some(({ story }) => story === current)) {
      // unless another one was opened in the meantime
      setCurrent(now => now === current ? nextOpen(next, current) ?? current : now)
    }
  })

  const takeBack = async (screens: Pair[], story: string, answer: Answer) => {
    if (answer.comment && drafts[story] === undefined) setDraft(story, answer.comment)
    await save(screens, null)
  }

  const done = (): Promise<void> => once(async () => {
    const unsent = (story: string, answer: Answer | null) => {
      const text = drafts[story]?.trim()
      return text !== undefined && text !== (answer?.comment ?? '')
    }
    const screen = screens.find(({ story, answer }) => unsent(story, answer))
    const closed = review.closed.find(({ screens, answer }) => unsent(screens[0]!.story, answer))
    const story = screen?.story ?? closed?.screens[0]!.story
    if (story !== undefined) {
      setCurrent(screen?.story ?? null)
      if (drafts[story]?.trim()) return setProblem({ text: "This comment isn't sent yet. Send it, or empty the field." })
      return setProblem({
        text: `The field is empty, but your comment is still saved. ${screen ? 'Approve the screen, or write the comment again.' : 'Take it back, or write it again.'}`,
      })
    }
    try {
      if (await source.done()) await onLoad("Something is still open, so this round isn't done yet.")
      else setReview({ ...review, finished: true })
    } catch { // the server ends once it's done, so when only its answer was lost, every other try fails too
      setProblem({ text: "No answer came back. Your answers are saved. Try again, or look in the session: the review may already be done.", action: { label: 'Try again', run: () => void done() } })
    }
  })

  return (
    <div className="review">
      <ScreenList review={review} current={current} onOpen={show} />
      <main>
        <header className="pane-head">
          <div>
            <div className="title">{screen ? screen.title : 'Closed comments'}</div>
            <div className="position">{screen ? `${screens.indexOf(screen) + 1} of ${screens.length}` : 'They need no answer'}</div>
          </div>
          <div className="actions">
            <Button disabled={!open.length} onClick={() => void save(open, { answer: 'approved', comment: '', group: null })}>Approve all open ({open.length})</Button>
            <Button kind="main" disabled={open.length > 0} onClick={() => void done()}>Done</Button>
          </div>
        </header>
        {problem && (
          <div className="problem" role="alert">
            <span>{problem.text}</span>
            {problem.action && <Button onClick={problem.action.run}>{problem.action.label}</Button>}
          </div>
        )}
        {screen
          ? <ScreenView screen={screen} source={source} openInGroup={openIn(review, screen).length} text={drafts[screen.story] ?? screen.answer?.comment ?? ''}
              onText={text => type(screen.story, text)}
              onAnswer={answer => void save(answer.group === null ? [screen] : groupOf(review, screen), answer, screen.story)}
              onApproveGroup={() => void save(openIn(review, screen), { answer: 'approved', comment: '', group: null })}
              onTakeBack={answer => void takeBack([screen], screen.story, answer)} />
          : <ClosedComments closed={review.closed} source={source} drafts={drafts} onText={type}
              onReopen={({ screens }, comment) => void save(screens, { answer: 'commented', comment, group: null }, screens[0]!.story)}
              onTakeBack={({ screens }, answer) => void takeBack(screens, screens[0]!.story, answer)} />}
      </main>
    </div>
  )
}
