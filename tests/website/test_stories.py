"""Every component has a story, since only what has a story has a picture."""

import re
from pathlib import Path

from website.npm import WEB

COMPONENT = re.compile(r"^export (?:default )?(?:function|const|class) ([A-Z]\w*[a-z]\w*)", re.MULTILINE)


def without_a_story(source: Path) -> list[str]:
    """The components that no story in the file beside them shows."""
    missing: list[str] = []
    for file in sorted(source.rglob("*.tsx")):
        if file.name.endswith((".stories.tsx", ".test.tsx")):
            continue
        beside = file.with_suffix(".stories.tsx")
        stories = beside.read_text() if beside.exists() else ""
        missing += [
            f"{file.relative_to(source)}: {name}"
            for name in COMPONENT.findall(file.read_text())
            if not re.search(rf"\b{name}\b", stories)
        ]
    return missing


def test_every_component_has_a_story_beside_it():
    assert [file for file in (WEB / "src").rglob("*.stories.tsx")]
    assert without_a_story(WEB / "src") == []


def test_a_component_without_a_story_is_found(tmp_path: Path):
    (tmp_path / "Shown.tsx").write_text("export function Shown() {}\nexport function Other() {}\n")
    (tmp_path / "Shown.stories.tsx").write_text("import { Shown } from './Shown'\n")
    (tmp_path / "Hidden.tsx").write_text("export const Hidden = () => null\n")
    (tmp_path / "useIt.tsx").write_text("export const useIt = () => null\n")
    assert without_a_story(tmp_path) == ["Hidden.tsx: Hidden", "Shown.tsx: Other"]
