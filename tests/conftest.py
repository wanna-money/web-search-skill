"""Make the skill root importable as a package.

We don't ship a setup.py — `scripts/` is just a flat package living next to
SKILL.md. Tests need to do `from scripts.search import search`, so we
prepend the skill root to sys.path here.
"""

from __future__ import annotations

import os
import sys

SKILL_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)
