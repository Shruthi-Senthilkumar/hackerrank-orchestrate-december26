"""Named '## Title' sections of a markdown report: extract one, or replace (append) it in place. No agent imports."""
import re
from pathlib import Path

# sections written by separate tools; the evaluator keeps them when it rewrites evaluation.md
KEPT_SECTIONS = ("Red-team", "Independent audit", "Independent recompute", "Sensitivity")


def _pattern(title):
    return re.compile(rf"^## {re.escape(title)}\b.*?(?=^## |\Z)", re.S | re.M)


def extract(text, title):
    m = _pattern(title).search(text)
    return m.group(0) if m else ""


def replace(text, title, section):
    """Put `section` (which starts with '## title') in place of the old one, or append it."""
    section = section.rstrip() + "\n"
    m = _pattern(title).search(text)
    if m:
        return text[:m.start()] + section + ("\n" if text[m.end():] else "") + text[m.end():]
    return text.rstrip() + "\n\n" + section


def write_section(path, title, section):
    p = Path(path)
    old = p.read_text(encoding="utf-8") if p.is_file() else ""
    p.write_text(replace(old, title, section), encoding="utf-8", newline="\n")
