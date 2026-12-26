import './Progress.css'

export function Progress({ done, total }: { done: number, total: number }) {
  const text = `${done} of ${total}`
  return (
    <div className="progress">
      <span>{text}</span>
      <div className="progress-bar" role="progressbar" aria-label="Progress" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done} aria-valuetext={text}>
        <div style={{ width: `${total ? (100 * done) / total : 0}%` }} />
      </div>
    </div>
  )
}
