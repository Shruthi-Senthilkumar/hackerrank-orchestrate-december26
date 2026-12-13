"""Serialises verified plans to output.csv rows (UTF-8, LF, compact JSON, exact header)."""
import csv
import json
import os

from . import config

JSON_COLUMNS = ("allocations_json", "decision_metrics_json", "creative_recommendations_json",
                "comparisons_json", "evidence_refs_json")


def header():
    """The exact header line of the submission template dataset/output.csv."""
    with open(config.DATASET / "output.csv", encoding="utf-8", newline="") as f:
        return next(csv.reader(f))


class UnsafeCellError(ValueError):
    """A text cell would be read as a formula by a spreadsheet (starts with = + - @ or a control character)."""


FORMULA_START = ("=", "+", "-", "@", chr(9), chr(13))


def is_formula_like(text):
    t = str(text).lstrip(" ")
    return bool(t) and t.startswith(FORMULA_START)


def compact(value):
    """Compact single-line JSON; characters that line-based readers treat as line breaks are escaped."""
    text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    for code in (0x2028, 0x2029, 0x85):
        text = text.replace(chr(code), chr(92) + "u%04x" % code)
    return text


def _with_null_keys(col, items):
    """The field guide uses "comparison_id": null for a proposed test and "ad_variant_id": null for a new idea;
    put those keys back (in the reference's position) when an earlier step dropped the nulls."""
    out = []
    for it in items:
        if not isinstance(it, dict):
            out.append(it)
        elif col == "comparisons_json" and it.get("status") == "proposed" and "comparison_id" not in it:
            out.append({k: v for k, v in [("status", it["status"]), ("comparison_id", None)]} |
                       {k: v for k, v in it.items() if k != "status"})
        elif col == "creative_recommendations_json" and "ad_variant_id" not in it:
            out.append({"ad_variant_id": None} | it)
        else:
            out.append(it)
    return out


def format_row(row, columns):
    """Row dict -> list of cell strings in header order (JSON cells are single-line arrays)."""
    out = []
    for col in columns:
        v = row[col]
        if col in JSON_COLUMNS:
            if not isinstance(v, list):
                raise ValueError(f"{col} must be a JSON array")
            v = compact(_with_null_keys(col, v))
        elif col == "unallocated_budget_usd":
            v = int(v) if float(v) == int(v) else round(float(v), 2)
        elif isinstance(v, str) and is_formula_like(v):
            raise UnsafeCellError(f"{col} of {row.get('case_id')} starts with a formula character")
        out.append(v)
    return out


def write_csv(path, rows):
    """Write rows (dicts) with the template header; csv quoting, LF line endings, UTF-8."""
    cols = header()
    path = os.fspath(path)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(cols)
            for row in rows:
                w.writerow(format_row(row, cols))
        os.replace(tmp, path)            # the previous complete file stays until the new one is complete
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
