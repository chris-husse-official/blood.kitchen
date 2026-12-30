"""What all tests share, and the plugin that writes down what they see of the machines (checks/coverage.py)."""

import os
import shutil
import tempfile
from collections.abc import Callable, Generator, Sequence
from itertools import islice
from pathlib import Path

import pytest

from checks import coverage
from tests.support.running import Running, opened

MEMORY = Path("/dev/shm")  # a killed process leaves the same files there as on a disk
GIT_CONFIG = Path(__file__).parent / "support" / "gitconfig"
SEEN = pytest.StashKey[coverage.Seen]()


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--seen", metavar="<part>", help="save what the tests of this part of a gate saw of the machines")


def _part(config: pytest.Config) -> str | None:
    """The part of a gate that these tests are. Only listing them says nothing about the machines."""
    return None if config.option.collectonly else config.getoption("--seen")


def pytest_configure(config: pytest.Config) -> None:
    config.stash[SEEN] = coverage.Seen()
    # GitHub's machines have no name and address for Git, and yours must not end up in what a test saves
    os.environ |= {"GIT_CONFIG_GLOBAL": str(GIT_CONFIG), "GIT_CONFIG_NOSYSTEM": "1"}
    part = _part(config)
    if part and "PYTEST_XDIST_WORKER" not in os.environ:  # before any worker starts
        coverage.forget(part)
    if MEMORY.is_dir():  # nearly all of these tests save a lot, and a disk is several times slower
        os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", str(MEMORY))


@pytest.hookimpl(wrapper=True)
def pytest_runtestloop(session: pytest.Session) -> Generator[None, object, object]:
    with coverage.watch(session.config.stash[SEEN]):
        return (yield)


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """The long ones come first, and what reads what all others saw comes last."""
    items.sort(key=lambda item: item.get_closest_marker("gaps") is not None)
    workers: int = getattr(config, "workerinput", {"workercount": 1})["workercount"]
    items[:] = long_first(items, lambda item: item.get_closest_marker("long") is not None, workers)


def long_first[T](tests: Sequence[T], is_long: Callable[[T], bool], workers: int) -> list[T]:
    """In an order in which each worker of `--dist worksteal` begins with a long one, as long as there are any.

    It first gives each worker a block of the tests that follow each other, all of the same size or one more.
    """
    long, others = [test for test in tests if is_long(test)], iter([test for test in tests if not is_long(test)])
    sizes = [(len(tests) + number) // workers for number in range(workers)]
    order: list[T] = []
    for number, size in enumerate(sizes):
        first = long[workers - 1 - number :: workers]  # the largest blocks are at the end, and get one more of them too
        order += [*first, *islice(others, size - len(first))]
    return order


def pytest_sessionfinish(session: pytest.Session) -> None:
    part = _part(session.config)
    if part:
        coverage.save(session.config.stash[SEEN], part, os.environ.get("PYTEST_XDIST_WORKER", "main"))


@pytest.fixture
def seen(request: pytest.FixtureRequest) -> coverage.Seen:
    """What the tests before this one saw. In a part of its own, that's what the part before it left behind."""
    alone = all(item.get_closest_marker("gaps") for item in request.session.items)
    if alone:
        return coverage.joined("pytest")
    if "PYTEST_XDIST_WORKER" in os.environ:
        pytest.fail("With -n, each process only sees its own tests. Leave out -n, or run `-m gaps` afterwards.")
    return request.config.stash[SEEN]


@pytest.fixture
def running(request: pytest.FixtureRequest, tmp_path: Path) -> Generator[Running]:
    """A test fails when the database refused something, unless it has the marker `refusals`."""
    with opened(tmp_path / "swarm.db", refusals=request.node.get_closest_marker("refusals") is not None) as running:
        yield running


@pytest.fixture
def in_memory() -> Generator[Path]:
    """A folder in memory where there is such a thing, that is gone afterwards even when the test fails."""
    path = Path(tempfile.mkdtemp(prefix="swarm-cafe-", dir=MEMORY if MEMORY.is_dir() else None))
    yield path
    shutil.rmtree(path)
