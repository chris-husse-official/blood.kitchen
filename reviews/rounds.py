"""The rounds of a branch's review.

What counts is committed with the branch, in docs/reviews/screens/<branch>.json: all verdicts, and the answers of every
round that is finished. A round that is still running is in .cache/reviews/<branch>/<n>/:

round.json      its screens with their verdicts, the comments closed since the last round, and how far it is
answers.json    the owner's answers so far
pictures/       every picture it shows, <name>.png
"""

import fcntl
import json
import os
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, cast

from reviews import changes
from reviews.changes import Pair, ReviewFailed

SAVED = "docs/reviews/screens"
RUNNING = ".cache/reviews"
STORYBOOK = ".cache/website/storybook"
BUCKETS = ("expected", "unexpected")


class Over(ReviewFailed):
    """The owner is done with this round."""


class Outdated(ReviewFailed):
    """The answer is for pictures that this round doesn't show."""


@dataclass(frozen=True)
class Verdict:
    story: str
    before: str | None
    after: str | None
    bucket: Literal["expected", "unexpected"]
    reason: str
    group: str | None

    @property
    def pair(self) -> Pair:
        return Pair(self.story, self.before, self.after)


@dataclass(frozen=True)
class Answer:
    answer: Literal["approved", "commented"]
    comment: str
    group: str | None  # the group that the comment is about, or None when it's about one screen


@dataclass(frozen=True)
class Answered:
    """An answer of a finished round."""

    round: int
    story: str
    before: str | None
    after: str | None
    answer: Literal["approved", "commented"]
    comment: str
    group: str | None
    closed: str | None  # what was done about a comment, or why nothing was changed
    undone: bool = False  # closed because the picture was as on `main` again

    @property
    def pair(self) -> Pair:
        return Pair(self.story, self.before, self.after)

    @property
    def open(self) -> bool:
        """Whether something still has to be done about it."""
        return self.answer == "commented" and self.closed is None

    @property
    def settled(self) -> bool:
        """Whether its pictures are fine as they are. The owner never accepted one that was undone."""
        return not self.open and not self.undone


@dataclass(frozen=True)
class Saved:
    """The file of a branch."""

    verdicts: list[Verdict] = field(default_factory=list[Verdict])
    answers: list[Answered] = field(default_factory=list[Answered])  # in the order of their rounds

    def last_answers(self) -> dict[str, Answered]:
        return {answer.story: answer for answer in self.answers}


@dataclass(frozen=True)
class Earlier:
    comment: str
    picture: str | None


@dataclass(frozen=True)
class Screen:
    pair: Pair
    title: str
    earlier: Earlier | None
    verdict: Verdict | None


@dataclass(frozen=True)
class Closed:
    pairs: list[Pair]  # as they are now, for a new comment
    comment: str
    group: str | None
    outcome: str


@dataclass(frozen=True)
class Round:
    branch: str
    number: int
    state: Literal["open", "done", "finished"]  # finished: its answers are in the file of the branch
    screens: list[Screen]
    closed: list[Closed]


# what the commands do


def prepare(root: Path) -> dict[str, Any]:
    """Starts the next round, or brings the running one up to date. Answers stay while both pictures are the same."""
    branch, saved = branch_of(root), read_saved(saved_file(root))
    folders = _folders(root)
    last = read_round(folders[-1]) if folders else None
    if last and last.state == "done":
        raise ReviewFailed(f"The owner is done with round {last.number}. Run finish first")
    finished = [answer.round for answer in saved.answers]
    if last and last.state == "finished":  # it may have had no answers
        finished.append(last.number)
    number = max(finished, default=0) + 1
    folder = root / RUNNING / _file_name(branch) / str(number)
    pairs = open_pairs(root)
    _refuse_forgotten(root, saved)
    judged = {verdict.pair: verdict for verdict in _known_verdicts(folders, saved)}
    answered, titles = saved.last_answers(), _titles(root)
    screens = [
        Screen(pair, titles.get(pair.story) or _title(pair.story), _earlier(answered.get(pair.story)), judged.get(pair))
        for pair in pairs
    ]
    new = Round(branch, number, "open", screens, _closed_since(root, saved, number - 1, pairs))
    if not screens and not new.closed and not folder.exists():
        return _summary(folder, new)
    (folder / "pictures").mkdir(parents=True, exist_ok=True)
    with locked(folder):
        new = replace(new, screens=[_with_pictures(root, folder, screen) for screen in screens])
        old = read_round(folder) if (folder / "round.json").exists() else None
        if old and old.state != "open":
            raise ReviewFailed(f"The owner is done with round {number}. Run finish first")
        if old != new:
            if runs(folder):
                raise ReviewFailed(f"The owner is looking at round {number}, and its pictures changed. Run stop first")
            _write_round(folder, new)
    return _summary(folder, new)


def judge(root: Path, entries: Any) -> dict[str, Any]:
    """Takes an agent's verdicts: a list of {story, bucket, reason, group}. Every screen without one needs one."""
    folder = current(root)
    with locked(folder):
        round = read_round(folder)
        if round.state != "open":
            raise Over(f"The owner is done with round {round.number}")
        screens = {screen.pair.story: screen for screen in round.screens}
        new: dict[str, Verdict] = {}
        if not isinstance(entries, list):
            raise ReviewFailed("The verdicts have to be a list")
        for entry in cast(list[Any], entries):
            verdict = _verdict(entry, screens)
            if verdict.story in new:
                raise ReviewFailed(f"{verdict.story} has two verdicts")
            new[verdict.story] = verdict
        judged = [replace(screen, verdict=new.get(story, screen.verdict)) for story, screen in screens.items()]
        _refuse_unjudged(judged)
        round = replace(round, screens=judged)
        _write_round(folder, round)
    return {key: value for key, value in _summary(folder, round).items() if key in ("round", *BUCKETS)}


def finish(root: Path) -> dict[str, Any]:
    """Writes the round into the file of the branch. Returns its comments, one for each time the owner commented."""
    folder = current(root)
    with locked(folder):
        round, answers = read_round(folder), _read_answers(folder)
        if round.state == "open":
            raise ReviewFailed(f"The owner isn't done with round {round.number} yet")
        shown = [screen.pair for screen in round.screens] + [pair for closed in round.closed for pair in closed.pairs]
        given = [(pair, answers[pair]) for pair in shown if pair in answers]
        if round.state == "done":
            file = saved_file(root)
            saved = read_saved(file)
            verdicts = {verdict.pair: verdict for verdict in saved.verdicts}
            verdicts |= {screen.pair: screen.verdict for screen in round.screens if screen.verdict}
            kept = [answer for answer in saved.answers if answer.round != round.number]
            new = [Answered(round.number, **asdict(pair), **asdict(answer), closed=None) for pair, answer in given]
            _save(file, Saved(list(verdicts.values()), kept + new))
            _write_round(folder, replace(round, state="finished"))
    findings: dict[tuple[str, str], list[str]] = {}
    for pair, answer in given:
        if answer.answer == "commented":
            about = f"group {answer.group}" if answer.group is not None else f"story {pair.story}"
            findings.setdefault((about, answer.comment), []).append(pair.story)
    return {
        "round": round.number,
        "findings": [{"stories": stories, "comment": comment} for (_, comment), stories in findings.items()],
    }


def close(root: Path, stories: Sequence[str], outcome: str) -> dict[str, Any]:
    """Says what was done about comments whose screens still look the same, or look as on `main` again."""
    if not outcome.strip():
        raise ReviewFailed("A comment is only closed with an outcome: what was done, or why nothing was changed")
    file = saved_file(root)
    saved = read_saved(file)
    answered, now, main = saved.last_answers(), changes.pictures_now(root), changes.pictures_of_main(root)
    closing: dict[str, Answered] = {}
    for story in stories:
        answer = answered.get(story)
        if answer is None or not answer.open:
            raise ReviewFailed(f"{story} has no open comment")
        if now.get(story) not in (answer.after, main.get(story)):
            raise ReviewFailed(f"{story} has changed since the comment, so the owner looks at it again")
        closing[story] = replace(answer, closed=outcome, undone=now.get(story) != answer.after)
    answers = [
        closing.get(answer.story, answer) if answer is answered[answer.story] else answer for answer in saved.answers
    ]
    _save(file, replace(saved, answers=answers))
    return {"closed": list(stories)}


# what the server does


def review(folder: Path) -> dict[str, Any]:
    """What the page gets."""
    round, answers = read_round(folder), _read_answers(folder)

    def answer_to(pair: Pair) -> dict[str, Any] | None:
        return asdict(answers[pair]) if pair in answers else None

    return {
        "branch": round.branch,
        "round": round.number,
        "finished": round.state != "open",
        "screens": [
            {
                "story": screen.pair.story,
                "title": screen.title,
                "before": screen.pair.before,
                "after": screen.pair.after,
                "bucket": screen.verdict.bucket if screen.verdict else None,
                "reason": screen.verdict.reason if screen.verdict else None,
                "group": screen.verdict.group if screen.verdict else None,
                "earlier": asdict(screen.earlier) if screen.earlier else None,
                "answer": answer_to(screen.pair),
            }
            for screen in round.screens
        ],
        "closed": [
            {
                "screens": [asdict(pair) for pair in closed.pairs],
                "comment": closed.comment,
                "outcome": closed.outcome,
                "answer": answer_to(closed.pairs[0]),
            }
            for closed in round.closed
        ],
    }


def answer(folder: Path, pairs: Sequence[Pair], answer: Answer | None) -> None:
    """Saves an answer for all these screens, or takes theirs back.

    It names the pictures the owner saw. A page can still be open from before they changed.
    """
    with locked(folder):
        round, answers = read_round(folder), _read_answers(folder)
        if round.state != "open":
            raise Over("This round is done, so its answers can't be changed any more")
        screens = {screen.pair for screen in round.screens}
        closed = {pair: comment for comment in round.closed for pair in comment.pairs}
        if not pairs:
            raise ReviewFailed("The answer names no screen")
        if answer and answer.answer == "commented" and not answer.comment.strip():
            raise ReviewFailed("The comment is empty")
        other = [pair.story for pair in pairs if pair not in screens and pair not in closed]
        if other:
            raise Outdated(f"This round doesn't show these pictures of {', '.join(other)}. Load the page again")
        for pair in pairs:
            given = answer
            if pair in closed:
                if answer and answer.answer == "approved":
                    raise ReviewFailed(f"The comment on {pair.story} is closed. It only takes a new comment")
                if answer and answer.group is None:  # so that it's one comment again
                    given = replace(answer, group=closed[pair].group)
            answers.pop(pair, None)
            if given:
                answers[pair] = given
        entries = [asdict(pair) | asdict(given) for pair, given in answers.items()]
        write(folder / "answers.json", _lines(entries))


def done(folder: Path) -> list[str]:
    """Ends the round, unless screens are still open, which it returns."""
    with locked(folder):
        round, answers = read_round(folder), _read_answers(folder)
        missing = [screen.pair.story for screen in round.screens if screen.pair not in answers]
        if not missing and round.state == "open":
            _write_round(folder, replace(round, state="done"))
        return missing


# what both of them need


def current(root: Path) -> Path:
    """The folder of the latest round."""
    folders = _folders(root)
    if not folders:
        raise ReviewFailed("There is no round yet. Run prepare first")
    return folders[-1]


def servable(folder: Path) -> Round:
    """The round, if the owner can answer it."""
    round = read_round(folder)
    if round.state != "open":
        raise Over(f"The owner is done with round {round.number}")
    if not round.screens and not round.closed:
        raise ReviewFailed("There is nothing to review")
    _refuse_unjudged(round.screens)
    return round


def runs(folder: Path) -> bool:
    """Whether a server is running for this round. It holds the lock as long as it lives, however it ends."""
    with (folder / "server.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def open_pairs(root: Path) -> list[Pair]:
    """The changed pictures that no approval or closed comment settles, in the file of any branch.

    Only the last answer of a branch counts. All files are read, since CI checks out a commit, not a branch with a name.
    """
    settled: set[Pair] = set()
    for file in sorted((root / SAVED).glob("*.json")):
        last = {answer.pair: answer for answer in read_saved(file).answers}
        settled |= {pair for pair, answer in last.items() if answer.settled}
    return [pair for pair in changes.changed(root) if pair not in settled]


def branch_of(root: Path) -> str:
    branch = changes.git(root, "branch", "--show-current").decode().strip()
    if not branch:
        raise ReviewFailed("A review belongs to a branch, and none is checked out")
    return branch


def saved_file(root: Path) -> Path:
    return root / SAVED / f"{_file_name(branch_of(root))}.json"


def read_saved(file: Path) -> Saved:
    if not file.exists():
        return Saved()
    try:
        content = json.loads(file.read_text())
        answers = [Answered(**entry) for entry in content["answers"]]
        return Saved(
            [Verdict(**entry) for entry in content["verdicts"]], sorted(answers, key=lambda answer: answer.round)
        )
    except (ValueError, TypeError, KeyError) as wrong:
        raise ReviewFailed(f"{SAVED}/{file.name} can't be read: {wrong}") from None


def read_round(folder: Path) -> Round:
    content = json.loads((folder / "round.json").read_text())
    screens = [
        Screen(
            Pair(**screen["pair"]),
            screen["title"],
            Earlier(**screen["earlier"]) if screen["earlier"] else None,
            Verdict(**screen["verdict"]) if screen["verdict"] else None,
        )
        for screen in content["screens"]
    ]
    closed = [Closed(**closed | {"pairs": [Pair(**pair) for pair in closed["pairs"]]}) for closed in content["closed"]]
    return Round(content["branch"], content["number"], content["state"], screens, closed)


def _write_round(folder: Path, round: Round) -> None:
    write(folder / "round.json", json.dumps(asdict(round), ensure_ascii=False, indent=1))


def _file_name(branch: str) -> str:
    return branch.replace("/", "-")


def _folders(root: Path) -> list[Path]:
    """The rounds that are still in .cache, in their order."""
    rounds = [file.parent for file in (root / RUNNING / _file_name(branch_of(root))).glob("*/round.json")]
    return sorted((folder for folder in rounds if folder.name.isdecimal()), key=lambda folder: int(folder.name))


def _known_verdicts(folders: Iterable[Path], saved: Saved) -> Generator[Verdict]:
    yield from saved.verdicts
    for folder in folders:
        yield from (screen.verdict for screen in read_round(folder).screens if screen.verdict)


def _refuse_forgotten(root: Path, saved: Saved) -> None:
    """A comment on a picture that is as on `main` again is in no round, so it has to be closed."""
    changed = {pair.story for pair in changes.changed(root)}
    open = [story for story, answer in saved.last_answers().items() if answer.open and story not in changed]
    if open:
        raise ReviewFailed(f"Without their change, these comments need an outcome. Run close {' '.join(sorted(open))}")


def _refuse_unjudged(screens: Iterable[Screen]) -> None:
    missing = [screen.pair.story for screen in screens if screen.verdict is None]
    if missing:
        raise ReviewFailed(f"{', '.join(missing)} {'has' if len(missing) == 1 else 'have'} no verdict")


def _earlier(answer: Answered | None) -> Earlier | None:
    return Earlier(answer.comment, answer.after) if answer and answer.answer == "commented" else None


def _closed_since(root: Path, saved: Saved, number: int, shown: Iterable[Pair]) -> list[Closed]:
    """The closed comments of round `number` whose screens aren't shown again."""
    again = {pair.story for pair in shown}
    now, main = changes.pictures_now(root), changes.pictures_of_main(root)
    together: dict[tuple[str, str, str], list[Answered]] = {}
    for answer in saved.answers:
        if answer.round == number and answer.closed is not None and answer.story not in again:
            about = f"group {answer.group}" if answer.group is not None else f"story {answer.story}"
            together.setdefault((about, answer.comment, answer.closed), []).append(answer)
    return [
        Closed(
            [Pair(answer.story, main.get(answer.story), now.get(answer.story)) for answer in answers],
            comment,
            answers[0].group,
            outcome,
        )
        for (_, comment, outcome), answers in together.items()
    ]


def _with_pictures(root: Path, folder: Path, screen: Screen) -> Screen:
    """Copies the pictures it shows into the round, where they stay when the branch goes on."""
    for name in (screen.pair.before, screen.pair.after):
        if name:
            _copy(root, folder, name)
    if screen.earlier and screen.earlier.picture:
        try:
            _copy(root, folder, screen.earlier.picture)
        except ReviewFailed:  # it was never committed, and its round is gone. The comment still helps
            return replace(screen, earlier=replace(screen.earlier, picture=None))
    return screen


def _copy(root: Path, folder: Path, name: str) -> None:
    file = folder / "pictures" / f"{name}.png"
    if file.exists():
        return
    earlier = next((root / RUNNING).glob(f"*/*/pictures/{name}.png"), None)
    write(file, earlier.read_bytes() if earlier else changes.picture(root, name))


def _titles(root: Path) -> dict[str, str]:
    """What the Storybook calls its stories. One that was removed isn't there any more."""
    index = root / STORYBOOK / "index.json"
    if not index.exists():
        return {}
    entries = json.loads(index.read_text())["entries"].values()
    return {entry["id"]: f"{entry['title']} › {entry['name']}" for entry in entries}


def _title(story: str) -> str:
    part, _, name = story.partition("--")
    return f"{part.replace('-', ' ').capitalize()} › {name.replace('-', ' ').title()}"


def _verdict(entry: Any, screens: dict[str, Screen]) -> Verdict:
    if not isinstance(entry, dict) or not isinstance(cast(dict[str, Any], entry).get("story"), str):
        raise ReviewFailed("Every verdict needs a story, a bucket, a reason and a group")
    given = cast(dict[str, Any], entry)
    story, bucket, reason, group = given["story"], given.get("bucket"), given.get("reason"), given.get("group")
    if story not in screens:
        raise ReviewFailed(f"{story} isn't in this round")
    pair = screens[story].pair
    for side, name in (("before", pair.before), ("after", pair.after)):
        # they can be left out. Otherwise they are names, or paths as prepare gives them
        if side in given and (Path(str(given[side])).stem if given[side] else None) != name:
            raise ReviewFailed(f"The verdict on {story} is about other pictures")
    if bucket not in BUCKETS:
        raise ReviewFailed(f"{story} has to be expected or unexpected, not {bucket}")
    if not isinstance(reason, str) or not reason.strip():
        raise ReviewFailed(f"{story} has no reason")
    if group is not None and (not isinstance(group, str) or not group.strip()):
        raise ReviewFailed(f"The group of {story} has to be a name or null")
    return Verdict(story, pair.before, pair.after, bucket, reason, group)


def _summary(folder: Path, round: Round) -> dict[str, Any]:
    def path(name: str | None) -> str | None:
        return str(folder / "pictures" / f"{name}.png") if name else None

    buckets = [screen.verdict.bucket for screen in round.screens if screen.verdict]
    return {
        "round": round.number,
        "unexpected": buckets.count("unexpected"),
        "expected": buckets.count("expected"),
        "to_judge": [
            {"story": screen.pair.story, "before": path(screen.pair.before), "after": path(screen.pair.after)}
            for screen in round.screens
            if screen.verdict is None
        ],
        "closed": [
            {
                "stories": [pair.story for pair in closed.pairs],
                "comment": closed.comment,
                "outcome": closed.outcome,
            }
            for closed in round.closed
        ],
    }


def _read_answers(folder: Path) -> dict[Pair, Answer]:
    file = folder / "answers.json"
    entries: list[dict[str, Any]] = json.loads(file.read_text()) if file.exists() else []
    return {
        Pair(entry["story"], entry["before"], entry["after"]): Answer(entry["answer"], entry["comment"], entry["group"])
        for entry in entries
    }


def _save(file: Path, saved: Saved) -> None:
    def order(pair: Pair) -> tuple[str, str, str]:
        return pair.story, pair.before or "", pair.after or ""

    verdicts = sorted(saved.verdicts, key=lambda verdict: order(verdict.pair))
    answers = sorted(saved.answers, key=lambda answer: (answer.round, *order(answer.pair)))
    file.parent.mkdir(parents=True, exist_ok=True)
    parts = [("verdicts", [asdict(one) for one in verdicts]), ("answers", [asdict(one) for one in answers])]
    write(file, "{\n" + ",\n".join(f'"{name}": {_lines(entries).strip()}' for name, entries in parts) + "\n}\n")


def _lines(entries: Iterable[dict[str, Any]]) -> str:
    """A list with one entry per line, so that two branches rarely touch the same one."""
    lines = ",\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries)
    return f"[\n{lines}\n]\n" if lines else "[]\n"


def write(file: Path, content: str | bytes) -> None:
    """Under another name first, so that nobody ever sees half a file."""
    unfinished = file.with_name(f".{file.name}.{os.getpid()}")
    unfinished.write_bytes(content.encode() if isinstance(content, str) else content)
    unfinished.replace(file)


@contextmanager
def locked(folder: Path) -> Generator[None]:
    """The server and the commands change a round one after another."""
    with (folder / "round.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # until the file is closed
        yield
