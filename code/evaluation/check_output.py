"""Check an output CSV against the published contract (header, rows, JSON cells, encoding, arithmetic).

Usage: check_output.py [output.csv] [--input requests.csv] [--partial]
--partial: the output may cover a subset of the input requests (sample runs); otherwise row count must match.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import config  # noqa: E402
JSON_COLS = ("allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json",
             "evidence_refs_json")


def check(output, requests, partial=False, header_path=None):
    """Return (list of problem strings, number of data rows)."""
    problems = []
    raw = Path(output).read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return [f"not UTF-8: {e}"], 0
    if b"\r" in raw:
        problems.append("contains CR characters (LF line endings required)")
    with open(header_path or config.DATASET / "output.csv", encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    with open(output, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    if not rows or rows[0] != header:
        problems.append(f"header differs: {rows[0] if rows else 'empty file'}")
        return problems, max(0, len(rows) - 1)
    data = rows[1:]
    with open(requests, encoding="utf-8", newline="") as f:
        reqs = {r["case_id"]: r for r in csv.DictReader(f)}
    if not partial and len(data) != len(reqs):
        problems.append(f"row count {len(data)} != {len(reqs)} input requests")
    seen = set()
    for n, r in enumerate(data, start=2):
        if len(r) != len(header):
            problems.append(f"line {n}: {len(r)} cells, expected {len(header)}")
            continue
        row = dict(zip(header, r))
        cid = row["case_id"]
        if cid in seen:
            problems.append(f"{cid}: duplicate case_id")
        seen.add(cid)
        if cid not in reqs:
            problems.append(f"{cid}: not in the input requests")
            continue
        parsed = {}
        for col in JSON_COLS:
            cell = row[col]
            try:
                value = json.loads(cell)
            except ValueError:
                problems.append(f"{cid}: {col} is not valid JSON")
                continue
            if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
                problems.append(f"{cid}: {col} is not an array of objects")
                continue
            if json.dumps(value, separators=(",", ":"), ensure_ascii=False) != cell or "\n" in cell:
                problems.append(f"{cid}: {col} is not compact single-line JSON")
            parsed[col] = value
        try:
            left = float(row["unallocated_budget_usd"])
        except ValueError:
            problems.append(f"{cid}: unallocated_budget_usd is not a number")
            continue
        if "allocations_json" in parsed:
            budget = float(reqs[cid]["budget_usd"])
            total = sum(a.get("allocation_usd", 0) for a in parsed["allocations_json"])
            if abs(left - (budget - total)) > 1e-6:
                problems.append(f"{cid}: unallocated {left} != budget {budget} - allocations {total}")
    if not partial:
        missing = set(reqs) - seen
        if missing:
            problems.append(f"{len(missing)} input case_ids missing, e.g. {sorted(missing)[:3]}")
    if not text.endswith("\n"):
        problems.append("file does not end with a newline")
    return problems, len(data)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("output", nargs="?", default=str(config.DEFAULT_OUTPUT))
    ap.add_argument("--input", default=str(config.DEFAULT_INPUT))
    ap.add_argument("--partial", action="store_true")
    a = ap.parse_args(argv)
    if not Path(a.output).is_file():
        print(f"FAIL: {a.output} does not exist")
        return 2
    problems, n = check(a.output, a.input, a.partial)
    print(f"{a.output}: {n} data rows; {'OK' if not problems else str(len(problems)) + ' problem(s)'}")
    for p in problems[:30]:
        print("  -", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
