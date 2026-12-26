"""`python -m reviews prepare|verdicts|serve|status|finish|close|stop --root <worktree>`. Each prints a line of JSON."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from reviews import changes, rounds, server


def main() -> int:
    of = argparse.ArgumentParser(add_help=False)
    of.add_argument("--root", type=Path, default=Path("."), help="the worktree of the branch")
    parser = argparse.ArgumentParser(prog="python -m reviews")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare", parents=[of], help="start the next round, or bring this one up to date")
    commands.add_parser("verdicts", parents=[of], help="take an agent's verdicts").add_argument("file", type=Path)
    commands.add_parser("serve", parents=[of], help="start the server, unless it's running")
    commands.add_parser("status", parents=[of], help="how far the owner is")
    commands.add_parser("finish", parents=[of], help="write the answers into the branch's file, and list the comments")
    closing = commands.add_parser("close", parents=[of], help="say what came of a comment whose screen stays as it is")
    closing.add_argument("stories", nargs="+", metavar="story")
    closing.add_argument("--outcome", required=True)
    commands.add_parser("stop", parents=[of], help="stop the server; the answers stay")
    try:
        print(json.dumps(_run(parser.parse_args()), ensure_ascii=False))
    except changes.ReviewFailed as failed:
        print(failed, file=sys.stderr)
        return 1
    return 0


def _run(options: argparse.Namespace) -> dict[str, Any]:
    if not options.root.is_dir():
        raise changes.ReviewFailed(f"There is no folder {options.root}")
    root = Path(changes.git(options.root, "rev-parse", "--show-toplevel").decode().rstrip("\n"))
    match options.command:
        case "prepare":
            return rounds.prepare(root)
        case "verdicts":
            try:
                entries = json.loads(options.file.read_text())
            except (OSError, ValueError) as wrong:
                raise changes.ReviewFailed(f"{options.file} can't be read: {wrong}") from None
            return rounds.judge(root, entries)
        case "serve":
            return server.serve(root)
        case "status":
            return server.status(root)
        case "finish":
            return rounds.finish(root)
        case "close":
            return rounds.close(root, options.stories, options.outcome)
        case _:
            return server.stop(root)


if __name__ == "__main__":
    sys.exit(main())
