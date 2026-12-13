"""Evidence pack: compact, as_of-bounded facts for one request with citation source IDs."""
import json
import re

from . import config, metrics, tools


def _clip(text, n):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _pooled(req, ds, outcomes, secondary, unit_value=None):
    """Pool deliveries ds into spend, outcomes, primary and secondary metric dicts (plus source IDs)."""
    spend = metrics.r2(sum(d["spend_usd"] or 0 for d in ds))
    parts = [{"value": (outcomes.get(d["delivery_id"]) or {}).get("count"),
              "status": (outcomes.get(d["delivery_id"]) or {"status": "unavailable"})["status"]} for d in ds]
    out = metrics.pool(parts)
    oc = out["value"]
    sparts = [secondary.get(d["delivery_id"]) or {"status": "unavailable"} for d in ds]
    sstat = metrics.combine_status(p["status"] for p in sparts)
    num = den = None
    if sstat == "confirmed":
        num = sum(p["numerator"] for p in sparts)
        den = sum(p["denominator"] for p in sparts)
    sval = metrics.rate_pct(num, den)
    if sstat == "confirmed" and sval is None:
        sstat = "unavailable"
    obj = req["objective"]
    if obj == "cost_per_outcome":
        pv, pname, unit = metrics.cost_per_outcome(spend, oc), "cost_per_outcome", "USD"
    elif obj == "net_value":
        uv = unit_value if unit_value is not None else req["outcome_value_usd"]
        pv, pname, unit = metrics.net_value(oc, uv, spend, req["incentive_cost_usd"]), "net_value", "USD"
    else:
        pv, pname, unit = oc, "max_confirmed_outcomes", "count"
    pstat = out["status"] if pv is not None or out["status"] != "confirmed" else "unavailable"
    interval = {"primary": None, "secondary": None}
    if oc is not None and obj == "cost_per_outcome" and pv is not None:
        lo, hi = metrics.cpo_interval(spend, oc)
        interval["primary"] = {"low": lo, "high": hi, "method": "poisson on the outcome count"}
    elif oc is not None and obj == "max_confirmed_outcomes":
        lo, hi = metrics.poisson_interval(oc)
        interval["primary"] = {"low": metrics.r2(lo), "high": metrics.r2(hi), "method": "poisson"}
    if num is not None and den:
        lo, hi = metrics.wilson(num, den)
        interval["secondary"] = {"low": lo, "high": hi, "method": "wilson 95%"}
    pending = sorted({x["settles_on"] for x in [outcomes.get(d["delivery_id"]) for d in ds] + sparts
                      if x and x.get("status") == "pending" and x.get("settles_on")})
    return {
        "interval": interval, "pending_until": pending[-1] if pending else None,
        "clicks": sum(d["clicks"] or 0 for d in ds), "impressions": sum(d["impressions"] or 0 for d in ds),
        "spend_usd": spend, "qualifying_outcomes": oc,
        "primary": {"name": pname, "unit": unit, "value": pv, "status": pstat},
        "secondary": {"name": req["secondary_metric"], "unit": "percent", "value": sval, "status": sstat,
                      "numerator": num, "denominator": den, "operator": req["secondary_operator"],
                      "limit": req["secondary_limit_pct"],
                      "meets_limit": metrics.meets_limit(sval, req["secondary_operator"], req["secondary_limit_pct"])},
        "sources": {"deliveries": [d["delivery_id"] for d in ds],
                    "outcomes": [outcomes[d["delivery_id"]]["source_id"] for d in ds if d["delivery_id"] in outcomes],
                    "secondary": [secondary[d["delivery_id"]]["source_id"] for d in ds if d["delivery_id"] in secondary]},
    }


def compute_metrics(case_id, unit_values=None):
    """Per ad x scope metrics pooled over deliveries reported by as_of, with fundable caps.

    unit_values: optional {ad_id: USD per qualifying unit} for net_value requests whose terms are in the question.
    """
    req = tools.get_request(case_id)
    as_of = req["as_of"]
    scopes = {s["scope_id"]: s for s in tools.get_case_scopes(case_id, as_of)}
    deliveries = tools.get_deliveries(list(scopes), as_of)
    dids = [d["delivery_id"] for d in deliveries]
    outcomes = tools.get_outcomes(dids, req["success_event"], as_of)
    secondary = tools.get_secondary(dids, req["secondary_metric"], as_of)
    groups = {}
    for d in deliveries:
        groups.setdefault((d["ad_id"], d["scope_id"]), []).append(d)
    terms = (tools.get_contribution_terms(case_id, as_of)
             if req["objective"] == "net_value" and req["outcome_value_usd"] is None else {})
    rows = []
    for (ad_id, scope_id), ds in sorted(groups.items()):
        row = {"ad_variant_id": ad_id, "scope": {"scope_id": scope_id}}
        row.update(_pooled(req, ds, outcomes, secondary, (unit_values or {}).get(ad_id)))
        term = terms.get((scope_id, ad_id))
        if term and row["primary"]["status"] in ("confirmed", "unavailable") and row["qualifying_outcomes"]:
            n, value = metrics.projected_net_value(req["budget_usd"], row["qualifying_outcomes"], row["spend_usd"],
                                                   term["usd"], req["incentive_cost_usd"])
            if value is not None:
                row["primary"] = {"name": "net_value", "unit": "USD", "value": value, "status": "projected"}
                row["projection"] = {"reservation_usd": req["budget_usd"], "projected_outcomes": n,
                                     "contribution_per_outcome_usd": term["usd"],
                                     "incentive_per_outcome_usd": req["incentive_cost_usd"] or 0.0,
                                     "source_id": term["source_id"]}
        lim = tools.get_ad_limits(scope_id, ad_id, as_of)["current"]
        cap, why = metrics.fundable_cap(scopes[scope_id], lim, row["primary"]["value"]
                                        if row["primary"]["name"] == "cost_per_outcome" else None)
        row["fundable_cap_usd"], row["cap_binding"] = cap, why
        row["cap_sources"] = [scope_id] + ([lim["limit_id"]] if lim else [])
        rows.append(row)
    return rows


def ab_summaries(case_id):
    """Numbers-only summary of each completed comparison reported by as_of (no conclusions)."""
    req = tools.get_request(case_id)
    as_of = req["as_of"]
    scopes = [s["scope_id"] for s in tools.get_case_scopes(case_id, as_of)]
    dids = [d["delivery_id"] for d in tools.get_deliveries(scopes, as_of)]
    out = []
    for t in tools.get_ab_tests(dids, as_of):
        arm_dels = tools.get_deliveries_by_id([a["delivery_id"] for a in t["arms"]], as_of)
        ids = [d["delivery_id"] for d in arm_dels]
        outcomes = tools.get_outcomes(ids, req["success_event"], as_of)
        secondary = tools.get_secondary(ids, req["secondary_metric"], as_of)
        arms = []
        for a in t["arms"]:
            ds = [d for d in arm_dels if d["delivery_id"] == a["delivery_id"]]
            if not ds:
                continue
            arm = {"arm_id": a["arm_id"], "ad_variant_id": ds[0]["ad_id"], "scope_id": ds[0]["scope_id"],
                   "changed_element": _clip(a["changed_element"], 200), "assignment_method": _clip(a["assignment_method"], 140)}
            arm.update(_pooled(req, ds, outcomes, secondary))
            arms.append(arm)
        held = " ".join(a["held_fixed"] or "" for a in t["arms"])
        out.append({"comparison_id": t["comparison_id"], "arms": arms,
                    "held_fixed": _clip(t["arms"][0]["held_fixed"], 200),
                    "isolates_element": metrics.isolates_element(held)})
    return out


def creative_summary(c):
    """Compact creative line (about 80 tokens): copy, CTA and what viewers see/hear."""
    d = c["description"] or {}
    out = {"ad": c["ad_id"], "src": c["ad_source"], "copy": _clip(c["ad_copy"], 140), "cta": c["cta"],
           "kind": c["kind"]}
    if c["kind"] and not c["description"]:
        out["not_inspected"] = "media not described yet (vision quota); use copy, CTA and metrics only"
        return {k: v for k, v in out.items() if v not in (None, "", [])}
    if c["kind"] == "video":
        out["hook"] = _clip(d.get("opening_hook"), 90)
        out["product_at"] = d.get("product_first_seen") or None
        out["cta_at"] = d.get("cta_first_seen") or None
    elif c["kind"] == "image":
        out["scene"] = _clip(d.get("scene"), 90)
        ds = [x for x in c.get("descriptions") or [d] if x]
        if len(ds) > 1:
            out["images"] = len(ds)
            out["text"] = _clip(" | ".join((x.get("on_screen_text") or [""])[0] for x in ds[:4]), 120)
        else:
            out["text"] = _clip(" | ".join(d.get("on_screen_text", [])[:3]), 90)
        out["cta_visible"] = d.get("cta_visible")
    out["tags"] = (d.get("tags") or [])[:4]
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def _brief_essentials(brief):
    keep = {}
    for name, sec in brief["sections"].items():
        item = {}
        if sec["text"]:
            item["text"] = _clip(sec["text"], 220)
        if sec["bullets"]:
            item["bullets"] = {k: _clip(v, 160) for k, v in sec["bullets"].items()}
        if item:
            keep[name] = item
    return {"title": brief["title"], "sections": keep}


def peer_benchmarks(req, max_ads=config.PEER_ADS_IN_PACK, per_ad=config.PEER_ROWS_PER_AD):
    """Peer ad results with comparability flags (event, secondary metric) against the client request."""
    peers = []
    for p in tools.get_peer_scopes(req["campaign_id"], req["as_of"])[:max_ads]:
        a = p["ad"]
        rep = tools.get_peer_reports([d["delivery_id"] for d in p["deliveries"]], req["as_of"])
        for d in p["deliveries"][:per_ad]:
            sc = p["scopes"][d["scope_id"]]
            outs = [{"event": o["event"], "count": o["count"], "def": _clip(o["measurement_definition"], 90),
                     "src": o["source_id"]} for o in rep["outcomes"] if o["delivery_id"] == d["delivery_id"]]
            secs = [{"metric": o["metric"], "num": o["numerator"], "den": o["denominator"],
                     "days": o["window_days"], "src": o["source_id"]}
                    for o in rep["secondary"] if o["delivery_id"] == d["delivery_id"]]
            peers.append({
                "ad": a["ad_id"], "brand": a["brand"], "copy": _clip(a["ad_copy"], 110),
                "delivery": d["delivery_id"], "date": d["delivery_date"], "spend": d["spend_usd"],
                "scope": {k: sc[k] for k in ("scope_id", "country", "audience", "platform")},
                "outcomes": outs, "secondary": secs,
                "same_event_as_client": any(o["event"] == req["success_event"] for o in outs),
                "same_secondary_as_client": any(x["metric"] == req["secondary_metric"] for x in secs)})
    return peers


def build_evidence_pack(case_id, verbose=False, unit_values=None, sections=("video", "peers")):
    """Compact JSON-able evidence for one case; prints an estimated token size when verbose.

    sections: optional parts to include ("video" segment table, "peers" benchmarks); the rest is always present.
    """
    req = tools.get_request(case_id)
    as_of = req["as_of"]
    scopes = tools.get_case_scopes(case_id, as_of)
    rows = compute_metrics(case_id, unit_values)
    dels = tools.get_deliveries([s["scope_id"] for s in scopes], as_of)
    ad_ids = sorted({d["ad_id"] for d in dels})
    scope_ids = [s["scope_id"] for s in scopes]
    creatives = {a: tools.get_creative(a, as_of, scope_ids) for a in ad_ids}
    video = {}
    for a, c in creatives.items():
        if c["segments"]:
            first = c["segments"][0]["delivery_id"]
            video[a] = [[g["start_ms"], g["end_ms"], g["retention"], g["cta_clicks"],
                         _clip("; ".join(x["visual"] for x in g["on_screen"]), 70), g["source_id"]]
                        for g in c["segments"] if g["delivery_id"] == first]
    pack = {
        "request": {k: req[k] for k in ("case_id", "campaign_id", "question", "as_of", "decision_deadline",
                                        "budget_usd", "objective", "success_event", "outcome_value_usd",
                                        "incentive_cost_usd", "secondary_metric", "secondary_operator",
                                        "secondary_limit_pct") if req[k] not in (None, "")},
        "brief": _brief_essentials(tools.get_brief(req["campaign_id"])),
        "scopes": [{k: s[k] for k in ("scope_id", "country", "region", "audience", "platform", "channel",
                                      "os", "language", "age_band", "eligible", "max_spend_usd") if s[k] is not None}
                   for s in scopes],
        "metrics": [{**{k: v for k, v in r.items() if k != "sources"}, "src": r["sources"]} for r in rows],
        "ads": [creative_summary(c) for c in creatives.values()],
        "ab_tests": ab_summaries(case_id),
    }
    if "video" in sections and video:
        pack["video_segments"] = video
    if "peers" in sections:
        pack["peers"] = peer_benchmarks(req)
    if verbose:
        print(f"{case_id}: ~{len(json.dumps(pack, ensure_ascii=False)) // 4} tokens")
    return pack


def pack_tokens(pack):
    return len(json.dumps(pack, ensure_ascii=False, separators=(",", ":"))) // 4


_ID = re.compile(r"^(case_\d+|scope_\d+|ad_\d+|delivery_\d+|outcome-report_\d+|secondary-report_\d+|ad-limit_\d+"
                 r"|ab-test_\d+|video-segment_\d+|arm_\d+)$")


def known_source_ids(obj):
    """All citable source IDs (strings shaped like case_N, scope_N, ad_N, ...) found anywhere in obj."""
    found = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, str) and _ID.match(x):
            found.add(x)

    walk(obj)
    return found


_CAP_SHORT = {"scope_max_spend": "scope", "ad_limit_max_spend": "ad_limit", "remaining_capacity_x_cost": "remaining",
              "ineligible_scope": "ineligible", "none": "none"}
ROW_COLS = ["ad", "scope", "spend", "outcomes", "primary", "primary_status", "sec_num", "sec_den", "sec_pct",
            "sec_status", "meets_limit", "cap_usd", "cap_by"]
ARM_COLS = ["arm", "ad", "scope", "spend", "outcomes", "primary", "primary_status", "sec_num", "sec_den", "sec_pct",
            "sec_status", "meets_limit"]


def _metric_cells(r):
    p, s = r["primary"], r["secondary"]
    return [r["spend_usd"], r["qualifying_outcomes"], p["value"], p["status"], s["numerator"], s["denominator"],
            s["value"], s["status"], s["meets_limit"]]


def compact_view(pack):
    """Model-facing, token-lean version of the pack (rows as arrays; source IDs stay with the code)."""
    req = pack["request"]
    out = {
        "request": {k: v for k, v in req.items() if k not in ("campaign_id", "secondary_metric", "secondary_operator",
                                                               "secondary_limit_pct")},
        "secondary_limit": f"{req['secondary_metric']} {req['secondary_operator']} {req['secondary_limit_pct']}%",
        "brief": {n: (s.get("text") or s.get("bullets")) for n, s in pack["brief"]["sections"].items()
                  if n in ("What the campaign is about", "Budget")},
        "scopes": [{k: v for k, v in s.items() if k not in ("country", "age_band")} for s in pack["scopes"]],
        "rows_cols": ROW_COLS,
        "rows": [[r["ad_variant_id"], r["scope"]["scope_id"], *_metric_cells(r), r["fundable_cap_usd"],
                  _CAP_SHORT.get(r["cap_binding"], r["cap_binding"])] for r in pack["metrics"]],
        "ads": pack["ads"],
    }
    if pack["ab_tests"]:
        out["ab_tests"] = [{"id": t["comparison_id"], "isolates_element": t["isolates_element"],
                            "held_fixed": t["held_fixed"], "arms_cols": ARM_COLS,
                            "arms": [[a["arm_id"], a["ad_variant_id"], a["scope_id"], *_metric_cells(a)]
                                     for a in t["arms"]],
                            "changed": [_clip(a["changed_element"], 130) for a in t["arms"]]}
                           for t in pack["ab_tests"]]
    for k in ("video_segments", "peers"):
        if pack.get(k):
            out[k] = pack[k]
    return out
