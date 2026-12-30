"""The chat on the command line, until there is a website: that of a project, or `#help`."""

import re
import sqlite3
import uuid
from collections.abc import Callable, Generator, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import TextIO

from swarm_cafe.chat import reading as chat
from swarm_cafe.chat import saving, search, waking
from swarm_cafe.chat.reading import Message, Place
from swarm_cafe.chat.saving import Post, React, Seen
from swarm_cafe.chat.search import FoundTicket
from swarm_cafe.chat.team import HELP, HUMAN, Team
from swarm_cafe.chat.text import tags
from swarm_cafe.core import shown
from swarm_cafe.projects.store import Refusal
from swarm_cafe.runner.commands import listed
from swarm_cafe.store.db import empty, in_use

SAID = 50  # so many messages are shown, the last ones
THREADS = 20  # of a channel are shown, the latest ones
FOUND = 50  # so many results of a search are shown, the newest ones


class Talk:
    def __init__(
        self,
        team: Team,
        option: str,
        serve: str,
        database: Path,
        saved: Callable[[], AbstractContextManager[sqlite3.Connection | None]],
        coming: Callable[[], list[Post | React | Seen]],
        put: Callable[[Post | React | Seen], None],
        say: Callable[[str], None],
        out: TextIO,
        projects: Sequence[str] = (),
    ):
        """`option`: what a command needs to be about this chat. `serve`: how its swarm is started. `database`: the one
        that runs has its lock. `saved`: what is in it, and None before the first start. `coming`: what you wrote and
        read, and the swarm hasn't taken in yet. `put`: leaves something there. `projects`: those with a chat of their
        own, when this is `#help`."""
        self._team = team
        self._option = option
        self._serve = serve
        self._database = database
        self._saved = saved
        self._coming = coming
        self._put = put
        self._say = say
        self._out = out
        self._projects = projects

    def chat(self, words: list[str], replaces: str | None) -> int:
        if replaces is not None and words[:1] != ["write"]:
            raise Refusal(f"--replaces is only for `swarmcafe chat{self._option} write`")
        match words:
            case []:
                self._news(self._team)
            case ["read", where]:
                self._read_there(self._team, where)
            case ["write", where, text]:
                self._write(self._team, where, text, replaces)
            case ["react", message, emoji]:
                with self._saved() as con:
                    given = React(_new_id(), HUMAN, self._message(con, message), emoji)
                    self._can_be_taken(con, self._team, given)
                self._send(given)
            case ["search", *some] if " ".join(some).strip():
                self._search(" ".join(some))
            case [("read" | "write" | "react" | "search") as what, *others]:
                raise Refusal(self._misused(what, len(others)))
            case _:
                how = "After it comes read, write, react or search, or nothing to see what's new for you"
                raise Refusal(f"`swarmcafe chat{self._option}` can't do that. {how}")
        return 0

    def _misused(self, what: str, words: int) -> str:
        after, meant = _AFTER[what]
        if what == "write" and words == 1:
            wrong = "the text is missing"
        elif words > 1:
            wrong = f"that's more than `{what}` takes"
        else:
            wrong = f"something is missing after `{what}`"
        return f"{wrong}. Use `swarmcafe chat{self._option} {what} {after}`, with {meant}"

    def _news(self, team: Team) -> None:
        coming = self._coming()  # first, so nothing is missed that the swarm takes in meanwhile
        with self._chat() as con:
            new = _unread(con, coming)
            written = {given.place for given in coming if isinstance(given, Post)}
            stopped = [place for place in waking.stopped(con, team) if place not in written]
            parts: list[str] = []
            if len(new) > SAID:
                parts.append(f"The last {SAID} of {len(new)} new messages:")
            by_place: dict[Place, list[Message]] = {}
            for message in new[-SAID:]:
                by_place.setdefault(message.place, []).append(message)
            parts += [conversation(con, place, messages) for place, messages in by_place.items()]
            if stopped:
                lines = [f"- {_where(con, place)}, which begins:\n{_beginning(con, place)}" for place in stopped]
                why = f"Employees have written {team.limit} messages or more there since your last one"
                parts.append(f"These have stopped. {why}. Write there, and they go on:\n" + "\n".join(lines))
        parts = parts or ["There is nothing new for you."]
        if self._projects:
            where = f"`swarmcafe chat{self._option} --project <name>` shows that of a project"
            parts.append(f"This is #{HELP}. {where}: {listed(self._projects)}.")
        self._show(parts)

    def _read_there(self, team: Team, where: str) -> None:
        coming = self._coming()
        with self._chat() as con:
            place = self._place(con, where)
            if place.channel is not None and place.thread is None:
                self._show(self._threads(con, team, place.channel))
                return
            messages = chat.messages(con, place)
            self._show([conversation(con, place, messages)] if messages else [f"Nobody has written {place} yet."])
            unread = any(message.place == place for message in _unread(con, coming))
        if unread:
            self._put(Seen(_new_id(), place, messages[-1].id))

    def _threads(self, con: sqlite3.Connection, team: Team, channel: str) -> list[str]:
        """The beginning and the end of each. So none of them counts as read."""
        threads = chat.threads(con, channel, THREADS)
        if not threads:
            if channel not in team.channels:
                there = ", ".join(f"#{one}" for one in team.channels)
                raise Refusal(f"there is no channel #{channel}, only {there}")
            return [f"Nobody has written in #{channel} yet."]
        parts: list[str] = []
        for one in threads:
            lines = [_message(one.first)]
            if one.answers > 1:
                lines.append(f"  … {one.answers - 1} more")
            if one.answers:
                lines.append(_message(one.last))
            parts.append("\n".join([f"{_head(con, one.first.place)}", *lines]))
        return [*parts, f"`swarmcafe chat{self._option} read <number>` shows all of a thread."]

    def _write(self, team: Team, where: str, text: str, replaces: str | None) -> None:
        with self._saved() as con:
            corrected = None if replaces is None else self._message(con, replaces)
            given = Post(_new_id(), HUMAN, self._place(con, where), text, corrected)
            self._can_be_taken(con, team, given)
        self._send(given)

    def _search(self, words: str) -> None:
        with self._chat() as con:
            found = search.find(con, words, FOUND)
            parts = [
                f"{one.level.capitalize()} {one.id}: {one.title}\n{_indented(one.text)}"
                if isinstance(one, FoundTicket)
                else conversation(con, one.place, [one])
                for one in found
            ]
        self._show(parts or ["Nothing has all these words."])

    def _place(self, con: sqlite3.Connection | None, where: str) -> Place:
        """`#dev` is a channel, `#12` a ticket, and a number is where that message is."""
        if re.fullmatch(r"#[0-9]+", where):
            number = _number(where[1:])
            if self._team.of_help:
                how = f"Say whose it is, with `swarmcafe chat{self._option} --project <name>`"
                raise Refusal(f"there are no tickets in #{HELP}. {how}")
            known_ticket(con, number, self._option)
            return Place(ticket=number)
        if where.startswith("#"):
            return Place(channel=where[1:])
        if not re.fullmatch(r"[0-9]+", where):
            how = 'Give a channel or a ticket in quotes, such as "#general" or "#12", or the number of a message'
            raise Refusal(f"{where!r} is no place in the chat. {how}")
        message = self._message(con, where)
        place = None if con is None else chat.place_of(con, message)
        assert place is not None  # else there was no such message
        return place

    def _message(self, con: sqlite3.Connection | None, number: str) -> int:
        if not re.fullmatch(r"[0-9]+", number):
            raise Refusal(f"{number!r} isn't the number of a message, such as 42")
        message, channel = _number(number), next(iter(self._team.channels))
        if con is None or chat.place_of(con, message) is None:
            how = f'`swarmcafe chat{self._option} read "#{channel}"` shows the latest ones there'
            raise Refusal(f"there is no message {message}. {how}")
        return message

    def _can_be_taken(self, con: sqlite3.Connection | None, team: Team, given: Post | React) -> None:
        if why := saving.refusal(con, team, given):
            raise Refusal(why)

    def _send(self, given: Post | React) -> None:
        self._put(given)
        if in_use(self._database):
            self._say("The swarm takes it in now.")
        else:
            self._say(f"The next start of the swarm takes it in. `{self._serve}` starts it.")

    @contextmanager
    def _chat(self) -> Generator[sqlite3.Connection]:
        """What is saved, and nothing before the first start."""
        with self._saved() as con:
            if con is not None:
                yield con
                return
        with empty() as con:
            yield con

    def _show(self, parts: list[str]) -> None:
        self._out.write("\n\n".join(parts) + "\n")


# ---- what it shows ---------------------------------------------------------------------------------------------------

_WHERE = 'a channel or a ticket in quotes, such as "#dev" or "#12", or the number of a message'
_AFTER = {  # what comes after each, and what that is
    "read": ("<where>", _WHERE),
    "write": ('<where> "<text>"', f"{_WHERE}, and the text in quotes too"),
    "react": ("<message> <emoji>", "the number of a message and an emoji, such as 👍"),
    "search": ('"<words>"', "the words that a message or a ticket has to have"),
}


def known_ticket(con: sqlite3.Connection | None, ticket: int, option: str) -> None:
    """Raises `Refusal` when there is no such ticket. `option`: what a command needs to be about its project."""
    # a number that is longer than any that SQLite has isn't one of a ticket either
    if con is None or ticket >= 2**63 or shown.place(con, ticket) is None:
        raise Refusal(f"there is no ticket {ticket}. `swarmcafe tickets{option}` shows which there are")


def conversation(con: sqlite3.Connection, place: Place, messages: list[Message]) -> str:
    """These messages of a thread or a ticket."""
    return "\n".join([_head(con, place), *map(_message, messages)])


def _head(con: sqlite3.Connection, place: Place) -> str:
    where = _where(con, place)
    return f"{where[0].upper()}{where[1:]}:"


def _beginning(con: sqlite3.Connection, place: Place) -> str:
    """The first line of its first message."""
    return _indented(chat.messages(con, place)[0].text.strip().splitlines()[0])


def _where(con: sqlite3.Connection, place: Place) -> str:
    if place.ticket is not None:
        return f"ticket {place.ticket}, {shown.title(con, place.ticket)}"
    return f"thread {place.thread} of #{place.channel}"


def _message(message: Message) -> str:
    more = ["for you"] if message.author != HUMAN and HUMAN in tags(message.text) else []
    if message.replaces is not None:
        more.append(f"replaces {message.replaces}")
    if message.replaced_by is not None:
        more.append(f"replaced by {message.replaced_by}")
    if message.woken:
        more.append(f"woken up: {', '.join(message.woken)}")
    more += [f"{emoji} {_name(author)}" for author, emoji in message.reactions]
    about = f" ({'; '.join(more)})" if more else ""
    at = f"{message.at.astimezone():%Y-%m-%d %H:%M}"
    return f"{message.id} {at} {_name(message.author)}{about}:\n{_indented(message.text)}"


def _name(author: str) -> str:
    return "You" if author == HUMAN else author


def _indented(text: str) -> str:
    return "\n".join(f"    {line}" for line in text.splitlines())


def _unread(con: sqlite3.Connection, coming: list[Post | React | Seen]) -> list[Message]:
    """What is new for you, without what you have read since the swarm took something in."""
    until: dict[Place, int] = {}
    for given in coming:
        if isinstance(given, Seen):
            until[given.place] = max(given.until, until.get(given.place, 0))
    return [message for message in chat.new_for_you(con) if message.id > until.get(message.place, 0)]


def _number(digits: str) -> int:
    """One that is longer than any number of a message or ticket is cut to one that nothing has either."""
    return int(digits[:18])


def _new_id() -> str:
    return f"chat-{uuid.uuid4().hex}"
