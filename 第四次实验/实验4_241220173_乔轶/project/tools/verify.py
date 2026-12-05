"""Delegate to the full experiment-four analysis and test runner."""

import subprocess
import sys
from pathlib import Path


def main():
    submission = Path(__file__).resolve().parents[2]
    subprocess.run(
        [sys.executable, str(submission / "test" / "run_lab.py"), "--stage", "all"],
        cwd=submission,
        check=True,
    )


if __name__ == "__main__":
    main()
