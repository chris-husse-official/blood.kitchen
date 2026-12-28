# Repository

*Draft. How the swarm handles a project's repository: worktrees, branches and merges. What the product promises is in
[T6](../design/T06-from-task-to-merge.md), [T7](../design/T07-the-whole-epic.md) and
[T9](../design/T09-the-repository.md).*

## 1. The worktree manager

- The worktree manager is part of the runner. It's plain code and runs on the machine, outside every container.
- It keeps one central copy of each project's repository. The project is a folder on your machine with a Git repository.
  An address is refused by `check` and `serve`: merging there comes later.
- It fetches `main` when the swarm starts, when an epic starts, and when `main` is brought into an epic. A commit you make
  on `main` yourself counts as `main` having moved.
- All worktrees belong to this copy, so a new one never clones the repository again.
- Only the worktree manager creates worktrees, switches branches, commits, merges and pushes. Agents never do.

**The project's folder.** The swarm keeps the default branch checked out there.

- It looks at the folder when it starts and before it starts or merges an epic. If another branch is checked out and
  nothing is uncommitted, it switches to the default branch. The other branch stays.
- In the way are changed, staged, deleted and new files, except those Git ignores. So are an unfinished merge, rebase,
  cherry-pick, revert or bisect, a commit that is on no branch, and Git's `index.lock` when it stays there. The swarm
  never removes that lock. An ignored file is only in the way when an update would overwrite it.
- While something is in the way, nothing in the folder is touched, and no epic starts or is merged. Epics that have
  started are still built. You're told what is in the way, and the swarm looks again every 30 seconds.
- The swarm's own merge is never in the way. While it runs, the swarm doesn't look, and no new epic starts until it has.
- When `main` gets an epic, the branch and the files move together. Before that, the swarm notes down both versions. If
  it's killed in between, the next look finishes the update, unless a file is like neither of the two. Then that file is
  yours, and it's in the way.
- None of the project's Git hooks run for what the swarm does there.

## 2. One worktree for each epic

- An epic gets a worktree when it's started, and keeps it until it's done or cancelled. The coders, the reviewers and
  check use it in turn. CI has a worktree of its own, which is created from Git and stays from epic to epic.
- So the tasks of an epic are built one after another. A task has the worktree from In Progress until it's merged, and
  gives it up when it's blocked.
- Several epics are built at the same time, each in its own worktree.
- After the epic, the worktree goes to the next one, with everything built in it. A new worktree is only created when none
  is free.
- An agent that only plans or answers gets a reading worktree, with the source code and nothing built. No other agent has
  it at the same time. One that answers in the chat gets the newest code of the ticket that it's about, or else of `main`,
  or a copy of the files that it's working on itself.
- Reading worktrees stay and are used again. Such a worktree moves to the wanted commit, so only the files that differ are
  written, and everything else that the last agent left is removed, also what Git ignores. A new one is only created when
  none is free, or when one can't be put in order any more. After a restart all of them are free.
- Which epic has which worktree is noted down in a folder beside the worktrees that no container sees
  (`worktree-owners`). Versions before kept these files among the worktrees. The first start of this version moves them,
  so an epic that is half built keeps its worktree and what is unfinished in it. From then on, such a file among the
  worktrees means nothing.

## 3. From the machine into the container

- Before an agent starts, its worktree is ready: the right branch is checked out, and what the last request left behind is
  removed, except the build cache.
- The worktrees stay on the machine's disk, and the folder with all of them is mounted into the container. Nothing is
  copied. A container's mounts can't change while it lives, and its agent works in one worktree after the other.
- They have the same path in the container as on the machine, and their files belong to the same user. So what is built
  in one of them can be used in the other.
- An agent can read the repository's history, but the central copy is read-only for it. Otherwise it could leave a hook or
  a setting there that then runs on the machine.
- The `.git` file in a worktree, which points to the central copy, can be changed by an agent. That does no harm: the
  worktree manager never follows it, and always tells Git itself where the central copy is. It never takes Git settings or
  hooks from a worktree either. Before the next agent gets the worktree, the file is put right.
- An agent could also put a link to another folder, such as your home, in place of a worktree. So before the worktree
  manager does anything in a worktree, it makes sure that it's a folder and no link. If it isn't, nothing is touched where
  the link leads, and the run has failed. Other epics go on, and the swarm still starts.
- The package folders from the project's settings, such as Cargo's, are mounted at the machine's path too. With another
  path, everything would be built again.
- The CI agent's container gets CI's worktree and its package folders instead, and none of the others.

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
- That check runs in the container of an idle coder, in the epic's worktree, without an agent and without any sign-in.
  When no coder is idle, one more container starts for it. It isn't run again when it has passed on the same content
  before, which is so whenever the epic's branch hasn't moved since the hand-in.
- After a conflict or a failed check, the task goes back to a coder with what was said. So it does when files changed
  while check ran, since what would be merged isn't what passed. When the merge couldn't be tried at all, for example
  because Docker isn't running, it's tried again as it is.
- Each task becomes one commit on the epic's branch.

## 7. Bringing in `main`

- When an epic starts, its branch is made from the latest `main`. As long as nothing is built, it moves along with `main`,
  with the product manager's changes to protected files on top. If those don't fit on a newer `main`, the branch stays on
  the older one. The product manager is told which files don't fit before it starts the epic, and solves that conflict
  when `main` is brought in.
- When all tasks are done, plain code brings in the latest `main`, and again in CI if `main` has moved. The epic's commits
  are replayed on it, still one for each task. The branch only moves when all of them fit.
- Check runs on the result before the reviews. If it fails, the branch has the new `main` all the same, so that the next
  coder has the code that fails.
- A conflict is never resolved on the side. The branch stays as it was, and the conflict becomes work:
  - The product manager solves protected files first, since nobody else may change them. Its solution is kept beside the
    branches. If nothing else is in conflict, `main` comes in with it.
  - A coder gets the rest as a task. It starts with `main` merged into the task's branch, the product manager's solution in
    place, and the other conflicts in the files. When the task is merged, `main` is part of the epic's branch.
  - What came from `main` or from the epic isn't the coder's change, so a protected file with that content isn't refused.
    A file that the product manager has solved is only accepted as it is in the solution.
- From then on, a newer `main` is merged into the epic instead. Replaying would bring the same conflict up again.
- If the swarm can't make the branch or bring in `main`, for example because the disk is full, it tries again. After 3
  tries somebody is asked.

## 8. Merging an epic

- Plain code does this, without an agent.
- Exactly what passed CI is merged, and only if `main` is still the one it was tested with. Otherwise the epic goes back to
  CI, and a commit you made meanwhile stays.
- In `main`, the commits of an epic's tasks are kept together by one merge commit. Its parents are `main` and the commit that
  passed, and its content is that of the commit that passed.
- Then the folder of the project gets it (section 1).
- Nothing interrupts a merge that has begun. If the swarm is killed before it has saved the merge, the next start sees that
  `main` has the epic and saves it before anything else, also when the epic was being cancelled.
- A merge has begun once its update of the project's folder has. If that stops half way and something is in the way of the
  rest, a cancelled epic waits too, until a look has finished the update. If you commit to `main` instead, the update can't
  be finished any more. Then the epic goes back to CI, or is cancelled.
- Git removes a commit after a while when no branch has it. So the merge commit, the versions of `main` that didn't fit and
  the product manager's changes are kept beside the branches until the epic is over.
- Afterwards, everything of the epic is removed: its branch and those of its tasks, the product manager's solutions, and
  the commits kept for the reviewers and for later. Its worktree is free. The same happens when an epic or a task is cancelled.
- Once a project can be on GitLab or GitHub, the epic's branch is pushed when the epic goes into CI. Task branches are never
  pushed.

## 9. Access

- A project in a folder needs no access. The merge request of an epic is kept by a stand-in on the machine
  ([connectors](connectors.md)).
- Later, a project can be on GitLab or GitHub. That access is kept with the swarm's other sign-ins, and only the merge
  request connector and the worktree manager use it.
