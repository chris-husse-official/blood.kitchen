"""What an agent is told, and how a ticket looks to it."""

from collections.abc import Sequence
from pathlib import Path

from swarm_cafe.core.messages import Message
from swarm_cafe.core.shown import Conflict, Found, Reviewed, Shown
from swarm_cafe.repo.epics import Misfits
from swarm_cafe.runner.commands import NAMES, named
from swarm_cafe.settings import Employee
from swarm_cafe.workflow.types import CODER, OWNER, SWARM, Level

TEXTS = Path(__file__).with_name("texts")


def coder(
    employee: Employee, task: Shown, conflicts: tuple[str, ...], ended: str | None, main: str | None = None
) -> str:
    """`ended`: how the last run for this task ended, if nothing was handed in. `main`: the version it brings in."""
    parts = [*_who(employee), _what_it_is(task)]
    if ended is not None:
        parts.append(
            "## Somebody has worked on it before\n\n"
            f"The last run for this task ended before anything was handed in: {ended}\n\n"
            "What was done until then is in the files already. Look at it with `git log` and `git diff`, and go on "
            "from there."
        )
    if main is not None:
        parts.append(
            f"## Main comes in with this task\n\nMain at {main} is merged into the files here, since it doesn't fit "
            "with the epic by itself. Look whether both still work together, and put right what doesn't. Hand in even "
            "if nothing is left to change: main is part of the epic once this task is merged."
        )
    if conflicts:
        files = "\n".join(f"- {file}" for file in conflicts)
        what = "The epic has" if main is None else "Main or the epic has"
        others = "epic's" if main is None else "epic's, or in main"
        parts.append(
            f"## Conflicts\n\n{what} changed since this task was begun, and Git couldn't put both sides of these "
            f"files together. {_marks(f"the task's branch and in the {others}")} Solve all of this first:\n\n{files}"
        )
    new = [review for review in task.reviews if review.new and review.findings]
    if new:
        parts.append("## It came back from its review\n\nFix all of this:\n\n" + "\n\n".join(map(_review, new)))
    parts += _notes(task)
    parts += _questions(task)
    parts += [f"## What failed last\n\n{_block(failed)}" for failed in task.failed]
    return _together(parts)


def _marks(sides: str) -> str:
    """How the files of a conflict look. `sides`: where both of them are."""
    return (
        "Where a file has conflict marks, both sides are between them. A file without marks is, for example, binary, "
        f"or changed on one side and deleted on the other: look at it in {sides}, and decide what it should be."
    )


def start(employee: Employee, epic: Shown, misfits: Misfits | None = None) -> str:
    """`misfits`: where what was changed in protected files before doesn't fit on the latest main."""
    what = (
        f"Start epic {epic.id}. There is room for it now. The project is here as the epic's branch has it, and "
        "nothing of the epic is built yet. Compare the epic and its stories with what is there. When it still makes "
        "sense, use `swarm start`."
    )
    if misfits is None:
        return _asked(employee, what, epic)
    files = "\n".join(f"- {file}" for file in misfits.files)
    more = (
        f"## Main doesn't fit\n\nMain has moved to {misfits.main}, and what was changed in protected files for this "
        f"epic doesn't fit on that in these files:\n\n{files}\n\nSo the files here are still on an older main. Compare "
        f"the epic with the latest one too: `git show {misfits.main}:<file>` shows a file of it. When the epic still "
        "makes sense, start it all the same. You get this conflict to solve once everything is built."
    )
    return _asked(employee, what, epic, more)


def review(employee: Employee, there: Shown, commit: str, base: str, before: str | None, changed: list[str]) -> str:
    """`before`: the commit that this role reviewed last, and `changed`: the files that differ since."""
    what = f"Review {there.level} {there.id} at commit {commit}."
    if before is None:
        return _asked(employee, f"{what} `git diff {base} {commit}` shows all that it changes.", there)
    files = "\n".join(f"- {file}" for file in changed) or "Nothing of it is different."
    what += (
        f" You have reviewed it before, at commit {before}. Only what was changed since is reviewed now, in "
        "these files:"
        f"\n\n{files}\n\n`git diff {before} {commit} -- <file>` shows what. Look whether what you found then is right "
        "now, and whether something else broke with it. The rest isn't reviewed again. "
        f"`git diff {base} {commit}` shows all of it, where you need that to understand the changes."
    )
    return _asked(employee, what, there)


def plan(employee: Employee, there: Shown) -> str:
    more: list[str] = []
    if there.protected_failed is not None:
        more.append(
            "## Check fails\n\nThe product manager has changed protected files for this epic, and check fails since:"
            f"\n\n{_block(there.protected_failed)}\n\nThe first task has to make check pass again, unless another "
            "task of the epic does that already."
        )
    if not there.findings:
        return _asked(employee, f"Plan {there.level} {there.id}. Every rule needs a task.", there, *more)
    more.insert(0, "## What has to be fixed\n\n" + _findings(there.findings, numbered=True))
    what = (
        f"Plan {there.level} {there.id} again: it needs a task for each finding, and for each rule that has none yet."
    )
    return _asked(employee, what, there, *more)


def conflict(employee: Employee, epic: Shown, there: Conflict) -> str:
    files = "\n".join(f"- {file} (yours)" for file in there.protected)
    others = [file for file in there.files if file not in there.protected]
    what = (
        f"Solve a conflict of epic {epic.id} with main. Both changed these protected files, which only you may change:"
        f"\n\n{files}\n\nMain at {there.base} is merged into the files here. {_marks("the epic's branch and in main")} "
        "Then use `swarm protect`. That ends your work."
    )
    if others:
        what += f" A coder solves the other ones later, so leave them as they are: {', '.join(others)}."
    return _asked(employee, what, epic)


def fix(employee: Employee, epic: Shown, commit: str, base: str, output: str) -> str:
    """`output`: what the whole suite said when it failed."""
    what = (
        f"Test epic {epic.id}: the whole suite failed on it, at commit {commit}. Find out why. Put right what is "
        f"small, and use `swarm hand-in`. Hand in everything else with `swarm problems`. `git diff {base} {commit}` "
        "shows all that the epic changes."
    )
    more = [f"## What the suite said\n\n{_block(output)}"] if output else []
    return _asked(employee, what, epic, *more)


def question(employee: Employee, there: Shown) -> str:
    asked = there.questions[-1]
    by = "swarm" if asked.by == SWARM else NAMES.get(asked.by, asked.by)
    what = (
        f"Answer the {by}'s question about {there.level} {there.id}: {asked.text}\n\n"
        'Use `swarm answer "<your answer>"`. '
        'If somebody else has to answer it, use `swarm pass <role> "<why>"`. The files here are only for reading.'
    )
    return _asked(employee, what, there)


def messages(
    employee: Employee,
    new: Sequence[Message],
    before: Sequence[Message],
    about: Sequence[Shown],
    epics: Sequence[Shown],
    begun: Sequence[str],
) -> str:
    """`before`: what was said until now. `about`: the tickets of the new ones. `begun`: what was done for them already
    in a run that broke off."""
    what = (
        "Go through these new messages of the owner, the first one first, and do what each of them asks for. A wish "
        "becomes an epic with its stories. Answer with `swarm say` what needs an answer, and stop when nothing is left "
        "to do or to say. The files here are only for reading."
    )
    said = "\n\n".join(_new_message(one) for one in new)
    parts = [*_who(employee), f"## Your request\n\n{what}", f"## The new messages\n\n{said}"]
    if begun:
        done = "\n".join(f"- It {' '.join(one.split())}" for one in begun)
        parts.append(
            "## What is done already\n\nAnother run began with these messages, and broke off. What it did before that "
            f"counts, so don't do it again:\n\n{done}"
        )
    if before:
        lines = "\n\n".join(f"{_sender(one)}:\n\n{_block(one.text)}" for one in before)
        parts.append(f"## What was said before\n\n{lines}")
    parts.append("## The epics that aren't finished, in their order\n\n" + (_listed(epics) or "There are none."))
    return _together([*parts, *(f"{ticket(there)}" for there in about)])


def _listed(tickets: Sequence[Shown]) -> str:
    return "\n".join(f"- {one.id}: {one.title} ({one.state.replace('_', ' ')})" for one in tickets)


def _new_message(message: Message) -> str:
    parts = [f"{_sender(message)}:", _block(message.text)]
    if message.used_as is not None:
        waited = {
            "agreement": "an agreement to",
            "approval": "an approval of",
            "answer": "an answer to the question of",
        }
        parts.append(
            f"This counts as {waited[message.used_as]} ticket {message.used_for} already, and it's being decided "
            "whether it settles that. So leave that alone, and look at what else it says."
        )
    return "\n\n".join(parts)


def _sender(message: Message) -> str:
    about = "" if message.ticket is None else f", about ticket {message.ticket}"
    return f"{'The owner' if message.sender == OWNER else 'You'}{about}"


def conversation(said: Sequence[Message]) -> str:
    """As you read it."""
    who = [
        (f"{one.at.astimezone():%Y-%m-%d %H:%M}", "You" if one.sender == OWNER else NAMES[one.sender]) for one in said
    ]
    about = ["" if one.ticket is None else f", about {one.ticket}" for one in said]
    return "\n".join(
        f"{at} {name}{ticket}:\n{_block(one.text)}" for (at, name), ticket, one in zip(who, about, said, strict=True)
    )


def _asked(employee: Employee, what: str, there: Shown, *more: str) -> str:
    """A request of everybody but a coder who builds."""
    parts = [*_who(employee, building=False), f"## Your request\n\n{what}", _what_it_is(there, numbered=True), *more]
    return _together([*parts, *_around(there)])


def _who(employee: Employee, *, building: bool = True) -> list[str]:
    """Name and personality come first, then what the role is about."""
    parts = [f"You are {employee.name}, {named(employee.role)} in a team that builds software.", employee.personality]
    text = TEXTS / f"{employee.role}.md"
    if text.exists() and (building or employee.role != CODER):  # a coder who is only asked something needs none of it
        parts.append(text.read_text())
    return [part for part in parts if part]


def _together(parts: list[str]) -> str:
    return "\n\n".join(part.strip() for part in parts) + "\n"


def ticket(there: Shown) -> str:
    """Everything about it, for `swarm ticket`."""
    parts = [_what_it_is(there, numbered=True), f"It's in {there.state.replace('_', ' ')}."]
    if there.findings:
        parts.append("## What no task fixes yet\n\n" + _findings(there.findings, numbered=True))
    return _together([*parts, *_around(there)]).strip()


def _around(there: Shown) -> list[str]:
    """What happened with it until now."""
    parts: list[str] = []
    if there.below:
        below = "\n".join(f"- {id}: {title} ({state.replace('_', ' ')})" for id, title, state in there.below)
        parts.append(f"## Below it\n\n{below}")
    if there.reviews:
        parts.append("## Reviews\n\n" + "\n\n".join(map(_review, there.reviews)))
    if there.small_fixes:
        parts.append("## What CI fixed\n\n" + "\n".join(f"- {fix}" for fix in there.small_fixes))
    parts += _notes(there)
    parts += _questions(there)
    parts += [f"## What failed last\n\n{_block(failed)}" for failed in there.failed]
    return parts


def _what_it_is(there: Shown, *, numbered: bool = False) -> str:
    parts = [f"# {there.level.capitalize()} {there.id}: {there.title}", there.text]
    if there.fixes:
        parts.append("## What it fixes\n\n" + _findings(there.fixes, numbered=numbered))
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


def _findings(findings: tuple[Found, ...], *, numbered: bool = False) -> str:
    """With their numbers for whoever plans them."""
    said: list[str] = []
    for one in findings:
        number = f"Finding {one.id}: " if numbered else ""
        lines = [f"- {number}{one.what}", f"  Where: {one.place}", f"  What would fix it: {one.fix}"]
        if one.from_ci:
            lines.append("  CI found this. Run the tests it names too, since check doesn't run all of them.")
        said.append("\n".join(lines))
    return "\n".join(said)


def _notes(there: Shown) -> list[str]:
    if not there.notes:
        return []
    said = "\n".join(f"- The {role} found out: {text}" for role, text in there.notes)
    return [f"## Notes\n\n{said}"]


def _questions(there: Shown) -> list[str]:
    if not there.questions:
        return []
    said: list[str] = []
    for one in there.questions:
        first = one.passed_on[0].by if one.passed_on and one.passed_on[0].by != SWARM else one.role
        passed_on = [f"The {step.by} passed it on to the {step.to}: {step.why}" for step in one.passed_on]
        replies = [f"The {role} answered: {text}" for role, text in one.replies] or ["Nobody has answered yet."]
        said.append("\n\n".join([f"The {one.by} asked the {first}: {one.text}", *passed_on, *replies]))
    return ["## Questions and answers\n\n" + "\n\n".join(said)]


def _block(text: str) -> str:
    """Indented, since the text can have any fence in it."""
    return "\n".join(f"    {line}" for line in text.splitlines())
