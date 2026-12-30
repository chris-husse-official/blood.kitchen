import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from swarm_cafe.inside import end
from swarm_cafe.runner import image
from swarm_cafe.settings import Tools

RUST = Tools("rust:1-slim", ("apt-get install -y just", 'echo "a \\"b\\""\necho $HOME'), {})


@pytest.mark.rule("R8.4-1")
def test_the_tools_of_the_settings_are_in_the_image():
    text = image.dockerfile(RUST)
    setup = [f"RUN {json.dumps(['/bin/sh', '-ec', line])}\n" for line in RUST.setup]
    places = [text.index(part) for part in ("FROM rust:1-slim\n", "USER root\n", *setup, "RUN apt-get update")]
    assert places == sorted(places)
    assert text.rindex("\nFROM ") < text.index("FROM rust:1-slim")  # the image is made of this stage, the last one


def test_the_versions_are_pinned():
    text = image.dockerfile(RUST)
    for part in ("node:24.24.0-slim", "acpx@0.27.4", "claude-agent-acp@0.119.2", "claude-code@2.1.358"):
        assert part in text


def test_the_command_of_agents_is_on_the_path(tmp_path: Path):
    """The line of the Dockerfile is run here, in a folder that stands for /opt/swarm/bin."""
    (line,) = [line for line in image.dockerfile(RUST).splitlines() if "bin/swarm" in line and "printf" in line]
    command = line.strip().removeprefix("&& ").removesuffix("\\").replace("/opt/swarm/bin", str(tmp_path))
    subprocess.run(["sh", "-c", command], check=True)
    assert (tmp_path / "swarm").read_text() == '#!/bin/sh\nexec /usr/bin/python3 /opt/swarm/inside/swarm.py "$@"\n'
    assert (image.SOURCE / "swarm.py").is_file()


def test_the_name_changes_with_what_is_in_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    name = image.name("default", "shop", RUST)
    assert name == image.name("default", "shop", RUST)
    others = [
        image.name("other", "shop", RUST),
        image.name("default", "web", RUST),
        image.name("default", None, RUST),
        image.name("default", "shop", Tools("rust:2-slim", RUST.setup, {})),
        image.name("default", "shop", Tools(RUST.base, RUST.setup[:1], {})),
    ]
    shutil.copytree(image.SOURCE, tmp_path / "inside")
    monkeypatch.setattr(image, "SOURCE", tmp_path / "inside")
    assert image.name("default", "shop", RUST) == name
    (tmp_path / "inside" / "gate.py").write_text("print('another')")
    assert len({name, *others, image.name("default", "shop", RUST)}) == 7
    # package folders are mounted, so they aren't part of it
    with_folder = Tools(RUST.base, RUST.setup, {"CARGO_HOME": "cargo"})
    assert image.name("other", "shop", with_folder) == image.name("other", "shop", RUST)


@pytest.mark.parametrize("namespace", ["default", "-a", "_.b", "A" * 250])
def test_every_namespace_can_have_an_image(namespace: str):
    assert re.fullmatch(r"swarm-cafe:\w[\w.-]{0,127}", image.name(namespace, "shop", RUST), re.ASCII)


def test_the_end_of_all_processes_is_refused_outside_of_a_container(monkeypatch: pytest.MonkeyPatch):
    """It would end everything that you have running."""

    def kill(process: int, _: int) -> None:
        raise AssertionError(f"{process} would have been killed")

    monkeypatch.setattr(end.os, "kill", kill)
    with pytest.raises(SystemExit, match="only in a container"):
        end.main([])


def test_a_socket_is_in_the_folder_of_its_container():
    assert image.SOCKET == f"{image.LIVES}/socket" == "/run/swarm/socket"
