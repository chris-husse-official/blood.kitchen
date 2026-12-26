"""The machines that move the tickets: docs/implementation/workflow.md in code."""

from swarm_cafe.workflow.epic import EPIC
from swarm_cafe.workflow.story import STORY
from swarm_cafe.workflow.task import TASK
from swarm_cafe.workflow.types import Level, Machine

MACHINES: dict[Level, Machine] = {Level.EPIC: EPIC, Level.STORY: STORY, Level.TASK: TASK}
