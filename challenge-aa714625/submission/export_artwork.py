#!/usr/bin/env python3
"""Run scripts/export_artwork.py. Same three arguments, same implementation."""
import runpy
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "scripts" / "export_artwork.py"
if not TARGET.is_file():
    print(f"missing {TARGET}", file=sys.stderr)
    sys.exit(1)
sys.argv[0] = str(TARGET)
runpy.run_path(str(TARGET), run_name="__main__")
