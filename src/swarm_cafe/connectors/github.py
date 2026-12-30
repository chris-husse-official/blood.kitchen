"""Merge requests on GitHub.

A thread asks GitHub what is new, while a pull request is open. It saves that in a file (heard.py), and `listen` and
`checks` only read there. Everything else asks GitHub right away, in the thread of whoever calls it.

After a crash, every write looks first at what is there: the pull request of the branch, a comment with our ID in it,
the merge. So nothing happens twice.
"""

import re
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from swarm_cafe.connectors.github_api import Api, Check, Denied, Method, Person, Pull, Review, Said
from swarm_cafe.connectors.heard import Heard, Request, Source
from swarm_cafe.connectors.merge_requests import (
    NONE_COMES,
    Approvals,
    Blocked,
    ChangesRequested,
    Checks,
    Comment,
    Interfered,
    MergedAs,
    Needs,
    News,
    NotYet,
    Refused,
    SomebodyPushed,
    Unreachable,
)

PAUSE = 30.0  # seconds between two looks
LONGEST_PAUSE = 300.0  # while GitHub is away
_MARK = re.compile(r"<!-- swarm-cafe: (\S+) -->\s*\Z")
_QUOTED = 5  # lines of a comment, at most
_LOG_LINES = 200  # of each failed job
_TIME = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ", re.MULTILINE)  # GitHub puts it before every line of a log
_DRAFT = "The swarm only opens this for the project's CI, and closes it afterwards."


@dataclass(frozen=True)
class Trouble:
    """Why nothing is heard just now."""

    error: Exception  # `Unreachable`, `SignInRefused`, `Refused`, or a mistake of ours
    since: datetime  # an outage and any other error each begin anew after the other


class GitHub:
    def __init__(
        self,
        api: Api,
        heard: Heard,
        repository: str,
        how: Literal["rebase", "commit"],
        push: Callable[[str, str, str | None], None],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        *,
        main: str = "main",
        prefix: str = "swarm/",
        reached: Callable[[str], None] = lambda _: None,
        looks: Callable[[int], float] | None = None,
    ):
        """`push` puts a commit on a branch, which has to be at the third value still, or be new when that is None. Else
        it raises `SomebodyPushed`. Pushing again what is there already changes nothing.
        `reached`: tests stop the swarm there. `looks`: the seconds until the next look, after so many that failed."""
        self._api = api
        self._heard = heard
        self._repository = repository
        self._how = how
        self._push = push
        self._clock = clock
        self._main = main
        self._prefix = prefix
        self._reached = reached
        self._looks = looks
        self._opening: set[int] = set()  # tickets whose request is being opened, so it can be closed for a moment
        self._rules: object = None  # what `_required` is about
        self._required: Needs | None = None
        self._decided: dict[int, object] = {}  # what GitHub's last decision about the approvals was about
        self._stopping = threading.Event()
        self._awake = threading.Event()
        self._thread: threading.Thread | None = None
        self.trouble: Trouble | None = None

    # ---- the thread -------------------------------------------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._keep_looking, name="github", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Whoever opened the file closes it."""
        self._stopping.set()
        self._awake.set()
        if self._thread is not None:
            self._thread.join()

    def _keep_looking(self) -> None:
        failed = 0
        while True:
            self._awake.clear()
            if self._stopping.is_set():  # after that, so a stop can't be missed
                return
            try:
                self.look()
            except Exception as error:  # nothing may end this thread, since nobody would hear anything any more
                away, before = isinstance(error, Unreachable), self.trouble
                goes_on = before is not None and isinstance(before.error, Unreachable) == away
                self.trouble = Trouble(error, before.since if before and goes_on else self._clock())
                failed = failed + 1 if away else 0
            else:
                self.trouble, failed = None, 0
            self._awake.wait((self._looks or pause)(failed))

    def look(self) -> None:
        """Asks once what is new. While nothing is open or about to be, it asks nothing."""
        there = self._heard.watched()
        if not there:
            return
        required, refused = self._what_is_required(), None
        for request in there:
            if self._stopping.is_set():
                return
            try:
                self._look_at(request, required)
            except Refused as error:  # it's about this one, and the others still count
                refused = error
        if refused is not None:
            raise refused

    # ---- what the swarm does ----------------------------------------------------------------------------------------

    def open(
        self, id: str, epic: int, title: str, text: str, commit: str, base: str, *, waits_for_approval: bool = False,
        anew: bool = False,
    ) -> str:  # fmt: skip
        """The branch says already which pull request it is, so the ID isn't needed here."""
        number = self._open(epic, f"{self._prefix}epic-{epic}", title, text, commit, draft=False, anew=anew)
        if waits_for_approval:
            self._heard.waits_for_approval(epic)
            self._ask_soon(epic)
        return number

    def draft(self, id: str, task: int, title: str, commit: str) -> str:
        return self._open(task, f"{self._prefix}ci-{task}", title, _DRAFT, commit, draft=True)

    def drafts(self) -> list[int]:
        return self._heard.drafts()

    def end_draft(self, task: int) -> None:
        """Somebody else's commits are never removed. The branch stays then, and `listen` tells about them."""
        self._end_draft(task)
        self._heard.has_ended(task)

    def _end_draft(self, task: int) -> None:
        pull = self._close(task)
        there = self._heard.request(task)
        at = self._api.branch(there.branch) if there is not None else None
        if there is None or at is None:
            return
        if at in there.ours:
            try:
                self._api.remove_branch(there.branch, at)
                return
            except Refused:  # also when somebody has pushed just now
                if self._api.branch(there.branch) in there.ours:
                    raise
        self._heard.interfered(there, self._what_happened(there, pull))  # nobody looks at it any more

    def pushed(self, ticket: int) -> str | None:
        there = self._heard.request(ticket)
        return there.pushed if there is not None else None

    def accept(self, ticket: int, theirs: str) -> None:
        self._heard.is_there(ticket, theirs)

    def put_back(self, ticket: int, theirs: str, ours: str | None) -> bool:
        there = self._heard.request(ticket)
        assert there is not None  # else nobody could have heard of their commit
        pull = self._api.pull(there.number) if there.number is not None else None
        now = self._api.branch(there.branch)
        if now not in (theirs, ours, None):
            self._left_alone(ticket, ours)
            return False
        self._heard.is_there(ticket, theirs if now is None else now)
        if ours is None or now is None or pull is not None and pull.merged_as is not None:
            return True
        self._opening.add(ticket)
        try:
            self._put(ticket, there.branch, ours, pull, there.draft)
        except SomebodyPushed:
            self._left_alone(ticket, ours)
            return False
        finally:
            self._opening.discard(ticket)
        self._ask_soon(ticket)
        return True

    def _left_alone(self, ticket: int, ours: str | None) -> None:
        """Newer commits are there. They are compared with `ours` again, also when an earlier try had begun."""
        self._heard.is_there(ticket, ours)
        self._heard.refused(ticket)
        self._awake.set()  # it's told soon

    def close(self, epic: int) -> None:
        self._close(epic)

    def merge(self, id: str, epic: int, commit: str, base: str) -> MergedAs | Blocked:
        if (landed := self._heard.landed(id)) is not None:
            return MergedAs(landed)
        number = self._number(epic)
        now = self._api.branch(self._main)  # before the request, since a merge whose answer was lost can land just now
        there = self._api.pull(number)
        if there.merged_as is not None:
            return self._is_merged(id, epic, commit, there, there.merged_as)
        if now != base:
            self._heard.not_merged(id)
            return Blocked(f"{self._main} isn't at {base} any more")
        method = self._method()
        message = self._api.message(commit) if method == "squash" else None  # GitHub would write one of its own
        self._heard.will_merge(id, epic, commit)
        self._reached("asked github to merge")
        landed, why = None, ""
        try:
            landed = self._api.merge(number, commit, method, message)
            self._reached("github has merged")
        except Refused as error:
            why = str(error)
        there = self._api.pull(number)  # whatever GitHub answers, somebody else can have merged it just before
        if there.merged_as is not None:
            return self._is_merged(id, epic, commit, there, there.merged_as)
        if landed is None:
            self._heard.not_merged(id)
            return Blocked(why, refused=True)
        self._heard.merged(epic, landed, None, id, head=commit)
        return MergedAs(landed)

    def merged(self, id: str, epic: int, commit: str) -> None:
        self._heard.merged(epic, commit, None, id)

    def landed(self, epic: int) -> MergedAs | None:
        there = self._heard.request(epic)
        pull = self._api.pull(there.number) if there and there.number else None
        if pull is None or pull.merged_as is None:
            return None
        self._note_merge(epic, pull)  # before `merged`, which can't know who it was
        return MergedAs(pull.merged_as) if there is not None and pull.commit == there.commit else None

    def approved(self, epic: int) -> Approvals | None:
        return self._heard.approved(epic)

    def reply(self, id: str, epic: int, to: int, text: str) -> None:
        self._write(id, epic, text, to)

    def renew_approvals(self, epic: int, why: str) -> None:
        number = self._number(epic)
        reviews = self._api.reviews(number)
        approved = [review for review in reviews if review.state == "APPROVED"]
        people = {one.author.login for one in _latest(reviews).values() if not one.author.bot}
        there = self._heard.request(epic)
        assert there is not None
        people |= set(there.ask_again)  # from before a crash
        self._heard.ask_again(epic, people)
        refused = set[int]()
        for review in approved:
            try:
                self._api.dismiss(number, review.id, why)
            except Refused:
                refused.add(review.id)
        if refused:  # or somebody has withdrawn it just before
            refused &= {review.id for review in self._api.reviews(number) if review.state == "APPROVED"}
        if refused:
            if self._api.pull(number).merged_as is not None:
                self._heard.ask_again(epic, ())
                self._awake.set()  # so that it's told
                return
            last = max(review.id for review in approved)
            self._heard.only_later_approvals(epic, last)
            says = (
                f"{why}\n\nThe swarm can't withdraw the approvals here, so only later ones count. Please approve again."
            )
            self._write(f"approvals-until-{last}", epic, says)
        for login in sorted(people):
            try:
                self._api.ask_for_review(number, login)
            except Refused:
                pass  # such as somebody who may not write any more. Others can approve too
        self._heard.ask_again(epic, ())
        self._ask_soon(epic)

    # ---- what is known ----------------------------------------------------------------------------------------------

    def listen(self, after: int) -> list[News]:
        return self._heard.listen(after)

    def checks(self, commit: str) -> Checks:
        """The swarm waits for nothing on a commit that it has never pushed."""
        return self._heard.checks(commit) or Checks(commit, "none", (), self._clock())

    def log(self, commit: str) -> str:
        failed = self.checks(commit).failed
        parts: list[str] = []
        for check in self._checks(commit):
            if check.state != "failed" or check.name not in failed:
                continue
            says = check.says
            if check.job is not None:
                try:
                    says = _end(self._api.log(check.job))
                except Denied as error:  # GitHub removes old ones, for example
                    says = f"({error.said})\n{says}"
            parts.append(f"{check.name}:\n{says or '(it says nothing)'}")
        return "\n\n".join(parts)

    def run_again(self, commit: str) -> None:
        failed = [check for check in self._checks(commit) if check.state == "failed"]
        again = self._api.run_again(commit, failed)
        if again is None:
            if any(check.job is not None for check in failed):
                raise NotYet("GitHub only runs a failed job again once the others of its run have ended")
            if failed:
                raise Refused("GitHub has no failed job of this commit that can run again")
            # they ran again already, and the answer was lost. What was heard before that says nothing about them
            self._heard.has_run_again(commit, self._clock())
            self._awake.set()
            return
        self._heard.will_run_again(commit, again, self._clock())
        self._awake.set()

    def _checks(self, commit: str) -> list[Check]:
        """Those that count."""
        before = self._heard.before(commit)
        return [check for check in self._api.checks(commit) if check.id not in before]

    def needs(self) -> Needs:
        return self._api.needs(self._main)

    # ---- opening ----------------------------------------------------------------------------------------------------

    def _open(
        self, ticket: int, branch: str, title: str, text: str, commit: str, *, draft: bool, anew: bool = False
    ) -> str:
        there = self._heard.request(ticket)
        number = there.number if there and there.number else self._api.find(branch)
        pull = self._api.pull(number) if number is not None else None
        if pull is not None and pull.merged_as is not None:
            if there is not None and _is_that_of(there, pull) and not (anew and pull.commit != commit):
                self._heard.numbered(ticket, pull.number)  # it may have been closed, and then nobody looks at it
                self._awake.set()
                return str(pull.number)  # `listen` says that it's merged
            pull = None  # that of an epic from before, whose branch had the same name
        self._opening.add(ticket)
        try:
            pull = self._put(ticket, branch, commit, pull, draft)
            if pull is None:
                try:
                    self._heard.numbered(ticket, self._api.create(branch, self._main, title, text, draft))
                except Refused:  # somebody else can have opened one for the branch, and GitHub allows no second one
                    number = self._api.find(branch)
                    pull = self._api.pull(number) if number is not None else None
                    if pull is None or not pull.open:
                        raise
                    self._heard.numbered(ticket, pull.number)
            if pull is not None and (pull.title, pull.text) != (title, text):
                self._api.edit(pull.number, title=title, body=text)
        finally:
            self._opening.discard(ticket)
        self._heard.waits_for_checks(commit, self._clock())  # only now can GitHub start any
        self._ask_soon(ticket)
        there = self._heard.request(ticket)
        assert there is not None
        return str(there.number)

    def _put(self, ticket: int, branch: str, commit: str, pull: Pull | None, draft: bool) -> Pull | None:
        """The commit is on the branch, and its pull request is open again. None: it needs a new one."""
        before = self._heard.request(ticket)
        ours = {commit} | (before.ours if before else set[str]())
        now = self._api.branch(branch)
        # GitHub only opens it again with the branch as it was
        put_back = pull.commit if pull and not pull.open and now is None and pull.commit in ours else None
        there = now or put_back
        if there is None or there in ours:
            self._heard.is_there(ticket, there)  # before `will_push` forgets a push whose answer was lost
        known = self._heard.checks(commit) is not None
        self._heard.will_push(ticket, draft, branch, commit, self._clock())
        if pull is not None:
            self._heard.numbered(ticket, pull.number)
        if now is not None and now not in ours:
            self._heard.refused(ticket)
            self._awake.set()  # it's told soon
            raise SomebodyPushed(f"{branch} in {self._repository} has commits of somebody else")
        if now != commit and known:
            self._runs_anew(commit)
        try:
            if pull is not None and not pull.open:
                if put_back is not None:
                    self._push(put_back, branch, None)
                    now = put_back
                try:
                    self._api.edit(pull.number, state="open")
                except Refused:
                    pull = None
            if now != commit:
                self._push(commit, branch, now)
        except SomebodyPushed:
            self._heard.refused(ticket)
            self._awake.set()
            raise
        self._heard.pushed(ticket)
        return pull

    def _runs_anew(self, commit: str) -> None:
        """With every push, GitHub runs the CI again, also on a commit that it knows. The new runs are only there a
        moment later, and until then nobody may take the old ones for them."""
        try:
            before = {check.id for check in self._api.checks(commit)}
        except Refused:  # that push never arrived
            return
        if before:
            self._heard.will_push_again(commit, before, self._clock())

    # ---- closed or merged -------------------------------------------------------------------------------------------

    def _close(self, ticket: int) -> Pull | None:
        """What its pull request is then."""
        there = self._heard.request(ticket)
        if there is None:
            return None
        self._heard.ended(ticket)  # before, so nobody takes it for somebody else's doing
        number = there.number or self._api.find(there.branch)  # it was killed before it knew the number
        if number is None:
            return None
        pull = self._api.pull(number)
        if pull.open:
            try:
                pull = self._api.edit(number, state="closed")  # it can be merged by now
            except Refused:
                pull = self._api.pull(number)
                if pull.open:
                    raise
        if pull.merged_as is not None and _is_that_of(there, pull):
            self._note_merge(ticket, pull)  # nobody looks at it any more
        return pull

    def _is_merged(self, id: str, epic: int, commit: str, pull: Pull, landed: str) -> MergedAs | Blocked:
        """What `merge` says when it's merged already, whoever did it."""
        if pull.commit != commit:
            self._heard.not_merged(id)
            self._awake.set()  # so that it's told
            return Blocked(f"{pull.merged_by} has merged it with other commits")
        self._note_merge(epic, pull)
        self._heard.merged(epic, landed, None, id)
        return MergedAs(landed)

    def _note_merge(self, ticket: int, pull: Pull) -> None:
        """It's the swarm's when it had begun to merge this commit, and the account that pushed the commit merged it."""
        there = self._heard.request(ticket)
        assert pull.merged_as is not None and there is not None
        try:
            us = self._api.who_pushed(there.branch, pull.commit)
        except Refused:
            us = None
        ours = us is None or pull.merged_by in (us, "somebody")  # GitHub doesn't always know either
        self._heard.merged(ticket, pull.merged_as, pull.merged_by, head=pull.commit, can_be_ours=ours)

    def _ask_soon(self, ticket: int) -> None:
        """All of it, also what looks as if nothing was new."""
        self._decided.pop(ticket, None)
        self._rules = None
        self._awake.set()

    def _number(self, epic: int) -> int:
        there = self._heard.request(epic)
        if there is None or there.number is None:
            raise LookupError(f"there is no merge request of epic {epic}")
        return there.number

    def _method(self) -> Method:
        if self._how == "commit":
            return "merge"
        allowed = self.needs().methods
        # an epic is one commit, so both give the same
        return "squash" if "rebase" not in allowed and "squash" in allowed else "rebase"

    # ---- writing ----------------------------------------------------------------------------------------------------

    def _write(self, id: str, epic: int, text: str, to: int | None = None) -> None:
        """Once, found again by the ID in its text, which nobody sees there."""
        number = self._number(epic)
        if not self._heard.will_write(id, epic):
            return
        on_lines = self._api.on_lines(number)
        there: dict[Source, list[Said]] = {"comment": self._api.comments(number), "line": on_lines}
        for source, comments in there.items():
            for one in comments:
                if _id_in(one.text) == id and (one.author.bot or self._api.may_write(one.author.login)):
                    self._heard.wrote(id, source, one.id)
                    return
        marked = f"{text}\n\n<!-- swarm-cafe: {id} -->"
        origin = self._heard.origin(to) if to is not None else None
        if origin is not None and origin.source == "line":
            first = next((one.answers or one.id for one in on_lines if one.id == origin.id), None)
            if first is not None:
                try:
                    self._heard.wrote(id, "line", self._api.answer(number, first, marked))
                    return
                except Refused:
                    pass  # it was deleted just now
        said = origin.what.text if origin and isinstance(origin.what, Comment | ChangesRequested) else ""
        self._heard.wrote(id, "comment", self._api.comment(number, _quoted(said) + marked))

    # ---- looking ----------------------------------------------------------------------------------------------------

    def _what_is_required(self) -> Needs:
        rules = self._api.rules(self._main)
        if self._required is None or rules != self._rules:
            self._required = self.needs()
            self._rules = rules
        return self._required

    def _look_at(self, request: Request, required: Needs) -> None:
        opening = request.ticket in self._opening
        if request.number is None:
            if not opening:
                self._heard.interfered(request, self._what_happened(request, None))
            return
        pull = self._api.pull(request.number)
        reviews = list[Review]() if request.draft else self._api.reviews(request.number)
        if not request.draft:
            self._hear(request, reviews)
        if pull.merged_as is not None:
            self._note_merge(request.ticket, pull)
            return
        if not opening:
            self._heard.interfered(request, self._what_happened(request, pull))
        if not request.draft and pull.open:
            self._approvals(request, pull, reviews, required)
        if pull.commit == request.commit:  # else GitHub may not have it yet
            self._check(request.commit, required)

    def _hear(self, request: Request, reviews: Sequence[Review]) -> None:
        """What people say. The words of those who may not write to the repository are never saved, nor those of bots.

        What was heard once stays as it was, also when it's changed or deleted there."""
        assert request.number is not None
        ticket, dealt = request.ticket, self._heard.dealt(request.ticket)
        on_lines, comments = self._api.on_lines(request.number), self._api.comments(request.number)
        counts: dict[str, bool] = {}

        def count(author: Person) -> bool:
            if author.bot:
                return False
            if author.login not in counts:
                counts[author.login] = self._api.may_write(author.login)
            return counts[author.login]

        asking = {review.id for review in reviews if review.state == "CHANGES_REQUESTED"}
        known = {review.id for review in reviews}
        new: list[tuple[str, Callable[[], None]]] = []

        def hear_review(review: Review) -> None:
            what, parts = None, list[Said]()
            if review.state == "CHANGES_REQUESTED":
                parts = [one for one in on_lines if one.review == review.id]
                if count(review.author):
                    said = [review.text, *(f"{one.lines}: {one.text}" for one in parts)]
                    what = ChangesRequested(review.author.login, "\n\n".join(filter(None, said)))
            elif review.text.strip() and count(review.author):  # also a dismissed one, whose lines are comments too
                what = Comment(review.author.login, review.text)
            self._heard.deal(ticket, "review", review.id, what, with_lines=[one.id for one in parts])

        def hear_comment(source: Source, one: Said) -> None:
            id = _id_in(one.text)
            ours = id is not None and self._heard.is_written(id, one.id)
            what = Comment(one.author.login, one.text, one.lines) if not ours and count(one.author) else None
            self._heard.deal(ticket, source, one.id, what)

        for review in reviews:
            if ("review", review.id) not in dealt:
                new.append((review.at, lambda review=review: hear_review(review)))
        for one in on_lines:
            if ("line", one.id) in dealt or one.review in asking:
                continue
            if one.review is None or one.review in known:  # else its review has come just now, and is read next time
                new.append((one.at, lambda one=one: hear_comment("line", one)))
        for one in comments:
            if ("comment", one.id) not in dealt:
                new.append((one.at, lambda one=one: hear_comment("comment", one)))
        for _, hear in sorted(new, key=lambda one: one[0]):
            hear()
        self._withdrawn(ticket, reviews)

    def _withdrawn(self, ticket: int, reviews: Sequence[Review]) -> None:
        told = self._heard.asking_for_changes(ticket)
        latest = _latest(reviews)
        gone: dict[str, list[int]] = {}
        for review in reviews:
            login = review.author.login
            if review.id in told and (login not in latest or latest[login].state != "CHANGES_REQUESTED"):
                gone.setdefault(login, []).append(review.id)
        for login, ids in gone.items():
            self._heard.withdrawn(ticket, login, ids)

    def _what_happened(self, request: Request, pull: Pull | None) -> list[Interfered]:
        """What somebody else did to the branch and the pull request, if there is one already."""
        if pull is not None and pull.open and pull.commit in request.ours:
            return []
        there = self._api.branch(request.branch)  # a pull request can be behind its branch for a moment
        found = list[Interfered]()
        if there is not None and there not in request.ours:
            found.append(self._pushed(request, there))
        if pull is not None and not pull.open:
            found.append(self._closed(request, pull, gone=there is None))
        return found

    def _closed(self, request: Request, pull: Pull, *, gone: bool) -> Interfered:
        for what in ("closed", "branch_deleted"):
            if what in request.told:
                return Interfered(what, "", None, ())  # which is nothing new
        by = self._api.who_did(pull.number, "head_ref_deleted") if gone else None
        by = by or self._api.who_did(pull.number, "closed") or "somebody"
        return Interfered("branch_deleted" if gone else "closed", by, None, ())

    def _pushed(self, request: Request, theirs: str) -> Interfered:
        added = list[tuple[str, str]]()
        for ours in (request.pushed or request.commit, self._main):  # the first can be one that never arrived
            try:
                added = self._api.added(ours, theirs)
                break
            except Refused:  # it says nothing about how the two differ
                pass
        try:
            by = self._api.who_pushed(request.branch, theirs)
        except Refused:
            by = None
        by = by or (added[-1][0] if added else "somebody")
        return Interfered("commits", by, theirs, tuple(title for _, title in added))

    def _approvals(self, request: Request, pull: Pull, reviews: Sequence[Review], required: Needs) -> None:
        if pull.commit != request.commit:
            return
        states = [(one.id, one.state) for one in reviews]
        # `required` leaves out some rules, such as that code owners have to approve
        about = (request.commit, request.only_after, states, required, self._rules)
        if self._decided.get(request.ticket) == about:
            return
        self._decided.pop(request.ticket, None)  # else it would count again once all is as it was then
        decision, commit = self._api.decision(pull.number)
        if commit != request.commit:
            return  # it has changed just now, so the next look asks again
        ok = decision in (None, "APPROVED")
        if ok and decision is not None and request.only_after:
            later = [
                one for one in _latest(reviews).values() if one.state == "APPROVED" and one.id > request.only_after
            ]
            count = sum(not one.author.bot and self._api.may_write(one.author.login) for one in later)
            ok = count >= max(1, required.approvals)
        approving = sum(one.state == "APPROVED" for one in _latest(reviews).values())
        # it can be behind the reviews for a moment, and then the next look asks again
        behind = decision not in (None, "APPROVED") and approving >= max(1, required.approvals)
        if self._heard.approvals(request, Approvals(commit, ok, needed=decision is not None)) and not behind:
            self._decided[request.ticket] = about

    def _check(self, commit: str, required: Needs) -> None:
        again, before = self._heard.started_again(commit), self._heard.before(commit)
        goes_on = self._api.goes_on(commit)  # before, so that the checks of a run that has ended are complete
        everything, now = self._api.checks(commit), self._clock()
        there = [one for one in everything if one.id not in before]
        known = self._heard.checks(commit)
        if before and not there and not goes_on and known is not None and now - known.since >= NONE_COMES:
            self._heard.count_again(commit)  # its CI doesn't run twice on a commit, and it's the same one
            there, before = everything, set[str]()
        seen = [(one.id, "running" if one.id in again else one.state) for one in there]
        state, failed = judged(there, required.checks, again)
        if state == "none" and (goes_on or again) or state == "passed" and goes_on and not required.checks:
            state = "running"
        self._heard.checked(Checks(commit, state, failed, now, now, required.checks), seen, again, before)


def pause(failed: int) -> float:
    """Seconds until the next look, after so many that failed."""
    return min(PAUSE * 2 ** min(max(failed - 1, 0), 10), LONGEST_PAUSE)


def judged(
    checks: Sequence[Check], required: Sequence[str], again: set[str]
) -> tuple[Literal["none", "running", "passed", "failed"], tuple[str, ...]]:
    """`again`: failed checks that were started again, and whose new result isn't there yet."""
    if not checks:
        return "none", ()
    count = [one for one in checks if not required or one.name in required]
    if any(one.state == "running" or one.id in again for one in count):
        return "running", ()
    if failed := [one.name for one in count if one.state == "failed"]:
        return "failed", tuple(dict.fromkeys(failed))
    return "passed" if set(required) <= {one.name for one in count} else "running", ()


def _is_that_of(request: Request, merged: Pull) -> bool:
    """While its number isn't known, the last one of its branch can also be that of an epic from before."""
    return request.number is not None or merged.commit in request.ours


def _latest(reviews: Sequence[Review]) -> dict[str, Review]:
    """The last one of each person that approves or requests changes, and still counts."""
    return {one.author.login: one for one in reviews if one.state in ("APPROVED", "CHANGES_REQUESTED")}


def _id_in(text: str) -> str | None:
    found = _MARK.search(text)
    return found[1] if found else None


def _quoted(text: str) -> str:
    lines = _MARK.sub("", text).strip().splitlines()
    if len(lines) > _QUOTED:
        lines = [*lines[:_QUOTED], "…"]
    return "".join(f"> {line}\n" for line in lines) + ("\n" if lines else "")


def _end(log: str) -> str:
    lines = _TIME.sub("", log).splitlines()
    left_out = [f"({len(lines) - _LOG_LINES} lines came before)"] if len(lines) > _LOG_LINES else []
    return "\n".join([*left_out, *lines[-_LOG_LINES:]])
