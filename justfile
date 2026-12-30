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

# Makes the migration for a changed src/swarm_cafe/store/schema.sql or projects/shared.sql: drafts it, proves it with CQL and tries it on fuzzed data
migration *args:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m migrations.make "$@"

# What CI's job `migrations` runs: proves every migration anew, and migrates fuzzed and recorded databases. Makes none
prove-all-migrations *args:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m migrations.prove_all "$@"

# Every role and a small epic on real models, only on demand. Needs Docker, and Claude Code signed in on this machine
e2e-tests *args:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m pytest tests/e2e -m e2e "$@"

# The GitHub connector and four small epics on the real GitHub, only on demand and only on swarm-cafe/test-project. Needs the file with the trial app in SWARM_GITHUB_APP, and `gh` signed in as somebody who manages that repository
github-tests *args:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m pytest tests/github -m github -n 10 --dist worksteal "$@"

# Have a real coder build one task in a repository of yours. The first line of the file is the task's title
[no-cd]
try-task repository task-file:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; PYTHONPATH={{ quote(justfile_directory()) }} uv run --frozen --project {{ quote(justfile_directory()) }} python -P -m checks.try_task "$@"

# Sets up GitHub: how main and the releases are protected, and the security settings. Needs an administrator, and can be repeated.
ci-setup:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m ci.setup

# Brings the pushed branch into main: opens the pull request, and has GitHub merge it when CI has passed
merge:
    @unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m ci.merge

import 'omc/omc.just'
