"""Commits that somebody else pushed to the branch of an epic or of a task's draft, once you've said what should happen.

They are imported or dropped before anything else happens to the ticket. Whatever is done here can be done again, so it
also goes on after a crash. What the branch was before is saved first, since the connector forgets it on the way.
"""

import textwrap
from collections.abc import Sequence
from dataclasses import dataclass
from threading import Event

from swarm_cafe.connectors.merge_requests import Refused
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import DoesNotFit, NotAllowed, Note, Problem
from swarm_cafe.core.shown import Sending
from swarm_cafe.core.steps import these_commits
from swarm_cafe.repo.central import Central, Made, matches
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.epic_work import latest_main
from swarm_cafe.workflow.types import SWARM, Level

LINES = 200  # so many are shown of what was left out. A command shows the rest


@dataclass(frozen=True)
class Imported:
    commit: str  # what the epic or the task is with them
    left_out: tuple[str, ...]  # protected files that they change, which only the product manager does
    conflicts: tuple[str, ...]  # other files that have changed here too, and that stayed as they were
    since: str  # what their changes are compared with


def import_commits(shop: Shop, ticket: int, theirs: str, where: str) -> Imported:
    """What they change comes on top of the epic, or of the task, as one commit. `theirs`: the last one of them.
    `where`: the repository that they were pushed to.

    What also came from a newer main with them is no change of theirs."""
    worktrees, service = shop.worktrees, shop.service.of(where)
    central = worktrees.each[where].central
    place = shop.desk.ask(lambda core: core.place(ticket))
    assert place is not None and service.remote is not None  # in a folder nobody else can push anything
    epic, task = place.epic, ticket if place.level == Level.TASK else None
    main, ours = worktrees.commit_in(latest_main(shop), where), _ours(shop, ticket, theirs, where)
    for commit in filter(None, (theirs, ours)):
        service.remote.fetch(commit)
        central.keep(epic, commit)
    shop.reached("commits are fetched")
    base = central.common(ours or main, theirs)
    protected = shop.settings.protected
    names = [name for name in _changed(central, base, theirs, main) if matches(central.before + name, protected)]
    left_out, conflicts = tuple(map(central.shown, names)), tuple[str, ...]()
    while True:
        before = worktrees.tip(epic) if task is None else worktrees.newest(epic, task)
        onto = worktrees.commit_in(before, where)
        tree, both = central.merge_trees(onto, theirs, base=base)
        conflicts = tuple(central.shown(name) for name in both if not matches(central.before + name, protected))
        tree = central.with_files(tree, onto, (*left_out, *map(central.shown, both)))
        if tree == central.tree(onto):  # there is nothing else in them, or they are in already
            commit = before
            break
        # a coder goes on with it, so to that one it's work that somebody has begun
        its = Made(ticket, unfinished=task is not None)
        new = central.save(tree, (onto,), "What somebody pushed to the pull request", its)
        commit = worktrees.together(epic, before, {where: new})
        if worktrees.advance(epic, before, commit) if task is None else worktrees.advance_task(task, before, commit):
            break
    shop.reached("commits are in")
    service.requests.accept(ticket, theirs)
    return Imported(commit, left_out, conflicts, base)


def drop_commits(shop: Shop, ticket: int, theirs: str, where: str) -> bool:
    """The branch is again what the swarm had pushed. False: there are newer ones, and you're asked about those."""
    ours = _ours(shop, ticket, theirs, where)
    shop.reached("commits will be dropped")
    if not shop.service.of(where).requests.put_back(ticket, theirs, ours):
        return False
    shop.reached("commits are dropped")
    return True


def _ours(shop: Shop, ticket: int, theirs: str, where: str) -> str | None:
    """What the swarm had pushed before them."""
    id = f"ours-{ticket}-{theirs}"

    def save(core: Core) -> str | None:
        saved = core.send(id, "ours", ticket, commit=shop.service.of(where).requests.pushed(ticket))
        core.sent(id)
        return saved["commit"]

    return shop.desk.ask(save)


def _changed(central: Central, base: str, theirs: str, main: str) -> list[str]:
    """The files that they changed themselves, and not only by bringing in a newer main."""
    newer = central.common(main, theirs)
    from_main = set(central.changed(central.common(base, newer), newer)) - set(central.changed(newer, theirs))
    return [name for name in central.changed(base, theirs) if name not in from_main]


# ---- what the loop starts -------------------------------------------------------------------------------------------


def deal_with(shop: Shop, one: Sending, stop: Event) -> None:
    """Carries out what you've decided. Until that has worked, the ticket waits, so it's tried again and again."""
    wait, level = shop.service.pauses.first, _level(shop, one.ticket)
    while not stop.is_set():
        if shop.desk.ask(lambda core: core.is_final(one.ticket)):  # it was cancelled, or somebody has merged it
            shop.desk.ask(lambda core: core.sent(one.id))
            return
        try:
            shop.service.patiently(lambda: _do(shop, one, level), stop)
            return
        except (GitFailed, Refused, OSError) as error:
            why = str(error)
        except Exception as error:
            why = f"swarm.cafe has a bug: {type(error).__name__}: {error}"
        what = "become part of it" if one.payload["what"] == "import" else "be thrown away"
        text = (
            f"What {one.payload['by']} pushed can't {what} yet, since this failed: {why}\n\nUntil it works, the "
            f"{level} stays as it is. The swarm tries it again by itself."
        )
        shop.tell(one.ticket, f"{one.id}-failed", text)
        stop.wait(wait)
        wait = min(wait * 2, shop.service.pauses.longest)


def _where(shop: Shop, one: Sending) -> str:
    """The repository that they were pushed to."""
    return one.payload.get("repository") or shop.service.repository


def _level(shop: Shop, ticket: int) -> Level:
    place = shop.desk.ask(lambda core: core.place(ticket))
    assert place is not None
    return place.level


def _do(shop: Shop, one: Sending, level: Level) -> bool:
    theirs, by = one.payload["commit"], one.payload["by"]
    if one.payload["what"] == "drop":
        dropped = drop_commits(shop, one.ticket, theirs, _where(shop, one))
        shop.desk.ask(lambda core: core.sent(one.id))
        what = f"what {by} pushed is thrown away" if dropped else f"{by} has pushed more, so you're asked again"
        shop.say(f"{level} {one.ticket}: {what}")
        return True
    done = import_commits(shop, one.ticket, theirs, _where(shop, one))
    _say_what_is_left_out(shop, one, done, level)
    notes = _notes(shop, one, done, level)

    def save(core: Core) -> None:
        for given in notes:
            try:
                core.hand_in(given)
            except NotAllowed as error:  # it was cancelled at the same moment
                shop.say(f"{level} {one.ticket}: what was left out isn't noted. {error}")
        core.sent(one.id)

    shop.desk.ask(save)
    shop.reached("commits are imported")
    shop.say(f"{level} {one.ticket}: what {by} pushed is part of it now")
    return True


def _notes(shop: Shop, one: Sending, done: Imported, level: Level) -> list[Note | DoesNotFit]:
    """What whoever goes on has to know."""
    where, theirs, by = _where(shop, one), one.payload["commit"], one.payload["by"]
    central = shop.worktrees.each[where].central
    diff = f"{shop.worktrees.in_git(where)} diff {done.since} {theirs} -- <file>"
    place = shop.desk.ask(lambda core: core.place(one.ticket))
    assert place is not None
    found: list[Note | DoesNotFit] = []

    def shows(files: Sequence[str]) -> str:
        names = [name for name in central.changed(done.since, theirs) if central.shown(name) in files]
        lines = central.diff(done.since, theirs, names).splitlines()
        more = [f"({len(lines) - LINES} more lines)"] if len(lines) > LINES else []
        text = textwrap.indent("\n".join([*lines[:LINES], *more]), "    ")
        return f"`{diff}` shows what was meant:\n\n{text}"

    if done.left_out:
        text = (
            f"{by} pushed changes to protected files, and they were left out: {', '.join(done.left_out)}. The product "
            f"manager makes those that fit the epic, in its review. {shows(done.left_out)}"
        )
        found.append(Note(id=f"{one.id}-protected", ticket=place.epic, role=SWARM, employee=None, text=text))
    files = ", ".join(done.conflicts)
    if level == Level.TASK:
        pushed = these_commits("to the draft of this task", central.titles(done.since, theirs))
        text = (
            f"{by} pushed {pushed} The owner wants them in the task, so they are on its branch. Look whether they fit "
            "the plan, put right what doesn't, and hand in."
        )
        if done.conflicts:
            text += f" These files have changed here too, so build in yourself what was meant: {files}. "
            text += shows(done.conflicts)
        found.append(Note(id=f"{one.id}-note", ticket=one.ticket, role=SWARM, employee=None, text=text))
    elif done.conflicts:
        what = f"{by} pushed changes to {files}. They don't fit what is there now, so they were left out"
        fix = f"Build in what was meant. `{diff}` shows it"
        several = len(shop.worktrees.each) > 1
        problem = Problem(what, files, fix, repository=where if several else None)
        found.append(DoesNotFit(id=f"{one.id}-conflict", ticket=one.ticket, problem=problem))
    return found


def _say_what_is_left_out(shop: Shop, one: Sending, done: Imported, level: Level) -> None:
    parts: list[str] = []
    if done.left_out:
        parts.append(
            f"Its changes to protected files were left out: {', '.join(done.left_out)}. The product manager gets them "
            "in its review of the epic, and makes those that fit."
        )
    if done.conflicts:
        who = "a coder builds" if level == Level.TASK else "the team plans and builds"
        parts.append(f"These files have changed here too, so {who} in what was meant: {listed(done.conflicts)}.")
    if parts:
        first = f"What {one.payload['by']} pushed is part of the {level} now. It's reviewed again, and goes through CI."
        shop.tell(one.ticket, f"{one.id}-imported", " ".join([first, *parts]))
