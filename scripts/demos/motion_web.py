"""Compatibility entry point for the standalone motion console."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from apps.api.motion import *  # noqa: F401,F403
from apps.api.motion import main

if __name__ == '__main__':
    main()
