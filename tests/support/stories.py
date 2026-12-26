"""How a test sees what a story that a real model wrote says."""

import re

# That something isn't part of it (R4.1-4). What a rule refuses or limits doesn't count: "Only 0 to 100 are fine"
LEAVES_OUT = re.compile(
    r"(n['’]t|\bnot) (be )?(includ|cover|(a )?part of|about\b|in scope)"
    r"|\b(leav(e|es|ing)|left) out\b|\bexclud(e|es|ed|ing)\b|\bout(side)? of (the )?scope\b",
    re.IGNORECASE,
)
