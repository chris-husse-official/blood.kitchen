"""Who has which commands of `swarm`, what a refusal says, and how the words after a command are read."""

from collections.abc import Collection, Generator, Mapping, Sequence
from contextlib import contextmanager

from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, ENGINEERING_MANAGER, OWNER, PRODUCT_MANAGER, QA_LEAD

NAMES = {
    PRODUCT_MANAGER: "product manager",
    DEV_LEAD: "dev lead",
    CODER: "coder",
    QA_LEAD: "QA lead",
    CI_AGENT: "CI agent",
    ENGINEERING_MANAGER: "engineering manager",
}
# "ask" is only for the work on a ticket, and the last two only for a question about one
EVERYONE = ("ticket", "note", "ask", "answer", "pass")
OWN: Mapping[str, tuple[str, ...]] = {
    PRODUCT_MANAGER: ("epic", "order", "cancel", "protect", "start", "review", "agreed", "turn-down", "adopt"),
    DEV_LEAD: ("plan", "review", "replace", "require"),
    CODER: ("check", "hand-in"),
    QA_LEAD: ("review", "check"),
    CI_AGENT: ("verify", "run", "hand-in", "again", "problems"),
}
# What only others can do, also where nobody can do it yet, or it's called something else
OF_OTHERS = frozenset(verb for verbs in OWN.values() for verb in verbs) | {
    *("story", "task", "merge", "measurements", "unstick", "propose", "approve"),
}
CHAT = ("message", "thread", "search", "react")  # in every request
ENDS = ("hand-in", "start", "review", "plan", "answer", "protect")  # what a run is for. The first one that it has
ASKED = (DEV_LEAD, QA_LEAD, PRODUCT_MANAGER, CODER, OWNER)


class Refused(Exception):
    """Why something can't be handed in. The agent goes on in the same session."""

    def __init__(self, *problems: str, usage: str = ""):
        """`usage`: how the command is written, when that was a part of it."""
        super().__init__("\n".join(problems))
        self.problems = problems
        self.usage = usage

    def __str__(self) -> str:
        said = "Nothing is handed in yet:\n" + "\n".join(f"- {problem}" for problem in self.problems)
        return f"{said}\n\n{self.usage}" if self.usage else said


class Misused(Exception):
    """A command with the wrong words after it. It says what the right ones are."""


class Problems:
    """Everything that is wrong with one command: its words, its files, and what the swarm wouldn't take."""

    def __init__(self, usage: str):
        self._usage = usage
        self._found: list[str] = []
        self._misused = False

    def add(self, *problems: str) -> None:
        self._found += problems

    def misused(self, *problems: str) -> None:
        """Something about its words, so it's also said how they have to be."""
        self._found += problems
        self._misused = self._misused or bool(problems)

    def unknown(self, words: list[str]) -> None:
        self.misused(*(f"{word!r} isn't known here" for word in words))

    @contextmanager
    def reading(self) -> Generator[None]:
        """What is refused inside is kept, and it goes on after it."""
        try:
            yield
        except Refused as error:
            self.add(*error.problems)

    def done(self) -> None:
        """Refuses the command if there was anything."""
        if self._found:
            raise Refused(*self._found, usage=self._usage if self._misused else "")


def named(role: str) -> str:
    """A role as people say it, with its article."""
    return f"a {NAMES.get(role, role.replace('_', ' '))}"


def called(name: str, role: str | None) -> str:
    """An employee, as others read about it. Who has left the team has no role, and is only named."""
    if role is None:
        return name
    known = NAMES.get(role, role.replace("_", " "))
    return f"the {known}" if name.casefold() == known.casefold() else f"{name}, the {known}"


def refusal(role: str, verb: str, now: Collection[str]) -> str | None:
    """Why this role can't use this command in a request that has the commands `now`. None: it can."""
    if verb in now:
        return None
    there = listed(now)
    if verb in (*EVERYONE, *CHAT, *OWN.get(role, ())):
        return f"That isn't for this request: {verb}. Here you have the commands {there}."
    if verb in OF_OTHERS:
        return f"Your role can't do that: {verb}. As {named(role)} you have the commands {there}."
    return f"There is no command {verb!r}, only {there}."


def listed(names: Collection[str]) -> str:
    *first, last = names
    return f"{', '.join(first)} and {last}" if first else last


def reminder(now: Collection[str]) -> str:
    """For an agent that stopped too early."""
    main = next(verb for verb in ENDS if verb in now)
    other = "ask" if "ask" in now else "pass"
    how = "ask with `swarm ask`" if other == "ask" else "say who can with `swarm pass`"
    return (
        f"You stopped, but nothing is handed in yet. Your work only counts when you hand it in with `swarm {main}`. If "
        f"you can't finish it, {how}. Do one of the two now. If you stop again without it, this run has failed."
    )


def answer_reminder(messages: Sequence[int]) -> str:
    """For an employee that was woken up in the chat and stopped without a word where it has to answer."""
    which = listed([f"message {number}" for number in messages])
    how = " and ".join(f'`swarm message {number} "<your answer>"`' for number in messages)
    return (
        f"You stopped, but you haven't answered {which} yet, and you have to. Do that now with {how}. One line is "
        "enough, also when it only says what you don't know. If you stop again without it, this session has failed."
    )


def split(
    wrong: Problems, words: list[str], *options: str, flags: tuple[str, ...] = ()
) -> tuple[list[str], dict[str, list[str]]]:
    """What stands alone, and the values of each option, `--name value` or `--name=value`. A flag has none.

    An option without its value has none either, and that is among the problems.
    """
    alone: list[str] = []
    found: dict[str, list[str]] = {}
    left = words
    while left:
        word, *left = left
        name, equals, value = word.partition("=")
        if word in flags:
            found[word] = []
        elif equals and name in options:
            found.setdefault(name, []).append(value)
        elif word in options:
            values = found.setdefault(word, [])
            if left:
                value, *left = left
                values.append(value)
            else:
                wrong.misused(f"{word} has nothing after it")
        elif word.startswith("--") and " " not in word:  # else it's a text
            wrong.unknown([word])
        else:
            alone.append(word)
    return alone, found


def as_number(word: str) -> int | None:
    """None: it isn't one, or it's longer than any number in the database."""
    return int(word) if word.isascii() and word.isdecimal() and len(word) <= 18 else None
