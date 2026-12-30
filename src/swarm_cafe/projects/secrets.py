"""What looks like a password or a token in a text, so that it's kept nowhere and no model gets it."""

import re

from swarm_cafe.runner.record import HIDDEN

FOUND = "there is a password or a token in it, which may never be there. Take it out"

_IN_ADDRESS = re.compile(r"(?<=//)[^/\s:@]+:[^/\s@]+(?=@)")
# the machine itself, such as for the database of a test. Nothing after it may make another one of it
_ITSELF = re.compile(r"@(?:localhost|127\.0\.0\.1)(?![\w-]|\.\w|[^/\s]*@)")
_SECRETS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL),
    # how the services begin theirs
    re.compile(
        r"\b(?:sk-[\w-]{16,}|gh[a-z]_\w{16,}|github_pat_\w{16,}|glpat-[\w-]{16,}|xox[a-z]-[\w-]{10,}"
        r"|A(?:KIA|SIA)[A-Z0-9]{16}|AIza[\w-]{30,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]*)"
    ),
    _IN_ADDRESS,
)
# what somebody calls one, and then the word after that, when it doesn't read like a sentence
_NAMED = re.compile(
    r"(?i:\b(?:password|passwort|passphrase|token|secret|api[ _-]?key)\b[\"'`]?)(?:\s*[:=]\s*|\s+is\s+)[\"'`]?"
    r"([^\s\"'`]{6,})"
)
_WORD = re.compile(r"[A-Za-z0-9_+/=-]{24,}")


def looks_like_a_secret(text: str) -> bool:
    return bool(_secrets_in(text))


def has_a_known_secret(text: str) -> bool:
    """Only what begins like one of a service, since files are full of what only looks random. And one in an address,
    unless that is this machine."""
    if any(kind.search(text) for kind in _SECRETS if kind is not _IN_ADDRESS):
        return True
    return any(not _ITSELF.match(text, one.end()) for one in _IN_ADDRESS.finditer(text))


def without_secrets(text: str) -> str:
    for start, end in sorted(_secrets_in(text), reverse=True):
        text = text[:start] + HIDDEN + text[end:]
    return text


def _secrets_in(text: str) -> list[tuple[int, int]]:
    """Where they are. None is in another."""
    found = [one.span() for kind in _SECRETS for one in kind.finditer(text)]
    found += [one.span(1) for one in _NAMED.finditer(text) if one[0].find(" is ") < 0 or _is_odd(one[1])]
    found += [one.span() for one in _WORD.finditer(text) if _is_random(one[0])]
    spans: list[tuple[int, int]] = []
    for start, end in sorted(found):
        if spans and start < spans[-1][1]:
            spans[-1] = spans[-1][0], max(end, spans[-1][1])
        else:
            spans.append((start, end))
    return spans


def _is_odd(word: str) -> bool:
    """No word of a sentence, such as `wrong`."""
    return any(one.isdigit() for one in word) or not word.strip(".,;:!?").isalpha()


def _is_random(word: str) -> bool:
    """Names of files and commits are long too. But they have words in them, or only the digits of a hash."""
    kinds = [any(map(kind, word)) for kind in (str.islower, str.isupper, str.isdigit)]
    longest = max((len(one) for one in re.findall(r"[a-z]+|[A-Z]+", word)), default=0)
    return all(kinds) and longest < 5
