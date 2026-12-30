"""What several roles do: the commands that everybody has, reviews, and answers to questions."""

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from swarm_cafe.core.inputs import Ask, Note, PassOn, Problem, Review
from swarm_cafe.core.inputs import Reply as Answered
from swarm_cafe.core.shown import Shown
from swarm_cafe.repo.worktrees import Checkout, Worktrees
from swarm_cafe.runner import request
from swarm_cafe.runner.agent import AgentRun
from swarm_cafe.runner.commands import ASKED, NAMES, Misused, Problems, as_number, split
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.gates import BROKE, STOPPED, GateRun
from swarm_cafe.runner.roles import forms
from swarm_cafe.runner.roles.chat import ChatCommands
from swarm_cafe.runner.talk import OVER, Command, Ending
from swarm_cafe.runner.tool import Reply
from swarm_cafe.workflow.types import PRODUCT_MANAGER, Level

ASK = 'Use `swarm ask <role> "<question>"`. You can ask the {}.'
REVIEW = 'Use `swarm review [--findings <file>] [--changed-test <name>]… --text "<what you looked at>"`.'
NOTE = 'Use `swarm note "<text>"`, or `swarm note <number> "<text>"` for another ticket.'
ANSWER = 'Use `swarm answer "<your answer>"`.'
PASS = 'Use `swarm pass <role> "<why somebody else has to answer it>"`. You can pass it on to the {}.'


class Does:
    """What every role can do in every request."""

    def __init__(self, run: AgentRun, shop: Shop, limit: timedelta):
        self.limit = limit
        self.in_ci = False
        self.run = run
        self.shop = shop
        self.ticket = run.ticket
        self.epic = run.ticket.epic
        self.who: dict[str, Any] = {"role": run.work.role, "employee": run.work.employee}
        self.by: dict[str, Any] = {
            "ticket": run.ticket.id,
            "work": run.work.id,
            **self.who,
        }  # whoever hands something in
        self.commands: Mapping[str, Command] = {
            "ticket": self._ticket,
            "note": self._note,
            "ask": self._ask,
            **ChatCommands(run, shop).commands,
        }

    def pause(self) -> Mapping[str, Any]:
        return {}

    def go_on(self, kept: Mapping[str, Any], checkout: Checkout) -> None:
        pass

    # ---- its commands -----------------------------------------------------------------------------------------------

    def _ticket(self, words: list[str]) -> Reply:
        number = as_number(words[0]) if words else self.ticket.id
        if len(words) > 1 or number is None:
            return Reply(False, "Use `swarm ticket`, or `swarm ticket <number>` for another one of your epic.")
        there = self.shop.desk.ask(lambda core: core.shown(number))
        if there is None or not self.sees(there.epic):
            return Reply(False, f"There is no ticket {number} in your epic.")
        return Reply(True, request.ticket(there))

    def sees(self, epic: int) -> bool:
        """Only the product manager has to do with all epics."""
        return epic == self.epic or self.run.work.role == PRODUCT_MANAGER

    def _note(self, words: list[str]) -> Reply:
        said, number = str(self.ticket.id), self.ticket.id
        if len(words) > 1 and words[0].isdecimal():
            said, number, words = words[0], as_number(words[0]), words[1:]
        text = " ".join(words).strip()
        wrong = Problems(NOTE)
        if not text:
            wrong.misused("the text is missing")
        place = None if number is None else self.shop.desk.ask(lambda core: core.place(number))
        if place is None or not self.sees(place.epic):
            wrong.add(f"there is no ticket {said} in your epic")
        wrong.done()
        assert number is not None  # else there is no such ticket
        event, _ = self.run.hand_on(Note(id=self.run.id("note"), ticket=number, text=text, **self.who))
        return (
            OVER if event is None else Reply(True, f"It's noted on ticket {number}. Everybody who works on it sees it.")
        )

    def _ask(self, words: list[str]) -> Reply:
        role, text = self.somebody(words, ASK)
        given = Ask(id=f"work-{self.run.work.id}-ask", asked=role, text=text, **self.by)
        reply = self.run.hand_in(given, Ending("asked", f"it asked the {role}: {text}"), "The question is asked")
        self.shop.reached("asked")
        return reply

    def somebody(self, words: list[str], usage: str) -> tuple[str, str]:
        """Another role and what is said to it."""
        others = [role for role in ASKED if role != self.run.work.role]
        role = words[0].replace("-", "_") if words else ""
        text = " ".join(words[1:]).strip()
        if role not in others or not text:
            raise Misused(usage.format(", ".join(others)))
        return role, text

    # ---- check ------------------------------------------------------------------------------------------------------

    def _check(self, words: list[str]) -> Reply:
        if words:
            return Reply(False, "`swarm check` takes nothing else. It always runs on all files as they are.")
        tree = self.shop.worktrees.tree(self.epic)
        result, now = self.run.check(tree)
        if result is None:
            return Reply(True, "Check has passed on exactly these files before.")
        if result.why in (STOPPED, BROKE):
            return no_result(result)
        if not result.ok:
            return Reply(False, f"Check failed.\n\n{output(result)}{self.also_changed(tree, now)}")
        if now != tree:
            return self.files_changed("Check passed, but that doesn't count", tree, now, "run it again")
        return Reply(True, f"Check passed.\n\n{output(result)}".rstrip())

    def files_changed(self, said: str, before: str, now: str, todo: str) -> Reply:
        return Reply(False, f"{said}. These files changed while check ran, so {todo}:\n{self._changed(before, now)}")

    def also_changed(self, before: str, now: str) -> str:
        """What comes after the output of a check that failed."""
        if now == before:
            return ""
        return f"\n\nThese files changed while check ran:\n{self._changed(before, now)}"

    def _changed(self, before: str, now: str) -> str:
        return "\n".join(f"- {file}" for file in self.shop.worktrees.changed(before, now))


def no_result(result: GateRun, gate: str = "Check") -> Reply:
    if result.why == STOPPED:
        return OVER
    return Reply(False, f"{gate} couldn't run to its end, so there is no result. Try again.\n\n{output(result)}")


def only_file(words: list[str], usage: str) -> str:
    """The one file that a command takes."""
    if len(words) != 1:
        raise Misused(usage)
    return words[0]


def the_message(wrong: Problems, given: Mapping[str, list[str]]) -> str:
    """The last one counts."""
    message = given.get("--message", [""])[-1:]
    if message and not message[0].strip():  # else it's said already that nothing comes after it
        wrong.misused("The message is missing")
    return "".join(message).strip()


def one_file(wrong: Problems, given: Mapping[str, list[str]], option: str) -> str | None:
    """The file of an option that can be left out."""
    files = given.get(option, [])
    if len(files) > 1:
        wrong.misused(f"{option} is there {len(files)} times, but only one file can be handed in")
    return files[0] if len(files) == 1 else None


# ---- in the epic's worktree -----------------------------------------------------------------------------------------


class InTheEpic(Does):
    """Works on exactly one commit. What is changed there is removed afterwards."""

    commit: str

    def workplace(self) -> Checkout:
        self.commit = self.ticket.commit or self.shop.worktrees.tip(self.epic)
        return self.shop.worktrees.review(self.epic, self.commit)

    def over(self, ending: Ending) -> None:
        self.shop.worktrees.put_back(self.epic)

    def pause(self) -> Mapping[str, Any]:
        return {"commit": self.commit}

    def go_on(self, kept: Mapping[str, Any], checkout: Checkout) -> None:
        self.commit = kept["commit"]


class Reviews(InTheEpic):
    """A task or an epic."""

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.answer)
        self.commands = {"review": self._review, **self.commands}

    def request(self) -> str:
        worktrees, me = self.shop.worktrees, self.ticket
        is_task = me.level == Level.TASK
        base = worktrees.base(self.epic, self.commit, task=is_task)
        before = me.reviewed.get(self.run.work.role)
        last = None
        if before is not None:
            changed = worktrees.changed_since(self.epic, before, self.commit, task=is_task)
            since = worktrees.compare(before, self.commit)
            last = request.Before(worktrees.called(before), changed, since)
        commit, all_of_it = worktrees.called(self.commit), worktrees.compare(base, self.commit)
        return request.review(self.run.employee, me, commit, all_of_it, last)

    def _review(self, words: list[str]) -> Reply:
        wrong = Problems(REVIEW)
        alone, given = split(wrong, words, "--findings", "--changed-test", "--text")
        wrong.unknown(alone)
        text = " ".join(given.get("--text", [])).strip()
        if not text:
            wrong.misused("the text is missing")
        found: tuple[Problem, ...] = ()
        if file := one_file(wrong, given, "--findings"):
            with wrong.reading():
                found = forms.findings(self.run.file(file))
        wrong.add(*self.left_undone())
        work = self.run.work
        review = Review(
            id=f"work-{work.id}-review",
            sha=self.commit,
            findings=found,
            changed_tests=tuple(given.get("--changed-test", [])),
            text=text,
            **self.by,
        )
        wrong.add(*self.run.refusals(review))
        wrong.done()
        what = {0: "approved it", 1: "has 1 finding"}.get(len(found), f"has {len(found)} findings")
        reply = self.run.hand_in(review, Ending("handed_in", f"the {NAMES[work.role]} {what}"), "It's reviewed")
        self.shop.reached("reviewed")
        return reply

    def over(self, ending: Ending) -> None:
        """Only an accepted review counts for the next one. A killed run gets here with the next start."""
        shown = self.shop.desk.ask(lambda core: core.shown(self.ticket.id))
        assert shown is not None
        keep_reviewed(self.shop.worktrees, shown, self.run.work.role)
        super().over(ending)

    def left_undone(self) -> list[str]:
        """What has to be done before the review, and only this role knows about."""
        return []


def keep_reviewed(worktrees: Worktrees, there: Shown, role: str) -> None:
    """Keeps the commit of this role's last accepted review, if there is one."""
    commit = there.reviewed.get(role)
    if commit is not None:
        worktrees.keep_reviewed(there.id, role, commit)


# ---- questions ------------------------------------------------------------------------------------------------------


class Answers(Does):
    """Somebody asked this role something about a ticket."""

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.answer)
        others = {verb: command for verb, command in self.commands.items() if verb != "ask"}
        self.commands = {"answer": self._answer, "pass": self._pass, **others}

    def workplace(self) -> Checkout:
        me = self.ticket
        commit = self.shop.worktrees.newest(self.epic, me.id if me.level == Level.TASK else None)
        return self.shop.worktrees.reading(commit)

    def request(self) -> str:
        return request.question(self.run.employee, self.ticket)

    def over(self, ending: Ending) -> None:
        if self.run.checkout is not None:
            self.shop.worktrees.give_back(self.run.checkout)

    def _answer(self, words: list[str]) -> Reply:
        wrong = Problems(ANSWER)
        alone, _ = split(wrong, words)
        text = " ".join(alone).strip()
        if not text:
            wrong.misused("the answer is missing")
        wrong.done()
        return self.answered(Answered(id=self._id("answer"), ticket=self.ticket.id, text=text, **self.who))

    def answered(self, given: Answered) -> Reply:
        ending = Ending("handed_in", f"the {NAMES[given.role]} answered: {given.text}")
        return self.run.hand_in(given, ending, "It's answered")

    def _pass(self, words: list[str]) -> Reply:
        to, why = self.somebody(words, PASS)
        work = self.run.work
        given = PassOn(id=self._id("pass"), to=to, text=why, **self.by)
        ending = Ending("handed_in", f"the {NAMES[work.role]} passed the question on to the {to}: {why}")
        return self.run.hand_in(given, ending, "It's passed on")

    def _id(self, what: str) -> str:
        return f"work-{self.run.work.id}-{what}"
