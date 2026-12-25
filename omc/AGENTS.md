# swarm.cafe

- **A new feature starts with `just design <brief-or-sentence>`**, typed by the owner. It opens a worktree on a branch
  of its own and starts the brainstorm there; from the owner's `/design` on, the run goes by itself up to the push.
- `just check`: the fast gate, lint and unit tests. Run it constantly.
- `just build`: the build, no tests.
- `just verify`: everything slow, once at the end of each feature. Like `just check`, it never asks a model.
- What the product promises is in `docs/design`, how it's built in `docs/architecture`, and the workflow and the build
  order in `docs/implementation`.
