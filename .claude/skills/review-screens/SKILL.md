---
name: review-screens
description: "Show the owner every screen of the website that a branch changes, before and after, and take their approvals and comments, round after round until none is open. Use it on a branch that changes pictures in web/pictures/, after its last task and before /audit, when verify is red because of approvals, or when the owner types /review-screens, with or without the name of another branch."
---

# Review the changed screens

The owner decides how the website looks. This skill shows them what a branch changes and brings back what they say.
Only the owner answers. Never approve or comment for them, never write an answer into a file or send one to the server,
and never take silence or a remark in the chat for an answer.

**The branch** is the current one, or the one the owner names. That one needs a worktree: `git worktree list` says
where. `<root>` below is the top folder of the worktree. Every command runs there, in one line like this, because the
variables would lead `uv` to another environment:

```bash
(cd <root> && unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m reviews status)
```

Below, `python -m …` stands for all of this. Each command of `reviews` prints one line of JSON. When it refuses something, it says why and what to run instead. Do that.

## 1. Bring the pictures up to date

1. Commit your own open changes, by name. The owner should see what the branch really contains. Ask about changes that
   aren't yours.
2. `just pictures` draws every story, and only touches pictures that no longer fit. Look at `git status` to see which.
3. `python -m website build` builds the review page and the live stories. The next steps need both.

## 2. Prepare the round and get the verdicts

1. `python -m reviews prepare` starts the next round, or brings the one that is running up to date. It prints
   `{round, unexpected, expected, to_judge, closed}`. The pictures in `to_judge` are paths.
2. No screen at all (`unexpected` and `expected` are 0 and `to_judge` is empty): go to step 6.
3. If `to_judge` isn't empty, start **one fresh agent** for all of it, never one for each screen. Don't judge anything
   yourself, since you may have built it. Its prompt has only this:
   - Read `<root>/.claude/skills/review-screens/verdicts.md` and follow it.
   - `root:` the worktree.
   - `to_judge:` the list as `prepare` printed it.
   - `design:` the branch's design in `docs/superpowers/specs/`, if there is one. `just omc record` lists it.
   - `into:` `<root>/.cache/reviews/verdicts.json`
4. `python -m reviews verdicts .cache/reviews/verdicts.json` takes the verdicts. If it refuses them, send the agent its
   message and have it correct the file.

## 3. Show it to the owner

1. `python -m reviews serve` prints `{url, ssh, pid}`.
2. Tell the owner, and nothing more:
   - the round and the counts, such as "Round 1: 4 changed screens, 1 of them unexpected"
   - the comments that were closed since the last round, each with its outcome
   - the line for the tunnel (`ssh`), for when they sit at another computer, and the link (`url`)
3. Wait without asking the server. It ends by itself when the owner clicks Done, so start this in the background and end
   your turn. You are woken when it returns:

   ```bash
   tail --pid=<pid> -f /dev/null
   ```

4. Then run `python -m reviews status` once:
   - `done`: go on with step 4.
   - `open`: the owner is still looking, and only the waiting ended. Wait again.
   - `stopped`: the server died. Run `serve` again and wait again. All answers are still there.

## 4. Read the answers

1. `python -m reviews finish` writes the round into `docs/reviews/screens/<branch>.json` and prints the findings, each
   `{stories, comment}`. A comment on a group is one finding with all its screens.
2. Commit that file and the changed pictures in one commit, each path by name. A deleted picture is named too. The
   subject is `Screens reviewed: round <n>`.
3. No findings: go to step 6.

## 5. Deal with every comment

1. **A comment that would change a rule** in `docs/design` is a decision. Record it first with `/record-decision`, and
   bring it into the documents with `/apply-decision`. Only then change the code.
2. Fix the others in the code, test first where it's more than looks, and commit. If you don't understand a comment, ask
   the owner in the chat.
3. Do step 1 again, so that the pictures show the fixes.
4. Close each comment whose screen didn't change, or looks as on `main` again. Say what was done, or why nothing was
   changed, in words the owner understands:

   ```bash
   python -m reviews close <story>… --outcome "<what was done, or why nothing was changed>"
   ```

   It refuses a screen that has changed since the comment, because the owner sees that one again. When only some screens of a
   group changed, close the others.
5. Go to step 2 for the next round. It shows only what has changed since, and the closed comments.

## 6. The end

1. Commit `docs/reviews/screens/<branch>.json` and the pictures if anything is still open there. Closing comments changes
   the file too.
2. `python -m reviews.approvals` has to say that every changed screen is approved. If it names screens, go
   back to step 2.
3. Tell the owner that the review is over. If `prepare` listed closed comments, there is no round for them: list each
   with its outcome in this message. The owner can still object, and then it's a finding like any other.

## When something changes on the way

- **The pictures change while the owner is looking**, for example after a rebase: `prepare` refuses. Tell the owner, run
  `python -m reviews stop`, then `prepare`, the missing verdicts and `serve`. Answers stay for every screen whose two pictures
  are the same.
- **The session was interrupted:** start again at step 1. If `prepare` says that the owner is done with the round, go to step 4. If the branch's file has
  comments with `"closed": null`, they still have to be dealt with, so go to step 5.
- **A rebase brings new pictures from `main`:** screens that were approved can be open again. That's intended, since the
  owner never saw these two pictures side by side.
