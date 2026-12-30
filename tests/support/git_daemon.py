"""A server with the repositories of the tests, only on this machine. A project is a remote, so nothing works without.

It's Git's own `git daemon`, one for each connection, which ends with it. The server itself is a thread, so it ends with
the tests.
"""

import os
import socket
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from socketserver import BaseRequestHandler, ThreadingTCPServer
from threading import Thread
from time import sleep
from urllib.parse import quote


class GitDaemon(ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 100

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.gone: set[str] = set()  # repositories whose connections end without a word, as if the machine was off
        self.held: dict[str, int] = {}  # those that hold every answer back, after so many
        self.waiting: set[str] = set()  # those of them that somebody has asked
        self.asked: list[str] = []  # each repository that somebody asked for
        Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()

    def address(self, repository: Path) -> str:
        """Everybody may read there. Pushing needs `serve`."""
        return f"git://127.0.0.1:{self.server_address[1]}{quote(str(repository))}"


class _Handler(BaseRequestHandler):
    def handle(self) -> None:
        conn: socket.socket = self.request
        server = self.server
        assert isinstance(server, GitDaemon)
        # what it wants is in the first packet: `<length>git-upload-pack /its/path\0host=…`
        while (first := conn.recv(4096, socket.MSG_PEEK)) and b"\0" not in first:
            sleep(0.001)  # Git sends the length on its own
        there = first.partition(b"\0")[0].decode(errors="replace").partition(" ")[2]
        server.asked.append(there)
        if there in server.gone:
            return
        if (answers := server.held.get(there)) == 0:
            server.waiting.add(there)
            while there in server.held:
                sleep(0.005)
        elif answers is not None:
            server.held[there] = answers - 1
        variables = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        variables |= {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        command, talk = ["git", "daemon", "--inetd", "--informative-errors", "--export-all"], conn.fileno()
        subprocess.run(command, stdin=talk, stdout=talk, stderr=subprocess.DEVNULL, env=variables, check=False)


@cache
def daemon() -> GitDaemon:
    """The one of this process."""
    return GitDaemon()


def serve(repository: Path, *, pushing: bool = True) -> str:
    """Its address. `repository`: a bare one, or the `.git` of another one. Again, it only changes who may push.

    When the branch that is pushed to is checked out there, its files follow, unless something is changed in them."""
    settings = {"daemon.receivepack": str(pushing).lower(), "receive.denyCurrentBranch": "updateInstead"}
    for name, value in settings.items():
        subprocess.run(["git", f"--git-dir={repository}", "config", name, value], check=True)
    return daemon().address(repository)


@contextmanager
def holding(repository: Path, after: int = 0) -> Generator[None]:
    """It lets nobody know anything inside, once it has given so many answers. Whoever asks waits."""
    held = daemon().held
    held[str(repository)] = after
    try:
        yield
    finally:
        del held[str(repository)]
        daemon().waiting.discard(str(repository))


def is_waiting(repository: Path) -> bool:
    """Whether somebody waits for an answer that is held back."""
    return str(repository) in daemon().waiting
