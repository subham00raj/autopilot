"""Child-only resource setup, avoiding preexec_fn in a threaded parent."""

import os
import resource
import sys


def main() -> None:
    maximum = int(sys.argv[1]) * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (maximum, maximum))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))
    os.execv("/bin/bash", ["/bin/bash", "--noprofile", "--norc", "-c", sys.argv[2]])


if __name__ == "__main__":
    main()
