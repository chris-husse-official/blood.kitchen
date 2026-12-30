"""The chat: its commands, which every run has, and the session of an employee that was woken up in it."""

from collections.abc import Mapping, Sequence
from typing import Any

from swarm_cafe.chat.chat import Newer, Place, Post, React
from swarm_cafe.chat.reading import Message
from swarm_cafe.chat.text import references
from swarm_cafe.connectors.merge_requests import SignInRefused, Unreachable
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import NotAllowed, Note
from swarm_cafe.core.shown import Shown
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner import record, request
from swarm_cafe.runner.agent import AgentRun, ChatRun, Session
from swarm_cafe.runner.commands import Misused, Problems, Refused, as_number, split
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.talk import OVER, Command, Ending
from swarm_cafe.runner.tool import Reply
from swarm_cafe.workflow.types import Level

MESSAGE = (
    'Use `swarm message <where> "<text>"`. Where is a channel such as "#dev" for a new thread, the number of a message '
    'such as 42 for an answer in its thread, or a ticket such as "#12". `--replaces <number>` corrects one of yours.'
)
THREAD = 'Use `swarm thread 42` for the thread of message 42, or `swarm thread "#12"` for what is written on ticket 12.'
SEARCH = 'Use `swarm search "<words>"`. It finds messages and tickets that have all of them.'
REACT = "Use `swarm react <message> <emoji>`."
TICKET = "Use `swarm ticket <number>`."
NOTE = 'Use `swarm note <number> "<text>"`.'
FOUND = 20  # so many messages and tickets of a search
END = 6000  # characters of what its other session has said and done


class ChatCommands:
    """What every employee can do in the chat, whatever it's working on."""

    def __init__(self, run: Session, shop: Shop):
        self._run = run
        self._shop = shop
        self._me = run.employee.name
        self.commands: Mapping[str, Command] = {
            "message": self._message,
            "thread": self._thread,
            "search": self._search,
            "react": self._react,
        }

    def _message(self, words: list[str]) -> Reply:
        wrong = Problems(MESSAGE)
        alone, given = split(wrong, words, "--replaces")
        text, place, replaces = " ".join(alone[1:]).strip(), None, None
        if not text:
            wrong.misused("the text is missing")
        if alone:
            try:
                place = self._place(alone[0])
            except Refused as error:
                wrong.misused(*error.problems)
        for value in given.get("--replaces", [])[-1:]:
            replaces = as_number(value)
            if replaces is None:
                wrong.misused(f"{value!r} isn't the number of a message")
        try:
            wrong.done()
        except Refused as error:
            return _not_sent(error.problems, error.usage)
        assert place is not None
        # with the number of a message, it answers that one
        post = Post(self._run.id("message"), self._me, place, text, replaces, self._run.number, as_number(alone[0]))
        try:
            event = self._run.write(post)
        except Newer as error:
            return self._meanwhile(error)
        except NotAllowed as error:
            return _not_sent(error.problems)
        if event is None:
            return OVER
        self._shop.reached("message sent")
        return Reply(True, f"It's sent, as message {event}.")

    def _meanwhile(self, there: Newer) -> Reply:
        """Others were faster, so it decides again."""
        outcomes = self._outcomes(there.messages)
        said = request.messages(there.messages, outcomes, self._me, self._shop.settings.team)
        todo = "If your message still fits, send it again as it is. Otherwise change it, or leave it."
        return Reply(False, f"Nothing is sent yet. This was written meanwhile:\n\n{said}\n\n{todo}")

    def _outcomes(self, messages: Sequence[Message]) -> dict[int, str]:
        """What they settled, for those that say something about it."""

        def look(core: Core) -> dict[int, str]:
            return {one.id: text for one in messages if (text := core.chat.outcome(one))}

        return self._shop.desk.ask(look)

    def _thread(self, words: list[str]) -> Reply:
        if len(words) != 1 or words[0].startswith("#") and as_number(words[0][1:]) is None:
            raise Misused(THREAD)
        try:
            place = self._place(words[0])
        except Refused as error:
            return Reply(False, f"{error.problems[0]}. {THREAD}")
        title = None
        if place.ticket is not None:
            there = self._shop.desk.ask(lambda core: core.shown(place.ticket or 0))
            if there is None:
                return Reply(False, f"there is no ticket {place.ticket}. {THREAD}")
            title = there.title
        said = self._run.read(place)
        outcomes = self._outcomes([one for one in said if one.used_as is not None])
        return Reply(True, request.thread(place, title, said, outcomes, self._me, self._shop.settings.team))

    def _search(self, words: list[str]) -> Reply:
        text = " ".join(words).strip()
        if not text:
            raise Misused(SEARCH)
        there = self._shop.desk.ask(lambda core: core.chat.find(text, FOUND))
        return Reply(True, request.found(there, self._me, self._shop.settings.team))

    def _react(self, words: list[str]) -> Reply:
        number = as_number(words[0]) if len(words) == 2 else None
        if number is None:
            raise Misused(REACT)
        try:
            event = self._run.write(React(self._run.id("react"), self._me, number, words[1]))
        except NotAllowed as error:
            return Reply(False, str(error))
        return OVER if event is None else Reply(True, f"{words[1]} is on message {number}.")

    def _place(self, where: str) -> Place:
        """`#dev` is a channel, `#12` a ticket, and a number is where that message is."""
        if where.startswith("#"):
            ticket = as_number(where[1:])
            return Place(channel=where[1:]) if ticket is None else Place(ticket=ticket)
        message = as_number(where)
        if message is None:
            raise Refused(f"{where!r} is no place in the chat")
        place = self._shop.desk.ask(lambda core: core.chat.place_of(message))
        if place is None:
            raise Refused(f"there is no message {message}")
        return place


def _not_sent(problems: tuple[str, ...], usage: str = "") -> Reply:
    said = "Nothing is sent:\n" + "\n".join(f"- {problem}" for problem in problems)
    return Reply(False, f"{said}\n\n{usage}" if usage else said)


def _tickets(core: Core, messages: Sequence[Message]) -> list[Shown]:
    """That these messages are on, refer to or settled something for, and the epics that come from their threads."""
    numbers: dict[int, None] = {}
    for message in messages:
        on = [one for one in (message.place.ticket, message.used_for) if one is not None]
        wished = core.chat.linked_epics(message.place) if message.place.ticket is None else []
        numbers |= dict.fromkeys([*on, *wished, *references(message.text)])
    return [there for number in numbers if (there := core.shown(number)) is not None]


# ---- a session ------------------------------------------------------------------------------------------------------


class Chats:
    """An employee goes through all that is new for it. It's finished when nothing is left to do or to say."""

    def __init__(self, run: ChatRun, shop: Shop):
        self.limit = shop.settings.limits.answer
        self.in_ci = False
        self.commands: Mapping[str, Command] = {
            **ChatCommands(run, shop).commands,
            "ticket": self._ticket,
            "note": self._note,
        }
        self._run = run
        self._shop = shop
        on = {message.place.ticket for message in run.messages}
        self._about = on.pop() if len(on) == 1 else None  # the ticket that all of them are on
        self._copied: AgentRun | None = None  # the work whose files are here

    def workplace(self) -> Checkout:
        """With the files of what the employee is working on, unless the messages are about something else.

        Otherwise on the newest commit of the ticket that it's about, if it's one and its epic has a branch. Else on
        main.
        """
        worktrees = self._shop.worktrees
        tickets = self._shop.desk.ask(lambda core: _tickets(core, self._run.messages))
        work = self._work(tickets)
        if work is not None and (not tickets or work.ticket.epic in [one.epic for one in tickets]):
            copy = self._copy_of(work)
            if copy is not None:
                self._copied = work
                return copy
        one = tickets[0] if len(tickets) == 1 else None
        if one is not None and worktrees.has_branch(one.epic):
            commit = worktrees.newest(one.epic, one.id if one.level == Level.TASK else None)
        else:
            commit = self._main()
        return worktrees.reading(commit)

    def _main(self) -> str:
        """The latest one, or the last one that is here while a service is away."""
        try:
            return self._shop.epics.main()
        except Unreachable, SignInRefused:
            commit = self._shop.epics.last_main()
            assert commit is not None  # else the swarm wouldn't have started
            return commit

    def _work(self, about: Sequence[Shown]) -> AgentRun | None:
        """What the employee is working on now. Of several the one that the messages are about, if there is one."""
        on, epics = {one.id for one in about}, {one.epic for one in about}
        works = [work for work in self._run.works if not work.decided]
        return min(works, key=lambda work: (work.ticket.id not in on, work.ticket.epic not in epics), default=None)

    def _copy_of(self, work: AgentRun) -> Checkout | None:
        """None: it has no files yet, or it ended meanwhile, and then they can be those of somebody else."""
        if work.checkout is None:
            return None
        try:
            copy = self._shop.worktrees.copy(work.checkout.folder)
        except GitFailed, OSError:
            return None
        if work.decided:
            self._shop.worktrees.give_back(copy)
            return None
        return copy

    def _working(self, about: Sequence[Shown]) -> request.Working | None:
        work = self._copied or self._work(about)
        if work is None:
            return None
        return request.Working(work.ticket, record.end(work.record.path, END), work is self._copied)

    def request(self) -> str:
        """With what was written since it was started. It has seen that too then."""
        run, team = self._run, self._shop.settings.team

        def look(core: Core) -> tuple[list[request.News], list[Shown], list[str], list[Shown] | None]:
            places = dict.fromkeys(message.place for message in run.messages)
            since = [message for place in places for message in core.chat.newer(run.number, place)]
            messages = (*run.messages, *since)
            new = {message.id for message in messages}
            must = {message.id for message in core.chat.unanswered(run.number)}
            news: list[request.News] = []
            for place in places:
                on = None if place.ticket is None else core.shown(place.ticket)
                title = None if on is None else on.title
                said = core.chat.read(run.number, place)  # without what is left for the next session
                outcomes = {one.id: text for one in said if one.id in new and (text := core.chat.outcome(one))}
                news.append(request.News(place, title, said, new, must, outcomes, core.chat.linked_epics(place)))
            return news, _tickets(core, messages), core.chat.begun(run.number), self.epics(core)

        news, about, begun, epics = self._shop.desk.ask(look)
        return request.chat(run.employee, team, news, about, begun, epics, self._working(about))

    def epics(self, core: Core) -> list[Shown] | None:
        """All that are open, in their order. None: that isn't for this role."""
        return None

    def over(self, ending: Ending) -> None:
        if self._run.checkout is not None:
            self._shop.worktrees.give_back(self._run.checkout)

    def pause(self) -> Mapping[str, Any]:
        return {}

    def go_on(self, kept: Mapping[str, Any], checkout: Checkout) -> None:
        pass

    # ---- its commands -----------------------------------------------------------------------------------------------

    def _ticket(self, words: list[str]) -> Reply:
        number = self._about if not words else as_number(words[0].removeprefix("#")) if len(words) == 1 else None
        if number is None:
            raise Misused(TICKET)
        there = self._shop.desk.ask(lambda core: core.shown(number))
        return Reply(False, f"There is no ticket {number}.") if there is None else Reply(True, request.ticket(there))

    def _note(self, words: list[str]) -> Reply:
        """Nobody reads the chat again for it. On a ticket, everybody who works on it does."""
        number, run = self._about, self._run
        if len(words) > 1 and (first := words[0].removeprefix("#")).isdecimal():
            number, words = as_number(first), words[1:]
            if number is None:  # it's longer than that of any ticket
                raise Refused(f"there is no ticket {first}")
        text = " ".join(words).strip()
        if number is None or not text:
            raise Misused(NOTE)
        if self._shop.desk.ask(lambda core: core.place(number)) is None:
            raise Refused(f"there is no ticket {number}")
        who: dict[str, Any] = {"role": run.employee.role, "employee": run.employee.name}
        event, _ = run.hand_on(Note(id=run.id("note"), ticket=number, text=text, **who))
        return (
            OVER if event is None else Reply(True, f"It's noted on ticket {number}. Everybody who works on it sees it.")
        )
