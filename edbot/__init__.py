"""Controller shared by Isaac Lab and the standalone preview."""
import sys
from pathlib import Path

deps = Path(__file__).resolve().parent.parent / ".runtime/reaction-deps"
if deps.is_dir():
    sys.path.append(str(deps))
