## T11 Interruptions and failures

### T11.1 Nothing gets lost

- [R11.1-1] Messages, tickets, reviews and finished work survive a stop, a crash, a restart of the machine or an
  update of swarm.cafe.
- [R11.1-2] When the swarm starts again, work continues where it stopped. Finished steps aren't repeated.
- [R11.1-3] A message you send while an employee is busy or restarting still gets handled.

### T11.2 When a run fails

- [R11.2-1] A run that fails for a passing reason, such as a lost connection or a busy provider, is tried again
  automatically.
- [R11.2-2] When the limit of a provider account is reached, all agents that work with it are halted, and nothing fails
  because of it. The chat says what's waiting and until when, and asks you to load the account up or to connect a
  different one. Work goes on by itself when the limit resets, or sooner once you've done that. Then everything
  continues as if nothing had happened.
  (owner 2026-12-27)
- [R11.2-3] A run that takes too long is stopped and counts as failed. A single answer or a review may take 15 minutes.
  Building a task and CI may take longer, and so may planning and starting an epic: 30 minutes, which the settings can
  change.
- [R11.2-4] Work that doesn't depend on a failing task carries on.
- [R11.2-5] When the chat, the board or another connected service can't be reached, work carries on where it can, and
  everything is brought up to date afterwards.
- [R11.2-6] When a provider has no connection, the chat tells you so.
  (owner 2026-12-27)

### T11.3 When you hear about it

- [R11.3-1] You're told only when the team can't solve a problem itself.
- [R11.3-2] The message says what happened, what it holds up, and what you can do about it.
- [R11.3-3] The same problem is reported once.

### T11.4 Records

- [R11.4-1] Everything an employee did in a run is kept, including failed and stopped runs.
- [R11.4-2] Records are removed only when you ask for it.
