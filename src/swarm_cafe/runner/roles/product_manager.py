"""The product manager starts epics, reviews them when they're built, and alone changes protected files."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import (
    Agree,
    Cancel,
    CheckedAgainstMain,
    ConflictSolved,
    ProtectedChanged,
    Reorder,
    TurnDown,
)
from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import Conflict, Shown
from swarm_cafe.projects.adopting import adopt
from swarm_cafe.projects.store import Refusal
from swarm_cafe.repo.epics import Misfits
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import Checkout, Worktrees
from swarm_cafe.runner import record, request
from swarm_cafe.runner.agent import MOVED_ON, AgentRun, ChatRun, Session
from swarm_cafe.runner.commands import Misused, Problems, Refused, as_number, split
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.gates import BROKE, STOPPED
from swarm_cafe.runner.halting import Lost
from swarm_cafe.runner.roles import forms
from swarm_cafe.runner.roles.chat import Chats
from swarm_cafe.runner.roles.shared import ASK, Answers, Does, InTheEpic, Reviews, no_result, only_file, the_message
from swarm_cafe.runner.talk import OVER, Command, Ending
from swarm_cafe.runner.tool import Reply
from swarm_cafe.workflow.types import PRODUCT_MANAGER

WRITE = 'Use `swarm epic <file> --agreed "<the owner\'s words>"`, only after a clear yes to exactly what is in it.'
EPIC = "Use `swarm epic <file>`. `--for <message>` says which message a new one comes from."
ORDER = "Use `swarm order <epic> <epic>…`, the first one first. They swap their places."
CANCEL = 'Use `swarm cancel <number> "<why>"`, for an epic or a story. `--owner-knows`: the owner knows what stays.'
START = "`swarm start` takes nothing else. When something has to be settled first, use `swarm ask`."
PROTECT = 'Use `swarm protect --message "<what you changed>"`.'
AGREED = 'Use `swarm agreed <epic> "<the owner\'s words>"`, only when that was a clear yes.'
ADOPT = "Use `swarm adopt <repository>`. The name can be left out when the project has only one."
PLANNED = "A coder will have to put that right"
WITH_A_FINDING = "A coder puts that right only when your review has a finding for it, so hand one in"
TURN_DOWN = 'Use `swarm turn-down <number of the change> "<the owner\'s words>"`, only after a clear no to it.'
TURNED_DOWN = Ending("handed_in", "the product manager turned down what the owner doesn't want after all")
WRITTEN = Ending("handed_in", "the product manager changed the stories as the owner agreed")
SOLVED = Ending("handed_in", "the product manager solved the conflict in the protected files")


class Epics:
    """What the product manager can do with epics in every request."""

    def __init__(self, run: Session, shop: Shop, wishes: Sequence[int] = (), *, writes: bool = False):
        """`wishes`: one new message of each place that it's about, where a new epic can come from. `writes`: the
        epic is being built, and gets what the owner agreed to. That ends the work."""
        self._run = run
        self._shop = shop
        self.wishes = wishes
        self._writes = writes
        self.commands: Mapping[str, Command] = {"epic": self._epic, "order": self._order, "cancel": self._cancel}

    def _epic(self, words: list[str]) -> Reply:
        run, shop = self._run, self._shop
        wrong = Problems(EPIC)
        alone, given = split(wrong, words, "--for", *(("--agreed",) if self._writes else ()))
        wished_in = None
        for value in given.get("--for", [])[-1:]:
            wished_in = as_number(value)
            if wished_in is None:
                wrong.misused(f"{value!r} isn't the number of a message")
        wrong.done()
        there = forms.epic(run.file(only_file(alone, EPIC)))
        if there.ticket is None and wished_in is None and self.wishes:
            if len(self.wishes) > 1:
                wrong.misused("this session is about several threads or tickets, so say which message it comes from")
            wrong.done()
            wished_in = self.wishes[0]
        # which approval it needs is decided now, and later settings don't change it
        values = {"id": run.id("epic"), "approval": shop.settings.approval, "wished_in": wished_in}
        agreed = " ".join(given.get("--agreed", [])).strip() or None
        event, goes_on = run.hand_on(replace(there, **values, agreed=agreed), WRITTEN if agreed else MOVED_ON)
        if event is not None and agreed is not None:
            shop.reached("epic written")
            return Reply(True, f"Epic {there.ticket} is changed. You're finished, so stop now.", ends=True)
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
        wrong.misused(*(f"{word!r} isn't the number of an epic" for word in words if as_number(word) is None))
        if len(words) < 2:
            wrong.misused("an order needs two epics or more")
        epics = tuple(number for word in words if (number := as_number(word)) is not None)
        given = Reorder(id=run.id("order"), epics=epics, role=PRODUCT_MANAGER)
        wrong.add(*run.refusals(given))
        wrong.done()
        event, _ = run.hand_on(given)
        return OVER if event is None else Reply(True, f"They come in this order now: {', '.join(words)}.")

    def _cancel(self, words: list[str]) -> Reply:
        run, wrong = self._run, Problems(CANCEL)
        alone, given_too = split(wrong, words, flags=("--owner-knows",))
        number = as_number(alone[0]) if alone else None
        if number is None:
            raise Misused(CANCEL)
        why, knows = " ".join(alone[1:]).strip(), "--owner-knows" in given_too
        if not why:
            wrong.misused("the reason is missing")
        given = Cancel(id=run.id("cancel"), ticket=number, role=PRODUCT_MANAGER, text=why, knows_what_stays=knows)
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

    def go_on(self, kept: Mapping[str, Any], checkout: Checkout) -> None:
        super().go_on(kept, checkout)
        self._conflict = self.shop.desk.ask(lambda core: core.conflict(self.epic))
        if self._conflict is None:
            raise Lost("the conflict isn't there any more")

    def request(self) -> str:
        there = self.conflict
        main = self.shop.worktrees.called(there.base, there.files)
        return request.conflict(self.run.employee, self.ticket, there, main)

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


class ChangesStories(InTheEpic):
    """The owner agreed to a large change that somebody wants on the merge request. The stories say it first."""

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.plan)
        self._protects = Protects(self)
        about_epics = Epics(run, shop, writes=True).commands
        mine: Mapping[str, Command] = {
            "epic": self._epic,
            "turn-down": self._turn_down,
            "protect": self._protects.commands["protect"],
        }
        self.commands = {**self.commands, **about_epics, **mine}
        self._write = about_epics["epic"]

    def request(self) -> str:
        wanted = self.shop.desk.ask(lambda core: core.agreed_changes(self.epic))
        return request.stories(self.run.employee, self.ticket, wanted)

    def _epic(self, words: list[str]) -> Reply:
        wrong = Problems(WRITE)
        wrong.add(*self._protects.left())
        wrong.done()
        return self._write(words)

    def _turn_down(self, words: list[str]) -> Reply:
        number, text = as_number(words[0]) if words else None, " ".join(words[1:]).strip()
        if number is None or not text:
            raise Misused(TURN_DOWN)
        wrong = Problems(TURN_DOWN)
        wrong.add(*self._protects.left())
        wrong.done()
        given = TurnDown(id=self.run.id("turn-down"), ticket=self.epic, change=number, text=text)
        event, goes_on = self.run.hand_on(given, TURNED_DOWN)
        if event is None:
            return OVER
        said = f"Change {number} is turned down, and whoever asked for it hears why."
        if goes_on:
            return Reply(True, f"{said} Go on with the others.")
        return Reply(True, f"{said} You're finished, so stop now.", ends=True)

    def _ask(self, words: list[str]) -> Reply:
        self._protects.before_asking(words)
        return super()._ask(words)


class ChatsAboutEpics(Chats):
    """In the chat: a wish becomes an epic, and the owner's yes is handed in."""

    def __init__(self, run: ChatRun, shop: Shop):
        super().__init__(run, shop)
        about_epics = Epics(run, shop, [*{message.place: message.id for message in run.messages}.values()])
        self.commands = {**self.commands, **about_epics.commands, "agreed": self._agreed, "adopt": self._adopt}
        self._wishes = about_epics.wishes

    def epics(self, core: Core) -> list[Shown] | None:
        return [there for epic in core.open_epics() if (there := core.shown(epic.id)) is not None]

    def _agreed(self, words: list[str]) -> Reply:
        """Nobody knows here which epic is meant, so it comes first."""
        number = as_number(words[0].removeprefix("#")) if words else None
        text = " ".join(words[1:]).strip()
        if number is None or not text:
            raise Misused(AGREED)
        event, _ = self._run.hand_on(Agree(id=self._run.id("agreed"), ticket=number, text=text))
        if event is None:
            return OVER
        return Reply(True, f"It's noted that the owner agreed to epic {number} as it is now.")

    def _adopt(self, words: list[str]) -> Reply:
        """The owner wants it, so nobody has to agree to the epic."""
        if len(words) > 1:
            raise Misused(ADOPT)
        shop, given = self._shop, (*words, None)[0]
        wished_in = self._wishes[0] if len(self._wishes) == 1 else None
        about = shop.worktrees, shop.home.name, given, shop.settings.approval, wished_in
        with self._run.undecided() as goes_on:
            if not goes_on:
                return OVER
            try:
                epic = shop.desk.ask(lambda core: adopt(core, *about))
            except Refusal as refusal:
                return Reply(False, f"Nothing is written. {refusal}.")
        return Reply(
            True, f"It's epic {epic}. It's Ready already, since the owner asked for it, and goes on by itself."
        )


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
