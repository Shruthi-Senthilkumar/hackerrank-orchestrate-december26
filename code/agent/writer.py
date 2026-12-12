"""Serialises verified plans to output.csv rows (UTF-8, LF, compact JSON, exact header)."""
import csv
import json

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
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def format_row(row, columns):
    """Row dict -> list of cell strings in header order (JSON cells are single-line arrays)."""
    out = []
    for col in columns:
        v = row[col]
        if col in JSON_COLUMNS:
            if not isinstance(v, list):
                raise ValueError(f"{col} must be a JSON array")
            v = compact(v)
        elif col == "unallocated_budget_usd":
            v = int(v) if float(v) == int(v) else round(float(v), 2)
        elif isinstance(v, str) and is_formula_like(v):
            raise UnsafeCellError(f"{col} of {row.get('case_id')} starts with a formula character")
        out.append(v)
    return out


def write_csv(path, rows):
    """Write rows (dicts) with the template header; csv quoting, LF line endings, UTF-8."""
    cols = header()
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for row in rows:
            w.writerow(format_row(row, cols))
