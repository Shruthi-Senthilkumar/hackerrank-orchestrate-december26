"""Evidence pack: compact, as_of-bounded facts for one request with citation source IDs."""
import json

from . import metrics, tools


def _clip(text, n):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def compute_metrics(case_id, unit_values=None):
    """Per ad x scope primary/secondary metrics pooled over deliveries reported by as_of.

    unit_values: optional {ad_id: USD per qualifying unit} for net_value requests whose terms are in the question.
    """
    req = tools.get_request(case_id)
    as_of = req["as_of"]
    scopes = tools.get_case_scopes(case_id, as_of)
    deliveries = tools.get_deliveries([s["scope_id"] for s in scopes], as_of)
    dids = [d["delivery_id"] for d in deliveries]
    outcomes = tools.get_outcomes(dids, req["success_event"], as_of)
    secondary = tools.get_secondary(dids, req["secondary_metric"], as_of)
    groups = {}
    for d in deliveries:
        groups.setdefault((d["ad_id"], d["scope_id"]), []).append(d)
    rows = []
    for (ad_id, scope_id), ds in sorted(groups.items()):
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
            uv = (unit_values or {}).get(ad_id, req["outcome_value_usd"])
            pv = metrics.net_value(oc, uv, spend, req["incentive_cost_usd"])
            pname, unit = "net_value", "USD"
        else:
            pv, pname, unit = oc, "max_confirmed_outcomes", "count"
        pstat = out["status"] if pv is not None or out["status"] != "confirmed" else "unavailable"
        rows.append({
            "ad_variant_id": ad_id, "scope": {"scope_id": scope_id}, "spend_usd": spend,
            "qualifying_outcomes": oc,
            "primary": {"name": pname, "unit": unit, "value": pv, "status": pstat},
            "secondary": {"name": req["secondary_metric"], "unit": "percent", "value": sval, "status": sstat,
                          "numerator": num, "denominator": den, "operator": req["secondary_operator"],
                          "limit": req["secondary_limit_pct"],
                          "meets_limit": metrics.meets_limit(sval, req["secondary_operator"],
                                                             req["secondary_limit_pct"])},
            "sources": {"deliveries": [d["delivery_id"] for d in ds],
                        "outcomes": [outcomes[d["delivery_id"]]["source_id"] for d in ds if d["delivery_id"] in outcomes],
                        "secondary": [secondary[d["delivery_id"]]["source_id"] for d in ds if d["delivery_id"] in secondary]},
        })
    return rows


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
    ads = [tools.get_ad(a) for a in ad_ids]
    limits = []
    for sid, aid in sorted({(r["scope"]["scope_id"], r["ad_variant_id"]) for r in rows}):
        cur = tools.get_ad_limits(sid, aid, as_of)["current"]
        if cur:
            limits.append({"id": cur["limit_id"], "scope": sid, "ad": aid, "max_usd": cur["max_spend_usd"],
                           "remaining": cur["remaining_capacity"], "effective": cur["effective_on"],
                           "why": _clip(cur["reason"], 140)})
    dids = [d["delivery_id"] for d in dels]
    tests = [{"id": t["comparison_id"],
              "arms": [{"arm": a["arm_id"], "delivery": a["delivery_id"],
                        "changed": _clip(a["changed_element"], 150),
                        "fixed": _clip(a["held_fixed"], 110)} for a in t["arms"]]}
             for t in tools.get_ab_tests(dids, as_of)]
    video = {}
    for d in dels:
        segs = tools.get_video_segments(d["delivery_id"], as_of)
        if segs:
            video[d["delivery_id"]] = [[s["segment_start_ms"], s["segment_end_ms"], s["playbacks_at_start"],
                                        s["playbacks_at_end"], s["cta_clicks"], s["source_id"]] for s in segs]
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
        "ads": [{"ad": a["ad_id"], "copy": _clip(a["ad_copy"], 160), "cta": a["cta"],
                 "media": a["media_path"]} for a in ads],
        "limits": limits, "ab_tests": tests, "video_segments": video, "peers": peers,
    }
    if verbose:
        print(f"{case_id}: ~{len(json.dumps(pack, ensure_ascii=False)) // 4} tokens")
    return pack


def pack_tokens(pack):
    return len(json.dumps(pack, ensure_ascii=False, separators=(",", ":"))) // 4
