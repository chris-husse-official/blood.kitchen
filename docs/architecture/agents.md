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
- its request: the ticket with its plan, reviews and answers, or the new messages (see [Chat](chat.md))
- what it has to hand in at the end

It looks up everything else itself. The roles' instructions come with swarm.cafe, and a project can add its own for each
role.

## 5. Its commands

An agent reaches the swarm only through the command-line tool. Its role decides what it can do there:

| Who | Can |
|---|---|
| everyone | read tickets and threads, search, write a message, ask a question |
| product manager | write epics and stories, set the order, change protected files, review the finished epic |
| dev lead | write plans and tasks, review code |
| coder | run check, hand in its work |
| QA lead | review tests |
| CI agent | run the whole suite, hand in its result, merge |
| engineering manager | read the measurements, unstick tickets, propose improvements |

## 6. How a request ends

- A request for work ends when its result is handed in, or a question. The core checks that the result is complete, and
  says what is missing if it isn't.
- Check belongs to a coder's hand-in. If it fails, nothing is handed in: the coder gets its output and goes on in the
  same session. If it fails ten times in a row, the task is stuck and the run ends.
- An agent that stops without handing in a result is reminded once, in the same session. If there's still none, the run
  has failed. What happens then is in [Scheduling](scheduling.md).
- An agent that was woken up for new messages is finished when it has gone through them. Unless it was tagged or has to
  answer, it can decide to say nothing.

## 7. The container

- Every agent but the CI agent runs in a container. It has the project's tools and the command-line tool.
- The worktree is set up on the machine before the agent starts, and mounted into the container. The agent finds the right
  branch checked out, with everything that was built before. How that works is in [Repository](repository.md).
- The only sign-in in it is the one for the agent's model provider. No agent in a container has access to GitLab or GitHub.
- Every run gets a new container, which is removed when the run ends. Only the worktree and the package folders stay.
- A gate runs in a new container of its own, without any sign-in, also when an agent starts it. So it can't pass only
  because of what the agent changed in its own container.
- A second container beside each one owns its network. It sets the firewall and is the only one that could change it.
  The agent or the gate only starts once the rules are set.
- The rules refuse every address of the machine, all private networks and IPv6. The rest of the internet is open. Names
  are looked up at public servers, because one in the local network can't be reached.
- The image is built from the project's tools in the settings, with the swarm's own beside them. It's only built again
  when one of them changes.
- The CI agent works directly on the machine.
- An agent that only reviews or answers can change files to try things out. These changes are never handed in, and are
  removed before the next request.
