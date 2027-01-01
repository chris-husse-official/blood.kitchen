# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 74*

### 73 swarm.cafe runs on Linux, and is planned for Macs with Apple chips

**Context.** The rules name Docker as the only requirement and say nothing about the computer. swarm.cafe becomes one native program, which has to be built and tested for each system. The choice was between Linux with an Intel or AMD processor only, the same but prepared for more, and Linux and Macs from the start.
**Decision.** swarm.cafe runs on Linux with an Intel or AMD processor. Macs with Apple chips aren't important right now, but it's planned for them.
**Automated.** false
**Affected.** R1.2-7
**Status.** recorded 2026-12-30 · applied 2026-12-31
