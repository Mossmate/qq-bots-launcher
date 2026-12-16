from __future__ import annotations

import sys
from pathlib import Path

# Keep tests runnable from the repository root as well as from desktop/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
