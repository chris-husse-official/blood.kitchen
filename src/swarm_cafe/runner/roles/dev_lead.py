"""The dev lead plans stories and follow-ups, and decides how a blocked task goes on. It reviews like all others."""

from dataclasses import replace

from swarm_cafe.core.inputs import Plan
from swarm_cafe.core.inputs import Reply as Answered
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner import request
from swarm_cafe.runner.agent import AgentRun, Ending
from swarm_cafe.runner.commands import Problems, split
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.roles import forms
from swarm_cafe.runner.roles.shared import Answers, Does, one_file, only_file
from swarm_cafe.runner.tool import Reply
from swarm_cafe.workflow.types import Level

ANSWER = 'Use `swarm answer "<your answer>" [--plan <file>]`.'


class Plans(Does):
    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.plan)
        self.commands = {"plan": self._plan, **self.commands}

    def workplace(self) -> Checkout:
        return self.shop.worktrees.reading(self.shop.worktrees.newest(self.epic))

    def request(self) -> str:
        return request.plan(self.run.employee, self.ticket)

    def over(self, ending: Ending) -> None:
        if self.run.checkout is not None:
            self.shop.worktrees.give_back(self.run.checkout)

    def _plan(self, words: list[str]) -> Reply:
        tasks = forms.plan(self.run.file(only_file(words, "Use `swarm plan <file>`.")))
        given = Plan(id=f"work-{self.run.work.id}-plan", tasks=tasks, **self.by)
        many = "1 task" if len(tasks) == 1 else f"{len(tasks)} tasks"
        return self.run.hand_in(given, Ending("handed_in", f"planned, with {many}"), "It's planned")


class Decides(Answers):
    """A question for the dev lead. About a task, the answer can change its plan, or other tasks can replace it."""

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop)
        if self.ticket.level == Level.TASK:
            self.limit = shop.settings.limits.plan
            self.commands = {**self.commands, "replace": self._replace}

    def _answer(self, words: list[str]) -> Reply:
        wrong = Problems(ANSWER)
        alone, given = split(wrong, words, "--plan")
        text = " ".join(alone).strip()
        if not text:
            wrong.misused("the answer is missing")
        plan = None
        if file := one_file(wrong, given, "--plan"):
            with wrong.reading():
                plan, *others = forms.plan(self.run.file(file))
                if others:
                    wrong.add("the plan of a task that goes on has exactly one task. Use `swarm replace` for others")
                    plan = None
        answer = Answered(id=self._id("answer"), ticket=self.ticket.id, text=text, plan=plan, **self.who)
        wrong.add(*self.run.refusals(answer))
        wrong.done()
        return self.answered(answer)

    def _replace(self, words: list[str]) -> Reply:
        there = forms.replacement(self.run.file(only_file(words, "Use `swarm replace <file>`.")))
        given = replace(there, id=self._id("replace"), ticket=self.ticket.id)
        ending = Ending("handed_in", f"the dev lead replaced it: {there.text}")
        return self.run.hand_in(given, ending, "It's replaced")
