"""A stand-in for `ssh`: it runs what it's asked for on this machine, as a server would that lets you in."""

import base64
import json
import sys
from pathlib import Path

from tests.support.git_over_http import GitOverHttp

_SSH = """#!{python}
import json, os, sys
with open({log!r}, "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if {refuses!r}:
    sys.exit({refuses!r})
os.environ["PATH"] = {server!r} + os.pathsep + os.environ["PATH"]
os.execvp("sh", ["sh", "-c", sys.argv[-1]])
"""
_AUTHENTICATE = """#!{python}
import sys
assert sys.argv[1].endswith("/shop.git") and sys.argv[2] in ("upload", "download"), sys.argv
print({answer!r})
"""


class Ssh:
    def __init__(self, folder: Path):
        """`programs` has to be the first folder in the `PATH`."""
        self.programs = folder / "ssh"
        self._server = folder / "on-the-server"
        self._log = folder / "ssh-log"
        for there in (self.programs, self._server):
            there.mkdir()
        self.refuses("")

    def refuses(self, words: str) -> None:
        """What it says instead of letting you in."""
        about = {"log": str(self._log), "server": str(self._server), "refuses": words}
        self._write(self.programs / "ssh", _SSH.format(python=sys.executable, **about))

    def has_lfs(self, server: GitOverHttp) -> None:
        """Its program for Git LFS sends everybody to this one."""
        header = {"Authorization": "Basic " + base64.b64encode(f"x:{server.token}".encode()).decode()}
        answer = json.dumps({"href": f"{server.url}/shop.git/info/lfs", "header": header, "expires_in": 600})
        self._write(self._server / "git-lfs-authenticate", _AUTHENTICATE.format(python=sys.executable, answer=answer))

    @property
    def asked(self) -> list[list[str]]:
        """The words of each call."""
        return [json.loads(line) for line in self._log.read_text().splitlines()]

    @staticmethod
    def _write(file: Path, text: str) -> None:
        file.write_text(text)
        file.chmod(0o755)
