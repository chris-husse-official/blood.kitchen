# Step 4b: proved migrations, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After an update of swarm.cafe, `swarmcafe serve` brings an existing database to the new schema, and nothing in it is lost or changed.

**Architecture:** The swarm itself only runs saved SQL: `swarm_cafe/store/` knows the versions, copies the database and migrates it in one transaction. Everything that makes and judges a migration is a developer's tool, the package `migrations/` beside `checks/` and `ci/`: it compares schemas, generates the SQL, proves it with CQL and tries it on fuzzed data. Both work on a `Chain`, a folder of versions, so that an example chain in the tests takes the same way as the real one.

**Tech Stack:** Python 3.14 standard library, PyYAML, SQLite, CQL 20261207 on Java 21, E 3.2.5, pytest, DVC, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-27-step-4b-migrations-design.md` ("the record"). Where this plan and the record disagree, the record wins.

## Global Constraints

- No migration removes saved data. There is no `drop`, no declared loss and no approval for one (B6).
- The operations are `add_table`, `add_column`, `rename`, `rebuild` and `loosen`, and no other. There is no SQL or CQL written by hand in a migration.
- A timeout, an error or a missing result of CQL is a refusal, never a pass. CQL's options are only `always_reload`, `e_path` and `timeout`.
- Versions count from 1. `user_version` 1946379707 counts as version 1.
- Every copy is kept (B7). `merge-requests.db` is left alone (B5).
- `src/` imports nothing from `migrations/`, `checks/` or `tests/`, and needs neither Java nor CQL.
- Neither `check` nor `verify` asks a model. `check` runs no proof.
- `docs/design/**` is protected: only Task 1 changes it, through `/apply-decision`.
- A refusal says what's wrong and how to fix it (R1.1-5). Texts for people follow the tone of the ones around them.
- `pyright` is strict for `src`, `checks`, `ci` and from Task 3 on `migrations`. Lines have at most 120 characters.
- Every command that runs `uv` begins with `unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV;`. `<pytest>` below means `unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m pytest`.
- Tests put their folders under pytest's `tmp_path`, never in `~/.swarmcafe`.
- The trials in `.cache/spike/` (`cql/gen.py`, `fuzz/fuzz.py`, `rules/implies.py`) and apuntalo's `src/tools/migrations/` and `src/tools/objects-generator/migration_*.py` (in `/home/openclaw/Projects/apuntalo.co`) are there to read, not to import or copy whole.
- Every task ends with a commit that names its files (`git add -- <path>…`) and has the attribution trailer. The architecture page that describes what a task builds changes in the same commit.

## Review Focus

- **The swarm was killed, so the latest messages are only in `swarm.db-wal`:** the copy and the migrated database both have them. Test in Task 6.
- **Somebody updates after a long time, over several versions at once:** all migrations run in one transaction, and a failure in the last one undoes the first too. Test in Task 6.
- **You put a copy back while `swarm.db-wal` of the newer database is still there:** SQLite would mix the two. Every text that tells you to put back a copy says to remove `swarm.db-wal` and `swarm.db-shm` too. Test in Task 6.
- **`swarmcafe tickets` is reading while `serve` migrates:** the reader sees the old state to its end, and the migration doesn't fail. Test in Task 6.
- **Two copies within one second, or a clock that was put back:** no copy ever replaces another. Test in Task 6.

## Files

| Path | What it's for |
|---|---|
| `src/swarm_cafe/store/versions.py` | `Chain`: the versions in a folder, their snapshots and SQL; which version a database has; comparing schemas without comments |
| `src/swarm_cafe/store/migrating.py` | the copy, and running the missing migrations |
| `src/swarm_cafe/store/migrations/` | `0001.sql`; for each later version `0002.yaml` (its list), `0002.sql` (snapshot), `0002.run.sql`, `0002.proof.json` |
| `src/swarm_cafe/store/db.py`, `cli.py`, `home.py`, `chat/search.py`, `checks/try_task.py` | change |
| `migrations/schema.py` | tables, columns, references, rules and unique indexes, read from a schema |
| `migrations/operations.py` | the operations, the file with their list, drafting them, and the `Plan` they give |
| `migrations/sql.py` | the SQL of a plan |
| `migrations/rules.py` | whether the old rules guarantee a new one, by trying all combinations |
| `migrations/cql.py`, `migrations/tools.py`, `migrations/prove.py` | the CQL programs; CQL and E in fixed versions; the whole proof and its record |
| `migrations/fuzz.py`, `migrations/trial.py` | fuzzed databases; migrating one and comparing every value |
| `migrations/make.py`, `migrations/check.py` | `just migration`; what `check` looks at |
| `tests/migrations/` | the tests, `example/` (a chain that follows version 1) and `recorded/` (databases) |
| `tests/support/recorded.py` | records databases in the middle of a scripted epic |

---

### Task 1: Apply decision 26

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T11-interruptions-and-failures.md`, `docs/decision-log.md` (by `/apply-decision`)

- [x] **Step 1:** Run `/apply-decision 26` in a fresh agent. Expected: R11.1-1 reads "Messages, tickets, reviews and finished work survive a stop, a crash, a restart of the machine or an update of swarm.cafe."
- [x] **Step 2:** Run `<pytest> tests/checks/test_rules.py -q`. Expected: all pass.

### Task 2: The links of the documents

Complexity: simple
Conducted by the main session.

**Files:** only what `/reconcile-links` has to correct under `docs/`

- [x] **Step 1:** Run `just links-check`, and `/reconcile-links` when it reports something. Expected: `just links-check` exits 0.
- [x] **Step 2:** Commit what changed, by name. Nothing changed: no commit.

### Task 3: Versions, operations and the SQL

Complexity: high

**Files:**
- Create: `src/swarm_cafe/store/versions.py`, `src/swarm_cafe/store/migrations/0001.sql` (a copy of `schema.sql`), `migrations/__init__.py`, `migrations/schema.py`, `migrations/operations.py`, `migrations/sql.py`
- Modify: `pyproject.toml` (`migrations` in pyright's `include` and `strict`)
- Test: `tests/migrations/test_schema.py`, `tests/migrations/test_operations.py`, `tests/migrations/test_sql.py`, `tests/store/test_versions.py`

**Interfaces, produced:**

```python
# swarm_cafe/store/versions.py
@dataclass(frozen=True)
class Chain:
    folder: Path   # of the versions
    schema: Path   # what a new database is made from
    def numbers(self) -> list[int]           # those with a snapshot, ascending; a withdrawn number is missing
    def last(self) -> int
    def snapshot(self, number: int) -> str
    def before(self, number: int) -> int     # `from` in its .yaml
    def way(self, found: int) -> list[int]   # the versions to run, one after the other; [] when it's the last
    def script(self, number: int) -> list[str]  # the statements of .run.sql, split with sqlite3.complete_statement
CHAIN: Chain
STEP_4 = 1946379707
def version_of(con: sqlite3.Connection, chain: Chain = CHAIN) -> int  # 0: empty. Raises OtherSchema, NewerSchema, WithdrawnSchema
def shape(con: sqlite3.Connection) -> dict[tuple[str, str], str]      # (type, name) -> SQL without comments, spare spaces and quotes around names
def shape_of(sql: str) -> dict[tuple[str, str], str]

# migrations/schema.py
@dataclass(frozen=True) class Column: name: str; type: str; required: bool; generated: bool
@dataclass(frozen=True) class Reference: columns: tuple[str, ...]; table: str; to: tuple[str, ...]
@dataclass(frozen=True) class Rule: name: str | None; text: str
@dataclass(frozen=True) class Unique: name: str; columns: tuple[str, ...]; where: str | None
@dataclass(frozen=True) class Table:
    name: str; columns: tuple[Column, ...]; key: tuple[str, ...]; without_rowid: bool
    references: tuple[Reference, ...]; rules: tuple[Rule, ...]; unique: tuple[Unique, ...]
def tables(sql: str) -> dict[str, Table]   # no virtual tables and none of theirs

# migrations/operations.py
class Refused(Exception): reasons: list[str]
@dataclass(frozen=True) class Old: column: str
@dataclass(frozen=True) class Constant: value: str | int | float | None
@dataclass(frozen=True) class Change: new: Table; old: Table | None; columns: dict[str, Old | Constant]  # old None: a new, empty table
@dataclass(frozen=True) class Plan: old: dict[str, Table]; new: dict[str, Table]; changes: tuple[Change, ...]
type Operation = AddTable | AddColumn | Rename | Rebuild | Loosen
def read(text: str) -> tuple[int, list[Operation]]          # `from` and `operations`
def write(before: int, operations: list[Operation]) -> str
def draft(old: str, new: str, given: list[Operation]) -> tuple[list[Operation], list[str]]  # what is still missing, in words
def plan(old: str, new: str, operations: list[Operation]) -> Plan   # raises Refused with all reasons

# migrations/sql.py
def script(plan: Plan, old: str, new: str) -> str
```

`OtherSchema` moves from `db.py` to `versions.py`, `db.py` imports it. `NewerSchema` and `WithdrawnSchema` are kinds of it. A found number is newer when it's above the last one and below 1,000,000; any other unknown one is `OtherSchema`.

- [x] **Step 1: Write the failing tests of the versions**

```python
def test_a_database_of_step_4_has_version_1()              # user_version 1946379707 -> 1
def test_a_changed_comment_is_no_other_schema()            # shape_of(sql) == shape_of(sql with other comments and spaces)
def test_the_way_leaves_out_a_withdrawn_version(tmp_path)  # 1, 3 (from 1): way(1) == [3]; version_of with 2 raises WithdrawnSchema
def test_a_newer_and_an_unknown_version_are_told_apart()   # 7 -> NewerSchema; 0 with tables, 12345678 -> OtherSchema
def test_the_first_snapshot_is_the_schema_of_step_4()      # zlib.crc32(0001.sql) & 0x7FFFFFFF == STEP_4
def test_a_new_database_has_the_shape_of_the_last_snapshot()
```

- [x] **Step 2:** Run `<pytest> tests/store/test_versions.py -q`. Expected: FAIL, no module `versions`.
- [x] **Step 3: Implement `versions.py`.** A trigger contains semicolons, so statements are never split at them by hand.
- [x] **Step 4: Write the failing tests of the schema and the operations.** Each uses small schemas written in the test, and the first one also ours.

```python
def test_our_schema_is_read_completely()     # 44 tables; ticket's generated column; chat_seen and chat_holds have key ();
                                             # rule -> version over two columns; every CHECK found, also those within a column
def test_a_new_column_a_new_table_and_a_longer_list_are_drafted()
def test_a_required_new_column_asks_for_its_start()          # missing == ["version.size: which value do old rows get? Set `start`"]
def test_a_column_that_is_gone_is_refused()                  # "nothing may be removed", and how to write a rename
def test_a_table_that_is_gone_is_refused()
def test_a_rename_is_never_guessed()                         # one column gone, one new: refused until `rename` is given
def test_given_operations_are_kept_when_the_schema_changes_again()
def test_unknown_operations_are_refused(word)                # drop, move, split, merge, sql, cql, convert
def test_another_type_is_refused()                           # INTEGER to TEXT
def test_a_start_of_the_wrong_type_or_null_in_a_required_column_is_refused()
def test_a_changed_rule_needs_loosen_unless_it_names_a_new_column()
def test_operations_that_dont_give_the_new_schema_are_refused()   # names each difference
def test_what_is_written_is_read_again()
```

- [x] **Step 5: Implement `schema.py` and `operations.py`.** Columns, keys, references and indexes come from SQLite's `table_xinfo`, `foreign_key_list` and `index_list`. Only rules are read from the text, by balanced parentheses. A virtual table is recognised by `CREATE VIRTUAL` at the beginning, not by the word: `ticket` has a column with it. The file's form:

```yaml
from: 1
operations:
  - add_table: {table: example}
  - add_column: {table: version, column: size, start: normal}
  - rename: {table: ticket, from: source, to: origin}   # a table: {table: note, to: remark}
  - rebuild: {table: run}
  - loosen: {table: ticket, rule: approval}             # the name of the rule, or the column it belongs to
```

- [x] **Step 6: Write the failing tests of the SQL.** `migrated(old, new, operations, rows)` in `tests/migrations/conftest.py` fills an old database, runs the script with foreign keys off in one transaction and returns the connection.

```python
def test_every_operation_gives_the_schema_of_a_new_database()   # shape(con) == shape_of(new), for each operation and all together
def test_all_values_stay()                                      # also NULL, '', '\0', -0.0, 2**63 - 1, and rows with a reference to themselves
def test_circular_references_survive_a_rebuild()                # ticket <-> step, foreign_key_check is empty
def test_a_table_that_refers_to_a_renamed_one_follows()
def test_tables_without_a_key_keep_their_rowid()
def test_triggers_dont_see_the_migration()                      # one that refuses every insert and delete
def test_the_search_index_stays_unless_its_definition_changes()
```

- [x] **Step 7: Implement `sql.py`.** In this order: drop all triggers and views; for every table whose text differs create `new <name>`, copy, drop the old one, rename; create the new tables; create the indexes of these tables, those that are new or changed, and all views and triggers; when the definition of the search index has changed, drop it and create it empty. The script has no `BEGIN`, no `COMMIT` and no `PRAGMA`.
- [x] **Step 8:** Run `<pytest> tests/migrations tests/store -q`. Expected: all pass.
- [x] **Step 9: Commit** "store: versions of the schema, and migrations as operations".

### Task 4: Fuzzed databases

Complexity: medium

**Files:**
- Create: `migrations/fuzz.py`, `migrations/trial.py`
- Test: `tests/migrations/test_fuzz.py`, `tests/migrations/test_trial.py`
- Modify: `pyproject.toml` (the marker `migrations: migrates fuzzed and recorded databases, in a heavy part, which dvc.lock records`), `checks/run.py` (`ALWAYS` leaves out `migrations`)

**Interfaces:**
- Consumes: `Table`, `tables`, `Plan`, `Change`, `Old`, `Constant`, `script`, `shape`, `shape_of` (Task 3).
- Produces:

```python
# migrations/fuzz.py
class NotReached(Exception): targets: list[str]
def fill(con: sqlite3.Connection, schema: str, *, seed: int, rows: int = 60) -> None   # raises NotReached
def seeds() -> list[int]   # [1, 2, 3], and two random ones when MIGRATION_SEEDS=new
# migrations/trial.py
def expected(con: sqlite3.Connection, plan: Plan) -> dict[str, Counter[tuple[object, ...]]]   # before the migration, from the plan alone
def compare(con: sqlite3.Connection, plan: Plan, wanted: dict[str, Counter[tuple[object, ...]]], new: str) -> list[str]
def try_out(old: str, new: str, plan: Plan, script: str, folder: Path, seed: int) -> list[str]   # problems, each with the seed
```

- [x] **Step 1: Write the failing tests of the generator**

```python
@pytest.mark.migrations
@pytest.mark.parametrize("seed", range(1, 9))
def test_our_schema_is_filled_completely(seed)      # no NotReached; every table has rows; foreign_key_check and integrity_check are clean
def test_every_target_is_named_when_it_isnt_reached()   # a CHECK that no row can meet: NotReached names the table and the column
def test_the_same_seed_gives_the_same_database()
def test_the_generator_knows_no_table_of_ours()     # the source of fuzz.py contains no name of a table with an underscore
def test_unusual_values_occur()                     # '', a NUL character, an emoji, more than 4,000 characters, 2**63 - 1, -(2**63), -0.0
```

- [x] **Step 2: Implement `fill`.** Triggers are left out and foreign keys are off while it works. A row that SQLite refuses is drawn again only in columns that its message names. Links to missing rows are pointed to existing ones at the end, and a row goes only when that isn't possible. Targets (each optional column NULL and not NULL, each value of a list `IN (…)` but not of `NOT IN`) are aimed at by setting that column first, again and again until all are reached or 20 rounds are over.
- [x] **Step 3: Write the failing tests of the comparison.** Each wrong script is the right one with one change in its text.

```python
@pytest.mark.parametrize("wrong", ["a row less", "a row twice", "two columns swapped", "NULL becomes ''", "a number becomes a text",
                                   "text cut at the NUL character", "another start value", "an index missing", "a trigger missing"])
def test_wrong_sql_behind_a_right_list_is_found(wrong, tmp_path)   # try_out names the table
def test_the_right_sql_has_no_problem(tmp_path)
```

- [x] **Step 4: Implement `trial.py`.** Values are compared with their type and exactly: texts as bytes, and `-0.0` differs from `0.0`. `expected` never looks at the script.
- [x] **Step 5:** Run `<pytest> tests/migrations/test_fuzz.py tests/migrations/test_trial.py -q -m "migrations or not migrations"`. Expected: all pass, in less than two minutes.
- [x] **Step 6: Commit** "migrations: fuzzed databases, compared value by value".

### Task 5: The proof

Complexity: high

**Files:**
- Create: `migrations/rules.py`, `migrations/cql.py`, `migrations/tools.py`, `migrations/prove.py`
- Modify: `pyproject.toml` (the marker `proofs: runs CQL, in a heavy part, which dvc.lock records`), `checks/run.py` (`ALWAYS` leaves out `proofs`), `ci/release.py` and `tests/ci/test_release.py`
- Test: `tests/migrations/test_rules.py`, `tests/migrations/test_cql.py`, `tests/migrations/test_tools.py`, `tests/migrations/test_proofs.py`

**Interfaces:**
- Consumes: `Table`, `Rule`, `Unique`, `Plan`, `Change` (Task 3).
- Produces:

```python
# migrations/rules.py
@dataclass(frozen=True) class Holds: combinations: int
@dataclass(frozen=True) class Broken: example: dict[str, object]
@dataclass(frozen=True) class Unknown: why: str
def guaranteed(rule: str, change: Change) -> Holds | Broken | Unknown        # by the old rules and the constants
def still_unique(unique: Unique, change: Change) -> Holds | Broken | Unknown
# migrations/cql.py
def programs(plan: Plan, e_path: str) -> dict[str, str]   # one for each changed table that has an old one
# migrations/tools.py
@dataclass(frozen=True) class Tools: java: Path; cql: Path; e: Path
def ready() -> Tools                                      # fetches, checks and builds what is missing, in .cache/migrations/
# migrations/prove.py
class NotProved(Exception): reasons: list[str]
def prove(chain: Chain, number: int, say: Callable[[str], None]) -> str   # the text of the .proof.json
def fits(chain: Chain, number: int) -> list[str]          # why the saved proof isn't about these files; starts no Java
def main() -> int                                         # python -m migrations.prove <folder>…: proves every version in them anew
```

- [x] **Step 1: Write the failing tests of the rules** with the nine cases of the trial (`.cache/spike/rules/implies.py`) and their results: five `Holds`, four `Broken` with an example. Then:

```python
@pytest.mark.parametrize("rule", ["json_type(files) = 'array'", "epic = id", "length(text) > 3", "a + b = 1", "'x' = state", "n < 5"])
def test_a_rule_that_compares_anything_else_is_unknown(rule)
def test_the_same_rule_over_renamed_columns_holds()              # also one with JSON
def test_the_same_rule_over_a_new_column_isnt_the_same()
def test_a_required_column_is_never_null_in_a_combination()
def test_more_than_a_million_combinations_are_unknown()
def test_a_unique_index_over_more_columns_holds()                # an old one over some of them guarantees it
def test_a_new_unique_index_over_old_data_is_broken_or_unknown()
```

- [x] **Step 2: Implement `rules.py`.** A rule can be tried only if every column in it is the subject of `CASE`, or stands directly before `=`, `<>`, `!=`, `IS`, `IS NOT`, `IN` or `NOT IN` with a fixed value, NULL or a list of fixed values behind it, and only `AND`, `OR`, `NOT`, parentheses, `CASE` and `+` between such comparisons connect them. Old rules that don't fit this are left out as assumptions, which only makes the proof stricter. SQLite evaluates the combinations, and a rule that is NULL counts as met, as in a `CHECK`.
- [x] **Step 3: Write the failing tests of the CQL programs**

```python
def test_a_program_has_only_the_table_and_its_neighbours()
def test_only_the_three_options_are_used()                 # always_reload, e_path, timeout; nothing that ends in _unsafe
def test_a_table_without_a_key_is_told_apart_by_its_rowid()   # no rule says that all rows of chat_seen are the same
def test_names_of_tables_and_columns_cant_clash_with_cql()    # a column "commit", "text" or "order"
def test_what_cql_cant_state_is_left_to_the_rules()        # a condition with several values, as in OneTaskPerWorktree
```

- [x] **Step 4: Implement `cql.py`** after `.cache/spike/cql/gen.py`, with one correction: that one writes a key rule without a condition for tables without a primary key, which claims that they have at most one row. Such tables get their rowid as a column and as the key.
- [x] **Step 5: Publish CQL.** Owner's ruling B9 allows it. The jar is `/home/openclaw/Projects/apuntalo.co/src/tools/migrations/vendor/cql-20261207.jar`, SHA-256 `851821a415f8b804b447bee459407cb1f2a36abf58fde15ff212ea96aabf3168`. Next to it go `CQL-LICENSE.txt` (the section "License" of CQL's README word for word, the text of BSD 3 that it links to, and where the jar comes from) and CQL's `THIRD_PARTY.md`. Only these three files.

```bash
gh release create tools-cql-20261207 --repo swarm-cafe/swarm.cafe --target main --latest=false --title "CQL 20261207, for proving migrations" --notes-file <notes> cql.jar CQL-LICENSE.txt THIRD_PARTY.md
```

  Expected: `gh release view --repo swarm-cafe/swarm.cafe --json tagName` still names a `v…` release as the latest, and the downloaded jar has the checksum above. If the release exists already with that jar, this step is done.
- [x] **Step 6:** The notes of swarm.cafe's own releases must not start at that tag: `release()` in `ci/release.py` passes `--notes-start-tag` with the newest tag that fits `VERSION`, when there is one. Test: `test_the_notes_start_at_the_last_release_of_swarm_cafe`.
- [x] **Step 7: Write the failing tests of the tools, then implement `tools.py`** in the manner of `checks/tlc.py`: a file with a wrong checksum is refused and not kept, a download that breaks off leaves nothing, and what is there and right isn't fetched again. E comes from `https://wwwlehre.dhbw-stuttgart.de/~sschulz/WORK/E_DOWNLOAD/V_3.2/E.tgz`, SHA-256 `074c8e5fc3062476341ce790fd15ad8004d322d6b6627844bd2768a8830bd4ae`, built with `./configure` and `make`, the program is `PROVER/eprover`. The archive is unpacked into a new folder with `filter="data"`, or `"tar"` if E doesn't build otherwise.
- [x] **Step 8: Write the failing tests of the whole proof.** They use CQL and are marked `proofs`.

```python
def test_each_operation_is_proved()                 # on a small schema with references, one that is circular
@pytest.mark.parametrize("wrong", ["rows lost", "a value lost", "two columns swapped", "a value invented",
                                   "a reference broken", "uniqueness broken"])
def test_a_wrong_migration_is_refuted(wrong)        # CQL says "no result", it isn't only out of time
def test_a_stricter_rule_is_refused()               # by rules.py, before CQL starts
def test_a_reference_to_a_new_table_needs_null()
def test_out_of_time_an_error_and_no_result_are_refusals(monkeypatch)   # with a stand-in for java, unmarked
def test_nothing_is_left_running()                  # no java and no eprover after a pass, a refusal and Ctrl-C
def test_a_proof_no_longer_fits_after_any_change()  # one letter in either snapshot, the list or the SQL. Unmarked, without Java
```

- [x] **Step 9: Implement `prove.py`.** Rules first, then the CQL programs, two at a time, each with a limit of 120 s and `-Xmx4g`. The JVM never ends by itself: it's stopped with its whole process group once the last line, `query Zend =`, is there. A wrong migration for the tests is a plan whose query was changed while the facts to prove stay those of the right one. The record holds SHA-256 hashes of both snapshots without comments, the list, the SQL and each CQL program, the versions of CQL and E, and per table what was proved and how: `cql`, `combinations` or `same rule`. `fits` makes the programs again and compares.
- [x] **Step 10:** Run `<pytest> tests/migrations -q -m "proofs or not proofs"`. Expected: all pass. The refuted ones take a few seconds each.
- [x] **Step 11: Commit** "migrations: every migration is proved with CQL".

### Task 6: Migrating at the start of the swarm

Complexity: high

**Files:**
- Create: `src/swarm_cafe/store/migrating.py`
- Modify: `src/swarm_cafe/store/db.py`, `src/swarm_cafe/cli.py` (`serve`, `_store`, `_saved`, `_other_version`, `remove`), `src/swarm_cafe/home.py`, `src/swarm_cafe/chat/search.py`, `checks/try_task.py` (`_store`), `docs/architecture/data.md` (section 11, the start)
- Test: `tests/store/test_migrating.py`, `tests/store/test_db.py`, `tests/cli/test_commands.py`, `tests/cli/test_migrating.py`, `tests/checks/test_try_task.py`

**Interfaces:**
- Consumes: `Chain`, `CHAIN`, `version_of`, `shape`, `shape_of`, the errors (Task 3).
- Produces:

```python
# swarm_cafe/store/migrating.py
@dataclass(frozen=True) class Migrated: before: int; after: int; copy: Path
class NoCopy(Exception)          # nothing has changed
class MigrationFailed(Exception): copy: Path   # nothing has changed either
def bring_up_to_date(path: Path, copies: Path, now: datetime, *, refill: Callable[[sqlite3.Connection], None],
                     chain: Chain = CHAIN, after_each: Callable[[int], None] = ...) -> Migrated | None   # the caller has the lock
# swarm_cafe/store/db.py
class OlderSchema(OtherSchema)   # by Store.open and reading
def Store.open(path, *, on_commit=..., holder="", lock: IO[str] | None = None, chain: Chain = CHAIN) -> Self
# swarm_cafe/home.py
Home.copies -> Path              # <namespace>/copies
# swarm_cafe/chat/search.py
def refill(con: sqlite3.Connection) -> None
```

- [x] **Step 1: Write the failing tests of the store.** `two_steps(tmp_path)` in the test file makes a small chain with the versions 1 to 3.

```python
@pytest.mark.rule("R11.1-1")
def test_a_database_is_migrated_over_several_versions_at_once(tmp_path)
def test_a_failure_in_the_last_migration_undoes_the_first_too(tmp_path)   # MigrationFailed; version and all rows as before
@pytest.mark.rule("R11.1-1")
def test_a_process_killed_after_any_statement_leaves_the_old_database(tmp_path)   # SIGKILL by after_each, for every statement; then it migrates
def test_what_is_only_in_the_wal_is_in_the_copy_and_stays(tmp_path)        # a writer that was killed
def test_a_reader_sees_the_old_state_to_its_end(tmp_path)
def test_the_copy_is_named_after_the_time_and_the_version(tmp_path)        # 2026-01-05-093000-version-1.db
def test_no_copy_replaces_another(tmp_path)                                # the same second twice, other data: …-version-1-2.db
def test_a_failed_start_repeated_keeps_one_copy(tmp_path)                  # and a second one after a change of the data
def test_a_copy_that_cant_be_finished_changes_nothing(tmp_path)            # no space: NoCopy, and no file with a copy's name
def test_the_result_has_to_have_the_shape_of_the_snapshot(tmp_path)        # an SQL file without one index: MigrationFailed
def test_a_new_and_a_current_database_get_no_copy(tmp_path)
def test_a_database_of_step_4_is_opened_and_gets_the_number_1(tmp_path)
def test_open_and_reading_refuse_an_older_one(tmp_path)                    # OlderSchema, and nothing in the file changes
def test_the_search_is_refilled_as_if_it_had_been_written(running)         # every row of chat_search as before
```

- [x] **Step 2: Implement `migrating.py`, the changes of `db.py`, and `refill`.** The copy is made with SQLite's own backup under another name, written to the disk with `fsync`, then renamed. When it has the same bytes as the latest copy of that version, the new one is dropped and the latest is used. Foreign keys go off before `BEGIN IMMEDIATE`, and `foreign_key_check`, the comparison of the shapes and `user_version` come before `COMMIT`. `refill` runs inside when the definition of the search index has changed. `_version` in `db.py` goes.
- [x] **Step 3: Write the failing tests of the commands**

```python
@pytest.mark.rule("R11.1-1")
def test_serve_migrates_and_says_so(ready)        # "from version 1 to 3", and the path of the copy
@pytest.mark.rule("R1.2-3")
def test_nothing_is_migrated_while_something_is_wrong(ready, breaks)   # wrong settings, no Docker, no sign-in: no copy, still version 1
def test_tickets_and_chat_say_to_start_the_swarm_first(ready)          # "Run `swarmcafe serve` first", and they change nothing
def test_a_newer_database_says_to_update(ready)
def test_a_withdrawn_version_says_which_copy_to_put_back(ready)        # names swarm.db-wal and swarm.db-shm as well
def test_a_failed_migration_says_what_and_where_the_copy_is(ready)
def test_remove_names_the_copies(ready)
```

  In `CASES` of `test_commands.py`, `other_tables` stands for a database from before step 4 now (`user_version = 12345678`) and keeps its text.
- [x] **Step 4: Change the commands.** `serve` takes the lock with `take_lock`, refuses what it can't migrate, looks at settings, Docker and sign-ins, calls `bring_up_to_date`, and only then `Store.open(…, lock=lock)`. The lock is held without a gap, and let go on every way out. `just try-task` does the same after its own checks. `serve` says: "The database was brought from version 1 to 3. The copy from before is <path>. It's kept until you remove it."
- [x] **Step 5:** Run `<pytest> tests/store tests/cli tests/chat tests/checks/test_try_task.py -q`. Expected: all pass.
- [x] **Step 6: Commit** "serve: an older database is copied and migrated".

### Task 7: `just migration`, the example and the recorded databases

Complexity: high

**Files:**
- Create: `migrations/make.py`, `tests/support/recorded.py`, `tests/migrations/example/` (a chain: `schema.sql`, `0001.sql`, and version 2 made by `just migration`), `tests/migrations/recorded/0001/*.db.gz`
- Modify: `justfile`, `tests/support/scripts.py` (`RECORDED`), `tests/support/team.py` (`open_core` takes a `chain`), `.gitattributes` (`*.db.gz binary`), `docs/architecture/data.md` (section 11), `docs/architecture/testing.md` (section 7), `docs/architecture/overview.md` (section 6)
- Test: `tests/migrations/test_make.py`, `tests/migrations/test_example.py`, `tests/migrations/test_recorded.py`

**Interfaces:**
- Consumes: everything of Tasks 3 to 6, and `open_core`, `play`, `Script` of `tests/support/team.py`.
- Produces:

```python
# migrations/make.py
def make(chain: Chain, *, prove: Callable[..., str], record: Callable[[int], None], in_main: Callable[[int], bool], say: Callable[[str], None]) -> int
def main() -> int                  # python -m migrations.make [--chain <folder>]
# tests/support/recorded.py
def record(folder: Path) -> None   # python -m tests.support.recorded <folder>
def moments() -> list[str]         # the names of the files, without .db.gz
```

- [x] **Step 1: Write the failing tests of the command**, with stand-ins for `prove` and `record`.

```python
def test_without_a_change_it_says_so_and_ends_with_0()
def test_what_is_missing_is_named_and_the_draft_stays_to_be_completed()   # exit code 1; the .yaml is there, no .sql beside it
def test_run_again_with_the_start_it_saves_the_version()                  # .yaml, .sql, .run.sql, .proof.json; exit code 0
def test_run_again_after_another_change_it_replaces_the_version()         # still version 2, everything made anew
def test_a_version_in_main_is_never_replaced()                            # the change becomes version 3
def test_nothing_is_saved_when_the_proof_or_the_trial_fails(which)        # only the list stays, and the reasons are shown
def test_it_needs_no_terminal()                                           # standard input is closed
```

- [x] **Step 2: Implement `make.py`** and the recipe `migration *args` in the `justfile`, with the comment "Makes the migration for a changed src/swarm_cafe/store/schema.sql: drafts it, proves it with CQL and tries it on fuzzed data". Five random seeds are tried, and each is printed. The files are written beside their places first and moved there at the end.
- [x] **Step 3: Make the example.** `tests/migrations/example/schema.sql` is version 1 with: a new table `example` that refers to `ticket`; `version.size TEXT NOT NULL` with `start: normal`; `ticket.example INTEGER REFERENCES example (id)`, which starts as NULL, with `CHECK (level = 'epic' OR example IS NULL)`; `'both'` as one more value of `ticket.approval`. Run `just migration --chain tests/migrations/example`. Expected: it asks for `start` first, and after that saves version 2.
- [x] **Step 4: Record the databases.** `RECORDED` in `scripts.py` is a script of its own: one epic with two stories, a question that blocks a task, findings in a review, and comments and messages with a tag and a reaction. A comment says that it never changes, because old recordings are continued with it. `record` plays it once and copies the database at six moments: the epic is planned, a task is built, a task is blocked, a review has findings, CI runs, everything is done. Each file has less than 200 KB.
- [x] **Step 5: Write the tests of the example and the recordings**, marked `migrations`.

```python
@pytest.mark.rule("R11.1-1")
@pytest.mark.parametrize("moment", moments())
def test_everything_in_a_recorded_database_is_still_there(moment, chain)   # compare() of trial.py, over the real chain and the example
@pytest.mark.rule("R11.1-2")
@pytest.mark.parametrize("moment", moments())
def test_the_epic_goes_on_after_the_migration(moment, chain)    # play(core, RECORDED) ends as without a migration, compared as in tests/crash
def test_the_triggers_still_refuse_what_they_should(chain)      # a changed message, a deleted ticket, a move that isn't defined, a second open run
@pytest.mark.parametrize("seed", seeds())
def test_every_migration_keeps_fuzzed_data(seed, chain, number)
def test_a_killed_migration_of_fuzzed_data_changes_nothing(chain)
def test_every_snapshot_has_recorded_databases()
```

  The epic goes on over the example only while the real chain has just version 1: later code may need columns that the example doesn't have. The test says so where it's skipped.
- [x] **Step 6:** Bring sections 7 of `testing.md`, 11 of `data.md` and 6 of `overview.md` to what the record says in its sections 5, 6 and 9: nothing may be lost, not even declared; the operations; fuzzed and recorded databases; E next to CQL. State the design only, with no history of it.
- [x] **Step 7:** Run `<pytest> tests/migrations -q -m "migrations or not migrations"`. Expected: all pass.
- [x] **Step 8: Commit** "just migration: from a changed schema to a proved migration".

### Task 8: The gates and CI

Complexity: medium

**Files:**
- Create: `migrations/check.py`
- Modify: `checks/run.py`, `.github/workflows/release.yml`, `omc/AGENTS.md` (one line for `just migration`), `docs/architecture/testing.md` (section 8)
- Test: `tests/migrations/test_check.py`, `tests/checks/test_run.py`, `tests/ci/test_workflows.py`

**Interfaces:**
- Consumes: `fits`, `Chain`, `CHAIN`, `shape_of`, `python -m migrations.prove <folder>…`.
- Produces:

```python
# migrations/check.py
def problems(chain: Chain, git: Callable[[list[str]], str]) -> list[str]
def touched(git: Callable[[list[str]], str]) -> bool   # whether this branch adds or changes a migration or the tool that proves them
def main() -> int                                      # python -m migrations.check
# checks/run.py
Part.really: Callable[[], bool] | None = None          # with --recorded, a heavy part runs all the same when this says so
```

- [x] **Step 1: Write the failing tests of `migrations.check`**, in Git repositories under `tmp_path`.

```python
def test_a_changed_schema_without_a_migration_fails()        # "run `just migration`"
def test_a_changed_comment_doesnt()
def test_a_changed_file_after_the_proof_fails(file)          # each of the four files, and the snapshot before
def test_a_version_in_main_that_changed_fails()
def test_one_that_was_released_and_is_gone_fails()           # compared with the newest tag v…
def test_one_that_wasnt_released_may_be_replaced_under_a_new_number()
def test_a_withdrawn_number_that_is_used_again_fails()       # with other content than it had in main
def test_the_branch_is_compared_with_where_it_left_main()    # a newer version in main alone isn't a change of the branch
```

- [x] **Step 2: Implement `check.py`** for the real chain and the example. Without `origin/main` it fails and says to fetch it.
- [x] **Step 3: Write the failing tests of the gate**

```python
def test_check_has_the_light_part_and_no_proof()             # "migrations" in check and verify; "proofs", "migration-tests" only in verify
def test_recorded_runs_a_part_all_the_same_when_it_has_to()  # and it fails when that part fails, although dvc.lock says it passed
def test_recorded_leaves_it_out_otherwise()
def test_the_full_run_on_main_uses_new_seeds()               # MIGRATION_SEEDS: new at `just verify --full` in release.yml, and not in ci.yml
```

- [x] **Step 4: Add the parts to `checks/run.py`.** `migrations`: `python -m migrations.check`, 1 core, light, both gates. `proofs`: `python -m migrations.prove` with both folders and then `pytest tests/migrations -m proofs`, as one command, 8 cores, `verify`, `really=touched`. `migration-tests`: `pytest tests/migrations -m migrations -n 4`, 4 cores, `verify`, `really=touched`. Their inputs name everything they read: `migrations/*.py`, `src/**/*.py`, `src/**/*.sql`, `src/swarm_cafe/store/migrations/*`, `tests/migrations/**`, `tests/support/*.py`, the plugin, `uv.lock` and `.python-version`. For `proofs`, `src/**/*.py` is only `src/swarm_cafe/store/versions.py`.
- [x] **Step 5: Show that a made-up record doesn't pass.** `test_a_migration_that_is_only_recorded_as_proved_fails`, marked `proofs`: in a copy of the repository under `tmp_path`, the example's `0002.run.sql` loses one column's value, its `.proof.json` gets the new hashes by hand, and `dvc.lock` says that both parts passed. `main(["verify", "--recorded"])` with only the three new parts in `PARTS` returns 1.
- [x] **Step 6:** Describe the two new heavy parts, when they really run on a pull request, and the new seeds on `main` in section 8 of `testing.md`. Also say there what happens when a migration in `main` turns out to be wrong: before its release, one under a new number replaces it; after that, the owner is asked. Add to `omc/AGENTS.md`: "`just migration`: after every change of `src/swarm_cafe/store/schema.sql`. It makes the migration and proves it."
- [x] **Step 7:** Run `<pytest> tests/migrations tests/checks/test_run.py tests/ci -q`, then `time <pytest> tests/migrations -q -m proofs` and `time <pytest> tests/migrations -q -n 4 -m migrations`. Expected: all pass, together in less than 10 minutes, since `verify` has 30 minutes on a pull request. `dvc.lock` gets the new parts when `/audit` verifies the branch.
- [x] **Step 8: Commit** "gates: no schema without its migration, and no migration without its proof".

---

**Where the "Done when" of the record is shown:** a changed schema and a changed migration fail in `check` (Task 8, Step 1). Each wrong migration is refused (Task 5, Steps 1 and 8, and Task 4, Step 3). A recorded database is migrated and the swarm goes on (Task 7, Step 5). A crash changes nothing (Task 6, Step 1, and Task 7, Step 5). The example is proved in CI on this step's pull request, since the branch adds it (`touched`), and on `main` by `just verify --full`.
