#!/usr/bin/env python3
"""Stands in for `claude setup-token`. It draws like Claude Code 2.1.357, and does what `play.json` beside it says."""

import json
import os
import signal
import sys
import time
import tty
from pathlib import Path

HERE = Path(__file__).parent
PLAY = json.loads((HERE / "play.json").read_text())
LINK = "https://claude.ai/oauth/authorize?code=true&client_id=9d1c&state=" + "s" * 300


def draw(text: str) -> None:
    os.write(1, text.encode())


def words(text: str) -> str:
    """Only the words, each put into its column."""
    said, column = "", 1
    for word in text.split(" "):
        said += f"\x1b[{column}G{word}"
        column += len(word) + 1
    return said


def show_link() -> None:
    draw(f"\r\r\n{words("Browser didn't open? Use the URL below to sign in")}\r\r\n\r\r\n")
    draw(f"\x1b]8;id=1x;{LINK}\x07\x1b[38;5;248m{LINK}\x1b[39m\x1b]8;;\x07\r\r\n\r\r\n")
    draw(f"{words(' Paste code here if prompted')}\r\r\n\x1b[2G> \x1b[7m \x1b[27m\r\r\n\x1b[3C\x1b[1A")


def read_code() -> str:
    code = ""
    while True:
        time.sleep(PLAY.get("reads_after", 0))
        there = os.read(0, 1000).decode()
        if there == "\r":  # like the real one, it takes Enter within a piece of text as text
            return code
        code += there
        draw(there)


def main() -> None:
    if PLAY.get("stubborn"):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    tty.setraw(0)
    seen = {
        "arguments": sys.argv[1:],
        "pid": os.getpid(),
        "variables": dict(os.environ),
        "terminal": all(map(os.isatty, (0, 1, 2))),
        "columns": os.get_terminal_size().columns,
    }
    (HERE / "seen.tmp").write_text(json.dumps(seen))
    (HERE / "seen.tmp").rename(HERE / "seen.json")
    draw(f"\x1b[?25l\x1b7\x1b8\x1b[38;5;174m{words('Welcome to Claude Code v2.1.357')}\x1b[39m\r\r\n\r\r\n")
    for star in "·✢*✶✻✽":
        draw(f"\r{star}{words('  Opening browser to sign in…')}")
        time.sleep(0.02)
    if PLAY.get("link"):
        show_link()
    while code := PLAY.get("code"):
        if (given := read_code()) == code:
            break
        wrong = words("   That does not look like the full code.")
        draw(f"\x1b[1B\r\x1b[2G\x1b[38;5;211m✘{wrong} {given}\x1b[39m\x1b[1A")
    draw("\x1b[2B")
    for piece in PLAY.get("draws", []):
        draw(piece)
        time.sleep(0.05)
    time.sleep(PLAY.get("stays", 0))
    sys.exit(PLAY.get("exits", 0))


main()
