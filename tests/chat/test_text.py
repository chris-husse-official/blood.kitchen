"""Which tags and references are in a text, and what only looks like one."""

import pytest

from swarm_cafe.chat.text import references, tags


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("@dev-lead and @QA-Lead, look", ["dev-lead", "qa-lead"]),
        ("ask @coder. Or (@coder)", ["coder"]),
        ("write to ada@example.com", []),
        ("`@types/node` and\n```\n@coder\n```", []),
        ("@JÖRG-MÜLLER", ["jörg-müller"]),
        ("@jo\u0308rg-mu\u0308ller", ["jörg-müller"]),  # the same letters, each written as two characters
        ("**@coder**: @dr.-müller's plan", ["coder", "dr.-müller"]),
        ("https://example.com/@ada and a@ @ @- b", []),
        ("``a ` @coder`` but @dev-lead", ["dev-lead"]),
        ("~~~sh\n@coder\n```\n@coder\n~~~\n@dev-lead", ["dev-lead"]),
        ("```\n@coder, and it never ends", []),
        ("```make``` fails. @coder", ["coder"]),  # code within a line, not the start of a block
        ("~~~ `sh` ~~~\n@coder", []),
        ("- ```\n  @a\n\n  @types/node\n  ```\n- @coder", ["coder"]),  # in a list, in a quote, and in both
        ("1. ~~~\n   @a\n\n   @b\n   ~~~\n@coder", ["coder"]),
        ("> ```\n> @a\n>\n> @b\n> ```\n> @coder", ["coder"]),
        ("> - ```sh\n>   @a\n>\n>   @b\n>   ```\n@coder", ["coder"]),
        ("- One\n    - Two\n\n      ```\n      @a\n\n      @b\n      ```\n@coder", ["coder"]),
        ("```\n    ```\n@a\n\n@b\n```\n@coder", ["coder"]),  # what is indented more doesn't end it
        ("-```\n@coder", ["coder"]),  # no list
        ("a lonely ` before @coder\n\nand ` after", ["coder"]),
    ],
)
def test_tags(text: str, found: list[str]):
    assert tags(text) == found


@pytest.mark.rule("R3.2-2")
def test_references():
    assert references("as in #12, #13 and #12") == [12, 13]
    assert references("`#12` or issue#4 or #dev") == []
    assert references("(#7) but not #7a, page/#8 or &#9;") == [7]
    assert references(f"#{10**30} is more than a ticket can have") == []
