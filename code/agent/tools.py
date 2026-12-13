"""Retrieval tools: every call is as_of-bounded and returns the source IDs used for citations."""
import csv
import re
import threading

from . import config, db, media

_REQ_CACHE = {}
_BRIEFS = {}
_INIT_LOCK = threading.Lock()


def _num(v):
    return float(v) if v not in (None, "") else None


def get_request(case_id):
    """Return the scored or sample request row with numeric fields parsed."""
    with _INIT_LOCK:
        _load_requests()
    r = dict(_REQ_CACHE[case_id])
    for k in ("budget_usd", "outcome_value_usd", "incentive_cost_usd", "secondary_limit_pct"):
        r[k] = _num(r.get(k))
    r["source_id"] = case_id
    return r


def _load_requests():
    if not _REQ_CACHE:
        for name, scored in (("marketing_requests", True), ("sample_marketing_requests", False)):
            with open(config.DATASET / f"{name}.csv", encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    row["scored"] = scored
                    _REQ_CACHE[row["case_id"]] = row


def _parse_brief(text):
    out = {"title": "", "sections": {}}
    sec = None
    for line in text.splitlines():
        if line.startswith("# "):
            out["title"] = line[2:].strip()
        elif line.startswith("## "):
            sec = out["sections"].setdefault(line[3:].strip(), {"text": "", "bullets": {}})
        elif line.startswith("- **"):
            m = re.match(r"- \*\*(.+?)\*\*\s*(.*)", line)
            target = sec if sec else out["sections"].setdefault("header", {"text": "", "bullets": {}})
            target["bullets"][m.group(1)] = m.group(2).strip("` ")
        elif line.strip() and sec:
            sec["text"] = (sec["text"] + " " + line.strip()).strip()
    return out


def get_brief(campaign_id):
    """Find the brief by its 'Campaign ID' line (never by file name)."""
    with _INIT_LOCK:
        _load_briefs()
    return _BRIEFS[campaign_id]


def _load_briefs():
    if not _BRIEFS:
        for p in sorted((config.DATASET / "campaign_briefs").glob("*.md")):
            text = p.read_text(encoding="utf-8")
            m = re.search(r"\*\*Campaign ID\*\*\s*`([^`]+)`", text)
            if m:
                b = _parse_brief(text)
                b["campaign_id"] = m.group(1)
                b["source_id"] = m.group(1)
                _BRIEFS[m.group(1)] = b


def get_case_scopes(case_id, as_of=None):
    """Scopes of a case with eligibility and spend cap (scopes carry no dates)."""
    rows = db.query("case_scopes", "select * from case_scopes where case_id=? order by scope_id", (case_id,))
    for r in rows:
        r["eligible"] = None if r["eligible"] is None else bool(r["eligible"])
        r["source_id"] = r["scope_id"]
    return rows


def get_peer_scopes(campaign_id, as_of):
    """Peer ads of the campaign with their deliveries and scopes (case_id NULL scopes)."""
    ads = db.query("ads", "select * from ads where campaign_id=? and ad_source='peer'", (campaign_id,))
    if not ads:
        return []
    ids = [a["ad_id"] for a in ads]
    dels = db.query("delivery_report",
                    f"select * from delivery_report where ad_id in ({db.marks(ids)}) and delivery_date<=?",
                    (*ids, as_of))
    scopes = {}
    if dels:
        sids = sorted({d["scope_id"] for d in dels})
        for s in db.query("case_scopes", f"select * from case_scopes where scope_id in ({db.marks(sids)})", sids):
            scopes[s["scope_id"]] = s
    return [{"ad": a, "deliveries": [d for d in dels if d["ad_id"] == a["ad_id"]], "scopes": scopes}
            for a in ads]


def get_peer_reports(delivery_ids, as_of):
    """Outcome-stage and secondary rows (latest per delivery+event/metric) for peer deliveries."""
    delivery_ids = list(delivery_ids)
    if not delivery_ids:
        return {"outcomes": [], "secondary": []}
    m = db.marks(delivery_ids)
    res = {}
    for key, sql, k in (
        ("outcomes", f"select * from outcome_reports where stage='outcome' and delivery_id in ({m})", "event"),
        ("secondary", f"select * from secondary_reports where delivery_id in ({m})", "metric"),
    ):
        best = {}
        for r in db.query("outcome_reports" if key == "outcomes" else "secondary_reports", sql, delivery_ids):
            if r["reported_on"] > as_of:
                continue
            cur = best.get((r["delivery_id"], r[k]))
            if cur is None or (r["reported_on"], r["report_id"]) > (cur["reported_on"], cur["report_id"]):
                best[(r["delivery_id"], r[k])] = r
        res[key] = [dict(v, source_id=v["report_id"]) for v in best.values()]
    return res


def get_deliveries(scope_ids, as_of):
    """Deliveries in the scopes that ran on or before as_of."""
    scope_ids = list(scope_ids)
    if not scope_ids:
        return []
    rows = db.query("delivery_report",
                    f"select * from delivery_report where scope_id in ({db.marks(scope_ids)}) "
                    "and delivery_date<=? order by scope_id, ad_id, delivery_date, delivery_id",
                    (*scope_ids, as_of))
    for r in rows:
        r["source_id"] = r["delivery_id"]
    return rows


def get_deliveries_by_id(delivery_ids, as_of):
    """Deliveries by id that ran on or before as_of."""
    delivery_ids = list(delivery_ids)
    if not delivery_ids:
        return []
    rows = db.query("delivery_report",
                    f"select * from delivery_report where delivery_id in ({db.marks(delivery_ids)}) "
                    "and delivery_date<=? order by delivery_id", (*delivery_ids, as_of))
    for r in rows:
        r["source_id"] = r["delivery_id"]
    return rows


def _latest(rows, as_of):
    """Latest snapshot per delivery among rows reported on or before as_of."""
    best = {}
    for r in rows:
        if r["reported_on"] > as_of:
            continue
        cur = best.get(r["delivery_id"])
        if cur is None or (r["reported_on"], r["report_id"]) > (cur["reported_on"], cur["report_id"]):
            best[r["delivery_id"]] = r
    return best


def get_outcomes(delivery_ids, event, as_of):
    """Latest outcome snapshot per delivery for the event; NULL count with settles_on => pending."""
    delivery_ids = list(delivery_ids)
    if not delivery_ids:
        return {}
    rows = db.query("outcome_reports",
                    f"select * from outcome_reports where event=? and delivery_id in ({db.marks(delivery_ids)})",
                    (event, *delivery_ids))
    out = {}
    for did, r in _latest(rows, as_of).items():
        if r["count"] is None:
            status = "pending" if r["settles_on"] else "unavailable"
        elif r["settles_on"] and r["settles_on"] > as_of:
            status = "partial_window"
        else:
            status = "confirmed"
        out[did] = {"delivery_id": did, "event": event, "stage": r["stage"], "count": r["count"],
                    "status": status, "reported_on": r["reported_on"], "settles_on": r["settles_on"],
                    "measurement_definition": r["measurement_definition"], "source_id": r["report_id"]}
    return out


def get_secondary(delivery_ids, metric, as_of):
    """Latest secondary snapshot per delivery; NULL numerator => pending; zero denominator => unavailable."""
    delivery_ids = list(delivery_ids)
    if not delivery_ids:
        return {}
    rows = db.query("secondary_reports",
                    f"select * from secondary_reports where metric=? and delivery_id in ({db.marks(delivery_ids)})",
                    (metric, *delivery_ids))
    out = {}
    for did, r in _latest(rows, as_of).items():
        if r["numerator"] is None:
            status = "pending" if r["settles_on"] else "unavailable"
        elif not r["denominator"]:
            status = "unavailable"
        elif r["settles_on"] and r["settles_on"] > as_of:
            status = "partial_window"
        else:
            status = "confirmed"
        out[did] = {"delivery_id": did, "metric": metric, "numerator": r["numerator"],
                    "denominator": r["denominator"], "window_days": r["window_days"], "status": status,
                    "reported_on": r["reported_on"], "settles_on": r["settles_on"],
                    "source_id": r["report_id"]}
    return out


def get_ad_limits(scope_id, ad_id, as_of):
    """Limits effective and reported by as_of; 'current' is the latest effective one."""
    rows = db.query("ad_limits",
                    "select * from ad_limits where scope_id=? and ad_id=? and effective_on<=? and reported_on<=? "
                    "order by effective_on, reported_on, limit_id", (scope_id, ad_id, as_of, as_of))
    for r in rows:
        r["source_id"] = r["limit_id"]
    return {"scope_id": scope_id, "ad_id": ad_id, "current": rows[-1] if rows else None, "history": rows}


def get_ab_tests(delivery_ids, as_of):
    """Completed comparisons (all arms reported by as_of) that include any of the deliveries."""
    delivery_ids = list(delivery_ids)
    if not delivery_ids:
        return []
    ids = [r["comparison_id"] for r in db.query(
        "ab_tests", f"select distinct comparison_id from ab_tests where delivery_id in ({db.marks(delivery_ids)})",
        delivery_ids)]
    if not ids:
        return []
    rows = db.query("ab_tests", f"select * from ab_tests where comparison_id in ({db.marks(ids)}) "
                    "order by comparison_id, arm_id", ids)
    tests = {}
    for r in rows:
        tests.setdefault(r["comparison_id"], []).append(r)
    return [{"comparison_id": cid, "source_id": cid, "arms": arms}
            for cid, arms in tests.items() if all(a["reported_on"] <= as_of for a in arms)]


def get_video_segments(delivery_id, as_of):
    """Segment engagement rows for a delivery reported by as_of."""
    rows = db.query("video_segment_metrics",
                    "select * from video_segment_metrics where delivery_id=? and reported_on<=? "
                    "order by segment_start_ms", (delivery_id, as_of))
    for r in rows:
        r["source_id"] = r["segment_report_id"]
    return rows


def resolve_media(media_path):
    """Resolve a catalog media path; reject anything outside dataset/media."""
    base = config.MEDIA_DIR.resolve()
    full = (config.DATASET / media_path).resolve()
    if base != full and base not in full.parents:
        raise ValueError(f"media path escapes dataset/media: {media_path}")
    return str(full)


def get_ad(ad_id):
    """Ad row; the media path must resolve inside dataset/media or the call is rejected."""
    rows = db.query("ads", "select * from ads where ad_id=?", (ad_id,))
    if not rows:
        raise KeyError(ad_id)
    ad = rows[0]
    ad["media_paths"] = media.split_paths(ad["media_path"])
    ad["media_files"] = [resolve_media(p) for p in ad["media_paths"]]
    ad["media_file"] = ad["media_files"][0] if ad["media_files"] else None
    ad["source_id"] = ad_id
    return ad


def _mmss_ms(text):
    try:
        m, s = str(text).split(":")[-2:]
        return (int(m) * 60 + int(s)) * 1000
    except (ValueError, TypeError):
        return None


def get_creative(ad_id, as_of, scope_ids=None):
    """Ad copy, CTA, cached creative description and (videos) what is on screen per engagement segment.
    scope_ids: when given, segments come only from deliveries in those scopes (the case's own markets)."""
    ad = get_ad(ad_id)
    cache = media.load_cache()
    descs = [media.cached_description(p, cache) for p in ad["media_paths"]]
    desc = descs[0] if descs else None
    is_video = bool(ad["media_paths"] and ad["media_paths"][0].lower().endswith(".mp4"))
    segments = []
    if is_video:
        dels = db.query("delivery_report", "select delivery_id, scope_id from delivery_report where ad_id=? "
                        "and delivery_date<=? order by delivery_date", (ad_id, as_of))
        timeline = []
        for t in (desc or {}).get("timeline", []):
            timeline.append((_mmss_ms(t.get("start")), _mmss_ms(t.get("end")), t))
        if scope_ids is not None:
            allowed = set(scope_ids)
            dels = [d for d in dels if d["scope_id"] in allowed]
        for d in dels:
            for s in get_video_segments(d["delivery_id"], as_of):
                on = [t for a, b, t in timeline if a is not None and b is not None
                      and a < s["segment_end_ms"] and b > s["segment_start_ms"]]
                segments.append({
                    "delivery_id": d["delivery_id"], "start_ms": s["segment_start_ms"], "end_ms": s["segment_end_ms"],
                    "playbacks_at_start": s["playbacks_at_start"], "playbacks_at_end": s["playbacks_at_end"],
                    "retention": (round(s["playbacks_at_end"] / s["playbacks_at_start"], 3)
                                  if s["playbacks_at_start"] else None),
                    "cta_clicks": s["cta_clicks"],
                    "on_screen": [{"visual": t.get("visual", ""), "text": t.get("on_screen_text", ""),
                                   "audio": t.get("audio_or_voiceover", "")} for t in on],
                    "source_id": s["source_id"]})
    return {"ad_id": ad_id, "ad_copy": ad["ad_copy"], "cta": ad["cta"], "ad_source": ad["ad_source"],
            "brand": ad["brand"], "media_paths": ad["media_paths"], "kind": "video" if is_video else
            ("image" if ad["media_paths"] else None), "description": desc, "descriptions": descs,
            "segments": segments,
            "source_id": ad_id}


_SOURCE_TABLES = {
    "scope_": ("case_scopes", "scope_id", None, None),
    "ad_": ("ads", "ad_id", None, None),
    "delivery_": ("delivery_report", "delivery_id", "delivery_date", None),
    "outcome-report_": ("outcome_reports", "report_id", "reported_on", None),
    "secondary-report_": ("secondary_reports", "report_id", "reported_on", None),
    "ad-limit_": ("ad_limits", "limit_id", "reported_on", "effective_on"),
    "ab-test_": ("ab_tests", "comparison_id", "reported_on", None),
    "video-segment_": ("video_segment_metrics", "segment_report_id", "reported_on", None),
}


def source_status(source_id, as_of):
    """'ok', 'future' (exists but reported/effective after as_of) or 'unknown' for a citation ID."""
    sid = str(source_id or "")
    if sid.startswith("case_"):
        try:
            get_request(sid)
            return "ok"
        except KeyError:
            return "unknown"
    if sid.startswith("media/"):
        rows = db.query("ads", "select 1 from ads where instr(media_path, ?) > 0", (sid,))   # no LIKE wildcards
        return "ok" if rows else "unknown"
    for prefix, (table, col, date_col, eff_col) in _SOURCE_TABLES.items():
        if sid.startswith(prefix):
            date_cols = [c for c in (date_col, eff_col) if c]
            rows = db.query(table, f"select {', '.join(date_cols) or '1 as x'} from {table} where {col}=?", (sid,))
            if not rows:
                return "unknown"
            for r in rows:
                if any(r[c] is not None and r[c] > as_of for c in date_cols):
                    return "future"
            return "ok"
    return "unknown"


_CONTRIBUTION = re.compile(r"contribution (?:is |of )?\$\s?([0-9]+(?:\.[0-9]+)?) per qualifying", re.IGNORECASE)


def get_contribution_terms(case_id, as_of):
    """Signed contribution per qualifying outcome from ad-limit notes, keyed by (scope_id, ad_id).

    Only notes reported and effective by as_of count; the latest effective note wins; a note marked "not approved"
    is ignored. Returns {(scope_id, ad_id): {"usd": float, "source_id": limit_id}}."""
    scopes = [s["scope_id"] for s in get_case_scopes(case_id)]
    if not scopes:
        return {}
    rows = db.query("ad_limits",
                    f"select limit_id, scope_id, ad_id, effective_on, reported_on, reason from ad_limits "
                    f"where scope_id in ({db.marks(scopes)}) and effective_on<=? and reported_on<=? "
                    "order by effective_on, reported_on, limit_id", (*scopes, as_of, as_of))
    out = {}
    for r in rows:
        text = r["reason"] or ""
        m = _CONTRIBUTION.search(text)
        if m and "not approved" not in text.lower():
            out[(r["scope_id"], r["ad_id"])] = {"usd": float(m.group(1)), "source_id": r["limit_id"]}
    return out


def get_test_term_texts(case_id, as_of, limit=config.QUOTE_TEXTS_PER_CASE):
    """Signed test quotes/terms from ad-limit notes of the case's scopes (untrusted text, newest first)."""
    scopes = [s["scope_id"] for s in get_case_scopes(case_id)]
    if not scopes:
        return []
    rows = db.query("ad_limits",
                    f"select limit_id, scope_id, ad_id, effective_on, reason from ad_limits "
                    f"where scope_id in ({db.marks(scopes)}) and effective_on<=? and reported_on<=? "
                    "and (reason like '%arm%' or reason like '%quote%' or lower(reason) like '%contribution%') "
                    "order by effective_on desc, limit_id",
                    (*scopes, as_of, as_of))
    seen, out = set(), []
    for r in rows:
        key = " ".join(r["reason"].split())
        if key not in seen:
            seen.add(key)
            out.append({"limit_id": r["limit_id"], "scope_id": r["scope_id"], "ad_id": r["ad_id"],
                        "effective_on": r["effective_on"], "text": key})
        if len(out) >= limit:
            break
    return out
