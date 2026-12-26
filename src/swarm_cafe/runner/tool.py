"""The swarm's end of the command-line tool: a Unix socket for each run.

Whoever connects is the agent of that run, since the socket is only in its container. So no request says who it's from.
"""

import json
import os
import socket
import threading
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

LIMIT = 8 << 20  # bytes of a request
AT_ONCE = 20  # requests of one run


@dataclass(frozen=True)
class Request:
    verb: str
    arguments: Mapping[str, Any]


@dataclass(frozen=True)
class Reply:
    ok: bool
    text: str
    ends: bool = False  # the run is over


class Tool:
    def __init__(self, path: Path, handle: Callable[[Request], Reply]):
        """`handle` is called in a thread for each request."""
        self._handle = handle
        self._closed = False
        self._free = threading.BoundedSemaphore(AT_ONCE)
        self._lock = threading.Lock()
        self._open: dict[socket.socket, threading.Thread] = {}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        self._listener = socket.socket(socket.AF_UNIX)
        folder = os.open(path.parent, os.O_DIRECTORY)
        try:
            self._listener.bind(f"/proc/self/fd/{folder}/{path.name}")  # a socket's own path can only be short
            self._listener.listen()
        except BaseException:
            self._listener.close()
            raise
        finally:
            os.close(folder)
        self._accepting = threading.Thread(target=self._accept, daemon=True)
        self._accepting.start()

    def close(self) -> None:
        """Returns when nothing is being handled any more."""
        with self._lock:
            self._closed = True
            there = dict(self._open)
        _shut(self._listener)
        for connection, thread in there.items():
            _shut(connection)
            thread.join()
        self._accepting.join()
        self._listener.close()

    def _accept(self) -> None:
        while True:
            self._free.acquire()
            try:
                connection, _ = self._listener.accept()
            except OSError:
                return
            with self._lock:
                if self._closed:
                    connection.close()
                    return
                thread = threading.Thread(target=self._answer, args=(connection,), daemon=True)
                self._open[connection] = thread
                thread.start()

    def _answer(self, connection: socket.socket) -> None:
        try:
            with connection.makefile("rb") as given:
                line = given.readline(LIMIT + 1)
            if line:
                reply = json.dumps(asdict(self._reply(line)), ensure_ascii=False) + "\n"
                connection.sendall(reply.encode("utf-8", "replace"))
        except OSError:
            pass  # it doesn't wait for the answer any more
        finally:
            with self._lock:
                del self._open[connection]
            connection.close()
            self._free.release()

    def _reply(self, line: bytes) -> Reply:
        if len(line) > LIMIT:
            return Reply(False, f"That's too long, {LIMIT >> 20} MB are allowed")
        try:
            given = json.loads(line)
        except ValueError, RecursionError:
            given = None
        said = cast(dict[str, Any], given) if isinstance(given, dict) else {}
        verb, arguments = said.get("verb"), said.get("arguments")
        if not isinstance(verb, str) or not isinstance(arguments, dict):
            return Reply(False, "That isn't a request. Use the command `swarm`")
        try:
            return self._handle(Request(verb, cast(dict[str, Any], arguments)))
        except Exception as error:  # a request can't stop the swarm
            return Reply(False, f"The swarm couldn't do that: {error}")


def _shut(connection: socket.socket) -> None:
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass  # the other end was faster
