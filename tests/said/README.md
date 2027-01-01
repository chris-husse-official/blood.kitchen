# What the swarm says to the outside

These files have what the Python version of the swarm says to GitHub, to programs, to agents and to models, and what it
gets as an answer. Another program that takes its place says the same, or `allowed.toml` has the reason why not.

The Python version made them by playing its tests. It's gone, so nobody can make them again.
`./tools.sh said compare <folder>` compares them with recordings from somewhere else.

**No recording is ever changed or deleted.** Another way in which a test went has a number, such as `one~2.jsonl`.

Every transition that a model decides (`src/flow/made/workflow.json`) is asked about in at least one of them. A test checks that.

Three early variants aren't here, since the recorder that made them stopped the swarm too early and saved no database. They
are in the commit `e5f5afe` on the branch `keep/python-recordings`: `runner/on_github/what_somebody_says_there_reaches_the_epic~2`
and `~3`, and `runner/roles/commands/protect_commits_also_when_the_failed_check_left_a_file~2`.

## `*.jsonl`: one test each

A file is called like its test: `runner/on_github/github_is_away-open.jsonl` is `test_github_is_away[open]` in
`tests/runner/test_on_github.py`. Each line is one thing that was said:

```json
{"run": "epic 1", "to": "github", "what": {"method": "POST", "path": "…", "headers": {}, "body": {}}, "answer": {"status": 201}}
```

| Key | What it is |
|---|---|
| `run` | who said it. Lines of one run are in the order in which they were said, and the runs come one after the other |
| `to` | `github`, `command` (Git, Docker, `gh`, `claude`, the program that starts agents, and `acpx`), `agent`, `model` or `database` |
| `what` | the request, the command, or the message to the agent |
| `answer` | what came back, or how it went wrong. Of a log that was cut off: what came of it, and how many bytes are `missing` or the `error` |

- **Names in place of values.** `<commit 1>`, `<folder 2>`, `<time>` and the like stand for what is another value each
  time. The same value has the same name in the whole file. `<commit 1, short>` is the beginning of `<commit 1>`.
- **Variables.** Only their names are there, never what is in them. `without_others` says that a program gets no others
  from the swarm's own environment.
- **`as_in_line`.** Nearly every start of Git has the same `options` and `variables`. Only the first line has them, and
  the others say which one that is.
- **Reads.** What only looks at something, such as a `GET` or `git rev-parse`, is there once in each run.
- **`typed`.** What is typed into Claude's own sign-in, each piece on its own. `<code 1>` stands for the code, and
  Enter (`\r`) has to be a piece of its own.
- **Not recorded:** what Git prints, and what a swarm says that a test runs as another process to kill it.

### The databases at the end

After all that was said, there is a line for each row of each database, as it was when the swarm closed it. In the tests of
the connector alone (`connectors/`), nobody closes its file, so it's as it was at the end of the test:

```json
{"run": "swarm.db of shop, work of ticket 3", "to": "database", "what": {"table": "work", "row": {"id": "<event 24>", "ticket": 3}}, "answer": {}}
```

- `run` is the file, its project, the table, and the ticket or channel that the row belongs to. Columns without a value
  aren't there, and JSON in a column is there as JSON.
- All threads count events, findings and news together, so which number one has is chance. `<event 24>` stands for it
  wherever something points to it, also in a text such as `work-<event 24>-ended`. Numbers of tickets are as they are.
- `<seconds>` is what was measured. While the swarm waits for GitHub, it tries the same again and again. Of what was left
  each time, or had the same result from the project's CI, only the last one of a visit is there, since how often is chance.
- `defined_move` isn't there. It's the same in all of them, and `core/*.jsonl.gz` has it.

## What counts as a difference

- In what changes something, such as a `POST` or a `git push`: every word, header, answer and the order within a run.
  What a run does on this machine is compared apart from what it says to others, and so is each start of an agent.
- Which of several commits it is, only where others see it.
- Of reads, and of what gets a folder or a repository ready, such as `git worktree` or `git fetch`: that something is done that wasn't
  done before, or isn't done any more. How often, when and by which run is chance, and so is the answer.
- Every row of a database, and that it points to the same event as before. Rows of one ticket have an order, all others
  don't.
- Not the numbers of messages, findings and the like, which all runs count together.
- Nothing is chance because it was late. Only another recording without it shows that something can be missing.

Many tests end in the middle of something. The recorder let each swarm go on after its test, until nothing moved any
more. Whoever plays the same with another program has to wait too.

Much happens at once in a swarm. Where a test can go in another way too, such as another epic that is first, there is one
more recording of it with a number. What is as in one of them is no difference.

`allowed.toml` has the differences that are meant to be there, or that nobody can prevent. Each changed value and each
changed place in a text is a difference of its own, so one that is allowed never hides another one. A pattern only sees
where the difference is and what has changed, not the unchanged text that is shown around it:

```toml
[[allowed]]
in = "^runner/on_github/"    # a pattern for the name of the file
says = "User-Agent"          # a pattern for the place of the difference and what has changed
reason = "The new program has its own name"
```

## `core/*.jsonl.gz`: how the core decides

Nothing in them is chance, so they are compared as they are. Each has the calls of the core and the chat in one test, in
order: what was handed in, every transition with what was asked and answered and its reason, and all tables, as they are
at first and as they change. `core/small.jsonl.gz` has every different decision that is possible in a small epic, once.

## `yaml`: how settings are read

Beside each `.yaml` is a `.json` with what PyYAML makes of it: `value`, or `error` with the `line` that the swarm names.
What JSON doesn't have is written as `{"map": [[key, value], …]}`, `{"float": "1.0"}`, `{"date": "…"}`, `{"set": […]}`
and `{"bytes": "<hex>"}`.
