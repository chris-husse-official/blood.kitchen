"""The QA lead reviews the tests of a task or an epic, and can run check on what it tries out."""

from swarm_cafe.runner.agent import AgentRun
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.roles.shared import Reviews


class ReviewsTests(Reviews):
    def __init__(self, run: AgentRun, shop: Shop):
        super().__init__(run, shop)
        self.commands = {**self.commands, "check": self._check}
