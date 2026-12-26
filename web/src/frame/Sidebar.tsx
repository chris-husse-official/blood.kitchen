import './Sidebar.css'

/** Where you are: a page, a channel or an employee. */
export type Place = 'activity' | 'board' | 'workflow' | `#${string}` | `@${string}`

interface Props {
  /** the name of the swarm you're looking at */
  swarm: string
  /** how many items of Activity are new */
  activity: number
  channels: { name: string, unread: number }[]
  employees: { name: string, working: boolean }[]
  current: Place | null
}

export function Sidebar({ swarm, activity, channels, employees, current }: Props) {
  const item = (place: Place, unread = 0) => ({
    type: 'button' as const,
    className: `item ${unread ? 'unread' : ''}`,
    'aria-current': place === current ? 'page' as const : undefined,
  })
  return (
    <aside className="sidebar">
      <header><div className="name">swarm.cafe</div><div className="swarm">{swarm}</div></header>
      <nav>
        <button {...item('activity', activity)}>Activity<Count n={activity} what="new" /></button>
        <button {...item('board')}>Board</button>
        <button {...item('workflow')}>Workflow</button>
        <h2>Channels</h2>
        {channels.map(({ name, unread }) => (
          <button key={name} {...item(`#${name}`, unread)}><span className="sign">#</span>{name}<Count n={unread} what="unread" /></button>
        ))}
        <h2>Employees</h2>
        {employees.map(({ name, working }) => (
          <button key={name} {...item(`@${name}`)}>
            <span className="sign"><span className={`presence ${working ? 'working' : ''}`} title={working ? 'working' : 'not working'} /></span>{name}
          </button>
        ))}
      </nav>
    </aside>
  )
}

function Count({ n, what }: { n: number, what: string }) {
  return n > 0 ? <span className="count" aria-label={`${n} ${what}`}>{n}</span> : null
}
