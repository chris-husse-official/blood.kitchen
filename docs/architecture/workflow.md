# Workflow

*Draft. How the workflow works, and the ground rules for defining it. The states and transitions themselves are defined in
`src/flow/spec`, and [the ticket workflow](../implementation/workflow.md) shows and explains them.*

## 1. The idea

The workflow is three state machines: one for epics, one for stories and one for tasks. Every ticket is in exactly one
state of its machine. The machines are the only thing that moves tickets.

- **A state is where work happens.** It says who works there, and what that work leaves behind: a commit, a review, a
  question, a CI result.
- **A transition only decides.** It looks at what is there and says whether it applies. It does no work itself.

## 2. Choosing a transition

When something new happens to a ticket, its machine asks every transition that leaves the current state whether it
applies.

- **One applies:** it's taken, the new state is saved, and the machine asks again from there.
- **None applies:** the ticket stays, and the machine asks again when something new happens.
- **Several apply:** the first one in the order of the machine's file is taken.

The transitions of a state are in groups, and the groups have an order. In a group, exactly one line applies in every possible
case. The compiler refuses a file where a case has no line or two, so two transitions never compete.

A transition only counts what was done since the ticket came into its state. An old review or an old commit never moves a
ticket again. Coming back from Blocked after a question continues where the ticket was, so nothing done before is lost.

Something new is: work has finished or failed, a message has arrived, a related ticket has moved, or the swarm has
started.

Blocked remembers which state the ticket came from, so one transition can lead back to any of them. Three do:

- `answered` continues the same visit after a question. When the QA lead's findings went to the dev lead, it starts a new
  one.
- `drop-wanted` and `reopen-wanted` start the state again with a new visit. They come after somebody else has changed the
  branch or the merge request of an epic or a task, and you've said what should happen.

## 3. Types of transitions

There are two types. Each answers one question: does this transition apply?

| Type | How it answers |
|---|---|
| code | A function reads what is saved about the ticket and answers yes or no. |
| llm | A model reads the transition's definition and what is saved about the ticket, and answers yes or no. |

- The shared transitions are `cancel`, `ask` and `answered`. What somebody else did to a branch or a merge request
  is `merged-by-hand` and `interfered`. These two aren't shared, but they can come while the state's work goes on, and
  before every other transition.
- An LLM transition can have conditions in code. The model is only asked when they hold.
- All LLM transitions that are possible at that moment are asked in one model call, with a yes or no for each.
- The answers are saved before the machine uses them. One that comes when the ticket has moved on, or when what was asked
  about has changed, is kept and never used.
- While an LLM transition waits for its answer, no transition with a lower priority is taken. So CI can't pass an epic
  while it's still open whether somebody asked for a change. One with a higher priority doesn't wait.
- A model never names the next state, and it never moves a ticket.

## 4. Defining the workflow

The whole workflow is defined in `src/flow/spec`, in one file for each machine. Every state and every transition is defined
there, and nothing moves a ticket that isn't.

Everything else is made from these files by `./tools.sh machines`: the code that decides, what the website shows, what models
read, and the tables and diagrams of [the ticket workflow](../implementation/workflow.md). What is around them there is
written by hand: what happens in a state, and why.

- **A state** says who works there, what they do, and what the work leaves behind.
- **A transition** has a name, from where to where, its type, and when it applies.
- **An assumption** says what is always true in a state, and has a name.
- **An LLM transition** also says when it doesn't apply, with an example of each. This definition is what the model
  reads.
- **A priority** is defined only between transitions of a state that can really apply at the same time, with the reason.
  Where the conditions can be made to exclude each other, that comes first.
- Transitions that decide the same way can share one definition.

## 5. Saving and restarting

- Tickets, their states, the state a blocked ticket came from, and everything the transitions look at are saved in
  SQLite.
- What somebody hands in is saved first, in a transaction of its own.
- Taking a transition is one step, and one step is one transaction: the core loads what is saved, asks the transitions, and
  saves the new state of every ticket that moves, its line in the history and everything that has to be sent. All of it is
  saved, or nothing.
- After a step, every open ticket that may move now is asked again, until nothing moves any more. The order is always the
  same, so the same work gives the same history, even with a crash in between.
- After a restart, every machine is restored from its saved state and asks its transitions again.
- Work that was interrupted starts again. So all work has to be safe to repeat: merging a branch that's already merged
  changes nothing.

## 6. No gaps

`check` fails when one of these is missing. What it's too slow for is marked with *(verify)*.

Without running a machine:

- Every state can be reached, and can reach the end.
- For every state, every combination of facts is tried: exactly one line of each group applies, or it's said why that
  combination never happens. So no two transitions apply without an order between them.
- Every state, transition and fact has a sentence that says what it means, and is used.
- What is made from the machine files is up to date: the code, what models read, and the tables and diagrams of the ticket
  workflow.
- What the ticket workflow says by hand fits them: it explains each state and no other, and the priorities it gives are the
  order of the groups.

While the tests run:

- Every transition was taken from every state that it leaves, and was also seen not to apply there. The tests make many
  recorded decisions again and look for gaps in them.
- For any two transitions that applied together, the ticket workflow says which one comes first.
- Every move that isn't defined was refused in every state, by the database *(verify)*.
- Every state was entered a second time, and nothing from the first visit moved the ticket.
- A blocked ticket found its way back to every state that it can be blocked in.
- After every step, whatever is saved was read again and led to the same, and whatever came in a second time changed nothing
  *(verify)*.
- Every kind of work was interrupted at each commit and at each point outside of the database, and repeated *(verify)*.

One transition is never taken: `cancel` of a task in Release, since a merge that is running is finished first. The tests name
it as the only exception, and show that it doesn't apply there.

LLM transitions run with scripted answers in `check` and `verify`. Only `e2e-tests` ask real models, with the examples from
the transition's definition (see [Testing](testing.md)).

## 7. Assumptions

A test shows that one path works. What people and agents assume has to hold on every path, so a model checker tries them
all.

- Every state in the ticket workflow lists what is always true there. Each of these assumptions has a name.
- The machines are made from the files in `src/flow/spec`. A search, `src/proof`, takes the same machines through every order
  in which things can happen to an epic with a few stories and tasks. One of them changes two repositories, and has something
  to wait for and something to change between their merges. A second search does the same for several epics on their way into
  the `main` of two repositories.
- What the model can't see, such as commits or agents, is marked "(code)" and checked by tests instead.
- **The search runs the product's own code.** It hands in whatever can come in, and the product's code refuses it, or decides
  what follows and changes the rows. The same goes for what a model answers, for what the product manager writes, and for whose
  turn it is, in every order that the epics can be given. No database is opened. What the search adds are the examples, their
  limits, and the assumptions.
- The search looks at each state once, with rows that stand for every way there. So random epics are followed from their
  beginning to their end too. In every state on their way, the rows that really came of it have to lead to the same as those
  of the search.
- The search covers small epics completely. It says nothing about larger ones, texts, agents, Git or GitHub.
- The storage has one interface, in memory and in SQLite. A test makes the same random changes in both, also ones that are
  refused, and both have to hold the same rows after each of them.
- When an assumption can be broken, the search shows a way there. Then the workflow changes or the assumption does.

`check` fails when:

- a machine leaves a case open, or what is made from its file isn't up to date
- an assumption marked "(code)" has no test that names it

`check --full` and `verify` also fail when:

- an assumption can be broken
- an assumption can't fail: for each one, a deliberately broken workflow has to be caught
- a random epic goes on differently than the search says

The model assumes that each transition decides correctly. That is what the tests in section 6 are for.

## 8. On the website

The website draws each machine from its definition, marks where a ticket is and which way it came, and explains
a state and its transitions when you select it. The explanations are in `src/swarm_cafe/workflow/meanings.toml`, one for each state and
transition. `check` fails when one is missing, or says something else than the [ticket workflow](../implementation/workflow.md).

## 9. What it's built with

- **Blood** for the machines. They are made from `src/flow/spec`, and its compiler checks that no case is left open.
- **Our own search** for the assumptions, only for `check --full` and `verify`.
- **SQLite** in the process that already runs.
- **Our own drawing** for the website, with the places of the states given by hand. A library with an automatic layout moves everything
  when one state is added.
