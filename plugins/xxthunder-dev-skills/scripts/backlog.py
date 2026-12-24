# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Launcher: runs `asf.backlog` as a script, as the skills call it."""
import sys

from asf.backlog import main

if __name__ == "__main__":
    sys.exit(main())
