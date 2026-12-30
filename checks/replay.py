"""Replays the histories of scripted epics on the models: `python -m checks.replay`.

The comparison of every step starts each time from a state that was put into the database. A history goes all the way,
so it also finds what is left over from earlier and changes a later step. TLC takes the recorded steps one after the
other, and each has to be possible and lead to the recorded states.
"""

import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from checks import names, shapes, tlc, translate
from checks.shapes import Shape, TaskShape
from checks.translate import Argument, Value
from swarm_cafe.store.db import Store
from swarm_cafe.workflow.types import MERGE
from tests.support import scripts

type Observed = Mapping[str, Value]  # variables of the model, and what they are after the step
type Step = tuple[str, tuple[Argument, ...], Observed]

FOLDER = tlc.ROOT / ".cache/checks/histories"  # every test of a scripted epic leaves its history here
BUILDING = ("backlog", "ready", "in_progress", "product_review", "code_review", "qa_review")  # one state in epics.tla

# versions of `main` that the epic's own merges didn't lead to
_MOVED_BY_OTHERS = """SELECT v.id FROM main_version v
  WHERE NOT EXISTS (SELECT 1 FROM result r WHERE r.id = v.id AND r.ticket = ?)
    AND NOT EXISTS (SELECT 1 FROM repository_merged m WHERE m.id = v.id AND m.epic = ?)"""
_REACHED = re.compile(r'^<<"reached", (\d+), (\d+)>>$', re.MULTILINE)


@dataclass(frozen=True)
class History:
    name: str
    shape: Shape | None  # None: several epics, which have a model of their own
    steps: list[Step]  # the first one is `Init`
    changes: str = "Together"  # with several epics: which repositories each of them changes, as epics.tla names it


@dataclass(frozen=True)
class Impossible:
    history: str
    step: int  # its place in the history, where `Init` is 0
    action: str

    def __str__(self) -> str:
        return f"{self.history}: step {self.step}, {self.action}, isn't possible"


# ---- recording ------------------------------------------------------------------------------------------------------


def record(store: Store, name: str, shape: Shape, epic: int | None = None) -> History:
    """The steps of one epic, as actions of workflow.tla. `epic` is only needed when there are several."""
    with store.transaction() as con:
        where = translate.tickets(con, shape, epic)
        ((approval,),) = con.execute("SELECT approval FROM ticket WHERE id = ?", (where.epic,)).fetchall()
        query = "SELECT id, instead_of FROM approval_needed WHERE epic = ? ORDER BY id LIMIT 1"
        needed_since, manual = con.execute(query, (where.epic,)).fetchone() or (None, approval)
        states = dict.fromkeys((where.epic, *where.stories.values()), "backlog")

        def seen() -> Observed:
            tasks = range(1, len(shape.tasks) + shape.follow_ups + 1)
            return {
                "e": states[where.epic],
                "s": tuple(states[where.stories[n]] for n in sorted(where.stories)),
                "t": tuple(states.get(where.tasks.get(k, 0), "none") for k in tasks),
                "manual": manual,
            }

        steps: list[Step] = [("Init", (), seen())]
        events = con.execute(
            """SELECT id FROM step WHERE epic = :epic UNION
              SELECT r.id FROM result r JOIN ticket t ON t.id = r.ticket WHERE t.epic = :epic UNION
              SELECT id FROM approval_needed WHERE epic = :epic UNION
              SELECT id FROM main_version ORDER BY 1""",
            {"epic": where.epic},
        )
        merges = [k for k, task in enumerate(shape.tasks, 1) if task.kind == MERGE]
        moved = {row[0] for row in con.execute(_MOVED_BY_OTHERS, (where.epic, where.epic))}
        for (number,) in events.fetchall():
            for ticket, to in con.execute("SELECT ticket, to_state FROM move WHERE step = ?", (number,)):
                states[ticket] = to
            manual = "merge_request" if number == needed_since else manual
            action = translate.event(con, where, number)
            if action is not None:
                steps.append((*action, seen()))
            half_way = any(states.get(where.tasks.get(k, 0)) == "done" for k in merges)
            if number in moved and half_way and states[where.epic] == "release":  # elsewhere it's nothing in the model
                steps.append(("WorkMainMovesHalfWay", (), seen()))
    return History(name, shape, steps)


def record_several(store: Store, name: str, repositories: Sequence[str] = ()) -> History:
    """The steps of three epics, as actions of epics.tla. `repositories`: of the project, when it has two."""
    known = names.actions(shapes.MODELS / "epics.tla")
    with store.transaction() as con:
        rows = con.execute("SELECT id, approval FROM ticket WHERE level = 'epic' ORDER BY priority").fetchall()
        number = {row[0]: n for n, row in enumerate(rows, 1)} | {0: 0}
        if len({row[1] for row in rows}) != 1:
            raise ValueError("in the model all epics need the same approval, or none does")
        manual = rows[0][1]
        if con.execute("SELECT 1 FROM approval_needed").fetchone() is not None:
            raise ValueError("in the model the service needs approvals for all epics at once, and this isn't recorded")
        states = {row[0]: "building" for row in rows}
        turn, waits = 0, set[int]()

        def seen() -> Observed:
            return {"st": tuple(states.values()), "turn": number[turn], "manual": manual}

        steps: list[Step] = [("Init", (), seen())]
        events = con.execute(
            """SELECT s.id, s.ticket, s.name, m.to_state FROM step s
                JOIN move m ON m.step = s.id AND m.ticket = s.ticket WHERE s.ticket = s.epic
              UNION ALL SELECT id, epic, iif(gives_up, 'waits', 'turn'), NULL FROM turn
              UNION ALL SELECT id, epic, 'repository', repository FROM repository_merged WHERE EXISTS (
                SELECT 1 FROM release_task r WHERE r.epic = repository_merged.epic AND r.kind = 'merge')
              UNION ALL SELECT s.id, s.epic, 'changes', NULL FROM step s JOIN release_task r ON r.id = s.ticket
                WHERE s.name = 'merged' AND NOT EXISTS (SELECT 1 FROM current_fixes WHERE task = r.id)
              UNION ALL SELECT r.id, t.epic, 'over', NULL FROM result r JOIN ticket t ON t.id = r.ticket
                WHERE r.kind = 'waited'
              UNION ALL SELECT v.id, NULL, 'main', NULL FROM main_version v
                WHERE NOT EXISTS (SELECT 1 FROM result WHERE id = v.id)
                  AND NOT EXISTS (SELECT 1 FROM repository_merged WHERE id = v.id)
              ORDER BY 1"""
        ).fetchall()
        for _, epic, transition, to in events:
            if transition == "main":
                if repositories:
                    raise ValueError("nobody says in which repository main has moved, and the model has to know it")
                steps.append(("WorkMainMoves", (1,), seen()))
                continue
            if transition == "turn":
                turn = epic
                again = "Again" if states[epic] == "release" else ""
                steps.append((f"WorkTakeTurn{again}", (number[epic],), seen()))
                continue
            if transition == "waits":
                turn = 0
                waits.add(epic)
                steps.append(("WorkWaits", (number[epic],), seen()))
                continue
            if transition == "changes":
                steps.append(("WorkChangesHalfWay", (number[epic],), seen()))
                continue
            if transition == "over":
                if epic in waits:
                    waits.remove(epic)
                    steps.append(("WorkWaitOver", (number[epic],), seen()))
                continue
            if transition == "repository":
                steps.append(("WorkRepositoryMerged", (number[epic], repositories.index(to) + 1), seen()))
                continue
            before = states[epic]
            states[epic] = "building" if to in BUILDING else to
            if turn == epic and to not in ("ci", "release"):  # the database lets no other state keep it
                turn = 0
            action = names.action("", transition)
            if action in known or states[epic] != before:  # the rest happens inside of "building"
                steps.append((action, (number[epic],), seen()))
        ((has_turn,),) = con.execute("SELECT coalesce((SELECT id FROM ticket WHERE turn = 1), 0)").fetchall()
        if has_turn != turn:
            raise ValueError(f"it's the turn of epic {has_turn}, but the history says {turn}")
    return History(name, None, steps, "Apart" if repositories else "Together")


# ---- replaying ------------------------------------------------------------------------------------------------------


def check(histories: Iterable[History]) -> list[Impossible]:
    """The first impossible step of each history that has one. All histories of a shape are one run of TLC."""
    histories = list(histories)
    impossible: dict[int, Impossible] = {}
    for model in dict.fromkeys((history.shape, history.changes) for history in histories):
        shape = model[0]
        places = [place for place, history in enumerate(histories) if (history.shape, history.changes) == model]
        reached = _replay(shape, [histories[place] for place in places])
        for place, steps in zip(places, reached, strict=True):
            history = histories[place]
            if steps < len(history.steps):
                name, arguments, _ = history.steps[steps]
                impossible[place] = Impossible(history.name, steps, _named(name, arguments))
    return [impossible[place] for place in sorted(impossible)]


def _replay(shape: Shape | None, histories: list[History]) -> list[int]:
    """How many steps of each history are possible."""
    model = "epics" if shape is None else "workflow"
    text = (shapes.MODELS / f"{model}.tla").read_text()
    extra = {f"{model}.tla": text} | ({} if shape is None else shapes.module(shape))
    module = f"""---- MODULE Replay ----
EXTENDS {model if shape is None else shapes.NAME}, Sequences, TLC
VARIABLES h, i  \\* the history, and how many of its steps were taken
Histories == <<
{",\n".join(f"<<{',\n  '.join(_step(step) for step in history.steps)}>>" for history in histories)}
>>
Next1 == Histories[h][i + 1]
Do(x) == {_actions(text, histories)}
ReplayInit == Init /\\ h \\in 1..Len(Histories) /\\ i = 1 /\\ {_seen("Histories[h][1]", histories[0], "")}
ReplayNext ==
  /\\ i < Len(Histories[h]) /\\ i' = i + 1 /\\ h' = h
  /\\ Do(Next1) /\\ {_seen("Next1", histories[0], "'")}
Reached == PrintT(<<"reached", h, i>>)
====
"""
    if shape is None:
        cfg = f"CONSTANT Changes <- {histories[0].changes}"
    else:
        cfg = shapes.cfg(shape, bounded=False, checks=[]).replace("SPECIFICATION Safe\n", "")
    # A model can have two ways to take a step, and only one of them leads on. So a way that stops is no mistake: what
    # counts is how far any of them comes
    cfg = f"INIT ReplayInit\nNEXT ReplayNext\nINVARIANT Reached\nCHECK_DEADLOCK FALSE\n{cfg}\n"
    with shapes.file("Replay.tla", module) as path:
        result = tlc.run(path, cfg, workers=1, extra=extra, on_line=lambda _: None)
    if not result.ok:
        raise tlc.TlcError(f"the histories couldn't be replayed:\n{result.output}")
    reached = [0] * len(histories)
    for history, steps in _REACHED.findall(result.output):
        reached[int(history) - 1] = max(reached[int(history) - 1], int(steps))
    return reached


def _step(step: Step) -> str:
    name, arguments, seen = step
    there = ", ".join(f"{variable} |-> {_tla(value)}" for variable, value in seen.items())
    return f'[n |-> "{name}", a |-> {_tla(arguments)}, o |-> [{there}]]'


def _seen(step: str, history: History, prime: str) -> str:
    return " /\\ ".join(f"{variable}{prime} = {step}.o.{variable}" for variable in history.steps[0][2])


def _actions(model: str, histories: list[History]) -> str:
    """Which action each name stands for. A name that the model doesn't have stands for none, so it isn't possible."""
    taken = {(name, len(arguments)) for history in histories for name, arguments, _ in history.steps[1:]}
    choices: list[str] = []
    for name, count in sorted(taken):
        defined = re.search(rf"^{name}(?:\(([^)]*)\))? ==", model, re.MULTILINE)
        if defined is None or len(defined[1].split(",") if defined[1] else []) != count:
            continue
        given = ", ".join(f"x.a[{place}]" for place in range(1, count + 1))
        choices.append(f'(x.n = "{name}" /\\ {name}{f"({given})" if given else ""})')
    return " \\/ ".join(choices) or "FALSE"


def _tla(value: object) -> str:
    match value:
        case bool():
            return str(value).upper()
        case str():
            return f'"{value}"'
        case tuple():
            return f"<<{', '.join(map(_tla, value))}>>"  # pyright: ignore[reportUnknownArgumentType]
        case frozenset():
            return f"{{{', '.join(sorted(map(_tla, value)))}}}"  # pyright: ignore[reportUnknownArgumentType]
        case _:
            return str(value)


def _named(name: str, arguments: tuple[Argument, ...]) -> str:
    return f"{name}({', '.join(map(_tla, arguments))})" if arguments else name


# ---- files ----------------------------------------------------------------------------------------------------------


def file(name: str) -> Path:
    return FOLDER / f"{re.sub(r'[^a-zA-Z0-9]+', '-', name)}.json"


def save(history: History) -> None:
    """One line for each step. There is no time in it, so the same steps are the same bytes."""
    steps = [json.dumps([name, _plain(arguments), _plain(seen)]) for name, arguments, seen in history.steps]
    shape = json.dumps(None if history.shape is None else asdict(history.shape))
    FOLDER.mkdir(parents=True, exist_ok=True)
    head = f'{{"name": {json.dumps(history.name)}, "shape": {shape}, "changes": "{history.changes}", "steps": ['
    file(history.name).write_text("\n".join([head, ",\n".join(steps), "]}", ""]))


def _plain(value: object) -> object:
    """Without tuples and sets, which JSON doesn't have."""
    match value:
        case frozenset():
            return {"set": sorted(value)}  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
        case tuple():
            return [_plain(one) for one in value]  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
        case Mapping():
            return {name: _plain(one) for name, one in value.items()}  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
        case _:
            return value


def load(name: str) -> History:
    saved: dict[str, Any] = json.loads(file(name).read_text())
    shape: Any = saved["shape"]
    if shape is not None:
        tasks = tuple(TaskShape(**task | {"depends_on": tuple(task["depends_on"])}) for task in shape["tasks"])
        shape = Shape(**shape | {"tasks": tasks})
    steps = [(action, _value(arguments), _value(seen)) for action, arguments, seen in saved["steps"]]
    return History(saved["name"], shape, steps, saved["changes"])


def _value(saved: Any) -> Any:
    """What `_plain` was given."""
    if isinstance(saved, list):
        return tuple(_value(one) for one in saved)  # pyright: ignore[reportUnknownVariableType]
    if isinstance(saved, dict):
        there: dict[str, Any] = saved  # pyright: ignore[reportUnknownVariableType]
        return frozenset(there["set"]) if "set" in there else {name: _value(one) for name, one in there.items()}
    return saved


def expected() -> list[str]:
    """The histories that the scripts have to leave behind."""
    all_ = [scripts.MAIN_NAME, *scripts.DETOURS]
    for name, script in scripts.SEVERAL.items():
        all_ += [name, *(of_one(name, epic.name) for epic in script.epics)]
    return all_


def of_one(script: str, epic: str) -> str:
    """The name for the history of one epic among several."""
    return f"{script}, {epic}"


def main() -> int:
    there = [name for name in expected() if file(name).exists()]
    missing = [name for name in expected() if name not in there]
    histories = [load(name) for name in there]
    impossible = check(histories)
    for one in impossible:
        print(one)
    for name in missing:
        print(f"{name} has no history. The tests in tests/epics write it.")
    steps = sum(len(history.steps) for history in histories)
    print(f"{len(impossible)} impossible in {len(histories)} histories with {steps:,} steps, {len(missing)} missing")
    return 1 if impossible or missing else 0


if __name__ == "__main__":
    sys.exit(main())
