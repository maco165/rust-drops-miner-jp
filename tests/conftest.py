from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# constants.py derives every path from argv[0], so point it at the application
sys.argv[0] = str(ROOT / "main.py")
# pystray connects to the display as soon as it's imported on Linux
if sys.platform == "linux":
    os.environ.setdefault("PYSTRAY_BACKEND", "dummy")
