"""Allow running the package via `python3 -m writing_assist`."""

import sys

from writing_assist.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
