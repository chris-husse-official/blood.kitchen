"""The versions of the schema. Each has a snapshot of it, and each after the first the SQL that leads to it."""

import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import yaml

STEP_4 = 1946379707  # what databases from before the versions have: the checksum of their schema, which is version 1
UNKNOWN = 1_000_000  # no version comes this far, so a number from here on is something else


class OtherSchema(Exception):
    """The database was made by a version of swarm.cafe with other tables."""


class NewerSchema(OtherSchema):
    """The database has a version that comes after all we know."""


class WithdrawnSchema(OtherSchema):
    """The database has a version that was wrong, and was replaced by one with another number."""


@dataclass(frozen=True)
class Chain:
    """`0001.sql` and so on are the snapshots. Beside a later one are its list of operations, `0002.yaml`, and the SQL
    made from that, `0002.run.sql`."""

    folder: Path  # of the versions
    schema: Path  # what a new database is made from

    def numbers(self) -> list[int]:
        """Those with a snapshot, ascending. The number of a withdrawn one is missing."""
        return sorted(int(path.stem) for path in self.folder.glob("*.sql") if re.fullmatch(r"\d{4}", path.stem))

    def last(self) -> int:
        return self.numbers()[-1]

    def snapshot(self, number: int) -> str:
        return self._file(number, "sql").read_text(encoding="utf-8")

    def before(self, number: int) -> int:
        """The version it starts from."""
        return int(yaml.safe_load(self._file(number, "yaml").read_text(encoding="utf-8"))["from"])

    def way(self, found: int) -> list[int]:
        """The versions to run, one after the other. None when it's the last."""
        way: list[int] = []
        number = self.last()
        while number > found:
            way.insert(0, number)
            number = self.before(number) if number > 1 else 0
        if number != found or found < 1:
            raise ValueError(f"no migration in {self.folder} starts from version {found}")
        return way

    def script(self, number: int) -> list[str]:
        """The statements of its SQL."""
        path = self._file(number, "run.sql")
        statements: list[str] = []
        statement = ""
        for part in re.split(r"(?<=;)", path.read_text(encoding="utf-8")):
            statement += part
            if sqlite3.complete_statement(statement):  # a semicolon can also be in a trigger, a text or a comment
                statements.append(statement.strip())
                statement = ""
        if tokens(statement):
            raise ValueError(f"{path} ends in the middle of a statement: {statement.strip()}")
        return statements

    def _file(self, number: int, kind: str) -> Path:
        return self.folder / f"{number:04}.{kind}"


CHAIN = Chain(Path(__file__).with_name("migrations"), Path(__file__).with_name("schema.sql"))
_SHARED = Path(__file__).parents[1] / "projects"
SHARED_CHAIN = Chain(_SHARED / "shared_migrations", _SHARED / "shared.sql")  # of what all projects share


def version_of(con: sqlite3.Connection, chain: Chain = CHAIN) -> int:
    """0: it's empty. Raises `OtherSchema`, `NewerSchema` or `WithdrawnSchema`."""
    found: int = con.execute("PRAGMA user_version").fetchone()[0]
    if found == STEP_4:
        return 1
    numbers = chain.numbers()
    if found in numbers:
        return found
    if found == 0 and con.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0] == 0:
        return 0
    path = next((file for _, name, file in con.execute("PRAGMA database_list") if name == "main"), "") or "The database"
    if numbers[-1] < found < UNKNOWN:
        raise NewerSchema(f"{path} was made by a newer version of swarm.cafe. Update swarm.cafe")
    if 0 < found < numbers[-1]:
        raise WithdrawnSchema(
            f"{path} was brought to version {found} of the tables, which was wrong and has been withdrawn. Put back "
            f"the copy that was made before that, and remove {path}-wal and {path}-shm"
        )
    raise OtherSchema(f"{path} was made with other tables than this version of swarm.cafe has.")


# ---- comparing schemas ----------------------------------------------------------------------------------------------


def shape(con: sqlite3.Connection) -> dict[tuple[str, str], str]:
    """The SQL of everything in a database by its type and name, without comments, spare spaces and quotes around names.
    What SQLite makes by itself is left out, such as the tables behind the search index."""
    hidden = {name for _, name, kind, *_ in con.execute("PRAGMA main.table_list") if kind == "shadow"}
    return {
        (kind, name): joined(map(_plain, tokens(sql)))
        for kind, name, sql in con.execute("SELECT type, name, sql FROM main.sqlite_schema WHERE sql IS NOT NULL")
        if name not in hidden and not name.startswith("sqlite_")
    }


def shape_of(sql: str) -> dict[tuple[str, str], str]:
    with closing(sqlite3.connect(":memory:")) as con:
        con.executescript(sql)
        return shape(con)


_TOKEN = re.compile(
    r"""(?P<nothing> \s+ | --[^\n]* | /\*.*?(?:\*/|\Z) )
    | [xX]?'(?:[^']|'')*'                                  # a text
    | "(?:[^"]|"")*" | `(?:[^`]|``)*` | \[[^\]]*\]         # a name in quotes
    | [^\W\d][\w$]*                                        # a name or a keyword
    | \d[\w.]*(?:(?<=[eE])[+-]\d+)?
    | \|\| | << | >> | <= | >= | <> | != | == | ->> | ->
    | .""",
    re.VERBOSE | re.DOTALL,
)
_NAME = re.compile(r"[^\W\d]\w*")


def tokens(sql: str) -> list[str]:
    """The words, texts and signs of SQL, as they are written."""
    return [found[0] for found in _TOKEN.finditer(sql) if found["nothing"] is None]


def joined(words: Iterable[str]) -> str:
    """SQL again. The same tokens always give the same text."""
    text = last = ""
    for word in words:
        text += word if not text or word in (")", ",", ".", ";") or last in ("(", ".") else f" {word}"
        last = word
    return text


def name_in(token: str) -> str:
    """The name that a token is, without its quotes."""
    if token[0] == "[":
        return token[1:-1]
    return token[1:-1].replace(token[0] * 2, token[0]) if token[0] in '"`' else token


def quoted(name: str) -> str:
    return '"{}"'.format(name.replace('"', '""'))


def _plain(token: str) -> str:
    if token[0] not in '"`[':
        return token
    name = name_in(token)
    return name if _NAME.fullmatch(name) else quoted(name)
