"""The dev lead plans stories and follow-ups, and decides how a blocked task goes on. It reviews like all others.

Everywhere, also in the chat, it can add to what the project requires of a merge.
"""

from collections.abc import Mapping
from dataclasses import replace

from swarm_cafe.core.inputs import Plan
from swarm_cafe.core.inputs import Reply as Answered
from swarm_cafe.projects.secrets import FOUND, has_a_known_secret
from swarm_cafe.repo.git import person_of_machine
from swarm_cafe.repo.settings_repository import SettingsRepository
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner import request
from swarm_cafe.runner.agent import AgentRun, ChatRun
from swarm_cafe.runner.commands import Problems, split
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.roles import forms
from swarm_cafe.runner.roles.chat import Chats
from swarm_cafe.runner.roles.shared import Answers, Does, Reviews, one_file, only_file
from swarm_cafe.runner.talk import OVER, Command, Ending
from swarm_cafe.runner.tool import Reply
from swarm_cafe.workflow.types import Level

ANSWER = 'Use `swarm answer "<your answer>" [--plan <file>]`.'
REQUIRE = 'Use `swarm require "<what has to be observed>" --source "<where that is written, or who said it>"`.'


def requires(shop: Shop) -> Mapping[str, Command]:
    """Adds a line to the requirements, which the dev lead and the coders get with their work."""

    def require(words: list[str]) -> Reply:
        wrong = Problems(REQUIRE)
        alone, given = split(wrong, words, "--source")
        text, source = (" ".join(" ".join(there).split()) for there in (alone, given.get("--source", [])))
        if not text:
            wrong.misused("what is required is missing")
        if not source:
            wrong.misused("its source is missing")
        if has_a_known_secret(f"{text}\n{source}"):
            wrong.add(FOUND)
        wrong.done()
        name, file = shop.home.name, shop.home.requirements.name
        settings = SettingsRepository(shop.home.of.settings, person=shop.settings.author or person_of_machine())
        settings.add_line(name, file, f"- {text} ({source})", f"{name}: one more requirement")
        return Reply(True, "It's added. The dev lead and the coders get it with their work from now on.")

    return {"require": require}


class Plans(Does):
    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop, shop.settings.limits.plan)
        self.commands = {"plan": self._plan, **self.commands, **requires(shop)}

    def workplace(self) -> Checkout:
        return self.shop.worktrees.reading(self.shop.worktrees.newest(self.epic))

    def request(self) -> str:
        return request.plan(self.run.employee, self.ticket, list(self.shop.worktrees.each), self.shop.settings.needs)

    def over(self, ending: Ending) -> None:
        if self.run.checkout is not None:
            self.shop.worktrees.give_back(self.run.checkout)

    def _plan(self, words: list[str]) -> Reply:
        tasks = forms.plan(self.run.file(only_file(words, "Use `swarm plan <file>`.")))
        given = Plan(id=f"work-{self.run.work.id}-plan", tasks=tasks, **self.by)
        many = "1 task" if len(tasks) == 1 else f"{len(tasks)} tasks"
        return self.run.hand_in(given, Ending("handed_in", f"planned, with {many}"), "It's planned")


class ReviewsCode(Reviews):
    """With an epic, it also plans what has to happen between the merges of its repositories, before it approves it."""

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop)
        self.commands = {**self.commands, **requires(shop)}
        if self.ticket.level == Level.EPIC:
            self.commands = {"plan": self._plan, **self.commands}

    def request(self) -> str:
        said = super().request()
        if self.ticket.level != Level.EPIC:
            return said
        names = self.shop.desk.ask(lambda core: core.merges(self.epic)).left
        return request.with_order(said, names, self.shop.settings.needs) if len(names) > 1 else said

    def _plan(self, words: list[str]) -> Reply:
        tasks = forms.plan(self.run.file(only_file(words, "Use `swarm plan <file>`.")))
        given = Plan(id=self.run.id("plan"), tasks=tasks, **self.by)
        event, _ = self.run.hand_on(given)
        if event is None:
            return OVER
        return Reply(True, "It's planned for the release, in place of what was planned before. Now review the epic.")


class Decides(Answers):
    """A question for the dev lead. About a task, the answer can change its plan, or other tasks can replace it."""

    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop)
        self.commands = {**self.commands, **requires(shop)}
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


class ChatsAboutRequirements(Chats):
    """In the chat: whoever says there what a merge needs has it added."""

    def __init__(self, run: ChatRun, shop: Shop):
        super().__init__(run, shop)
        self.commands = {**self.commands, **requires(shop)}
