"""Phase 14: signed contribution terms (net value projection), null keys in the writer, strict operators."""
import csv
import json

from agent import config, evidence, metrics, planner, tools, writer


def test_contribution_terms_from_case_59_notes_keyed_by_scope_and_ad():
    req = tools.get_request("case_59")
    terms = tools.get_contribution_terms("case_59", req["as_of"])
    assert terms[("scope_340", "ad_101")] == {"usd": 9.2, "source_id": "ad-limit_737"}
    assert terms[("scope_340", "ad_102")] == {"usd": 6.3, "source_id": "ad-limit_739"}
    # ad-limit_738 (a $11.45 revision, effective after as_of and "not approved") never counts
    assert all(v["source_id"] != "ad-limit_738" for v in terms.values())
    texts = tools.get_test_term_texts("case_59", req["as_of"])
    assert {"ad-limit_737", "ad-limit_739"} <= {t["limit_id"] for t in texts}


def test_term_filter_is_not_loosened_beyond_contribution_notes():
    # a note without arm / quote / contribution wording still does not reach the parser
    req = tools.get_request("case_82")
    assert not [t for t in tools.get_test_term_texts("case_82", req["as_of"]) if "clearance" in t["text"].lower()
                and "contribution" not in t["text"].lower()]


def test_projected_net_value_follows_the_request_formula():
    n, v = metrics.projected_net_value(135, 280, 1800.0, 9.2, 0.55)
    assert n == 21 and v == round(21 * (9.2 - 0.55) - 135, 2)
    assert metrics.projected_net_value(135, 0, 100, 9.2) == (None, None)


def test_case_59_funds_the_better_projected_booking_and_case_470_holds():
    for cid, want in (("case_59", [("ad_101", "scope_340", 135)]), ("case_470", [])):
        req = tools.get_request(cid)
        pack = evidence.build_evidence_pack(cid, sections=())
        rows = [r for r in pack["metrics"] if r.get("projection")]
        assert rows and all(r["primary"]["status"] == "projected" for r in rows)
        sug = [(a.ad_variant_id, a.scope_id, a.allocation_usd) for a in planner.suggest_allocation(req, pack)]
        assert sug == want


def test_strict_operators():
    assert metrics.meets_limit(5, "<", 5) is False and metrics.meets_limit(4.99, "<", 5) is True
    assert metrics.meets_limit(5, ">", 5) is False and metrics.meets_limit(5.01, ">", 5) is True


def test_writer_puts_back_null_ids_like_the_reference():
    with open(config.DATASET / "sample_output.csv", encoding="utf-8", newline="") as f:
        ref = [c for r in csv.DictReader(f) for c in json.loads(r["comparisons_json"]) if c["status"] == "proposed"]
    ref_keys = list(ref[0])
    comp = {"status": "proposed", "arms": ["a", "b"], "varied": ["x"], "held_fixed": ["y"], "decision_rule": "z"}
    brief = {"element": "Scene", "proposed_change": "Open on the product."}
    row = {"case_id": "c", "allocations_json": [], "unallocated_budget_usd": 0, "decision_metrics_json": [],
           "creative_recommendations_json": [brief], "comparisons_json": [comp], "evidence_refs_json": [],
           "rationale": "ok"}
    cells = dict(zip(writer.header(), writer.format_row(row, writer.header())))
    out = json.loads(cells["comparisons_json"])[0]
    assert "comparison_id" in out and out["comparison_id"] is None
    assert list(out)[:2] == ref_keys[:2] == ["status", "comparison_id"]
    cr = json.loads(cells["creative_recommendations_json"])[0]
    assert list(cr)[0] == "ad_variant_id" and cr["ad_variant_id"] is None
    # analyzed comparisons and items that already carry the keys are unchanged
    done = {"status": "analyzed", "comparison_id": "ab-test_01", "arms": [], "varied": [], "held_fixed": []}
    row["comparisons_json"] = [done]
    cells = dict(zip(writer.header(), writer.format_row(row, writer.header())))
    assert json.loads(cells["comparisons_json"]) == [done]


def test_change_facts_for_a_projected_booking_use_the_reservation_price():
    # case_145 (live): the rationale quoted 343 / historical spend instead of 343 / 125 reserved dollars
    req = tools.get_request("case_145")
    pack = evidence.build_evidence_pack("case_145", sections=())
    facts = planner.flip_thresholds(req, pack, planner.suggest_allocation(req, pack))
    shift = [f for f in facts if f["kind"] == "primary_shift"][0]
    assert shift["current"] == round(343.0 / 125, 3) and shift["threshold"] == round(259.0 / 125, 3)
