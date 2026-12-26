"""The website has one dark theme, and every colour comes from it."""

import re
from pathlib import Path

import pytest

from website.npm import WEB

THEME = WEB / "src/theme.css"
# the names of CSS that a colour can have, without those that only repeat another colour, like currentColor
NAMES = """
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood
cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray
darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue
firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew
hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid
mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen
paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown
royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow
springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
""".split()
NAME = rf"(?<![\w-])(?:{'|'.join(NAMES)})(?![\w-])"
WRITTEN = re.compile(
    r"(?<![\w&-])#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})(?![\w-])|\b(?:rgb|hsl|hwb|(?:ok)?lab|(?:ok)?lch)a?\(", re.I
)
# a name is only a colour where one can stand. In a text it's a word
IN_CSS = re.compile(rf"[\w-]+\s*:[^;{{}}]*?{NAME}", re.I)
IN_CODE = re.compile(
    rf"(?:colou?r|background|fill|stroke|border|outline|shadow)\w*[\"']?\s*[:=]\s*\{{?\s*[\"'`][^\"'`]*?{NAME}", re.I
)


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def themes_in(css: str) -> dict[str, dict[str, str]]:
    """The values of every block that sets the background, by its selector. A repeated one counts as another theme."""
    themes: dict[str, dict[str, str]] = {}
    for selector, block in re.findall(r"([^{};]+)\{([^{}]*)\}", without_comments(css)):
        values = {name: value.strip() for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+)", block)}
        if "--bg" in values:
            name = selector.strip()
            themes[f"{name}, again" if name in themes else name] = values
    return themes


def luminance(colour: str) -> float:
    """How bright a colour like #1a1d21 is, from 0 to 1, as WCAG defines it."""
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def colours_in(text: str, *, css: bool) -> list[str]:
    names = IN_CSS if css else IN_CODE
    return [found[0] for pattern in (WRITTEN, names) for found in pattern.finditer(without_comments(text))]


def sources() -> list[Path]:
    """All code and stylesheets. A picture file has colours of its own, like a photo."""
    kinds = {".css", ".ts", ".tsx"}
    return [file for file in sorted((WEB / "src").rglob("*")) if file.suffix in kinds and file != THEME]


def colours_outside_the_theme() -> list[str]:
    return [
        f"{file.relative_to(WEB)}: {colour}"
        for file in sources()
        for colour in colours_in(file.read_text(), css=file.suffix == ".css")
    ]


@pytest.mark.rule("R10.8-1")
def test_there_is_one_theme_and_it_is_dark():
    themes = themes_in(THEME.read_text())
    assert list(themes) == [":root"]
    assert luminance(themes[":root"]["--bg"]) < 0.1
    assert themes[":root"]["--bg"] == "#1a1d21"
    assert "color-scheme: dark" in THEME.read_text()


@pytest.mark.rule("R10.8-1")
def test_no_component_has_a_colour_of_its_own():
    assert sources()
    assert colours_outside_the_theme() == []


def test_every_value_that_is_used_is_in_the_theme():
    known = themes_in(THEME.read_text())[":root"].keys()
    used = {name for file in sources() for name in re.findall(r"var\((--[\w-]+)", file.read_text())}
    assert used and used <= known, f"not in the theme: {sorted(used - known)}"


def test_a_second_theme_is_found():
    first = ":root { --bg: #000; }"
    assert len(themes_in(first)) == 1
    assert len(themes_in(f"{first} [data-theme='light'] {{ --bg: #fff; }}")) == 2
    assert len(themes_in(f"{first} @media (prefers-color-scheme: light) {{ :root {{ --bg: #fff }} }}")) == 2


@pytest.mark.parametrize(
    "css",
    ["a { color: #fff; }", "a { border: 1px solid Red; }", "a { color: rgb(0 0 0); }", "a { color: oklch(1 0 0); }"],
)
def test_a_colour_in_a_stylesheet_is_found(css: str):
    assert colours_in(css, css=True)


@pytest.mark.parametrize(
    "code", ["<i style={{ color: 'red' }} />", '<path fill="white" />', "const c = '#e01e5a'", "x = 'hsl(1, 2%, 3%)'"]
)
def test_a_colour_in_a_component_is_found(code: str):
    assert colours_in(code, css=False)


def test_what_only_looks_like_a_colour_is_none():
    assert (
        colours_in("a { color: var(--accent); white-space: pre; background: transparent; } /* #fff */", css=True) == []
    )
    assert colours_in("<p title='#general'>The red button is brown now</p>", css=False) == []
