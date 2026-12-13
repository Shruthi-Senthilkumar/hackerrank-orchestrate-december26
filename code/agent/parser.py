"""Question parser: one small LLM call extracts structured terms; deterministic checks drop invented values."""
import datetime
import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from . import config, db, llm, tools

QUESTION_TYPES = ("allocation", "claim_check", "test_followup", "creative_edit", "benchmark_check", "net_value",
                  "ab_test_design", "video_segment", "capacity_check", "other")
ASKS = ("allocation", "creative_edit", "new_creative_brief", "ab_test_proposal", "completed_test_analysis",
        "benchmark_check", "diagnosis")

TypeName = Literal["allocation", "claim_check", "test_followup", "creative_edit", "benchmark_check", "net_value",
                   "ab_test_design", "video_segment", "capacity_check", "other"]
AskName = Literal["allocation", "creative_edit", "new_creative_brief", "ab_test_proposal",
                  "completed_test_analysis", "benchmark_check", "diagnosis"]

TYPE_DOC = ("allocation: where/how much to commit; claim_check: what can be claimed or repeated; test_followup: "
            "commit now and decide the test; creative_edit: keep or change an element; benchmark_check: is a peer "
            "result usable; net_value: rank products by signed contribution; ab_test_design: design an experiment; "
            "video_segment: timestamps/playbacks/segments; capacity_check: room under caps or ceilings; other.")
ASK_DOC = ("allocation: commit budget; creative_edit: edit/rewrite/change an element; new_creative_brief: make a new "
           "creative; ab_test_proposal: experiment, controlled or follow-up test; completed_test_analysis: finished "
           "test, observed difference; benchmark_check: peer comparison; diagnosis: why a result happened.")


class UnitValue(BaseModel):
    ad_id: str
    usd_per_unit: float


class Fee(BaseModel):
    label: str = ""
    usd: float


class ParsedQuestion(BaseModel):
    question_type: TypeName = Field("other", description="one type; definitions are in the instructions")
    asks_for: List[AskName] = Field(default_factory=list, description="every ask in the request; definitions are in the instructions")
    per_ad_unit_values: List[UnitValue] = Field(default_factory=list)
    min_confirmed_outcomes: Optional[float] = Field(None)
    per_arm_test_cost_usd: Optional[float] = Field(None)
    one_time_fees: List[Fee] = Field(default_factory=list)
    number_of_arms: Optional[int] = None
    test_start_date: Optional[str] = Field(None)
    required_per_arm: Optional[float] = Field(None)
    available_per_arm: Optional[float] = Field(None)
    daily_capacity_per_arm: Optional[float] = Field(None)
    review_days: Optional[float] = Field(None)
    result_needed_by: Optional[str] = Field(None)
    markets_named: List[str] = Field(default_factory=list)
    ads_named: List[str] = Field(default_factory=list)
    constraints: List[str] = Field(default_factory=list)


PARSER_SYSTEM = (
    "Extract structured terms from one client marketing request. Fill a field only when the REQUEST or QUOTE text "
    "states it, else null or []. Never compute or guess numbers. Judge question_type and asks_for from what is "
    "ASKED (usually the last sentences). Dates are ISO (YYYY-MM-DD); take the year from as_of. "
    "When several QUOTE texts appear, use the signed/current one, not a provisional or superseded one.\n"
    "question_type: " + TYPE_DOC + "\nasks_for (any): " + ASK_DOC + "\n"
    "Examples (rules, not answers):\n"
    "- 'Divide the budget using the completed comparison... then propose a single opening-shot test' -> "
    "asks_for allocation, completed_test_analysis, ab_test_proposal, creative_edit.\n"
    "- 'Where would the next spend be backed by the most efficient qualified delivery?' -> asks_for allocation only.\n"
    "- 'Use the signed quote to price the test and decide whether both arms can report by January 31' -> "
    "ab_test_proposal; result_needed_by = that date; test terms (media per arm, setup, start date, people per arm, "
    "per-day capacity, review days) come from the QUOTE text."
)

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
          "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100}
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]


def _numbers(text):
    """All numeric tokens in the text as floats: digits ('$1,250.50' -> 1250.5) and number words ('two' -> 2)."""
    out = set()
    for m in re.finditer(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", text):
        try:
            out.add(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    for w, v in _WORDS.items():
        if re.search(rf"\b{w}\b", text, re.I):
            out.add(float(v))
    return out


def _date_ok(iso, corpus, as_of):
    """ISO date, on/after as_of, and visible in the text (ISO string or month + day).

    Returns (ok, reason, normalised ISO date). A month-day mention without a year that falls before as_of in the
    model's year ("January 31" with as_of in December) means the next year, so the date is moved forward.
    """
    try:
        d = datetime.date.fromisoformat(iso)
    except (TypeError, ValueError):
        return False, "is not an ISO date", iso
    if iso in corpus:                                   # written out in full: take it as it is
        return (True, "", iso) if (not as_of or iso >= as_of) else (False, "is before as_of", iso)
    month, day = _MONTHS[d.month - 1], d.day
    low = corpus.lower()
    pats = (rf"\b{month}\s+0?{day}\b", rf"\b{month[:3]}\.?\s+0?{day}\b", rf"\b0?{day}\s+{month}\b",
            rf"\b0?{day}\s+{month[:3]}\b")
    if not any(re.search(p, low) for p in pats):
        return False, "is not in the text", iso
    if as_of and iso < as_of:
        try:
            nxt = d.replace(year=d.year + 1).isoformat()
        except ValueError:                              # 29 February
            return False, "is before as_of", iso
        horizon = (datetime.date.fromisoformat(nxt) - datetime.date.fromisoformat(as_of)).days
        if 0 <= horizon <= 120:                         # a test deadline is weeks away, never most of a year
            return True, "", nxt
        return False, "is before as_of", iso
    return True, "", iso


def campaign_ad_ids(campaign_id):
    rows = db.query("ads", "select ad_id from ads where campaign_id=? and ad_source='campaign'", (campaign_id,))
    return {r["ad_id"] for r in rows}


def guard(parsed, question, req, extra_text="", valid_ad_ids=None):
    """Drop every parsed value that is not in the request/quote text or derivable from the request columns,
    plus values that fail consistency checks (unknown ad ids, non-ISO or past dates).

    Returns (clean ParsedQuestion, list of drop notes).
    """
    corpus = question + "\n" + extra_text
    nums = _numbers(corpus)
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
        drops.append(f"{label}={v} not in text")
        return None

    p.min_confirmed_outcomes = num_ok(p.min_confirmed_outcomes, "min_confirmed_outcomes")
    p.per_arm_test_cost_usd = num_ok(p.per_arm_test_cost_usd, "per_arm_test_cost_usd")
    for f in ("required_per_arm", "available_per_arm", "daily_capacity_per_arm", "review_days"):
        setattr(p, f, num_ok(getattr(p, f), f))
    if p.number_of_arms is not None and p.number_of_arms != 2 and float(p.number_of_arms) not in nums:
        drops.append(f"number_of_arms={p.number_of_arms} not in text")
        p.number_of_arms = None
    p.one_time_fees = [f for f in p.one_time_fees if num_ok(f.usd, "one_time_fee") is not None]
    keep = []
    for u in p.per_ad_unit_values:
        if valid_ad_ids is not None and u.ad_id not in valid_ad_ids:
            drops.append(f"unit value ad {u.ad_id} is not a campaign ad")
        elif u.ad_id.lower() not in corpus.lower():
            drops.append(f"unit value ad {u.ad_id} not in text")
        elif num_ok(u.usd_per_unit, f"unit_value[{u.ad_id}]") is not None:
            keep.append(u)
    p.per_ad_unit_values = keep
    for field in ("test_start_date", "result_needed_by"):
        v = getattr(p, field)
        if v:
            ok, why, fixed = _date_ok(v, corpus, req.get("as_of"))
            if not ok:
                drops.append(f"{field}={v} {why}")
                setattr(p, field, None)
            elif fixed != v:
                setattr(p, field, fixed)
    low = corpus.lower()
    for field, label in (("ads_named", "ad"), ("markets_named", "market")):
        vals = getattr(p, field)
        good = [v for v in vals if v.lower() in low and (field != "ads_named" or valid_ad_ids is None or v in valid_ad_ids)]
        drops += [f"{label} '{v}' not valid" for v in vals if v not in good]
        setattr(p, field, good)
    p.constraints = p.constraints[:5]
    return p, drops


def _quote_block(texts):
    return chr(10).join(f"[{t['limit_id']} effective {t['effective_on']}, ad {t['ad_id']}, scope {t['scope_id']}] "
                        f"{t['text'][:config.QUOTE_TEXT_CHARS]}" for t in texts)


_CLEARANCE_START = re.compile(r"clearance[^.]*?\bbegins (?:on )?(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
_SLOT = re.compile(r"\b([A-Z][a-z]+) costs \$([0-9]+(?:\.[0-9]+)?) total,([^.]*)\.")


def _slot_terms(text):
    """[(name, total_usd, needs_per_arm, delivers_per_day, available_per_arm)] from 'X costs $N total, needs ...' sentences."""
    out = []
    for m in _SLOT.finditer(text):
        body = m.group(3)
        need = re.search(r"needs (\d+)", body)
        rate = re.search(r"deliver(?:s)? (\d+) per arm per day", body)
        avail = re.search(r"has (\d+) (?:available|approved)", body)
        if need and rate and avail:
            out.append((m.group(1), float(m.group(2)), int(need.group(1)), int(rate.group(1)), int(avail.group(1))))
    return out


def fill_test_terms_from_notes(parsed, texts):
    """Fill test terms the parser left empty from signed notes (code, deterministic; never overrides a parsed value).

    - test_start_date from "... clearance ... begins YYYY-MM-DD" (the test cannot start before the clearance)
    - a choice between quote slots ("Standard costs $28 total, needs 24 ... per arm, ... delivers 12 per arm per day,
      ... has 30 available ..."): the largest slot that fits its availability and settles by result_needed_by, else
      the largest slot (so fits_deadline is computed and reported as false)."""
    notes = [t.get("text", "") for t in (texts or [])]
    updates = {}
    if parsed.test_start_date is None and parsed.result_needed_by:
        for n in notes:
            m = _CLEARANCE_START.search(n)
            if m:
                updates["test_start_date"] = m.group(1)
                break
    start = updates.get("test_start_date", parsed.test_start_date)
    if parsed.required_per_arm is None and parsed.result_needed_by and start and parsed.review_days is not None:
        slots = [s for n in notes for s in _slot_terms(n)]
        if len(slots) >= 2:
            begin = datetime.date.fromisoformat(start)
            deadline = datetime.date.fromisoformat(parsed.result_needed_by)

            def ready(s):
                return begin + datetime.timedelta(days=-(-s[2] // s[3]) + int(-(-parsed.review_days // 1)))
            ok = [s for s in slots if s[4] >= s[2] and ready(s) <= deadline]
            pick = max(ok or slots, key=lambda s: s[2])
            arms = parsed.number_of_arms or 2
            updates.update(required_per_arm=float(pick[2]), daily_capacity_per_arm=float(pick[3]),
                           available_per_arm=float(pick[4]))
            if parsed.per_arm_test_cost_usd is None:
                updates["per_arm_test_cost_usd"] = round(pick[1] / arms, 2)
            if parsed.number_of_arms is None:
                updates["number_of_arms"] = arms
    return parsed.model_copy(update=updates) if updates else parsed


def parse_question(req, case_id=None, meta=None, quote_texts=None):
    """Parser call + deterministic guard; one re-ask when the guard drops values, then drop for good.

    Returns (ParsedQuestion, drop notes).
    """
    texts = tools.get_test_term_texts(req["case_id"], req["as_of"]) if quote_texts is None else quote_texts
    user = (f"Request fields: objective={req['objective']}, success_event={req['success_event']}, "
            f"secondary_metric={req['secondary_metric']} {req['secondary_operator']} {req['secondary_limit_pct']}%, "
            f"budget_usd={req['budget_usd']}, as_of={req['as_of']}.\n"
            + llm.data_block("REQUEST", req["question"])
            + (("\n" + llm.data_block("QUOTE texts (signed test terms)", _quote_block(texts))) if texts else ""))
    msgs = [{"role": "system", "content": PARSER_SYSTEM}, {"role": "user", "content": user}]
    extra = chr(10).join(t["text"] for t in texts)
    valid = campaign_ad_ids(req["campaign_id"])
    parsed = llm.complete_json("parse_question", msgs, ParsedQuestion, case_id=case_id, max_tokens=700, meta=meta)
    clean, drops = guard(parsed, req["question"], req, extra, valid)
    hard = [d for d in drops if not d.startswith(("ad '", "market '"))]   # name drops are harmless: no re-ask
    reasons = hard + ([] if clean.asks_for else ["asks_for is empty: list every ask the request makes"])
    if reasons:
        again = msgs + [{"role": "assistant", "content": parsed.model_dump_json(exclude_defaults=True)[:config.ECHO_CHARS]},
                        {"role": "user", "content": "Fix before answering: " + "; ".join(reasons[:8])
                         + ". Return corrected JSON; use null for anything the text does not state."}]
        parsed2 = llm.complete_json("parse_question/reask", again, ParsedQuestion, case_id=case_id, max_tokens=700,
                                    meta=meta)
        clean, drops2 = guard(parsed2, req["question"], req, extra, valid)
        drops = drops + ["after re-ask: " + d for d in drops2]
    return fill_test_terms_from_notes(clean, texts), drops
