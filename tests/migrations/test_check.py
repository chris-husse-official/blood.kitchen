"""What `check` says about the versions of the schema, in Git repositories of their own. None of it needs CQL, but the
last test, which plays a pull request with a made-up proof."""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from checks import stamp
from migrations import check as checking
from migrations.check import EXAMPLE, main, problems, touched
from migrations.operations import draft, plan, write
from migrations.prove import hashed, prove
from migrations.sql import script
from migrations.tools import FILES, FOLDER, ToolsFailed, ready
from swarm_cafe.store.versions import CHAIN, SHARED_CHAIN, Chain, joined, tokens
from tests.migrations.conftest import SMALL

LABEL = "CREATE TABLE label (id INTEGER PRIMARY KEY, name TEXT) STRICT;\n"
COLOR = LABEL.replace("label", "color")
SIZE = LABEL.replace("label", "size")


class Repository:
    """Version 1 is in main, and a branch goes on from there. New tables need no CQL."""

    def __init__(self, root: Path):
        self.root = root
        self.chain = Chain(root / "versions", root / "schema.sql")
        self.chain.folder.mkdir()
        (self.chain.folder / "0001.sql").write_text(SMALL)
        self.chain.schema.write_text(SMALL)
        self.git(["init", "--quiet", "-b", "main"])
        self.commit()
        self.lands()

    def git(self, arguments: list[str]) -> str:
        who = ["-c", "user.name=Ada", "-c", "user.email=ada@example.com"]
        return subprocess.run(
            ["git", *who, *arguments], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout

    def commit(self) -> None:
        self.git(["add", "--all"])
        self.git(["commit", "--quiet", "--allow-empty", "-m", "a change"])

    def lands(self, tag: str | None = None) -> None:
        """This commit is in main now, and released when it gets a tag."""
        self.git(["update-ref", "refs/remotes/origin/main", "HEAD"])
        if tag:
            self.git(["tag", tag])

    def adds(self, number: int, schema: str, before: int = 1) -> None:
        old = self.chain.snapshot(before)
        operations, missing = draft(old, schema, [])
        assert not missing
        self.chain.schema.write_text(schema)
        self.file(number, "sql").write_text(schema)
        self.file(number, "yaml").write_text(write(before, operations))
        self.file(number, "run.sql").write_text(script(plan(old, schema, operations), old, schema))
        self.file(number, "proof.json").write_text(prove(self.chain, number, lambda _: None))

    def removes(self, number: int) -> None:
        for path in self.chain.folder.glob(f"{number:04}.*"):
            path.unlink()

    def file(self, number: int, kind: str) -> Path:
        return self.chain.folder / f"{number:04}.{kind}"

    def problems(self) -> list[str]:
        return problems(self.chain, self.git)


@pytest.fixture
def repository(tmp_path: Path) -> Repository:
    return Repository(tmp_path)


def test_a_changed_schema_without_a_migration_fails(repository: Repository):
    assert repository.problems() == []
    repository.chain.schema.write_text(SMALL + LABEL)
    [problem] = repository.problems()
    assert "run `just migration`" in problem
    repository.adds(2, SMALL + LABEL)
    assert repository.problems() == []


def test_a_schema_that_sqlite_cant_read_fails(repository: Repository):
    repository.chain.schema.write_text(SMALL.replace("role TEXT NOT NULL,", "role TEXT NOT NULL"))
    [problem] = repository.problems()
    assert "SQLite can't read" in problem


def test_a_changed_comment_doesnt(repository: Repository):
    repository.adds(2, SMALL + LABEL)
    repository.commit()
    repository.lands()
    for path in (repository.chain.schema, *repository.chain.folder.glob("*.sql")):
        path.write_text("-- new\n" + path.read_text().replace("-- where it comes from", "-- from where"))
    listed = repository.file(2, "yaml")
    listed.write_text(f"# a new table\n{listed.read_text()}")
    assert repository.problems() == []


CHANGES = {
    "the snapshot before": (1, "sql", "note-says-something", "note-says-nothing"),
    "the snapshot": (2, "sql", "name TEXT", "title TEXT"),
    "the list": (2, "yaml", "label", "color"),
    "the SQL": (2, "run.sql", "name TEXT", "title TEXT"),
    "the proof": (2, "proof.json", '"from": 1', '"from": 0'),
}


@pytest.mark.parametrize("file", CHANGES)
def test_a_changed_file_after_the_proof_fails(file: str, repository: Repository):
    """Also when none of them is in main yet."""
    repository.git(["rm", "--quiet", "--cached", "-r", "."])
    repository.commit()
    repository.lands()
    repository.adds(2, SMALL + LABEL)
    assert repository.problems() == []
    number, kind, before, after = CHANGES[file]
    path = repository.file(number, kind)
    assert before in path.read_text()
    path.write_text(path.read_text().replace(before, after))
    assert repository.problems()


def test_a_version_in_main_that_changed_fails(repository: Repository):
    repository.adds(2, SMALL + LABEL)
    repository.commit()
    repository.lands()
    repository.adds(2, SMALL + COLOR)  # with a proof of its own
    [problem] = repository.problems()
    assert "version 2 is in main" in problem and "new number" in problem


def test_one_that_was_released_and_is_gone_fails(repository: Repository):
    repository.adds(2, SMALL + LABEL)
    repository.commit()
    repository.lands("v2026.12.26.9")
    repository.git(["tag", "tools-cql-20261207", "HEAD~1"])
    repository.git(["tag", "v2026.12.25.41", "HEAD~1"])  # an older one, though its last number is higher
    repository.removes(2)
    repository.adds(3, SMALL + COLOR)
    [problem] = repository.problems()
    assert "version 2 was released" in problem and "ask the owner" in problem


def test_one_that_was_released_after_the_branch_began_cant_go_either(repository: Repository):
    repository.adds(2, SMALL + LABEL)
    repository.commit()
    repository.lands()
    repository.git(["branch", "feature"])
    repository.commit()
    repository.lands("v2026.12.26.9")
    repository.git(["checkout", "--quiet", "feature"])
    repository.removes(2)
    repository.adds(3, SMALL + COLOR)
    repository.commit()
    assert any("version 2 was released" in problem for problem in repository.problems())


def test_one_that_wasnt_released_may_be_replaced_under_a_new_number(repository: Repository):
    repository.lands("v2026.12.26.9")
    repository.adds(2, SMALL + LABEL)
    repository.commit()
    repository.lands()
    repository.removes(2)
    repository.adds(3, SMALL + COLOR)
    assert repository.problems() == []
    repository.commit()
    repository.lands("v2026.12.27.1")
    assert repository.problems() == []


def test_a_withdrawn_number_that_is_used_again_fails(repository: Repository):
    repository.adds(2, SMALL + LABEL)
    repository.commit()
    repository.removes(2)
    repository.adds(3, SMALL + COLOR)
    repository.commit()
    repository.lands()
    repository.removes(3)
    repository.adds(2, SMALL + SIZE)
    assert any("version 2 was in main" in problem for problem in repository.problems())
    repository.removes(2)
    repository.adds(2, SMALL + LABEL)  # what it was
    assert not any("version 2 was in main" in problem for problem in repository.problems())


def test_the_branch_is_compared_with_where_it_left_main(repository: Repository):
    """A newer version in main, even a released one, is no change of the branch."""
    repository.git(["checkout", "--quiet", "-b", "feature"])
    repository.git(["checkout", "--quiet", "main"])
    repository.adds(2, SMALL + LABEL)
    repository.commit()
    repository.lands("v2026.12.27.1")
    repository.git(["checkout", "--quiet", "feature"])
    assert repository.problems() == []
    assert not touched(repository.git)
    repository.adds(2, SMALL + COLOR)  # it gets another number after the rebase
    assert repository.problems() == []


def test_without_main_it_says_what_to_do(repository: Repository):
    repository.git(["update-ref", "-d", "refs/remotes/origin/main"])
    [problem] = repository.problems()
    assert "git fetch origin" in problem
    assert touched(repository.git)  # nothing shows that it isn't


@pytest.mark.parametrize(
    ("path", "is_touched"),
    [
        ("src/swarm_cafe/store/migrations/0002.run.sql", True),
        ("tests/migrations/example/0002.proof.json", True),
        ("migrations/prove.py", True),
        ("src/swarm_cafe/store/versions.py", True),  # the proof reads the SQL with it
        ("checks/download.py", True),  # it fetches CQL and E
        ("src/swarm_cafe/store/migrating.py", True),
        ("tests/migrations/recorded/0001/all-done.db.gz", True),
        ("tests/support/recorded.py", True),  # it records the databases
        ("tests/support/played.py", True),  # it plays the epic on in them
        ("tests/store/test_migrating.py", True),  # the tests of the example use it
        ("checks/run.py", True),  # it runs the parts of the job
        ("src/swarm_cafe/chat/search.py", True),  # a migration fills the search index with it
        ("src/swarm_cafe/chat/reading.py", False),  # the other code is only tried after the merge
        ("src/swarm_cafe/store/db.py", False),
        ("docs/architecture/data.md", False),
    ],
)
def test_a_branch_touches_a_migration_when_it_adds_changes_or_removes_one_or_its_tool(
    path: str, is_touched: bool, repository: Repository
):
    assert (stamp.ROOT / path).exists() or path.endswith("0002.run.sql")
    file = repository.root / path
    file.parent.mkdir(parents=True)
    for change in (lambda: file.write_text("1"), lambda: file.write_text("2"), file.unlink):
        assert not touched(repository.git)
        change()
        assert touched(repository.git) == is_touched  # before it's committed
        repository.commit()
        assert touched(repository.git) == is_touched
        repository.lands()


def test_git_looks_at_our_repository_whatever_its_variables_say(
    repository: Repository, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
):
    """Git sets them for its hooks, and they would lead to another repository."""
    ours = repository.git(["rev-parse", "HEAD"])
    monkeypatch.setattr(checking, "ROOT", repository.root)
    monkeypatch.setenv("GIT_DIR", str(tmp_path_factory.mktemp("other")))
    assert checking.git(["rev-parse", "HEAD"]) == ours


def test_the_command_looks_at_our_versions_and_the_example(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    seen: list[Chain] = []

    def finds(chain: Chain, git: Callable[[list[str]], str]) -> list[str]:
        seen.append(chain)
        return ["something is wrong"] if chain == EXAMPLE else []

    monkeypatch.setattr(checking, "problems", finds)
    assert main() == 1
    assert seen == [CHAIN, SHARED_CHAIN, EXAMPLE]
    assert "something is wrong" in capsys.readouterr().out
    monkeypatch.setattr(checking, "problems", lambda *_: [])
    assert main() == 0


def test_the_command_requires_cql_and_e(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    def files() -> None:
        raise ToolsFailed("CQL couldn't be downloaded")

    monkeypatch.setattr(checking, "problems", lambda *_: [])
    monkeypatch.setattr(checking, "files", files)
    assert main() == 1
    assert "CQL couldn't be downloaded" in capsys.readouterr().out


@pytest.mark.slow
@pytest.mark.proofs
def test_a_migration_with_a_made_up_proof_fails_on_a_pull_request(tmp_path: Path):
    """In a copy of this repository, a branch adds the example, whose SQL loses a value. `check` can't see that."""
    ready()
    for name in ("checks", "ci", "migrations", "src", "tests"):
        shutil.copytree(stamp.ROOT / name, tmp_path / name, ignore=shutil.ignore_patterns("__pycache__", "lfs"))
    (tmp_path / "migrations/lfs").symlink_to(FILES)
    for name in ("pyproject.toml", "uv.lock", ".python-version", ".gitignore"):
        shutil.copy(stamp.ROOT / name, tmp_path)
    (tmp_path / ".cache").mkdir()
    (tmp_path / ".cache/migrations").symlink_to(FOLDER)
    (tmp_path / "tests/migrations/test_check.py").unlink()  # or this test would start itself, again and again

    folder = tmp_path / EXAMPLE.folder.relative_to(stamp.ROOT)
    sql, proof = folder / "0002.run.sql", folder / "0002.proof.json"
    right = sql.read_text()
    assert right.count('"priority", "source", NULL,') == 1
    wrong = right.replace('"priority", "source", NULL,', '"priority", NULL, NULL,')
    sql.write_text(wrong)
    made_up = json.loads(proof.read_text())
    made_up["sql"] = hashed(joined(tokens(wrong)))
    proof.write_text(json.dumps(made_up))

    def git(*arguments: str) -> None:
        who = ["-c", "user.name=Ada", "-c", "user.email=ada@example.com"]
        subprocess.run(["git", *who, *arguments], cwd=tmp_path, check=True, capture_output=True)

    git("init", "--quiet", "-b", "main")
    git("add", "--all", "--", ".", f":!{folder.relative_to(tmp_path)}")
    git("commit", "--quiet", "-m", "main")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("add", "--all")
    git("commit", "--quiet", "-m", "the example")

    # nothing of the pytest that runs this test, and the swarm's code from the copy too
    ours = {name: value for name, value in os.environ.items() if not name.startswith(("PYTEST_", "GIT_"))}

    def runs(*module: str) -> tuple[int, str]:
        done = subprocess.run(
            [sys.executable, "-m", *module],
            cwd=tmp_path,
            env={**ours, "PYTHONPATH": str(tmp_path / "src")},
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stdout + done.stderr

    code, said = runs("migrations.check")
    assert code == 0, said
    code, said = runs("migrations.prove_all", "--if-touched")
    assert code == 1, said
    assert "proofs passed" in said, said  # CQL doesn't look at what the SQL does
    assert "migration-tests failed" in said and "ticket: " in said and "rows are gone or changed" in said, said
