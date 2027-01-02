set positional-arguments

# The fast gate. Run it constantly. With --full, also the heavy parts, which passed.lock then records as passed.
check *args:
    @just omc gate run check "$@"

# Downloads what the gates need, unless it's there: the website's packages, the browser, the images for containers. They download nothing themselves. With `check`, only what that one needs
prepare *args:
    @./tools.sh prepare "$@"

# The build, no tests.
build:
    @just omc gate run build

# Everything slow, once at the end of a feature. Never asks a model.
verify *args:
    @just omc gate run verify "$@"

# Draws every story of the website and updates the committed pictures, web/pictures/. Needs Nix.
pictures:
    @./tools.sh website pictures update

# Makes the migration for a changed src/store/sql/schema.sql or src/store/shared/shared.sql: drafts it, proves it with CQL and tries it on fuzzed data
migration *args:
    @./tools.sh migrations make "$@"

# What CI's job `migrations` runs: proves every migration anew, and migrates fuzzed and recorded databases. Makes none
prove-all-migrations *args:
    @./tools.sh migrations prove-all "$@"

# Every role and a small epic on real models. Needs Docker, and Claude Code signed in on this machine
e2e-tests *args:
    @./tools.sh e2e "$@"

# The GitHub connector and four small epics on the real GitHub, only on demand and only on swarm-cafe/test-project. Needs the file with the trial app in SWARM_GITHUB_APP, and `gh` signed in as somebody who manages that repository
github-tests *args:
    @./tools.sh github "$@"

# Have a real coder build one task in a repository of yours. The first line of the file is the task's title
[no-cd]
try-task repository task-file:
    @{{ quote(justfile_directory()) }}/tools.sh try-task "$@"

# Sets up GitHub: how main and the releases are protected, the security settings, and that e2e-tests wait for the owner. Needs an administrator, and can be repeated.
ci-setup:
    @./tools.sh ci-setup

# Brings the pushed branch into main: opens the pull request, and has GitHub merge it when CI has passed
merge:
    @./tools.sh merge

import 'omc/omc.just'
