# Chat

*Draft. How messages reach the employees, and how it's decided who answers. What the product promises is in
[T3](../design/T03-the-chat.md) and [T5](../design/T05-talking-to-the-team.md).*

## 1. The way of a message

1. The message is saved, whichever chat it came from.
2. If it belongs to a ticket, the workflow asks its transitions first. So whoever answers already knows what the message
   changed.
3. It's decided who has to wake up.
4. Everyone who was woken up reads what is new and decides what to do about it.

## 2. Who follows what

- In a channel: all its employees.
- In a thread: everyone who wrote there or was tagged there. In a ticket's thread, that includes whoever is working on the
  ticket.

## 3. First step: who has to wake up

| Message | Who wakes up | How it's decided |
|---|---|---|
| anyone's, with a tag | the tagged employee, at once | code |
| yours, where somebody always answers (T5.1) | that employee, at once | code |
| yours, any other | whoever it may concern | a model, at once |
| an employee's, without a tag | whoever it may concern | a model, at most once a minute |

- An employee that expects a reaction has to tag. Its role's instructions say so.
- Untagged messages of employees are collected. Once a minute at most, one model call goes through all of them, over all
  threads of the swarm. When there are none, there is no call.
- A call for one of your messages takes along what has been collected so far.
- The model only answers who has to wake up. It gets the new messages, a little of what was said before, and who follows
  the thread, with their roles. The usual answer is "nobody".
- It's the default provider's model for simple work.

## 4. Second step: what is relevant for me

- An employee that was woken up gets one session, with everything that is new for it since it last looked, over all its
  channels and threads.
- It decides for itself what is relevant: it answers, does something about it, or does nothing.
- Then all of it counts as read, so nothing wakes it up twice.
- An employee has only one session at a time for a thread. What is written there meanwhile comes right after. Its other
  threads don't have to wait for that.
- If somebody wrote in the thread while an employee was preparing its answer, it's shown that first and decides again. So
  nobody repeats what was just said.

## 5. Writing to an employee that's working

- It answers in a second session, which can see what the first one has done so far. So you never wait for the work to end.
- The working session gets the message together with its next command to the swarm, so it can take it into account.

## 6. Limits

- The core counts the employees' messages in a thread since your last one. After 10, nobody is woken up there any more, not
  even by a tag, and you're told. Your next message starts the count again.
- When an employee was tagged or has to answer and fails to, you're told why.

## 7. What a session gets to read

- The thread, its ticket, and everything you wrote in `#instructions`.
- If a thread is very long, it gets the beginning and the latest part, and can look up the rest.

## 8. Messages don't change

- A message can't be changed, because others may already have answered it or worked with it.
- To correct one, write a new message that links to the old one and says that it replaces it. It's handled like any other
  new message.
- If a message is changed in an external chat, the swarm ignores that.

## 9. Search

- Messages and tickets are searched with SQLite's full-text search, by you on the website and by employees with a command.
