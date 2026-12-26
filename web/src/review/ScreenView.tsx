import { useState, type ReactNode } from 'react'
import '../frame/Frame.css'
import { Button } from '../parts/Button'
import { Picture } from '../parts/Picture'
import { Switch } from '../parts/Switch'
import { TextField } from '../parts/TextField'
import type { Answer, ReviewSource, Screen } from './api'
import { Difference } from './Difference'
import './Review.css'

interface Props {
  screen: Screen
  source: ReviewSource
  /** how many screens of its group have no answer */
  openInGroup: number
  /** what is in the comment field */
  text: string
  onText: (text: string) => void
  /** An answer with a group is for all screens of the group. */
  onAnswer: (answer: Answer) => void
  onApproveGroup: () => void
  onTakeBack: (answer: Answer) => void
}

/** One changed screen: why it changed, how it looked before and looks now, and the owner's answer. */
export function ScreenView({ screen, source, openInGroup, text, onText, onAnswer, onApproveGroup, onTakeBack }: Props) {
  const { answer, group } = screen
  const comment = text.trim()
  const onEnter = () => onAnswer({ answer: comment ? 'commented' : 'approved', comment, group: null })
  return (
    <>
      <Pictures key={screen.story} screen={screen} source={source}>
        {openInGroup > 1 && <Button onClick={onApproveGroup}>Approve the group's open screens ({openInGroup})</Button>}
      </Pictures>
      <footer className="answer">
        {answer && (
          <div className="given">
            <span>{answer.answer === 'approved' ? 'You approved this.' : answer.group === null ? 'You commented on this.' : 'You commented on the whole group.'}</span>
            <button type="button" className="link" onClick={() => onTakeBack(answer)}>Take back</button>
          </div>
        )}
        <div className="row">
          <TextField value={text} onChange={onText} onEnter={onEnter} placeholder="Comment…" />
          {group !== null && (
            <Button disabled={!comment} onClick={() => onAnswer({ answer: 'commented', comment, group })}>Comment on the whole group</Button>
          )}
          <Button kind="main" onClick={onEnter}>{comment ? 'Comment' : 'Approve'}</Button>
        </div>
      </footer>
    </>
  )
}

type View = 'both' | 'differs' | 'since'

function Pictures({ screen, source, children }: { screen: Screen, source: ReviewSource, children: ReactNode }) {
  const { before, after, bucket, group, reason, earlier } = screen
  const [view, setView] = useState<View>('both')
  const since = earlier?.picture ?? null
  const options: { value: View, label: string }[] = [{ value: 'both', label: 'Side by side' }]
  if (before !== null && after !== null) options.push({ value: 'differs', label: 'What differs' })
  if (since !== null) options.push({ value: 'since', label: 'Since your comment' })
  const picture = (title: string, name: string | null, missing: string) => (
    <figure>
      <figcaption>{title}</figcaption>
      {name === null ? <p className="missing">{missing}</p> : <Picture src={source.picture(name)} alt={title} />}
    </figure>
  )
  const now = 'Removed, so there is no picture from now.'
  return (
    <div className="pane-body screen-view">
      <div className={`reason ${bucket}`}>
        <p>{reason}</p>
        <p className="about">
          <span className="bucket">{bucket === 'unexpected' ? 'Unexpected' : 'Expected'}</span>
          {group !== null && <> · {group}</>}
          {after !== null && <> · <a href={source.story(screen.story)} target="_blank" rel="noreferrer">open the live story</a></>}
        </p>
      </div>
      {earlier && <div className="earlier"><p className="about">You commented on this earlier:</p><p className="written">{earlier.comment}</p></div>}
      {(options.length > 1 || children) && <div className="views">{options.length > 1 && <Switch options={options} value={view} onChange={setView} />}{children}</div>}
      {view === 'both' && (
        <div className="pictures">
          {picture('Before', before, 'New, so there is no picture from before.')}
          {picture('After', after, now)}
        </div>
      )}
      {view === 'differs' && before !== null && after !== null && <Difference before={source.picture(before)} after={source.picture(after)} />}
      {view === 'since' && since !== null && (
        <>
          <div className="pictures">{picture('When you commented', since, '')}{picture('Now', after, now)}</div>
          {after !== null && <Difference before={source.picture(since)} after={source.picture(after)} />}
        </>
      )}
    </div>
  )
}
