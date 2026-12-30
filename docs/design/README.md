# swarm.cafe design

*This folder holds every design rule in force, each with a stable ID (`R5.2-1`). It changes only through a decision
recorded in the [decision log](../decision-log.md), which also says why. Specs and plans are historic artifacts: they
aren't read, searched or cited, unless you're deliberately looking into the past.*

## Vision

swarm.cafe gives each of your projects a small team of AI employees that you talk to in a chat, and whose work you see
on a board: swarm.cafe's own, or the ones you already use. You say what you want, and the team plans it, builds it,
reviews it, tests it and merges it. The work passes between roles, as in a real team, and every card shows what has
really happened. You never have to look at the code, manage the repository or watch over capacity. When there's nothing
to do, no agent works and nothing is spent.

swarm.cafe is built with swarm.cafe.

## The path of a wish

1. You tell the product manager what you want. Together you agree on an epic and its stories.
2. When the team has room, the product manager checks that the next epic still makes sense and starts it.
3. The dev lead plans the tasks, the coders build them, and the dev lead and the QA lead review them.
4. When all stories are built, the product manager, the dev lead and the QA lead review the epic as a whole.
5. The CI agent runs the whole suite and merges the epic into `main`. The product manager tells you it's done.

Your part is to create tickets, answer the product manager, and approve or deny improvements.

## Themes

| Theme | What it holds |
|---|---|
| [T01 Running a swarm](T01-running-a-swarm.md) | The commands, starting and stopping. |
| [T02 The team](T02-the-team.md) | The roles, and which models they use. |
| [T03 The chat](T03-the-chat.md) | Your chat, channels, threads, search and notifications. |
| [T04 Tickets](T04-tickets.md) | Epics, stories and tasks, their states, who picks up what, your board, and tickets from elsewhere. |
| [T05 Talking to the team](T05-talking-to-the-team.md) | Who answers, and how questions are asked. |
| [T06 From task to merge](T06-from-task-to-merge.md) | Building, reviewing and merging a task. |
| [T07 The whole epic](T07-the-whole-epic.md) | The epic's review, CI and release. |
| [T08 Isolation and limits](T08-isolation-and-limits.md) | What swarms and agents are kept away from. |
| [T09 The repository](T09-the-repository.md) | How the swarm manages a project's code, how a project is imported, adopted, archived and deleted, and where the settings are kept. |
| [T10 The website](T10-the-website.md) | Everything the swarm knows: chat, board, activity, workflow, runs, speed and settings. |
| [T11 Interruptions and failures](T11-interruptions-and-failures.md) | What happens when something stops or fails. |
| [T12 Keeping work flowing](T12-keeping-work-flowing.md) | The engineering manager, time limits and improvements. |

## Vocabulary

| Word | Meaning |
|---|---|
| you, the owner | The person the swarm works for. In the chat you're `human`. |
| employee | An AI member of a team, or the assistant. |
| assistant | The employee outside of the projects who helps you with swarm.cafe itself. |
| role | What an employee is responsible for, such as product manager or coder. |
| swarm | Your projects with their teams, and what all of them share. |
| namespace | The name that keeps one swarm apart from the others. |
| project | One or several repositories the swarm works on, with a team, a chat, a board and settings of their own. |
| imported project | A project as it is after you add it, with nothing for the swarm in its repositories. |
| adopted repository | A project's repository that supports the swarm, also when it was created with the swarm. |
| settings repository | Where the swarm keeps the settings of your projects (T9.4). |
| board | Where a project's tickets are: its own board, or a connected task tool. |
| run | An agent doing one step of the work or giving one answer. |
| finding | One problem found in a review: what, where, and what would fix it. |
| round | One pass of review, and the fixes that follow it. |
| check | The fast checks, run all the time. |
| verify | The slow tests, run at the end of an epic. |
| whole suite | Verify, together with the end-to-end and device tests a project has. |

## Rules for the rules

1. A rule is a product requirement: something you can see or rely on. It stays true if everything underneath it is
   replaced.
2. A rule says what the product should be, not what the code does. Where the code falls short, the rule stands and the
   code gets a brief in `tasks/`.
3. A rule says what is. It never lists what's missing, removed or rejected.
4. A rule stands with the thing it's about.
5. A rule matters. If nobody would build anything differently without it, it goes.
6. Nothing is invented. What the owner hasn't said is asked.
7. A fact is written once, in the words of the vocabulary.
8. Rules use normal words that everyone knows.

An ID is never reused. A rule's source is a recorded decision or a dated ruling of the owner, never a spec or the code.
A rule that names no source comes from the decision that founded this folder.
