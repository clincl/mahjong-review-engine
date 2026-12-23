"""The review engine: a Tenhou log in, the review out (see BUILD.md).

Nothing in this folder imports the rest of the trainer, so it can be copied out and run alone.
Importing the folder loads no engine: `judges` does, and `review` when it judges a game.
"""

import os
import sys
from pathlib import Path

# Holds vendor/ and models/: the repo root, unless the folder was copied elsewhere.
ROOT = Path(os.environ.get("MJ_ENGINE_ROOT") or Path(__file__).resolve().parents[3])
VENDOR_LIB = ROOT / "vendor" / "lib"
MORTAL_SRC = ROOT / "vendor" / "Mortal" / "mortal"
MODELS = ROOT / "models"

for p in (str(VENDOR_LIB), str(MORTAL_SRC), str(ROOT / "vendor/mikiri/bindings/python")):
    if p not in sys.path:
        sys.path.insert(0, p)
