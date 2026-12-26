"""The CI agent puts right what is small when the whole suite failed on an epic, and names what isn't.

It works in a container of its own like everybody else, on CI's worktree. Only its commands run on the machine, where
the suite runs too.
"""

import threading
from collections import deque
from pathlib import Path
from typing import Any

from swarm_cafe.core.inputs import CiResult
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner import request
from swarm_cafe.runner.agent import LOOK, OVER, AgentRun, Ending
from swarm_cafe.runner.ci import has_passed, open_request, unlisted_fixes
from swarm_cafe.runner.commands import Misused, Problems, Refused, split
from swarm_cafe.runner.containers import ContainersFailed, Job, package_folders
from swarm_cafe.runner.desk import Shop, logged, output, the_end
from swarm_cafe.runner.gates import BROKE, STOPPED, TAIL, VERIFY, GateRun
from swarm_cafe.runner.roles import forms
from swarm_cafe.runner.roles.shared import Does, no_result, only_file
from swarm_cafe.runner.tool import Reply

TRIES = 3  # so many fixes can fail before what is left is a real problem
RUN = 'Use `swarm run "<command>"`. It runs on the machine, in the project\'s folder.'
HAND_IN = 'Use `swarm hand-in --fix "<what you fixed>"`, with a --fix for each thing.'
PROBLEMS = "Use `swarm problems <file>`."
LEFT = "Hand in what is left with `swarm problems`"


class Fixes(Does):
    commit: str  # what is checked out, with everything that was handed in. The epic's branch is there too
    base: str  # the version of main in it

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.ci)
        self.caches = shop.home.ci_caches
        self._folder = shop.home.ci_worktree
        self._failed = 0  # fixes after which the suite failed all the same
        self._output = ""  # of the suite, when it failed last
        self.commit = ""  # until the work begins
        self._ran = 0
        self.commands = {
            "verify": self._verify,
            "run": self._run,
            "hand-in": self._hand_in,
            "problems": self._problems,
            **self.commands,
        }

    def workplace(self) -> Checkout:
        worktrees = self.shop.worktrees
        self.commit = worktrees.tip(self.epic)
        self.base = worktrees.base(self.epic, self.commit, task=False)
        return worktrees.ci(self._folder, self.commit)

    def request(self) -> str:
        tree = self.shop.worktrees.central.tree(self.commit)
        file = self.shop.desk.ask(lambda core: core.failed_suite(self.epic, tree))
        self._output = "" if file is None else logged(Path(file))
        return request.fix(self.run.employee, self.ticket, self.commit, self.base, self._output)

    def over(self, ending: Ending) -> None:
        """What isn't handed in goes with the next checkout there."""
        self._put_branch_back()

    # ---- its commands -----------------------------------------------------------------------------------------------

    def _run(self, words: list[str]) -> Reply:
        command = " ".join(words).strip()
        if not command:
            raise Misused(RUN)
        self._ran += 1
        name = f"run-{self.run.work.id}-{self._ran}"
        file = self.shop.home.gates / f"{name}.log"
        file.parent.mkdir(parents=True, exist_ok=True)
        _, variables = package_folders(self.caches, self.shop.settings.tools)
        tail, count = deque[str](maxlen=TAIL), 0
        writing = threading.Lock()  # a line can still come while the end is written
        with file.open("w", encoding="utf-8") as log:
            log.write(f"{command}\n")

            def heard(line: str) -> None:
                nonlocal count
                with writing:
                    if not log.closed:
                        log.write(line + "\n")
                        tail.append(line)
                        count += 1

            job = Job(name, ("sh", "-c", command), self._folder, (), variables, {})
            try:
                running = self.shop.machine.start(job, heard)
            except ContainersFailed as failed:
                raise Refused(str(failed)) from None
            try:
                while (code := running.wait(LOOK)) is None and not self.run.is_over:
                    pass
            finally:
                running.kill()  # nothing that it started goes on
            with writing:
                said = the_end(tuple(tail), count)
                log.flush()
        self.run.record.say("run", self.shop.clock(), command=command, code=code, file=str(file), output=said)
        if code is None:
            return OVER
        return Reply(code == 0, f"{said}\n(exit code {code})".lstrip())

    def _verify(self, words: list[str]) -> Reply:
        if words:
            raise Misused("`swarm verify` takes nothing else. It always runs the whole suite on all files as they are.")
        tree = self._tree()
        result = self._suite(tree)
        if isinstance(result, Reply):
            return result
        if result is not None and not result.ok:
            return Reply(False, f"The suite failed.\n\n{self._output}")
        said = "The suite passed." if result is not None else "The suite has passed on exactly these files before."
        return Reply(True, f"{said} That only counts once it's handed in, so use `swarm hand-in`.")

    def _hand_in(self, words: list[str]) -> Reply:
        shop, worktrees, work = self.shop, self.shop.worktrees, self.run.work
        if self._failed >= TRIES:
            raise Refused(f"{self._failed} fixes haven't made the suite pass. {LEFT}")
        wrong = Problems(HAND_IN)
        alone, given = split(wrong, words, "--fix")
        wrong.unknown(alone)
        fixes = tuple(" ".join(fix.split()) for fix in given.get("--fix", []))  # each is one line of the commit
        if not all(fixes):
            wrong.misused("a --fix is empty")
        tree = self._tree()
        changed = tree != worktrees.central.tree(self.commit)
        if changed and not fixes:
            wrong.misused("files are changed, so say what you fixed with --fix")
        if fixes and not changed:
            wrong.add("nothing changed, so there is no fix to hand in")
        if not changed and not shop.desk.ask(lambda core: has_passed(shop, core, tree)):
            wrong.add(f"the suite hasn't passed on these files. Fix what's wrong, or see with `swarm {VERIFY}`")
        wrong.add(*worktrees.refusals_of_ci(self.commit, tree, shop.settings.protected))
        wrong.done()
        if changed:
            with self.run.undecided() as goes_on:
                if not goes_on:
                    return OVER
                commit = worktrees.fix(self.epic, self._folder, self.commit, work.id, work.employee, fixes, tree)
            if commit is None:
                back = f"git update-ref {worktrees.central.epic(self.epic)} {self.commit}"
                raise Refused(
                    "the epic's branch was moved with Git, and only the swarm may do that. "
                    f'Your files stay as they are. Put it back with `swarm run "{back}"`, and hand in again'
                )
            self.commit = commit
            shop.reached("fix committed")
            open_request(shop, self.epic, commit, self.base)
        result = self._suite(tree)
        if isinstance(result, Reply):
            return result
        if result is not None and not result.ok:
            return self._still_fails()
        shop.reached("suite passed")
        passed = self._result(
            ok=True,
            output=None if result is None else output(result),
            seconds=None if result is None else result.seconds,
        )
        if not shop.desk.ask(lambda core: has_passed(shop, core, tree)):
            raise Refused("nobody has seen the suite pass on these files. Hand in again")
        self._put_branch_back()
        count = len(passed.small_fixes)
        what = "without a fix" if count == 0 else f"after {count} fix{'' if count == 1 else 'es'}"
        return self.run.hand_in(passed, Ending("handed_in", f"the suite passes {what}"), "The suite passes")

    def _still_fails(self) -> Reply:
        self._failed += 1
        said = f"Your fix is on the epic's branch, but the suite still fails.\n\n{self._output}"
        if self._failed < TRIES:
            return Reply(False, said)
        return Reply(False, f"{said}\n\nThat was the last try. {LEFT}. What you change from now on is thrown away.")

    def _problems(self, words: list[str]) -> Reply:
        found = forms.problems(self.run.file(only_file(words, PROBLEMS)))
        given = self._result(ok=False, findings=found, output=self._output or None)
        if wrong := self.run.refusals(given):
            raise Refused(*wrong)
        self._put_branch_back()
        what = "a real problem" if len(found) == 1 else f"{len(found)} real problems"
        return self.run.hand_in(given, Ending("handed_in", f"the CI agent found {what}"), "It's handed in")

    # ---- small things -----------------------------------------------------------------------------------------------

    def _put_branch_back(self) -> None:
        """Before anybody else goes on with it: what the agent moved it to with Git on the machine is no result."""
        if self.commit:
            self.shop.worktrees.put_branch_back(self.epic, self.commit)

    def _tree(self) -> str:
        return self.shop.worktrees.tree_of(self._folder)

    def _suite(self, tree: str) -> GateRun | None | Reply:
        """On the files as they are. None: it has passed on them before. A reply when there is no result."""
        result, _ = self.run.gate(VERIFY, tree, self._tree)
        if result is not None and result.why in (STOPPED, BROKE):
            return no_result(result, "The suite")
        if result is not None and not result.ok:
            self._output = output(result)
        return result

    def _result(self, **values: Any) -> CiResult:
        fixes = unlisted_fixes(self.shop, self.epic, self.commit, self.base)
        there = {"sha": self.commit, "base": self.base, "small_fixes": fixes}
        return CiResult(id=self.run.id("ci"), **self.by, **there, **values)
