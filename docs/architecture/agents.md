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

- A request for work ends when its result is handed in. The core checks that the result is complete, and says what is
  missing if it isn't.
- An agent that stops without handing in a result is reminded once, in the same session. If there's still none, the run
  has failed. What happens then is in [Scheduling](scheduling.md).
- An agent that was woken up for new messages is finished when it has gone through them. Unless it was tagged or has to
  answer, it can decide to say nothing.

## 7. The container

- Every agent but the CI agent runs in a container. It has the project's tools and the command-line tool.
- The worktree is set up on the machine before the agent starts, and mounted into the container. The agent finds the right
  branch checked out, with everything that was built before. How that works is in [Repository](repository.md).
- The only sign-in in it is the one for the agent's model provider. No agent in a container has access to GitLab or GitHub.
- The CI agent works directly on the machine.
- An agent that only reviews or answers can change files to try things out. These changes are never handed in, and are
  removed before the next request.
