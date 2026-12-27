# Questions: feature/step-4-chat-core run 1

*The questions of this run that the docs did not settle, each with the answer the AI picked and an independent agent's; `/pose-questions` takes them to the owner, and the file stays on the branch as the record of what the AI did on its own and why.*

### Q1 Writing on a ticket when the swarm uses an external chat
**Where.** /design, consistency, `docs/design/T10-the-website.md` (R10.6-2)
**Question.** When the swarm uses an external chat, where can you write in a ticket's conversation, now that decision 20 shows it on the ticket only and not in the channels?
**Options.** (1) On the ticket on the website, whichever chat is used: only the channels are read-only with an external chat, and R10.6-2 loses its condition (2) It depends on the board: you write on the ticket's page unless the board is an external one, where you comment instead (3) R10.6-2 stays, and the conversation is also a thread in the external chat, an exception to decision 20
**Picked.** (1): decision 20 takes the conversation out of the chat, so an external chat no longer carries it, and R10.1-4 makes only the chat on the website read-only. A comment on an external board still belongs to the same conversation (R4.9-4).
**Subagent.** (1), agree.
**Acted on.** yes
**Status.** decision 21
**Differs.** The pages say that you can always write on a ticket on the website: `docs/architecture/website.md`, `docs/architecture/connectors.md` and B11 of the design record. No code or test acted on it.
