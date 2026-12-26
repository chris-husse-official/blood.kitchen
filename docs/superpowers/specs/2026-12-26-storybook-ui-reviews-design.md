# UI reviews: design

The brief is `tasks/ui-reviews.md`. This branch takes in no other open work.

## Why

Agents will build the website, and the owner decides how it looks. So the owner opens a link, sees every changed screen
before and after, approves it or comments on it, and is done. This has to be there before step 5 builds the real website.

## Goals

1. The start of the new website: its theme, its frame and the parts the review page needs.
2. A Storybook with a story for every page and component, and a committed picture of every story.
3. `check` fails when a story no longer looks like its committed picture, by even one pixel.
4. A review page that shows the changed pictures with an agent's verdicts and takes the owner's answers.
5. Rounds: comments get fixed, and the next round shows only what has changed since.

## Not goals

- Messages, avatars, the message composer and board cards. Step 5 builds them and reviews them with this page.
- The link in the chat, epics waiting for a review, and the agent that decides whether one is needed (step 5b).
- CI itself, which `ci-and-releases` builds. See "CI" for what this branch adds to it.
- New rules about reviews. They come with step 5b, when reviews become part of the product.
- Apps, and pictures of other projects.

It would be a failure if a change to the look reached `main` without having been shown, or if pictures failed at random, so
that people stopped trusting them.

## Approaches considered

**Identical pictures**

| Approach | For | Against |
|---|---|---|
| **Browser and fonts pinned with Nix (chosen by the owner)** | proven in apuntalo, no container | whatever runs `check` needs Nix |
| Playwright's Docker image | runs wherever Docker does | a container for every `check`, and Docker inside the coders' containers |
| Allowing small differences | no pinning | hides subtle changes, so it was ruled out |

**Layout of the review page** (the owner saw all three as clickable drafts)

| Approach | For | Against |
|---|---|---|
| Inside the website, beside its sidebar | you can always go elsewhere | the smallest pictures |
| **A page of its own (chosen by the owner)** | larger pictures, one screen at a time | needs a link back to the website later |
| All pairs below each other | quick for a few screens | long with many |

## Decisions taken in the brainstorm

| # | Decision | Whose |
|---|---|---|
| 1 | The website gets its frame and what the review page uses, nothing more | owner |
| 2 | The sidebar follows the rules where the prototype differs: Activity, the board, the workflow, the channels, the employees | owner |
| 3 | A small local server delivers the review page and keeps the answers in files | owner |
| 4 | Any differing pixel counts, in `check` and in the review | owner |
| 4b | Nothing is changed in OMCv2, which swarm.cafe replaces. What the review needs is built here | owner |
| 5 | CI is left to `ci-and-releases`. This branch is built on it, and adds what the pictures need there | owner |
| 6 | The website supports themes, but not like before: for now there is just a dark theme | owner |
| 7 | No related open work is taken in | owner |
| 8 | Browser and fonts are pinned with Nix | owner |
| 9 | The review is a page of its own, as in draft B | owner |

## Decisions and the pages they change

| Decision | Planned pages and rules | What it means for the code |
|---|---|---|
| `decision 12`: The website supports themes, for now only a dark one | R10.8-1 | "The theme" below: every colour comes from the theme, and there is one theme |

R10.8-1 is planned to read: "The website supports themes. For now there is one, a dark one."

## The website's start

- It lives in `web/`: React, TypeScript and Vite, like the prototype. The code is written new. The prototype is the
  reference for how it looks.
- **The theme.** All colours are named values in one file, with the values of the prototype's `midnight`. Colours that the
  prototype writes directly into components become named values too. Another theme can be added later as another set of
  values. There is no switcher and nothing is remembered.
- **Fonts.** Inter and JetBrains Mono come with the website, so nothing is loaded from elsewhere.
- **The frame.** Sidebar, main area and side pane, with the prototype's sizes. It is shown in stories only, since there are no
  pages for its links yet.
- **The parts.** Buttons, a text field, the switch between views, progress, a list with groups, and enlarging a picture.

## Stories and pictures

- Every page and component has a story beside it. `check` fails for one without.
- Stories use made-up data and a fixed time. The time is fixed in Storybook itself, so the live story looks like its picture.
- Each story has one picture, `web/pictures/<story id>.png`, in Git LFS. Pages are drawn in a window of 1280 × 800. Components are
  drawn as large as they are, with a margin, so that a small change is easy to see.
- Before a picture is taken, fonts are loaded, the network is quiet, and animations and the text cursor are off.
- `just pictures` draws all stories and overwrites the committed pictures. A picture without a story is deleted. A file whose
  pixels are still the same is left as it is, so two different files nearly always mean two different pictures (see "The verdicts").
- `check` compares and never writes. It fails for a different, a missing and a left-over picture, names the stories, and
  says that `just pictures` updates them.
- One file names the version of nixpkgs. Chromium, the fallback fonts and the settings for drawing text come from it, and
  nothing from the machine's own. It is downloaded once. Without Nix, `check` fails and says so.

**In `check`:** the website's types, lint, unit tests and pictures are parts of the existing runner, and light ones: they always run,
in `check` and in `verify`. A part that names what it reads counts as heavy there. Then plain `check` would leave it out, and a pull
request would only compare `dvc.lock`, so a changed picture could get through both. Building Storybook is skipped while nothing it
reads has changed. `just build` also builds the website.

## CI

`main` has CI since `ci-and-releases` was merged: `check` and `verify` run for every pull request, and in full on `main` after a merge.

- **This branch adds what the pictures need:** Nix with its downloads cached, a pinned Node, and pictures fetched from Git LFS, in
  `.github/actions/setup/` and the gates' checkouts in `ci.yml` and `release.yml`. `tests/ci/test_workflows.py` compares the settings of
  every checkout exactly, so it changes with them.
- **Its own pull request proves that CI draws the same pictures.** If they differ, that is fixed here, before merging.
- **Time:** on a pull request `check` has 10 minutes there, on few cores and shared with everything else. All pictures are drawn in
  every run, so what they take is measured on this branch's own pull request.
- A gate that leaves a changed or new file behind fails there. So everything the pictures write goes into folders that Git ignores.

## The verdicts

- **The list of changed pictures** is made here: every picture whose file differs from the one on `main`, and every new or removed one.
  It compares the hashes that Git LFS names the files by, so it works without fetching the pictures of `main`. `check` compares pixels
  instead. The two can differ in one corner: a picture that was changed and changed back, with a new browser in between that
  compresses differently, is shown although no pixel differs. A changed picture is never missed. "`main`" is the commit at which the
  branch left `origin/main`, here and everywhere below. So pictures that others have changed on `main` since aren't in the list.
- **An agent looks at each changed pair once**, says what changed and why, and sorts it:
  - expected: something on the branch asks for this change, or it's a side effect nobody would mind
  - unexpected: nothing explains it, or something looks broken
- It names the shared cause of screens that changed together, usually a value of the theme or a shared component.
- A verdict belongs to the two pictures it was given for. It's never given again while both stay the same.
- The instructions for the agent are part of this project's review skill. OMCv2's `screens-assess` is the model for them, but isn't
  used, and `paths.screenshots` stays empty. So there is one list of changes and one set of verdicts.

## The review page

```
┌ Review of accent-colour ┬ Sidebar › Empty        [Approve all open (2)] [Done] ┐
│ Round 1 · 2 of 4  ▓▓▓░░ │ 1 of 4                                               │
│                         ├──────────────────────────────────────────────────────┤
│ UNEXPECTED · 1          │ ▎The button in the header is brown now. …            │
│  No reason found        │ ▎Unexpected · No reason found · open the live story  │
│  ❗ Sidebar › Empty     │ [Side by side | What differs]                        │
│                         │  Before                    After                     │
│ EXPECTED · 3            │ ┌───────────────────┐     ┌───────────────────┐      │
│  Accent colour changed  │ │                   │     │                   │      │
│  ✅ Button › Primary    │ └───────────────────┘     └───────────────────┘      │
│  ○ Frame › Channel open ├──────────────────────────────────────────────────────┤
│  💬 Frame › Thread open │ [Comment…]     [Comment on the whole group] [Approve]│
└─────────────────────────┴──────────────────────────────────────────────────────┘
```

- **The list:** unexpected screens first, then expected ones, each grouped by cause. Every screen shows whether it is open,
  approved or commented. A screen without a shared cause stands alone.
- **A screen:** the reason, its cause, a link to the live story, and both pictures. A click enlarges a picture. A new screen has no
  "before" and a removed one no "after", and the page says so.
- **What differs:** the "after" picture dimmed, with every changed pixel marked and each changed area outlined, so that a
  single pixel or a slight change of colour can be found.
- **Answers:** approve or comment on a screen, comment on a whole group, approve a group's open screens, or approve all that are open.
  After an answer, the next open screen comes up. An answer can be changed until Done.
- A comment on a group counts as an answer for all its screens, and reaches the session as one comment.
- **In a later round**, "before" is still the picture on `main`, since that is what will change there. The owner's earlier comment is
  shown with the screen, and a third view, "Since your comment", compares with the picture they commented on.
- **Closed comments:** a list of the comments from the last round whose screens aren't shown again, each with what was done or why
  nothing was changed. They need no answer, but can be reopened with a new comment.
- **Saving:** every answer is saved at once, and the page shows when that fails. A comment that is still being written
  survives a reload.
- **Done** works once every screen has an answer. After that, the page says that it can be closed.
- An answer names the two pictures it was given for. If they have changed since the page was loaded, it isn't saved, and the page says so.
- Verdicts and comments are shown as plain text (R10.8-2).
- The page gets and saves everything through one small interface. Step 5b replaces what is behind it, not the page.

The sketch above is draft B, and it's what counts. Colours and sizes come from the theme and the frame.

## The server

- Written in Python, next to the other tools of the repository. It delivers the page, the pictures of the round, the built Storybook
  and the answers, all on one port.
- It can only be reached on this machine (R10.8-3) and refuses requests that come from other websites (`docs/architecture/website.md`,
  section 1), also the pictures and frames they load. Only a link that you click there still opens the page.
- It keeps running while the session waits, and stops after Done. If it dies, starting it again brings back all answers.
- A round's pictures, verdicts and answers are in `.cache/reviews/<branch>/<round>/`. After Done, the
  verdicts and answers of the round are committed with the branch, in `docs/reviews/screens/`.

## A review from start to end

`/review-screens` is a skill of this project, `.claude/skills/review-screens/`. The owner starts it for the current branch or
names another branch that has a worktree. On a branch that changes pictures, it comes after the last task and before `/audit`.
`omc/AGENTS.md` says so. `/audit` doesn't start it: its own `screens` step would follow a skill at this path, but skips itself while
`paths.screenshots` is empty, and for the same reason writes nothing to `docs/reviews/screens/`.

1. It checks that the pictures are current, and draws them if not.
2. The agent judges the pairs that have no verdict yet.
3. The server starts. The session shows the counts, the line for the SSH tunnel and the link, and waits for the owner without
   asking the server again and again.
4. After Done, it reads the answers. Each comment is a finding: its screen, or all screens of its group, and what the owner wrote.
5. Findings get fixed. A comment that would change a rule is a decision, and is recorded as one first.
6. The pictures are drawn again, and the next round shows the pairs that have changed since, and the closed comments. A comment is
   closed when its screen's picture didn't change, or is the same as on `main` again.
7. The review ends when every changed screen is approved or its comment is closed. If only closed comments are left, the session
   lists them in its message instead of starting a round.

**Nothing gets past the review:** `verify` fails while a changed picture has no approval or closed comment for exactly these
two pictures, and names the screens. It reads the committed answers, and Git LFS names each picture by the hash of its contents, so it
works in CI too, without fetching the pictures of `main`. This check always runs: whether it passes also depends on `main`, which the
runner doesn't see when it decides what to skip. A comment that was closed because its picture is as on `main` again doesn't count for
the picture it was given for: if that one comes back, its screen is open again.

**When `verify` is red for this reason**, for example because a rebase brought new pictures from `main`, nobody tries to fix it in the
code, and nobody writes an approval but the owner. The session runs `/review-screens` for the screens it names, and `verify`
again afterwards. `omc/bin/verify.md` says so: the agent that runs the gate reads it before it fixes anything, and it ends with
`needs_user` and the names of the screens, because it can't start a review itself.

## Tests

- **The page:** unit tests for the list, the answers, Done, failed saving, and new and removed screens. Its states are stories too.
- **The server:** answers survive a restart, Done is refused while something is open, and other websites are refused.
- **The pictures:** a test changes one colour in a copy, by too little to see, and expects exactly the stories that use it.
- **A whole review**, in `verify`, in a real browser and with scripted verdicts: a comment, a fix, and a second round that shows
  only the fixed screen and the closed comments.
- **R10.8-1:** a Python test, as `checks/rules.py` only counts those. There is exactly one theme, its background is dark, and no
  component has a colour of its own. The rule leaves `checks/untested.toml`. R10.8-2 and R10.8-3 stay on that list for step 5,
  which brings the real website: no test of this branch is marked with them, since `check` fails for a listed rule that has a test.
- **The check for approvals:** it fails for an open screen and for one that changed after its approval.
- No test asks a model.

## What the proof showed

A throwaway build with Storybook 11.0.2, Playwright 1.66.1 and Chromium from nixpkgs `d4f25a3e`, on this machine:

- Three stories drawn 90 times, 30 of them under full load: no picture differed. The same after building Storybook again.
- The accent colour changed from `#2d9f6f` to `#2d9f75`: exactly the two stories that use it failed.
- **Not covered:** another machine. With this machine's own fonts the pictures were the same too, so the proof doesn't show
  what the pinned fonts add. Neither were components drawn as large as they are (all three pictures were whole pages), a time fixed
  in Storybook itself (the test's browser fixed it), and pictures in Git LFS.

## Documents to change

- `docs/design/T10-the-website.md`: R10.8-1, through decision 12.
- `docs/architecture/website.md`: one dark theme for now, the review page, and its own server until step 5b.
- `docs/architecture/testing.md`: the pictures in `check`, the review and the check for approvals in `verify`, and that the gates need Nix,
  Node and Git LFS.
- `omc/AGENTS.md`: a branch that changes pictures is reviewed before `/audit`.
- `omc/bin/verify.md`, new: a missing approval ends the gate's agent with `needs_user`, and sends the session to `/review-screens`.
- `tasks/ui-reviews.md` is done with this branch and deleted. `/audit` wouldn't do it, since the branch has another name.
- `docs/implementation/build-order.md`: `ui-reviews` is no longer named as a brief that is still to be built.
- `tasks/step-5-website.md`: it no longer names the deleted brief.
- `tasks/step-5b-human-review.md`: the page exists, and only its server and its answers move.

## Done when

- A changed colour in one component leads to a review with exactly the stories it affects.
- A comment, a fix and a second round work from start to finish, and the second round shows only the fixed screens.
- The review page has stories and pictures itself, and the owner has reviewed its first version with it.
- The same commit gives the same pictures on this machine and in CI.

## Left to the builder

File and component names inside `web/`, the linter, the form of the interface between page and server, the port, how the
runner's cores are shared, the wording of messages, and the folder of the Python code. In `src` or `checks/`, every change to it would
also run the comparisons with the model and the crashes again, because they read all of both.
