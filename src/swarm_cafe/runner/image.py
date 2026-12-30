"""The image of a project: the project's tools from the settings, and what the swarm needs beside them.

What is the swarm's own is in /opt/swarm. Its Node isn't on the PATH, so that a project never gets it by mistake.
"""

import hashlib
import json
import shutil
from pathlib import Path

from swarm_cafe.settings import Tools

NODE = "24.24.0"
ACPX = "0.27.4"
ADAPTER = "0.119.2"
CLAUDE = "2.1.358"

SOURCE = Path(__file__).parent.parent / "inside"
INSIDE = "/opt/swarm/inside"
PYTHON = "/usr/bin/python3"  # the distribution's, whatever the project has on its PATH
HOME = "/home/agent"
LIVES = "/run/swarm"  # a container's own folder, which the swarm reads and writes too
SOCKET = f"{LIVES}/socket"  # of an agent's run

# A stage of its own, so that other tools of the project don't install all this again
_OWN = f"""\
FROM node:{NODE}-slim AS swarm
WORKDIR /opt/swarm
RUN mkdir -p bin node/bin && cp /usr/local/bin/node node/bin/node
# The adapter would bring a second Claude along, which is optional
RUN npm install --omit=optional --no-audit --no-fund acpx@{ACPX} @agentclientprotocol/claude-agent-acp@{ADAPTER}
RUN npm install --prefix /tmp/claude --no-audit --no-fund @anthropic-ai/claude-code@{CLAUDE} \\
 && cp -L /tmp/claude/node_modules/@anthropic-ai/claude-code/bin/claude.exe bin/claude && bin/claude --version
RUN printf '#!/bin/sh\\nexec /opt/swarm/node/bin/node /opt/swarm/node_modules/acpx/dist/cli.js "$@"\\n' > bin/acpx \\
 && chmod 755 bin/acpx && bin/acpx --version
"""

_BESIDE = f"""\
RUN apt-get update \\
 && apt-get install -y --no-install-recommends python3 git ca-certificates && rm -rf /var/lib/apt/lists/*
RUN mkdir -p {HOME} && chmod 1777 {HOME}
COPY --from=swarm /opt/swarm /opt/swarm
ENV PATH=$PATH:/opt/swarm/bin CLAUDE_CODE_EXECUTABLE=/opt/swarm/bin/claude
# Claude stops a command after 2 minutes. `swarm check` can take longer, and also has to wait for its slot
ENV BASH_DEFAULT_TIMEOUT_MS=7200000 BASH_MAX_TIMEOUT_MS=7200000
WORKDIR /
ENTRYPOINT []
COPY inside {INSIDE}
RUN chmod -R a+rX {INSIDE} \\
 && printf '#!/bin/sh\\nexec {PYTHON} {INSIDE}/swarm.py "$@"\\n' > /opt/swarm/bin/swarm \\
 && chmod 755 /opt/swarm/bin/swarm
"""


def dockerfile(tools: Tools) -> str:
    # As JSON, a line can have any character in it, also a line break
    setup = [f"RUN {json.dumps(['/bin/sh', '-ec', line])}\n" for line in tools.setup]
    return "".join([_OWN, f"FROM {tools.base}\nUSER root\n", *setup, _BESIDE])


def name(namespace: str, project: str | None, tools: Tools) -> str:
    """Another one whenever something in the image changes. `project`: None for one that belongs to none."""
    content = hashlib.sha256(json.dumps([namespace, project, dockerfile(tools)]).encode())
    for file in _files():
        content.update(json.dumps([file.name, file.read_text()]).encode())
    # The hash comes first, since a namespace can begin with a character that a tag can't, and both can be too long
    whose = namespace if project is None else f"{namespace}-{project}"
    return f"swarm-cafe:{content.hexdigest()[:16]}-{whose[:100]}"


def write(folder: Path, tools: Tools) -> None:
    """What Docker needs to build it."""
    (folder / "Dockerfile").write_text(dockerfile(tools))
    (folder / "inside").mkdir()
    for file in _files():
        shutil.copy(file, folder / "inside")


def _files() -> list[Path]:
    return sorted(file for file in SOURCE.iterdir() if file.is_file())
