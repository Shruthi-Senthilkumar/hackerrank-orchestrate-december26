import sqlite3

import pytest

from agent import db, evidence, metrics, tools


def test_read_only_connections():
    for name in db.NAMES:
        with pytest.raises(sqlite3.OperationalError):
            db.connect(name).execute("create table should_fail (a integer)")
    with pytest.raises(sqlite3.OperationalError):
        db.connect("ads").execute("delete from ads")


def test_unknown_database_rejected():
    with pytest.raises(ValueError):
        db.connect("../secrets")


def test_as_of_excludes_later_records():
    row = db.query("delivery_report", "select * from delivery_report order by delivery_date limit 1")[0]
    assert tools.get_deliveries([row["scope_id"]], "1999-01-01") == []
    assert any(d["delivery_id"] == row["delivery_id"] for d in tools.get_deliveries([row["scope_id"]], row["delivery_date"]))
    rep = db.query("outcome_reports", "select * from outcome_reports order by reported_on limit 1")[0]
    assert tools.get_outcomes([rep["delivery_id"]], rep["event"], "1999-01-01") == {}
    assert rep["delivery_id"] in tools.get_outcomes([rep["delivery_id"]], rep["event"], rep["reported_on"])


def test_pending_outcome_is_null_not_zero():
    # a NULL count is pending as of its own report date, and a later snapshot replaces it only after that
    rep = db.query("outcome_reports", "select * from outcome_reports where count is null limit 1")[0]
    got = tools.get_outcomes([rep["delivery_id"]], rep["event"], rep["reported_on"])[rep["delivery_id"]]
    assert got["count"] is None and got["status"] == "pending"
    sec = db.query("secondary_reports", "select * from secondary_reports where numerator is null limit 1")[0]
    got = tools.get_secondary([sec["delivery_id"]], sec["metric"], sec["reported_on"])[sec["delivery_id"]]
    assert got["numerator"] is None and got["status"] == "pending"


def test_latest_snapshot_wins_but_respects_as_of():
    row = db.query("outcome_reports", "select o.delivery_id, o.event from outcome_reports o join outcome_reports p "
                   "on p.delivery_id=o.delivery_id and p.event=o.event and p.reported_on>o.reported_on limit 1")[0]
    rows = db.query("outcome_reports", "select * from outcome_reports where delivery_id=? and event=? "
                    "order by reported_on", (row["delivery_id"], row["event"]))
    early = tools.get_outcomes([row["delivery_id"]], row["event"], rows[0]["reported_on"])[row["delivery_id"]]
    late = tools.get_outcomes([row["delivery_id"]], row["event"], "9999-12-31")[row["delivery_id"]]
    assert early["source_id"] == rows[0]["report_id"]
    assert late["source_id"] == rows[-1]["report_id"]


def test_ad_limits_ignore_future_effective_dates():
    lim = db.query("ad_limits", "select * from ad_limits order by effective_on desc limit 1")[0]
    before = tools.get_ad_limits(lim["scope_id"], lim["ad_id"], "1999-01-01")
    assert before["current"] is None


def test_media_path_traversal_rejected():
    for bad in ("media/../../AGENTS.md", "../dataset/ads.sqlite", "/etc/passwd", "media/../ads.sqlite"):
        with pytest.raises(ValueError):
            tools.resolve_media(bad)


def test_all_catalog_media_resolves_inside_media():
    for r in db.query("ads", "select ad_id from ads"):
        ad = tools.get_ad(r["ad_id"])
        assert ad["media_file"] is None or "media" in ad["media_file"]


def test_metrics_edge_cases():
    assert metrics.cost_per_outcome(10, 0) is None
    assert metrics.rate_pct(1, 0) is None
    assert metrics.rate_pct(1, 14) == 7.14
    assert metrics.meets_limit(None, "<=", 10) is None
    assert metrics.meets_limit(10, "<=", 10) is True
    assert metrics.meets_limit(5, ">=", 6) is False
    lo, hi = metrics.wilson(1, 14)
    assert lo < 7.14 < hi
    assert metrics.pool([{"value": 1, "status": "confirmed"}, {"value": None, "status": "pending"}])["value"] is None


def test_evidence_pack_is_compact_and_serialisable():
    pack = evidence.build_evidence_pack("case_36")
    assert evidence.pack_tokens(pack) < 4000
    assert pack["request"]["as_of"]
