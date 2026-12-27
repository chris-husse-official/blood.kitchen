"""Fetching CQL and E, with files in place of the internet."""

import hashlib
import io
import tarfile
from collections.abc import Callable
from pathlib import Path

import pytest

from checks import download
from migrations import tools
from migrations.tools import ToolsFailed, ready

JAR = b"a jar"
CONFIGURE = "#!/bin/sh\necho configured > settings\n"
MAKEFILE = "all:\n\tcp settings PROVER/eprover\n"


def source(configure: str = CONFIGURE, name: str = "E/configure") -> bytes:
    """An archive like E's."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        for path, text, mode in (
            (name, configure, 0o755),
            ("E/Makefile", MAKEFILE, 0o644),
            ("E/PROVER/README", "", 0o644),
        ):
            entry = tarfile.TarInfo(path)
            entry.size, entry.mode = len(text), mode
            archive.addfile(entry, io.BytesIO(text.encode()))
    return packed.getvalue()


class Internet:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files, self.asked = files, list[str]()

    def __call__(self, url: str, timeout: float) -> io.BytesIO:
        self.asked.append(url)
        return io.BytesIO(self.files[url])


def java(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    """A stand-in that only says its version, and where Java says it."""
    path = tmp_path / "java"
    path.write_text(f"""#!/bin/sh\necho 'openjdk version "{version}" 2026-10-22' >&2\n""")
    path.chmod(0o755)
    monkeypatch.setattr(tools.shutil, "which", lambda _: str(path))


type Setup = Callable[..., Internet]


@pytest.fixture
def internet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    """These files, whose checksums are the right ones."""

    def setup(jar: bytes = JAR, e: bytes | None = None) -> Internet:
        archive = source() if e is None else e
        found = Internet({tools.CQL_URL: jar, tools.E_URL: archive})
        monkeypatch.setattr(tools, "FOLDER", tmp_path / "tools")
        monkeypatch.setattr(tools, "CQL_SHA256", hashlib.sha256(JAR).hexdigest())
        monkeypatch.setattr(tools, "E_SHA256", hashlib.sha256(archive).hexdigest())
        monkeypatch.setattr(download.urllib.request, "urlopen", found)
        java(tmp_path, monkeypatch, "21.0.13.0.2")
        return found

    return setup


def kept(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "tools").iterdir())


def test_the_tools_are_fetched_and_built_once(internet: Setup, tmp_path: Path):
    web = internet()
    found = ready()
    assert found.java == tmp_path / "java"
    assert found.cql.read_bytes() == JAR
    assert found.e.read_text() == "configured\n"
    assert ready() == found
    assert web.asked == [tools.CQL_URL, tools.E_URL]
    assert kept(tmp_path) == sorted([found.cql, found.e])


def test_a_file_with_another_checksum_is_refused_and_not_kept(internet: Setup, tmp_path: Path):
    internet(jar=b"another jar")
    with pytest.raises(ToolsFailed, match="checksum"):
        ready()
    assert kept(tmp_path) == []


def test_a_file_that_changed_later_is_refused(internet: Setup):
    internet()
    ready().cql.write_bytes(b"another jar")
    with pytest.raises(ToolsFailed, match="checksum"):
        ready()


def test_an_archive_with_another_checksum_is_never_unpacked(
    internet: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    internet()
    monkeypatch.setattr(tools, "E_SHA256", "0" * 64)
    monkeypatch.setattr(tools.tarfile, "open", lambda *_: pytest.fail("it was opened"))
    with pytest.raises(ToolsFailed, match="checksum"):
        ready()
    assert [path.suffix for path in kept(tmp_path)] == [".jar"]


def test_a_download_that_breaks_off_leaves_nothing(internet: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    class Broken(io.BytesIO):
        def read(self, size: int | None = -1, /) -> bytes:
            if self.tell():
                raise ConnectionResetError("gone")
            return super().read(1)

    internet()
    monkeypatch.setattr(download.urllib.request, "urlopen", lambda *_, **__: Broken(JAR))
    with pytest.raises(ToolsFailed, match="couldn't be downloaded: gone"):
        ready()
    assert kept(tmp_path) == []


def test_a_build_that_fails_says_why_and_leaves_nothing(internet: Setup, tmp_path: Path):
    internet(e=source("#!/bin/sh\necho no compiler here\nexit 1\n"))
    with pytest.raises(ToolsFailed, match="no compiler here"):
        ready()
    assert [path.suffix for path in kept(tmp_path)] == [".jar"]


def test_an_archive_cant_write_beside_its_folder(internet: Setup, tmp_path: Path):
    internet(e=source(name="../../outside"))
    with pytest.raises(ToolsFailed, match="couldn't be unpacked"):
        ready()
    assert not list(tmp_path.rglob("outside"))


def test_without_java_it_says_so(internet: Setup, monkeypatch: pytest.MonkeyPatch):
    web = internet()
    monkeypatch.setattr(tools.shutil, "which", lambda _: None)
    with pytest.raises(ToolsFailed, match="needs Java 21"):
        ready()
    assert web.asked == []


@pytest.mark.parametrize("version", ["1.8.0_482", "17.0.19", "20"])
def test_an_older_java_is_refused(version: str, internet: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    web = internet()
    java(tmp_path, monkeypatch, version)
    with pytest.raises(ToolsFailed, match=f"needs Java 21 or newer.*{version}"):
        ready()
    assert web.asked == []


@pytest.mark.parametrize("version", ["21", "25.0.1", "27-ea"])
def test_a_newer_java_is_fine(version: str, internet: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    internet()
    java(tmp_path, monkeypatch, version)
    assert ready().java == tmp_path / "java"


def test_a_java_that_doesnt_start_is_refused(internet: Setup, tmp_path: Path):
    web = internet()
    (tmp_path / "java").write_text("#!/bin/sh\necho 'no runtime here'\nexit 1\n")
    with pytest.raises(ToolsFailed, match="needs Java 21 or newer.*no runtime here"):
        ready()
    assert web.asked == []
