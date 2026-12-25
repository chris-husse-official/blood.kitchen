set positional-arguments

# The fast gate. Run it constantly.
check *args:
    @just omc gate run check "$@"

# The build, no tests.
build:
    @just omc gate run build

# Everything slow, once at the end of a feature. Never asks a model.
verify *args:
    @just omc gate run verify "$@"

import 'omc/omc.just'
