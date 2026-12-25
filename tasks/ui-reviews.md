# UI reviews

**Goal:** you open a link and see every changed screen before and after, approve it or comment on it, and are done.

**Builds on:** nothing. Can be built while step 1 is running, and has to be there before step 5 builds the website.

## Decided already

- It works like apuntalo's `/review-screens` for its website, which is based on Storybook.
- The review is a page of our own website, in the prototype's design.
- There is one theme, the dark one. A page with a white background uses the wrong theme.
- It's for websites. Apps come later and are a different matter.

## What to build

- **The start of the new website:** the prototype's layout, sidebar and panes as components, in its dark theme
  (`midnight` in `web/ui/src/theme.css` on `prototype/spike/prototype`). The other three themes are not taken over.
- **Storybook:** a story for every page and component, with made-up data and a fixed clock.
- **Pictures:** each story is drawn to a picture in Git LFS. `check` fails when one differs from the committed picture.
- **The verdicts:** an agent looks at each changed pair once, says what changed and why, and sorts it into unexpected or
  expected. A pair that hasn't changed since is never judged again.
- **The review page:**
  - the changed screens on the left, unexpected ones first, grouped by cause
  - before and after side by side, enlarged on click, and a view that marks what differs
  - the reason, and a link to the live story
  - approve or comment on each, on a group, or approve all that are open
  - Done, once every screen has an answer. Answers are saved as they are given.
- **Rounds:** comments become findings. The next round only shows what has changed since.
- **A command** that opens the page for a branch and hands the answers back to the session. It's used for every UI change
  until the swarm runs itself.

## Not in this step

Links in the chat, waiting for your review in the workflow, and the agent that decides whether you're needed. That's
step 5b. Apps, and pictures of other projects.

## What to take over

From apuntalo: `.claude/skills/review-screens/` (the page, its server, rounds and files), `src/web/.storybook/`,
`src/web/snap/` and `src/web/playwright.config.ts`. OMCv2 already has the agent for the verdicts, `screens-assess`, which
works with `paths.screenshots` in `omc/config.yaml`.

## Documents

- `docs/architecture/website.md`, `testing.md`
- Rules: T10.1, T10.4, T10.8. R10.8-1 promises several themes and has to change to one.

## Done when

- A changed colour in one component leads to a review with exactly the stories it affects.
- A comment, a fix and a second round work from start to finish, and the second round shows only the fixed screens.
- The review page has stories and pictures itself, and its first version was reviewed with it.
- The same commit gives the same pictures on this machine and in CI.

## To settle in the design

- How pictures become identical on every machine. apuntalo pins Chromium and the fonts for that.
- How the page is structured. You see drafts first.
