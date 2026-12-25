# Testing

*Draft. How swarm.cafe itself is tested.*

## 1. What runs where

| Gate | What it runs | When |
|---|---|---|
| `check` | lint, unit tests, the state machines, the connectors' test suites, TLC | all the time |
| `verify` | everything in `check`, whole epics from start to finish, the website in a real browser, real containers and worktrees | in CI, for every epic |
| `e2e-tests` | real models and real agents | only on demand |

- `check` and `verify` never ask a model. All answers in them are scripted.
- That's enough for the workflow, because every transition is a yes or no in the end, whoever decides it. The tests go
  through both answers.

## 2. When `e2e-tests` run

- An epic that changes how models or agents work has to pass them in CI: how agents are started, their instructions and
  commands, the definitions of LLM transitions, or the wake-up calls.
- Whether an epic does that is decided by code, from a list of the files where these things are.
- Otherwise they only run when somebody starts them.
- They always use Sonnet with medium effort at most, and lower effort where that's enough. The models in the swarm's
  settings don't matter for them.

They test:

- every LLM transition, with the examples from its definition
- the wake-up calls, with examples of who should wake up and who shouldn't
- every role, with a real agent that has to use its commands and hand in a complete result
- one small epic, built by real agents from start to finish

When a model decides wrongly in real use, that case becomes a new example.

## 3. Scripted agents

- A scripted agent plays any role, through the same command-line tool as a real one. So whole epics run in seconds,
  including findings, questions and failures.
- Tests can move the time forward, so nothing waits for a time limit or a usage limit.

## 4. Crashes

- The swarm is killed after every single step of an epic and started again. The epic has to end the same way, with nothing
  lost and nothing sent twice.

## 5. Isolation

- From inside a container, tests try to reach your files, your services, Git's own files and the commands of other roles.
  Every attempt has to fail.

## 6. Rules and assumptions

- Every rule in `docs/design` has a test that names it, or is on a list with the reason why it can't be tested. Otherwise
  `check` fails.
- Every assumption marked "(code)" has a test that names it.
- For every constraint in the database, a test writes to the database directly and tries to break it. It has to be refused.
- Every assumption is either a constraint, checked before saving, or on a list with the reason why the database can't check
  it.

## 7. Staying fast

- Proofs of migrations run when a migration is written, not in `check`. There, only their hashes are compared.
- TLC and the deliberately broken workflows only run when the workflow or its models have changed.
- Tests that don't depend on each other run side by side.
