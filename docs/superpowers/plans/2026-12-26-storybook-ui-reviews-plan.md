# UI reviews: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner opens a link, sees every changed screen before and after, approves it or comments on it, and is done.

**Architecture:** `web/` holds the start of the website: one theme, the frame, the parts, the review page, and a story for each. The
Python package `website/` installs, builds and draws it with a browser pinned by Nix. The Python package `reviews/` lists the
changed pictures, keeps verdicts and answers, serves the review page, and checks approvals. The skill `/review-screens` ties them
together.

**Tech Stack:** React 19.3.1, TypeScript, Vite 8.4.5, Vitest 5.1.2, Storybook 11.0.2, Playwright 1.66.1, Chromium from nixpkgs,
Git LFS, Python 3.14 with its standard library.

**Spec:** `docs/superpowers/specs/2026-12-26-storybook-ui-reviews-design.md`

## Global Constraints

- One theme, dark, with the values of `[data-theme='midnight']` in `web/ui/src/theme.css` on `prototype/spike/prototype`. No
  colour outside `web/src/theme.css`. No switcher, nothing remembered.
- Any differing pixel counts, in `check` and in the review. Never compare with Playwright's `toHaveScreenshot`: it ignores pixels it
  takes for antialiasing, even with every tolerance at zero.
- nixpkgs `d4f25a3e562008648d45bcf2d70bcc7422cad84e`. Pages are drawn at 1280 × 800, scale 1, locale `en-GB`, time zone `UTC`. The fixed
  time is `2026-01-05T10:00:00Z`.
- `main` always means `git merge-base HEAD origin/main`.
- Gates never write a file that Git sees. Everything generated goes to `.cache/`, `node_modules/` or `dist/`.
- `website/` and `reviews/` stay outside `src` and `checks/`, whose readers include the model comparisons and the crashes.
- The parts this branch adds to `checks/run.py` are light: their `inputs` are `None`. So they need no record in `dvc.lock`.
- `paths.screenshots` in `omc/config.yaml` stays empty. Nothing in `omc/` changes but `AGENTS.md`, `bin/build` and the new
  `bin/verify.md`. Nothing changes in the oh-my-clanker repository.
- No test and no gate asks a model. Verdicts and comments are only ever shown as text.
- Python is checked by pyright in strict mode, so `website` and `reviews` join `include` and `strict` in `pyproject.toml`.
- npm packages are pinned to exact versions and installed with `npm ci --ignore-scripts`.
- Text on the page is plain English, in the words of the spec's sketch.

## Review Focus

- **A change of one level in one colour channel, or only at a smoothed edge:** it has to fail `check` and appear in the review. Task 4.
- **`main` changes a picture that this branch changed and got approved:** after the rebase it's open again. Task 5.
- **The connection drops or the page is reloaded in the middle of a comment:** nothing typed or answered is lost. Tasks 5 and 6.
- **A verdict or comment with HTML in it:** it's shown as written. Task 6.
- **A renamed story:** one removed screen and one new one, both can be answered, and Done works. Tasks 5 and 6.

## Files

| Path | What it's for |
|---|---|
| `web/src/theme.css`, `web/src/now.ts` | the colours, and the time that stories fix |
| `web/src/parts/`, `web/src/frame/` | buttons, field, switch, progress, list, picture; sidebar, side pane, frame |
| `web/src/review/` | the review page, its state and its interface to the server |
| `web/.storybook/`, `web/draw/`, `web/pictures/` | Storybook, the drawing, the committed pictures |
| `website/npm.py`, `browser.py`, `pictures.py`, `__main__.py` | installing and building, the pinned browser, drawing and comparing |
| `reviews/changes.py`, `rounds.py`, `approvals.py`, `server.py`, `__main__.py` | changed pictures, a review's rounds, the check, the server, the commands |
| `.claude/skills/review-screens/` | the review from start to end, and the instructions for the verdicts |

---

### Task 1: Apply decision 12

Complexity: simple
Conducted by the main session.

**Files:**
- Modify: `docs/design/T10-the-website.md` (R10.8-1), `docs/decision-log.md`, both only through `/apply-decision`

- [x] **Step 1:** Run `/apply-decision 12` in a fresh agent. R10.8-1 then reads: "The website supports themes. For now there is one, a
  dark one."
- [x] **Step 2:** `just decisions show 12` says `applied`, and `just decisions guard` prints `OK`. The agent has committed the page and the log.

### Task 2: The links

Complexity: simple
Conducted by the main session.

- [x] **Step 1:** Run `just links-check`. Expected: `OK`. Otherwise run `/reconcile-links` and commit what it changed.

### Task 3: The start of the website

Complexity: high

**Files:**
- Create: `web/package.json`, `web/package-lock.json`, `web/tsconfig.json`, `web/vite.config.ts`, the linter's settings, `.node-version` (`26.7.0`)
- Create: `web/src/theme.css`, `web/src/now.ts`, `web/src/parts/*`, `web/src/frame/*`, each component with its `.stories.tsx`
- Create: `web/.storybook/main.ts`, `web/.storybook/preview.tsx`
- Create: `website/__init__.py`, `website/npm.py`, `website/__main__.py`
- Modify: `checks/run.py`, `pyproject.toml`, `omc/bin/build`, `checks/untested.toml`, `.dvcignore`
- Test: `web/src/**/*.test.tsx`, `tests/website/test_theme.py`, `tests/website/test_stories.py`, `tests/website/test_npm.py`

**Interfaces:**
- Produces, in Python: `website.npm.install() -> None` (runs `npm ci` only when the lock file or Node changed; a file lock under
  `.cache/website/` keeps parts that run side by side from installing twice), `website.npm.run(script: str, *arguments: str) -> int`,
  `website.npm.storybook(web: Path = WEB, into: Path = STORYBOOK) -> Path` (builds to `.cache/website/storybook`, skipped when nothing
  it reads changed). Commands: `python -m website build|types|lint|tests`.
- Produces, in TypeScript: `now(): Date` and `setNow(time: Date | null): void`; the components
  `Button({kind?: 'main' | 'plain', disabled?, onClick, children})`, `TextField({value, onChange, onEnter?, placeholder, disabled?})`,
  `Switch<T extends string>({options: {value: T, label: string}[], value: T, onChange})`, `Progress({done, total})`,
  `GroupedList({sections: {title, tone?: 'warning', groups: {title: string | null, items: {id, label, mark}[]}[]}[], current, onOpen})`,
  `Picture({src, alt})` (a click enlarges it, Escape or a click closes it), `Sidebar({swarm, activity, channels, employees, current})`,
  `SidePane({title, onClose, children})`, `Frame({sidebar, children, side?})`.
- Story parameter `page: true` marks a page, which is drawn at the full window. All others are components.

- [x] **Step 1: Write the failing Python tests.** In `tests/website/test_theme.py`:

```python
@pytest.mark.rule("R10.8-1")
def test_there_is_one_theme_and_it_is_dark():
    themes = themes_in((WEB / "src/theme.css").read_text())  # every block that sets --bg
    assert list(themes) == [":root"]
    assert luminance(themes[":root"]["--bg"]) < 0.1
    assert themes[":root"]["--bg"] == "#1a1d21"
    assert "color-scheme: dark" in (WEB / "src/theme.css").read_text()

@pytest.mark.rule("R10.8-1")
def test_no_component_has_a_colour_of_its_own():
    assert colours_outside_the_theme() == []  # #hex, rgb(), hsl(), oklch() and colour names in web/src, theme.css aside
```

  In `test_stories.py`: `test_every_component_has_a_story_beside_it` goes through every `.tsx` in `web/src` that exports a component. In
  `test_npm.py`: a second `install()` starts no `npm`, and a changed lock file starts it again (with a stand-in for the command runner).
- [x] **Step 2:** `uv run pytest tests/website -v`. Expected: FAIL, there is no `web/`.
- [x] **Step 3: Set up `web/`** with the versions above and `@fontsource/inter` 5.3.2, `@fontsource/jetbrains-mono` 5.3.1. The spike in
  `.cache/spike/storybook-pictures/` shows settings for Storybook that work (telemetry off, `reactDocgen: false`).
- [x] **Step 4: Write the theme.** `:root` with midnight's values and `color-scheme: dark`. The colours that the prototype writes into its
  components become values too, such as `--count` `#e01e5a`. Avatars and their gradients come with step 5.
- [x] **Step 5: Write the failing component tests:** `Switch` reports the chosen value; `TextField` calls `onEnter` for Enter and not for
  Shift+Enter; `Picture` opens on click and closes on Escape; `GroupedList` shows a group without a title without a heading;
  `Sidebar` lists, in this order, Activity, Board, Workflow, Channels, Employees.
- [x] **Step 6: Build the parts and the frame**, with the prototype's sizes (sidebar 260px, side pane 420px, head 60px) and class structure as
  the reference. Stories show every state, with made-up data. `preview.tsx` loads fonts and theme and calls
  `setNow(new Date('2026-01-05T10:00:00Z'))`. The linter forbids `new Date()` and `Date.now()` outside `now.ts`.
- [x] **Step 7: Add the parts to `checks/run.py`:** `web-types` (1 core), `web-lint` (1), `web-tests` (2), for both gates, with `inputs`
  `None`: a part that names its inputs is heavy, and plain `check` and pull requests leave it out. `website.npm.storybook` decides by
  itself, with `checks.stamp.digest`, whether to build again. Its globs pass over folders with a dot, so `web/.storybook/*` is an entry of
  its own. `.dvcignore` gets `node_modules`, which DVC would search otherwise. `omc/bin/build` runs
  `uv run --frozen python -m website build` after `uv build`.
- [x] **Step 8:** Remove R10.8-1 from `checks/untested.toml`. Run `uv run pytest tests/website tests/checks -v` and
  `uv run python -m checks.run check --only web-types,web-lint,web-tests,pyright,ruff-check`. Expected: all pass.
- [x] **Step 9: Commit** `web: the theme, the frame and the first parts, with their stories`.

### Task 4: The pictures

Complexity: high

**Files:**
- Create: `website/browser.py`, `website/nixpkgs.json` (`{"revision": "d4f25a3e562008648d45bcf2d70bcc7422cad84e"}`), `website/pictures.py`
- Create: `web/draw/stories.spec.ts`, `web/draw/compare.ts`, `web/playwright.config.ts`, `.gitattributes`, `web/pictures/*.png`
- Modify: `website/__main__.py`, `checks/run.py`, `justfile`, `.github/actions/setup/action.yml`, `.github/workflows/ci.yml`,
  `.github/workflows/release.yml`, `tests/ci/test_workflows.py`
- Test: `web/draw/compare.test.ts`, `tests/website/test_pictures.py`, `tests/website/test_browser.py`

**Interfaces:**
- Consumes: `website.npm.install`, `website.npm.storybook`, the story parameter `page`.
- Produces: `website.browser.ready() -> Browser` (`chromium: Path`, `fonts: Path`); `website.pictures.check(storybook: Path, pictures: Path)
  -> Result` and `update(storybook: Path, pictures: Path) -> Result`, with `Result(different: list[str], missing: list[str],
  left_over: list[str])`, all story ids. Commands: `python -m website pictures check|update`, `just pictures`.
- Produces: `samePixels(a: Buffer, b: Buffer): boolean` in `compare.ts`: decodes both PNGs and compares size and every byte of RGBA.

- [x] **Step 1: Write the failing tests for the comparison:** pictures that differ by 1 in one channel of one pixel are different; the same
  pixels written with another PNG compression are the same; another size is different.
- [x] **Step 2: Write the failing tests in `tests/website/test_pictures.py`**, all marked `slow`, on a copy of `web/` in a temporary folder:

```python
def test_a_colour_changed_by_too_little_to_see_changes_exactly_the_stories_that_use_it(copy):
    expected = stories_using(copy, "Button")           # from a list in the test, next to the reason for each
    change(copy / "src/theme.css", "--accent: #2d9f6f", "--accent: #2d9f70")
    assert check(copy).different == expected

def test_missing_and_left_over_pictures_are_named(copy): ...      # delete one, add `gone--story.png`
def test_checking_writes_nothing_into_the_pictures(copy): ...     # hashes before and after are equal
def test_updating_leaves_pictures_with_the_same_pixels_alone(copy): ...  # re-encode one, update, its bytes stay
def test_drawing_ten_times_gives_the_same_pictures(copy): ...
```

  In `test_browser.py`, without Nix: `ready()` with no `nix` on the path raises `NoBrowser` with the message
  `The pictures need Nix, which isn't installed.`, and the settings for fonts name only folders under `/nix/store` and `.cache`.
- [x] **Step 3: Implement `website/browser.py`:** one `nix build` of `chromium`, `fontconfig.out`, `dejavu_fonts`, `dejavu_fonts.minimal` and
  `noto-fonts-color-emoji`, linked at `.cache/website/browser` so that Nix keeps them, and a `fonts.conf` as in the spike's `pin.py`.
- [x] **Step 4: Implement the drawing.** For each story in the built Storybook's `index.json`: open it, wait for the fonts and a quiet network,
  then take pictures (`animations: 'disabled'`, `caret: 'hide'`, `scale: 'css'`) until two in a row have the same pixels. Pages are drawn
  as the full window. Components are drawn as the element `[data-picture]`, which `preview.tsx` wraps around them: as wide as its content,
  16px margin, the theme's background. `check` puts pictures that differ into `.cache/website/different/`. `update` writes only those
  whose pixels differ and deletes left-over ones.
- [x] **Step 5: `.gitattributes`:** `web/pictures/*.png filter=lfs diff=lfs merge=lfs -text`. If this repository has no hook that uploads
  LFS files, run `git lfs install --local`. Then `just pictures`, look at every picture, and `git lfs ls-files` lists them all.
- [x] **Step 6: Add the part `pictures`** to `checks/run.py` for both gates: 4 cores, as many Playwright workers as the cores it gets, `inputs`
  `None`, so that it always runs, on pull requests too. Its message on a failure lists the stories and ends with
  `If that's intended, run: just pictures`.
- [x] **Step 7: CI.** The setup action installs Node from `.node-version` with npm's cache, and Nix with a cache of its store. Look up the
  newest releases of `actions/setup-node`, `cachix/install-nix-action` and `nix-community/cache-nix-action` and pin each to its full version. The
  checkouts of the jobs `check` and `verify` in both workflows get `lfs: true`. Change `tests/ci/test_workflows.py` first: `"lfs": True`
  in the expected settings, and a test that the setup action pins Nix and reads `.node-version`.
- [x] **Step 8:** `uv run pytest tests/website tests/ci -m "slow or not slow" -v` and
  `uv run python -m checks.run check --only pictures`. Expected: all pass, and a second run of `--only pictures` doesn't build Storybook again.
- [x] **Step 9: Commit** `website: a picture of every story, compared in check`.

### Task 5: Changes, rounds, answers and the server

Complexity: high

**Files:**
- Create: `reviews/__init__.py`, `reviews/changes.py`, `reviews/rounds.py`, `reviews/approvals.py`, `reviews/server.py`, `reviews/__main__.py`
- Modify: `checks/run.py`, `pyproject.toml`
- Test: `tests/reviews/test_changes.py`, `test_rounds.py`, `test_approvals.py`, `test_server.py`, with real Git repositories in temporary
  folders

**Interfaces:**
- `changes.Pair(story: str, before: str | None, after: str | None)`: the SHA-256 of each picture's contents, which is also its name in Git LFS.
  `changes.changed(root: Path) -> list[Pair]` compares `web/pictures/` in the working tree with `main`, sorted by story.
  `changes.picture(root: Path, name: str) -> bytes` reads from the working tree or Git LFS.
- `rounds.Verdict(story, before, after, bucket: Literal["expected", "unexpected"], reason: str, group: str | None)`.
- The file of a branch, `docs/reviews/screens/<branch>.json` (`/` becomes `-`):
  `{"verdicts": [Verdict…], "answers": [{"round", "story", "before", "after", "answer": "approved" | "commented", "comment", "group",
  "closed": null | "<what was done, or why nothing was changed>", "undone": boolean}…]}`, sorted, one entry per line.
- A running round, `.cache/reviews/<branch>/<n>/`: `round.json`, `answers.json`, `pictures/<name>.png`.
- What the page gets, `GET /api/review`:

```ts
type Review = { branch: string; round: number; finished: boolean; screens: Screen[]; closed: Closed[] }
type Screen = { story: string; title: string; before: string | null; after: string | null; bucket: 'expected' | 'unexpected'
  reason: string; group: string | null; earlier: { comment: string; picture: string | null } | null; answer: Answer | null }
type Pair = { story: string; before: string | null; after: string | null }
type Closed = { screens: Pair[]; comment: string; outcome: string; answer: Answer | null }
type Answer = { answer: 'approved' | 'commented'; comment: string; group: string | null }
```

- `PUT /api/answers` takes `{screens: Pair[], answer: Answer | null}`; `null` takes an answer back. When a pair isn't the one in the
  running round, it returns 409 with `{error}` and saves nothing, so a page still open from before can't approve what it never showed. `POST /api/done` returns 409 with
  `{open: string[]}` while a screen has no answer. `GET /pictures/<name>.png`, `GET /storybook/…`, everything else is the built page.
- Commands, each with `--root <worktree>`, each printing one line of JSON:
  `prepare` (`{round, unexpected, expected, to_judge: [{story, before, after}], closed}` with paths of pictures),
  `verdicts <file>`, `serve` (`{url, ssh, pid}`), `status` (`{state: "open" | "done" | "stopped", answered, total}`),
  `finish` (writes the branch's file, prints the findings: `{stories, comment}`), `close <story>… --outcome <text>`, `stop`.
- `python -m reviews.approvals` is the check.

- [x] **Step 1: Write the failing tests for changes:** changed, new, removed and renamed stories (one removed, one new); a picture changed on
  `main` after the branch left isn't listed; a file that is still an LFS pointer has the same name as its picture.
- [x] **Step 2: Write the failing tests for rounds:** a verdict isn't asked for again while both pictures stay the same, and is when one
  changes; `verdicts` refuses a missing pair, an unknown bucket and an empty reason; a second round has only pairs without an approval or a
  closed comment; a comment on a group comes back as one finding with all its stories; `earlier` holds the comment and the picture it was
  given for; `close` refuses a screen whose picture has changed since the comment, unless it's the same as on `main` again.
- [x] **Step 3: Write the failing tests for approvals.** The check reads all files in `docs/reviews/screens/`, so it also works where the
  branch has no name, as in CI:

```python
def test_an_approval_holds_only_for_exactly_these_two_pictures(repository):
    approve(repository, "button--main")
    assert open_screens(repository.root) == []
    repository.change_on_main_and_rebase("button--main")
    assert open_screens(repository.root) == ["button--main"]

def test_a_comment_counts_only_once_it_is_closed(repository): ...
def test_nothing_is_open_on_main(repository): ...
def test_the_pictures_of_main_are_not_needed(repository): ...   # with an empty LFS store
```

- [x] **Step 4: Write the failing tests for the server:** it listens on `127.0.0.1` only; a `Host` other than `localhost` or `127.0.0.1` with its
  port gets 403, and so does another `Origin`; answers are there again after it was killed and started; `done` is refused with the open
  screens; an answer after `done` is refused; a path that leaves the served folders gets 404; `status` says `stopped` for a killed one.
- [x] **Step 5: Implement all of it.** Files are written to a temporary name and renamed. `serve` starts a process of its own, writes its id
  and port to the round's folder, and takes port 8765 or the next free one. The process ends by itself after `done` has been answered. `ssh` is
  `ssh -N -L <port>:localhost:<port> <user>@<host>`.
- [x] **Step 6: Add the part `approvals`** to `checks/run.py`: only `verify`, 1 core, `inputs` `None`, so it always runs. Its message lists the
  screens and ends with `They need the owner's review: /review-screens`.
- [x] **Step 7:** `uv run pytest tests/reviews -v`. Expected: all pass.
- [x] **Step 8: Commit** `reviews: changed pictures, rounds, answers and the check for approvals`.

### Task 6: The review page

Complexity: high

**Files:**
- Modify: `website/npm.py`, `website/__main__.py`, `tests/website/test_npm.py`
- Create: `web/index.html`, `web/src/main.tsx`, `web/src/review/ReviewPage.tsx`, `ScreenList.tsx`, `ScreenView.tsx`, `Difference.tsx`,
  `ClosedComments.tsx`, `api.ts`, `state.ts`, their stories, and the pictures
- Test: `web/src/review/*.test.tsx`

**Interfaces:**
- Consumes: the types and addresses of Task 5, the parts of Task 3.
- `api.ts`: `interface ReviewSource { load(): Promise<Review>; answer(screens: Pair[], answer: Answer | null): Promise<void>;
  done(): Promise<{open: string[]} | null>; picture(name: string): string; story(id: string): string }`, and `serverSource(): ReviewSource`. The page
  gets a `ReviewSource` as a property, and stories pass one with made-up data.
- The page is built with Vite into `.cache/website/page`, from where `reviews.server` delivers it: `website.npm.page() -> Path`, skipped
  when nothing it reads changed. `python -m website build` builds the page and the Storybook.
- A 409 for an answer means that the pictures have changed: the page says so and offers to load again. A closed comment only takes a new
  comment, no approval.
- `state.ts`, all pure: `sections(review)` (for `GroupedList`), `nextOpen(review, after: string): string | null`, `openIn(review, group?)`,
  `counts(review)`.
- `Difference({before: string, after: string})`: draws the "after" picture at 25% brightness on a canvas, every differing pixel in full
  `--difference` (a new value of the theme, `#ff3bd4`), and a 2px outline 6px around each area of differing pixels. Areas less than 12px
  apart share one outline.

- [x] **Step 1: Write the failing tests for the state:** unexpected before expected; groups by cause, and a screen without one stands alone;
  `nextOpen` wraps around and returns `null` at the end.
- [x] **Step 2: Write the failing tests for the page:**
  - approving opens the next open screen; an empty comment field approves on Enter, a filled one comments
  - "Comment on the whole group" answers all its screens; "Approve all open (2)" leaves answered ones alone
  - an answer can be changed until Done; Done is off while a screen is open
  - a failed save shows `Not saved. Your answer is still here, try again.` and keeps the answer
  - text typed but not sent is there again after the page is loaded again (`localStorage`, by branch, round and story)
  - a new screen says `New, so there is no picture from before.`, a removed one `Removed, so there is no picture from now.`
  - `<img src=x onerror=…>` in a reason and in a comment is shown as written
  - "Since your comment" is there only for a screen with an `earlier` picture; closed comments can be reopened with a new comment
  - after Done: `Done. You can close this page.`
- [x] **Step 3: Build the page** after the spec's sketch. Sizes: list 290px, the rest of the window for the screen. It fits 1280 × 800 without
  scrolling sideways.
- [x] **Step 4: Stories,** all with `page: true`: open round, an unexpected screen, a new one, a removed one, "What differs", everything
  answered, second round with an earlier comment and closed comments, saving failed, done. Then `just pictures`, and look at each picture.
- [x] **Step 5:** `uv run python -m checks.run check --only web-types,web-lint,web-tests,pictures`. Expected: all pass.
- [x] **Step 6: Commit** `web: the review page`.

### Task 7: The review from start to end

Complexity: medium

**Files:**
- Create: `.claude/skills/review-screens/SKILL.md`, `.claude/skills/review-screens/verdicts.md`, `omc/bin/verify.md`
- Modify: `omc/AGENTS.md`, `docs/architecture/website.md`, `docs/architecture/testing.md`, `docs/implementation/build-order.md`,
  `tasks/step-5b-human-review.md`
- Delete: `tasks/ui-reviews.md`
- Test: `tests/reviews/test_whole_review.py` (marked `slow`)

**Interfaces:**
- Consumes: the commands of Tasks 4 and 5, the page of Task 6. `python -m website build` has to run before `prepare` and `serve`.

- [x] **Step 1: Write the failing test of a whole review**, in the pinned browser, on a copy of the repository with a small `web/pictures/` and
  verdicts from a file: round 1 shows two screens; one is approved, one gets a comment; Done; `finish` returns that comment; the picture is
  changed; round 2 shows only that screen, with its earlier comment; it's approved; `open_screens` is empty. A second test closes a comment
  without a change and finds it under the closed ones.
- [x] **Step 2: Make it pass.** It shows what's missing between the parts.
- [x] **Step 3: Write the skill.** Its steps are those of the spec's "A review from start to end", with the commands of Task 5. The session
  starts one fresh agent for the verdicts with `verdicts.md`, two pictures for each pair and the way to the branch's design and commits. It
  never asks the server while it waits, never answers for the owner, and commits the branch's file and the pictures by name after each round.
  `verdicts.md` says what `expected`, `unexpected`, `reason` and `group` mean, that every pair is looked at, and that a change it can't
  place is unexpected.
- [x] **Step 4: Write `omc/bin/verify.md`:** a red `approvals` part isn't fixed in the code and no approval is written. The agent ends with
  `needs_user` and the names of the screens, and the session runs `/review-screens`, then `verify` again. `omc/AGENTS.md` says that a branch
  that changes pictures is reviewed with `/review-screens` after its last task and before `/audit`, and names `just pictures`.
- [x] **Step 5: Documents.** `website.md`: section 3 says that there is one theme, a dark one, and how another is added, and lists the review
  page; section 1 says that the review page has a server of its own until step 5b. `testing.md`: the pictures and the website's checks in `check`,
  the approvals and a whole review in `verify`, and that the gates need Nix, Node and Git LFS. `build-order.md` no longer names
  `ui-reviews` as open. `step-5b-human-review.md`: the page exists, and what moves is its `ReviewSource` and the answers. No other file links
  to the deleted brief.
- [x] **Step 6:** `uv run pytest tests/reviews -m "slow or not slow" -v` and `just links-check`. Expected: all pass, `OK`.
- [x] **Step 7: Commit** `reviews: /review-screens, from the first verdict to the last approval`.

### Task 8: The first review

Complexity: simple
Conducted by the main session.

The owner reviews the first version of the review page with itself. All pictures are new, so none has a "before".

- [x] **Step 1:** Run `/review-screens` on this branch, round after round, until every screen is approved or its comment is closed.
- [x] **Step 2:** `uv run python -m reviews.approvals`. Expected: exit code 0. The branch's file in `docs/reviews/screens/` and the last pictures are
  committed.
