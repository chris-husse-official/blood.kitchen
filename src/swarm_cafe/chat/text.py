"""Finds the tags and references in a message. What is in code is neither."""

import re
import unicodedata

# a block that never ends goes on to the end of the text; code within a line never goes past an empty one.
# A line that begins with ``` and has another backtick after it starts no block: that's code within the line.
# In a list or a quote, a block begins behind their markers or further to the right, and so does its end
_FENCE = r"`{3,}(?=[^`\n]*$)|~{3,}"
_BLOCK = re.compile(
    rf"^ {{0,3}}({_FENCE}).*?(?:^ {{0,3}}\1[`~]*[ \t]*$|\Z)"
    rf"|^(?:[ \t>]|[-*+][ \t]|[0-9]{{1,9}}[.)][ \t])*({_FENCE}).*?(?:^[ \t>]*\2[`~]*[ \t]*$|\Z)",
    re.MULTILINE | re.DOTALL,
)
_INLINE = re.compile(r"(?<!`)(`+)(?!`)(?:(?!\n\s*\n).)+?(?<!`)\1(?!`)", re.DOTALL)
_TAG = re.compile(r"(?<![\w@/.+-])@(\w+(?:\.?-+\w+)*)")
_REFERENCE = re.compile(r"(?<![\w#/&])#([0-9]{1,18})(?!\w)")


def folded(name: str) -> str:
    """The same for every way to write a name: in upper or lower case, and with ö as one character or as two."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def tags(text: str) -> list[str]:
    """In order, each once. Whether somebody has that tag, only the team knows."""
    prose = _without_code(unicodedata.normalize("NFC", text))
    return list(dict.fromkeys(folded(tag) for tag in _TAG.findall(prose)))


def references(text: str) -> list[int]:
    """The numbers of tickets, in order, each once. Whether there is such a ticket, only the database knows."""
    return list(dict.fromkeys(int(number) for number in _REFERENCE.findall(_without_code(text))))


def _without_code(text: str) -> str:
    return _INLINE.sub("`", _BLOCK.sub("`", text))
