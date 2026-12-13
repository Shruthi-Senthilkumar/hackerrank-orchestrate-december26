"""Check log.txt against the AGENTS.md transcript format: session-start entries, the four section labels in order on
every turn entry, no template placeholders, LF only, and which phases the entries mention. Never prints entry text."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = ["User Prompt:", "Agent Response Summary:", "Actions:", "Context:"]
PLACEHOLDERS = ["<actual request", "<what you did", "<relevant tool call", "<coding harness>", "<runtime model",
                "<short title>", "[ISO-8601 timestamp]"]


def main(path=ROOT / "log.txt"):
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8")
    entries = re.split(r"(?m)^(?=## \[)", text)
    entries = [e for e in entries if e.startswith("## [")]
    starts = [e for e in entries if "SESSION START" in e.splitlines()[0]]
    turns = [e for e in entries if "SESSION START" not in e.splitlines()[0]]
    bad = []
    for e in turns:
        pos = [e.find(lbl) for lbl in LABELS]
        if -1 in pos or pos != sorted(pos):
            bad.append(e.splitlines()[0][:90])
    ph = [p for p in PLACEHOLDERS if p in text]
    phases = sorted({int(m) for m in re.findall(r"(?i)phase\s*(\d+)", "\n".join(e.splitlines()[0] for e in turns))})
    print(f"entries: {len(entries)} (session starts {len(starts)}, turns {len(turns)}); CRLF: {b'\r\n' in raw}")
    print(f"turns missing or misordered labels: {len(bad)}", bad[:5])
    print(f"template placeholders left: {ph}")
    print(f"phases named in turn titles: {phases}")
    print("first:", entries[0].splitlines()[0][:60] if entries else None, "| last:", entries[-1].splitlines()[0][:80])


if __name__ == "__main__":
    main(*sys.argv[1:])
