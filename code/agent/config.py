"""Central configuration: repo-relative paths, model ids and per-case limits from env."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CODE_DIR = ROOT / "code"
DATASET = ROOT / "dataset"
MEDIA_DIR = DATASET / "media"
CACHE_DIR = CODE_DIR / ".cache"
DEFAULT_INPUT = DATASET / "marketing_requests.csv"
DEFAULT_OUTPUT = ROOT / "output.csv"


def _load_env_file(path):
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env_file(CODE_DIR / ".env")


def _env(name, default=""):
    return os.environ.get(name, default)


def _env_list(name, default):
    return [m.strip() for m in _env(name, default).split(",") if m.strip()]


REASONING_MODEL = _env("REASONING_MODEL", "qwen/qwen3.8-27b")  # parsing, planning, judging
FALLBACK_MODELS = _env_list("FALLBACK_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b")  # error/rate limit only
VISION_MODEL = _env("VISION_MODEL")  # exact Gemini flash id, set in env

MAX_STEPS_PER_CASE = int(_env("MAX_STEPS_PER_CASE", "12"))
MAX_TOKENS_PER_CASE = int(_env("MAX_TOKENS_PER_CASE", "60000"))
MAX_COST_USD_PER_CASE = float(_env("MAX_COST_USD_PER_CASE", "0.05"))


def get_api_key(name):
    """Return the key from env (GROQ_API_KEY / GEMINI_API_KEY); never print or log it."""
    key = os.environ.get(name)
    if not key:
        raise RuntimeError(f"{name} is not set in the environment")
    return key
