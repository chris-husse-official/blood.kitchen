"""The CI agent puts right what is small when something failed on an epic in CI, and names what isn't.

It works in a container of its own like everybody else, on CI's worktree. Only its commands run on the machine, where
the suite runs too.
"""

import threading
from collections import deque
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from swarm_cafe.connectors import merge_requests
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import CiResult
from swarm_cafe.core.shown import PROJECT_CI, FailedGate, again_id
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner import request
from swarm_cafe.runner.agent import LOOK, AgentRun
from swarm_cafe.runner.ci import goes_there, has_passed, open_request, run_again, save_place, unlisted_fixes, watched
from swarm_cafe.runner.commands import Misused, Problems, Refused, split
from swarm_cafe.runner.containers import ContainersFailed, Job, package_folders
from swarm_cafe.runner.desk import Shop, logged, output, the_end
from swarm_cafe.runner.epic_work import not_finished
from swarm_cafe.runner.gates import BROKE, CHECK, STOPPED, TAIL, VERIFY, GateRun
from swarm_cafe.runner.roles import forms
from swarm_cafe.runner.roles.shared import Does, no_result, only_file
from swarm_cafe.runner.talk import OVER, Ending
from swarm_cafe.runner.tool import Reply

TRIES = 3  # so many fixes can fail before what is left is a real problem
RUN = 'Use `swarm run "<command>"`. It runs on the machine, in the project\'s folder.'
HAND_IN = 'Use `swarm hand-in --fix "<what you fixed>"`, with a --fix for each thing.'
AGAIN = "`swarm again` takes nothing else. It runs all failed jobs of the project's CI once more."
PROBLEMS = "Use `swarm problems <file>`."
LEFT = "Hand in what is left with `swarm problems`"


class Fixes(Does):
    commit: str  # what is checked out, with everything that was handed in. The epic's branch is there too
    base: str  # the version of main in it

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.ci)
        self.in_ci = True
        self._folder = self._path = shop.home.ci_worktree  # the second is where commands run, once it's checked out
        self._failed = 0  # fixes after which the suite failed all the same
        self._last: FailedGate | None = None  # why this work began
        self._which = VERIFY  # the gate that failed last on what is handed in
        self._output = ""  # of what failed last
        self._here = shop.settings.gates[VERIFY].where != "project"  # whether the suite runs on the machine
        self._passed_on: set[str] = set()  # files on which a command of `swarm run` has passed
        self.commit = ""  # until the work begins
        self._ran = 0
        self.commands = {
            "verify": self._verify,
            "run": self._run,
            "hand-in": self._hand_in,
            "again": self._again,
            "problems": self._problems,
            **self.commands,
        }

    def workplace(self) -> Checkout:
        worktrees = self.shop.worktrees
        self.commit = worktrees.tip(self.epic)
        self.base = worktrees.base(self.epic, self.commit, task=False)
        save_place(self.shop, self.epic, self.commit, self.base)
        checkout = worktrees.ci(self._folder, self.commit)
        self._path = checkout.path
        return checkout

    def request(self) -> str:
        tree = self.shop.worktrees.content(self.commit)
        self._last = last = self.shop.desk.ask(lambda core: core.failed_suite(self.epic, tree))
        there = last is not None and last.gate == PROJECT_CI
        if last is not None:
            self._which = last.gate
            self._output = logged(Path(last.file), all_of_it=there)
            self._here = self._here or last.gate == VERIFY  # also when the project's CI doesn't run it any more
        # each one but the first came after a fix, or after the failed jobs ran again
        self._failed = max(0, self.shop.desk.ask(lambda core: core.failures_there(self.epic)) - 1)
        not_now = {*([] if self._here else ["verify"]), *([] if there else ["again"])}
        self.commands = {name: command for name, command in self.commands.items() if name not in not_now}
        worktrees = self.shop.worktrees
        given = (worktrees.called(self.commit), worktrees.compare(self.base, self.commit), self._which, self._output)
        return request.fix(self.run.employee, self.ticket, *given, here=self._here)

    def over(self, ending: Ending) -> None:
        """What isn't handed in goes with the next checkout there."""
        self._put_branch_back()

    def pause(self) -> Mapping[str, Any]:
        self._put_branch_back()
        return {
            "commit": self.commit,
            "base": self.base,
            "path": str(self._path),
            "failed": self._failed,
            "last": None if self._last is None else asdict(self._last),
            "which": self._which,
            "output": self._output,
            "here": self._here,
            "passed_on": sorted(self._passed_on),
            "ran": self._ran,
            "commands": [*self.commands],
        }

    def go_on(self, kept: Mapping[str, Any], checkout: Checkout) -> None:
        self.commit, self.base, self._path = kept["commit"], kept["base"], Path(kept["path"])
        self._failed, self._ran = kept["failed"], kept["ran"]
        self._last = None if kept["last"] is None else FailedGate(**kept["last"])
        self._which, self._output, self._here = kept["which"], kept["output"], kept["here"]
        self._passed_on = set(kept["passed_on"])
        self.commands = {name: command for name, command in self.commands.items() if name in kept["commands"]}

    # ---- its commands -----------------------------------------------------------------------------------------------

    def _run(self, words: list[str]) -> Reply:
        command = " ".join(words).strip()
        if not command:
            raise Misused(RUN)
        self._ran += 1
        name = f"run-{self.run.work.id}-{self._ran}"
        file = self.shop.home.gates / f"{name}.log"
        file.parent.mkdir(parents=True, exist_ok=True)
        _, variables = package_folders(self.shop.home.ci_caches, self.shop.tools_at(self.commit))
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

            job = Job(name, ("sh", "-c", command), self._path, variables, {})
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
        if code == 0:
            self._passed_on.add(self._tree())
        return Reply(code == 0, f"{said}\n(exit code {code})".lstrip())

    def _verify(self, words: list[str]) -> Reply:
        if words:
            raise Misused("`swarm verify` takes nothing else. It always runs the whole suite on all files as they are.")
        tree = self._tree()
        result = self._gate(VERIFY, tree)
        if isinstance(result, Reply):
            return result
        if result is not None and not result.ok:
            return Reply(False, f"The suite failed.\n\n{self._output}")
        said = "The suite passed." if result is not None else "The suite has passed on exactly these files before."
        return Reply(True, f"{said} That only counts once it's handed in, so use `swarm hand-in`.")

    def _hand_in(self, words: list[str]) -> Reply:
        shop, worktrees, work = self.shop, self.shop.worktrees, self.run.work
        if self._failed >= TRIES:
            raise Refused(f"{self._failed} tries haven't made it pass. {LEFT}")
        wrong = Problems(HAND_IN)
        alone, given = split(wrong, words, "--fix")
        wrong.unknown(alone)
        fixes = tuple(" ".join(fix.split()) for fix in given.get("--fix", []))  # each is one line of the commit
        if not all(fixes):
            wrong.misused("a --fix is empty")
        tree = self._tree()
        changed = tree != worktrees.content(self.commit)
        if changed and not fixes:
            wrong.misused("files are changed, so say what you fixed with --fix")
        if fixes and not changed:
            wrong.add("nothing changed, so there is no fix to hand in")
        if not changed and self._which == PROJECT_CI:
            wrong.add("the project's CI failed on these files. Fix what's wrong, or use `swarm again` if it isn't here")
        elif not changed and self._which == VERIFY and not shop.desk.ask(lambda core: has_passed(shop, core, tree)):
            wrong.add(f"the suite hasn't passed on these files. Fix what's wrong, or see with `swarm {VERIFY}`")
        # also after check failed on a fix: nothing here has run the tests that failed there since then
        began_there = self._last is not None and self._last.gate == PROJECT_CI
        if changed and not self._here and began_there and tree not in self._passed_on:
            wrong.add("no test has passed on the files as they are now. Run those that failed with `swarm run` first")
        wrong.add(*worktrees.refusals_of_ci(self.commit, tree, shop.settings.protected))
        wrong.done()
        title, tasks = shop.desk.ask(lambda core: core.contents(self.epic))
        with self.run.undecided() as goes_on:
            if not goes_on:
                return OVER
            if changed:
                commit = worktrees.fix(self.epic, self._folder, self.commit, work.id, work.employee, fixes, tree)
                if commit is None:
                    raise self._moved()
                self.commit = commit
                shop.reached("fix committed")
            # also without a fix: whoever committed one before can have been killed right behind it
            one = shop.epics.as_one(self.epic, self.commit, self.base, title, tasks)
            if one != self.commit:
                if not worktrees.advance(self.epic, self.commit, one, replayed=True):
                    raise self._moved()
                worktrees.stay_at(self._folder, one)
                self.commit = one
        if changed:
            shop.reached("fix is in")
        save_place(shop, self.epic, self.commit, self.base)
        result = None
        for gate in (CHECK, *([VERIFY] if self._here else [])):
            result = self._gate(gate, tree)
            if isinstance(result, Reply):
                return result
            if result is not None and not result.ok:
                self._which = gate
                return self._still_fails()
        shop.reached("suite passed")
        passed = self._result(
            ok=True,
            output=None if result is None else output(result),
            seconds=None if result is None else result.seconds,
        )
        if self._here and not shop.desk.ask(lambda core: has_passed(shop, core, tree)):
            raise Refused("nobody has seen the suite pass on these files. Hand in again")
        try:
            open_request(shop, self.epic, self.commit, self.base)
        except (merge_requests.Unreachable, merge_requests.SignInRefused) as away:
            # the suite has passed on what is on the branch, so plain code opens it later, and lists the fixes
            shop.service.put_off(self.epic, shop.clock())
            return self.run.leave_the_rest(f"the suite passes, and the merge request is opened later. {away}")
        except (merge_requests.Refused, merge_requests.SomebodyPushed) as refused:
            raise Refused(f"the merge request can't be opened now, {refused}. Hand in again") from None
        self._put_branch_back()
        count = len(passed.small_fixes)
        what = "without a fix" if count == 0 else f"after {count} fix{'' if count == 1 else 'es'}"
        if goes_there(shop, self.commit, self.base):  # plain code waits for the project's CI, and hands in the result
            return self._goes_on(f"it's pushed {what}, and the project's CI goes on", "It's pushed")
        return self.run.hand_in(passed, Ending("handed_in", f"the suite passes {what}"), "The suite passes")

    def _again(self, words: list[str]) -> Reply:
        """When it can't be done now, plain code does it as soon as it can. So this needs nobody who waits."""
        if words:
            raise Misused(AGAIN)
        if self._last is None or self._which != PROJECT_CI:
            raise Refused("it was on this machine that your last hand-in failed, so nothing can run again there")
        if self._failed >= TRIES:
            raise Refused(f"{self._failed} tries haven't made it pass. {LEFT}")
        if self._tree() != self.shop.worktrees.content(self.commit):
            raise Refused("files are changed. Hand them in with `swarm hand-in`, or put them back as they were")
        id, commit, done, shop = again_id(self._last.id), self.commit, True, self.shop
        names = shop.desk.ask(lambda core: watched(shop, core, self.epic, commit, self.base))
        try:
            run_again(shop, commit, names)
        except merge_requests.NotYet, merge_requests.Unreachable, merge_requests.SignInRefused:
            done = False
        except merge_requests.Refused as refused:
            raise Refused(f"{refused}. Find out why it failed, or hand it in with `swarm problems`") from None

        def save(core: Core) -> None:
            core.send(id, "again", self.epic, commit=commit)
            if done:
                core.sent(id)

        self.shop.desk.ask(save)
        self._put_branch_back()
        return self._goes_on("the failed jobs of the project's CI run again", "They run again")

    def _goes_on(self, why: str, said: str) -> Reply:
        """Somebody else goes on from here. That's no result, and no failed try either."""
        return self.run.hand_in(not_finished(self.run.work, "moved_on", why), Ending("handed_in", why), said)

    def _moved(self) -> Refused:
        worktrees, said = self.shop.worktrees, "the epic's branch was moved with Git, and only the swarm may do that"
        if len(worktrees.each) > 1:
            worktrees.put_branch_back(self.epic, self.commit)
            return Refused(f"{said}. It's put back, and your files stay as they are. Hand in again")
        back = f"git update-ref {worktrees.central.epic(self.epic)} {self.commit}"
        return Refused(f'{said}. Your files stay as they are. Put it back with `swarm run "{back}"`, and hand in again')

    def _still_fails(self) -> Reply:
        self._failed += 1
        said = f"What you handed in is on the epic's branch, but it still fails.\n\n{self._output}"
        if self._failed < TRIES:
            return Reply(False, said)
        return Reply(False, f"{said}\n\nThat was the last try. {LEFT}. What you change from now on is thrown away.")

    def _problems(self, words: list[str]) -> Reply:
        found, known = forms.problems(self.run.file(only_file(words, PROBLEMS))), list(self.shop.worktrees.each)
        wrong = [one.repository for one in found if one.repository is not None and one.repository not in known]
        if wrong:
            raise Refused(*(f"there is no repository {name}. The project has {', '.join(known)}" for name in wrong))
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

    def _gate(self, name: str, tree: str) -> GateRun | None | Reply:
        """On the files as they are. None: it has passed on them before. A reply when there is no result."""
        result, after = self.run.gate(name, tree, self._tree)
        if result is not None and result.why in (STOPPED, BROKE):
            return no_result(result, "The suite" if name == VERIFY else "Check")
        if result is not None and not result.ok:
            self._output = output(result)
        elif after != tree:
            files = ", ".join(self.shop.worktrees.changed(tree, after))
            raise Refused(f"these files changed while {name} ran, so its pass doesn't count: {files}. Hand in again")
        return result

    def _result(self, **values: Any) -> CiResult:
        fixes = unlisted_fixes(self.shop, self.epic, self.commit, self.base)
        there = {"sha": self.commit, "base": self.base, **fixes}
        return CiResult(id=self.run.id("ci"), **self.by, **there, **values)
