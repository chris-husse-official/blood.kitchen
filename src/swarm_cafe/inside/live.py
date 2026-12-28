"""The first process of a container that stays. It only waits, and collects what has ended, until it's killed.

A process whose parent is gone becomes a child of this one. Without somebody who collects it, it would stay in the list
of processes after its end.
"""

import os
import signal


def main() -> None:
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD})  # so that none is missed between two waits
    while True:
        try:
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            pass  # there are none
        signal.sigwait({signal.SIGCHLD})


if __name__ == "__main__":
    main()
