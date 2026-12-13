"""Read-only, parameterised SQLite access with cached connections."""
import sqlite3
import threading

from . import config

NAMES = ("ab_tests", "ad_limits", "ads", "case_scopes", "delivery_report",
         "outcome_reports", "secondary_reports", "video_segment_metrics")
_LOCAL = threading.local()   # one read-only connection per thread and database


def _dict_factory(cursor, row):
    return {d[0]: v for d, v in zip(cursor.description, row)}


def connect(name):
    """Return this thread's cached read-only connection to dataset/<name>.sqlite."""
    if name not in NAMES:
        raise ValueError(f"unknown database: {name}")
    conns = _LOCAL.__dict__.setdefault("conns", {})
    if name not in conns:
        path = (config.DATASET / f"{name}.sqlite").resolve()
        con = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
        con.row_factory = _dict_factory
        con.execute("pragma query_only=on")
        conns[name] = con
    return conns[name]


def query(name, sql, params=()):
    """Run a parameterised statement and return a list of dict rows."""
    return connect(name).execute(sql, tuple(params)).fetchall()


def marks(values):
    """Placeholder string for an IN clause over values (parameters stay separate)."""
    return ",".join("?" for _ in values)


