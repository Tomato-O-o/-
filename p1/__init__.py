"""Isolated Jianxu P1 pilot, no desktop, cloud or publishing imports."""

import sys
from pathlib import Path

DEV = Path(__file__).resolve().parent.parent
if (DEV / "release.txt").is_file():
    # The installed engine keeps media, models and the P1 database in the workspace.
    from engine import ROOT as DEV
sys.path[:0] = [
    str(DEV / sub) for sub in (".runtime", ".vision", ".scene", ".inference")
]
