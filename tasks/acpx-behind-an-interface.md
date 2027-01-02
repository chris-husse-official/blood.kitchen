# ACPX behind an interface, with a test suite of its own

**Goal:** the swarm only knows an interface for starting agents. One small suite tests that interface, with the real ACPX and with
its stand-in, so that no other test ever needs the real one.

**Builds on:** `feature/faster-verify-gate`, which has to be in `main` first. Its container tests already use the stand-in.

**Rules:** [Testing, section 3](../docs/architecture/testing.md#3-what-a-test-may-use).

## What is there

- `src/inside/agent.blood` starts ACPX inside the container. It calls it three times for a new session: `sessions new`,
  `set effort` and `prompt`. Each call starts Node again.
- After every answer, ACPX waits for one more second in case something else comes (`SESSION_REPLY_IDLE_MS`, in its own code).
  Real agents pay that too.
- The stand-in is `src/scripted/acpx.blood`. It knows exactly these calls, and refuses all others.
- Two tests in `src/tests/halting_real.blood` use the real ACPX: a session goes on in another container, and one that was lost
  starts over. A third test only looks at its version.

## What is missing

- **Nothing compares the two.** When a new version of ACPX says something else, the stand-in goes on as before, and all tests
  stay green.
- **There is no interface.** The words for ACPX are put together where the agent's turns are handled.

## What to build

- An interface for what the swarm needs of an agent's session: begin it, set its effort, ask it something, go on with one that is
  there, and end it. Only what is behind it knows ACPX.
- One suite of small tests for that interface. It runs with the real ACPX and with the stand-in, and both have to
  pass all of it:
  - a new session, its effort, a request and its answer
  - several requests in one session
  - a session that goes on after its container is gone
  - one that the agent lost, which begins anew
  - an agent that fails, one whose sign-in is refused, and one whose account is used up
  - an agent that is ended in the middle of an answer
- The agent is a script in both, so nothing asks a model and nothing leaves the machine.
- `halting_real.blood` keeps only what is about containers, and uses the stand-in.

## Not in this step

- Another program in place of ACPX.
- Real models. They stay in `e2e-tests`.

## Done when

- Only the suite starts the real ACPX. Every other test fails when it tries to.
- A stand-in that answers differently from the real one makes the suite fail.
- The suite with the real ACPX takes less than 30 seconds, and its tests run side by side.
