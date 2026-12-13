"""Evaluator: one PASS/WARN/FAIL verdict per case from the output CSV, the agent trace and the dataset.

Checks follow the challenge's three questions: Evidence (right records, available at the cutoff), Reasoning
(numbers recomputed from the cited records, creative claims, proposed tests) and Decision (eligibility, caps,
budget, secondary limit). An optional judge call scores whether the claims follow from the evidence.
Usage: python code/evaluation/main.py --output output.csv [--input requests.csv] [--traces DIR] [--judge]
"""
import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import BaseModel  # noqa: E402

from agent import config, db, evidence, llm, metrics, parser, planner, tools, verifier  # noqa: E402

JSON_COLS = ("allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json",
             "evidence_refs_json")
GROUPS = ("evidence", "reasoning", "decision")


class Step:
    def __init__(self, group, name, status, detail=""):
        self.group, self.name, self.status, self.detail = group, name, status, detail   # status: ok | warn | fail

    def __repr__(self):
        return f"{self.name}:{self.status}"


class JudgeScore(BaseModel):
    score: int = 3
    reason: str = ""


def load_rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for c in JSON_COLS:
            r[c] = json.loads(r[c])
    return rows


def load_trace(traces_dir, case_id):
    p = Path(traces_dir) / f"{case_id}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def build_context(req, trace):
    """Rebuild the evidence the agent saw (from the dataset, not from the trace) plus the parsed terms."""
    parsed = parser.ParsedQuestion(**(trace or {}).get("parsed", {}))
    unit_values = {u.ad_id: u.usd_per_unit for u in parsed.per_ad_unit_values}
    sections = tuple((trace or {}).get("pack_sections", ()))
    pack = evidence.build_evidence_pack(req["case_id"], unit_values=unit_values or None, sections=sections)
    return planner.build_ctx(req, parsed, pack, planner.suggest_allocation(req, pack)), parsed


def _cited(row, prefix):
    return [e["source_id"] for e in row["evidence_refs_json"] if str(e["source_id"]).startswith(prefix)]


def _uncited_secondary_problems(req, key, m, delivery_ids):
    """No secondary report is cited for this pair. That is correct only when none exists for the requested metric at the
    cutoff and the plan reports the secondary as unavailable (null)."""
    marks = ",".join("?" * len(delivery_ids))
    found = db.query("secondary_reports", f"select report_id from secondary_reports where metric=? and reported_on<=? "
                     f"and delivery_id in ({marks})", (req["secondary_metric"], req["as_of"], *delivery_ids))
    if found:
        return [f"{key[0]}@{key[1]}: secondary report(s) exist at the cutoff but none is cited"]
    if m["secondary"]["value"] is not None:
        return [f"{key[0]}@{key[1]}: secondary {m['secondary']['value']} has no report behind it"]
    return []


def recompute_from_citations(req, row, parsed, ctx):
    """Independent recomputation of qualifying outcomes, primary and secondary values for every cited or funded row from
    the outcome and secondary reports the plan cites. Returns a list of problem strings."""
    problems = []
    metric_rows = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in row["decision_metrics_json"]}
    deliveries, out_by_pair, sec_by_pair = {}, {}, {}
    for rid in _cited(row, "outcome-report_"):
        rep = db.query("outcome_reports", "select * from outcome_reports where report_id=?", (rid,))
        if not rep or rep[0]["event"] != req["success_event"]:
            continue
        d = db.query("delivery_report", "select * from delivery_report where delivery_id=?", (rep[0]["delivery_id"],))[0]
        deliveries[d["delivery_id"]] = d
        out_by_pair.setdefault((d["ad_id"], d["scope_id"]), {})[d["delivery_id"]] = rep[0]["count"]
    for rid in _cited(row, "secondary-report_"):
        rep = db.query("secondary_reports", "select * from secondary_reports where report_id=?", (rid,))
        if not rep or rep[0]["metric"] != req["secondary_metric"]:
            continue
        d = db.query("delivery_report", "select * from delivery_report where delivery_id=?", (rep[0]["delivery_id"],))[0]
        deliveries[d["delivery_id"]] = d
        sec_by_pair.setdefault((d["ad_id"], d["scope_id"]), {})[d["delivery_id"]] = rep[0]
    unit = {u.ad_id: u.usd_per_unit for u in parsed.per_ad_unit_values}
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in row["allocations_json"]}
    for key in sorted(set(out_by_pair) | funded):     # every cited row, plus every funded row
        m = metric_rows.get(key)
        outs = out_by_pair.get(key)
        if m is None or not outs:
            problems.append(f"{key[0]}@{key[1]}: no cited outcome report to recompute from")
            continue
        counts = list(outs.values())
        outcomes = None if any(c is None for c in counts) else sum(counts)
        spend = metrics.r2(sum(deliveries[d]["spend_usd"] or 0 for d in outs))
        if m["qualifying_outcomes"] != outcomes:
            problems.append(f"{key[0]}@{key[1]}: outcomes {m['qualifying_outcomes']} != cited reports {outcomes}")
        if m["spend_usd"] != spend:
            problems.append(f"{key[0]}@{key[1]}: spend {m['spend_usd']} != cited deliveries {spend}")
        if req["objective"] == "cost_per_outcome":
            want = metrics.cost_per_outcome(spend, outcomes)
        elif req["objective"] == "net_value" and m["primary"].get("status") == "projected":
            term = tools.get_contribution_terms(req["case_id"], req["as_of"]).get((key[1], key[0]))
            want = (metrics.projected_net_value(req["budget_usd"], outcomes, spend, term["usd"],
                                                req["incentive_cost_usd"])[1] if term else None)
        elif req["objective"] == "net_value":
            uv = unit.get(key[0], req["outcome_value_usd"])
            want = metrics.net_value(outcomes, uv, spend, req["incentive_cost_usd"]) if uv is not None else m["primary"]["value"]
        else:
            want = outcomes
        if m["primary"]["value"] != want:
            problems.append(f"{key[0]}@{key[1]}: primary {m['primary']['value']} != recomputed {want}")
        secs = sec_by_pair.get(key)
        if secs:
            if any(s["numerator"] is None for s in secs.values()):
                want_s = None
            else:
                want_s = metrics.rate_pct(sum(s["numerator"] for s in secs.values()),
                                          sum(s["denominator"] for s in secs.values()))
            if m["secondary"]["value"] != want_s:
                problems.append(f"{key[0]}@{key[1]}: secondary {m['secondary']['value']} != recomputed {want_s}")
        else:
            problems.extend(_uncited_secondary_problems(req, key, m, list(outs)))
    return problems


def evaluate_case(req, row, trace):
    """All steps for one case. Returns a list of Step."""
    steps = []
    add = lambda g, n, s, d="": steps.append(Step(g, n, s, d))   # noqa: E731
    ctx, parsed = build_context(req, trace)

    if trace and trace.get("path") == "degraded":
        add("decision", "degraded_row", "warn",
            f"model step failed ({trace.get('error_class', 'unknown')}); this is the rule-based plan, not a model plan")
    # ---- Evidence
    try:
        tools.get_brief(req["campaign_id"])
        add("evidence", "brief", "ok")
    except KeyError:
        add("evidence", "brief", "fail", f"no brief for {req['campaign_id']}")
    scopes = {s["scope_id"] for s in tools.get_case_scopes(req["case_id"])}
    seen = set((trace or {}).get("evidence_ids", []))
    if trace is None:
        add("evidence", "scopes_retrieved", "warn", "no agent trace to confirm retrieval")
    elif not scopes <= seen:
        add("evidence", "scopes_retrieved", "fail", f"scopes not retrieved: {sorted(scopes - seen)}")
    else:
        add("evidence", "scopes_retrieved", "ok")
    bad = [v for v in verifier.check_citations(row, ctx)]
    add("evidence", "citations_exist_by_as_of", "fail" if bad else "ok", "; ".join(v.message for v in bad[:3]))

    # ---- Reasoning
    probs = verifier.check_metrics(row["decision_metrics_json"], ctx)
    add("reasoning", "metrics_match_evidence", "fail" if probs else "ok", "; ".join(v.message for v in probs[:2]))
    rec = recompute_from_citations(req, row, parsed, ctx)
    add("reasoning", "metrics_recomputed_from_cited_records", "fail" if rec else "ok", "; ".join(rec[:2]))
    cr = verifier.check_creatives(row["creative_recommendations_json"], ctx)
    add("reasoning", "creative_claims", "fail" if cr else "ok", "; ".join(v.message for v in cr[:2]))
    cm = verifier.check_comparisons(row["comparisons_json"], ctx)
    add("reasoning", "comparisons_valid", "fail" if cm else "ok", "; ".join(v.message for v in cm[:2]))
    req_viol = verifier.check_required(row, ctx)
    hard = [v for v in req_viol if v.rule != "required.rationale"]
    add("reasoning", "requested_content_present", "warn" if hard else "ok", "; ".join(v.message for v in hard[:2]))
    proposed = [c for c in row["comparisons_json"] if c["status"] == "proposed"]
    if proposed and parsed.per_arm_test_cost_usd is not None:
        miss = [c for c in proposed if "fits_budget" not in c]
        add("reasoning", "test_cost_reported", "fail" if miss else "ok", "estimated cost / fits_budget missing" if miss else "")
    if proposed and parsed.result_needed_by:
        from agent import feasibility
        ready, _ = feasibility.result_date(parsed)
        if ready is not None:
            miss = [c for c in proposed if "fits_deadline" not in c]
            add("reasoning", "test_timing_reported", "fail" if miss else "ok", "fits_deadline missing" if miss else "")
        else:
            add("reasoning", "test_timing_reported", "warn", "deadline given but quote terms incomplete")
    if trace and trace.get("template_test_used"):
        add("reasoning", "template_test", "warn", "a generic template test replaced the model's test")

    # ---- Decision
    alloc = verifier.check_allocations(row["allocations_json"], row["unallocated_budget_usd"], ctx)
    limit_fail = [v for v in alloc if v.rule == "alloc.fails_limit"]
    hard_alloc = [v for v in alloc if v.rule != "alloc.fails_limit"]
    add("decision", "eligibility_caps_budget", "fail" if hard_alloc else "ok", "; ".join(v.message for v in hard_alloc[:2]))
    if limit_fail:
        words = {w for w in req["secondary_metric"].replace("_", " ").split() if len(w) > 4}
        explained = any(w in row["rationale"].lower() for w in words) and "limit" in row["rationale"].lower()
        add("decision", "funded_rows_meet_limit", "warn" if explained else "fail", "; ".join(v.message for v in limit_fail[:2]))
    else:
        add("decision", "funded_rows_meet_limit", "ok")
    mine = {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"] for a in row["allocations_json"]}
    sug = {(a.ad_variant_id, a.scope_id): a.allocation_usd for a in ctx.suggestion}
    override = bool(trace) and any("override_accepted" in n for n in trace.get("notes", []))
    add("decision", "follows_objective", "ok" if (mine == sug or override) else "warn",
        "" if (mine == sug or override) else "allocation differs from the best-first plan without an accepted override")
    low = row["rationale"].lower()
    cites = [str(int(req["budget_usd"])) in low or "budget" in low, _cites_limit(low, req)]
    add("decision", "rationale_cites_goal_budget_limit", "ok" if all(cites) else "warn",
        "" if all(cites) else "rationale does not mention the budget and the secondary limit")
    if trace and trace.get("violations_final"):
        add("decision", "no_residual_violations", "warn", "; ".join(v["rule"] for v in trace["violations_final"][:3]))
    return steps


LIMIT_WORDS = ("limit", "ceiling", "cap", "threshold", "minimum", "maximum", "at least", "at most", "at or above",
               "at or below", "no more than", "no less than")


def _cites_limit(low, req):
    """The rationale names the secondary limit: the metric, the limit number, or a limit word."""
    lim = req.get("secondary_limit_pct")
    nums = {str(lim), f"{float(lim):g}", f"{float(lim):.1f}"} if lim not in (None, "") else set()
    return (req["secondary_metric"].replace("_", " ") in low or req["secondary_metric"] in low
            or any(n + "%" in low for n in nums) or any(w in low for w in LIMIT_WORDS))


def judge(req, row, chain="judge"):
    """Optional model score 1-5: do the claims follow from the evidence? (under 1.5K tokens)"""
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in row["allocations_json"]}
    rows = [[m["ad_variant_id"], m["scope"]["scope_id"], m["primary"]["value"], m["secondary"]["value"],
             m["secondary"]["meets_limit"]] for m in row["decision_metrics_json"]
            if (m["ad_variant_id"], m["scope"]["scope_id"]) in funded][:6]
    ivs = {(m["ad_variant_id"], m["scope"]["scope_id"]): m.get("interval") for m in row["decision_metrics_json"]}
    body = json.dumps({"objective": req["objective"], "budget_usd": req["budget_usd"], "as_of": req["as_of"],
                       "decision_deadline": req["decision_deadline"],
                       "secondary": f"{req['secondary_metric']} {req['secondary_operator']} {req['secondary_limit_pct']}",
                       "allocations[ad,scope,usd]": [[a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]]
                                                     for a in row["allocations_json"]],
                       "unallocated_usd": row.get("unallocated_budget_usd"),
                       "funded_rows[ad,scope,primary,secondary,ok,intervals]": [r + [ivs.get((r[0], r[1]))] for r in rows],
                       "creative": row["creative_recommendations_json"][:2],
                       "comparisons": [{k: c.get(k) for k in ("status", "finding", "decision_rule", "estimated_cost_usd",
                                                              "available_for_test_usd", "fits_budget")}
                                       for c in row["comparisons_json"][:3]], "rationale": row["rationale"]})[:7000]
    msgs = [{"role": "system", "content": "Score 1-5 how well the plan's claims follow from the numbers given "
                                          "(5 = every claim supported, 1 = unsupported). Budget, allocations, intervals and the deadline are given; "
                                          "scope caps and raw reports are not, so do not penalise claims only for those. JSON {\"score\",\"reason\"}."},
            {"role": "user", "content": llm.data_block("PLAN", body)}]
    return llm.complete_json("judge", msgs, JudgeScore, case_id=req["case_id"], max_tokens=1000, chain=chain)


WARN_NOTES = {
    "judge only": ("Every deterministic check passed. The judge's reasons usually name a figure it is not shown "
                   "(such as a scope cap) or a conditional rule it reads as unsupported. These are documented "
                   "here and not changed in the plans."),
    "test_timing_reported": ("The request gives a result date, but the parser did not get every quote term needed "
                             "for the result date: test start date, required and daily capacity per arm, review "
                             "days. The pattern is a start date given only as a clearance date in a signed note, or "
                             "a choice between two quote slots. The plan explains the timing in words, but "
                             "`fits_deadline` is not computed."),
    "no_residual_violations, requested_content_present": ("A check the agent's verifier still flags after repair. "
                                                          "Phase 11 tried two rule changes for these and reverted "
                                                          "them; see `accuracy.md`."),
}


def verdict(steps, judge_score=None):
    fails = [s for s in steps if s.status == "fail"]
    warns = [s for s in steps if s.status == "warn"]
    if judge_score is not None and judge_score <= 2:
        warns.append(Step("reasoning", "judge", "warn", f"judge score {judge_score}"))
    if fails:
        return "FAIL", fails
    return ("WARN", warns) if warns else ("PASS", [])


def calibration(rows, sample_path):
    """Field-level agreement with the worked plans for the sample cases present in rows."""
    with open(sample_path, encoding="utf-8", newline="") as f:
        ref = {r["case_id"]: r for r in csv.DictReader(f)}
    for r in ref.values():
        for c in JSON_COLS:
            r[c] = json.loads(r[c])
    mine = [r for r in rows if r["case_id"] in ref]
    fields = {"allocations (ad, scope, amount)": 0, "allocations (ad, scope)": 0, "unallocated": 0,
              "decision metrics values": 0, "comparison statuses": 0, "creative recommendations present": 0,
              "reference evidence IDs cited (recall >= 80%)": 0}
    for r in mine:
        w = ref[r["case_id"]]
        a = {(x["ad_variant_id"], x["scope"]["scope_id"]): x["allocation_usd"] for x in r["allocations_json"]}
        b = {(x["ad_variant_id"], x["scope"]["scope_id"]): x["allocation_usd"] for x in w["allocations_json"]}
        fields["allocations (ad, scope, amount)"] += a == b
        fields["allocations (ad, scope)"] += set(a) == set(b)
        fields["unallocated"] += float(r["unallocated_budget_usd"]) == float(w["unallocated_budget_usd"])
        key = lambda m: (m["ad_variant_id"], m["scope"]["scope_id"], m["primary"]["value"], m["secondary"]["value"])  # noqa: E731
        fields["decision metrics values"] += {key(m) for m in w["decision_metrics_json"]} <= {key(m) for m in r["decision_metrics_json"]}
        fields["comparison statuses"] += [c["status"] for c in r["comparisons_json"]] == [c["status"] for c in w["comparisons_json"]]
        fields["creative recommendations present"] += bool(r["creative_recommendations_json"]) == bool(w["creative_recommendations_json"])
        ids = {e["source_id"] for e in r["evidence_refs_json"]}
        want = {e["source_id"] for e in w["evidence_refs_json"]}
        fields["reference evidence IDs cited (recall >= 80%)"] += (len(ids & want) / len(want) >= 0.8) if want else True
    return len(mine), fields


# The evaluator's own change history, printed in every report (kept in one place so the report builder stays short).
EVALUATOR_CHANGES = (
    "These changes are to the evaluator only. The plans were not changed to pass them.",
    "- Judge `max_tokens` went from 250 to 1000. At 250 the judge model stopped early on 33 of 37 sample calls.",
    "- Judge input was widened. At first the judge saw only up to 6 funded metric rows and the rationale. "
    "It now also sees the budget, `as_of`, the decision deadline, the allocations, the unallocated amount, "
    "the intervals and the test-cost fields of the proposed comparisons. Before, it scored 216 of 500 plans "
    "2/5, mostly for claims about figures it was never shown. After the change WARNs fell from 233 to 43.",
    "- The secondary-recompute check now accepts a null secondary when no report of the requested metric "
    "exists for the pair at `as_of`. This removed 10 false FAILs.",
    "- The limit-citation check now accepts the limit number or a limit word such as ceiling or minimum, "
    "not only the word \"limit\". This removed 20 false WARNs.",
    "- Phase 8 audit: 12 cases cited video-segment engagement from deliveries in other cases' markets. "
    "This was a pipeline defect, fixed in `tools.get_creative`. Those 12 cases were rerun, and 2 cases "
    "with residual violations were also fixed by reruns.",
    "- Phase 8b: two agent-verifier checks were too strict. A new-creative brief split into Scene / Copy / "
    "CTA items failed because element names were ignored. A quote from the cited source ad (a peer or "
    "test-arm ad) was checked only against the funded ad. Both are fixed. case_170, 176, 283, 384 and 528 "
    "were rerun with the response cache bypassed (`--fresh`, run id `5b-full-8b`).",
    "- Phase 9: the agent-verifier rule `cmp.element_not_isolated` flagged a completed test with a single "
    "`varied` entry even when that entry said the full ad changed. The fallback then dropped the model's "
    "analyzed comparison. The rule now accepts full-ad wording. The 11 affected cases (case_52, 58, 107, 161, "
    "219, 355, 412, 449, 457, 565, 579) were rerun with `--fresh` as run id `5b-full-9b`. All now carry "
    "the analyzed comparison, and their allocations are unchanged.",
    "- Phase 10: the planner prompt no longer asks for a proposed test unless the request asks for one. "
    "In the 37 worked plans, a test appears exactly when it is asked for. On two fresh sample runs each, "
    "comparison accuracy went from 17-18/36 to 36/36 with no other field worse (case_09 excluded as "
    "ambiguous). The 188 submitted cases whose row carried an unrequested test were rerun with `--fresh` as "
    "run id `tune-500`. This is a planner change, not an evaluator change.",
    "- Phase 11 (both changes reverted, no rows rerun): (a) a creative edit would need a test only when "
    "a test is asked for; (b) a new-creative brief written as an edit of an existing ad would count. Both "
    "failed the sample acceptance rule on creative presence, 33-34/36 against 35-36/36 for the baseline. "
    "A control run with only (b), which no sample question exercises, varied the same way (33/36). The "
    "creative field moves by about 3 cases between fresh runs, so two runs cannot show that these "
    "changes are safe.",
    "- Phase 14 (from `review/redteam.md`): 10 net-value requests had signed contribution terms in "
    "ad-limit notes that never reached the parser. The agent now reads them, keyed by scope and ad, and "
    "applies the request's projection: floor(reservation x historical outcomes per dollar) x (contribution "
    "- incentive) - reservation, with status `projected`. The secondary recompute check recomputes "
    "projected rows the same way. The 10 cases were rerun as `fix14-nv`: 9 now fund the formula's best "
    "booking and case_470 still holds. The writer now emits `\"comparison_id\": null` and "
    "`\"ad_variant_id\": null` as in the worked plans; that is serialization only, applied on `--finalize`.",
    "- Phase 16: the agent verifier requires a proposed test with a creative edit only when a test is asked for, "
    "and it counts a new-creative brief written as an edit of an existing ad. This was accepted on 4-run sample "
    "means: every field equal, creative presence 34.75 against 34.50. Test terms are filled from signed notes when "
    "the parser leaves them empty (a clearance date as the start date; the largest feasible of two quote slots). "
    "62 rows were rerun with `--fresh` as `top5-b`: no row now carries an unrequested test, and all 4 dated tests "
    "report `fits_deadline`.")


def _header_lines(results, args):
    return ["# Evaluation", "",
            f"Output: `{Path(args.output).name}`; requests: `{Path(args.input).name}`; cases evaluated: {len(results)}; "
            + (f"judge: on, run id `{config.run_id()}` (calls and cost per judge run: `usage_report.md`)."
               if args.judge else "judge: off."), "",
            "Each case is checked from the output row, its agent trace and the dataset: Evidence (brief and scopes "
            "retrieved, every cited ID exists and was reported by `as_of`), Reasoning (metrics recomputed from the cited "
            "reports, creative timestamp and quote checks, completeness of proposed tests with cost and timing) and "
            "Decision (campaign ads and eligible scopes only, caps, budget arithmetic, secondary limit).", ""]


def _summary_lines(results):
    """Verdict counts and per-check ok/warn/fail table; returns (lines, counts)."""
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    by_step = {}
    for r in results:
        counts[r["verdict"]] += 1
        for s in r["steps"]:
            by_step.setdefault((s.group, s.name), {"ok": 0, "warn": 0, "fail": 0})[s.status] += 1
    lines = ["## Summary", "", "| Verdict | Cases |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in counts.items()]
    lines += ["", "| Group | Check | ok | warn | fail |", "| --- | --- | --- | --- | --- |"]
    lines += [f"| {g} | {n} | {c['ok']} | {c['warn']} | {c['fail']} |" for (g, n), c in sorted(by_step.items())]
    return lines, counts


def _calibration_lines(calib):
    if calib and calib[0]:
        n, fields = calib
        return (["", f"## Sample calibration (agreement with the worked plans, {n} sample case(s) in this output)", "",
                 "| Field | Agree |", "| --- | --- |"] + [f"| {k} | {v}/{n} |" for k, v in fields.items()])
    return ["", "Sample accuracy against the 37 worked plans is in `accuracy.md` (this output has no sample cases)."]


def _triage_lines(results):
    """WARN cases grouped by the checks that were not ok, with the known cause of each group."""
    lines = ["", "## WARN triage", "",
             "WARN cases are grouped by the checks that were not ok. A group named \"judge only\" passed every "
             "deterministic check, and only the judge model scored it 2/5 or lower.", ""]
    groups = {}
    for r in results:
        if r["verdict"] != "WARN":
            continue
        bad = sorted({s.name for s in r["steps"] if s.status != "ok" and s.name != "judge"})
        key = ", ".join(bad) if bad else "judge only"
        groups.setdefault(key, []).append(r["case_id"])
    for key, ids in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        lines.append(f"- {key} ({len(ids)}): {', '.join(ids)}. {WARN_NOTES.get(key, '')}".rstrip())
    return lines


def _case_lines(results):
    lines = ["", "## Cases", ""]
    for r in results:
        bad = [s for s in r["steps"] if s.status != "ok"]
        reason = "; ".join(f"{s.name}: {s.detail}" if s.detail else s.name for s in bad[:3]) or "all checks passed"
        failing = ", ".join(s.name for s in bad) or "none"
        extra = f"; judge {r['judge']}/5" if r.get("judge") else ""
        lines.append(f"- `{r['case_id']}` **{r['verdict']}** - {reason}{extra} (steps not ok: {failing})")
    return lines


def write_report(path, results, calib, args, usage_note=""):
    """Write evaluation.md: header, summary, calibration pointer, change history, WARN triage, one line per case."""
    summary, counts = _summary_lines(results)
    lines = _header_lines(results, args) + summary + _calibration_lines(calib)
    if usage_note:
        lines += ["", usage_note]
    lines += ["", "## Evaluator changes after the first full pass", ""] + list(EVALUATOR_CHANGES)
    lines += _triage_lines(results) + _case_lines(results)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", default=str(config.DEFAULT_OUTPUT))
    ap.add_argument("--input", default=str(config.DEFAULT_INPUT))
    ap.add_argument("--traces", default=str(config.TRACES_DIR))
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "evaluation.md"))
    ap.add_argument("--judge", action="store_true", help="add a judge-model score per case (JUDGE_CHAIN)")
    ap.add_argument("--no-judge", dest="judge", action="store_false")
    ap.set_defaults(judge=False)
    args = ap.parse_args(argv)
    rows = load_rows(args.output)
    results = []
    for row in rows:
        req = tools.get_request(row["case_id"])
        trace = load_trace(args.traces, row["case_id"])
        steps = evaluate_case(req, row, trace)
        score = None
        if args.judge:
            try:
                score = judge(req, row).score
            except llm.OfflineError:
                print("judge skipped: OFFLINE=1", file=sys.stderr)
                args.judge = False
            except (llm.AuthError, llm.SpendCapError):
                raise                     # a wrong key or an exhausted cap must stop the evaluator too
            except llm.LLMError as e:
                print(f"judge failed for {row['case_id']}: {str(e)[:80]}", file=sys.stderr)
        v, _ = verdict(steps, score)
        results.append({"case_id": row["case_id"], "verdict": v, "steps": steps, "judge": score})
    sample_path = config.DATASET / "sample_output.csv"
    calib = calibration(rows, sample_path) if sample_path.is_file() else None
    old = Path(args.out).read_text(encoding="utf-8") if Path(args.out).is_file() else ""
    counts = write_report(args.out, results, calib, args)
    from evaluation import report_sections
    new = Path(args.out).read_text(encoding="utf-8")
    for title in report_sections.KEPT_SECTIONS:     # written by redteam.py, independent_audit.py, sensitivity.py
        kept = report_sections.extract(old, title)
        if kept:
            new = report_sections.replace(new, title, kept)
    Path(args.out).write_text(new, encoding="utf-8", newline=chr(10))
    print(f"{len(results)} cases: {counts} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
