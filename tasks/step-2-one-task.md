# Step 2: a real agent builds one task

**Goal:** a real coder takes one task, builds it in its worktree, passes check and hands in its work.

**Builds on:** step 1.

## What to build

- **The commands** `swarmcafe auth`, `check` and `serve`, with the settings file, separate sign-ins, and namespaces.
- **The worktree manager**, outside every container: the central copy, one worktree for each epic, small ones without a
  build, branches, commits, and merging a task into its epic's branch.
- **Containers:** the project's tools, the worktree mounted from the machine at the same path, Git's own files read-only,
  and only the model provider's sign-in.
- **Starting agents** through ACPX, with the provider and model from the settings. What an agent does is recorded while it
  runs.
- **The command-line tool** for agents, with what each role may do. What is handed in too late is saved
  with its old visit and moves nothing.
- **Gates with slots** for the whole machine, over all swarms and projects.
- **Failures:** runs that take too long, repeating with growing pauses, and usage limits.
- **`just e2e-tests`:** its first test is a real coder that builds a task. Always Sonnet with medium effort at most. In CI, they only
  run on demand.

## Not in this step

Reviews by real agents, choosing what runs next, the chat, the website, and GitHub. The task is created by a test or on
the command line.

## Documents

- `docs/architecture/repository.md` (sections 1 to 6), `agents.md`, `scheduling.md` (sections 2, 3 and 6), `overview.md`
  (sections 4 to 6), `testing.md` (sections 2 and 5)
- Rules: T1.1 without `configure`, T1.2, T1.3, T2.2, T6.1, T8.1, T8.2, T8.3, T8.4, T9.1, T9.2, T11.2, T11.4

## Done when

- A real agent builds a small task, and its commit is on the task's branch.
- The next task starts in the same worktree without building everything again.
- From inside a container, every attempt to reach your files, your services, Git's own files or another role's command
  fails.
- When the swarm is killed while an agent works, the next start leaves no container behind, and the task is built.
- Two swarms on the same machine never exceed the slots of a gate, also after one of them was killed.

## Try out first

- **ACPX:** starting an agent of at least two providers in a container, choosing the model, recording what it does, and
  reminding it in the same session.
- **The mounted worktree:** whether what was built in the container can be reused on the machine, where the CI agent works.
  Try it with a Rust project.

## To settle in the design

- Which file system permissions let the container write to the worktree as your user.
