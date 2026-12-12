"""Thin wrapper: the implementation ships with the solution in code/evaluation/usage_report.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from evaluation.usage_report import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
