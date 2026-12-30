"""In front of the server of the tests: a remote whose answers come slowly, or stop in the middle."""

import socket
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager, suppress

from tests.support.git_daemon import daemon

_PART = 16_384  # bytes at once


@contextmanager
def slowly(address: str, pause: float, stops_after: int | None = None) -> Generator[str]:
    """The address with which it's reached so. `pause`: seconds before each part. `stops_after`: so many bytes of an
    answer, nothing more comes, and the connection stays."""
    host, port = "127.0.0.1", daemon().server_address[1]
    over = threading.Event()

    def pass_on(source: socket.socket, to: socket.socket, slow: bool) -> None:
        sent = 0
        with suppress(OSError):
            while part := source.recv(_PART):
                if slow:
                    time.sleep(pause)
                    if stops_after is not None and sent >= stops_after:
                        over.wait()
                        return
                to.sendall(part)
                sent += len(part)
        with suppress(OSError):
            to.shutdown(socket.SHUT_WR)

    def serve(server: socket.socket) -> None:
        with suppress(OSError):
            while True:
                asks, _ = server.accept()
                there = socket.create_connection((host, port))
                for given in ((asks, there, False), (there, asks, True)):
                    threading.Thread(target=pass_on, args=given, daemon=True).start()

    with socket.create_server((host, 0)) as server:
        threading.Thread(target=serve, args=(server,), daemon=True).start()
        try:
            yield address.replace(f":{port}/", f":{server.getsockname()[1]}/", 1)
        finally:
            over.set()
            server.shutdown(socket.SHUT_RDWR)
