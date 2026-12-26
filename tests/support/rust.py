"""A small Rust project, whose build output shows what was built again."""

from pathlib import Path
from typing import Any

from checks import stamp

FOLDER = stamp.ROOT / "tests" / "docker" / "rust-project"
FILES = (".gitignore", "Cargo.lock", "Cargo.toml", "justfile", "src/lib.rs")
TOOLS: dict[str, Any] = {
    "base": "rust:1.100.1-slim-trixie",
    "setup": ["apt-get update && apt-get install -y --no-install-recommends just && rm -rf /var/lib/apt/lists/*"],
    "caches": {"CARGO_HOME": "cargo"},
}


def files() -> dict[str, str]:
    return {name: (FOLDER / name).read_text() for name in FILES}


def compiled(log: Path) -> list[str]:
    """The packages that a run of check has built."""
    lines = [line.split() for line in log.read_text().splitlines()]
    return [words[1] for words in lines if words[:1] == ["Compiling"]]
