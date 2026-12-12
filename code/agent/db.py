"""Read-only, parameterised SQLite access with cached connections."""
import sqlite3

from . import config

NAMES = ("ab_tests", "ad_limits", "ads", "case_scopes", "delivery_report",
         "outcome_reports", "secondary_reports", "video_segment_metrics")
_CONNS = {}


def _dict_factory(cursor, row):
    return {d[0]: v for d, v in zip(cursor.description, row)}


def connect(name):
    """Return a cached read-only connection to dataset/<name>.sqlite."""
    if name not in NAMES:
        raise ValueError(f"unknown database: {name}")
    if name not in _CONNS:
        path = (config.DATASET / f"{name}.sqlite").resolve()
        con = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, check_same_thread=False)
        con.row_factory = _dict_factory
        con.execute("pragma query_only=on")
        _CONNS[name] = con
    return _CONNS[name]


def query(name, sql, params=()):
    """Run a parameterised statement and return a list of dict rows."""
    return connect(name).execute(sql, tuple(params)).fetchall()


def marks(values):
    """Placeholder string for an IN clause over values (parameters stay separate)."""
    return ",".join("?" for _ in values)


def close_all():
    for con in _CONNS.values():
        con.close()
    _CONNS.clear()
