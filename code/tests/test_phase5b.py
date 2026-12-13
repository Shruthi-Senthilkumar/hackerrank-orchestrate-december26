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


def _ctx(case_id, asks):
    from agent import evidence, parser, planner, tools
    req = tools.get_request(case_id)
    pack = evidence.build_evidence_pack(case_id, sections=())
    parsed = parser.ParsedQuestion(asks_for=asks, question_type="allocation")
    return planner.build_ctx(req, parsed, pack, planner.suggest_allocation(req, pack))


def test_brief_split_into_scene_copy_cta_items_is_complete():
    # case_176 (live): the brief came as three items whose element names carry scene / copy / CTA
    from agent import verifier
    ctx = _ctx("case_176", ["allocation", "new_creative_brief"])
    split = [{"element": "Scene", "proposed_change": "Open on a familiar group chat as friends make weekend plans."},
             {"element": "Copy", "proposed_change": "“New phone. Same group chat.”"},
             {"element": "CTA", "proposed_change": "Learn More"}]
    one = [{"element": "Opening copy", "proposed_change": "Open on a merchant previewing the link. Lead with “See it "
            "first.” Keep the “Sign Up” CTA."}]
    for recs in (split, one):
        row = {"creative_recommendations_json": recs, "comparisons_json": [], "rationale": "x"}
        assert not [v for v in verifier.check_required(row, ctx) if v.rule == "required.brief_parts"]
    row = {"creative_recommendations_json": [{"element": "Copy", "proposed_change": "New headline only"}],
           "comparisons_json": [], "rationale": "x"}
    assert [v for v in verifier.check_required(row, ctx) if v.rule == "required.brief_parts"]


def test_quote_from_the_cited_source_ad_is_checked_against_that_ad():
    # case_528 (live): the edit to ad_97 quotes ad_174's opening line and cites ad_174 as its source
    from agent import verifier
    ctx = _ctx("case_528", ["creative_edit"])
    rec = {"ad_variant_id": "ad_97", "element": "Caption opening line", "proposed_change": "Use ad_174's opening line.",
           "reference": "ad_174 opening line: “Check the PUMA app for products you can order during the drop.”",
           "reason": "r", "source_id": "ad_174"}
    assert not [v for v in verifier.check_creatives([rec], ctx) if v.rule == "creative.quote_not_found"]
    fake = dict(rec, reference="ad_174 opening line: “This sentence is in no ad at all.”")
    assert [v for v in verifier.check_creatives([fake], ctx) if v.rule == "creative.quote_not_found"]


def test_fresh_bypasses_the_cache_only_for_the_named_cases(monkeypatch):
    from agent import llm
    monkeypatch.setenv("NO_CACHE_CASES", "case_170,case_528")
    assert llm._cache_bypassed("case_170") and llm._cache_bypassed("case_528")
    assert not llm._cache_bypassed("case_171") and not llm._cache_bypassed(None)
    monkeypatch.delenv("NO_CACHE_CASES")
    assert not llm._cache_bypassed("case_170")


def test_full_ad_comparison_with_one_varied_entry_is_not_flagged():
    # case_32 (sample) and 11 scored cases: varied=["Full still creative; cup framing was not isolated"] was flagged as
    # crediting one element, and the fallback then dropped the completed-test analysis
    from agent import verifier
    ctx = _ctx("case_32", ["allocation", "completed_test_analysis"])
    base = {"status": "analyzed", "comparison_id": "ab-test_32", "arms": ["arm_01", "arm_02"],
            "held_fixed": ["audience", "placement", "caption", "spend"], "finding": "arm_01 cost $2, arm_02 $3."}
    for text in ("Full still creative; cup framing was not isolated", "Full ad variants: ad_131 versus ad_184",
                 "Whole ad as delivered"):
        assert not [v for v in verifier.check_comparisons([dict(base, varied=[text])], ctx)
                    if v.rule == "cmp.element_not_isolated"]
    one = [v for v in verifier.check_comparisons([dict(base, varied=["single-cup framing"])], ctx)
           if v.rule == "cmp.element_not_isolated"]
    assert one, "crediting one element of a test that changed two must still be flagged"


def test_planner_prompt_proposes_tests_only_when_asked():
    # phase 10: in the 37 worked plans a proposed test appears exactly when the request asks for one
    # (ab_test_proposal); the old "or when more evidence would change the decision" clause added 20 unrequested tests
    from agent import planner
    assert "more evidence would change the decision" not in planner.SYSTEM
    assert "ONLY when the request asks for a test" in planner.SYSTEM
    assert "never add an unrequested one" in planner.SYSTEM
    assert "creative edit always comes with a proposed test" not in planner.SYSTEM
