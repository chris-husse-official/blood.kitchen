"""A whole review: the commands that the session runs, and an owner who clicks in the pinned browser."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from checks import stamp
from reviews.approvals import open_screens
from tests.reviews.conftest import Repository
from website import browser, npm, pictures

# opens the page, and does what the owner does there
OWNER = """
const { chromium } = require('@playwright/test')
const [url, executablePath] = process.argv.slice(1)
const owner = async page => { %s }
void (async () => {
  const browser = await chromium.launch({ executablePath, args: ['--disable-gpu'] })
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } })
    page.setDefaultTimeout(20_000)
    const problems = []
    page.on('pageerror', error => problems.push(error.message))
    page.on('response', response => {
      if (response.status() >= 400) problems.push(`${response.status()} ${response.url()}`)
    })
    await page.goto(url)
    await page.getByRole('navigation', { name: 'Screens' }).waitFor()
    const seen = await owner(page)
    if (problems.length) throw new Error(problems.join('\\n'))
    process.stdout.write(JSON.stringify(seen ?? null))
  } finally {
    await browser.close()
  }
})().catch(error => { console.error(error); process.exitCode = 1 })
"""
# what the page shows of the opened screen, once its pictures are there
SEEN = """
const pictures = page.locator('.pictures img')
await page.waitForFunction(() => [...document.querySelectorAll('.pictures img')].every(image => image.naturalWidth > 0))
const seen = {
  round: await page.locator('.round').innerText(),
  screens: await page.locator('.screens button:not(.closed)').allInnerTexts(),
  title: await page.locator('.pane-head .title').innerText(),
  reason: await page.locator('.reason p').first().innerText(),
  pictures: await pictures.evaluateAll(images => images.map(image => image.src.split('/').pop())),
}
"""
DONE = """
await page.getByRole('button', { name: 'Done', exact: true }).click()
await page.getByText('Done. You can close this page.').waitFor()
"""


class Session:
    """The branch changes button--main and sidebar--empty, and leaves button--plain as it is."""

    def __init__(self, repository: Repository, verdicts: Path):
        self.repository, self.root, self.verdicts = repository, repository.root, verdicts

    def create(self) -> None:
        self.repository.git("switch", "--quiet", "main")
        self.draw("button--main", "button--main")
        self.draw("button--plain", "button--plain")
        self.draw("sidebar--empty", "grouped-list--sections")
        self.repository.commit("real pictures")
        self.repository.git("push", "--quiet", "origin", "main")
        self.repository.git("switch", "--quiet", "--force-create", "feature/look")
        self.draw("button--main", "button--main-disabled")
        self.draw("sidebar--empty", "grouped-list--one-opened")
        self.repository.commit("another look")
        (self.root / ".cache/website").mkdir(parents=True)
        (self.root / ".cache/website/storybook").symlink_to(npm.storybook())

    def draw(self, story: str, like: str) -> None:
        shutil.copyfile(pictures.PICTURES / f"{like}.png", self.repository.picture(story))

    def name(self, story: str) -> str:
        return self.repository.pair(story).after or ""

    def run(self, *command: str) -> dict[str, Any]:
        done = subprocess.run(
            [sys.executable, "-m", "reviews", *command, "--root", str(self.root)],
            cwd=stamp.ROOT,
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    def judge(self, **reasons: str) -> dict[str, Any]:
        """A round with the verdicts of an agent, which are in a file. Returns what `prepare` said."""
        prepared = self.run("prepare")
        assert {pair["story"] for pair in prepared["to_judge"]} == {story.replace("__", "--") for story in reasons}
        entries = [
            pair | {"bucket": "expected", "reason": reasons[pair["story"].replace("--", "__")], "group": None}
            for pair in prepared["to_judge"]
        ]
        self.verdicts.write_text(json.dumps(entries))
        self.run("verdicts", str(self.verdicts))
        return prepared

    def owner(self, does: str) -> Any:
        """Starts the server and opens the link. Afterwards the owner is done."""
        pinned = browser.ready()
        done = subprocess.run(
            ["node", "-e", OWNER % (does + DONE + "return seen"), self.run("serve")["url"], str(pinned.chromium)],
            cwd=npm.WEB,
            env={**os.environ, "FONTCONFIG_FILE": str(pinned.fonts)},
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert done.returncode == 0, done.stderr
        assert self.run("status")["state"] == "done"
        return json.loads(done.stdout)


@pytest.fixture
def session(repository: Repository, tmp_path: Path) -> Session:
    npm.page()
    session = Session(repository, tmp_path / "verdicts.json")
    session.create()
    return session


@pytest.mark.slow
def test_a_comment_a_fix_and_an_approval(session: Session):
    on_main = {pair.story: pair.before for pair in map(session.repository.pair, ("button--main", "sidebar--empty"))}
    commented_on = session.name("button--main")
    session.judge(button__main="The button is paler", sidebar__empty="Another entry is open")
    seen = session.owner(
        SEEN
        + """
        await page.getByRole('button', { name: 'What differs' }).click()
        await page.getByRole('img', { name: 'What differs' }).waitFor()
        await page.getByPlaceholder('Comment…').fill('Too pale, I can hardly read it')
        await page.getByRole('button', { name: 'Comment', exact: true }).click()
        await page.getByText('Another entry is open').waitFor()
        await page.getByRole('button', { name: 'Approve', exact: true }).click()
        """
    )
    assert "Round 1" in seen["round"]
    assert len(seen["screens"]) == 2
    assert seen["reason"] == "The button is paler"
    assert seen["pictures"] == [f"{on_main['button--main']}.png", f"{commented_on}.png"]
    findings = session.run("finish")["findings"]
    assert findings == [{"stories": ["button--main"], "comment": "Too pale, I can hardly read it"}]
    assert open_screens(session.root) == ["button--main"]

    session.draw("button--main", "button--plain-disabled")
    session.repository.commit("the button can be read")
    session.judge(button__main="The button can be read again")
    seen = session.owner(
        SEEN
        + """
        await page.getByText('Too pale, I can hardly read it').waitFor()
        await page.getByRole('button', { name: 'Since your comment' }).click()
        await page.getByRole('img', { name: 'What differs' }).waitFor()
        seen.since = await page.getByRole('img', { name: 'When you commented' }).getAttribute('src')
        await page.getByRole('button', { name: 'Approve', exact: true }).click()
        """
    )
    assert "Round 2" in seen["round"]
    assert len(seen["screens"]) == 1
    assert seen["reason"] == "The button can be read again"
    assert seen["pictures"] == [f"{on_main['button--main']}.png", f"{session.name('button--main')}.png"]
    assert seen["since"] == f"/pictures/{commented_on}.png"
    assert session.run("finish")["findings"] == []
    assert open_screens(session.root) == []


@pytest.mark.slow
def test_a_comment_that_changes_nothing_is_among_the_closed_ones(session: Session):
    session.judge(button__main="The button is paler", sidebar__empty="Another entry is open")
    session.owner(
        SEEN
        + """
        const comments = { 'The button is paler': 'Too pale', 'Another entry is open': 'Why this one?' }
        for (const [reason, comment] of Object.entries(comments)) {
          await page.getByText(reason).waitFor()
          await page.getByPlaceholder('Comment…').fill(comment)
          await page.getByRole('button', { name: 'Comment', exact: true }).click()
        }
        """
    )
    assert [finding["comment"] for finding in session.run("finish")["findings"]] == ["Too pale", "Why this one?"]
    session.draw("button--main", "button--plain-disabled")
    session.run("close", "sidebar--empty", "--outcome", "It's the one you opened last")
    session.repository.commit("a fix and an answer")

    closed = {"stories": ["sidebar--empty"], "comment": "Why this one?", "outcome": "It's the one you opened last"}
    assert session.judge(button__main="The button can be read again")["closed"] == [closed]
    seen = session.owner(
        SEEN
        + """
        await page.getByRole('button', { name: 'Closed comments · 1' }).click()
        seen.closed = await page.locator('.closed-comments article .written').allInnerTexts()
        await page.locator('.screens button:not(.closed)').click()
        await page.getByRole('button', { name: 'Approve', exact: true }).click()
        """
    )
    assert len(seen["screens"]) == 1
    assert seen["closed"] == ["Why this one?", "It's the one you opened last"]
    assert session.run("finish")["findings"] == []
    assert open_screens(session.root) == []
