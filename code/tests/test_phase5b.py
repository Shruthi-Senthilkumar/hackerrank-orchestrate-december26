"""Phase 5b: the evaluator accepts a null secondary when no report of the requested metric exists, and flags the rest."""
from evaluation import main as evaluator


def _m(value):
    return {"secondary": {"value": value}}


def test_other_metric_only_means_unavailable_is_correct():
    # delivery_963 (ad_54 @ scope_426) only has a different secondary metric in the data
    req = {"secondary_metric": "target_company_share_of_booked_demos", "as_of": "2026-12-31"}
    assert evaluator._uncited_secondary_problems(req, ("ad_54", "scope_426"), _m(None), ["delivery_963"]) == []


def test_value_without_any_report_is_flagged():
    req = {"secondary_metric": "target_company_share_of_booked_demos", "as_of": "2026-12-31"}
    assert evaluator._uncited_secondary_problems(req, ("ad_54", "scope_426"), _m(12.5), ["delivery_963"])


def test_existing_report_that_is_not_cited_is_flagged():
    req = {"secondary_metric": "seven_day_uninstall_rate", "as_of": "2026-12-31"}
    assert evaluator._uncited_secondary_problems(req, ("ad", "scope"), _m(None), ["delivery_01"])
    req["as_of"] = "2026-06-02"          # report is not yet published at this cutoff
    assert evaluator._uncited_secondary_problems(req, ("ad", "scope"), _m(None), ["delivery_01"]) == []


def test_limit_citation_accepts_number_or_limit_word():
    req = {"secondary_metric": "paid_pickup_cancellation_rate", "secondary_limit_pct": "8"}
    assert evaluator._cites_limit("both meet the 8.0% cancellation ceiling", req)
    assert evaluator._cites_limit("its share is above the 88% minimum", {**req, "secondary_limit_pct": "88"})
    assert evaluator._cites_limit("paid pickup cancellation rate is fine", req)
    assert not evaluator._cites_limit("the plan looks good and cheap", req)


def test_video_segments_come_only_from_the_case_scopes():
    # ad_201 also ran in case_71's scope_1094; case_192 must not see that market's segment engagement
    from agent import evidence, tools
    req = tools.get_request("case_192")
    scopes = {s["scope_id"] for s in tools.get_case_scopes("case_192")}
    dels = {d["delivery_id"]: d["scope_id"] for d in tools.get_deliveries(sorted(scopes), req["as_of"])}
    c = tools.get_creative("ad_201", req["as_of"], sorted(scopes))
    assert all(s["delivery_id"] in dels for s in c["segments"])
    assert "delivery_1979" not in {s["delivery_id"] for s in c["segments"]}
    pack = evidence.build_evidence_pack("case_192")
    assert "video-segment_558" not in str(pack)


def test_safe_fallback_never_leaves_an_empty_rationale():
    # case_627 (live): the repair turn returned rationale "" and the fallback kept it
    from agent import evidence, planner, tools
    from tests.test_phase4 import ALLOC_ONLY, _good_plan
    req = tools.get_request("case_01")
    pack = evidence.build_evidence_pack("case_01", sections=())
    ctx = planner.build_ctx(req, ALLOC_ONLY, pack, planner.suggest_allocation(req, pack))
    plan = _good_plan()[0].model_copy(update={"rationale": "  "})
    out = planner.safe_fallback(ctx, plan, [], [])
    assert out.rationale.strip() and "budget" in out.rationale.lower()
