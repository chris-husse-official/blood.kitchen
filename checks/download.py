"""Downloads a tool in a fixed version, and makes sure that it's the right file."""

import hashlib
import os
import shutil
import tempfile
import urllib.request
from pathlib import Path


class DownloadFailed(Exception):
    """The file couldn't be downloaded, or isn't the right one."""


def fetch(url: str, path: Path, sha256: str) -> None:
    """Downloads the file when it isn't there yet. Its checksum is verified every time. Raises `DownloadFailed`."""
    if path.exists():
        _verify(path, sha256)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=f"{path.name}.", dir=path.parent)
    new = Path(name)
    try:
        with os.fdopen(handle, "wb") as file, urllib.request.urlopen(url, timeout=30) as response:
            shutil.copyfileobj(response, file)
        _verify(new, sha256)
        new.replace(path)
    except OSError as error:
        raise DownloadFailed(f"{url} couldn't be downloaded: {error}") from error
    finally:
        new.unlink(missing_ok=True)


def _verify(path: Path, sha256: str) -> None:
    with path.open("rb") as file:
        found = hashlib.file_digest(file, "sha256").hexdigest()
    if found != sha256:
        raise DownloadFailed(
            f"{path} has the checksum {found}, not {sha256}. Nothing was started. Delete it if it's there"
        )
