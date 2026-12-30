"""Takes over a namespace from before several projects: everything in it was about one, with its settings in one file.

It's done under the lock of the namespace. Every step can be done again, and `config.yaml` goes last. So the next start
goes on with one that was killed.
"""

import os
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import yaml

from swarm_cafe.connectors.merge_requests import Unreachable
from swarm_cafe.home import Home, ProjectHome, write_whole
from swarm_cafe.projects.adding import name_of
from swarm_cafe.projects.settings import write_project
from swarm_cafe.projects.store import Refusal, usable
from swarm_cafe.repo.central import Central
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.settings import SCRIPTS, is_folder, unsafe_address
from swarm_cafe.store.db import Store, StoreInUse, take_lock
from swarm_cafe.store.migrating import NoCopy, copied
from swarm_cafe.store.versions import CHAIN, Chain

CONFIG = "config.yaml"
OLD = "config.yaml.old"
_DATABASES = ("swarm.db", "github.db", "merge-requests.db")
_FOLDERS = (
    *("copies", "runs", "gates", "agents", "sockets", "chat", "repo.git", "worktrees", "worktree-owners"),
    *("cache", "ci-worktree", "ci-worktree.ready", "ci-cache", "folder-update.json"),
)
_NAMED = ("runs", "gates")  # what is saved about each run has the whole path of its file
_IN_FOLDER = "refs/swarm/in-folder"  # the main of a folder that was a project, until its remote has that too
_COMING = "refs/coming/named"
_PROJECT = (
    *("branch_prefix", "protected", "approval", "transitions", "default_provider", "providers", "employees"),
    "channels",
)


def is_from_before(home: Home) -> bool:
    return (home.folder / CONFIG).exists()


def take_over(
    home: Home,
    now: datetime,
    holder: str,
    say: Callable[[str], None],
    reached: Callable[[str], None] = lambda point: None,
    chain: Chain = CHAIN,
) -> None:
    """The caller has the lock of the shared database. `reached`: tests stop it there. Raises `Refusal`."""
    if not is_from_before(home):
        return
    given = _config(home.folder / CONFIG)
    address = _address(home, given)
    if address is None:  # it was never used
        _write_shared(home, given)
        os.replace(home.folder / CONFIG, home.settings / OLD)
        return
    project = home.project(name_of(address))
    try:
        lock = take_lock(home.folder / "swarm.db", holder)  # an older version can still run
    except StoreInUse as used:
        raise Refusal(f"{used} Stop that with Ctrl-C first") from None
    with lock:
        _move(home, project, now, reached, chain)
    if is_folder(address):
        prefix = _text(given.get("branch_prefix"), "swarm/")
        _remember_the_folder(project, address, _text(given.get("main_branch"), "main"), prefix)
    reached("folder known")
    _write_shared(home, given)
    reached("shared settings written")
    _write_project(project, given, address)
    reached("project written")
    (home.folder / "swarm.db.lock").unlink(missing_ok=True)
    os.replace(home.folder / CONFIG, project.settings / OLD)
    say(
        f"There can be several projects now. What was here is the project {project.name}, with its settings in "
        f"{project.settings} and everything else in {project.folder}"
    )


# ---- the files ------------------------------------------------------------------------------------------------------


def _move(home: Home, project: ProjectHome, now: datetime, reached: Callable[[str], None], chain: Chain) -> None:
    """The database is copied first, and moved last."""
    before, there = home.folder, project.folder
    there.mkdir(parents=True, exist_ok=True)
    if (before / "swarm.db").exists():
        copies = project.copies if project.copies.exists() else before / "copies"
        try:
            with usable(before / "swarm.db", copies, home, chain):
                copied(before / "swarm.db", copies, now, chain)
        except NoCopy as none:
            raise Refusal(f"{none}. Make sure that there is room for a copy, and start it again") from None
        reached("copied")
    for name in _FOLDERS:
        old, new = before / name, there / name
        if old.exists() and not old.is_symlink() and not new.exists():
            os.replace(old, new)
            reached(f"{name} moved")
    for name in _NAMED:
        if not (before / name).is_symlink():
            (before / name).symlink_to(Path("projects", project.name, name))
    reached("links made")
    for name in reversed(_DATABASES):
        if (before / name).exists():
            _in_one_file(before / name)
            os.replace(before / name, there / name)
            reached(f"{name} moved")


def _in_one_file(database: Path) -> None:
    """So nothing of it stays behind in the files that SQLite keeps beside it."""
    try:
        with closing(sqlite3.connect(database, isolation_level=None)) as con:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            mode = con.execute("PRAGMA journal_mode = DELETE").fetchone()[0]
    except sqlite3.Error as error:
        raise Refusal(f"{database} can't be moved: {error}. End what uses it, and start it again") from None
    if mode != "delete":
        raise Refusal(f"{database} is still used by another program. End that, and start it again")


# ---- the settings ---------------------------------------------------------------------------------------------------


def _config(file: Path) -> dict[str, Any]:
    """What is wrong in it is told with the new files. The parser's own message would show a line of it."""
    try:
        given: object = yaml.safe_load(file.read_text(encoding="utf-8"))
    except yaml.YAMLError, ValueError:
        given = "nothing that can be read"
    if given is not None and not isinstance(given, dict):
        raise Refusal(f"{file} isn't a group of settings in YAML. Correct that, and start it again")
    return cast(dict[str, Any], given or {})


def _address(home: Home, given: Mapping[str, Any]) -> str | None:
    """Of its repository, or the path of its folder. None: it had no project."""
    address = given.get("project")
    if address is None and not (home.folder / "swarm.db").exists():
        return None
    if not isinstance(address, str) or not address.strip():
        file = home.folder / CONFIG
        raise Refusal(f"project: {file} doesn't name the project of this namespace any more. Put it back")
    if wrong := unsafe_address(address):
        raise Refusal(f"project: {'. '.join(wrong)}. Correct it in {home.folder / CONFIG}")
    return os.path.expanduser(address) if is_folder(address) else address


def _write_shared(home: Home, given: Mapping[str, Any]) -> None:
    gates = _group(given.get("gates"))
    slots = {name: _group(gates.get(name))["slots"] for name in SCRIPTS if "slots" in _group(gates.get(name))}
    shared = {**_only(given, ("limits",)), **({"slots": slots} if slots else {})}
    write_whole(home.shared, _yaml(shared), 0o644)


def _write_project(project: ProjectHome, given: Mapping[str, Any], address: str) -> None:
    """Its repository keeps its check and its whole suite itself, so the scripts only call them."""
    repository = {"name": project.name, "address": address, "branch": given.get("main_branch", "main")}
    repository |= _only(given, ("merge",))
    gates = _group(given.get("gates"))
    verify = _group(gates.get("verify"))
    quiet = {name: _only(_group(gates.get(name)), ("silence_minutes",)) for name in SCRIPTS}
    commands = {"check": _group(gates.get("check")).get("command", "just check"), "verify": verify.get("command")}
    into = f"cd {project.name} || exit 1\n"
    scripts = {name: f"{into}{command}" for name, command in commands.items() if isinstance(command, str)}
    text = {"repositories": [repository], **_only(verify, ("where",)), **_only(given, _PROJECT)}
    of_gates = {**{name: one for name, one in quiet.items() if one}, **_only(given, ("tools",))}
    write_project(project, _yaml(text), _yaml(of_gates), **scripts)


def _group(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _only(given: Mapping[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
    return {name: given[name] for name in names if name in given}


def _text(value: object, usual: str) -> str:
    return value if isinstance(value, str) else usual


def _yaml(values: Mapping[str, Any]) -> str:
    return yaml.safe_dump(dict(values), sort_keys=False, allow_unicode=True)


# ---- a project in a folder ------------------------------------------------------------------------------------------


def _remember_the_folder(project: ProjectHome, folder: str, main: str, prefix: str) -> None:
    """Its main is fetched once more. The folder itself stays as it is, from now on for good."""
    central = Central(project.repo, folder, main, prefix)
    central.make_ready()
    try:
        central.sync()
    except GitFailed, Unreachable:
        pass  # it's gone, so what was fetched last counts
    if (there := central.commit(central.main)) is not None:
        central.git.run("update-ref", _IN_FOLDER, there)


def lacks(central: Central) -> str | None:
    """What the remote that you named doesn't have of the folder. None: it has everything, and is never asked again.

    Raises what `Central.reach` does."""
    if (there := central.commit(_IN_FOLDER)) is None:
        return None
    coming = f"+refs/heads/{central.main_branch}:{_COMING}"
    central.reach("fetch", "--quiet", "--no-tags", "--", central.project, coming)
    if not central.contains(_COMING, there):
        main = central.main_branch
        return f"{main} of {central.project} doesn't have what {main} has in the folder. Push {there} there first"
    central.git.run("update-ref", "-d", _COMING)
    central.git.run("update-ref", "-d", _IN_FOLDER)
    return None


# ---- the commits ----------------------------------------------------------------------------------------------------


def read_the_lines(project: ProjectHome, store: Store, central: Central) -> None:
    """What the lines in the messages say about the commits of open epics gets into the database, once."""
    if not (project.settings / OLD).exists():
        return
    with store.transaction() as con:
        if con.execute("SELECT 1 FROM commit_fact LIMIT 1").fetchone() is not None:
            return
        works = {row[0] for row in con.execute("SELECT id FROM work")}
        its = """SELECT t.id FROM ticket t JOIN ticket e ON e.id = t.epic
            WHERE e.state NOT IN ('done', 'cancelled')"""
        tickets = {row[0] for row in con.execute(its)}
        query = """INSERT INTO commit_fact (repository, sha, ticket, work, employee, unfinished, fix)
            VALUES (?, ?, ?, ?, ?, ?, ?)"""
        for commit in central.of_branches():
            made = commit.made
            if made is not None and made.ticket in tickets and (made.work is None or made.work in works):
                fix = "\n".join(made.fixes) or None
                values = (central.name, commit.id, made.ticket, made.work, made.employee, made.unfinished, fix)
                con.execute(query, values)
