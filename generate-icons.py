#!/usr/bin/env python3
"""Generate simple mail icon PNGs for the extension. Requires no dependencies (pure SVG→PNG via macOS sips)."""

import subprocess
import tempfile
from pathlib import Path

ICON_DIR = Path(__file__).parent / "extension" / "icons"
ICON_DIR.mkdir(exist_ok=True)

SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect x="8" y="28" width="112" height="72" rx="8" fill="#007AFF"/>
  <path d="M8 36 L64 72 L120 36" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""

SIZES = [16, 32, 48, 128]

with tempfile.NamedTemporaryFile(suffix=".svg", mode="w", delete=False) as f:
    f.write(SVG)
    svg_path = f.name

for size in SIZES:
    out = ICON_DIR / f"icon-{size}.png"
    # Use sips on macOS or rsvg-convert / ImageMagick as fallback
    try:
        # Try qlmanage (macOS)
        subprocess.run(
            ["qlmanage", "-t", "-s", str(size), "-o", str(ICON_DIR), svg_path],
            capture_output=True, timeout=10,
        )
        generated = Path(svg_path + ".png")
        if generated.exists():
            generated.rename(out)
            print(f"  Created {out.name}")
            continue
    except Exception:
        pass

    try:
        # Try rsvg-convert
        subprocess.run(
            ["rsvg-convert", "-w", str(size), "-h", str(size), svg_path, "-o", str(out)],
            capture_output=True, timeout=10, check=True,
        )
        print(f"  Created {out.name}")
    except Exception:
        try:
            # Try ImageMagick convert
            subprocess.run(
                ["convert", "-background", "none", "-resize", f"{size}x{size}", svg_path, str(out)],
                capture_output=True, timeout=10, check=True,
            )
            print(f"  Created {out.name}")
        except Exception:
            print(f"  SKIP {out.name} — install rsvg-convert or imagemagick, or create manually")

print("\nIf icons weren't generated, create 16/32/48/128px PNGs manually in extension/icons/")
