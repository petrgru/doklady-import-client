"""Regenerates ``icon.ico`` for the exe/installer (multi-size ICO)."""

from __future__ import annotations

import sys
from pathlib import Path

from doklady_import.tray import icon_image


def main() -> None:
    out = Path(__file__).parent / "icon.ico"
    image = icon_image("ok")
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)]
    images = [image.resize(size) for size in sizes]
    images[0].save(out, format="ICO", sizes=sizes, append_images=images[1:])
    sys.stdout.write(f"wrote {out}\n")


if __name__ == "__main__":
    main()
