import itertools
from collections.abc import Generator
from contextlib import ExitStack
from pathlib import Path

import pytest

from checks import replay
from tests.support.played import Played, Plays, run
from tests.support.team import Script, open_core


@pytest.fixture
def plays(tmp_path: Path) -> Generator[Plays]:
    """Plays a script to its end, and leaves its history for `checks.replay`."""
    numbers = itertools.count(1)
    with ExitStack() as opened:

        def play(name: str, script: Script) -> Played:
            several = len(script.epics) > 1
            histories = [name, *(replay.of_one(name, epic.name) for epic in script.epics if several)]
            for history in histories:
                replay.file(history).unlink(missing_ok=True)  # one from before says nothing about this run
            path = tmp_path / f"swarm-{next(numbers)}.db"
            played = run(opened.enter_context(open_core(path, script)), script)
            if several:
                replay.save(replay.record_several(played.store, name, script.repositories))
                epics = [epic for (epic,) in played.all("SELECT id FROM ticket WHERE level = 'epic' ORDER BY id")]
                for history, epic, there in zip(histories[1:], script.epics, epics, strict=True):
                    replay.save(replay.record(played.store, history, epic.shape, there))
            else:
                replay.save(replay.record(played.store, name, script.epics[0].shape))
            return played

        yield play
