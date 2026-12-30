"""The commands of `swarmcafe` with real containers, one after another as somebody uses them."""

import signal
from pathlib import Path

import pytest

from swarm_cafe.runner.docker import LABEL
from tests.docker.conftest import containers_of, docker, own_namespace
from tests.docker.image import TOOLS
from tests.repo.conftest import Project
from tests.support.commands import RealCommands, ctrl_c, read_until
from tests.support.gates import until
from tests.support.swarms import CHECK, HAND_IN, SwarmUnderTest, own_gates

pytestmark = pytest.mark.docker


def test_the_commands_from_start_to_end(tmp_path: Path, project: Project):
    tools = {"setup": list(TOOLS.setup), "caches": {"SCRIPTED": "scripted"}}
    project.save({"check.sh": CHECK, **own_gates(tools=tools)}, "a check")
    with own_namespace() as (containers, name):
        swarmcafe = RealCommands(tmp_path / "home")
        option = ("--namespace", name)
        home = swarmcafe.project(name)
        swarmcafe.configure(project.address, name, tools=tools)

        said = swarmcafe("check", *option)
        assert said.code == 0 and f"swarmcafe login scripted --namespace {name}" in said.out
        said = swarmcafe("login", "scripted", *option, stdin="wrong\n")
        assert said.code == 1 and "Authentication required" in said.err and home.sign_in("scripted") is None
        said = swarmcafe("login", "scripted", *option, stdin="right\n")
        assert (said.code, said.err) == (0, "") and home.sign_in("scripted") == "right"
        said = swarmcafe("check", *option)
        ready = [line.split(": ready")[0] for line in said.out.splitlines() if ": ready" in line]
        abouts = ["settings", "Docker", "project", "employees", "whole suite", "sign-in for scripted", "tools"]
        assert said.code == 0 and ready == abouts

        there = SwarmUnderTest(swarmcafe.root, containers, [], namespace=name)
        there.open()
        (task,) = there.tasks(there.epic(f"echo half > half\ntouch begun; sleep 300\nnext run\nrm begun\n{HAND_IN}"))
        there.close()
        with swarmcafe.serving(name) as first:
            read_until(first, "is running")
            until(lambda: list(home.worktrees.glob("*/*/begun")), 120)
            assert containers_of(name) == [f"swarm-cafe-{name}.shop.coder-1"]
            first.send_signal(signal.SIGINT)
            assert first.wait(60) == 0
        assert containers_of(name) == []
        said = swarmcafe("serve", *option, when={f"task {task}: handed in": ctrl_c})
        assert (said.code, said.err) == (0, "") and containers_of(name) == []
        there.open()
        assert there.ends(task) == ["interrupted", "handed_in"]
        assert "half" in there.files(there.commit_of(task))
        there.close()

        said = swarmcafe("remove", *option)
        assert said.code == 0 and "images: swarm-cafe:" in said.out and not home.of.folder.exists()
        label = f"--filter=label={LABEL}={name}"
        for listing in (("ps", "--all"), ("network", "ls"), ("image", "ls"), ("volume", "ls")):
            assert docker(*listing, "--quiet", label) == ""
