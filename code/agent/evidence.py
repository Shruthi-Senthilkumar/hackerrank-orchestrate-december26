"""Evidence pack: compact, as_of-bounded facts for one request with citation source IDs."""
import json

from . import metrics, tools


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
    return {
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
    rows = []
    for (ad_id, scope_id), ds in sorted(groups.items()):
        row = {"ad_variant_id": ad_id, "scope": {"scope_id": scope_id}}
        row.update(_pooled(req, ds, outcomes, secondary, (unit_values or {}).get(ad_id)))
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


def build_evidence_pack(case_id, verbose=False):
    """Compact JSON-able evidence for one case; prints an estimated token size when verbose."""
    req = tools.get_request(case_id)
    as_of = req["as_of"]
    scopes = tools.get_case_scopes(case_id, as_of)
    rows = compute_metrics(case_id)
    dels = tools.get_deliveries([s["scope_id"] for s in scopes], as_of)
    ad_ids = sorted({d["ad_id"] for d in dels})
    creatives = {a: tools.get_creative(a, as_of) for a in ad_ids}
    video = {}
    for a, c in creatives.items():
        if c["segments"]:
            first = c["segments"][0]["delivery_id"]
            video[a] = [[g["start_ms"], g["end_ms"], g["retention"], g["cta_clicks"],
                         _clip("; ".join(x["visual"] for x in g["on_screen"]), 70), g["source_id"]]
                        for g in c["segments"] if g["delivery_id"] == first]
    peers = []
    for p in tools.get_peer_scopes(req["campaign_id"], as_of)[:3]:
        a = p["ad"]
        rep = tools.get_peer_reports([d["delivery_id"] for d in p["deliveries"]], as_of)
        for d in p["deliveries"][:2]:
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
        "ab_tests": ab_summaries(case_id), "video_segments": video, "peers": peers,
    }
    if verbose:
        print(f"{case_id}: ~{len(json.dumps(pack, ensure_ascii=False)) // 4} tokens")
    return pack


def pack_tokens(pack):
    return len(json.dumps(pack, ensure_ascii=False, separators=(",", ":"))) // 4
