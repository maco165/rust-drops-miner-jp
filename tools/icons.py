"""
Draws the icons of the program again, out of the shapes in jp/shapes.py: python tools/icons.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "jp"))

from shapes import LOGO_COLORS, draw_logo

# what Windows asks for, from the tray to the largest icons on the desktop
SIZES = 16, 20, 24, 32, 40, 48, 64, 128, 256
STATES = {"pickaxe": "active", "active": "active", "idle": "idle", "maint": "maint", "error": "error"}


def main() -> None:
    for name, state in STATES.items():
        images = [draw_logo(size, state, *LOGO_COLORS[state == "error"]) for size in reversed(SIZES)]
        path = ROOT / "app" / "icons" / f"{name}.ico"
        images[0].save(path, sizes=[(size, size) for size in SIZES], append_images=images[1:])
        print(path.name, path.stat().st_size)


if __name__ == "__main__":
    main()
