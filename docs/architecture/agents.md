# Agents

*Draft. How agents work on tickets.*

## 1. One request, one session

- An agent starts every request with an empty session: a task to build, a review, an answer. When it's done, the session
  ends.
- Any free agent of a role can take any work of that role. A task that comes back goes to whichever coder is free.
- An agent never waits for a review or an answer. It takes other work meanwhile.

## 2. What passes from one agent to the next

- Everything the next agent needs is on the ticket or in the branch: the plan, the reviews with their findings, the
  questions with their answers, the results of check and CI, and the code.
- Before an agent stops to ask a question, it hands in its unfinished work, so it's on the branch.

## 3. Starting an agent

- The runner starts every agent through ACPX, with the provider and model from the employee's settings.
- An employee can have several sessions at once, so it can answer you while it's working.
- Everything an agent does is recorded while it runs.

## 4. What an agent is given

- its role's instructions, and its name and personality
- the project's own instructions from the repository, and everything you wrote in `#instructions`
- what the project requires for merging and releasing, when it plans or builds. That is in the project's settings
- its request: the ticket with its plan, reviews and answers, or the new messages (see [Chat](chat.md))
- how to talk to the others: the commands of the chat, and that only a tag makes sure somebody answers
- what it has to hand in at the end

An employee that was woken up in the chat gets a request of its own:

- every thread, and every ticket's comments, with something new for it. What is new is marked, and so is what it has to
  answer
- the tickets that the new messages are on, refer to or have settled something for, and the epics that come from their
  threads. The product manager also gets a list of the open epics
- what each of your new messages has settled, or why it counts for nothing
- who is in the team, by their tags, and in which channels it can start a thread
- what an earlier session has already done for the same messages, if one broke off. So nothing is said twice

It looks up everything else itself. The roles' instructions come with swarm.cafe, and a project can add its own for each
role.

## 5. Its commands

An agent reaches the swarm only through the command-line tool. Its role decides what it can do there:

| Who | Can |
|---|---|
| everyone | read tickets and threads, search, write a message, react to one, leave a note on a ticket, ask a question, answer one or pass it on |
| product manager | write epics and stories, set the order, cancel, note that you agreed, turn down a large change on the merge request once you've said no to its text, start an epic, have a repository adopted, change protected files, review the finished epic |
| dev lead | write plans and tasks, review code, replace a task, add to what the project requires |
| coder | run check, hand in its work, with a request for CI when only the whole suite can show that it works |
| QA lead | review tests, run check |
| CI agent | run a command or the whole suite, each in a new container, hand in small fixes, have the failed jobs of the project's CI run again, hand in problems |
| assistant | reply in `#help`, list the projects and the accounts, add a project or a repository to one, have a repository adopted, search the documentation |
| import agent | have a check and a whole suite tried, name tests that already fail, say what only you can give the whole suite, give up |
| engineering manager | read the measurements, unstick tickets, propose improvements |

- Only what fits its request is offered: a question can be answered only by who was asked, and an epic is started only in
  the request to start it. Anything else is refused, with the commands that are there.
- The CI agent can only have jobs run again when it was the project's CI that failed. Where the whole suite only runs
  there, it can't run it itself. When its work began with a failure there, it hands in a fix once a command of
  its own has passed on the same files. When it began with a failed check, check itself says whether the fix is right.
- The chat's commands are there in every request: write a message, read a thread, search, react. In a session for the
  chat there are only two more: read a ticket, and leave a note on one. So nothing is built or decided there.
- The product manager can also write and change epics, set their order, cancel one, note that you agreed and have a
  repository adopted in such a session. It names the epic each time. For a new one it names the message that it comes from
  only when the session is about several threads or tickets.
- A message goes to a channel, into a thread or onto a ticket. When it isn't sent, the agent is told why, or what others
  wrote meanwhile.
- What has several parts, such as an epic, a plan or findings, is handed in as a file. Everything that is wrong in it is
  named at once.
- What somebody asks on the merge request, or says there about what the project requires of a merge, reaches the dev
  lead as a new message on the epic, with who asked and the lines it's about. `swarm message` with its number answers
  it, and that goes to the merge request too.
- The dev lead can add a requirement in every request, also in the chat, with where it's written or who said it. One with
  a password or a token in it is refused.
- When a merge is refused, the swarm writes the reason on the epic and wakes the dev lead, once for each reason and
  repository: at once when only you can change it, and otherwise when you're told, after the second time in a row. It
  doesn't when the service is away, or when it's over by itself, such as when `main` has moved or a check still runs.
- What the import agent hands in for check and the whole suite is run at once, on a clean copy of the code, each in a
  new container. When one fails or changes a file of a repository, the agent gets the output and the names of these files,
  and can correct it, five times at most. Tests count as failing already only when neither of the two changes a file. A
  password or a token is refused in everything that the agent hands in, but not in an address of this machine, such as that
  of a database for tests.
- Programs that the suite needs go into the project's tools. With `swarm needs`, the import agent says what only you can give
  it: a device of the machine, or a run outside of a container. That's only taken once the whole suite has failed. The import
  then ends and asks you, and begins again with your answer.
- With several repositories, the import agent also hands in which others each of them needs, so that those are merged first.
  It's refused when a name is unknown or when they need each other in a circle. It's asked again with each repository that
  is added. The dev lead sees it when it plans, and in the review of an epic also the order that follows from it.
- The import agent is told what GitHub says that each branch requires before a merge.
- The import agent is shown the gates, the requirements and the needs that the settings have. You, the dev lead and
  epics can change the settings while it works, and nothing of that is lost. Each line of the requirements that was
  added, changed or removed meanwhile stays so. When the gates, the repositories or their needs were changed, what it
  found isn't saved: another import agent gets that and the names of the changed files, brings both together, and has it
  tried again. The project works on meanwhile. A prefix for branches that you've chosen is never replaced.
- A protected file is committed also when check fails with it. The output goes to who plans the work.

## 6. How a request ends

- A request for work ends when its result is handed in, or a question. The core checks that the result is complete, and
  says what is missing if it isn't.
- Check belongs to a coder's hand-in. If it fails, nothing is handed in: the coder gets its output and goes on in the
  same session. If it fails ten times in a row, the task is stuck and the run ends.
- An agent that stops without handing in a result is reminded once, in the same session. If there's still none, the run
  has failed. What happens then is in [Scheduling](scheduling.md).
- An agent that was woken up for new messages is finished when it has gone through them and stops. Unless it was tagged
  or has to answer, it can decide to say nothing.
- If it stops while a message still needs its answer, it's reminded once too, with the numbers of these messages. If it
  stops again without one, the session has failed. A message in the same thread or on the same ticket is an answer.
- What it sent before its session failed or broke off stays. The swarm's next start ends the sessions that a killed
  swarm left, and they are tried again.

## 7. The container

- Every agent runs in a container. It has the project's tools and the command-line tool.
- The worktree is set up on the machine before the agent starts, and mounted into the container. The agent finds the right
  branch checked out, with everything that was built before. How that works is in [Repository](repository.md).
- The only sign-in in it is the one for the agent's model provider. No agent in a container has access to GitLab or GitHub.
- Each agent has one container and lives in it. It does one thing at a time: a task, a review, a plan, an answer or a
  session in the chat. When there is work for an employee, an idle agent of it takes it. When all of them are busy, one
  more starts, with its container. So you can still talk to an employee who is busy.
- An agent stays until the swarm stops, which removes all containers, or until nothing needs its image any more. So there
  are never more of them for an image than things that once went on at the same time. The next start removes those that a
  killed swarm left.
- When a container is gone although nobody stopped it, its run has failed and is tried again, in a new one.
- After each run, nothing of it is left for the next one. Every process it started is ended. The container's system is
  read-only, and the folders that can be written beside the project's, such as the home and `/tmp`, are emptied.
- A container sees the folder with all worktrees of its project, the central copy of each repository, which it can only
  read, and the package folders. It doesn't see the machine's slots, and not the copy of the settings either, since the
  gates of your other projects are in there too. An agent could therefore change files in the worktree of another
  epic. The CI agent sees CI's own worktree and package folders instead of those.
- The swarm starts a program beside the agent with `docker exec`, and talks to it over its input and output. The command-line
  tool reaches that program through a socket inside the container. No agent sees another one's socket, and what comes from a
  container only counts for the run that it was started for.
- Check runs in the container of the agent that starts it. So a coder could pass because of what it installed there. The
  whole suite runs elsewhere before the merge, and still finds that. When the agent has changed the tools, check runs in
  another agent's container, with the new image.
- A check that no agent starts, such as the one before a task's merge, runs in the container of an idle coder. When none
  is idle, one more starts for it.
- The slot of a check is held on the machine, not in the container ([Scheduling](scheduling.md), section 3).
- Check isn't given the sign-in, but could read it from the agent's process, as every command of the agent can.
- Questions to a model have one container together, without any files of the project. Each has a folder of its own
  there, which is removed with it. Once none is asked any more, everything else in it is emptied too, as after a run.
- The assistant belongs to no project. Its container has the image with the default tools, and sees the documentation of
  swarm.cafe, which it can only read, and nothing of any project. It can't archive or delete a project or change a
  setting, since it has no command for that. When it adds a project, the remotes are tried as with your own command.
- The import agent has a container of its own with the default image. It sees only the code of the project that it
  imports, in a copy that is removed when the import is done, and can't hand in anything from there. Beside that is a
  copy of the project's gates, which it can only read. The check that it
  hands in runs in a container with the tools that it named. This image already belongs to the project and goes with it,
  but the container doesn't, since the project's own ones can end while it's imported again.
- There is no firewall. An agent reaches the internet, and also the services of your machine and of its local network.
- An image is built from the project's tools, with the swarm's own beside them. It's only built again when one of them
  changes. An adopted repository names its tools in its `swarm.yaml`, any other project in `gates/gates.yaml` of its
  settings. With several repositories, the image has the base of the settings and what each adopted one installs.
- The gates of an adopted repository need `just`. When it isn't there after everything that its tools install, the
  image gets it from the packages of its Linux distribution. An older one may not have it, and then the tools have to
  install it.
- So an epic can change the tools too. Whoever works on it from then on gets an agent with the image of its version, and
  other epics keep theirs. Once an image is needed by no open epic and not by `main`, its idle agents end.
- When the image of a version can't be built and the epic has changed the tools, that's its failed check. It then goes back
  like any other one, and agents get the image of `main` until it's put right. When the epic hasn't changed them, it says
  nothing about the epic, and is tried again later.
- An epic can change what the whole suite is, but not remove it when `main` has one: that's a failed check too.
- An agent that only reviews or answers can change files to try things out. These changes are never handed in, and are
  removed before the next request.

**The container of the whole suite.** Each run of the suite has a new one, and so does each command that the CI agent runs
with `swarm run`. At its end it's gone, with everything that was started in it.

- It has the image with the project's tools. It sees CI's worktree, CI's package folders and the central copies, which it
  can only read. So it can't move the epic's branch with Git either. It works in the same files as the CI agent.
- It has none of the sign-ins: not that of a model provider, and none of yours. Your variables and programs aren't there
  either. It reaches the internet and your local network, but not what listens only on the machine's own `localhost`.
- It belongs to your user and has no rights beyond that, like the container of an agent. A browser can't use its own sandbox
  there, so a suite starts it without one, such as with `--no-sandbox`. The container is what keeps it in then.
- It can use the devices that `devices` in `project.yaml` names, such as `/dev/kvm`, and no others. Each brings the group
  that may open it. Only you change that. When one isn't there or you may not open it, `check` names it, and so does
  `serve` at its start. The project then waits and is tried again by itself, and the others go on.

**A suite that starts containers itself**, such as with Docker Compose or Testcontainers, needs `containers: true` in the
project's tools. The import and epics can set it. With several repositories, it's enough when the settings or one of them say
so. Only such a project gets this looser container:

- It has a Docker of its own inside. That one sees no container of the machine, and none of the machine's sees it. So two
  suites can use the same ports and names at once. Published ports are at `127.0.0.1`. A browser has its own sandbox there.
- The suite gets three variables: `DOCKER_HOST` with the socket of that Docker, `TESTCONTAINERS_HOST_OVERRIDE=127.0.0.1`, since
  published ports are there, and `TESTCONTAINERS_CONNECTION_MODE=docker_host`, since Testcontainers for Python would otherwise
  use the address of a gateway.
- **The machine's root isn't in it.** The first program is the swarm's own starter, `inside nest`. It makes new namespaces in
  which root is a user that the machine doesn't know, and starts Docker and the suite in them. Only the starter has a few
  rights of the machine's root, and nobody can get rights from a program in the image any more. An ordinary Docker without
  root wouldn't be enough: it needs settings with which such a program becomes the machine's root.
- Docker, Compose, Buildx and the helper for the network come from a folder of the swarm, `engine/` in the namespace, and not
  from the image. An epic can change the image, and the helper runs with the rights of the starter. They are fetched once, in
  fixed versions with checksums, and can only be read in the container.
- A container with `--privileged` doesn't start there, and neither do containers one level deeper. A project that needs these
  takes the exception below.
- **The images stay**, in a folder for each project (`ci-store`), so the next run doesn't pull them again. Everything else is
  removed at the end of a run: containers, volumes and networks. After a run that was killed, the next one does that first. The
  folder only grows, and goes when the project is archived or deleted. An import has one of its own, which goes with it.
- What these containers write in CI's worktree and package folders belongs to users that only they have. It's given back to you
  before anybody uses these folders again. Until then, the file `ci-foreign` of the project says what has to be given back.
  After a kill, that happens when the project starts again, before Git runs there. An import does it for its own folders
  when it goes on, so nothing else waits for it.

**What the machine needs for that:** version 2 of cgroups, `/dev/net/tun`, user namespaces, and a Docker that knows the option
`writable-cgroups`. Ubuntu forbids programs to use new user namespaces, which only an administrator can change. `check` tries all
of it when a project needs it, and names what is missing, with the command when there is one. The swarm never changes the machine.
Where the machine uses AppArmor, the swarm switches Docker's profile off for this kind of container, since that forbids to
mount. A project whose suite can't run like that waits before any work begins, and the others go on.

**The exception.** With `suite_in_container: false` in `project.yaml`, the suite and the commands of the CI agent run directly on
the machine, as your user. They can then open all your files, so only you can set it. They still get no sign-in of a model
provider, and what they started ends with them. The other two settings have no effect then.

## 8. When an account can't be used

All projects share the accounts of the providers. When a provider says that the limit of one is reached, or refuses its
sign-in, everybody who works with it is halted at once, in all projects: agents, the assistant, an import agent and a
question to a model. A limit counts for the whole account, whatever model it was said for.

- **What stays.** Before the home of a container is emptied, the agent's session is kept on the machine, in the folder
  `halted/` of its project: `~/.acpx/sessions/` without the lock files, and `~/.claude/projects/`. Nothing else of the
  home is needed. The sign-in is taken out of it, and no link in it is followed. The worktree stays as it is, and nobody
  else gets it meanwhile.
- **What counts.** The run ends as interrupted, its work stays open, and it's no failed try. The pause isn't a part of the
  agent's time. A halted coder isn't a coder at work.
- **A gate that runs for it goes on.** Its result is saved, and the agent gets it when it goes on. One that still waits for
  a slot is given up.
- **What you're told** is one message in `#help` for all projects: which account, since when, until when if that is
  known, and what you can do.
- **When it's over.** The limit has reset, or there is another sign-in. A limit without a known end, or one that you've
  lifted by loading up, is noticed by a small request to the model that was refused, every 15 minutes. After a refused
  sign-in only another one helps, and nothing is asked. Saving the same one again changes nothing.
- **Going on.** The session continues in the container of any free agent of the same employee, or a new one, at the
  same paths. The agent is told that it was paused, that its last command may have stopped half way, and not to repeat what
  is done. It's another run in the same file.
- Which accounts can't be used, and what is halted, is in the databases. So all of this holds after a restart too. Only an
  import begins again then.
- When the session can't be continued, such as when its files are gone or the employee has another provider by now, its
  work starts over from the worktree, as after a crash, and the file of its run says so. When the work is over
  meanwhile, such as a cancelled ticket, what was kept is removed.
- An archived project is halted in the same way, and its sessions go on once it's taken back.
