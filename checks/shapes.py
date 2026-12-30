"""The shapes of epic the workflow's model is searched with, and the search itself."""

import re
import tempfile
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from checks import tlc

MODELS = tlc.ROOT / "docs/implementation"
NAME = "Shape"  # of the module that `module` writes

_CHECK = re.compile(r"^(INVARIANT|PROPERTY) (\w+)$", re.MULTILINE)


@dataclass(frozen=True)
class TaskShape:
    story: int  # 0: it's a release task, which belongs to the epic
    depends_on: tuple[int, ...] = ()
    requires_ci: bool = False
    kind: str = "work"  # of a release task: merge, wait or change


@dataclass(frozen=True)
class Shape:
    """Stories and tasks are numbered from 1. The release tasks come after the planned ones, then the follow-ups."""

    stories: int
    tasks: tuple[TaskShape, ...]
    follow_ups: int
    max_findings: int

    def __post_init__(self) -> None:
        if {task.story for task in self.tasks if task.kind == "work"} != set(range(1, self.stories + 1)):
            raise ValueError("every story needs a planned task, and every planned task a story")
        if any((task.kind == "work") != (task.story > 0) for task in self.tasks):
            raise ValueError("a release task belongs to the epic, and every other planned task to a story")
        if any(not 1 <= on < number for number, task in enumerate(self.tasks, 1) for on in task.depends_on):
            raise ValueError("a task can only build on one that comes before it")


SMALL = Shape(1, (TaskShape(1), TaskShape(1, (1,), True)), follow_ups=1, max_findings=1)
LARGER = Shape(2, (TaskShape(1), TaskShape(2, (1,), True)), follow_ups=1, max_findings=1)
# Two repositories, with something to wait for and to change between their merges
RELEASE = Shape(
    1,
    (
        TaskShape(1),
        TaskShape(0, kind="merge"),
        TaskShape(0, (2,), kind="wait"),
        TaskShape(0, (3,), kind="change"),
        TaskShape(0, (2, 4), kind="merge"),
    ),
    follow_ups=1,
    max_findings=1,
)
TODAY = Shape(2, (TaskShape(1), TaskShape(1, (1,)), TaskShape(2, (), True)), follow_ups=2, max_findings=2)


def module(shape: Shape, extends: str = "workflow") -> dict[str, str]:
    """A module with the values that a configuration of TLC can't express, by its file name."""
    planned = len(shape.tasks)
    numbered = list(enumerate(shape.tasks, 1))
    values = {
        "Stories": f"1..{shape.stories}",
        "Tasks": f"1..{planned + shape.follow_ups}",
        "FollowUps": f"{planned + 1}..{planned + shape.follow_ups}",
        "Deps": _set(f"<<{number}, {on}>>" for number, task in numbered for on in task.depends_on),
        "RequiresCI": _set(str(number) for number, task in numbered if task.requires_ci),
        "Kind": f"<<{', '.join([f'"{task.kind}"' for task in shape.tasks] + ['"work"'] * shape.follow_ups)}>>",
        "Owner0": f"<<{', '.join([str(task.story) for task in shape.tasks] + ['0'] * shape.follow_ups)}>>",
    }
    lines = [f"Shape{name} == {value}" for name, value in values.items()]
    return {f"{NAME}.tla": "\n".join([f"---- MODULE {NAME} ----", f"EXTENDS {extends}", *lines, "====", ""])}


def _set(items: Iterable[str]) -> str:
    return f"{{{', '.join(items)}}}"


def cfg(shape: Shape, *, bounded: bool, checks: Iterable[str]) -> str:
    """`bounded`: at most one setback, and work goes on, so that it can be asked whether the epic ends."""
    names = ("Stories", "Tasks", "FollowUps", "Deps", "RequiresCI", "Kind", "Owner0")
    return "\n".join(
        [
            f"SPECIFICATION {'Live' if bounded else 'Safe'}",
            f"CONSTANTS Bounded = {str(bounded).upper()} MaxFindings = {shape.max_findings}",
            *(f"  {name} <- Shape{name}" for name in names),
            *lines_for(checks),
        ]
    )


def lines_for(checks: Iterable[str]) -> list[str]:
    """How a configuration asks for these assumptions, as invariants or as properties."""
    kinds = {name: kind for path in sorted(MODELS.glob("*.cfg")) for kind, name in _CHECK.findall(path.read_text())}
    return [f"{kinds[name]} {name}" for name in checks]


def checks_of(config: str) -> list[str]:
    """The assumptions a configuration beside the models asks for."""
    return [name for _, name in _CHECK.findall((MODELS / config).read_text())]


def search(
    shape: Shape,
    *,
    bounded: bool,
    checks: Iterable[str],
    model: str | None = None,
    workers: int = 4,
    dump: Path | None = None,
    on_line: Callable[[str], None] = print,
) -> tlc.TlcResult:
    """Searches the workflow with this shape. `model` is another text than that of `workflow.tla`."""
    text = (MODELS / "workflow.tla").read_text() if model is None else model
    ((name, wrapper),) = module(shape).items()
    config = cfg(shape, bounded=bounded, checks=checks)
    with file(name, wrapper) as path:
        return tlc.run(path, config, workers=workers, dump=dump, extra={"workflow.tla": text}, on_line=on_line)


def search_epics(*, checks: Iterable[str], model: str, workers: int = 4) -> tlc.TlcResult:
    """Searches `model`, a text in place of `epics.tla`."""
    config = "\n".join(["SPECIFICATION Spec", "CONSTANT Changes <- Apart", *lines_for(checks)])
    with file("epics.tla", model) as path:
        return tlc.run(path, config, workers=workers)


@contextmanager
def file(name: str, text: str) -> Generator[Path]:
    """A file with this name and text, for as long as it's needed."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_text(text)
        yield path
