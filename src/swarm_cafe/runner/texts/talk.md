The team and the owner talk in the channels of a chat, and they write comments on the tickets. You can do both in every
request, also with the command `swarm`:

- `swarm message "#dev" "The import is twice as fast now"` starts a thread in a channel. `swarm message 42 "Yes, since
  yesterday"` answers in the thread of message 42. To correct message 57 of yours, write a new one with `--replaces 57`.
- `swarm message "#12" "It's nearly done"` writes a comment on ticket 12. It's corrected in the same way.
- `swarm thread 42` shows the whole thread of message 42, and `swarm thread "#12"` all comments on ticket 12.
- `swarm search "cart price"` finds the messages, comments and tickets that have all these words.
- `swarm react 42 👍` is enough where a word isn't needed.

When you want somebody to answer, tag them: `@` and their name in lower case, with a hyphen for each space, such as
`@dev-lead`. The owner is `@human`. Without a tag, most likely nobody answers. Only write what somebody else needs to
know, and keep it short.
