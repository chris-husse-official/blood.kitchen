# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 26*

### 19 Employees stop talking among themselves only when they'd go on without end

**Context.** R5.4-2 stops employees after 10 messages in a thread without a word from you. The number was never asked. The limit is there against employees that answer each other without end, but 10 is few enough to stop a normal discussion, which then waits for you.
**Decision.** The limit on messages between employees in a thread without a word from you is only there against endless loops. It is a setting, 50 by default. When a thread reaches it, nobody is woken up there until you write again, and you're told.
**Automated.** false
**Affected.** R5.4-2
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 20 A ticket's conversation is on the ticket, not in the channels

**Context.** R4.7-1 says that every ticket has its own thread. That reads as if tickets were threads in the chat's channels, and it doesn't say how a wish written in #product and the epic made from it belong together.
**Decision.** Every epic, story and task has a conversation attached to it. It's visible on the ticket only, not in the channels. Activity shows when something was added to one. Tickets can be referenced wherever there is a conversation. The epic and its stories are created from a thread in #product, where the epic is then linked. While you review it, you can comment directly on the epic or a story, and the product manager answers there. You can comment on a task too, but that's mostly for when it's blocked because it needs an answer from you.
**Automated.** false
**Affected.** R4.2-6, R4.2-8, R4.7-1, R4.7-3, R4.7-4, R4.7-5, R4.9-4, R5.1-5, R5.5-1, R5.5-2, R6.3-3, R7.4-4, R7.4-5, R10.2-2, R10.6-1, R10.6-2
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 21 You can always write on a ticket on the website

**Context.** R10.6-2 lets you write on a ticket "unless the chat is read-only", which it is with an external chat (R10.1-4). Since decision 20, a ticket's conversation isn't in the chat any more, so with an external chat you could write in it nowhere. This was ruled by the agreement of `/answer-doubt`'s two answers, not by the owner.
**Decision.** You can always write in a ticket's conversation on the website, whichever chat or board the swarm uses. With an external chat, only the channels and their threads are read-only there. A comment on an external board still belongs to the same conversation.
**Automated.** overruled by 23
**Affected.** R10.1-4, R10.6-2
**Source.** [Q1](reviews/2026-12-27-step-4-chat-core-1.md#Q1%20Writing%20on%20a%20ticket%20when%20the%20swarm%20uses%20an%20external%20chat)
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 22 Signing in is one integrated command, `swarmcafe login`

**Context.** R1.1-1 calls the command `swarmcafe auth`. For Claude it asks you to run `claude setup-token` in another terminal and to paste the token that it prints.
**Decision.** You sign in with `swarmcafe login`. It's integrated: you don't have to run `claude setup-token` yourself or copy anything around.
**Automated.** false
**Affected.** R1.1-1
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 23 An external chat makes only the chat read-only, an external ticket system only the tickets

**Context.** Asked whether you can always write on a ticket on the website, even with an external chat. The rules said yes, whichever chat or board is connected. That goes too far: the chat and the tickets are separate. Replaces decision 21.
**Decision.** Tickets are read-only on the website only if an external ticket system is connected. If an external chat is connected, only the chat is read-only there. The two are separate.
**Automated.** false
**Source.** [Q1](reviews/2026-12-27-step-4-chat-core-1.md#Q1%20Writing%20on%20a%20ticket%20when%20the%20swarm%20uses%20an%20external%20chat)
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 24 You can always write on the website, and it's mirrored to what is connected

**Context.** The rules make the chat on the website read-only with an external chat. But the swarm stores everything itself, whatever is connected, and has to send its employees' answers to the connected chat anyway. Locking the website was a mistake to begin with. Replaces decision 23, and with it decision 21.
**Decision.** You can always write on the website, in the chat and on tickets, whatever is connected. When an external chat or ticket system is connected, the website shows that, and what you write also appears there. The two are independent: an external chat mirrors only the chat, an external ticket system only the tickets and their comments.
**Automated.** false
**Affected.** R10.1-4, R10.1-6
**Source.** [Q1](reviews/2026-12-27-step-4-chat-core-1.md#Q1%20Writing%20on%20a%20ticket%20when%20the%20swarm%20uses%20an%20external%20chat)
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 25 Tickets have comments

**Context.** Since decision 20, the rules say that a ticket has a conversation. That reads as if tickets had a chat. Chat is chat and the ticket system is the ticket system, and an external ticket system has comments too. Changes the wording of decision 20, not what it says otherwise.
**Decision.** Tickets have comments, not a conversation or a chat. Where the rules speak of a ticket's conversation, they say comments.
**Automated.** false
**Affected.** T4.7, R4.7-1, R4.7-5, R4.9-4, R4.10-4, R5.5-1, R5.5-2, R6.3-3, R10.2-2, R10.6-1, R10.6-2
**Status.** recorded 2026-12-27 · applied 2026-12-27
