## T9 The repository

### T9.1 The swarm runs the repository

- [R9.1-1] The swarm does all the work in a project's repositories: branches, merge requests, conflicts, merges and
  cleanup. The commits there are in your name.
  (owner 2026-12-27)
- [R9.1-2] `main` changes only by merging an epic that has passed CI.
- [R9.1-3] The swarm works on its own branches and never changes anyone else's. It removes its own once they're merged.
- [R9.1-7] When somebody else changes one of the swarm's branches, the epic is Blocked and you're pinged in the chat.
  You choose whether the swarm imports that work or drops it. With import, the epic goes through the whole chain of
  reviews again. With drop, the swarm puts its own last commit back on the branch and the epic goes on in CI. When a
  part of the epic is merged already, it goes on in Release instead (R7.4-14). Nothing is dropped before you say so, and
  only the commits you were told about.
  (owner 2026-12-28)
- [R9.1-8] The swarm works on its own copy of the code, which is hidden from you.
  (owner 2026-12-27)
- [R9.1-9] You sign in to GitHub with an app or with your own account. A company may require the swarm to work in your
  name, and that's what your own account is for.
  (owner 2026-12-28)

### T9.2 Protected files

- [R9.2-1] A project's settings say which files of its adopted repositories are protected. They describe what the
  product should be.
  (owner 2026-12-27)
- [R9.2-2] Only the product manager changes them. Everyone else builds to match them.
- [R9.2-3] The epic says what will change in the protected files, and why. The product manager makes those changes on
  the epic's branch when starting it, so they reach `main` together with the code. When a story changes in the product
  manager's review of the finished epic, or after a large change that you agreed to (T7.4), the product manager changes
  the protected files with it, on the epic's branch.
  (owner 2026-12-26)

### T9.3 Importing and adopting a project

- [R9.3-1] Every project you add is imported first. That changes nothing in its repositories for the swarm. Check,
  verify and everything else the swarm needs for the project are kept outside of them.
  (owner 2026-12-27)
- [R9.3-2] You can adopt each repository of a project later, which extends it to support the swarm. You only have to say
  so to the product manager or the assistant. Check, verify and everything else for the swarm then move into the
  repository as a normal epic, with reviews, CI and a merge.
  (owner 2026-12-27)
- [R9.3-3] The more advanced features of the swarm, such as protected files (T9.2), are only there for repositories that
  are adopted, or created from scratch with the swarm.
  (owner 2026-12-27)
- [R9.3-4] When tests of a project already fail at its import, fixing them is the project's first epic. It's Ready
  without your yes, and no other epic of the project starts until it's merged or cancelled.
  (owner 2026-12-28)
- [R9.3-5] A project has one or several Git repositories, each on a remote. To add it, you give the repositories and
  select the branch of each that epics are merged into, which these rules call `main`. The swarm proves right then that
  it can work with every remote. A folder on your machine is refused.
  (owner 2026-12-27)
- [R9.3-6] The import usually finds out by itself what a project requires for merging and releasing, such as the
  requirements of the company and the infrastructure.
  (owner 2026-12-27)

### T9.4 The settings repository

- [R9.4-1] The settings repository holds the settings of every project, and what the swarm needs for a project that
  isn't in the project's own repositories. There is one for all projects.
  (owner 2026-12-27)
- [R9.4-2] The swarm manages it and commits every change there. Once you've named a private remote for it, the changes
  are also pushed there by themselves.
  (owner 2026-12-27)
- [R9.4-3] Sign-ins are never in it.
  (owner 2026-12-27)
- [R9.4-4] An epic can also change the check and verify that are kept there for its project. That's a part of the epic,
  like its changes to the code.
  (owner 2026-12-27)

### T9.5 Archiving and deleting a project

- [R9.5-1] You can archive a project. Archived projects are hidden, and you reach them through the settings, where you
  can also unarchive them.
  (owner 2026-12-27)
- [R9.5-2] There you can permanently delete an archived project too. That deletes the repositories and the branches
  that the swarm keeps for it on your machine, with all data of the project.
  (owner 2026-12-27)
