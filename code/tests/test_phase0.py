import subprocess
import sys
from pathlib import Path

import pytest

from agent import config

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import devlog  # noqa: E402
except ImportError:          # a code.zip checkout has no scripts/
    devlog = None
NEEDS_SCRIPTS = pytest.mark.skipif(not (Path(__file__).resolve().parents[2] / "scripts").is_dir(), reason="repo scripts/ are not shipped in code.zip")


def test_paths_are_repo_relative():
    import os
    want = Path(os.environ["DATASET_DIR"]).resolve() if os.environ.get("DATASET_DIR") else ROOT / "dataset"
    assert config.DATASET == want
    assert config.MEDIA_DIR.parent == config.DATASET


@NEEDS_SCRIPTS
def test_devlog_refuses_secret_and_placeholder():
    for bad in ("key gsk_" + "a1" * 12, "AIza" + "b2" * 18, "x sk-" + "c3" * 12, "api_key=" + "d4" * 10,
                "-----BEGIN RSA " + "PRIVATE KEY-----", "<...>"):
        try:
            devlog.check(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    devlog.check("a task-based plan; keys look like gsk_ or AIza prefixes, set api_key=... in env")


def test_cli_help():
    r = subprocess.run([sys.executable, str(ROOT / "code" / "main.py"), "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "--dry-run" in r.stdout
