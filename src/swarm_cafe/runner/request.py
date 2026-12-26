"""What an agent is told, and how a ticket looks to it."""

from pathlib import Path
from string import Template

from swarm_cafe.core.shown import Found, Reviewed, Shown
from swarm_cafe.workflow.types import Level

TEXTS = Path(__file__).with_name("texts")
REMINDER = (
    "You stopped, but nothing is handed in yet. Your work only counts when you hand it in with `swarm hand-in`. If you "
    "can't finish it, ask with `swarm ask`. Do one of the two now. If you stop again without it, this run has failed."
)


def coder(name: str, task: Shown, conflicts: tuple[str, ...], ended: str | None) -> str:
    """`ended`: how the last run for this task ended, if nothing was handed in."""
    parts = [Template((TEXTS / "coder.md").read_text()).substitute(name=name), _what_it_is(task)]
    if ended is not None:
        parts.append(
            "## Somebody has worked on it before\n\n"
            f"The last run for this task ended before anything was handed in: {ended}\n\n"
            "What was done until then is in the files already. Look at it with `git log` and `git diff`, and go on "
            "from there."
        )
    if conflicts:
        files = "\n".join(f"- {file}" for file in conflicts)
        parts.append(
            "## Conflicts\n\nThe epic has changed since this task was begun, and Git couldn't put both sides of these "
            "files together. Where a file has conflict marks, both sides are between them. A file without marks is, "
            "for example, binary, or changed on one side and deleted on the other: look at it in the task's branch and "
            f"in the epic's, and decide what it should be. Solve all of this first:\n\n{files}"
        )
    new = [review for review in task.reviews if review.new and review.findings]
    if new:
        parts.append("## It came back from its review\n\nFix all of this:\n\n" + "\n\n".join(map(_review, new)))
    parts += _questions(task)
    parts += [f"## What failed last\n\n{_block(failed)}" for failed in task.failed]
    return "\n\n".join(part.strip() for part in parts) + "\n"


def ticket(there: Shown) -> str:
    """Everything about it, for `swarm ticket`."""
    parts = [_what_it_is(there), f"It's in {there.state.replace('_', ' ')}."]
    if there.below:
        below = "\n".join(f"- {id}: {title} ({state.replace('_', ' ')})" for id, title, state in there.below)
        parts.append(f"## Below it\n\n{below}")
    if there.reviews:
        parts.append("## Reviews\n\n" + "\n\n".join(map(_review, there.reviews)))
    parts += _questions(there)
    parts += [f"## What failed last\n\n{_block(failed)}" for failed in there.failed]
    return "\n\n".join(part.strip() for part in parts)


def _what_it_is(there: Shown) -> str:
    parts = [f"# {there.level.capitalize()} {there.id}: {there.title}", there.text]
    if there.fixes:
        parts.append("## What it fixes\n\n" + _findings(there.fixes))
    if there.story is not None:
        number, title, text = there.story
        parts.append(f"## It's part of story {number}: {title}\n\n{text}")
    if there.rules:
        which = "The rules it's for" if there.level == Level.TASK else "Its rules"
        parts.append(f"## {which}\n\n" + "\n".join(f"- Rule {number}: {rule}" for number, rule in there.rules.items()))
    return "\n\n".join(part.strip() for part in parts)


def _review(review: Reviewed) -> str:
    said = [f"The {review.role} {'found something' if review.findings else 'approved it'}."]
    if review.text:
        said.append(review.text)
    if review.findings:
        said.append(_findings(review.findings))
    return "\n\n".join(said)


def _findings(findings: tuple[Found, ...]) -> str:
    return "\n".join(f"- {one.what}\n  Where: {one.place}\n  What would fix it: {one.fix}" for one in findings)


def _questions(there: Shown) -> list[str]:
    if not there.questions:
        return []
    said: list[str] = []
    for one in there.questions:
        replies = [f"The {role} answered: {text}" for role, text in one.replies] or ["Nobody has answered yet."]
        said.append("\n\n".join([f"The {one.by} asked the {one.role}: {one.text}", *replies]))
    return ["## Questions and answers\n\n" + "\n\n".join(said)]


def _block(text: str) -> str:
    """Indented, since the text can have any fence in it."""
    return "\n".join(f"    {line}" for line in text.splitlines())
