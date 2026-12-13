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
