"""The product manager starts epics, reviews them when they're built, and alone changes protected files."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import (
    Agree,
    Cancel,
    CheckedAgainstMain,
    ConflictSolved,
    Note,
    ProtectedChanged,
    Reorder,
    Say,
)
from swarm_cafe.core.messages import Message
from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import Conflict, Shown
from swarm_cafe.repo.epics import Misfits
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import Checkout, Worktrees
from swarm_cafe.runner import record, request
from swarm_cafe.runner.agent import OVER, AgentRun, Command, Ending, MessagesRun, Session
from swarm_cafe.runner.commands import Misused, Problems, Refused, split
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.gates import BROKE, STOPPED
from swarm_cafe.runner.roles import forms
from swarm_cafe.runner.roles.shared import ASK, Answers, Does, InTheEpic, Reviews, no_result, only_file, the_message
from swarm_cafe.runner.tool import Reply
from swarm_cafe.workflow.types import PRODUCT_MANAGER

ORDER = "Use `swarm order <epic> <epic>…`, the first one first. They swap their places."
CANCEL = 'Use `swarm cancel <number> "<why>"`, for an epic or a story.'
START = "`swarm start` takes nothing else. When something has to be settled first, use `swarm ask`."
PROTECT = 'Use `swarm protect --message "<what you changed>"`.'
SAY = 'Use `swarm say "<text>"`, or `swarm say <number> "<text>"` about a ticket.'
AGREED = 'Use `swarm agreed <epic> "<the owner\'s words>"`, only when that was a clear yes.'
NOTE = 'Use `swarm note <number> "<text>"`.'
SMALL = 0  # the small worktree for messages, as others have the number of their ticket. No ticket has this one
PLANNED = "A coder will have to put that right"
WITH_A_FINDING = "A coder puts that right only when your review has a finding for it, so hand one in"
SOLVED = Ending("handed_in", "the product manager solved the conflict in the protected files")


class Epics:
    """What the product manager can do with epics in every request."""

    def __init__(self, run: Session, shop: Shop):
        self._run = run
        self._shop = shop
        self.commands: Mapping[str, Command] = {"epic": self._epic, "order": self._order, "cancel": self._cancel}

    def _epic(self, words: list[str]) -> Reply:
        run, shop = self._run, self._shop
        there = forms.epic(run.file(only_file(words, "Use `swarm epic <file>`.")))
        # which approval it needs is decided now, and later settings don't change it
        event, goes_on = run.hand_on(replace(there, id=run.id("epic"), approval=shop.settings.approval))
        if event is None or not goes_on:
            return OVER
        shop.reached("epic written")
        epics_first = shop.desk.ask(lambda core: core.created(event))
        if there.ticket is None:
            epic, *stories = epics_first
            return Reply(True, f"It's epic {epic}, with {_stories(stories)}. The owner is asked to agree to it.")
        new = f" It has {_stories(epics_first)} now." if epics_first else ""
        return Reply(True, f"Epic {there.ticket} is changed.{new} What changed needs the owner's yes.")

    def _order(self, words: list[str]) -> Reply:
        run, wrong = self._run, Problems(ORDER)
        wrong.misused(*(f"{word!r} isn't the number of an epic" for word in words if not word.isdecimal()))
        if len(words) < 2:
            wrong.misused("an order needs two epics or more")
        epics = tuple(int(word) for word in words if word.isdecimal())
        given = Reorder(id=run.id("order"), epics=epics, role=PRODUCT_MANAGER)
        wrong.add(*run.refusals(given))
        wrong.done()
        event, _ = run.hand_on(given)
        return OVER if event is None else Reply(True, f"They come in this order now: {', '.join(words)}.")

    def _cancel(self, words: list[str]) -> Reply:
        if not words or not words[0].isdecimal():
            raise Misused(CANCEL)
        run, number, why, wrong = self._run, int(words[0]), " ".join(words[1:]).strip(), Problems(CANCEL)
        if not why:
            wrong.misused("the reason is missing")
        given = Cancel(id=run.id("cancel"), ticket=number, role=PRODUCT_MANAGER, text=why)
        wrong.add(*run.refusals(given))
        wrong.done()
        event, goes_on = run.hand_on(given, Ending("handed_in", f"the product manager cancelled {number}: {why}"))
        if event is None:
            return OVER
        said = f"Ticket {number} is cancelled, once a merge in it that has begun is finished."
        return Reply(True, said) if goes_on else Reply(True, f"{said} You're finished, so stop now.", ends=True)


def _stories(numbers: list[int]) -> str:
    if len(numbers) == 1:
        return f"the story {numbers[0]}"
    return f"the stories {', '.join(map(str, numbers[:-1]))} and {numbers[-1]}"


class Protects:
    """Changes to protected files, and what the owner said about the epic, while its commit is checked out."""

    def __init__(self, part: InTheEpic, who_fixes: str = PLANNED):
        """`who_fixes`: how it goes on when check fails with what was changed."""
        self._part = part
        self._who_fixes = who_fixes
        self.commands: Mapping[str, Command] = {"protect": self._protect, "agreed": self._agreed}

    def left(self) -> list[str]:
        """What isn't committed would be gone without a word, so it's a problem."""
        part, worktrees = self._part, self._part.shop.worktrees
        left = worktrees.protected(part.commit, worktrees.tree(part.epic), part.shop.settings.protected)
        if not left:
            return []
        return [f"you changed {', '.join(left)}. Commit that with `swarm protect` first, or put it back as it was"]

    def before_asking(self, words: list[str]) -> None:
        """Asking ends the run too."""
        left = self.left()
        try:
            self._part.somebody(words, ASK)
        except Misused as error:
            if left:
                raise Refused(*left, usage=str(error)) from None
            raise
        if left:
            raise Refused(*left)

    def _agreed(self, words: list[str]) -> Reply:
        text = " ".join(words).strip()
        if not text:
            raise Misused('Use `swarm agreed "<the owner\'s words>"`, only when that was a clear yes.')
        run = self._part.run
        event, goes_on = run.hand_on(Agree(id=run.id("agreed"), ticket=self._part.epic, text=text))
        if event is None or not goes_on:
            return OVER
        return Reply(True, "It's noted that the owner agreed to the epic and its stories as they are now.")

    def _protect(self, words: list[str]) -> Reply:
        part, shop, run = self._part, self._part.shop, self._part.run
        worktrees, wrong = shop.worktrees, Problems(PROTECT)
        message = _message(wrong, words)
        tree = worktrees.tree(part.epic)
        wrong.add(*worktrees.refusals_of_protected(part.commit, tree, shop.settings.protected))
        wrong.done()
        checked = _checked(part, tree, self._who_fixes)
        if isinstance(checked, Reply):
            return checked
        failed, said_of_it = checked
        work = run.work
        with run.undecided() as goes_on:
            if not goes_on:
                return OVER
            onto = part.commit
            sha = worktrees.commit_protected(part.epic, work.id, work.employee, message, tree)
            # Without this line, nobody would know after a crash what the commit on the branch is
            said = {"onto": onto, "sha": sha, "files": worktrees.changed(onto, sha), "check_failed": failed}
            run.record.say("protect", shop.clock(), **said)
            given = protected_changed(worktrees, part.epic, work, said)
            if given is None:
                raise GitFailed("the epic's branch has moved meanwhile")
            worktrees.move_to(part.epic, sha)
            part.commit = sha
            shop.reached("protected committed")
            _, goes_on = run.hand_on(given)
        return Reply(True, f"It's committed.{said_of_it}") if goes_on else OVER


def _message(wrong: Problems, words: list[str]) -> str:
    alone, given = split(wrong, words, "--message")
    wrong.unknown(alone)
    return the_message(wrong, given)


def _checked(part: Does, tree: str, who_fixes: str = PLANNED) -> tuple[str | None, str] | Reply:
    """What check says when it fails, which doesn't refuse anything here, and what the agent is told about it.

    A reply when there is no result that counts.
    """
    result, now = part.run.check(tree)
    if result is not None and result.why in (STOPPED, BROKE):
        return no_result(result)
    if result is not None and not result.ok:
        failed = output(result)
        said = f" But check fails with it. {who_fixes}:\n\n{failed}"
        return failed, said + part.also_changed(tree, now)
    if now != tree:
        return part.files_changed("Nothing is handed in yet", tree, now, "use `swarm protect` again")
    return None, ""


# ---- the kinds of work ----------------------------------------------------------------------------------------------


class Starts(InTheEpic):
    """An epic that has room. It starts, or the owner is asked."""

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.plan)
        self._protects = Protects(self)
        self._misfits: Misfits | None = None
        self.commands = {"start": self._start, **self._protects.commands, **Epics(run, shop).commands, **self.commands}

    def workplace(self) -> Checkout:
        """The branch can be on a newer main than when the last protected file was changed."""
        self.commit = self.shop.worktrees.tip(self.epic)
        self._misfits = self.shop.epics.misfits(self.epic)
        return self.shop.worktrees.review(self.epic, self.commit)

    def request(self) -> str:
        return request.start(self.run.employee, self.ticket, self._misfits)

    def _start(self, words: list[str]) -> Reply:
        wrong = Problems(START)
        wrong.unknown(words)
        wrong.add(*self._protects.left())
        missing = self.shop.desk.ask(lambda core: core.not_agreed(self.epic))
        if missing is not None:
            wrong.add(missing)
        given = CheckedAgainstMain(id=f"work-{self.run.work.id}-start", ok=True, **self.by)
        wrong.add(*self.run.refusals(given))
        wrong.done()
        return self.run.hand_in(given, Ending("handed_in", "the product manager started it"), "It's started")

    def _ask(self, words: list[str]) -> Reply:
        self._protects.before_asking(words)
        return super()._ask(words)


class ReviewsEpic(Reviews):
    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop)
        self._protects = Protects(self, WITH_A_FINDING)
        self.commands = {**self.commands, **self._protects.commands, **Epics(run, shop).commands}

    def left_undone(self) -> list[str]:
        return self._protects.left()

    def _ask(self, words: list[str]) -> Reply:
        self._protects.before_asking(words)
        return super()._ask(words)


class AnswersAboutEpics(Answers):
    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop)
        self.commands = {**self.commands, **Epics(run, shop).commands}


class Solves(InTheEpic):
    """A conflict with main in protected files. Nobody else may change those."""

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.answer)
        self.commands = {"protect": self._protect, **Epics(run, shop).commands, **self.commands}
        self._conflict: Conflict | None = None

    @property
    def conflict(self) -> Conflict:
        assert self._conflict is not None  # else nobody would have started this
        return self._conflict

    def workplace(self) -> Checkout:
        self._conflict = self.shop.desk.ask(lambda core: core.conflict(self.epic))
        self.commit = self.shop.worktrees.tip(self.epic)
        return self.shop.epics.solve(self.epic, self.conflict.base)

    def request(self) -> str:
        return request.conflict(self.run.employee, self.ticket, self.conflict)

    def _protect(self, words: list[str]) -> Reply:
        shop, run, there, work = self.shop, self.run, self.conflict, self.run.work
        worktrees, wrong = shop.worktrees, Problems(PROTECT)
        message = _message(wrong, words)
        tree = worktrees.tree(self.epic)
        wrong.add(*shop.epics.refusals(self.epic, there.base, tree, there.protected))
        wrong.done()
        main_is_in = shop.desk.ask(lambda core: core.main_can_come_in(self.epic, there))
        checked = _checked(self, tree) if main_is_in else (None, "")  # else the other files still have marks
        if isinstance(checked, Reply):
            return checked
        failed, said_of_it = checked
        with run.undecided() as goes_on:
            if not goes_on:
                return OVER
            who = (there.finding, there.base, work.id, work.employee)
            sha = shop.epics.solved(self.epic, *who, message, tree)
            said = {"onto": self.commit, "sha": sha, "finding": there.finding, "main_is_in": main_is_in}
            run.record.say("solved", shop.clock(), **said, check_failed=failed)
            given = conflict_solved(worktrees, self.epic, work, {**said, "check_failed": failed})
            if given is None:
                raise GitFailed("the epic's branch has moved meanwhile")
            shop.reached("conflict solved")
            return run.hand_in(given, SOLVED, f"It's solved.{said_of_it}".rstrip("."))


class GoesThroughMessages:
    """What the owner said, about any ticket or about none. It's finished when nothing is left to do or to say."""

    def __init__(self, run: MessagesRun, shop: Shop):
        self.limit = shop.settings.limits.answer
        self.caches = shop.home.caches
        self.commands: Mapping[str, Command] = {
            "say": self._say,
            "agreed": self._agreed,
            **Epics(run, shop).commands,
            "ticket": self._ticket,
            "note": self._note,
        }
        self._run = run
        self._shop = shop
        about = {message.ticket for message in run.messages}
        self._about = about.pop() if len(about) == 1 else None  # the ticket of all of them

    def workplace(self) -> Checkout:
        """On the epic's branch when all of them are about one that has a branch."""
        worktrees, epics = self._shop.worktrees, self._shop.desk.ask(self._epics)
        only = next(iter(epics)) if len(epics) == 1 else None
        branch = None if only is None else worktrees.central.commit(worktrees.central.epic(only))
        return worktrees.small(SMALL, branch or self._shop.epics.main())

    def _epics(self, core: Core) -> set[int | None]:
        """That the messages are about. None: one is about no ticket."""
        places = [None if one.ticket is None else core.place(one.ticket) for one in self._run.messages]
        return {None if place is None else place.epic for place in places}

    def request(self) -> str:
        new = self._run.messages

        def look(core: Core) -> tuple[list[Message], list[Shown], list[Shown], list[str]]:
            before = {one.id: one for about in {None, *self._epics(core)} for one in core.conversation(about)}
            for one in new:
                before.pop(one.id, None)
            numbers = sorted({one.ticket for one in new if one.ticket is not None})
            about, epics = (
                [there for ticket in tickets if (there := core.shown(ticket)) is not None]
                for tickets in (numbers, [epic.id for epic in core.open_epics()])
            )
            return [before[id] for id in sorted(before)], about, epics, core.begun([one.id for one in new])

        return request.messages(self._run.employee, new, *self._shop.desk.ask(look))

    def over(self, ending: Ending) -> None:
        self._shop.worktrees.drop_small(SMALL)

    def _say(self, words: list[str]) -> Reply:
        number, text = self._numbered(words, SAY)
        ticket = self._about if number is None else number
        given = Say(id=self._run.id("say"), ticket=ticket, text=text, run=self._run.number)
        event, _ = self._run.hand_on(given)
        if event is None:
            return OVER
        self._shop.reached("said")
        self._shop.say(f"product manager{'' if ticket is None else f', about {ticket}'}: {text}")
        return Reply(True, "The owner sees it.")

    def _agreed(self, words: list[str]) -> Reply:
        number, text = self._numbered(words, AGREED)
        if number is None:
            raise Misused(AGREED)
        event, _ = self._run.hand_on(Agree(id=self._run.id("agreed"), ticket=number, text=text))
        return (
            OVER if event is None else Reply(True, f"It's noted that the owner agreed to epic {number} as it is now.")
        )

    def _ticket(self, words: list[str]) -> Reply:
        if len(words) != 1 or not words[0].isdecimal():
            return Reply(False, "Use `swarm ticket <number>`.")
        there = self._shop.desk.ask(lambda core: core.shown(int(words[0])))
        return Reply(False, f"There is no ticket {words[0]}.") if there is None else Reply(True, request.ticket(there))

    def _note(self, words: list[str]) -> Reply:
        number, text = self._numbered(words, NOTE)
        ticket = self._about if number is None else number
        if ticket is None:
            raise Misused(NOTE)
        who: dict[str, Any] = {"role": PRODUCT_MANAGER, "employee": self._run.employee.name}
        event, _ = self._run.hand_on(Note(id=self._run.id("note"), ticket=ticket, text=text, **who))
        return (
            OVER if event is None else Reply(True, f"It's noted on ticket {ticket}. Everybody who works on it sees it.")
        )

    @staticmethod
    def _numbered(words: list[str], usage: str) -> tuple[int | None, str]:
        """A text, and the ticket before it if there is one."""
        number = int(words[0]) if len(words) > 1 and words[0].isdecimal() else None
        text = " ".join(words if number is None else words[1:]).strip()
        if not text:
            raise Misused(usage)
        return number, text


# ---- what the core gets, also after a crash -------------------------------------------------------------------------


def protected_changed(worktrees: Worktrees, epic: int, work: Work, said: Mapping[str, Any]) -> ProtectedChanged | None:
    """Moves the epic's branch there, unless it is already. `said`: the line `protect` in the file of its run.

    None: somebody else has moved it.
    """
    if not worktrees.advance(epic, said["onto"], said["sha"]):
        return None
    return ProtectedChanged(
        id=f"work-{work.id}-protect-{said['sha']}",
        ticket=epic,
        work=work.id,
        sha=said["sha"],
        files=tuple(said["files"]),
        check_failed=said["check_failed"],
    )


def conflict_solved(worktrees: Worktrees, epic: int, work: Work, said: Mapping[str, Any]) -> ConflictSolved | None:
    """The same for the line `solved`. The branch only moves when main is in with it."""
    if said["main_is_in"] and not worktrees.advance(epic, said["onto"], said["sha"]):
        return None
    return ConflictSolved(
        id=f"work-{work.id}-solved",
        ticket=epic,
        employee=work.employee,
        work=work.id,
        finding=said["finding"],
        solution=said["sha"],
        main_is_in=said["main_is_in"],
        check_failed=said["check_failed"],
    )


def found_again(worktrees: Worktrees, epic: int, work: Work, file: Path) -> ProtectedChanged | ConflictSolved | None:
    """What a killed run had committed last. The core may know it already, and then nothing changes."""
    ways: list[tuple[str, Callable[..., ProtectedChanged | ConflictSolved | None]]] = [
        ("solved", conflict_solved),
        ("protect", protected_changed),
    ]
    for line, again in ways:
        said = record.last(file, line)
        if said is not None:
            return again(worktrees, epic, work, said)
    return None
