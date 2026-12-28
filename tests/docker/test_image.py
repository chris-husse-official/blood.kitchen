"""The image that all these tests share (image.py)."""

import os
import secrets
import time
from pathlib import Path

import pytest

from swarm_cafe.runner.docker import LABEL
from tests.docker.conftest import docker
from tests.docker.image import DAY, NAMESPACE, USED, remove_old, shared

pytestmark = pytest.mark.docker


def test_only_images_that_no_test_has_used_for_a_day_are_removed(tmp_path: Path):
    (tmp_path / "Dockerfile").write_text("FROM scratch\nCOPY Dockerfile /\n")
    old, recent = (f"swarm-cafe:{which}-{secrets.token_hex(4)}" for which in ("old", "recent"))
    try:
        for name, age in ((old, DAY + 60), (recent, DAY - 600)):
            docker("build", f"--tag={name}", f"--label={LABEL}={NAMESPACE}", str(tmp_path))
            (USED / name).touch()
            then = time.time() - age
            os.utime(USED / name, (then, then))
        remove_old()
        assert docker("image", "ls", "--quiet", old) == "" and not (USED / old).exists()
        assert docker("image", "ls", "--quiet", recent) and docker("image", "ls", "--quiet", shared())
    finally:
        docker("image", "rm", old, recent, ok=False)
        for name in (old, recent):
            (USED / name).unlink(missing_ok=True)
