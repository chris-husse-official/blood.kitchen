"""Git LFS: large files whose content isn't in the repository itself, but beside it, also at the service.

What the swarm needs of it is on Git's command line, since it ignores your own settings. Git only starts `git-lfs` for
files that the project gives to it, so nobody else has to have it.
"""

import re
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from swarm_cafe.repo.git import Git, GitFailed

if TYPE_CHECKING:
    from swarm_cafe.repo.central import Central

MISSING = (
    "it keeps files in Git LFS, and the machine that the swarm runs on doesn't have that. Install it there, such as "
    "with `sudo apt install git-lfs` or `brew install git-lfs`. Other ways are at https://git-lfs.com"
)
_FILTERS = {
    "filter.lfs.process": "git-lfs filter-process",
    "filter.lfs.clean": "git-lfs clean -- %f",
    "filter.lfs.smudge": "git-lfs smudge -- %f",
    "filter.lfs.required": "true",  # else a file that can't be had would be there without its content
    # Two versions of a file are a conflict without marks, as in any file that isn't text. Marks would come between the
    # lines that Git has instead of the content, and nobody would find them once that is a file of Git LFS again
    "merge.lfs.driver": "false",
}
_OVER_SSH = re.compile(r"ssh://(?:[^@/]*@)?([^:/]+)(?::\d+)?/(.*)|(?:[^@/:]*@)?([^:/]+):(?!//)(.*)")
# a line of a .gitattributes, or a macro in it
_GIVEN = r"^[[:space:]]*[^#[:space:]].*[[:space:]]filter=lfs([[:space:]]|$)"


def settings(address: str) -> dict[str, str]:
    """For everything that Git does with this repository. `address`: its own.

    A `.lfsconfig` in the project can name other servers. These here win, so nothing is ever asked or sent there. Over
    SSH, Git LFS asks the same machine there where the files are."""
    over_the_web = address.startswith(("https://", "http://"))
    there = f"{address}/info/lfs" if over_the_web else address
    asks = {f"lfs.{there}.access": "basic"} if over_the_web else {}  # with the sign-in from the beginning
    return _FILTERS | asks | {
        "lfs.url": there,
        "lfs.pushurl": there,
        f"lfs.{_web_form(there)}.locksverify": "false",
        "lfs.skipdownloaderrors": "false",
        "lfs.allowincompletepush": "false",
        "lfs.transfer.maxretries": "1",  # the swarm's own tries are the ones that count
        # by this name, `git lfs push` knows what of main is there already
        "remote.origin.url": address,
    }  # fmt: skip


def _web_form(address: str) -> str:
    """How Git LFS names a server in its settings, also one that it reaches over SSH."""
    if found := _OVER_SSH.fullmatch(address):
        return f"https://{found[1] or found[3]}/{(found[2] or found[4]).lstrip('/')}"
    return address


def uses_lfs(central: Central, commit: str) -> bool:
    """Whether the project gives files to it in this commit."""
    return _uses(central.git, commit)


def fetch(central: Central, commit: str) -> None:
    """The content of all its files in this commit. It asks nobody when that is here already."""
    if _uses(central.git, commit):
        if not is_there():
            raise _missing()
        central.reach("lfs", "fetch", "origin", commit)


def add(git: Git, *args: str, worktree: Path, index: Path) -> None:
    """`git add`. The files there can be the first ones that the project gives to it."""
    try:
        git.run("add", *args, worktree=worktree, index=index)
    except GitFailed as failed:
        if "filter 'lfs' failed" in str(failed) and not is_there():
            raise _missing() from failed
        raise


def push(central: Central, commit: str) -> None:
    """What the project doesn't have yet of the files in this commit and those before it."""
    if _uses(central.git, commit):
        central.reach("lfs", "push", "origin", commit)


def problems(central: Central) -> list[str]:
    """Whether it's missing on this machine and the project needs it. When it's here, nothing is looked at."""
    if is_there():
        return []
    if central.commit(central.main) is not None:
        needed = uses_lfs(central, central.main)
    else:
        with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
            there = central.newest_only(Path(folder) / "repo.git")
            needed = uses_lfs(there, there.main)
    return [f"project: {MISSING}"] if needed else []


def is_there() -> bool:
    return shutil.which("git-lfs") is not None


def _missing() -> GitFailed:
    return GitFailed(f"the project can't be used, {MISSING}")


def _uses(git: Git, commit: str) -> bool:
    files = (":(top,glob)**/.gitattributes",)
    return bool(git.run("grep", "-l", "-E", "-e", _GIVEN, commit, "--", *files, ok=(0, 1)))
