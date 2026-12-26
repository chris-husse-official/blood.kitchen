# Scheduling

*Draft. What runs when, and what limits it. What the product promises is in
[T8](../design/T08-isolation-and-limits.md) and [T12](../design/T12-keeping-work-flowing.md).*

## 1. The scheduler and the engineering manager

- **The scheduler is plain code.** It runs all the time, starts work, keeps to the limits and measures. It also decides
  when the next epic starts.
- **The engineering manager is an agent.** It's started only when something needs judgement: a time limit was exceeded, a
  ticket isn't moving, or an epic was merged and its times are in.

## 2. Agents and gates are limited separately

An agent mostly waits for its model and needs little of the machine. What needs the machine are the gates: check, build,
verify, end-to-end tests and device tests. So each has its own limit, and neither depends on how busy the machine is.

| What | Limited by |
|---|---|
| coders | the maximum number of coders in the settings |
| gates | how many runs of each gate may go on at once on the machine, set for each gate, and one where nothing is set |

## 3. Gates

- Every run of a gate needs a slot. The slots count for the whole machine, over all swarms and projects.
- When all slots of a gate are taken, a run waits for one. The agent waits with it, and the record says who holds the
  slots.
- Waiting doesn't count towards the time a gate took.
- The gate itself holds its slot, from inside its container. So the slot is free again as soon as the gate ends, however
  it ends. A gate that goes on after the swarm was killed keeps its slot until it's gone.
- When swarms set different numbers of slots for a gate, each keeps to its own number. Together they never run more than
  the largest one.
- A run that gives no output for too long is stopped. How long is set for each gate.
- A full pass is saved for the content it ran on, and the gate isn't run again for the same content, whichever commit
  has it. When files changed while the gate ran, a pass isn't saved, since nobody knows what it passed on.
- An agent starts a gate through the swarm's command-line tool, and then waits for its result. That's the only way to
  run one.
- Tests an agent runs one by one while it's coding need no slot.
- Gates that run in the project's own CI need no slot on the machine.

## 4. What goes first

1. answers to you, because a person is waiting
2. LLM transitions and wake-up calls, because they're short and other work waits for them
3. CI and Release
4. reviews
5. tasks that came back, then new tasks
6. planning, and starting epics

What is close to its end goes first, so that work gets finished before new work starts. Within each group, the order of
the epics decides. Runs waiting for a slot are served in the same order.

Answers to you never wait for a coder to finish: only coders count towards the maximum number of coders.

## 5. When the next epic starts

- There are fewer Ready tasks that can start now than free coders, and no epic is being started or planned.
- An epic's tasks are built one after another, so each epic has at most one task that can start. Epics are started until
  all coders are busy, with no other limit on their number.
- The next epic is the first Ready one by priority.

## 6. When something fails

| What happened | What is done | Counts as a try |
|---|---|---|
| the time was up, the agent ended without a result, its container broke | tried again after 1 minute, then after 5. The third time the ticket is stuck | yes |
| a lost connection, a busy provider | the same, once the agent's own tries are over | yes |
| a usage limit | all work for that provider waits until the reset, or 15 minutes if it doesn't say when | no |
| a sign-in that is refused | all work for that provider waits until the next start | no |
| the swarm was stopped or killed | it goes on at the next start | no |
| the ticket moved on while an agent worked on it | the agent is stopped | no |

Work for other providers goes on.

## 7. Measuring

- For every state, run and gate, it's saved how long it took, and separately how long it waited.
- Long waits for a slot are a reason for the engineering manager to propose an improvement: a faster gate, or more slots.
