import { Fragment } from 'react'
import '../frame/Frame.css'
import { Button } from '../parts/Button'
import { TextField } from '../parts/TextField'
import type { Answer, Closed, ReviewSource } from './api'
import './Review.css'

interface Props {
  closed: Closed[]
  source: ReviewSource
  /** what was typed and not sent, by the first story of each comment */
  drafts: Record<string, string>
  onText: (story: string, text: string) => void
  onReopen: (closed: Closed, comment: string) => void
  onTakeBack: (closed: Closed, answer: Answer) => void
}

/** The comments of the last round whose screens stay as they are, and why. A new comment reopens one. */
export function ClosedComments({ closed, source, drafts, onText, onReopen, onTakeBack }: Props) {
  return (
    <div className="pane-body closed-comments">
      {closed.map(one => {
        const { screens, comment, outcome, answer } = one
        const story = screens[0]!.story
        const text = drafts[story] ?? answer?.comment ?? ''
        const reopen = () => { if (text.trim()) onReopen(one, text.trim()) }
        return (
          <article key={story}>
            <p className="written">{comment}</p>
            <p className="about">
              {screens.map(({ story, after }, i) => (
                <Fragment key={story}>{i > 0 && ', '}{after === null ? story : <a href={source.story(story)} target="_blank" rel="noreferrer">{story}</a>}</Fragment>
              ))}
            </p>
            <p className="outcome written">{outcome}</p>
            {answer && (
              <div className="given">
                <span>You reopened this.</span>
                <button type="button" className="link" onClick={() => onTakeBack(one, answer)}>Take back</button>
              </div>
            )}
            <div className="row">
              <TextField value={text} onChange={text => onText(story, text)} onEnter={reopen} placeholder="New comment…" />
              <Button disabled={!text.trim()} onClick={reopen}>Reopen</Button>
            </div>
          </article>
        )
      })}
    </div>
  )
}
