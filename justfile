set positional-arguments

# The fast gate. Run it constantly. With --full, also the heavy parts, which dvc.lock then records as passed.
check *args:
    @just omc gate run check "$@"

# The build, no tests.
build:
    @just omc gate run build

# Everything slow, once at the end of a feature. Never asks a model.
verify *args:
    @just omc gate run verify "$@"

# Draws every story of the website and updates the committed pictures, web/pictures/. Needs Nix.
pictures:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m website pictures update

# Real agents on real models, only on demand. Needs Docker and CLAUDE_CODE_OAUTH_TOKEN, or a sign-in in the namespace `e2e`
e2e-tests *args:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m pytest tests/e2e -m e2e "$@"

# Have a real coder build one task in a repository of yours. The first line of the file is the task's title
[no-cd]
try-task repository task-file:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; PYTHONPATH={{ quote(justfile_directory()) }} uv run --frozen --project {{ quote(justfile_directory()) }} python -P -m checks.try_task "$@"

# Sets up GitHub: how main and the releases are protected, and the security settings. Needs an administrator, and can be repeated.
ci-setup:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m ci.setup

# Brings the pushed branch into main: opens the pull request, merges it when CI has passed, and waits for the run on main
merge:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m ci.merge

import 'omc/omc.just'
