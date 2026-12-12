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


def _env(name, default=""):
    return os.environ.get(name, default)


def _env_list(name, default):
    return [m.strip() for m in _env(name, default).split(",") if m.strip()]


REASONING_MODEL = _env("REASONING_MODEL", "qwen/qwen3.8-27b")  # parsing, planning, judging
FALLBACK_MODELS = _env_list("FALLBACK_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b")  # error/rate limit only
LITE_MODEL = _env("LITE_MODEL", "openai/gpt-oss-20b")  # slim rationale-only calls on the lite path
# model-id prefixes that accept reasoning_effort="low" (hidden reasoning tokens are costly)
LOW_EFFORT_PREFIXES = tuple(_env_list("LOW_EFFORT_PREFIXES", "openai/gpt-oss"))
VISION_MODEL = _env("VISION_MODEL", "gemini-3.8-flash")
# sibling Gemini flash models tried when VISION_MODEL hits its (free-tier) daily quota
VISION_FALLBACK_MODELS = _env_list("VISION_FALLBACK_MODELS", "gemini-3.7-flash,gemini-3.6-flash,gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite")

MAX_STEPS_PER_CASE = int(_env("MAX_STEPS_PER_CASE", "12"))
MAX_TOKENS_PER_CASE = int(_env("MAX_TOKENS_PER_CASE", "60000"))
MAX_COST_USD_PER_CASE = float(_env("MAX_COST_USD_PER_CASE", "0.05"))


def get_api_key(name):
    """Return the key from env (GROQ_API_KEY / GEMINI_API_KEY); never print or log it."""
    key = os.environ.get(name)
    if not key:
        raise RuntimeError(f"{name} is not set in the environment")
    return key

# LLM client limits (per model family); keep below provider free-tier ceilings.
GROQ_RPM = int(_env("GROQ_RPM", "30"))
GROQ_TPM = int(_env("GROQ_TPM", "8000"))
GEMINI_RPM = int(_env("GEMINI_RPM", "10"))
GEMINI_TPM = int(_env("GEMINI_TPM", "250000"))
CALL_TIMEOUT_S = float(_env("CALL_TIMEOUT_S", "90"))
MAX_RETRIES = int(_env("MAX_RETRIES", "4"))
MAX_IMAGES_PER_REQUEST = 3
MAX_MEDIA_BYTES = 20 * 1024 * 1024
USAGE_LEDGER = CACHE_DIR / "usage.jsonl"
CREATIVE_CACHE = CODE_DIR / "creative_cache" / "creatives.json"
LLM_CACHE_DIR = CACHE_DIR / "llm"
TRACES_DIR = CODE_DIR / "traces"
