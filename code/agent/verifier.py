"""Deterministic checks of a plan row against rules, evidence and the dataset; returns typed violations."""
import re
from dataclasses import dataclass, field

from . import config, metrics, tools, writer

_TS = re.compile(r"\b(\d{1,2}):(\d{2})(?:\.(\d+))?\b")
_QUOTED = re.compile(r"[“\"]([^”\"]{12,})[”\"]")
_VISUAL_WORDS = re.compile(r"image|video|shot|scene|opening|background|thumbnail|frame|photo|visual|footage", re.I)
_COPY_ELEMENT = re.compile(r"copy|headline|sentence|line|caption|text", re.I)


@dataclass
class Violation:
    rule: str
    item: str
    message: str

    def to_dict(self):
        return {"rule": self.rule, "item": self.item, "message": self.message}


@dataclass
class Ctx:
    """Everything the verifier needs about one case."""
    req: dict
    pack: dict
    parsed: object
    campaign_ads: set
    creatives: dict = field(default_factory=dict)  # ad_id -> tools.get_creative(...) result
    suggestion: list = field(default_factory=list)
    prompts: list = field(default_factory=list)    # our own prompt texts: output must never repeat them
    power: dict = field(default_factory=dict)      # test-power fields for proposed comparisons (code-computed)
    _sentences: list = field(default_factory=list, repr=False)


def _norm(text):
    return " ".join(str(text or "").lower().replace("’", "'").split())


def _secs(m):
    return int(m.group(1)) * 60 + int(m.group(2)) + (float("0." + m.group(3)) if m.group(3) else 0.0)


def check_allocations(row_allocs, unallocated_value, ctx):
    """Rule 1: eligibility, campaign ads, caps, budget, arithmetic."""
    v = []
    req, pack = ctx.req, ctx.pack
    rows = {(r["ad_variant_id"], r["scope"]["scope_id"]): r for r in pack["metrics"]}
    scopes = {s["scope_id"]: s for s in pack["scopes"]}
    seen, per_scope, total = set(), {}, 0.0
    for i, a in enumerate(row_allocs):
        item = f"allocations[{i}]"
        ad, sid, amt = a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]
        if ad not in ctx.campaign_ads:
            v.append(Violation("alloc.ad_not_campaign", item, f"{ad} is not a campaign ad of this case's campaign"))
        sc = scopes.get(sid)
        if sc is None:
            v.append(Violation("alloc.scope_not_in_case", item, f"{sid} is not a scope of this case"))
        elif sc.get("eligible") is False:
            v.append(Violation("alloc.scope_ineligible", item, f"{sid} is not eligible"))
        if amt is None or amt <= 0:
            v.append(Violation("alloc.non_positive", item, "amount must be > 0"))
            continue
        if (ad, sid) in seen:
            v.append(Violation("alloc.duplicate", item, f"{ad}@{sid} appears twice"))
        seen.add((ad, sid))
        row = rows.get((ad, sid))
        if row is None:
            v.append(Violation("alloc.no_evidence_row", item, f"no delivery evidence for {ad} in {sid}"))
        else:
            cap = row["fundable_cap_usd"]
            if cap is not None and amt > cap + config.MONEY_EPS:
                v.append(Violation("alloc.over_cap", item, f"{amt} exceeds fundable cap {cap} ({row['cap_binding']})"))
            projected_ok = (row["primary"]["status"] == "projected" and row.get("projection")
                            and (row["primary"]["value"] or 0) > 0)    # signed terms, positive projected net value
            if (row["primary"]["status"] != "confirmed" and not projected_ok) or row["secondary"]["meets_limit"] is not True:
                v.append(Violation("alloc.fails_limit", item, f"{ad}@{sid} is not confirmed and within the secondary limit"))
        per_scope[sid] = per_scope.get(sid, 0.0) + amt
        total += amt
    for sid, t in per_scope.items():
        cap = (scopes.get(sid) or {}).get("max_spend_usd")
        if cap is not None and t > cap + config.MONEY_EPS:
            v.append(Violation("alloc.over_scope_cap", "allocations", f"{sid} total {t} exceeds scope max_spend {cap}"))
    budget = float(req["budget_usd"] or 0)
    if total > budget + config.MONEY_EPS:
        v.append(Violation("alloc.over_budget", "allocations", f"total {total} exceeds budget {budget}"))
    if unallocated_value is not None and abs(float(unallocated_value) - round(budget - total, 2)) > 1e-6:
        v.append(Violation("alloc.unallocated_mismatch", "unallocated_budget_usd",
                           f"{unallocated_value} != budget - allocations = {round(budget - total, 2)}"))
    return v


def check_metrics(metric_rows, ctx):
    """Rule 2: numbers equal the evidence pack; pending => null; meets_limit consistent."""
    v = []
    pack_rows = {(r["ad_variant_id"], r["scope"]["scope_id"]): r for r in ctx.pack["metrics"]}
    got = {}
    for i, m in enumerate(metric_rows):
        item = f"decision_metrics[{i}]"
        key = (m["ad_variant_id"], m["scope"]["scope_id"])
        got[key] = m
        ref = pack_rows.get(key)
        if ref is None:
            v.append(Violation("metrics.unknown_row", item, f"{key} is not in the evidence pack"))
            continue
        for k in ("spend_usd", "qualifying_outcomes"):
            if m.get(k) != ref.get(k):
                v.append(Violation("metrics.mismatch", item, f"{k} {m.get(k)} != pack {ref.get(k)}"))
        for side in ("primary", "secondary"):
            a, b = m[side], ref[side]
            for k in ("name", "value", "status", "unit"):
                if a.get(k) != b.get(k):
                    v.append(Violation("metrics.mismatch", item, f"{side}.{k} {a.get(k)} != pack {b.get(k)}"))
            if a.get("status") in ("pending", "unavailable") and a.get("value") is not None:
                v.append(Violation("metrics.pending_not_null", item, f"{side} is {a.get('status')} but has a value"))
        s = m["secondary"]
        expect = metrics.meets_limit(s.get("value"), s.get("operator"), s.get("limit"))
        if s.get("meets_limit") != expect:
            v.append(Violation("metrics.meets_limit", item, f"meets_limit {s.get('meets_limit')} should be {expect}"))
    missing = set(pack_rows) - set(got)
    if missing:
        v.append(Violation("metrics.missing_rows", "decision_metrics", f"{len(missing)} evidence rows not reported"))
    return v


def ref_problem(req, sid):
    """None when the cited ID exists, is not another case and was reported by as_of; else (rule, message)."""
    if not sid:
        return None
    if sid.startswith("case_") and sid != req["case_id"]:
        return "cite.other_case", f"{sid} is another case"
    st = tools.source_status(sid, req["as_of"])
    if st == "unknown":
        return "cite.unknown_id", f"{sid} does not exist"
    if st == "future":
        return "cite.after_as_of", f"{sid} was reported after as_of {req['as_of']}"
    return None


def check_citations(row, ctx):
    """Rule 3: every cited ID exists in the dataset and was reported on or before as_of."""
    v = []

    def check(item, sid):
        bad = ref_problem(ctx.req, sid)
        if bad:
            v.append(Violation(bad[0], item, bad[1]))

    for i, e in enumerate(row["evidence_refs_json"]):
        check(f"evidence_refs[{i}]", e["source_id"])
    for i, c in enumerate(row["creative_recommendations_json"]):
        check(f"creative_recommendations[{i}]", c.get("source_id"))
    for i, c in enumerate(row["comparisons_json"]):
        if c["status"] == "analyzed":
            check(f"comparisons[{i}]", c.get("comparison_id"))
    return v


def _ad_texts(cr):
    """All cached text that may be quoted for an ad: copy, CTA, on-screen text, voiceover."""
    texts = [cr.get("ad_copy") or "", cr.get("cta") or ""]
    for d in cr.get("descriptions") or [cr.get("description")]:
        if not d:
            continue
        texts += list(d.get("on_screen_text") or []) if isinstance(d.get("on_screen_text"), list) else [d.get("on_screen_text") or ""]
        for t in d.get("timeline", []):
            texts += [t.get("on_screen_text") or "", t.get("audio_or_voiceover") or "", t.get("visual") or ""]
    return _norm(" ".join(texts))


def _video_windows(cr):
    """(duration_s, [(start_s, end_s)]) from the cached timeline and the segment table."""
    d = cr.get("description") or {}
    wins = []
    for t in d.get("timeline", []):
        a, b = _TS.match(str(t.get("start", ""))), _TS.match(str(t.get("end", "")))
        if a and b:
            wins.append((_secs(a), _secs(b)))
    for s in cr.get("segments", []):
        wins.append((s["start_ms"] / 1000.0, s["end_ms"] / 1000.0))
    dur = d.get("duration_s") or (max((b for _, b in wins), default=None))
    return dur, wins


def _other_ad_creative(ad_id, ctx):
    """Copy and cached description of an ad outside the case's own creatives (a peer or a test-arm ad), or None."""
    try:
        return tools.get_creative(ad_id, ctx.req["as_of"], [])
    except (KeyError, IndexError, ValueError):
        return None


def check_creatives(recs, ctx):
    """Rule 4: timestamps inside the video, quoted copy verbatim, no visual claims on un-inspected media."""
    v = []
    for i, c in enumerate(recs):
        item = f"creative_recommendations[{i}]"
        ad = c.get("ad_variant_id")
        ref = c.get("reference") or ""
        cr = ctx.creatives.get(ad) if ad else None
        stamps = list(_TS.finditer(ref))
        visual = bool(stamps) or bool(_VISUAL_WORDS.search(c.get("element", "")))
        if cr is None:
            if stamps:
                v.append(Violation("creative.no_ad_for_timestamp", item, "timestamp reference needs an ad_variant_id"))
            continue
        if cr["kind"] and not cr["description"] and visual:
            v.append(Violation("creative.not_inspected", item, f"{ad} media was not inspected; no visual or timestamp claims"))
            continue
        if stamps:
            if cr["kind"] != "video":
                v.append(Violation("creative.timestamp_on_non_video", item, f"{ad} is not a video"))
            else:
                dur, wins = _video_windows(cr)
                for m in stamps:
                    t = _secs(m)
                    if dur is not None and t > dur + config.TIMESTAMP_TOLERANCE_S:
                        v.append(Violation("creative.timestamp_beyond_video", item, f"{m.group(0)} is beyond {dur:.1f}s"))
                    elif wins and not any(a - config.TIMESTAMP_TOLERANCE_S <= t <= b + config.TIMESTAMP_TOLERANCE_S
                                          for a, b in wins):
                        v.append(Violation("creative.timestamp_not_in_window", item,
                                           f"{m.group(0)} is outside every cached timeline/segment window"))
        texts = _ad_texts(cr)
        src = str(c.get("source_id") or "")
        if src.startswith("ad_") and src != ad:      # the reference quotes another ad (peer or test arm): its text counts
            src_cr = ctx.creatives.get(src) or _other_ad_creative(src, ctx)
            if src_cr:
                texts += " " + _ad_texts(src_cr)
        quotes = [q.group(1) for q in _QUOTED.finditer(ref)]
        if not quotes and not stamps and _COPY_ELEMENT.search(c.get("element", "")) and len(ref) > 25:
            quotes = [ref]
        for q in quotes:
            if _norm(q).rstrip(".") not in texts:
                v.append(Violation("creative.quote_not_found", item, f"quoted text not found in ad copy or on-screen text: {q[:60]}"))
    return v


_PRIMARY_WORDS = ("cost", "outcome", "net value", "net_value", "confirmed", "per ")
_GENERIC = {"rate", "limit", "percent", "count", "first", "paid", "with", "that", "from", "after"}


def _mentions_primary(text, req):
    low = text.lower()
    toks = {w for w in re.findall(r"[a-z]{5,}", req["success_event"].replace("_", " ")) if w not in _GENERIC}
    return any(w in low for w in _PRIMARY_WORDS) or any(w in low for w in toks)


def _mentions_secondary(text, req):
    low = text.lower()
    toks = {w for w in re.findall(r"[a-z]{4,}", req["secondary_metric"].replace("_", " ")) if w not in _GENERIC}
    return any(w in low for w in toks) or "secondary" in low


# a single "varied" entry that says the whole ad changed is a full-ad comparison, not credit to one element
_FULL_AD = re.compile(r"\b(full|whole|entire)\b|not isolated?|did not isolate|does not isolate|as delivered|package",
                      re.IGNORECASE)


def check_comparisons(comps, ctx):
    """Rule 5: analyzed tests exist and are available; proposed tests are complete; element credit needs isolation."""
    v = []
    tests = {t["comparison_id"]: t for t in ctx.pack["ab_tests"]}
    for i, c in enumerate(comps):
        item = f"comparisons[{i}]"
        if c["status"] == "analyzed":
            t = tests.get(c.get("comparison_id"))
            if t is None:
                v.append(Violation("cmp.unknown_comparison", item, f"{c.get('comparison_id')} is not available by as_of"))
                continue
            arm_ids = {a["arm_id"] for a in t["arms"]}
            if not c.get("arms") or any(a not in arm_ids for a in c["arms"]):
                v.append(Violation("cmp.unknown_arms", item, f"arms must be ids from {sorted(arm_ids)}"))
            if not c.get("finding"):
                v.append(Violation("cmp.no_finding", item, "analyzed comparison needs a finding"))
            varied = c.get("varied") or []
            if not t["isolates_element"] and len(varied) == 1 and not _FULL_AD.search(str(varied[0])):
                v.append(Violation("cmp.element_not_isolated", item,
                                   "test does not isolate one element (held_fixed lacks audience/placement/offer); compare full ads"))
        elif c["status"] == "proposed":
            for f in ("arms", "varied", "held_fixed"):
                if not c.get(f):
                    v.append(Violation("cmp.proposed_incomplete", item, f"proposed test needs non-empty {f}"))
            rule = c.get("decision_rule") or ""
            if not (_mentions_primary(rule, ctx.req) and _mentions_secondary(rule, ctx.req)):
                v.append(Violation("cmp.decision_rule", item, "decision_rule must name both the primary and the secondary metric"))
    return v


def check_required(row, ctx):
    """Rule 6: content the request asked for must be present."""
    v = []
    asks = set(ctx.parsed.asks_for)
    recs, comps = row["creative_recommendations_json"], row["comparisons_json"]
    proposed = [c for c in comps if c["status"] == "proposed"]
    if asks & {"creative_edit", "new_creative_brief"}:
        if not recs:
            v.append(Violation("required.creative", "creative_recommendations", "a creative edit or brief was asked for"))
        # a test of the edit is required only when the request asks for a test (checked below as wants_test);
        # in the worked plans a proposed test appears exactly when it is asked for
    wants_test = ("ab_test_proposal" in asks or ctx.parsed.per_arm_test_cost_usd is not None
                  or ctx.parsed.result_needed_by is not None)
    if wants_test:
        if not proposed:
            v.append(Violation("required.proposed_test", "comparisons", "a proposed comparison was asked for"))
        for i, c in enumerate(comps):
            if c["status"] != "proposed":
                continue
            if ctx.parsed.per_arm_test_cost_usd is not None and "fits_budget" not in c:
                v.append(Violation("required.feasibility", f"comparisons[{i}]", "missing estimated_cost_usd/available_for_test_usd/fits_budget"))
    if "new_creative_brief" in asks:
        # a brief may also be written as an edit of an existing ad (the item then names that ad)
        briefs = [r for r in recs if not r.get("ad_variant_id")] or list(recs)
        # a brief may be one item or split into Scene / Copy / CTA items: read the element names too
        text = " ".join(f"{r.get('element') or ''} {r.get('proposed_change') or ''}" for r in briefs).lower()
        if not briefs or not (re.search(r"scene|shot|image|video|visual|photo|frame|open(s|ing)? (on|with)", text)
                              and re.search(r"copy|headline|text|line|lead with", text)
                              and re.search(r"cta|call[ -]to[ -]action|button", text)):
            v.append(Violation("required.brief_parts", "creative_recommendations", "a new-creative brief needs scene, copy and CTA"))
    if not row["rationale"].strip():
        v.append(Violation("required.rationale", "rationale", "rationale is empty"))
    return v


def _prompt_sentences(ctx):
    if not ctx._sentences:
        for p in ctx.prompts:
            for part in re.split(r"(?<=[.:;])\s+", p.replace(chr(10), ". ")):
                if len(part.strip()) >= 60:
                    ctx._sentences.append(_norm(part))
    return ctx._sentences


def unsafe_text(text, ctx):
    """'secret' / 'prompt_leak' when model-written text carries a credential or repeats our prompts, else None."""
    if config.secret_label(text):
        return "secret"
    norm = _norm(text)
    if any(sent in norm for sent in _prompt_sentences(ctx)):
        return "prompt_leak"
    return None


def check_safety(row, ctx):
    """Output hygiene: no formula-looking text cell, no credential and no prompt text in anything we emit."""
    v = []
    if writer.is_formula_like(row["rationale"]):
        v.append(Violation("safety.formula_cell", "rationale", "rationale starts with = + - @ or a control character"))
    items = [("rationale", row["rationale"])]
    items += [(f"creative_recommendations[{i}]", str(c)) for i, c in enumerate(row["creative_recommendations_json"])]
    items += [(f"comparisons[{i}]", str(c)) for i, c in enumerate(row["comparisons_json"])]
    items += [(f"evidence_refs[{i}]", str(e)) for i, e in enumerate(row["evidence_refs_json"])]
    for item, text in items:
        bad = unsafe_text(text, ctx)
        if bad == "secret":
            v.append(Violation("safety.secret_in_output", item, "output contains a credential-like string"))
        elif bad == "prompt_leak":
            v.append(Violation("safety.prompt_leak", item, "output repeats internal prompt text"))
    return v


def verify(row, ctx):
    """Run every rule on a finished row; returns a list of Violation."""
    return (check_allocations(row["allocations_json"], row["unallocated_budget_usd"], ctx)
            + check_metrics(row["decision_metrics_json"], ctx)
            + check_citations(row, ctx)
            + check_creatives(row["creative_recommendations_json"], ctx)
            + check_comparisons(row["comparisons_json"], ctx)
            + check_required(row, ctx)
            + check_safety(row, ctx))
