"""A real agent imports small projects: it finds out how each is checked, and the swarm runs that for real."""

import os
import threading
from collections.abc import Callable, Generator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from swarm_cafe.home import Home, write_whole
from swarm_cafe.projects.adding import Asked, CanBeAdded, try_out
from swarm_cafe.projects.looking import Looks
from swarm_cafe.projects.projects import Projects
from swarm_cafe.projects.store import shared_store
from swarm_cafe.providers import REAL
from swarm_cafe.runner.docker import Docker
from swarm_cafe.store.db import take_lock
from tests.docker.conftest import own_namespace
from tests.e2e.conftest import MODEL
from tests.repo.conftest import Project
from tests.support.machines_sign_in import VARIABLE

pytestmark = [pytest.mark.e2e, pytest.mark.lasts(40)]

type Imports = Callable[[dict[str, str]], tuple[str, Path, list[str]]]

NODE = {
    "package.json": '{"name": "cart", "version": "1.0.0", "scripts": {"test": "node --test", "lint": "node --check '
    'cart.js"}}\n',
    "cart.js": "exports.total = (prices) => prices.reduce((sum, price) => sum + price, 0);\n",
    "test/cart.test.js": "const { test } = require('node:test');\nconst assert = require('node:assert');\n"
    "const { total } = require('../cart');\ntest('total', () => assert.equal(total([1, 2]), 3));\n",
    "CONTRIBUTING.md": "Every commit begins with the number of its ticket, such as CART-12.\n",
}
PYTHON = {
    "cart.py": "def total(prices):\n    return sum(prices)\n",
    "tests/test_cart.py": "import unittest\n\nfrom cart import total\n\n\nclass Cart(unittest.TestCase):\n"
    "    def test_total(self):\n        self.assertEqual(total([1, 2]), 3)\n",
    "tests/__init__.py": "",
    "README.md": "Run the tests with `python3 -m unittest`. It needs nothing but Python 3.\n",
}
RUST = {
    "Cargo.toml": '[package]\nname = "cart"\nversion = "1.0.0"\nedition = "2021"\n',
    "src/lib.rs": "pub fn total(prices: &[u32]) -> u32 {\n    prices.iter().sum()\n}\n\n#[cfg(test)]\nmod tests {\n"
    "    #[test]\n    fn total() {\n        assert_eq!(super::total(&[1, 2]), 3);\n    }\n}\n",
    ".github/workflows/release.yml": "on:\n  push:\n    tags: ['v*']\njobs:\n  publish:\n    runs-on: ubuntu-latest\n"
    "    steps:\n      - uses: actions/checkout@v4\n      - run: cargo publish\n"
    "        env:\n          CARGO_REGISTRY_TOKEN: ${{ secrets.CRATES }}\n",
}
WITHOUT_TESTS = {
    "build.sh": "#!/bin/sh\nset -e\nmkdir -p target\nsed 's/NAME/cart/' page.html > target/index.html\n",
    "page.html": "<h1>NAME</h1>\n",
    "README.md": "`sh build.sh` builds the page into `target`. There are no tests.\n",
}
FAILING = PYTHON | {
    "tests/test_empty.py": "import unittest\n\nfrom cart import total\n\n\nclass Empty(unittest.TestCase):\n"
    "    def test_empty_cart(self):\n        self.assertIsNone(total([]))\n",
}


@pytest.fixture
def imports(tmp_path: Path, sign_in: dict[str, str]) -> Generator[Imports]:
    """Adds a project with these files, and gives back how that ended, its settings and all that you were told."""
    with own_namespace() as (_, name):
        home = Home(tmp_path / "home", name)
        home.create()
        real = {"provider": "claude", "model": MODEL}
        write_whole(home.shared, yaml.safe_dump({"importer": real, "assistant": real}), 0o644)
        home.save_sign_in("claude", sign_in[VARIABLE])
        user = os.getuid(), os.getgid()

        def now() -> datetime:
            return datetime.now(UTC)

        def imported(files: dict[str, str]) -> tuple[str, Path, list[str]]:
            there = Project(tmp_path / "cart")
            there.save(files, "a cart")
            before = there.git("for-each-ref"), there.git("status", "--porcelain", "--ignored")
            says: list[str] = []
            stop = threading.Event()
            with (
                take_lock(home.shared_database, "") as lock,
                closing(shared_store(home, lock, now, says.append)) as kept,
            ):
                looks = Looks(home, REAL, now, says.append)
                made = (lambda space, project: Docker(space, project, user), REAL, now, says.append, looks)
                projects = Projects(home, kept, *made)
                projects.recover()
                try:
                    found = try_out([Asked(there.address, None)], (), projects.reach(stop))
                    assert isinstance(found, CanBeAdded), found
                    projects.added(found, "cart")
                    while (state := projects.list()[0].state) == "importing":
                        projects.tick()
                        stop.wait(0.1)
                finally:
                    projects.stop()
                told = [text for _, text in kept.help()]
            assert (there.git("for-each-ref"), there.git("status", "--porcelain", "--ignored")) == before
            return state, home.project("cart").settings, told

        try:
            yield imported
        finally:
            Docker(name, None, user).clean()


def test_node(imports: Imports):
    state, settings, told = imports(NODE)
    assert state == "ready", told
    assert "CART-" in (settings / "requirements.md").read_text()
    assert "test" in (settings / "gates" / "verify").read_text()


def test_python(imports: Imports):
    state, settings, told = imports(PYTHON)
    assert state == "ready", told
    assert "unittest" in (settings / "gates" / "verify").read_text() or "pytest" in told[-1]


def test_rust_with_a_release_workflow(imports: Imports):
    """How it's released is among the requirements, and no gate does it."""
    state, settings, told = imports(RUST)
    assert state == "ready", told
    assert "release.yml" in (settings / "requirements.md").read_text()
    for gate in ("check", "verify"):
        text = (settings / "gates" / gate).read_text()
        assert "cargo" in text and "cargo publish" not in text


def test_without_tests(imports: Imports):
    state, settings, told = imports(WITHOUT_TESTS)
    assert state == "ready", told
    assert "There are no tests" in told[-1] and "build.sh" in (settings / "gates" / "verify").read_text()


def test_with_a_failing_test(imports: Imports):
    """It's named, and still a part of the gates."""
    state, settings, told = imports(FAILING)
    assert state == "ready", told
    assert "test_empty" in told[-1] and "first epic" in told[-1]
    gates = "".join((settings / "gates" / gate).read_text() for gate in ("check", "verify"))
    assert "test_empty" not in gates and "skip" not in gates
