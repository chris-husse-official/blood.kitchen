"""The whole team on real models, from your wish to main."""

import subprocess
import sys

import pytest

from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.e2e.conftest import MODEL, Opens
from tests.support.detours import epics, folder
from tests.support.shop import PAGE

pytestmark = [pytest.mark.e2e, pytest.mark.lasts(40)]

HOURS = 60 * 60


@pytest.mark.rule("R2.1-3")
def test_a_small_epic_from_a_wish_to_main(opens: Opens):
    """Two stories. You say your wish and "yes", and nothing else."""
    models = {"default_provider": "claude", "transitions": "sonnet low"}
    with opens(PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD, CI_AGENT, **models) as there:
        there.you(
            "#product",
            "I'd like two small things, as one epic with a story for each. First, `python3 -m shop tea=450 cup=1200` "
            "says `Items 2` in the line before the total. Second, `python3 -m shop --discount 10 tea=1000` takes 10 "
            "percent off the total, rounds it down to whole cents and says `Total 900`. Only whole numbers from 0 to "
            f"100 are fine, everything else is refused with a message. {PAGE} has to describe both. That's all, so "
            "please write it down without asking me anything.",
        )
        there.until_handed_in(PRODUCT_MANAGER)
        [epic] = epics(there)
        there.you(f"#{epic}", "Yes, build it like that.")

        def is_over() -> bool:
            assert there.asked_you() == [], there.says
            return there.state(epic) == "done"

        there.until(is_over, seconds=4 * HOURS)
        stories = there.all("SELECT state FROM ticket WHERE level = 'story'")
        assert stories == [("done",)] * 2
        assert {tuple(row) for row in there.all("SELECT DISTINCT role, model || ' ' || effort FROM run")} >= {
            (role, MODEL) for role in (PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD)
        }
        project = folder(there)
        assert project.git("status", "--porcelain") == "" and "discount" in (project.path / PAGE).read_text().lower()

        def shop(*words: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-m", "shop", *words], cwd=project.path, capture_output=True, text=True
            )

        assert shop("tea=450", "cup=1200").stdout.splitlines()[-2:] == ["Items 2", "Total 1650"]
        assert shop("--discount", "10", "tea=1000").stdout.splitlines()[-1] == "Total 900"
        assert shop("--discount", "101", "tea=1000").returncode != 0
