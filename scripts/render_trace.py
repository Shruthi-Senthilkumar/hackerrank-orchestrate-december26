"""Thin wrapper: the viewer ships with the solution in code/evaluation/viewer.py (static HTML, no scripts)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from evaluation.viewer import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
