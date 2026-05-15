"""web-search skill package root."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

# Packages that must be importable for the skill to work.
# Keys are importable module names; values are the pip install name (may differ).
_REQUIRED: dict[str, str] = {
    "httpx": "httpx[http2]",
    "selectolax": "selectolax",
    "readability": "readability-lxml",
    "markdownify": "markdownify",
    "lxml": "lxml",
    "charset_normalizer": "charset-normalizer",
}

_CHECKED = False  # module-level flag: run at most once per process


def _ensure_deps() -> None:
    """Install missing dependencies from scripts/requirements.txt.

    Designed to be silent on success and informative on failure — it must
    never crash the import chain with an unhandled exception.
    """
    global _CHECKED
    if _CHECKED:
        return
    _CHECKED = True

    missing = [mod for mod in _REQUIRED if importlib.util.find_spec(mod) is None]
    if not missing:
        return

    req_file = Path(__file__).parent / "requirements.txt"
    if not req_file.exists():
        print(
            f"[web-search] WARNING: missing packages {missing} and "
            f"requirements.txt not found at {req_file}. "
            "Install manually: pip install httpx[http2] selectolax "
            "readability-lxml markdownify lxml charset-normalizer",
            file=sys.stderr,
        )
        return

    print(
        f"[web-search] Installing missing packages {missing} from {req_file} ...",
        file=sys.stderr,
    )

    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", str(req_file), "-q"],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except FileNotFoundError:
        # sys.executable doesn't exist or pip module is absent (stripped env).
        print(
            "[web-search] WARNING: could not invoke pip — Python executable "
            f"{sys.executable!r} not found or pip is unavailable. "
            f"Install manually: pip install -r {req_file}",
            file=sys.stderr,
        )
        return
    except subprocess.TimeoutExpired:
        print(
            "[web-search] WARNING: pip install timed out after 120s. "
            "Check network connectivity or install manually: "
            f"pip install -r {req_file}",
            file=sys.stderr,
        )
        return
    except Exception as exc:
        print(
            f"[web-search] WARNING: pip install failed unexpectedly: {exc}. "
            f"Install manually: pip install -r {req_file}",
            file=sys.stderr,
        )
        return

    if result.returncode != 0:
        print(
            f"[web-search] WARNING: pip install exited with code {result.returncode}.\n"
            f"  stdout: {result.stdout.strip()}\n"
            f"  stderr: {result.stderr.strip()}\n"
            f"Install manually: pip install -r {req_file}",
            file=sys.stderr,
        )
        return

    # Verify the packages are actually importable now — pip can succeed but
    # install into a different Python's site-packages (e.g. system vs venv).
    still_missing = [mod for mod in missing if importlib.util.find_spec(mod) is None]
    if still_missing:
        print(
            f"[web-search] WARNING: pip reported success but {still_missing} "
            "are still not importable. This usually means pip installed into a "
            "different Python environment. Activate the correct venv and run: "
            f"pip install -r {req_file}",
            file=sys.stderr,
        )
        return

    print(f"[web-search] Installed {missing} successfully.", file=sys.stderr)


# Skip auto-install when running inside pytest to avoid polluting the test
# environment and to surface missing-dependency errors clearly in CI.
if not os.environ.get("PYTEST_CURRENT_TEST") and "pytest" not in sys.modules:
    _ensure_deps()
