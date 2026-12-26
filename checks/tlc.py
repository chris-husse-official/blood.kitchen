"""Runs TLC, the model checker for TLA+, in a fixed version."""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = "https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar"
SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
JAR = ROOT / ".cache/checks/tla2tools-1.7.4.jar"
WORK = ROOT / ".cache/checks/tlc"

PASSED, DEADLOCK, SAFETY, LIVENESS = 0, 11, 12, 13  # TLC's exit codes for a search that ran; all others are errors

_NAMED = re.compile(r"Error: (?:Invariant|Action property|Property) (\S+) is violated")
_STATES = re.compile(r"^[\d,]+ states generated, ([\d,]+) distinct states found", re.MULTILINE)
_VARIABLE = re.compile(r"(?:/\\ )?(\w+) = (.*)")
_COMMENT = re.compile(r"\\\*[^\n]*|\(\*.*?\*\)", re.DOTALL)
_KEYWORDS = set(
    "SPECIFICATION INIT NEXT INVARIANT INVARIANTS PROPERTY PROPERTIES CONSTANT CONSTANTS CONSTRAINT CONSTRAINTS "
    "ACTION_CONSTRAINT ACTION_CONSTRAINTS SYMMETRY VIEW ALIAS POSTCONDITION CHECK_DEADLOCK".split()
)


class TlcError(Exception):
    """TLC couldn't be started, or couldn't carry the search out."""


@dataclass(frozen=True)
class TlcResult:
    ok: bool
    violated: str | None  # the name of the invariant or property
    deadlock: bool
    states: int  # distinct ones
    trace: list[dict[str, str]]  # the states that lead to the violation, each value as TLC writes it
    output: str


def run(
    module: Path,
    cfg: str,
    *,
    workers: int = 4,
    dump: Path | None = None,
    extra: Mapping[str, str] = {},
    on_line: Callable[[str], None] = print,
) -> TlcResult:
    """Searches `module` with the configuration `cfg`. Every line of TLC goes to `on_line` as it comes.

    What TLC read stays in a folder of its own under `WORK` when the search finds something or fails.
    """
    java = shutil.which("java")
    if java is None:
        raise TlcError("TLC needs Java, and there is none on this machine")
    jar = verified_jar()
    WORK.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f"{module.stem}-", dir=WORK))
    shutil.copy(module, folder / module.name)
    for name, text in extra.items():
        (folder / name).write_text(text)
    config = folder / f"{module.stem}.cfg"
    config.write_text(cfg)
    # TLC unpacks its standard modules into the temporary folder: with one for all, runs side by side disturb each other
    command = [java, "-XX:+UseParallelGC", "-Xmx4g", f"-Djava.io.tmpdir={folder}", "-cp", str(jar), "tlc2.TLC"]
    command += ["-workers", str(workers), "-metadir", str(folder / "states"), "-config", str(config)]
    if dump is not None:
        dump = dump.absolute()
        dump.parent.mkdir(parents=True, exist_ok=True)
        command += ["-dump", "dot,actionlabels", str(dump)]
    try:
        code, output = _start([*command, module.name], folder, on_line)
    finally:
        shutil.rmtree(folder / "states", ignore_errors=True)  # gigabytes after a large search that was stopped
    if code not in (PASSED, DEADLOCK, SAFETY, LIVENESS):
        raise TlcError(f"TLC failed with exit code {code}:\n{output}")
    if code == PASSED:
        shutil.rmtree(folder)
    named = _NAMED.search(output)
    violated = named[1] if named else None
    if code == LIVENESS and violated is None:
        properties = _properties(cfg)
        violated = properties[0] if len(properties) == 1 else None
    states = _STATES.search(output)
    return TlcResult(
        ok=code == PASSED,
        violated=violated,
        deadlock=code == DEADLOCK,
        states=int(states[1].replace(",", "")) if states else 0,
        trace=_trace(output),
        output=output,
    )


def verified_jar() -> Path:
    """TLC's jar, downloaded when it isn't there yet. Its checksum is verified every time."""
    if JAR.exists():
        _verify(JAR)
        return JAR
    JAR.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=f"{JAR.name}.", dir=JAR.parent)
    new = Path(name)
    try:
        with os.fdopen(handle, "wb") as file, urllib.request.urlopen(URL, timeout=30) as response:
            shutil.copyfileobj(response, file)
        _verify(new)
        new.replace(JAR)
    except OSError as error:
        raise TlcError(f"TLC couldn't be downloaded from {URL}: {error}") from error
    finally:
        new.unlink(missing_ok=True)
    return JAR


def _verify(jar: Path) -> None:
    found = hashlib.sha256(jar.read_bytes()).hexdigest()
    if found != SHA256:
        raise TlcError(f"{jar} has the checksum {found}, not {SHA256}. Nothing was started.")


def _start(command: list[str], folder: Path, on_line: Callable[[str], None]) -> tuple[int, str]:
    lines: list[str] = []
    with subprocess.Popen(
        command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace"
    ) as process:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                lines.append(line.rstrip("\n"))
                on_line(lines[-1])
        except BaseException:
            process.kill()
            raise
    return process.returncode, "\n".join(lines)


def _properties(cfg: str) -> list[str]:
    names: list[str] = []
    section = ""
    for word in _COMMENT.sub(" ", cfg).split():
        if word in _KEYWORDS:
            section = word
        elif section in ("PROPERTY", "PROPERTIES"):
            names.append(word)
    return names


def _trace(output: str) -> list[dict[str, str]]:
    """The states TLC lists after an error. A value can go over several lines."""
    trace: list[dict[str, str]] = []
    state: dict[str, str] | None = None
    name = ""
    for line in output.splitlines():
        if re.match(r"State \d+: <", line) or line.endswith("by the initial state:"):
            state = {}
            trace.append(state)
        elif not line.strip():
            state = None
        elif state is not None:
            variable = _VARIABLE.fullmatch(line)
            if variable:
                name = variable[1]
                state[name] = variable[2]
            elif name in state:
                state[name] += "\n" + line
    return trace
