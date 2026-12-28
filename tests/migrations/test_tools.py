"""Fetching CQL and E, with files in place of the internet."""

import hashlib
import io
import json
import tarfile
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError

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


CQL = "https://example.org/9/cql.jar"


def release(tag: str = "20270101.2", jar: bytes = JAR) -> bytes:
    """What GitHub says about CQL's newest release."""
    asset = {"name": "cql.jar", "browser_download_url": CQL, "digest": f"sha256:{hashlib.sha256(jar).hexdigest()}"}
    return json.dumps({"tag_name": tag, "assets": [asset]}).encode()


type Setup = Callable[..., Internet]


@pytest.fixture
def internet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    """CQL's and E's sites with these files, whose checksums are right, and neither of them in the repository."""

    def setup(jar: bytes = JAR, e: bytes | None = None, newest: bytes | None = None) -> Internet:
        archive = source() if e is None else e
        found = Internet(
            {
                tools.CQL_NEWEST: release() if newest is None else newest,
                CQL: jar,
                tools.E_URL: archive,
            }
        )
        monkeypatch.setattr(tools, "E_SHA256", hashlib.sha256(archive).hexdigest())
        monkeypatch.setattr(tools, "FOLDER", tmp_path / "built")
        monkeypatch.setattr(tools, "FILES", tmp_path / "lfs")
        monkeypatch.setattr(download.urllib.request, "urlopen", found)
        monkeypatch.setattr(download.time, "sleep", lambda _: None)
        java(tmp_path, monkeypatch, "21.0.13.0.2")
        return found

    return setup


def kept(tmp_path: Path) -> list[str]:
    return sorted(path.name for path in (tmp_path / "lfs").iterdir())


def built(tmp_path: Path) -> list[Path]:
    return list((tmp_path / "built").iterdir()) if (tmp_path / "built").exists() else []


def test_tools_that_are_missing_are_downloaded_once(internet: Setup, tmp_path: Path):
    web = internet()
    found = ready()
    assert found.java == tmp_path / "java"
    assert found.cql.read_bytes() == JAR
    assert found.e.read_text() == "configured\n"
    assert kept(tmp_path) == [f"E-{tools.E_VERSION}.tgz", "cql-20270101.2.jar"]
    assert built(tmp_path) == [found.e]
    assert tools.cql_version() == "20270101.2"
    assert ready() == found
    assert web.asked == [tools.CQL_NEWEST, CQL, tools.E_URL]


def test_the_tools_that_are_there_are_used_without_the_internet(internet: Setup, tmp_path: Path):
    web = internet()
    (tmp_path / "lfs").mkdir()
    (tmp_path / "lfs/cql-1.jar").write_bytes(b"an old jar")
    (tmp_path / f"lfs/E-{tools.E_VERSION}.tgz").write_bytes(source())
    assert ready().cql == tmp_path / "lfs/cql-1.jar"
    assert tools.cql_version() == "1"
    assert web.asked == []


def test_two_versions_of_a_tool_are_refused(internet: Setup, tmp_path: Path):
    internet()
    ready()
    (tmp_path / "lfs/cql-1.jar").write_bytes(JAR)
    with pytest.raises(ToolsFailed, match="Only one of these"):
        ready()


@pytest.mark.parametrize("name", ["cql-1.jar", f"E-{tools.E_VERSION}.tgz"])
def test_a_file_that_git_lfs_has_not_fetched_is_refused(name: str, internet: Setup, tmp_path: Path):
    internet()
    (tmp_path / "lfs").mkdir()
    (tmp_path / "lfs" / name).write_bytes(b"version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 1\n")
    with pytest.raises(ToolsFailed, match=f"{name}. Run: git lfs pull"):
        ready()


def test_an_archive_that_changed_is_never_unpacked(internet: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    internet()
    tools.files()
    (tmp_path / f"lfs/E-{tools.E_VERSION}.tgz").write_bytes(source("another"))
    monkeypatch.setattr(tools.tarfile, "open", lambda *_: pytest.fail("it was opened"))
    with pytest.raises(ToolsFailed, match="checksum"):
        ready()


def test_a_jar_with_another_checksum_is_refused_and_not_kept(internet: Setup, tmp_path: Path):
    internet(jar=b"another jar")
    with pytest.raises(ToolsFailed, match="checksum"):
        ready()
    assert kept(tmp_path) == []


@pytest.mark.parametrize("newest", [b"<html>", b"[]", b"{}", release("../../outside")])
def test_an_unexpected_answer_about_cql_is_refused(newest: bytes, internet: Setup, tmp_path: Path):
    internet(newest=newest)
    with pytest.raises(ToolsFailed, match="newest version as expected"):
        ready()
    assert not (tmp_path / "lfs").exists()


def test_a_server_that_is_away_for_a_moment_is_asked_again(internet: Setup, monkeypatch: pytest.MonkeyPatch):
    web, failures = internet(), [ConnectionRefusedError("refused"), HTTPError(CQL, 503, "busy", Message(), None)]

    def urlopen(url: str, timeout: float) -> io.BytesIO:
        if failures:
            raise failures.pop()
        return web(url, timeout)

    monkeypatch.setattr(download.urllib.request, "urlopen", urlopen)
    assert ready().cql.read_bytes() == JAR


@pytest.mark.parametrize(
    ("error", "tries"),
    [(ConnectionRefusedError("refused"), 3), (HTTPError(CQL, 404, "gone", Message(), None), 1)],
)
def test_a_server_that_stays_away_is_an_error(
    error: OSError, tries: int, internet: Setup, monkeypatch: pytest.MonkeyPatch
):
    internet()
    asked: list[str] = []

    def urlopen(url: str, timeout: float) -> io.BytesIO:
        asked.append(url)
        raise error

    monkeypatch.setattr(download.urllib.request, "urlopen", urlopen)
    with pytest.raises(ToolsFailed, match="couldn't be downloaded"):
        ready()
    assert len(asked) == tries


def test_a_download_that_breaks_off_leaves_nothing(internet: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    class Broken(io.BytesIO):
        def read(self, size: int | None = -1, /) -> bytes:
            if self.tell():
                raise ConnectionResetError("gone")
            return super().read(1)

    web = internet()
    monkeypatch.setattr(
        download.urllib.request, "urlopen", lambda url, timeout: Broken(JAR) if url == CQL else web(url, timeout)
    )
    with pytest.raises(ToolsFailed, match="couldn't be downloaded: gone"):
        ready()
    assert kept(tmp_path) == []


def test_a_build_that_fails_says_why_and_leaves_nothing(internet: Setup, tmp_path: Path):
    internet(e=source("#!/bin/sh\necho no compiler here\nexit 1\n"))
    with pytest.raises(ToolsFailed, match="no compiler here"):
        ready()
    assert built(tmp_path) == []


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
