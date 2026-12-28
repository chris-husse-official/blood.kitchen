"""Downloads a tool, and makes sure that it's the right file."""

import hashlib
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

WAITS = (2, 10)  # seconds before each further try, because a server can be away for a moment


class DownloadFailed(Exception):
    """The file couldn't be downloaded, or isn't the right one."""


def fetch(url: str, path: Path, sha256: str) -> None:
    """Downloads the file when it isn't there yet. Its checksum is verified every time. Raises `DownloadFailed`."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        _retried(url, lambda: _download(url, path, sha256))
    else:
        _verify(path, sha256)


def page(url: str) -> str:
    """The text at this address. Raises `DownloadFailed`."""

    def read() -> str:
        with urllib.request.urlopen(url, timeout=30) as response:
            return response.read().decode(errors="replace")

    return _retried(url, read)


def _download(url: str, path: Path, sha256: str) -> None:
    handle, name = tempfile.mkstemp(prefix=f"{path.name}.", dir=path.parent)
    new = Path(name)
    try:
        with os.fdopen(handle, "wb") as file, urllib.request.urlopen(url, timeout=30) as response:
            shutil.copyfileobj(response, file)
        _verify(new, sha256)
        new.chmod(0o644)  # a temporary file is only for its owner
        new.replace(path)
    finally:
        new.unlink(missing_ok=True)


def _retried[T](url: str, does: Callable[[], T]) -> T:
    for wait in (*WAITS, None):
        try:
            return does()
        except OSError as error:
            refused = isinstance(error, urllib.error.HTTPError) and error.code < 500  # it would say the same again
            if wait is None or refused:
                raise DownloadFailed(f"{url} couldn't be downloaded: {error}") from error
            time.sleep(wait)
    raise AssertionError("the last try returns or raises")


def _verify(path: Path, sha256: str) -> None:
    with path.open("rb") as file:
        found = hashlib.file_digest(file, "sha256").hexdigest()
    if found != sha256:
        raise DownloadFailed(
            f"{path} has the checksum {found}, not {sha256}. Nothing was started. Delete it if it's there"
        )
