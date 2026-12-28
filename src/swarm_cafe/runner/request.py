"""What an agent is told, and how a ticket looks to it."""

from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path

from swarm_cafe.chat import reading
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.search import Found as FoundInChat
from swarm_cafe.chat.search import FoundTicket
from swarm_cafe.chat.team import HUMAN, INSTRUCTIONS, Team
from swarm_cafe.core.shown import PROJECT_CI, Conflict, Found, Reviewed, Shown
from swarm_cafe.repo.epics import Misfits
from swarm_cafe.runner.commands import NAMES, called, listed, named
from swarm_cafe.settings import Employee
from swarm_cafe.workflow.types import CODER, SWARM, Level

TEXTS = Path(__file__).with_name("texts")
FIRST, LAST = 5, 20  # so many messages of a long thread are given, from its beginning and from its end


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


def fix(employee: Employee, epic: Shown, commit: str, base: str, failed: str, output: str, *, here: bool) -> str:
    """`failed`: the gate that did, and `output` what it said. `here`: the whole suite runs on the machine."""
    called = {"check": "check", PROJECT_CI: "the project's own CI"}.get(failed, "the whole suite")
    what = (
        f"Test epic {epic.id}: {called} failed on it, at commit {commit}. Find out why. Put right what is "
        f"small, and use `swarm hand-in`. Hand in everything else with `swarm problems`. `git diff {base} {commit}` "
        "shows all that the epic changes."
    )
    if failed == PROJECT_CI and here:
        what += " The whole suite has passed on the machine, so look for what is different there."
    if failed == PROJECT_CI:
        what += (
            " When it wasn't the epic's fault, for example because the network failed there, use `swarm again`: that "
            "runs the failed jobs once more."
        )
    if not here:
        what += (
            " In this project the whole suite only runs in its own CI, after you have handed in. So before that, run "
            "the tests that failed with `swarm run`."
        )
    more = [f"## What {called} said\n\n{_block(output)}"] if output else []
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


# ---- the chat -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class News:
    """A thread, or a ticket with comments, that has something new for an employee."""

    place: Place
    title: str | None  # of the ticket
    messages: Sequence[reading.Message]  # all of them
    new: AbstractSet[int]
    must: AbstractSet[int]  # those that it has to answer
    outcomes: Mapping[int, str]  # what new ones of the owner have settled, in words
    epics: Sequence[int]  # that come from there


@dataclass(frozen=True)
class Working:
    """What an employee is doing in another session while it answers in the chat."""

    ticket: Shown
    end: str  # of what it said and did until now
    copied: bool  # whether the files are those that it has there


def chat(
    employee: Employee,
    team: Team,
    news: Sequence[News],
    about: Sequence[Shown],
    begun: Sequence[str],
    epics: Sequence[Shown] | None = None,
    work: Working | None = None,
) -> str:
    """`about`: the tickets that the new messages are on or refer to. `begun`: what was done for them already in
    sessions that broke off. `epics`: all that are open, for who puts them in order. `work`: what it does meanwhile."""
    what = (
        "Go through the messages and comments that are new for you, and do about them what you think is right. Where "
        "it says that you have to answer, do that in the same thread or on the same ticket. Stop when nothing is "
        "left to do or to say."
    )
    threads = "\n\n".join(_news(one, employee.name, team) for one in news)
    parts = [*_who(employee, chatting=True), f"## Your request\n\n{what}", f"## What is new\n\n{threads}"]
    if begun:
        done = "\n".join(f"- It {' '.join(one.split())}" for one in begun)
        parts.append(
            "## What is done already\n\nAnother session of yours began with these messages, and broke off. What it did "
            f"before that counts, so don't do it again:\n\n{done}"
        )
    if work is not None:
        parts.append(_working(work))
    others = "\n".join(
        f"- `@{one.tag}`: {called(one.name, one.role)}" for one in team.members if one.name != employee.name
    )
    own = [name for name, names in team.channels.items() if employee.name in names and name != INSTRUCTIONS]
    channels = ", ".join(f"#{name}" for name in own)
    parts.append(f"## The team\n\n- `@{HUMAN}`: the owner\n{others}\n\nYou start threads in: {channels}")
    if epics is not None:
        lines = "\n".join(f"- {one.id}: {one.title} ({one.state.replace('_', ' ')})" for one in epics)
        parts.append("## The epics that aren't finished, in their order\n\n" + (lines or "There are none."))
    return _together([*parts, *map(ticket, about)])


def _working(there: Working) -> str:
    me = there.ticket
    said = (
        f"## You're working at the same time\n\nIn another session you're working on {me.level} {me.id}, {me.title}. "
        "It goes on while you answer here, so don't do its work here, and hand nothing in for it."
    )
    if there.copied:
        said += (
            " The files here are a copy of the files there as they are now, also with what isn't committed yet. What "
            "you change here doesn't get there."
        )
    return f"{said} This is the end of what you've said and done there:\n\n{_block(there.end)}" if there.end else said


def meanwhile(ticket: Shown, said: Sequence[reading.Message], me: str, team: Team) -> str:
    """For whoever is working on the ticket, with the reply to a command."""
    return (
        f"This was written on {ticket.level} {ticket.id} while you're working on it. Take it into account. If it "
        f"needs an answer, that's for another session.\n\n{messages(said, {}, me, team)}"
    )


def with_instructions(request: str, wanted: Sequence[str]) -> str:
    """What the owner wrote in `#instructions` comes last. It applies to everybody, whatever they do."""
    if not wanted:
        return request
    said = "\n\n".join(_block(one) for one in wanted)
    return f"{request.rstrip()}\n\n## What the owner wants from everybody\n\n{said}\n"


def _news(there: News, me: str, team: Team) -> str:
    """Of a long thread the beginning and the end, and what has to be answered wherever it is."""
    count, parts, left = len(there.messages), [f"### {_heading(there.place, there.title)}"], 0
    if there.epics:
        what = "Epic" if len(there.epics) == 1 else "Epics"
        comes = "comes" if len(there.epics) == 1 else "come"
        parts.append(f"{what} {listed([str(epic) for epic in there.epics])} {comes} from here.")
    for number, one in enumerate(there.messages):
        if number < FIRST or number >= count - LAST or one.id in there.must:
            if left:
                parts.append(_left_out(left, there.place))
            left = 0
            parts.append(message(one, me, team, new=one.id in there.new, must=one.id in there.must))
            if one.id in there.outcomes:
                parts.append(there.outcomes[one.id])
        else:
            left += 1
    return "\n\n".join(parts)  # the last ones are never left out


def _left_out(count: int, place: Place) -> str:
    which = place.thread if place.ticket is None else f'"#{place.ticket}"'
    return f"({count} more {'message' if count == 1 else 'messages'}, `swarm thread {which}` shows all)"


def thread(
    place: Place, title: str | None, said: Sequence[reading.Message], outcomes: Mapping[int, str], me: str, team: Team
) -> str:
    """All of it, for `swarm thread`."""
    if not said:
        return f"Nobody has written {place} yet."
    return f"{_heading(place, title)}\n\n{messages(said, outcomes, me, team)}"


def messages(said: Sequence[reading.Message], outcomes: Mapping[int, str], me: str, team: Team) -> str:
    """`outcomes`: what they settled, by their numbers."""
    parts: list[str] = []
    for one in said:
        parts += [message(one, me, team), *([outcomes[one.id]] if one.id in outcomes else [])]
    return "\n\n".join(parts)


def _heading(place: Place, title: str | None) -> str:
    return (
        f"Thread {place.thread} in #{place.channel}" if place.ticket is None else f"On ticket {place.ticket}: {title}"
    )


def found(there: Sequence[FoundInChat], me: str, team: Team) -> str:
    """For `swarm search`."""
    said: list[str] = []
    for one in there:
        if isinstance(one, FoundTicket):
            said.append(f"{one.level.capitalize()} {one.id}: {one.title}\n\n{_block(one.text)}")
        else:
            where = str(one.place)
            said.append(f"{where[0].upper()}{where[1:]}: {message(one, me, team)}")
    return "\n\n".join(said) or "Nothing has all these words."


def message(one: reading.Message, me: str, team: Team, *, new: bool = False, must: bool = False) -> str:
    """With its number, as `me` reads it."""

    def who(name: str) -> str:
        if name in (HUMAN, me):
            return "the owner" if name == HUMAN else "you"
        member = team.named(name)
        return called(name, None if member is None else member.role)

    about = ["new"] if new else []
    if must:
        about.append("you have to answer it")
    if one.replaces is not None:
        about.append(f"replaces {one.replaces}")
    if one.replaced_by is not None:
        about.append(f"replaced by {one.replaced_by}")
    about += [f"{emoji} from {who(name)}" for name, emoji in one.reactions]
    more = f" ({'; '.join(about)})" if about else ""
    return f"Message {one.id} from {who(one.author)}{more}:\n\n{_block(one.text)}"


# ---- the parts of all of them ---------------------------------------------------------------------------------------


def _asked(employee: Employee, what: str, there: Shown, *more: str) -> str:
    """A request of everybody but a coder who builds."""
    parts = [*_who(employee, building=False), f"## Your request\n\n{what}", _what_it_is(there, numbered=True), *more]
    return _together([*parts, *_around(there)])


def _who(employee: Employee, *, building: bool = True, chatting: bool = False) -> list[str]:
    """Name and personality come first, then what the role is about, and how to talk to the others."""
    parts = [f"You are {employee.name}, {named(employee.role)} in a team that builds software.", employee.personality]
    text = TEXTS / f"{employee.role}.md"
    if text.exists() and (building or employee.role != CODER):  # a coder who is only asked something needs none of it
        parts.append(text.read_text())
    if chatting:
        parts.append((TEXTS / "chat.md").read_text())
    parts.append((TEXTS / "talk.md").read_text())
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
