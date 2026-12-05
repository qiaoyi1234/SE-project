"""Use the lab-four source; permit a separate baseline via MARKET_SOURCE."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("MARKET_SOURCE", ROOT / "project"))))
