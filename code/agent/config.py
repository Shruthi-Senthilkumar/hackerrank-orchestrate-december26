"""Central configuration: paths, provider chains, prices, limits and per-case caps (all from env)."""
import os
import re
import time
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
ROOT = CODE_DIR.parent if CODE_DIR.name == "code" else CODE_DIR
DATASET = Path(os.environ["DATASET_DIR"]).resolve() if os.environ.get("DATASET_DIR") else ROOT / "dataset"
MEDIA_DIR = DATASET / "media"
CACHE_DIR = CODE_DIR / ".cache"
DEFAULT_INPUT = DATASET / "marketing_requests.csv"
DEFAULT_OUTPUT = ROOT / "output.csv"


def _env(name, default=""):
    return os.environ.get(name, default)


def _env_list(name, default):
    return [m.strip() for m in _env(name, default).split(",") if m.strip()]


# ---------------------------------------------------------------- run identity and switches
_DEFAULT_RUN_ID = time.strftime("%Y%m%d-%H%M%S")


def run_id():
    """Id stamped on every ledger line (env RUN_ID, else the process start time)."""
    return _env("RUN_ID") or _DEFAULT_RUN_ID


def offline():
    """OFFLINE=1 makes any non-cached model call raise (replays and tests only)."""
    return _env("OFFLINE") == "1"


# ---------------------------------------------------------------- providers and chains
# All text providers speak the OpenAI chat API (openai SDK with a per-provider base_url); gemini is vision only.
PROVIDERS = {
    "openai": {"base_url": None, "key_env": "OPENAI_API_KEY"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY"},
    "cerebras": {"base_url": "https://api.cerebras.ai/v1", "key_env": "CEREBRAS_API_KEY"},
    "mistral": {"base_url": "https://api.mistral.ai/v1", "key_env": "MISTRAL_API_KEY"},
    "gemini": {"base_url": None, "key_env": "GEMINI_API_KEY"},
}

# chain name -> "provider:model,provider:model" (first available entry is tried first, the rest are fallbacks)
CHAIN_DEFAULTS = {
    "planner": "openai:gpt-6.2-sol,groq:openai/gpt-oss-120b",
    "lite": "openai:gpt-6-luna,groq:openai/gpt-oss-20b",
    "judge": "openai:gpt-6-luna,groq:openai/gpt-oss-20b",
    "vision": ("gemini:gemini-3.8-flash,gemini:gemini-3.7-flash,gemini:gemini-3.6-flash,gemini:gemini-3.5-flash,"
               "gemini:gemini-3.5-flash-lite,gemini:gemini-3.1-flash-lite,groq:qwen/qwen3.8-27b"),
}


def parse_chain(text):
    """'openai:gpt-x,groq:openai/gpt-oss-120b' -> [('openai', 'gpt-x'), ('groq', 'openai/gpt-oss-120b')]."""
    out = []
    for item in [t.strip() for t in text.split(",") if t.strip()]:
        provider, _, model = item.partition(":")
        if provider not in PROVIDERS or not model:
            raise ValueError(f"bad chain entry {item!r}; expected provider:model with provider in {sorted(PROVIDERS)}")
        out.append((provider, model))
    return out


def chain(name):
    """The configured chain for planner / lite / judge / vision (env NAME_CHAIN overrides the default)."""
    return parse_chain(_env(f"{name.upper()}_CHAIN", CHAIN_DEFAULTS[name]))


def provider_available(provider):
    return bool(os.environ.get(PROVIDERS[provider]["key_env"]))


def available_chain(name):
    """The chain without providers that have no key in the environment."""
    return [(p, m) for p, m in chain(name) if provider_available(p)]


def get_api_key(provider):
    """Return the provider's key from env; never print or log it."""
    env = PROVIDERS[provider]["key_env"]
    key = os.environ.get(env)
    if not key:
        raise RuntimeError(f"{env} is not set in the environment")
    return key


# model-id prefixes that accept reasoning_effort="low" (hidden reasoning tokens are costly)
LOW_EFFORT_PREFIXES = tuple(_env_list("LOW_EFFORT_PREFIXES", "openai/gpt-oss"))

# ---------------------------------------------------------------- prices and spend caps
# USD per 1M tokens: (input, cached input, output). Reasoning tokens are billed as output. Absent = free tier.
PRICES = {
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
}
SPEND_CAP_USD = float(_env("SPEND_CAP_USD", "30"))
CASE_CAP_USD = float(_env("CASE_CAP_USD", "0.25"))


def price_of(model):
    return PRICES.get(model)


def call_cost(model, tokens_in, tokens_cached, tokens_out):
    """USD cost of one call; 0 for models without a price (free tier)."""
    p = price_of(model)
    if not p:
        return 0.0
    cached = min(tokens_cached or 0, tokens_in)
    return ((tokens_in - cached) * p[0] + cached * p[1] + (tokens_out or 0) * p[2]) / 1_000_000


# ---------------------------------------------------------------- limits and per-case caps
_LIMIT_DEFAULTS = {"openai": (500, 400_000), "groq": (30, 8_000), "cerebras": (30, 60_000),
                   "mistral": (60, 100_000), "gemini": (10, 250_000)}


def limits(provider):
    """(requests per minute, tokens per minute) for a provider; env RPM_<PROVIDER> / TPM_<PROVIDER> override."""
    rpm, tpm = _LIMIT_DEFAULTS[provider]
    return int(_env(f"RPM_{provider.upper()}", str(rpm))), int(_env(f"TPM_{provider.upper()}", str(tpm)))


# ---------------------------------------------------------------- decision thresholds (code-side, not tunable by env)
MONEY_EPS = 1e-9                 # float tolerance when comparing USD amounts against caps and budgets
MIN_ALLOCATION_USD = 1           # best-first fill skips rooms smaller than one whole dollar
LITE_NEAR_TIE_REL = 0.10         # top two rows within 10% of each other: the full planner decides, not the lite path
TIMESTAMP_TOLERANCE_S = 0.5      # a cited video timestamp may sit this far outside a known window
QUOTE_TEXTS_PER_CASE = 3         # signed-note texts (quotes, arm terms, contribution terms) passed to the parser
QUOTE_TEXT_CHARS = 650           # characters of each signed note shown to the parser
ECHO_CHARS = 1500                # characters of an earlier model reply echoed back in a re-ask or tool round
PEER_ADS_IN_PACK, PEER_ADS_ON_REQUEST, PEER_ROWS_PER_AD = 3, 6, 2   # peer benchmarks: pack default, tool call, rows/ad


MAX_STEPS_PER_CASE = int(_env("MAX_STEPS_PER_CASE", "12"))
MAX_TOKENS_PER_CASE = int(_env("MAX_TOKENS_PER_CASE", "60000"))
CALL_TIMEOUT_S = float(_env("CALL_TIMEOUT_S", "90"))
MAX_RETRIES = int(_env("MAX_RETRIES", "4"))
MAX_IMAGES_PER_REQUEST = 3
MAX_MEDIA_BYTES = 20 * 1024 * 1024
USAGE_LEDGER = CACHE_DIR / "usage.jsonl"
RUN_LOG = CODE_DIR / "run.log"
CREATIVE_CACHE = CODE_DIR / "creative_cache" / "creatives.json"
LLM_CACHE_DIR = CACHE_DIR / "llm"
TRACES_DIR = CODE_DIR / "traces"


# ---------------------------------------------------------------- secrets: patterns and redaction
SECRET_PATTERNS = [
    ("groq key", re.compile(r"gsk_[A-Za-z0-9]{20,}")),
    ("google key", re.compile(r"AIza[A-Za-z0-9_\-]{30,}")),
    ("openai-style key", re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{20,}")),
    ("cerebras key", re.compile(r"(?<![A-Za-z0-9])csk-[A-Za-z0-9]{20,}")),
    ("assigned key", re.compile(r"(?i)(?:api[_-]?key|secret|token)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{24,}")),
    ("bearer token", re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]{30,}")),
    ("private key", re.compile(r"BEGIN (?:[A-Z]+ )?PRIVATE KEY-----(?:[\s\\]|n)*[A-Za-z0-9+/=]{40,}")),
]


def secret_label(text):
    """Name of the first key-like pattern found in text (or an env key value), else None."""
    s = str(text)
    for prov in PROVIDERS.values():
        val = os.environ.get(prov["key_env"])
        if val and len(val) >= 8 and val in s:
            return "env key value"
    for label, pat in SECRET_PATTERNS:
        if pat.search(s):
            return label
    return None


def redact(text):
    """Replace env key values and key-like strings, so errors and traces never carry a credential."""
    s = str(text)
    for prov in PROVIDERS.values():
        val = os.environ.get(prov["key_env"])
        if val and len(val) >= 8:
            s = s.replace(val, "[redacted]")
    for _, pat in SECRET_PATTERNS:
        s = pat.sub("[redacted]", s)
    return s
