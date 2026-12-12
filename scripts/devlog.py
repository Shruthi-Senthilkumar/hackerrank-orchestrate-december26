"""Append-only development transcript writer for log.txt (see AGENTS.md)."""
import argparse
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "log.txt"

PLACEHOLDER = re.compile(r"<[^<>\n]*>")
SECRETS = [
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[A-Za-z0-9_\-]{30,}"),
    re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"api_key\s*=\s*['\"]?[A-Za-z0-9_\-]{16,}", re.I),
    re.compile(r"BEGIN (?:[A-Z]+ )?PRIVATE KEY"),
    re.compile(r"(?<![A-Za-z0-9])csk-[A-Za-z0-9]{20,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]{30,}"),
]


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check(text):
    """Raise ValueError if text has template placeholders or secret-like strings."""
    if PLACEHOLDER.search(text):
        raise ValueError("refused: template placeholder like <...> found")
    for pat in SECRETS:
        if pat.search(text):
            raise ValueError("refused: secret-like string found (redact it first)")


def git(*args):
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
        return out.stdout.strip()
    except Exception:
        return "unknown"


def text_arg(value, file):
    if file:
        return Path(file).read_text(encoding="utf-8").strip()
    return (value or "").strip()


def actions_block(raw):
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    return "\n".join(ln if ln.startswith("- ") else f"- {ln}" for ln in lines)


def build_session_start(a):
    lines = [
        f"## [{now()}] SESSION START",
        "",
        f"tool={a.tool}",
        f"model={a.model}",
        f"Repo Root: {ROOT}",
        f"Branch: {a.branch or git('branch', '--show-current')}",
        f"Worktree: {a.worktree}",
    ]
    if a.parent_agent:
        lines.append(f"Parent Agent: {a.parent_agent}")
    return "\n".join(lines)


def build_turn(a):
    prompt = text_arg(a.prompt, a.prompt_file)
    summary = text_arg(a.summary, a.summary_file)
    actions = actions_block(text_arg(a.actions, a.actions_file))
    extra = text_arg(a.context, a.context_file)
    if not (a.title and prompt and summary and actions):
        raise ValueError("refused: title, prompt, summary and actions are required")
    ctx = [f"tool={a.tool}", f"model={a.model}", f"Branch: {a.branch or git('branch', '--show-current')}"]
    if extra:
        ctx.append(extra)
    return "\n".join([
        f"## [{now()}] {a.title}", "",
        "User Prompt:", prompt, "",
        "Agent Response Summary:", summary, "",
        "Actions:", actions, "",
        "Context:", "\n".join(ctx),
    ])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--session-start", action="store_true")
    p.add_argument("--tool", default="Claude Code CLI")
    p.add_argument("--model", required=True)
    p.add_argument("--branch")
    p.add_argument("--worktree", default="main")
    p.add_argument("--parent-agent")
    p.add_argument("--title")
    for name in ("prompt", "summary", "actions", "context"):
        p.add_argument(f"--{name}")
        p.add_argument(f"--{name}-file")
    a = p.parse_args(argv)
    try:
        entry = build_session_start(a) if a.session_start else build_turn(a)
        check(entry)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    with open(LOG, "a", encoding="utf-8", newline="\n") as f:
        if f.tell() > 0:
            f.write("\n")
        f.write(entry + "\n")
    print(f"appended to {LOG.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
