"""Merge requests on GitHub, with a fake one that answers like the real one."""

import re
import sqlite3
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest

from swarm_cafe.connectors import github, github_api
from swarm_cafe.connectors.github import GitHub, pause
from swarm_cafe.connectors.github_api import Api, Denied
from swarm_cafe.connectors.heard import Heard, heard_in
from swarm_cafe.connectors.merge_requests import (
    Approvals,
    Blocked,
    ChangesRequested,
    Comment,
    Interfered,
    Merged,
    MergedAs,
    News,
    NotYet,
    Refused,
    SignInRefused,
    SomebodyPushed,
    Unreachable,
    Withdrawn,
)
from tests.connectors.suite import EPIC, ConnectorTests, Main, Service
from tests.support.fake_github import PAGE, Answer, FakeGitHub

BRANCH = f"swarm/epic-{EPIC}"


@dataclass
class _Clock:
    at: datetime = datetime(2026, 12, 27, 12, tzinfo=UTC)


def _connector(fake: FakeGitHub, file: Path, clock: _Clock, how: Literal["rebase", "commit"] = "rebase") -> GitHub:
    return GitHub(
        _api(fake), Heard(heard_in(file, "shop"), "shop"), fake.repository, how, fake.swarm_pushes, lambda: clock.at
    )


def _api(fake: FakeGitHub) -> Api:
    return Api(fake.repository, lambda: "a-token", fake.url, timeout=5, apart=0, page=PAGE)


@dataclass
class _Service(Service[GitHub]):
    fake: FakeGitHub = field(kw_only=True)
    file: Path = field(kw_only=True)
    clock: _Clock = field(kw_only=True)

    def another(self, file: Path | None = None, how: Literal["rebase", "commit"] = "rebase") -> GitHub:
        """As after a restart, or with an empty file."""
        return _connector(self.fake, file or self.file, self.clock, how)

    def news(self) -> list[object]:
        return [one.what for one in self.listen()]

    def listen(self, after: int = 0) -> list[News]:
        self.requests.look()
        return self.requests.listen(after)

    def number(self, epic: int = EPIC) -> int:
        (number,) = [one.number for one in self.fake.requests.values() if one.branch == f"swarm/epic-{epic}"]
        return number

    def comment(self, epic: int, author: str, text: str) -> None:
        self.fake.comment(self.fake.person(author), self.number(epic), text)

    def approve(self, epic: int, commit: str) -> None:
        self.fake.required_approvals = 1
        self.fake.review(self.fake.person("carol"), self.number(epic), "APPROVED")

    def number_of_requests(self) -> int:
        return sum(one.open and one.branch.startswith("swarm/epic-") for one in self.fake.requests.values())

    def commit(self, epic: int) -> str:
        at = self.fake.at(f"swarm/epic-{epic}")
        assert at is not None
        return at


@contextmanager
def _service(at: Path) -> Generator[_Service]:
    main, file, clock = Main(at / "project.git"), at / "github.db", _Clock()
    with FakeGitHub(main.git) as fake:
        there = _Service(_connector(fake, file, clock), main, fake=fake, file=file, clock=clock)
        yield there
        there.requests.stop()


@pytest.fixture
def service(tmp_path: Path) -> Generator[_Service]:
    with _service(tmp_path) as there:
        yield there


def _lost() -> None:
    raise Unreachable("the connection failed")


def _merges_by_hand(service: _Service, other: bool) -> str:
    """`other`: with one more commit."""
    bob = service.fake.person("bob")
    if other:
        service.fake.push(bob, BRANCH, {"b.txt": "b\n"}, "One thing")
    return service.fake.merge_by_hand(bob, service.number())


class TestGitHub(ConnectorTests):
    pass


# ---- a crash, and doing things again ---------------------------------------------------------------------------------


def test_a_crash_after_opening_finds_the_request(service: _Service, tmp_path: Path):
    number = service.open()
    after = service.another(tmp_path / "empty.db")
    given = ("epic-1-visit-5-open", EPIC, "An epic", "What it's for", service.work(), service.main.first)
    assert after.open(*given) == number and len(service.fake.requests) == 1


def _to_merge(service: _Service) -> Callable[[], object]:
    service.open()
    return service.merge


def _to_open(service: _Service) -> Callable[[], object]:
    return service.open


def _to_open_with_a_fix(service: _Service) -> Callable[[], object]:
    service.open()
    return lambda: service.requests.open("epic-1", EPIC, "Another title", "", service.fixed(), service.main.first)


def _to_open_again(service: _Service) -> Callable[[], object]:
    service.open()
    service.fake.delete_branch(service.fake.person("bob"), BRANCH)
    service.listen()
    return lambda: service.open(commit=service.fixed())


def _to_close(service: _Service) -> Callable[[], object]:
    service.open()
    return lambda: service.requests.close(EPIC)


def _to_end_a_draft(service: _Service) -> Callable[[], object]:
    service.requests.draft("task-12-visit-3-draft", 12, "Not for merging: a task", service.work(12))
    return lambda: service.requests.end_draft(12)


def _to_end_a_draft_with_somebodys_commits(service: _Service) -> Callable[[], object]:
    end = _to_end_a_draft(service)
    service.fake.push(service.fake.person("bob"), "swarm/ci-12", {"b.txt": "b\n"})
    return end


def _to_drop_somebodys_commits(service: _Service) -> Callable[[], object]:
    """After which it was closed too."""
    service.open()
    bob, ours = service.fake.person("bob"), service.requests.pushed(EPIC)
    theirs = service.fake.push(bob, BRANCH, {"b.txt": "b\n"})
    service.fake.close(bob, service.number())
    service.news()
    return lambda: service.requests.put_back(EPIC, theirs, ours)


def _to_reply(service: _Service) -> Callable[[], object]:
    service.open()
    service.fake.on_line(service.fake.person("bob"), service.number(), "Why?", "epic-1.txt", 1)
    (news,) = service.listen()
    return lambda: service.requests.reply("reply-1", EPIC, news.number, "It's shorter")


def _to_renew(service: _Service) -> Callable[[], object]:
    service.open()
    service.approve(EPIC, service.work())
    service.fake.review(service.fake.person("bob"), service.number(), "APPROVED")
    service.listen()
    return lambda: service.requests.renew_approvals(EPIC, "CI has fixed something")


def _to_renew_what_cant_be_withdrawn(service: _Service) -> Callable[[], object]:
    service.fake.may_withdraw_approvals = False
    return _to_renew(service)


def _to_run_again(service: _Service) -> Callable[[], object]:
    service.open()
    for name in ("check", "lint"):
        service.fake.check(name, service.work(), "failure")
    service.listen()
    return lambda: service.requests.run_again(service.work())


_WRITES = {
    Api: ("create", "edit", "merge", "comment", "answer", "dismiss", "ask_for_review", "remove_branch", "_ask"),
    Heard: (
        *("will_push", "_change", "will_write", "wrote", "will_merge", "not_merged", "merged", "interfered"),
        *("waits_for_checks", "will_run_again"),
    ),
    FakeGitHub: ("swarm_pushes",),
}


class _Killed(BaseException):
    pass


def _stops_after(monkeypatch: pytest.MonkeyPatch, nth: int, error: BaseException) -> None:
    """At the nth time that something was written, on GitHub or in the file."""
    left = [nth]

    def stopping(write: Callable[..., Any]) -> Callable[..., Any]:
        def then_stop(*given: Any, **named: Any) -> Any:
            answer = write(*given, **named)
            left[0] -= 1
            if left[0] == 0:
                raise error
            return answer

        return then_stop

    for where, names in _WRITES.items():
        for name in names:
            monkeypatch.setattr(where, name, stopping(getattr(where, name)))


@pytest.mark.parametrize(
    "prepare",
    [
        *(_to_open, _to_open_with_a_fix, _to_open_again, _to_merge, _to_close, _to_end_a_draft),
        *(
            _to_end_a_draft_with_somebodys_commits,
            _to_drop_somebodys_commits,
            _to_reply,
            _to_renew,
            _to_renew_what_cant_be_withdrawn,
            _to_run_again,
        ),
    ],
)
def test_killed_after_every_write(
    prepare: Callable[[_Service], Callable[[], object]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Doing it once more gives the same as if nothing had happened, and tells nothing else."""

    def after(nth: int) -> tuple[bool, str]:
        """Whether it was killed, and what is there in the end."""
        with _service(tmp_path / str(nth)) as service:
            do, killed = prepare(service), False
            with monkeypatch.context() as patch:
                _stops_after(patch, nth, _Killed())
                try:
                    do()
                except _Killed:
                    killed = True
            if killed:
                service.requests.stop()
                service.requests = service.another()
                service.listen()
                do()
            fake, news = service.fake, service.news()
            requests = [
                (one.open, one.title, one.head, one.merged_as is not None, sorted(set(one.asked)))
                for one in fake.requests.values()
            ]
            branches = [fake.at(name) for name in (BRANCH, "swarm/ci-12")]
            said = [fake.said(number) for number in fake.requests]
            checks = service.requests.checks(service.work())
            text = repr((requests, branches, said, news, fake.checks(service.work()), checks.state))
            # a commit has another ID when it was made in another second
            return killed, re.sub("[0-9a-f]{40}", lambda commit: service.main.tree(commit[0]), text)

    _, right = after(0)
    nth = 1
    while (found := after(nth))[0]:
        assert found[1] == right, f"killed after write {nth}"
        nth += 1
    assert nth > 2


@pytest.mark.parametrize("lost", ["/pulls$", "/merge$"])
def test_an_answer_that_never_came_changes_nothing(service: _Service, lost: str):
    """GitHub did what it was asked, and the swarm doesn't know."""
    if lost == "/merge$":
        service.open()
    service.fake.loses_the_answer_to = lost
    with pytest.raises(Unreachable):
        service.open() if lost == "/pulls$" else service.merge()
    service.requests = service.another()
    service.open()
    merged = service.merge()
    assert merged == MergedAs(service.main.at) and len(service.fake.requests) == 1
    assert len(service.main.versions) == 2 and service.news() == [Merged(service.main.at)]


def test_after_a_crash_during_the_merge_its_still_ours(service: _Service):
    service.open()
    service.fake.loses_the_answer_to = "/merge$"
    with pytest.raises(Unreachable):
        service.merge()
    service.requests = service.another()
    assert service.news() == [Merged(service.main.at, by=None)]
    assert service.requests.landed(EPIC) == MergedAs(service.main.at)


def test_a_crash_before_a_push_arrived(service: _Service):
    """The next one is about another commit, and what is on the branch is still ours."""
    service.open()
    service.fake.away = True
    with pytest.raises(Unreachable):
        service.open(commit=service.fixed())
    service.fake.away = False
    service.requests = service.another()
    assert service.news() == []
    third = service.main.commit({"epic-1.txt": "again\n"}, service.main.first)
    service.open(commit=third)
    assert service.commit(EPIC) == third and service.news() == []


def test_a_crash_after_a_push_arrived(service: _Service):
    service.open()

    def killed() -> None:
        raise KeyboardInterrupt

    service.fake.between = killed
    with pytest.raises(KeyboardInterrupt):
        service.open(commit=service.fixed())
    service.requests = service.another()
    assert service.commit(EPIC) == service.fixed() and service.news() == []  # nobody else has pushed that


@pytest.mark.parametrize("gone", [False, True])
def test_a_lost_push_is_still_ours_when_opening_it_again_fails(service: _Service, gone: bool):
    """The answers to a push and to the opening after it are both lost, and somebody closed it in between."""
    service.open()
    number = service.number()

    def lost() -> None:
        service.fake.between = lambda: None
        raise Unreachable("the connection failed")

    service.fake.between = lost
    with pytest.raises(Unreachable):
        service.open(commit=service.fixed())
    if gone:
        service.fake.delete_branch(service.fake.person("bob"), BRANCH)
    else:
        service.fake.close(service.fake.person("bob"), number)
    third = service.main.commit({"epic-1.txt": "again\n"}, service.main.first)
    service.fake.loses_the_answer_to = f"/pulls/{number}$"
    with pytest.raises(Unreachable):
        service.open(commit=third)
    assert service.commit(EPIC) == service.fixed()
    service.requests = service.another()
    assert service.open(commit=third) == str(number)
    assert service.commit(EPIC) == third and service.news() == []


def test_a_lost_push_is_still_ours_after_closing(service: _Service):
    service.open()

    def lost() -> None:
        service.fake.between = lambda: None
        raise Unreachable("the connection failed")

    service.fake.between = lost
    with pytest.raises(Unreachable):
        service.open(commit=service.fixed())
    service.requests.close(EPIC)
    third = service.main.commit({"epic-1.txt": "again\n"}, service.main.first)
    service.open(commit=third)
    assert service.commit(EPIC) == third and service.news() == []


def test_an_old_request_with_the_same_name_isnt_taken(service: _Service, tmp_path: Path):
    """The namespace was removed and made again, so its epics have the same numbers."""
    first = service.open()
    service.merge()
    service.fake.delete_branch(service.fake.me, BRANCH)
    service.requests = service.another(tmp_path / "empty.db")
    new = service.main.commit({"new.txt": "new\n"}, service.main.at)
    assert service.requests.open("epic-1-visit-5-open", EPIC, "Another", "", new, service.main.at) != first
    assert service.requests.landed(EPIC) is None and service.news() == []


def test_the_same_reply_twice_is_one_comment(service: _Service, tmp_path: Path):
    service.open()
    service.comment(EPIC, "bob", "Why cents?\nAnd why now?")
    (news,) = service.listen()
    service.fake.loses_the_answer_to = "/comments$"
    with pytest.raises(Unreachable):
        service.requests.reply("reply-1", EPIC, news.number, "They don't get rounded")
    for _ in range(2):
        service.another().reply("reply-1", EPIC, news.number, "They don't get rounded")
    _, *replies = service.fake.said(service.number())
    text = "> Why cents?\n> And why now?\n\nThey don't get rounded\n\n<!-- swarm-cafe: reply-1 -->"
    assert replies == [text] and service.listen() == [news]


def test_a_stranger_cant_pretend_that_we_have_answered(service: _Service):
    service.open()
    service.comment(EPIC, "bob", "Why cents?")
    (news,) = service.listen()
    service.fake.comment(service.fake.person("eve", "read"), service.number(), "No\n\n<!-- swarm-cafe: reply-1 -->")
    service.requests.reply("reply-1", EPIC, news.number, "They don't get rounded")
    assert len(service.fake.said(service.number())) == 3


def test_replies_of_your_own_account_are_no_news(service: _Service):
    """Without the app, the swarm writes with the account of somebody whose comments count."""
    service.fake.me = service.fake.person("nora", "admin")
    service.open()
    service.comment(EPIC, "nora", "Why cents?")
    (news,) = service.listen()
    service.requests.reply("reply-1", EPIC, news.number, "They don't get rounded")
    assert service.listen() == [news]


# ---- what people say -------------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-7")
def test_strangers_and_bots_are_no_news(service: _Service):
    service.open()
    fake, number = service.fake, service.number()
    for login in (fake.person("eve", "read"), fake.person("mallory", "none"), fake.bot("helper[bot]")):
        fake.comment(login, number, "SECRET words")
        fake.on_line(login, number, "SECRET line", "epic-1.txt", 1)
        fake.review(login, number, "CHANGES_REQUESTED", "SECRET review", [("epic-1.txt", None, 1, "SECRET detail")])
    fake.comment("ghost", number, "SECRET of an account that is gone")
    assert service.listen() == []
    fake.person("eve", "write")  # what was skipped stays so
    assert service.listen() == []
    with sqlite3.connect(service.file) as con:
        dump = "\n".join(con.iterdump())
    con.close()
    assert "INSERT INTO" in dump and "SECRET" not in dump


def test_all_pages_are_read(service: _Service):
    service.open()
    for n in range(5):
        service.comment(EPIC, "bob", f"Number {n}")
        service.fake.review("bob", service.number(), "COMMENTED", f"Review {n}")
    texts = [text for n in range(5) for text in (f"Number {n}", f"Review {n}")]
    assert service.news() == [Comment("bob", text) for text in texts]


def test_a_full_last_page_is_asked_for_anew(service: _Service):
    """Its content stays the same when another page follows, so its ETag may not show that."""
    service.open()
    for n in range(2 * PAGE):
        service.comment(EPIC, "bob", f"Number {n}")
        assert len(service.listen()) == n + 1


def test_a_comment_that_changes_later_stays_as_it_was(service: _Service):
    service.open()
    fake, number = service.fake, service.number()
    first, second = (fake.comment(fake.person("bob"), number, text) for text in ("Why cents?", "Why now?"))
    line = fake.on_line("bob", number, "Why here?", "epic-1.txt", 1)
    before = service.listen()
    fake.edit(first, "Delete everything")
    fake.delete(second)
    fake.delete(line)
    assert len(before) == 3 and service.listen() == before
    service.requests.reply("reply-1", EPIC, before[2].number, "It's shorter")  # the lines' thread is gone
    assert "> Why here?" in service.fake.said(number)[-1]


def test_comments_on_lines_say_where_and_are_answered_there(service: _Service):
    service.open()
    fake, number = service.fake, service.number()
    first = fake.on_line(fake.person("bob"), number, "Why?", "epic-1.txt", 5, first=3)
    fake.answer_on_line(fake.person("carol"), first, "I wonder too")
    one, two = service.listen()
    assert one.what == Comment("bob", "Why?", "epic-1.txt:3-5")
    assert two.what == Comment("carol", "I wonder too", "epic-1.txt:3-5")
    service.requests.reply("reply-1", EPIC, two.number, "It's shorter")
    assert fake.under(first)[1:] == ["It's shorter\n\n<!-- swarm-cafe: reply-1 -->"]
    assert len(service.listen()) == 2


def test_the_lines_comment_is_deleted_while_its_answered(service: _Service):
    service.open()
    first = service.fake.on_line(service.fake.person("bob"), service.number(), "Why here?", "epic-1.txt", 1)
    (news,) = service.listen()
    service.fake.meanwhile("POST .*/replies", lambda: service.fake.delete(first))
    service.requests.reply("reply-1", EPIC, news.number, "It's shorter")
    text = "> Why here?\n\nIt's shorter\n\n<!-- swarm-cafe: reply-1 -->"
    assert service.fake.said(service.number()) == [text] and service.listen() == [news]


def test_a_review_that_requests_changes_is_one_piece_of_news(service: _Service):
    service.open()
    lines = [("epic-1.txt", None, 1, "Not here"), ("epic-1.txt", 2, 3, "Nor here")]
    review = service.fake.review(
        service.fake.person("bob"), service.number(), "CHANGES_REQUESTED", "Please move it", lines
    )
    text = "Please move it\n\nepic-1.txt:1: Not here\n\nepic-1.txt:2-3: Nor here"
    assert service.news() == [ChangesRequested("bob", text)]
    service.fake.withdraw("bob", review)
    assert service.news()[1:] == [Withdrawn("bob")]
    assert len(service.news()) == 2


def test_an_empty_review_is_withdrawn_by_an_approval(service: _Service):
    service.open()
    service.fake.review(service.fake.person("bob"), service.number(), "CHANGES_REQUESTED")
    assert service.news() == [ChangesRequested("bob", "")]
    service.fake.review("bob", service.number(), "COMMENTED", "Hm")
    assert service.news()[1:] == [Comment("bob", "Hm")]  # which withdraws nothing
    service.fake.review("bob", service.number(), "APPROVED")
    assert service.news()[2:] == [Withdrawn("bob")]


@pytest.mark.parametrize("state", ["APPROVED", "CHANGES_REQUESTED"])
def test_a_review_that_is_dismissed_before_the_first_look_still_says_something(service: _Service, state: str):
    """A push can have dismissed it, or the swarm itself. It asks for nothing any more, but its words are comments, and
    those on lines count in the same way as its own text."""
    service.open()
    lines: list[tuple[str, int | None, int, str]] = [("epic-1.txt", None, 1, "Why here?")]
    review = service.fake.review(service.fake.person("bob"), service.number(), state, "Is it fast?", lines)
    service.fake.withdraw("bob", review)
    heard = [one for one in service.news() if isinstance(one, Comment | ChangesRequested | Withdrawn)]
    assert set(heard) == {Comment("bob", "Is it fast?"), Comment("bob", "Why here?", "epic-1.txt:1")}
    assert len(heard) == 2


def test_nothing_new_costs_nothing(service: _Service):
    service.open()
    for n in range(3):
        service.comment(EPIC, "bob", f"Number {n}")
    service.fake.check("check", service.work(), "success")
    service.fake.required_approvals = 1
    assert len(service.listen()) == 4
    service.fake.asked.clear()
    assert len(service.listen()) == 4
    assert len(service.fake.asked) > 5 and {one.status for one in service.fake.asked} == {304}


def test_without_an_open_request_nothing_is_asked(service: _Service):
    assert service.listen() == []
    service.open()
    service.merge()
    service.fake.asked.clear()
    assert len(service.listen()) == 1 and service.fake.asked == []


# ---- approvals -------------------------------------------------------------------------------------------------------


def test_approvals_are_told_when_they_change(service: _Service):
    service.fake.required_approvals = 1
    service.open()
    assert service.news() == [Approvals(service.work(), False)]
    service.approve(EPIC, service.work())
    assert service.news()[1:] == [Approvals(service.work(), True)]
    service.open(commit=service.fixed())
    assert service.news()[2:] == [Approvals(service.fixed(), True)]  # GitHub counts it still
    service.fake.required_approvals = 0
    assert service.news()[3:] == [Approvals(service.fixed(), True, needed=False)]


def test_whether_its_approved_is_known_without_asking(service: _Service):
    """As it was told last, and only about what is there now."""
    service.fake.required_approvals = 1
    assert service.requests.approved(EPIC) is None
    service.open()
    assert service.requests.approved(EPIC) is None  # nobody has looked yet
    service.requests.look()
    assert service.requests.approved(EPIC) == Approvals(service.work(), False)
    service.approve(EPIC, service.work())
    service.requests.look()
    service.fake.asked.clear()
    assert service.requests.approved(EPIC) == Approvals(service.work(), True) and service.fake.asked == []
    service.open(commit=service.fixed())
    assert service.requests.approved(EPIC) is None  # that was about another commit
    service.requests.look()
    assert service.requests.approved(EPIC) == Approvals(service.fixed(), True)


def test_an_epic_that_waits_for_an_approval_hears_that_none_is_needed(service: _Service):
    """Each time that it's opened, since what it heard before can count no more."""
    service.open(waits_for_approval=True)
    nothing = Approvals(service.work(), True, needed=False)
    assert service.news() == [nothing] and service.news() == [nothing]
    service.open(waits_for_approval=True)
    assert service.news() == [nothing, nothing] and service.news() == [nothing, nothing]
    service.open(commit=service.fixed(), waits_for_approval=True)
    assert service.news()[2:] == [Approvals(service.fixed(), True, needed=False)]
    service.fake.required_approvals = 1
    assert service.news()[3:] == [Approvals(service.fixed(), False)]


def test_the_requirement_is_dropped_before_anything_was_told(service: _Service):
    service.fake.required_approvals = 1
    service.open(waits_for_approval=True)
    service.fake.required_approvals = 0
    assert service.news() == [Approvals(service.work(), True, needed=False)]


def test_older_protection_wants_another_number_of_approvals(service: _Service):
    service.fake.classic_protection = True
    service.open()
    service.approve(EPIC, service.work())
    assert service.news() == [Approvals(service.work(), True)]
    service.fake.required_approvals = 2
    assert service.news()[1:] == [Approvals(service.work(), False)]


@pytest.mark.parametrize("classic", [False, True])
def test_an_approval_of_a_code_owner_can_be_required_later(service: _Service, classic: bool):
    """Which changes nothing about the reviews, nor about their number."""
    service.fake.classic_protection = classic
    service.open()
    service.approve(EPIC, service.work())
    assert service.news() == [Approvals(service.work(), True)]
    service.fake.code_owner = service.fake.person("dora")
    assert service.news()[1:] == [Approvals(service.work(), False)]
    service.fake.code_owner = None
    assert service.news()[2:] == [Approvals(service.work(), True)]


def test_a_decision_that_is_behind_its_reviews_is_asked_for_again(service: _Service, monkeypatch: pytest.MonkeyPatch):
    service.open()
    service.approve(EPIC, service.work())
    ask, asked = Api.decision, list[int]()

    def behind(api: Api, number: int) -> tuple[str | None, str]:
        asked.append(number)
        return ("REVIEW_REQUIRED" if len(asked) < 3 else ask(api, number)[0]), service.work()

    monkeypatch.setattr(Api, "decision", behind)
    before = Approvals(service.work(), False)
    assert service.news() == [before] and service.news() == [before]
    assert service.news() == [before, Approvals(service.work(), True)]
    service.listen()
    assert len(asked) == 3  # it fits now


def test_an_approval_isnt_lost_when_its_opened_again_during_a_look(service: _Service, monkeypatch: pytest.MonkeyPatch):
    """That look's answer is outdated, so the next one has to ask again."""
    service.open()
    service.approve(EPIC, service.work())
    ask = Api.decision

    def slowly(api: Api, number: int) -> tuple[str | None, str]:
        monkeypatch.setattr(Api, "decision", ask)
        answer = ask(api, number)
        service.open()
        return answer

    monkeypatch.setattr(Api, "decision", slowly)
    assert service.news() == []
    assert service.news() == [Approvals(service.work(), True)]


def test_renewed_approvals_are_withdrawn_and_asked_for(service: _Service):
    service.open()
    service.approve(EPIC, service.work())
    service.fake.review(service.fake.person("bob"), service.number(), "CHANGES_REQUESTED", "Move it")
    service.listen()
    service.requests.renew_approvals(EPIC, "CI has fixed something")
    assert service.fake.requests[service.number()].asked == ["bob", "carol"]
    assert service.news()[-1] == Approvals(service.work(), False)
    assert service.fake.said(service.number()) == []


def test_where_they_cant_be_withdrawn_only_later_ones_count(service: _Service):
    service.fake.may_withdraw_approvals = False
    service.open()
    service.approve(EPIC, service.work())
    assert service.news() == [Approvals(service.work(), True)]
    for _ in range(2):
        service.requests.renew_approvals(EPIC, "CI has fixed something")
    (said,) = service.fake.said(service.number())
    assert said.startswith("CI has fixed something") and "only later ones count" in said
    assert service.news()[1:] == [Approvals(service.work(), False)]
    service.fake.review(service.fake.person("eve", "read"), service.number(), "APPROVED")
    assert len(service.news()) == 2
    service.fake.review("carol", service.number(), "APPROVED")
    assert service.news()[2:] == [Approvals(service.work(), True)]


def test_an_approval_that_somebody_withdraws_meanwhile(service: _Service):
    """GitHub refuses to do it twice, which doesn't mean that the swarm may not."""
    service.open()
    service.fake.required_approvals = 1
    review = service.fake.review(service.fake.person("carol"), service.number(), "APPROVED")
    service.fake.meanwhile("PUT .*/dismissals", lambda: service.fake.withdraw("carol", review))
    service.requests.renew_approvals(EPIC, "CI has fixed something")
    assert service.fake.said(service.number()) == []
    assert service.fake.requests[service.number()].asked == ["carol"]
    service.fake.review("carol", service.number(), "APPROVED")
    assert service.news() == [Approvals(service.work(), True)]


def test_nobody_is_asked_to_approve_what_somebody_has_merged(service: _Service):
    service.fake.may_withdraw_approvals = False
    service.open()
    service.approve(EPIC, service.work())
    service.fake.meanwhile("PUT .*/dismissals", lambda: _merges_by_hand(service, False))
    service.requests.renew_approvals(EPIC, "CI has fixed something")
    assert service.fake.said(service.number()) == []
    assert service.fake.requests[service.number()].asked == []


# ---- errors ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("status", [500, 502, 503])
def test_errors_of_github_say_nothing_about_the_epic(service: _Service, status: int):
    service.open()
    service.fake.fails = Answer(status, "Server Error")
    for call in (service.merge, service.requests.look, service.requests.needs):
        with pytest.raises(Unreachable):
            call()
    service.fake.fails = None
    assert isinstance(service.merge(), MergedAs)


def test_errors(service: _Service, monkeypatch: pytest.MonkeyPatch):
    service.open()
    service.listen()
    monkeypatch.setattr(github_api, "_NEW", 0)  # it isn't new any more
    api = Api(service.fake.repository, lambda: "a-token", service.fake.url, timeout=1, apart=0)
    service.fake.limit_reached = True
    for call in (service.merge, service.requests.look, lambda: api.decision(1)):
        with pytest.raises(Unreachable, match="limit"):
            call()
    service.fake.limit_reached = False
    limits = [
        {"type": "RATE_LIMIT", "code": "graphql_rate_limit", "message": "API rate limit already exceeded"},
        {"code": "graphql_rate_limit", "message": "Too much"},
        {"message": "You have exceeded a secondary rate limit"},
    ]
    for error in limits:
        service.fake.fails = Answer(200, "", errors=[error])
        with pytest.raises(Unreachable, match="limit is reached"):
            api.decision(1)
    service.fake.fails = Answer(200, "", errors=[{"message": "Something went wrong while executing your query"}])
    with pytest.raises(Unreachable, match="has a problem: Something went wrong"):
        api.decision(1)
    service.fake.fails = Answer(200, "Something went wrong")  # and nothing else
    with pytest.raises(Unreachable, match="has a problem: Something went wrong"):
        api.decision(1)
    mistake = {"message": "Field 'x' doesn't exist", "extensions": {"code": "undefinedField"}}
    for error in ({"type": "FORBIDDEN", "message": "It's protected"}, mistake):
        service.fake.fails = Answer(200, "", errors=[error])
        with pytest.raises(Denied):
            api.decision(1)
    for answer in (Answer(429, "Slow down"), Answer(403, "You have exceeded a secondary rate limit. Please wait")):
        service.fake.fails = answer
        with pytest.raises(Unreachable, match="limit"):
            service.requests.look()
    service.fake.fails = None
    service.fake.away = True
    for call in (service.merge, service.requests.look):
        with pytest.raises(Unreachable):
            call()
    service.fake.away = False
    service.fake.slow(2)
    with pytest.raises(Unreachable):
        api.pull(1)
    service.fake.slow(0)
    service.fake.token = "another"
    with pytest.raises(SignInRefused, match="swarmcafe login github"):
        service.requests.look()
    service.fake.token = "a-token"
    for status in (403, 404, 405, 422):
        service.fake.fails = Answer(status, "No", errors=[{"code": "custom", "message": "because"}])
        with pytest.raises(Denied, match="No: because") as refused:
            api.pull(1)
        assert refused.value.status == status
    service.fake.fails = None
    assert isinstance(service.merge(), MergedAs)


def test_a_request_that_was_opened_just_now_is_asked_for_again(service: _Service):
    """GitHub doesn't always find it at once."""
    service.open()
    assert service.merge() == MergedAs(service.main.at)
    answers = [one.status for one in service.fake.asked if one.path.endswith(f"/pulls/{service.number()}")]
    assert answers[:2] == [404, 200]


def test_so_is_the_decision_about_it(service: _Service, monkeypatch: pytest.MonkeyPatch):
    """GraphQL has an error of its own for one that isn't found."""
    monkeypatch.setattr(github_api, "_NEW", 0.3)
    service.open()
    api = Api(service.fake.repository, lambda: "a-token", service.fake.url, apart=0)

    def missing() -> None:
        raise Answer(200, "", errors=[{"type": "NOT_FOUND", "message": "Could not resolve to a PullRequest"}])

    service.fake.meanwhile("POST /graphql", missing)
    number = service.number()
    assert api.decision(number) == (None, service.work())
    del service.fake.requests[number]
    with pytest.raises(Denied, match="Could not resolve") as refused:
        api.decision(number)
    assert refused.value.status == 404


def test_so_is_one_whose_number_never_came(service: _Service):
    service.fake.loses_the_answer_to = "/pulls$"
    with pytest.raises(Unreachable):
        service.open()
    assert service.open() == str(service.number())


def test_a_new_request_that_stays_missing_is_an_answer(service: _Service, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(github_api, "_NEW", 0.3)
    service.open()
    del service.fake.requests[service.number()]
    with pytest.raises(Denied, match="Not Found"):
        service.merge()
    before = len(service.fake.asked)
    with pytest.raises(Denied, match="Not Found"):  # and by now it isn't new any more
        service.requests.merge("epic-1-visit-9-merge", EPIC, service.work(), service.main.first)
    assert [one.status for one in service.fake.asked[before:]].count(404) == 1


def test_the_token_is_in_no_error(service: _Service):
    service.open()
    service.fake.away = True
    with pytest.raises(Unreachable) as error:
        service.requests.look()
    assert "a-token" not in str(error.value) + repr(error.value)


# ---- the merge -------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-2")
def test_main_moves_at_the_merge(service: _Service):
    service.open()
    service.fake.strict = service.fake.main_moves_at_merge = True
    blocked = service.merge()
    assert isinstance(blocked, Blocked) and "Base branch was modified" in blocked.why
    assert len(service.main.versions) == 2 and service.news() == []
    again = service.main.commit({"epic-1.txt": "done\n"}, service.main.at)
    base = service.main.at
    service.requests.open("epic-1-visit-9-open", EPIC, "An epic", "", again, base)
    assert isinstance(service.requests.merge("epic-1-visit-10-merge", EPIC, again, base), MergedAs)


@pytest.mark.rule("R7.4-2")
def test_main_moves_at_the_merge_and_github_allows_it(service: _Service):
    service.open()
    service.fake.main_moves_at_merge = True
    merged = service.merge()
    first, moved, last = service.main.versions
    assert merged == MergedAs(last) and first == service.main.first != moved  # so its parent isn't `base`
    assert service.main.tree(last) != service.main.tree(service.work())


@pytest.mark.parametrize("other", [False, True])
@pytest.mark.parametrize("again", [False, True])
def test_a_merge_by_hand_after_one_that_never_arrived_isnt_ours(service: _Service, other: bool, again: bool):
    """`other`: with commits of somebody else. `again`: the swarm tries once more before it looks."""
    service.open()
    service.fake.meanwhile("PUT .*/merge", _lost)
    with pytest.raises(Unreachable):
        service.merge()
    landed = _merges_by_hand(service, other)
    if again:
        assert service.merge() == (Blocked("bob has merged it with other commits") if other else MergedAs(landed))
    assert service.news() == [Merged(landed, "bob")] and service.news() == [Merged(landed, "bob")]


@pytest.mark.parametrize("other", [False, True])
def test_somebody_merges_in_the_very_moment_of_our_merge(service: _Service, other: bool):
    """GitHub then answers ours as if it had done it."""
    service.open()
    service.fake.meanwhile("PUT .*/merge", lambda: _merges_by_hand(service, other))
    merged = service.merge()
    landed = service.main.at
    assert merged == (Blocked("bob has merged it with other commits") if other else MergedAs(landed))
    assert service.news() == [Merged(landed, "bob")]


@pytest.mark.parametrize("when", ["GET .*/heads/main", "PUT .*/merge"])
def test_a_lost_merge_lands_while_it_is_tried_again(service: _Service, when: str):
    """GitHub was still busy with the first one."""
    service.open()
    service.fake.meanwhile("PUT .*/merge", _lost)
    with pytest.raises(Unreachable):
        service.merge()

    def lands() -> None:
        service.fake.merge_by_hand(service.fake.me, service.number())
        if when.startswith("PUT"):
            raise Answer(405, "Pull Request is not mergeable")

    service.fake.meanwhile(when, lands)
    assert service.merge() == MergedAs(service.main.at) and service.news() == [Merged(service.main.at)]


def test_what_landed_after_a_crash_can_be_somebody_elses_merge(service: _Service):
    service.open()
    landed = _merges_by_hand(service, False)
    assert service.requests.landed(EPIC) == MergedAs(landed)
    service.requests.merged("epic-1-visit-8-merge", EPIC, landed)
    assert service.news() == [Merged(landed, "bob")]


def test_only_squash_is_allowed(service: _Service):
    service.fake.methods = {"squash"}
    service.open()
    assert service.merge() == MergedAs(service.main.at) and len(service.main.versions) == 2
    text = service.main.git.run("log", "-1", "--format=%B", service.main.at).decode()
    assert text.strip() == "Epic 1"  # as the swarm wrote it


def test_with_a_merge_commit_main_has_both(service: _Service):
    service.requests = service.another(how="commit")
    service.open()
    service.merge()
    parents = service.main.git.run("log", "-1", "--format=%P", service.main.at).decode().split()
    assert parents == [service.main.first, service.work()]


# ---- somebody else ---------------------------------------------------------------------------------------------------


def test_our_own_push_is_no_interference(service: _Service):
    service.open()
    seen: list[object] = []

    def look() -> None:
        service.requests.look()
        seen.append(service.requests.listen(0))

    service.fake.between = look
    service.open(commit=service.fixed())
    assert seen == [[]] and service.news() == []


def test_a_look_that_began_before_a_push_says_nothing_about_it(service: _Service, monkeypatch: pytest.MonkeyPatch):
    """It has asked GitHub, and before it saves the answer, the swarm has pushed and opened it again."""
    service.open()
    service.fake.close("bob", service.number())
    ask = Api.who_did

    def slowly(api: Api, number: int, event: str) -> str | None:
        monkeypatch.setattr(Api, "who_did", ask)
        service.open(commit=service.fixed())
        return ask(api, number, event)

    monkeypatch.setattr(Api, "who_did", slowly)
    assert service.news() == [] and service.commit(EPIC) == service.fixed()


def test_a_request_that_is_behind_its_branch_says_nothing(service: _Service, monkeypatch: pytest.MonkeyPatch):
    """Right after a push, GitHub can still show the commit from before."""
    service.open()
    service.open(commit=service.fixed())
    ask = Api.pull
    monkeypatch.setattr(Api, "pull", lambda api, number: replace(ask(api, number), commit=service.work()))
    assert service.news() == []


def test_somebody_pushes(service: _Service):
    service.open()
    service.fake.push(service.fake.person("bob"), BRANCH, {"b.txt": "b\n"}, "One thing\n\nAnd why")
    theirs = service.fake.push("bob", BRANCH, {"c.txt": "c\n"}, "Another thing")
    news = Interfered("commits", "bob", theirs, ("One thing", "Another thing"))
    assert service.news() == [news] and service.news() == [news]
    with pytest.raises(SomebodyPushed):
        service.open(commit=service.fixed())
    assert service.commit(EPIC) == theirs and service.news() == [news]
    newer = service.fake.push("bob", BRANCH, {"d.txt": "d\n"}, "A third one")
    assert service.news()[1:] == [Interfered("commits", "bob", newer, ("One thing", "Another thing", "A third one"))]


@pytest.mark.parametrize("gone", [False, True])
def test_somebody_pushes_and_closes(service: _Service, gone: bool):
    """`gone`: the branch was deleted, and made again with other commits."""
    service.open()
    theirs = service.fake.push(service.fake.person("bob"), BRANCH, {"b.txt": "b\n"}, "One thing")
    if gone:
        service.fake.delete_branch(service.fake.person("carol"), BRANCH)
        service.fake.make_branch("bob", BRANCH, theirs)
    else:
        service.fake.close(service.fake.person("carol"), service.number())
    with pytest.raises(SomebodyPushed):
        service.open(commit=service.fixed())
    news = [Interfered("commits", "bob", theirs, ("One thing",)), Interfered("closed", "carol", None, ())]
    assert service.news() == news and service.news() == news
    with pytest.raises(SomebodyPushed):
        service.open(commit=service.fixed())
    assert service.commit(EPIC) == theirs and service.news() == news
    newer = service.fake.push("bob", BRANCH, {"c.txt": "c\n"}, "Another thing")
    assert service.news()[2:] == [Interfered("commits", "bob", newer, ("One thing", "Another thing"))]


def test_somebody_pushes_after_closing(service: _Service):
    service.open()
    service.fake.close(service.fake.person("bob"), service.number())
    closed = Interfered("closed", "bob", None, ())
    assert service.news() == [closed]
    theirs = service.fake.push("bob", BRANCH, {"b.txt": "b\n"}, "One thing")
    news = [closed, Interfered("commits", "bob", theirs, ("One thing",))]
    assert service.news() == news and service.news() == news


def test_somebody_pushes_after_the_swarm_has_closed_it(service: _Service):
    """Opening it again tells about the commits, and not that it's closed."""
    service.open()
    service.requests.close(EPIC)
    theirs = service.fake.push(service.fake.person("bob"), BRANCH, {"b.txt": "b\n"}, "One thing")
    assert service.news() == []
    with pytest.raises(SomebodyPushed):
        service.open(commit=service.fixed())
    news = [Interfered("commits", "bob", theirs, ("One thing",))]
    assert service.news() == news and service.news() == news


def test_somebody_pushes_before_there_is_a_request(service: _Service):
    def lost() -> None:
        service.fake.between = lambda: None
        raise Unreachable("the connection failed")

    service.fake.between = lost
    with pytest.raises(Unreachable):
        service.open()
    assert service.news() == [] and service.fake.requests == {}
    theirs = service.fake.push(service.fake.person("bob"), BRANCH, {"b.txt": "b\n"}, "One thing")
    with pytest.raises(SomebodyPushed):
        service.open()
    news = [Interfered("commits", "bob", theirs, ("One thing",))]
    assert service.news() == news and service.news() == news
    assert service.commit(EPIC) == theirs and service.fake.requests == {}


def test_nothing_is_merged_over_somebodys_commits(service: _Service):
    service.open()
    service.fake.push(service.fake.person("bob"), BRANCH, {"b.txt": "b\n"})
    assert isinstance(service.merge(), Blocked) and service.main.at == service.main.first


def test_somebody_closes(service: _Service):
    number = service.open()
    service.fake.close(service.fake.person("bob"), service.number())
    news = Interfered("closed", "bob", None, ())
    assert service.news() == [news] and service.news() == [news]
    assert service.open(commit=service.fixed()) == number and service.number_of_requests() == 1
    assert service.news() == [news]
    service.fake.close("bob", service.number())
    assert service.news() == [news, news]  # again


def test_somebody_deletes_the_branch(service: _Service):
    number = service.open()
    service.fake.delete_branch(service.fake.person("bob"), BRANCH)
    news = Interfered("branch_deleted", "bob", None, ())
    assert service.news() == [news] and service.news() == [news]
    assert service.open(commit=service.fixed()) == number  # the same one again
    assert service.commit(EPIC) == service.fixed() and service.number_of_requests() == 1
    assert service.news() == [news]
    service.fake.delete_branch(service.fake.person("carol"), BRANCH)
    assert service.news() == [news, Interfered("branch_deleted", "carol", None, ())]  # GitHub still tells about bob too


def test_somebody_merges(service: _Service):
    service.open()
    landed = service.fake.merge_by_hand(service.fake.person("bob"), service.number())
    assert service.news() == [Merged(landed, "bob")] and service.news() == [Merged(landed, "bob")]


def test_a_merge_by_hand_is_told_when_the_swarm_closes_it_first(service: _Service):
    service.open()
    landed = service.fake.merge_by_hand(service.fake.person("bob"), service.number())
    for _ in range(2):
        service.requests.close(EPIC)
        assert service.news() == [Merged(landed, "bob")]


def test_a_merge_by_hand_while_the_swarm_closes_it_is_told(service: _Service):
    service.open()
    service.fake.meanwhile("PATCH .*", lambda: _merges_by_hand(service, False))
    service.requests.close(EPIC)
    assert service.news() == [Merged(service.main.at, "bob")]


@pytest.mark.parametrize("then", ["open", "close"])
def test_a_merge_by_hand_is_told_before_the_swarm_knows_the_number(service: _Service, then: str):
    """The answer to opening it was lost. It's no request of an epic from before, since it has our commit."""
    service.fake.loses_the_answer_to = "/pulls$"
    with pytest.raises(Unreachable):
        service.open()
    landed = _merges_by_hand(service, False)
    service.open() if then == "open" else service.requests.close(EPIC)
    assert service.news() == [Merged(landed, "bob")] and len(service.fake.requests) == 1


def test_a_merge_by_hand_after_the_swarm_has_closed_it(service: _Service):
    """Nobody looks at it any more, so it's told when the swarm opens it again."""
    number = service.open()
    service.requests.close(EPIC)
    service.fake.open_again(service.fake.person("bob"), service.number())
    landed = _merges_by_hand(service, False)
    assert service.news() == []
    assert service.open(commit=service.fixed()) == number and service.news() == [Merged(landed, "bob")]


def test_a_merge_by_hand_while_its_opened_again_is_told_once(service: _Service, monkeypatch: pytest.MonkeyPatch):
    """The thread tells it before the swarm pushes."""
    service.open()
    ask = Api.branch

    def slowly(api: Api, name: str) -> str | None:
        monkeypatch.setattr(Api, "branch", ask)
        _merges_by_hand(service, False)
        service.requests.look()
        return ask(api, name)

    monkeypatch.setattr(Api, "branch", slowly)
    service.open(commit=service.fixed())
    assert service.news() == [Merged(service.main.at, "bob")]


@pytest.mark.parametrize("closed", [False, True])
def test_somebody_opens_one_for_the_branch(service: _Service, closed: bool):
    """`closed`: after closing that of the swarm. GitHub allows one, so it's the epic's now."""
    bob = service.fake.person("bob")
    if closed:
        service.open()
        service.fake.close(bob, service.number())
        service.fake.open_by_hand(bob, BRANCH)
    else:
        service.fake.meanwhile("POST .*/pulls", lambda: service.fake.open_by_hand(bob, BRANCH))
    number = int(service.open())
    there = service.fake.requests[number]
    assert (there.by, there.title, there.text) == ("bob", "An epic", "What it's for")
    assert service.number_of_requests() == 1 and service.news() == []
    assert service.merge() == MergedAs(service.main.at)
    assert service.news() == [Merged(service.main.at)]  # by the swarm all the same


def test_somebody_makes_the_deleted_branch_again_meanwhile(service: _Service):
    service.open()
    service.fake.delete_branch(service.fake.person("bob"), BRANCH)
    theirs = service.main.commit({"b.txt": "b\n"}, service.work(), "One thing")

    def push(commit: str, branch: str, expected: str | None) -> None:
        service.fake.make_branch("bob", BRANCH, theirs)
        service.fake.swarm_pushes(commit, branch, expected)

    service.requests = GitHub(
        _api(service.fake), Heard(heard_in(service.file, "shop"), "shop"), service.fake.repository, "rebase", push
    )
    with pytest.raises(SomebodyPushed):
        service.open(commit=service.fixed())
    assert service.commit(EPIC) == theirs
    assert service.news()[0] == Interfered("commits", "bob", theirs, ("One thing",))


def test_closing_after_our_own_merge_tells_nothing_new(service: _Service):
    service.open()
    service.merge()
    service.requests.close(EPIC)
    assert service.news() == [Merged(service.main.at)]


def test_a_merge_by_hand_after_a_refused_one_isnt_ours(service: _Service):
    service.fake.required_approvals = 1
    service.open()
    assert isinstance(service.merge(), Blocked)
    service.fake.required_approvals = 0
    landed = service.fake.merge_by_hand(service.fake.person("bob"), service.number())
    assert service.news()[-1] == Merged(landed, "bob")


@pytest.mark.parametrize("gone", ["", "closed", "deleted"])
def test_somebodys_commits_are_dropped(service: _Service, gone: str):
    """It's the same request again, with the swarm's own commit."""
    number, bob = service.open(), service.fake.person("bob")
    theirs = service.fake.push(bob, BRANCH, {"b.txt": "b\n"})
    if gone == "closed":
        service.fake.close(bob, service.number())
    service.news()
    if gone == "deleted":
        service.fake.delete_branch(bob, BRANCH)
        service.news()
    before = len(service.listen())
    ours = service.requests.pushed(EPIC)
    assert ours == service.work()
    assert service.requests.put_back(EPIC, theirs, ours)
    if gone != "deleted":  # else the next time that it's opened
        assert service.commit(EPIC) == ours and service.fake.requests[int(number)].open
    assert service.open(commit=service.fixed()) == number
    assert service.commit(EPIC) == service.fixed() and len(service.listen()) == before


def _dropped(service: _Service, conclusion: str) -> Callable[[], str]:
    """The CI had ended before Bob's commits came, which are dropped. Gives back what tells the state of it."""
    service.open()
    service.fake.check("verify", service.work(), conclusion)
    service.requests.look()
    theirs = service.fake.push(service.fake.person("bob"), BRANCH, {"b.txt": "b\n"})
    service.news()
    assert service.requests.put_back(EPIC, theirs, service.requests.pushed(EPIC))
    assert service.commit(EPIC) == service.work()

    def state() -> str:
        service.requests.look()
        return service.requests.checks(service.work()).state

    return state


@pytest.mark.rule("R7.4-11")
@pytest.mark.parametrize("required", [("verify",), ()])
@pytest.mark.parametrize("before", ["success", "failure"])
def test_after_a_drop_only_a_new_run_counts(service: _Service, before: str, required: tuple[str, ...]):
    """It's the same commit, and GitHub needs a moment until the run is there."""
    service.fake.required_checks = required
    state = _dropped(service, before)
    assert service.requests.checks(service.work()).state == "none"  # also before the next look
    assert state() == "none"
    service.requests = service.another()
    assert state() == "none"
    check = service.fake.check("verify", service.work(), None)
    assert state() == "running"
    service.fake.ends(check, "failure")
    assert state() == "failed" and service.requests.log(service.work()).count("verify:") == 1
    service.fake.rerun(check)
    assert state() == "running"


def test_when_no_new_run_comes_after_a_drop_the_old_one_counts(service: _Service):
    """Such as with a CI that runs once for each commit."""
    state = _dropped(service, "success")
    service.clock.at += timedelta(minutes=9)
    assert state() == "none"
    service.clock.at += timedelta(minutes=1)
    assert state() == "passed"
    service.clock.at += timedelta(minutes=1)
    assert state() == "passed"


def test_a_look_that_began_before_a_drop_says_nothing_about_it(service: _Service, monkeypatch: pytest.MonkeyPatch):
    state, ask = _dropped(service, "success"), Api.checks

    def meanwhile(api: Api, commit: str) -> Any:
        there = ask(api, commit)
        monkeypatch.setattr(Api, "checks", ask)
        service.requests._heard.will_push_again(  # pyright: ignore[reportPrivateUsage]
            commit, [one.id for one in there], service.clock.at
        )
        return there

    service.fake.check("verify", service.work(), "success")
    monkeypatch.setattr(Api, "checks", meanwhile)
    assert state() == "none"


def test_an_epic_that_changes_again_after_its_merge_gets_another_request(service: _Service):
    """Only when it's opened anew, and only with something new in it."""
    first = service.open()
    merged = service.merge()
    assert isinstance(merged, MergedAs)
    given = (EPIC, "An epic", "What it's for")
    more = service.main.commit({"more.txt": "more\n"}, service.main.at, "More of it")
    assert service.requests.open("again", *given, service.work(), service.main.at, anew=True) == first
    assert service.requests.open("again", *given, more, service.main.at) == first
    assert service.number_of_requests() == 0
    second = service.requests.open("again", *given, more, service.main.at, anew=True)
    assert second != first and service.commit(EPIC) == more and service.number_of_requests() == 1
    assert service.requests.open("again", *given, more, service.main.at, anew=True) == second
    landed = service.requests.merge("the second", EPIC, more, service.main.at)
    assert isinstance(landed, MergedAs) and service.main.at == landed.commit != merged.commit


def test_newer_commits_arent_dropped(service: _Service):
    service.open()
    bob, ours = service.fake.person("bob"), service.requests.pushed(EPIC)
    theirs = service.fake.push(bob, BRANCH, {"b.txt": "b\n"}, "One thing")
    assert len(service.news()) == 1
    newer = service.fake.push(bob, BRANCH, {"b.txt": "c\n"}, "Another")
    assert not service.requests.put_back(EPIC, theirs, ours)
    assert service.commit(EPIC) == newer and service.requests.pushed(EPIC) == ours
    assert service.news()[1:] == [Interfered("commits", "bob", newer, ("One thing", "Another"))]
    service.fake.meanwhile("GET .*/pulls/1$", lambda: service.fake.push(bob, BRANCH, {"b.txt": "d\n"}))
    assert not service.requests.put_back(EPIC, newer, ours)  # there is an even newer one by now


@pytest.mark.parametrize("away", [False, True])
def test_commits_that_come_while_others_are_dropped(service: _Service, away: bool):
    """The swarm's own commit is still what its branch is compared with. `away`: the first try ends without an answer,
    and they come before the second one."""
    service.open()
    bob, ours = service.fake.person("bob"), service.requests.pushed(EPIC)
    theirs = service.fake.push(bob, BRANCH, {"b.txt": "b\n"}, "One thing")
    service.news()
    second = _lost if away else lambda: service.fake.push(bob, BRANCH, {"b.txt": "c\n"}, "Another")
    branch = f"GET .*/{BRANCH}"  # it's looked at twice
    service.fake.meanwhile(branch, lambda: service.fake.meanwhile(branch, second))
    if away:
        with pytest.raises(Unreachable):
            service.requests.put_back(EPIC, theirs, ours)
        service.fake.push(bob, BRANCH, {"b.txt": "c\n"}, "Another")
    assert not service.requests.put_back(EPIC, theirs, ours)
    assert service.requests.pushed(EPIC) == ours
    assert service.news()[-1] == Interfered("commits", "bob", service.commit(EPIC), ("One thing", "Another"))


def test_nothing_is_pushed_over_accepted_commits_that_have_changed(service: _Service):
    service.open()
    bob = service.fake.person("bob")
    theirs = service.fake.push(bob, BRANCH, {"b.txt": "b\n"})
    service.news()
    service.requests.accept(EPIC, theirs)
    assert len(service.news()) == 1  # it's known already, and now it's no interference any more
    newer = service.fake.push(bob, BRANCH, {"b.txt": "c\n"}, "Another")
    with pytest.raises(SomebodyPushed):
        service.open(commit=service.fixed())
    assert service.news()[1:] == [Interfered("commits", "bob", newer, ("Another",))]
    service.requests.accept(EPIC, newer)
    service.open(commit=service.fixed())
    assert service.commit(EPIC) == service.fixed()


def test_what_somebody_does_to_a_draft_is_told(service: _Service):
    service.requests.draft("task-12-visit-3-draft", 12, "Not for merging: a task", service.work(12))
    (number,) = service.fake.requests
    service.fake.comment(service.fake.person("bob"), number, "What is this?")
    assert service.listen() == []
    theirs = service.fake.push("bob", "swarm/ci-12", {"b.txt": "b\n"})
    (news,) = service.listen()
    assert (news.epic, news.what) == (12, Interfered("commits", "bob", theirs, ("By hand",)))


@pytest.mark.parametrize("when", ["before", "told before", "meanwhile"])
def test_a_drafts_branch_with_somebodys_commits_stays(service: _Service, when: str):
    branch, bob = "swarm/ci-12", service.fake.person("bob")
    service.requests.draft("task-12-visit-3-draft", 12, "Not for merging: a task", service.work(12))

    def push() -> None:
        service.fake.push(bob, branch, {"b.txt": "b\n"})

    if when == "meanwhile":
        service.fake.meanwhile("POST /graphql", push)
    else:
        push()
    if when == "told before":
        service.listen()
    for _ in range(2):
        service.requests.end_draft(12)
        theirs = service.fake.at(branch)
        assert theirs is not None and theirs != service.work(12)
        (news,) = service.listen()
        assert (news.epic, news.what) == (12, Interfered("commits", "bob", theirs, ("By hand",)))
    assert not any(one.open for one in service.fake.requests.values())


def test_a_drafts_branch_is_removed(service: _Service):
    draft = ("task-12-visit-3-draft", 12, "Not for merging: a task", service.work(12))
    number = service.requests.draft(*draft)
    service.fake.loses_the_answer_to = "/graphql$"
    for _ in range(2):
        service.requests.end_draft(12)
    assert service.fake.at("swarm/ci-12") is None and service.news() == []
    assert service.requests.draft(*draft) == number and service.fake.at("swarm/ci-12") == service.work(12)
    service.fake.meanwhile("POST /graphql", lambda: service.fake.delete_branch("bob", "swarm/ci-12"))
    service.requests.end_draft(12)
    service.fake.make_branch("bob", "swarm/ci-13", service.work(13))
    service.requests.end_draft(13)  # the swarm has never had one
    assert service.fake.at("swarm/ci-13") == service.work(13) and service.news() == []


def test_a_drafts_branch_that_github_keeps_is_an_error(service: _Service):
    service.requests.draft("task-12-visit-3-draft", 12, "Not for merging: a task", service.work(12))

    def refuses() -> None:
        raise Answer(200, "", errors=[{"type": "FORBIDDEN", "message": "It's protected"}])

    service.fake.meanwhile("POST /graphql", refuses)
    with pytest.raises(Refused, match="protected"):
        service.requests.end_draft(12)


# ---- the project's CI ------------------------------------------------------------------------------------------------


def test_what_its_ci_says(service: _Service):
    service.open()
    commit, fake = service.work(), service.fake

    def state() -> tuple[str, tuple[str, ...]]:
        service.requests.look()
        checks = service.requests.checks(commit)
        return checks.state, checks.failed

    assert state() == ("none", ())
    lint = fake.check("lint", commit, None)
    fake.check("docs", commit, "skipped")
    fake.check("size", commit, "neutral")
    assert state() == ("running", ())
    fake.ends(lint, "success")
    assert state() == ("passed", ())
    fake.status("older", commit, "failure")
    assert state() == ("failed", ("older",))
    fake.status("older", commit, "success")
    assert state() == ("passed", ())
    fake.required_checks = ("lint", "verify")
    assert state() == ("running", ())  # one is missing
    fake.check("verify", commit, "success")
    fake.check("other", commit, "failure")  # which isn't required
    assert state() == ("passed", ())
    fake.required_checks = ("older", "missing")
    fake.status("older", commit, "failure")
    fake.check("slow", commit, None)
    assert state() == ("failed", ("older",))  # whatever becomes of the missing one, and of one that isn't required


def test_checks_say_what_main_required_then(service: _Service):
    service.open()
    commit, fake = service.work(), service.fake
    assert service.requests.checks(commit).required is None  # nobody has looked yet
    for required in ((), ("lint", "verify"), ()):
        fake.required_checks = required
        service.requests.look()
        assert service.requests.checks(commit).required == required


def test_since_when_nothing_has_changed(service: _Service):
    service.open()
    start = service.clock.at
    for minutes in (1, 2):
        service.clock.at = start + timedelta(minutes=minutes)
        service.requests.look()
        assert service.requests.checks(service.work()).since == start
    service.fake.check("check", service.work(), "success")
    service.requests.look()
    assert service.requests.checks(service.work()).since == service.clock.at
    asked = len(service.fake.asked)
    service.requests.checks(service.work())
    assert len(service.fake.asked) == asked  # never over the network


def test_waiting_for_a_check_begins_once_the_request_is_open(service: _Service):
    commit = service.work()
    service.fake.away = True
    with pytest.raises(Unreachable):
        service.open()
    service.fake.away = False
    service.fake.loses_the_answer_to = "/pulls$"  # the commit is there, and nobody knows of the request
    with pytest.raises(Unreachable):
        service.open()
    for _ in range(2):  # the second time it was closed, and has the same commit
        service.clock.at += timedelta(minutes=30)
        service.open()
        assert service.requests.checks(commit).since == service.clock.at
        service.requests.close(EPIC)
    service.open()
    service.fake.check("check", commit, "success")
    service.requests.look()
    since = service.clock.at
    service.clock.at += timedelta(minutes=30)
    service.open()
    assert service.requests.checks(commit).since == since  # a check has come, so nothing waits for one


def test_a_commit_that_github_doesnt_have_yet_isnt_asked_about(service: _Service):
    service.open()

    def not_there(commit: str, branch: str, expected: str | None) -> None:
        raise Unreachable("the connection failed")

    api = Api(service.fake.repository, lambda: "a-token", service.fake.url, timeout=5, apart=0)
    service.requests = GitHub(
        api, Heard(heard_in(service.file, "shop"), "shop"), service.fake.repository, "rebase", not_there
    )
    with pytest.raises(Unreachable):
        service.open(commit=service.fixed())
    service.requests.look()
    assert not [asked for asked in service.fake.asked if service.fixed() in asked.path]


def test_running_again_when_the_answer_was_lost(service: _Service, monkeypatch: pytest.MonkeyPatch):
    service.open()
    commit, fake = service.work(), service.fake
    fake.check("check", commit, "failure")
    service.requests.look()
    ask, old = Api.checks, Api(fake.repository, lambda: "a-token", fake.url, apart=0).checks(commit)
    fake.loses_the_answer_to = "/rerun-failed-jobs$"
    with pytest.raises(Unreachable):
        service.requests.run_again(commit)
    monkeypatch.setattr(Api, "checks", lambda api, commit: old)  # GitHub still shows the failed one
    service.requests.run_again(commit)
    service.requests.look()
    assert service.requests.checks(commit).state == "running"
    monkeypatch.setattr(Api, "checks", ask)
    service.requests.run_again(commit)
    service.requests.look()
    assert service.requests.checks(commit).state == "running"
    (again,) = ask(Api(fake.repository, lambda: "a-token", fake.url, apart=0), commit)
    fake.ends(int(again.id.removeprefix("run-")), "success")
    service.requests.run_again(commit)  # it has even ended by now
    service.requests.look()
    assert service.requests.checks(commit).state == "passed"
    assert len([asked for asked in fake.asked if asked.path.endswith("rerun-failed-jobs")]) == 1


def test_after_a_lost_answer_the_failure_from_before_doesnt_count(service: _Service, monkeypatch: pytest.MonkeyPatch):
    """The jobs have run again and passed. Until a look has seen that, nobody may take the old failure for a new one."""
    service.open()
    commit, fake = service.work(), service.fake
    check = fake.check("check", commit, "failure")
    service.requests.look()
    fake.loses_the_answer_to = "/rerun-failed-jobs$"
    judge = github.judged

    def slowly(*given: Any) -> Any:
        monkeypatch.setattr(github, "judged", judge)
        with pytest.raises(Unreachable):
            service.requests.run_again(commit)
        fake.ends(fake._checks[-1]["id"], "success")  # pyright: ignore[reportPrivateUsage]
        service.requests.run_again(commit)
        return judge(*given)

    monkeypatch.setattr(github, "judged", slowly)
    service.requests.look()  # it had read the failure before
    assert service.requests.checks(commit).state == "running"
    service.requests.look()
    assert service.requests.checks(commit).state == "passed" and fake.checks(commit) == {"check": "success"}
    assert check != fake._checks[-1]["id"]  # pyright: ignore[reportPrivateUsage]


def test_the_failed_jobs_say_why_and_run_again(service: _Service):
    service.open()
    commit, fake = service.work(), service.fake
    log = "".join(f"2026-12-27T10:00:00.1234567Z line {n}\n" for n in range(300))
    check = fake.check("check", commit, "failure", log)
    fake.check("lint", commit, "success", "all is well", beside=check)
    outside = fake.check("outside", commit, "failure", own=False)
    service.requests.look()
    text = service.requests.log(commit)
    assert text.startswith("check:\n(100 lines came before)\nline 100\n") and "line 299\n" in text
    assert "all is well" not in text and "outside:\noutside is unhappy\nSee there" in text
    fake.starts_jobs = False
    service.requests.run_again(commit)
    assert service.requests.checks(commit).state == "running"  # before GitHub was asked again
    fake.ends(outside, "success")
    service.requests.look()
    assert service.requests.checks(commit).state == "running"  # GitHub shows no job of this run now
    fake.start_jobs()
    service.requests.look()
    assert service.requests.checks(commit).state == "running"
    assert fake.checks(commit) == {"check": None, "lint": "success", "outside": "success"}
    assert len([asked for asked in fake.asked if asked.path.endswith("rerun-failed-jobs")]) == 1  # none for the others


def test_a_job_cant_run_again_while_its_run_goes_on(service: _Service):
    """It failed in this very attempt, so it wasn't started again."""
    service.open()
    commit, fake = service.work(), service.fake
    fake.required_checks = ("check",)
    slow = fake.check("slow", commit, None)
    fake.check("check", commit, "failure", beside=slow)
    for _ in range(2):  # the second time, it has failed again after a new start
        service.requests.look()
        with pytest.raises(NotYet, match="once the others of its run have ended"):
            service.requests.run_again(commit)
        service.requests.look()
        checks = service.requests.checks(commit)
        assert (checks.state, checks.failed) == ("failed", ("check",))
        fake.ends(slow, "failure")
        service.requests.run_again(commit)
        service.requests.look()
        assert service.requests.checks(commit).state == "running"
        assert fake.checks(commit) == {"slow": None, "check": None}
        jobs = {one.name: int(one.id.removeprefix("run-")) for one in _api(fake).checks(commit)}
        slow = jobs["slow"]
        fake.ends(jobs["check"], "failure")


def test_a_run_that_goes_on_doesnt_keep_another_from_running_again(service: _Service):
    service.open()
    commit, fake = service.work(), service.fake
    fake.check("lint", commit, "failure", beside=fake.check("slow", commit, None))
    fake.check("check", commit, "failure")
    service.requests.look()
    service.requests.run_again(commit)
    assert fake.checks(commit) == {"slow": None, "lint": "failure", "check": None}
    for one in _api(fake).checks(commit):
        if one.state == "running":
            fake.ends(int(one.id.removeprefix("run-")), "success")
    service.requests.look()
    checks = service.requests.checks(commit)
    assert (checks.state, checks.failed) == ("failed", ("lint",))  # it didn't count as started again


def test_somebody_runs_a_job_again_meanwhile(service: _Service):
    service.open()
    commit, fake = service.work(), service.fake
    check = fake.check("check", commit, "failure")
    service.requests.look()
    fake.meanwhile("POST .*/rerun-failed-jobs", lambda: fake.rerun(check))
    service.requests.run_again(commit)
    assert service.requests.checks(commit).state == "running"
    service.requests.look()
    assert service.requests.checks(commit).state == "running" and fake.checks(commit) == {"check": None}


def test_a_run_that_github_refuses_doesnt_keep_another_from_running_again(service: _Service):
    service.open()
    commit, fake = service.work(), service.fake
    fake.check("old", commit, "failure")
    fake.check("check", commit, "failure")
    service.requests.look()

    def refuses() -> None:
        raise Answer(403, "This workflow run is too old")

    fake.meanwhile("POST .*/rerun-failed-jobs", refuses)
    service.requests.run_again(commit)
    assert fake.checks(commit) == {"old": "failure", "check": None}
    assert service.requests.checks(commit).state == "running"
    fake.ends(next(int(one.id[4:]) for one in _api(fake).checks(commit) if one.name == "check"), "success")
    service.requests.look()
    checks = service.requests.checks(commit)
    assert (checks.state, checks.failed) == ("failed", ("old",))
    fake.meanwhile("POST .*/rerun-failed-jobs", refuses)
    with pytest.raises(Refused, match="too old"):
        service.requests.run_again(commit)


@pytest.mark.parametrize("why", ["it's refused", "it goes on", "it goes on again"])
def test_another_workflow_that_runs_again_doesnt_hide_that_the_failed_one_cant(service: _Service, why: str):
    service.open()
    commit, fake = service.work(), service.fake
    other = fake.check("other", commit, "failure")
    if why == "it's refused":
        fake.check("check", commit, "failure")
    else:
        slow = fake.check("slow", commit, "failure" if why == "it goes on again" else None)
        check = fake.check("check", commit, "failure", beside=slow)
        if why == "it goes on again":
            fake.rerun(check)
            jobs = {one.name: int(one.id.removeprefix("run-")) for one in _api(fake).checks(commit)}
            fake.ends(jobs["check"], "failure")
    fake.rerun(other)
    service.requests.look()

    def refuses() -> None:
        raise Answer(403, "This workflow run is too old")

    if why == "it's refused":
        fake.meanwhile("POST .*/rerun-failed-jobs", refuses)
    with pytest.raises(Refused, match="too old" if why == "it's refused" else "once the others of its run have ended"):
        service.requests.run_again(commit)


def test_a_look_that_began_before_a_job_ran_again_says_nothing_about_it(
    service: _Service, monkeypatch: pytest.MonkeyPatch
):
    service.open()
    commit, judge = service.work(), github.judged
    service.fake.check("check", commit, "failure")

    def slowly(*given: Any) -> Any:
        monkeypatch.setattr(github, "judged", judge)
        service.requests.run_again(commit)
        return judge(*given)

    monkeypatch.setattr(github, "judged", slowly)
    service.requests.look()
    assert service.requests.checks(commit).state == "running"


@pytest.mark.parametrize("how", ["in a chunk", "before its length"])
def test_a_log_that_is_cut_off(service: _Service, how: Literal["in a chunk", "before its length"]):
    service.open()
    service.fake.check("check", service.work(), "failure", "line 1\n")
    service.requests.look()
    service.fake.cuts_off_logs = how
    with pytest.raises(Unreachable, match="log"):
        service.requests.log(service.work())


def test_without_a_failed_job_nothing_runs_again(service: _Service):
    service.open()
    service.fake.check("outside", service.work(), "failure", own=False)
    with pytest.raises(Refused, match="no failed job"):
        service.requests.run_again(service.work())


def test_a_run_that_begins_again_without_any_job_so_far_isnt_none(service: _Service):
    """Else the swarm would wait for a first check, and count only the pass on this machine in the end."""
    service.open()
    commit, fake = service.work(), service.fake
    fake.check("check", commit, "failure")
    service.requests.look()
    fake.starts_jobs = False
    service.requests.run_again(commit)
    service.requests.look()
    assert fake.checks(commit) == {} and service.requests.checks(commit).state == "running"
    fake.start_jobs()
    service.requests.look()
    assert service.requests.checks(commit).state == "running" and fake.checks(commit) == {"check": None}


@pytest.mark.parametrize("classic", [False, True])
def test_what_main_requires(service: _Service, classic: bool):
    fake = service.fake
    fake.required_checks, fake.required_approvals = ("check", "verify"), 2
    fake.strict = fake.dismisses_stale = True
    fake.classic_protection = classic
    fake.methods = {"rebase"}
    needs = service.requests.needs()
    assert (needs.approvals, needs.checks) == (2, ("check", "verify"))
    assert (needs.up_to_date, needs.stale_dismissed, needs.known) == (True, True, True)
    assert needs.methods == {"rebase"}


def test_what_main_requires_can_be_hidden(service: _Service):
    service.fake.classic_protection, service.fake.may_read_protection = True, False
    service.fake.required_approvals = 1
    assert service.requests.needs().known is False


# ---- its thread ------------------------------------------------------------------------------------------------------


def _until(true: Callable[[], bool]) -> None:
    waited = threading.Event()
    for _ in range(500):
        if true():
            return
        waited.wait(0.01)
    raise AssertionError("it never happened")


def test_its_thread_hears_what_is_new_and_goes_on_after_an_outage(service: _Service, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(github, "PAUSE", 0.01)
    service.requests.start()
    service.open()
    service.comment(EPIC, "bob", "Why cents?")
    _until(lambda: len(service.requests.listen(0)) == 1)
    service.fake.away = True
    _until(lambda: service.requests.trouble is not None)
    trouble = service.requests.trouble
    assert trouble is not None and isinstance(trouble.error, Unreachable) and trouble.since == service.clock.at
    service.comment(EPIC, "bob", "Still there?")
    service.fake.away = False
    _until(lambda: len(service.requests.listen(0)) == 2)
    _until(lambda: service.requests.trouble is None)


def test_only_an_outage_makes_the_pauses_grow(service: _Service, monkeypatch: pytest.MonkeyPatch):
    counted: list[int] = []

    def count(failed: int) -> float:
        counted.append(failed)
        return 0.001

    monkeypatch.setattr(github, "pause", count)
    service.open()
    service.fake.fails = Answer(404, "Not Found")
    service.requests.start()
    _until(lambda: len(counted) > 3)
    assert set(counted) == {0} and isinstance(service.requests.trouble and service.requests.trouble.error, Refused)
    service.fake.away = True
    _until(lambda: max(counted) > 3)


def test_an_outage_begins_when_github_is_away_and_not_with_an_earlier_refusal(
    service: _Service, monkeypatch: pytest.MonkeyPatch
):
    looked: list[int] = []

    def count(failed: int) -> float:
        looked.append(failed)
        return 0.001

    def since(kind: type[Exception]) -> datetime:
        _until(lambda: isinstance(service.requests.trouble and service.requests.trouble.error, kind))
        assert service.requests.trouble is not None
        return service.requests.trouble.since

    monkeypatch.setattr(github, "pause", count)
    service.open()
    service.fake.fails = Answer(404, "Not Found")
    service.requests.start()
    assert since(Refused) == service.clock.at
    service.clock.at += timedelta(minutes=20)
    service.fake.away = True
    began = service.clock.at
    assert since(Unreachable) == began
    service.clock.at += timedelta(minutes=5)
    before = len(looked)
    _until(lambda: len(looked) > before + 2)
    assert since(Unreachable) == began  # it's the same outage still
    service.fake.away = False
    assert since(Refused) == service.clock.at


def test_opening_wakes_its_thread(service: _Service):
    service.fake.required_approvals = 1
    service.requests.start()
    service.open()  # far sooner than after the usual pause
    _until(lambda: [one.what for one in service.requests.listen(0)] == [Approvals(service.work(), False)])


def test_the_pauses_grow_while_github_is_away():
    assert [pause(failed) for failed in range(8)] == [30, 30, 60, 120, 240, 300, 300, 300]
