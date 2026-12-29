import os
import signal
import sys

from .__main__ import execute, parser


def interrupt(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    if os.name == "nt":
        signal.signal(signal.SIGBREAK, interrupt)
        if not sys.stdin.readline():
            raise SystemExit(1)
    raise SystemExit(execute(parser().parse_args(), float(os.environ.pop("GALLERY_CLI_DEADLINE"))))
