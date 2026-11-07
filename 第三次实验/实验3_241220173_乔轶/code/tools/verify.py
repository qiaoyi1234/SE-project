"""One command for syntax, style, behavioral tests, source size and build verification."""

import os
import subprocess
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    environment = dict(os.environ, PYTHONIOENCODING="utf-8")
    commands = (
        [sys.executable, "-m", "compileall", "-q", "market", "tests", "tools"],
        [sys.executable, "-m", "ruff", "check", "."],
        [sys.executable, "-m", "ruff", "format", "--check", "."],
        [sys.executable, "-m", "unittest", "discover", "-v"],
        [sys.executable, "tools/count_source.py"],
        [sys.executable, "tools/build.py"],
    )
    for command in commands:
        print("Running:", " ".join(command[1:]), flush=True)
        subprocess.run(command, cwd=root, env=environment, check=True)
    print("All verification steps passed.", flush=True)


if __name__ == "__main__":
    main()
