"""CQL and E, which prove the migrations, which are in Git LFS."""

import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

from checks.download import DownloadFailed, fetch, page

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / ".cache/migrations"

JAVA = 21  # the oldest that CQL is run with

FILES = ROOT / "migrations/lfs"  # CQL and E, in Git LFS

# to update CQL, delete its file, and `just check` downloads the newest version. Every saved proof names the version, so
# each has to be made anew then
CQL_NEWEST = "https://api.github.com/repos/CategoricalData/CQL/releases/latest"

E_VERSION = "3.2.5"  # CQL can't read the answers of 3.5, which start with % and no longer with #
E_URL = "https://wwwlehre.dhbw-stuttgart.de/~sschulz/WORK/E_DOWNLOAD/V_3.2/E.tgz"
E_SHA256 = "074c8e5fc3062476341ce790fd15ad8004d322d6b6627844bd2768a8830bd4ae"

_POINTER = b"version https://git-lfs"  # what a file starts with that Git LFS hasn't fetched


class ToolsFailed(Exception):
    """One of the tools is missing, and couldn't be fetched or built."""


@dataclass(frozen=True)
class Tools:
    java: Path
    cql: Path
    e: Path


def cql_version() -> str:
    return _cql().stem.removeprefix("cql-")


def e_path() -> Path:
    """Where E is once it's built. Its name has the checksum of what it was built from."""
    return FOLDER / f"eprover-{E_VERSION}-{E_SHA256[:12]}"


def files() -> tuple[Path, Path]:
    """CQL and the source of E. One that isn't there is downloaded, to be committed. Raises `ToolsFailed`."""
    cql, e = _cql(), FILES / f"E-{E_VERSION}.tgz"
    for path in (cql, e):
        if path.exists() and _is_pointer(path):
            raise ToolsFailed(f"Git LFS hasn't fetched {path}. Run: git lfs pull")
    try:
        fetch(E_URL, e, E_SHA256)
    except DownloadFailed as error:
        raise ToolsFailed(str(error)) from error
    return cql, e


def ready() -> Tools:
    """All tools, with E built. Raises `ToolsFailed`."""
    java = _java()
    cql, e = files()
    if not e_path().exists():
        _build_e(e, e_path())
    return Tools(java, cql, e_path())


def _cql() -> Path:
    found = sorted(FILES.glob("cql-*.jar"))
    if len(found) > 1:
        raise ToolsFailed(f"Only one of these can be used, so delete the others: {', '.join(map(str, found))}")
    return found[0] if found else _newest_cql()


def _newest_cql() -> Path:
    try:
        release = json.loads(page(CQL_NEWEST))
        version = release["tag_name"]
        if not re.fullmatch(r"\d+(\.\d+)*", version):  # it becomes part of the file's name
            raise ValueError(f"{version!r} is no version")
        [jar] = [one for one in release["assets"] if one["name"] == "cql.jar"]
        path = FILES / f"cql-{version}.jar"
        fetch(jar["browser_download_url"], path, jar["digest"].removeprefix("sha256:"))
    except DownloadFailed as error:
        raise ToolsFailed(str(error)) from error
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ToolsFailed(f"{CQL_NEWEST} doesn't name CQL's newest version as expected: {error!r}") from error
    return path


def _is_pointer(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(len(_POINTER)) == _POINTER


def _java() -> Path:
    needs = f"CQL needs Java {JAVA} or newer"
    java = shutil.which("java")
    if java is None:
        raise ToolsFailed(f"{needs}, and there is no Java on this machine")
    try:
        said = subprocess.run([java, "-version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
    except OSError as error:
        raise ToolsFailed(f"{needs}, and {java} doesn't start: {error}") from error
    version = re.search(r'version "((\d+)[^"]*)"', said)  # Java 8 and older say 1.8
    if version is None:
        raise ToolsFailed(f"{needs}, and {java} doesn't say its version, but: {said.strip()[-500:]}")
    if int(version[2]) < JAVA:
        raise ToolsFailed(f"{needs}, and {java} is {version[1]}. Put a newer one first in PATH")
    return Path(java)


def _build_e(archive: Path, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="e-", dir=path.parent) as name:
        source = Path(name) / "source"
        try:
            with tarfile.open(archive) as packed:
                packed.extractall(source, filter="data")
        except (tarfile.TarError, OSError) as error:
            raise ToolsFailed(f"E couldn't be unpacked: {error}") from error
        for command in (["./configure"], ["make", f"-j{os.process_cpu_count() or 1}"]):
            try:
                done = subprocess.run(
                    command, cwd=source / "E", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
                )
            except OSError as error:
                raise ToolsFailed(f"E couldn't be built, which needs make and a C compiler: {error}") from error
            if done.returncode:
                raise ToolsFailed(f"E couldn't be built. `{' '.join(command)}` says:\n{done.stdout[-2000:]}")
        (source / "E/PROVER/eprover").replace(path)
