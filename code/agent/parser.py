"""Question parser: one small LLM call extracts structured terms; a deterministic guard drops invented values."""
import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from . import llm

QUESTION_TYPES = ("allocation", "claim_check", "test_followup", "creative_edit", "benchmark_check", "net_value",
                  "ab_test_design", "video_segment", "capacity_check", "other")
ASKS = ("allocation", "creative_edit", "new_creative_brief", "ab_test_proposal", "completed_test_analysis",
        "benchmark_check", "diagnosis")

TypeName = Literal["allocation", "claim_check", "test_followup", "creative_edit", "benchmark_check", "net_value",
                   "ab_test_design", "video_segment", "capacity_check", "other"]
AskName = Literal["allocation", "creative_edit", "new_creative_brief", "ab_test_proposal",
                  "completed_test_analysis", "benchmark_check", "diagnosis"]


class UnitValue(BaseModel):
    ad_id: str
    usd_per_unit: float


class Fee(BaseModel):
    label: str = ""
    usd: float


class ParsedQuestion(BaseModel):
    question_type: TypeName = "other"
    asks_for: List[AskName] = Field(default_factory=list)
    per_ad_unit_values: List[UnitValue] = Field(default_factory=list)
    min_confirmed_outcomes: Optional[float] = None
    per_arm_test_cost_usd: Optional[float] = None
    one_time_fees: List[Fee] = Field(default_factory=list)
    number_of_arms: Optional[int] = None
    result_needed_by: Optional[str] = None
    markets_named: List[str] = Field(default_factory=list)
    ads_named: List[str] = Field(default_factory=list)
    constraints: List[str] = Field(default_factory=list)


PARSER_SYSTEM = (
    "Extract structured terms from one client marketing request. Fill a field only when the text states it, "
    "else null or []. Never compute or guess numbers. Judge question_type and asks_for from what is ASKED "
    "(usually the last sentences):\n"
    "question_type: allocation (where/how much to commit), claim_check (what can be claimed/repeated), "
    "test_followup (commit now and decide the test), creative_edit (keep or change an element), benchmark_check "
    "(peer result usable?), net_value (rank products by signed contribution), ab_test_design (design an "
    "experiment/controlled test), video_segment (timestamps, playbacks, segment), capacity_check (room under "
    "caps/ceilings), other.\n"
    "asks_for (any): allocation; creative_edit (edit/rewrite/change an element); new_creative_brief (make a new "
    "creative); ab_test_proposal (experiment, controlled test, follow-up test, what to test); "
    "completed_test_analysis (finished test, observed difference); benchmark_check; diagnosis (why a result happened).\n"
    "Also: per_ad_unit_values (USD per unit per ad id), min_confirmed_outcomes, per_arm_test_cost_usd, "
    "one_time_fees, number_of_arms, result_needed_by (YYYY-MM-DD), markets_named, ads_named, constraints (max 5 short)."
)


def _numbers(text):
    """All numeric tokens in the text as floats ('$1,250.50' -> 1250.5)."""
    out = set()
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", text):
        try:
            out.add(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def guard(parsed, question, req):
    """Drop every parsed value that is not in the question text or derivable from the request columns.

    Returns (clean ParsedQuestion, list of drop notes).
    """
    nums = _numbers(question)
    derived = {v for v in (req.get("budget_usd"), req.get("outcome_value_usd"), req.get("incentive_cost_usd"),
                           req.get("secondary_limit_pct")) if v is not None}
    ok_num = nums | derived
    drops = []
    p = parsed.model_copy(deep=True)

    def num_ok(v, label):
        if v is None:
            return None
        if float(v) in ok_num:
            return v
        drops.append(f"{label}={v} not in question text")
        return None

    p.min_confirmed_outcomes = num_ok(p.min_confirmed_outcomes, "min_confirmed_outcomes")
    p.per_arm_test_cost_usd = num_ok(p.per_arm_test_cost_usd, "per_arm_test_cost_usd")
    if p.number_of_arms is not None and p.number_of_arms not in (2, 3) and float(p.number_of_arms) not in nums:
        drops.append(f"number_of_arms={p.number_of_arms} not in question text")
        p.number_of_arms = None
    p.one_time_fees = [f for f in p.one_time_fees if num_ok(f.usd, "one_time_fee") is not None]
    keep = []
    q_lower = question.lower()
    for u in p.per_ad_unit_values:
        if not re.fullmatch(r"ad_\d+", u.ad_id) or u.ad_id.lower() not in q_lower:
            drops.append(f"unit value ad {u.ad_id} not in question text")
        elif num_ok(u.usd_per_unit, f"unit_value[{u.ad_id}]") is not None:
            keep.append(u)
    p.per_ad_unit_values = keep
    if p.result_needed_by and p.result_needed_by not in question and p.result_needed_by != req.get("decision_deadline"):
        drops.append(f"result_needed_by={p.result_needed_by} not in question or request")
        p.result_needed_by = None
    for field, label in (("ads_named", "ad"), ("markets_named", "market")):
        vals = getattr(p, field)
        good = [v for v in vals if v.lower() in q_lower]
        drops += [f"{label} '{v}' not in question text" for v in vals if v.lower() not in q_lower]
        setattr(p, field, good)
    p.constraints = p.constraints[:5]
    return p, drops


def parse_question(req, case_id=None, meta=None):
    """Run the parser call and the deterministic guard; returns (ParsedQuestion, drop notes)."""
    user = (f"Request fields: objective={req['objective']}, secondary_metric={req['secondary_metric']} "
            f"{req['secondary_operator']} {req['secondary_limit_pct']}%, budget_usd={req['budget_usd']}, "
            f"as_of={req['as_of']}, decision_deadline={req['decision_deadline']}.\n"
            + llm.data_block("question", req["question"]))
    parsed = llm.complete_json("parse_question", [{"role": "system", "content": PARSER_SYSTEM},
                                                  {"role": "user", "content": user}],
                               ParsedQuestion, case_id=case_id, max_tokens=600, meta=meta)
    return guard(parsed, req["question"], req)
