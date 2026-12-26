# swarm.cafe

- **A new feature starts with `just design <brief-or-sentence>`**, typed by the owner. It opens a worktree on a branch
  of its own and starts the brainstorm there; from the owner's `/design` on, the run goes by itself up to the push.
- `just check`: the fast gate, lint and unit tests. Run it constantly. `just check --full` adds the heavy parts.
- `dvc.lock` records with which files the heavy parts passed. `just check --full` updates those of `check`,
  `just verify` all. Run `just verify` before a push and commit the file, or the pull request fails.
- Merge a pull request with GitHub's merge button. Then everything runs in full on `main`: when that fails, fix it first.
- `just build`: the build, no tests.
- `just verify`: everything slow, once at the end of each feature. Like `just check`, it never asks a model.
- `just pictures`: draws every story of the website and updates the committed pictures in `web/pictures/`. `just check` fails
  when a story no longer looks like its picture.
- **A branch that changes pictures is reviewed by the owner**, with `/review-screens` after its last task and before
  `/audit`. `just verify` fails while a changed screen isn't approved. Only the owner approves.
- `just e2e-tests`: a real coder builds a small task. It asks a model and costs money, so only when the owner asks for it.
- `just try-task <repository> <task-file>`: the same with a task and a repository of your own, which stays as it is.
- What the product promises is in `docs/design`, how it's built in `docs/architecture`, and the workflow and the build
  order in `docs/implementation`.
