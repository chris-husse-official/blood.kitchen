"""A coder builds a task."""

from collections.abc import Mapping
from typing import Any

from swarm_cafe.core.inputs import Checked, CheckResult, Commit
from swarm_cafe.core.runs import Work
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner import request
from swarm_cafe.runner.agent import AgentRun
from swarm_cafe.runner.commands import Problems, split
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.gates import BROKE, STOPPED, GateRun
from swarm_cafe.runner.roles.shared import Does, no_result, the_message
from swarm_cafe.runner.talk import OVER, Ending
from swarm_cafe.runner.tool import Reply
from swarm_cafe.workflow.types import CODER

HANDED_IN = Ending("handed_in", "handed in")


class Builds(Does):
    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.coder)
        self._conflicts: tuple[str, ...] = ()
        self._main: str | None = None  # the version that comes in with this task
        self._solution: str | None = None  # what the product manager solved of that before
        self._solved: tuple[str, ...] = ()
        self.commands = {**self.commands, "check": self._check, "hand-in": self._hand_in}

    def workplace(self) -> Checkout:
        worktrees, me, where = self.shop.worktrees, self.ticket.id, self.ticket.repository
        comes = self.shop.desk.ask(lambda core: core.main_to_bring(me))
        if comes is None or worktrees.versions.contains(worktrees.tip(self.epic), comes.base):
            checkout = worktrees.prepare(self.epic, me, where)
        else:
            self._main = worktrees.called(comes.base)
            self._solution, self._solved = comes.solution, comes.solved
            checkout = worktrees.prepare(
                self.epic, me, where, main=comes.base, solution=comes.solution, solved=comes.solved
            )
        self._conflicts = checkout.conflicts
        return checkout

    def request(self) -> str:
        worktrees = self.shop.worktrees
        there = (self._conflicts, self.run.before, self._main)
        return request.coder(self.run.employee, self.ticket, *there, alone=worktrees.alone)

    def over(self, ending: Ending) -> None:
        """What isn't handed in is saved for the next coder."""
        if ending.how != "handed_in":
            work = self.run.work
            self.shop.worktrees.save_unfinished(self.epic, self.ticket.id, work.id, work.employee, ending.why)

    def pause(self) -> Mapping[str, Any]:
        return {"main": self._main, "solution": self._solution, "solved": self._solved, "conflicts": self._conflicts}

    def go_on(self, kept: Mapping[str, Any], checkout: Checkout) -> None:
        self._main, self._solution = kept["main"], kept["solution"]
        self._solved, self._conflicts = tuple(kept["solved"]), tuple(kept["conflicts"])

    # ---- its commands -----------------------------------------------------------------------------------------------

    def _hand_in(self, words: list[str]) -> Reply:
        shop, task, work = self.shop, self.ticket, self.run.work
        wrong = Problems(_HAND_IN)
        message, tests, requires_ci = _what_is_handed_in(wrong, words)
        tree = shop.worktrees.tree(self.epic)  # from here on, it's about this one and not about the files
        given_to = (self.epic, task.id, tree, shop.settings.protected)
        wrong.add(*shop.worktrees.refusals(*given_to, solution=self._solution, solved=self._solved))
        wrong.misused(*shop.desk.ask(lambda core: core.wrong_tests(task.id, tests)))
        wrong.done()
        result, now = self.run.check(tree)
        if result is not None and result.why in (STOPPED, BROKE):
            return no_result(result)
        if result is not None and not result.ok:
            return self._refused(tree, now, result)
        if now != tree:
            return self.files_changed("Nothing is handed in yet", tree, now, "hand in again")
        shop.reached("tree checked")
        # A commit alone doesn't say this. After a crash, it's read from here
        said: dict[str, Any] = {
            "message": message,
            "tests": {str(rule): list(names) for rule, names in tests.items()},
            "requires_ci": requires_ci,
            "tree": tree,
            "output": None if result is None else output(result),
            "seconds": None if result is None else result.seconds,
        }
        with self.run.undecided() as goes_on:
            if not goes_on:
                return OVER
            self.run.record.say("hand-in", shop.clock(), **said)
            sha = shop.worktrees.commit(self.epic, task.id, work.id, work.employee, message, tree)
            shop.reached("committed")
            given = handed_in(work, sha, shop.worktrees.branch(task.id), said)
            return self.run.hand_in(given, HANDED_IN, "It's handed in")

    def _refused(self, tree: str, now: str, result: GateRun) -> Reply:
        """A hand-in that check refused. Too many of them and the task is stuck."""
        shown, work = output(result), self.run.work
        given = CheckResult(
            id=f"work-{work.id}-refused-{result.file.stem}",
            ticket=self.ticket.id,
            role=CODER,
            employee=work.employee,
            work=work.id,
            ok=False,
            tree=tree,
            output=shown,
            seconds=result.seconds,
        )

        _, goes_on = self.run.hand_on(given)
        said = f"Nothing is handed in, because check failed.\n\n{shown}{self.also_changed(tree, now)}"
        if goes_on:
            return Reply(False, said)
        return Reply(
            False, f"{said}\n\nIt failed too often, so somebody else decides how it goes on. {OVER.text}", ends=True
        )


# ---- what the core gets, also after a crash -------------------------------------------------------------------------


def handed_in(work: Work, sha: str, branch: str, said: Mapping[str, Any]) -> Commit:
    """`said`: the line `hand-in` in the file of its run."""
    return Commit(
        id=f"work-{work.id}-commit",
        ticket=work.ticket,
        employee=work.employee,
        work=work.id,
        sha=sha,
        branch=branch,
        text=said["message"],
        requires_ci=said.get("requires_ci", False),
        tests={int(rule): tuple(names) for rule, names in said["tests"].items()},
        check=Checked(tree=said["tree"], output=said["output"], seconds=said["seconds"]),
    )


# ---- small things ---------------------------------------------------------------------------------------------------

_HAND_IN = 'Use `swarm hand-in --message "<what you changed>" --test <rule>=<test>`, with a --test for each rule.'


def _what_is_handed_in(wrong: Problems, words: list[str]) -> tuple[str, dict[int, tuple[str, ...]], bool]:
    """The message, the tests by their rules, and whether it asks for a CI run."""
    alone, given = split(wrong, words, "--message", "--test", flags=("--require-ci",))
    wrong.unknown(alone)
    tests: dict[int, tuple[str, ...]] = {}
    for value in given.get("--test", []):
        rule, _, test = value.partition("=")
        if not (rule.strip().isascii() and rule.strip().isdecimal()) or not test.strip():
            wrong.misused(f"{value!r} isn't a rule's number and its test, such as 1=tests/test_a.py::test_b")
            continue
        tests[int(rule)] = (*tests.get(int(rule), ()), test.strip())
    return the_message(wrong, given), tests, "--require-ci" in given
