# Repository

*Draft. How the swarm handles a project's repository: worktrees, branches and merges. What the product promises is in
[T6](../design/T06-from-task-to-merge.md), [T7](../design/T07-the-whole-epic.md) and
[T9](../design/T09-the-repository.md).*

## 1. The worktree manager

- The worktree manager is part of the runner. It's plain code and runs on the machine, outside every container.
- It keeps one central copy of each project's repository. The project can be any Git repository: a folder on your
  machine, a public address, or one over SSH with your own keys. Only merging an epic needs GitLab or GitHub
  (section 9).
- It fetches `main` when the swarm starts and whenever an epic starts.
- All worktrees belong to this copy, so a new one never clones the repository again.
- Only the worktree manager creates worktrees, switches branches, commits, merges and pushes. Agents never do.

## 2. One worktree for each epic

- An epic gets a worktree when it's started, and keeps it until it's done or cancelled. Everything that has to build uses
  it in turn: the coders, the reviewers, check and CI.
- So the tasks of an epic are built one after another. A task has the worktree from In Progress until it's merged, and
  gives it up when it's blocked.
- Several epics are built at the same time, each in its own worktree.
- After the epic, the worktree goes to the next one, with everything built in it. A new worktree is only created when none
  is free.
- An agent that only plans or answers gets a small worktree of its own, with the source code and nothing built.

## 3. From the machine into the container

- Before an agent starts, its worktree is ready: the right branch is checked out, and what the last request left behind is
  removed, except the build cache.
- The worktree stays on the machine's disk and is mounted into the container. Nothing is copied.
- It has the same path in the container as on the machine, and its files belong to the same user. So the CI agent, which
  works directly on the machine, can go on in the same worktree.
- An agent can read the repository's history, but Git's own files are read-only for it: the central copy, and the `.git`
  file in the worktree that points to it. Otherwise it could leave a hook or a setting there that then runs on the
  machine.
- For the same reason, the worktree manager never takes Git settings or hooks from a worktree.
- The package folders from the project's settings, such as Cargo's, are mounted at the machine's path too. With another
  path, everything would be built again.
- A gate's container gets the same worktree and the same folders as an agent's.

## 4. Branches

| Branch | Starts from | Goes into |
|---|---|---|
| epic | the latest `main`, when the epic is started | `main` |
| task | the epic's branch, when a coder takes the task | the epic's branch |

- Stories have no branch.
- A task has its own branch, so the unfinished work of a blocked task is kept there while the next task is built.
- Branches are named after their ticket, with a prefix from the settings. The swarm only touches branches it made.

## 5. Handing in work

- When a coder hands in its work, check runs on the worktree first. Only when it passes, the worktree manager commits
  exactly what was checked to the task's branch. The agent writes the commit message.
- Work is only accepted from the agent that currently has the worktree.
- A change to a protected file is refused unless it comes from the product manager. So are a Git repository inside the
  project, unless Git ignores it, conflict marks, and a hand-in without any change.
- When a coder's run ends without a hand-in, what it changed is committed to the task's branch too, marked as
  unfinished. The next coder goes on from there. What a reviewer changed is thrown away.
- If the epic's branch has moved since, it comes into the task's branch before a coder starts. A conflict is left in the
  files for that coder.

## 6. Merging a task

- Plain code does this, without an agent.
- The task is merged, check runs on the result, and only then does the epic's branch move. If something fails, the epic's
  branch stays as it was.
- That check runs in a container of its own too, in the epic's worktree, without an agent and without any sign-in. It
  isn't run again when it has passed on the same content before, which is so whenever the epic's branch hasn't moved
  since the hand-in.
- After a conflict or a failed check, the task goes back to a coder with what was said. So it does when files changed
  while check ran, since what would be merged isn't what passed. When the merge couldn't be tried at all, for example
  because Docker isn't running, it's tried again as it is.
- Each task becomes one commit on the epic's branch.

## 7. Bringing in `main`

- This happens when all stories are done, and again in CI if `main` has moved.
- A conflict is never resolved on the side. It becomes work for a coder, and the epic goes through its reviews again.

## 8. Merging an epic

- The epic's branch is pushed when the epic goes into CI, and its merge request is opened. Before that, nothing of it is on
  GitLab or GitHub. Task branches are never pushed.
- Exactly the commit that passed CI is merged, and only if `main` is still the one it was tested with.
- In `main`, the commits of an epic's tasks are kept together by one merge commit.
- Afterwards, the epic's branches are removed.

## 9. Access

- A project needs GitLab or GitHub, because every epic is a merge request.
- The access is kept with the swarm's other sign-ins. Only the merge request connector and the worktree manager use it.
