from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE_PATHS = [str(ROOT / name) for name in ("app", "jp", "tools")]
sys.path[:0] = CODE_PATHS
# for the tests that start another Python
os.environ["PYTHONPATH"] = os.pathsep.join(CODE_PATHS)
# constants.py derives every path from argv[0], so point it at the application
sys.argv[0] = str(ROOT / "main.py")
