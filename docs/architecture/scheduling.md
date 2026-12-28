# Scheduling

*Draft. What runs when, and what limits it. What the product promises is in
[T8](../design/T08-isolation-and-limits.md) and [T12](../design/T12-keeping-work-flowing.md).*

## 1. The scheduler and the engineering manager

- **The scheduler is plain code.** It runs all the time, decides what starts, keeps to the limits and measures. It also
  decides when there is room for the next epic. The product manager then starts it.
- **It only decides.** It gets what waits, what is going on and what the limits are as plain values, and gives back what
  starts, in which order. The runner carries that out.
- **The engineering manager is an agent.** It's started only when something needs judgement: a time limit was exceeded, a
  ticket isn't moving, or an epic was merged and its times are in.

## 2. Agents and gates are limited separately

An agent mostly waits for its model and needs little of the machine. What needs the machine are the gates: check, build,
verify, end-to-end tests and device tests. So each has its own limit, and neither depends on how busy the machine is.

| What | Limited by |
|---|---|
| coders that build | the maximum number of coders in the settings. A coder that answers in the chat, or a question on a ticket, doesn't count, and neither does a check that no agent runs |
| gates | how many runs of each gate may go on at once on the machine, set for each gate, and one where nothing is set |

Nothing else limits how many agents there are. When all agents of an employee are busy, one more starts, and it stays
until the swarm stops.

## 3. Gates

- Every run of a gate needs a slot. The slots count for the whole machine, over all swarms and projects.
- When all slots of a gate are taken, a run waits for one. The agent waits with it, and the record says who holds the
  slots.
- Within a swarm, no more runs try to get a slot than are left for it, and those are the first ones in the order of
  section 4. When a run comes that is earlier in that order, the last one that still waits steps back, and tries again
  after it. A run that has its slot is never interrupted for another.
- Between swarms, whoever asks first gets the slot.
- Waiting doesn't count towards the time a gate took, and neither does stepping back.
- The gate itself holds its slot: check from inside the agent's container, the whole suite from its process on the
  machine. So the slot is free again as soon as the gate ends, however it ends. A gate that goes on after the swarm was
  killed keeps its slot until it's gone.
- When swarms set different numbers of slots for a gate, each keeps to its own number. Together they never run more than
  the largest one.
- A run that gives no output for too long is stopped. How long is set for each gate.
- A full pass is saved for the content it ran on, and the gate isn't run again for the same content, whichever commit
  has it. When files changed while the gate ran, a pass isn't saved, since nobody knows what it passed on.
- A check that no agent runs, for a merge, after `main` was brought into an epic, or before the whole suite in CI, takes
  an idle coder's container, or starts one more. It never waits for a coder, so merges and coders can't block each other.
- An agent starts a gate through the swarm's command-line tool, and then waits for its result. That's the only way to
  run one.
- Tests an agent runs one by one while it's coding need no slot.
- Gates that run in the project's own CI need no slot on the machine.

**The project's own CI.** Only a project on GitHub waits for it.

- Check and the whole suite pass on the machine first, and then the epic is pushed. With `where: project` for `verify`,
  only check runs on the machine. That setting is refused for a project in a folder, and where `main` requires no checks,
  since then nothing would guarantee that the suite ran at all.
- Waiting holds no slot and no worktree, so the tasks of other epics go through CI meanwhile. The epic keeps its turn.
- When `main` requires checks, only those count, and a missing one keeps the epic waiting. Otherwise all count, once
  there is one, none is open, no run of GitHub's own CI goes on, and none was new or changed for a minute.
- What `main` requires can change during the wait, and the latest counts. When it requires nothing any more and the suite
  hasn't passed on the machine, the suite runs there.
- When no check has started within 10 minutes and none is required, the pass on the machine is enough, and the epic says
  so. How long nothing has happened only counts up to when GitHub was last heard.
- After 30 minutes you're told once on the ticket, and the swarm goes on waiting.
- When `main` moves meanwhile, the epic is tested again with that.
- When something fails there, a CI agent gets the ends of the failed jobs' logs. It fixes what is small, or has the
  failed jobs run again. GitHub only allows that once the other jobs of the same run have ended, so plain code does it
  then, and the agent doesn't wait. After three tries it can only hand in what is left as problems.
- A task that requires CI runs on the machine. With `where: project`, it's a draft on a branch of its own instead,
  together with the latest `main`. When it has a conflict with `main` or no check starts within 10 minutes, the suite
  runs on the machine after all, and the task says so. The draft is closed and its branch deleted as soon as it isn't
  needed any more, also when the task was cancelled or the swarm was killed.

## 4. What goes first

1. answers to you, because a person is waiting
2. LLM transitions and wake-up calls, because they're short and other work waits for them
3. CI and Release
4. reviews
5. tasks that came back, then new tasks
6. planning, and starting epics

What is close to its end goes first, so that work gets finished before new work starts. Within each group, the order of
the epics decides. Runs waiting for a slot are served in the same order.

A task's merge into its epic's branch counts as Release, and bringing `main` into an epic that is built counts as CI. A
conflict in protected files, which the product manager solves, comes with the tasks that came back. The epics' order is
followed by the ticket's number.

- Answers to questions between employees go with the reviews, because a ticket that is nearly done may wait for them.
  Whoever is tagged in the question answers it, and nobody else of that role takes it. A coder that answers one doesn't
  count as a coder at work.
- An employee's session for the chat is an answer to you when one of your messages woke it up. Otherwise it goes
  with the reviews.
- Such a session is for one certain employee, so nobody else of its role takes it. It waits only while that employee's
  provider can't be used. It doesn't count as a coder at work, also when it's a coder's.
- Answers to you never wait for a coder to finish: only coders that build count towards the maximum number of coders.
- An employee can have several runs at once. Of several employees with the same role, the one with the fewest runs is
  taken.
- Work that changes or builds something in an epic's worktree takes turns.
- No epic is merged into `main` while something is in the way in the project's folder.
- LLM transitions and wake-up calls wait while the provider of their model can't be used.
- There is at most one wake-up call at a time. When one is due is in [Chat](chat.md).

## 5. When the next epic starts

It gets room when all of this holds:

- There are fewer tasks that a coder could take now than free coders.
- No epic has room without having started, and no started one has a story that still waits for its first plan. An epic
  or a story that is Blocked meanwhile doesn't hold up the others.
- There are no uncommitted changes in the project's folder.

An epic's tasks are built one after another, so each epic has at most one task that can start. Epics are started until
all coders are busy, with no other limit on their number. The next epic is the first Ready one by priority.

## 6. When something fails

| What happened | What is done | Counts as a try |
|---|---|---|
| the time was up, the agent ended without a result, its container broke | tried again after 1 minute, then after 5. The third time the ticket is stuck | yes |
| a lost connection, a busy provider | the same, once the agent's own tries are over | yes |
| a usage limit | all work for that provider waits until the reset, or 15 minutes if it doesn't say when | no |
| a sign-in that is refused | all work for that provider waits until the next start | no |
| the swarm was stopped or killed | it goes on at the next start | no |
| the ticket moved on while an agent worked on it | the agent is stopped | no |
| GitHub can't be reached, or refuses the sign-in | what needs it waits, and is tried again with longer and longer pauses | no |
| the project's CI fails for an epic | a CI agent looks at it | no |
| what GitHub has merged can't be fetched | it's tried again, and `serve` says why once | no |

Work for other providers goes on.

The third failed try doesn't always make a ticket stuck:

- **A model's decision, and a wake-up call:** you're told. It's tried again at the next start, or once
  something new is said.
- **An employee's session in the chat:** you're told who couldn't answer, and why. It's tried again at the next start,
  or once something new wakes that employee up.
- **An answer to a question:** when nobody could answer it, the question goes to you.

## 7. Measuring

- For every state, run and gate, it's saved how long it took, and separately how long it waited.
- Long waits for a slot are a reason for the engineering manager to propose an improvement: a faster gate, or more slots.
