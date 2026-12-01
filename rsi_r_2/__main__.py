"""Portable CLI entry point when invoking `python3 -m rsi_r_2 ...`."""
from pathlib import Path
import sys

_PKG_DIR = str(Path(__file__).resolve().parent)
if _PKG_DIR not in sys.path:
    sys.path.insert(0, _PKG_DIR)

from cli import main

if __name__ == '__main__':
    sys.exit(main())
