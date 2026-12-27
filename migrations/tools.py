"""CQL and E, which prove the migrations, in fixed versions. They are fetched only where proofs run."""

import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

from checks.download import DownloadFailed, fetch

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / ".cache/migrations"

JAVA = 21  # the oldest that CQL is run with

CQL_VERSION = "20261207"
# a release of our own, since the project deletes its old ones. Its licence is beside it
CQL_URL = f"https://github.com/swarm-cafe/swarm.cafe/releases/download/tools-cql-{CQL_VERSION}/cql.jar"
CQL_SHA256 = "851821a415f8b804b447bee459407cb1f2a36abf58fde15ff212ea96aabf3168"

E_VERSION = "3.2.5"
E_URL = "https://wwwlehre.dhbw-stuttgart.de/~sschulz/WORK/E_DOWNLOAD/V_3.2/E.tgz"
E_SHA256 = "074c8e5fc3062476341ce790fd15ad8004d322d6b6627844bd2768a8830bd4ae"


class ToolsFailed(Exception):
    """One of the tools is missing, and couldn't be fetched or built."""


@dataclass(frozen=True)
class Tools:
    java: Path
    cql: Path
    e: Path


def e_path() -> Path:
    """Where E is once it's built. Its name has the checksum of what it was built from."""
    return FOLDER / f"eprover-{E_VERSION}-{E_SHA256[:12]}"


def ready() -> Tools:
    """All tools. What is missing is fetched, checked and built. Raises `ToolsFailed`."""
    java = _java()
    cql = FOLDER / f"cql-{CQL_VERSION}.jar"
    _fetch(CQL_URL, cql, CQL_SHA256)
    if not e_path().exists():
        _build_e(e_path())
    return Tools(java, cql, e_path())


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


def _fetch(url: str, path: Path, sha256: str) -> None:
    try:
        fetch(url, path, sha256)
    except DownloadFailed as error:
        raise ToolsFailed(str(error)) from error


def _build_e(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="e-", dir=path.parent) as name:
        folder = Path(name)
        archive = folder / "E.tgz"
        _fetch(E_URL, archive, E_SHA256)
        source = folder / "source"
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
