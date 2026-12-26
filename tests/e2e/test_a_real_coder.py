"""A real coder, on Sonnet with medium effort. Only `just e2e-tests` runs this."""

import io
import os
import secrets
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from checks import try_task
from swarm_cafe.home import Home
from swarm_cafe.providers import REAL
from swarm_cafe.runner.docker import Docker
from swarm_cafe.runner.network import name_servers
from swarm_cafe.settings import Settings
from swarm_cafe.store.db import Store
from tests.repo.conftest import Project
from tests.support import rust

VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
TITLE = "A cart counts its items above a price"
TASK = f"""{TITLE}

Give `Cart` in `src/lib.rs` the method `above(&self, price: u32) -> usize`. It says how many items cost more than
`price` cents. An item that costs exactly that isn't counted.
"""


class Hidden(dict[str, str]):
    """Pytest shows the arguments of a failed test."""

    def __repr__(self) -> str:
        return "a sign-in"


@pytest.fixture
def sign_in() -> Hidden:
    yours = Home(Path.home() / ".swarmcafe", "e2e")
    found = os.environ.get(VARIABLE) or yours.sign_in("claude")
    if not found:
        pytest.fail(
            f"There is no sign-in for Claude: {VARIABLE} isn't set, and {yours.folder} has none. Set the variable, or "
            "run `swarmcafe auth claude --namespace e2e`"
        )
    return Hidden({VARIABLE: found})


@pytest.mark.e2e
def test_a_real_coder_builds_a_task(tmp_path: Path, sign_in: Hidden):
    project = Project(tmp_path / f"cart-{secrets.token_hex(4)}")  # the namespace is named after it
    project.git("rm", "--quiet", "-r", ".")
    project.save(rust.files(), "a cart")
    home = Home(tmp_path / "home", f"try-{project.path.name}")
    home.create()
    settings = {
        "project": str(project.path),
        "employees": [{"name": "coder", "role": "coder", "provider": "claude", "model": "sonnet medium"}],
        "gates": {"check": {"command": "just check"}},
        "tools": rust.TOOLS,
    }
    home.config.write_text(yaml.safe_dump(settings))
    (tmp_path / "task.md").write_text(TASK)

    def containers(namespace: str, settings: Settings) -> Docker:
        return Docker(namespace, name_servers(settings.name_servers), (os.getuid(), os.getgid()))

    out = io.StringIO()
    docker = Docker(home.namespace, (), (os.getuid(), os.getgid()))
    try:
        code = try_task.run(
            [str(project.path), str(tmp_path / "task.md")],
            root=home.root,
            containers=containers,
            providers=REAL,
            clock=lambda: datetime.now(UTC),
            variables=sign_in,
            out=out,
            stdin=io.StringIO(),  # nobody answers, so a question ends it
        )
        assert code == 0, out.getvalue()

        def git(*arguments: str) -> str:
            command = ["git", f"--git-dir={home.repo}", *arguments]
            return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()

        with Store.open(home.database) as store, store.transaction() as con:
            [(task, state)] = con.execute("SELECT id, state FROM ticket WHERE level = 'task'").fetchall()
            runs = [tuple(row) for row in con.execute("SELECT model, effort, cost FROM run")]
            named = con.execute(
                "SELECT t.test FROM rule_test t JOIN result r ON r.id = t.result WHERE r.ticket = ?", (task,)
            )
            names = [row[0].rpartition("::")[2] for row in named]
            passed = [Path(row[0]).read_text() for row in con.execute("SELECT file FROM gate_run WHERE ok = 1")]
        assert state == "done" and {(model, effort) for model, effort, _ in runs} == {("sonnet", "medium")}
        assert sum(cost or 0 for *_, cost in runs) > 0
        [commit] = git("log", "--format=%H", "origin/main..swarm/epic-1").split()
        assert git("log", "-1", "--format=%s", commit) == TITLE
        new = git("show", "--format=", commit)
        assert "fn above" in new and names
        for name in names:
            assert f"fn {name}()" in new and any(f"{name} ... ok" in log for log in passed)
    finally:
        docker.clean()
        docker.remove_images()
