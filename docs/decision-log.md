# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 12*

### 10 An epic whose stories are all cancelled is cancelled

**Context.** When all stories of an epic are cancelled after you agreed to them, the epic can still reach Done with nothing built.
**Decision.** When all stories of an epic are cancelled after you agreed to them, the epic is cancelled too, instead of reaching Done.
**Automated.** false
**Affected.** T4.8
**Status.** recorded 2026-12-26 · deferred 2026-12-26

### 11 `swarmcafe remove` removes a namespace and everything in it

**Context.** R8.1-3 and R11.4-2 promise that a namespace and records are removed only when you ask for it, but no command exists to ask with.
**Decision.** One new command, `swarmcafe remove`, removes a namespace and everything in it, its records included, and says what it removed. While that swarm is running, it refuses and says so. There is no separate command that removes only records.
**Automated.** false
**Affected.** R1.1-6
**Status.** recorded 2026-12-26 · applied 2026-12-26
