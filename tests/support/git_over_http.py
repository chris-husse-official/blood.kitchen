"""Git repositories behind a web server that wants a token, as GitHub has them."""

import base64
import hashlib
import json
import os
import re
import subprocess
import threading
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


class GitOverHttp:
    def __init__(self, folder: Path, token: str):
        self.folder = folder
        self.token = token  # the only one that it takes
        self.given: list[str] = []  # the tokens that came, also wrong ones
        self.refuses_uploads_of: str | None = None  # a token that has ended once the first question was answered
        self.fails: int | None = None  # the number of its answer to everything. 0: it ends the connection without one
        self.says = ""  # the text of such an answer, which Git passes on
        self.uploads_fail: int | None = None  # the same, once the first question was answered
        self.files_fail: int | None = None  # the same, only for Git LFS
        self.stores_fail: int | None = None  # the same, only where the content of its files goes to and comes from
        self.asked: list[str] = []  # each verb and address
        self.url = ""
        self.stop: Callable[[], None] = lambda: None


def answer(
    folder: Path, verb: str, address: str, headers: Mapping[str, str], asked: bytes, outside: str | None = None
) -> tuple[int, dict[str, str], bytes]:
    """What Git's own program for web servers says about the repositories in this folder, and a server of Git LFS about
    its files. `outside`: the address as it was asked, when that is another one."""
    path, _, query = address.partition("?")
    if files := _FILES.fullmatch(path):
        url = f"http://{headers['Host']}{(outside or path).partition('?')[0].rpartition('/')[0]}"
        about = (verb, url, files[2], headers.get("Authorization", ""), asked)
        status, body = _files(folder / files[1].strip("/"), *about)
        return status, {"Content-Type": "application/vnd.git-lfs+json"}, body
    variables = {
        "GIT_PROJECT_ROOT": str(folder),
        "GIT_HTTP_EXPORT_ALL": "1",
        "GIT_PROTOCOL": headers.get("Git-Protocol", ""),
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "REQUEST_METHOD": verb,
        "CONTENT_TYPE": headers.get("Content-Type", ""),
        "CONTENT_LENGTH": str(len(asked)),
        "HTTP_CONTENT_ENCODING": headers.get("Content-Encoding", ""),
        "REMOTE_USER": "swarm",  # else nobody may push
        "PATH": os.environ["PATH"],
    }
    done = subprocess.run(["git", "http-backend"], env=variables, input=asked, capture_output=True, check=True)
    head, _, body = done.stdout.partition(b"\r\n\r\n")
    given = dict(line.split(": ", 1) for line in head.decode().split("\r\n"))
    return int(given.pop("Status", "200").split()[0]), given, body


_FILES = re.compile(r"(.*)/info/lfs/objects/(batch|[0-9a-f]{64})")


def file_of(repository: Path, oid: str) -> Path:
    """Where Git LFS keeps it, here and in every repository."""
    return repository / "lfs/objects" / oid[:2] / oid[2:4] / oid


def _files(repository: Path, verb: str, url: str, what: str, sign_in: str, asked: bytes) -> tuple[int, bytes]:
    """What a server of Git LFS says, which also keeps the files itself. `url`: its own address."""
    if what != "batch":
        file = file_of(repository, what)
        if verb == "GET":
            return 200, file.read_bytes()
        assert verb == "PUT" and hashlib.sha256(asked).hexdigest() == what
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(asked)
        return 200, b""
    given = json.loads(asked)
    objects: list[dict[str, Any]] = []
    for one in given["objects"]:
        there, answer = file_of(repository, one["oid"]).exists(), {"oid": one["oid"], "size": one["size"]}
        if given["operation"] == "download" and not there:
            answer["error"] = {"code": 404, "message": "Object does not exist"}
        elif given["operation"] == "download" or not there:
            to = {"href": f"{url}/{one['oid']}?signed=a-secret", "header": {"Authorization": sign_in}}
            answer |= {"authenticated": True, "actions": {given["operation"]: to}}
        objects.append(answer)
    return 200, json.dumps({"transfer": "basic", "objects": objects}).encode()


def password_in(headers: Mapping[str, str]) -> str:
    _, _, given = headers.get("Authorization", "").partition(" ")
    return base64.b64decode(given).decode().partition(":")[2]


@contextmanager
def git_over_http(folder: Path, token: str) -> Generator[GitOverHttp]:
    """Everything in the folder, which can be read and pushed to."""
    there = GitOverHttp(folder, token)

    class Handler(BaseHTTPRequestHandler):
        def do_any(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            asked = self.rfile.read(length)
            there.asked.append(f"{self.command} {self.path}")
            fails = there.uploads_fail if self.command == "POST" and there.uploads_fail else there.fails
            if "/info/lfs/" in self.path and there.files_fail is not None:
                fails = there.files_fail
            if "/info/lfs/objects/" in self.path and "/batch" not in self.path and there.stores_fail is not None:
                fails = there.stores_fail
            if fails is not None:
                self.close_connection = True
                if fails:
                    self.send_response(fails)
                    self.send_header("Content-Type", "application/json" if there.says.startswith("{") else "text/plain")
                    self.end_headers()
                    self.wfile.write(there.says.encode())
                return
            password = password_in(dict(self.headers))
            if password:
                there.given.append(password)
            if password != there.token:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="GitHub"')
                self.end_headers()
                return
            if self.command == "POST" and there.refuses_uploads_of == password:
                self.send_response(401)
                self.end_headers()
                return
            status, headers, body = answer(there.folder, self.command, self.path, dict(self.headers), asked)
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_PUT = do_any

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    there.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()

    def stop() -> None:
        server.shutdown()
        server.server_close()

    there.stop = stop
    try:
        yield there
    finally:
        stop()
