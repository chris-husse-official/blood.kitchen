# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 27*

### 26 Your data survives an update of swarm.cafe

**Context.** R11.1-1 says that messages, tickets, reviews and finished work survive a stop, a crash or a restart of the machine. It doesn't mention an update of swarm.cafe, although from now on the swarm is used for real and its data has to be kept.
**Decision.** Messages, tickets, reviews and finished work survive a stop, a crash, a restart of the machine or an update of swarm.cafe.
**Automated.** false
**Affected.** R11.1-1
**Status.** recorded 2026-12-27 · applied 2026-12-27
