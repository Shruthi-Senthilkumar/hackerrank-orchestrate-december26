import subprocess
import sys
from pathlib import Path

from agent import config

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import devlog  # noqa: E402


def test_paths_are_repo_relative():
    assert config.DATASET == ROOT / "dataset"
    assert config.MEDIA_DIR.parent == config.DATASET


def test_devlog_refuses_secret_and_placeholder():
    for bad in ("key gsk_test123", "AIzaSyABC", "x sk-abc123", "api_key=1", "<...>"):
        try:
            devlog.check(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    devlog.check("a task-based plan")


def test_cli_help():
    r = subprocess.run([sys.executable, str(ROOT / "code" / "main.py"), "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "--dry-run" in r.stdout
